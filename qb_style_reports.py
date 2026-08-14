#!/usr/bin/env python3
"""Generate beancount P&L-by-Business workbooks in QuickBooks' exact export
layout, plus side-by-side comparison workbooks (QB vs beancount vs diff).

The row skeleton (sections, nesting, labels, order) is taken from the archived
QBO export for the same year, so the two files line up row-for-row. Columns are
the books' entity view: per-property splits (100/102/402) need transaction
classes the historical books don't carry yet, so those QB columns are shown
aggregated under "Rental Holdings (all)".

Usage: python3 qb_style_reports.py --archive qb_archive_work --out reports/qb_vs_beancount
"""
import sys, os, collections, re, warnings
warnings.filterwarnings("ignore")
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill
import qb_compare as qc

BOLD = Font(bold=True)
HDR_FILL = PatternFill("solid", fgColor="DDE7F0")
DIFF_FILL = PatternFill("solid", fgColor="FDE8E8")

ENTITY_COLS = [  # (display, books entities)
    ("Rental Holdings (all)", {"RentalCo"}),
    ("SideBiz, Inc.", {"SideBiz"}),
    ("Personal", {"Personal"}),
    ("OldBiz", {"OldBiz"}),
    ("Other", {"Other"}),
]

def books_lookup(tot, ent, year, sec, path):
    root = "Income" if sec in ("Income", "OtherIncome") else "Expenses"
    sign = -1 if root == "Income" else 1
    cpath = [re.sub(r"\s*\(deleted\)$", "", p) for p in path]
    for i in range(len(cpath)):
        c = qc.norm("".join(cpath[i:]))
        if (year, root, c) in tot:
            total = sign * round(tot[(year, root, c)], 2)
            per_ent = {e: sign * round(ent.get((year, root, c, e), 0.0), 2)
                       for e in {x for _, s in ENTITY_COLS for x in s}}
            return total, per_ent
    return 0.0, {}

def build_year(year, adir, outdir, tot, ent):
    recs = qc.parse_report(f"{adir}/pnl_{year}.xlsx")
    # ---- beancount P&L in QB layout ----
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "P&L by Business"
    ws["A1"] = "Beancount Books (beancount)"; ws["A1"].font = BOLD
    ws["A2"] = "Profit and Loss by Business"; ws["A2"].font = BOLD
    ws["A3"] = f"January-December, {year}"
    r = 5
    headers = [""] + [d for d, _ in ENTITY_COLS] + ["Total"]
    for ci, h in enumerate(headers, 1):
        c = ws.cell(r, ci, h); c.font = BOLD; c.fill = HDR_FILL
    r += 1
    # ---- comparison workbook ----
    wb2 = openpyxl.Workbook(); ws2 = wb2.active; ws2.title = "QB vs Beancount"
    ws2["A1"] = f"P&L by Business {year} — QuickBooks export vs Beancount Books"
    ws2["A1"].font = BOLD
    for ci, h in enumerate(["Line", "QuickBooks Total", "Beancount Total", "Difference"], 1):
        c = ws2.cell(3, ci, h); c.font = BOLD; c.fill = HDR_FILL
    r2 = 4
    cur_section = None
    ndiff = 0
    for sec, path, colvals, qtot in recs:
        if sec != cur_section:
            label = {"Income": "Income", "COGS": "Cost of Goods Sold", "Expenses": "Expenses",
                     "OtherIncome": "Other Income", "OtherExpenses": "Other Expenses"}[sec]
            ws.cell(r, 1, label).font = BOLD; r += 1
            ws2.cell(r2, 1, label).font = BOLD; r2 += 1
            cur_section = sec
        bktot, per_ent = books_lookup(tot, ent, year, sec, path)
        name = "  " * len(path[:-1]) + ":".join(path)
        ws.cell(r, 1, name)
        for ci, (_, ents) in enumerate(ENTITY_COLS, 2):
            v = round(sum(per_ent.get(e, 0.0) for e in ents), 2)
            if v: ws.cell(r, ci, v).number_format = "#,##0.00"
        ws.cell(r, len(headers), bktot).number_format = "#,##0.00"
        r += 1
        ws2.cell(r2, 1, name)
        ws2.cell(r2, 2, qtot).number_format = "#,##0.00"
        ws2.cell(r2, 3, bktot).number_format = "#,##0.00"
        d = round(qtot - bktot, 2)
        dc = ws2.cell(r2, 4, d); dc.number_format = "#,##0.00"
        if abs(d) > 0.005:
            for ci in range(1, 5): ws2.cell(r2, ci).fill = DIFF_FILL
            ndiff += 1
        r2 += 1
    for w, sheet in ((wb, ws), (wb2, ws2)):
        sheet.column_dimensions["A"].width = 46
        for col in "BCDEFG": sheet.column_dimensions[col].width = 16
    wb.save(f"{outdir}/Beancount_PnL_by_Business_{year}.xlsx")
    wb2.save(f"{outdir}/Compare_PnL_{year}.xlsx")
    return len(recs), ndiff



# ---------------- Balance Sheet ----------------
def norm_bs_acct(s):
    import re as _re
    s = _re.sub(r"\s*\(deleted\)", "", str(s))
    s = _re.sub(r"\s*\[[^\]]*\]", "", s)
    s = _re.sub(r"\s*\([^)]*\)\s*$", "", s)
    return qc.norm(s)

def bs_index(txns):
    import collections as _c
    bal = _c.defaultdict(float)      # (year, root, nleaf) -> cumulative
    bal_ent = _c.defaultdict(float)  # + entity
    pnl_cum = _c.defaultdict(float)
    for e in txns:
        for p in e.postings:
            parts = p.account.split(":")
            v = float(p.units.number)
            for y in range(e.date.year, 2026):
                if parts[0] in ("Assets", "Liabilities", "Equity"):
                    bal[(y, parts[0], qc.norm(parts[-1]))] += v
                    if len(parts) >= 2:
                        bal_ent[(y, parts[0], qc.norm(parts[-1]), parts[1])] += v
                else:
                    pnl_cum[y] += v
    return bal, bal_ent, pnl_cum

def bs_books_value(year, sec, name, bal, pnl_cum):
    n = norm_bs_acct(name)
    if sec == "Assets":
        return round(bal.get((year, "Assets", n), 0.0), 2)
    if sec == "Liabilities":
        return -round(bal.get((year, "Liabilities", n), 0.0), 2)
    if qc.norm(name) == "netincome":
        return -round(pnl_cum[year] - pnl_cum.get(year - 1, 0.0), 2)
    if qc.norm(name) == "retainedearnings":
        return -round(pnl_cum.get(year - 1, 0.0) + bal.get((year, "Equity", "retainedearnings"), 0.0), 2)
    return -round(bal.get((year, "Equity", n), 0.0), 2)

def build_bs_year(year, adir, outdir, bal, pnl_cum):
    recs = qc.parse_report(f"{adir}/bs_{year}.xlsx")
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Balance Sheet"
    ws["A1"] = "Beancount Books (beancount)"; ws["A1"].font = BOLD
    ws["A2"] = "Balance Sheet"; ws["A2"].font = BOLD
    ws["A3"] = f"As of December 31, {year}"
    for ci, h in enumerate(["", "Total"], 1):
        c = ws.cell(5, ci, h); c.font = BOLD; c.fill = HDR_FILL
    wb2 = openpyxl.Workbook(); ws2 = wb2.active; ws2.title = "QB vs Beancount"
    ws2["A1"] = f"Balance Sheet {year} — QuickBooks export vs Beancount Books"; ws2["A1"].font = BOLD
    for ci, h in enumerate(["Line", "QuickBooks Total", "Beancount Total", "Difference"], 1):
        c = ws2.cell(3, ci, h); c.font = BOLD; c.fill = HDR_FILL
    r, r2, cur, ndiff = 6, 4, None, 0
    for sec, path, colvals, qtot in recs:
        if sec != cur:
            ws.cell(r, 1, sec.upper()).font = BOLD; r += 1
            ws2.cell(r2, 1, sec.upper()).font = BOLD; r2 += 1
            cur = sec
        bk = bs_books_value(year, sec, path[-1], bal, pnl_cum)
        name = "  " * len(path[:-1]) + ":".join(path)
        ws.cell(r, 1, name); ws.cell(r, 2, bk).number_format = "#,##0.00"; r += 1
        ws2.cell(r2, 1, name)
        ws2.cell(r2, 2, qtot).number_format = "#,##0.00"
        ws2.cell(r2, 3, bk).number_format = "#,##0.00"
        d = round(qtot - bk, 2)
        dc = ws2.cell(r2, 4, d); dc.number_format = "#,##0.00"
        if abs(d) > 0.005:
            for ci in range(1, 5): ws2.cell(r2, ci).fill = DIFF_FILL
            ndiff += 1
        r2 += 1
    for sheet in (ws, ws2):
        sheet.column_dimensions["A"].width = 52
        for col in "BCD": sheet.column_dimensions[col].width = 16
    wb.save(f"{outdir}/Beancount_Balance_Sheet_{year}.xlsx")
    wb2.save(f"{outdir}/Compare_Balance_Sheet_{year}.xlsx")
    return len(recs), ndiff

if __name__ == "__main__":
    a = sys.argv[1:]
    adir = a[a.index("--archive")+1] if "--archive" in a else "qb_archive_work"
    outdir = a[a.index("--out")+1] if "--out" in a else "reports/qb_vs_beancount"
    os.makedirs(outdir, exist_ok=True)
    txns = qc.load_books()
    tot, ent = qc.pnl_index(txns)
    bal, bal_ent, pnl_cum = bs_index(txns)
    for y in range(2015, 2026):
        n, nd = build_year(y, adir, outdir, tot, ent)
        n2, nd2 = build_bs_year(y, adir, outdir, bal, pnl_cum)
        print(f"{y}: P&L {n} lines/{nd} diffs | BS {n2} lines/{nd2} diffs")
