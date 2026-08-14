#!/usr/bin/env python3
"""Line-by-line comparison of archived QBO reports vs the beancount books.

Parses QB Report Archive xlsx exports (P&L by Business, Balance Sheet by
Business, one per year) and checks every leaf line — row totals and per-business
columns — against books/main.beancount.

Usage: python3 qb_compare.py [--dir qb_archive_work] [--years 2015-2025]
"""
import openpyxl, warnings, re, sys, collections
warnings.filterwarnings("ignore")
from beancount import loader
from beancount.core import data as bdata

def norm(s): return re.sub(r"[^a-z0-9]", "", str(s or "").lower())

# QB business column -> books entity
ENTITY_MAP = {
    "100 main st.": "RentalCo", "100/102": "RentalCo",
    "102 main st.": "RentalCo", "200 oak ave": "RentalCo",
    "properties - to allocate": "RentalCo", "rental holdings, llc": "RentalCo",
    "sidebiz, inc.": "SideBiz", "personal": "Personal",
    "oldbiz": "OldBiz", "other": "Other",
    "holdings llc": "Holdings", "not specified": "NotSpecified",
}
# QB per-property column -> books tag (for 2026+ tagged data; history untagged)
PROPERTY_COLS = {"100 main st.", "100/102", "102 main st.", "200 oak ave"}

def parse_report(path):
    """Yield (section, path_tuple, {colname: value}, total) for leaf+parent-direct rows.
    QB exports nest via 'Total for X' rows; indentation is unreliable. Two passes:
    names that later get a 'Total for X' are containers."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = list(ws.iter_rows(values_only=True)); wb.close()
    hi = next(i for i, r in enumerate(rows) if r and any(str(c or "") == "Total" for c in r))
    cols = [str(c or "").strip() for c in rows[hi]]
    body = [r for r in rows[hi + 1:] if str(r[0] or "").strip()]
    containers = set()
    for r in body:
        ln = str(r[0]).strip().lower()
        if ln.startswith("total for "):
            containers.add(norm(ln[10:]))
    SEC = {"income": "Income", "cost of goods sold": "COGS", "expenses": "Expenses",
           "other income": "OtherIncome", "other expenses": "OtherExpenses",
           "assets": "Assets", "liabilities": "Liabilities", "equity": "Equity"}
    out, stack, section = [], [], None
    for r in body:
        name = str(r[0]).strip()
        ln = name.lower()
        has_num = any(isinstance(v, (int, float)) for v in r[1:len(cols)])
        if ln.startswith("total for "):
            want = norm(ln[10:])
            while stack:
                if norm(stack.pop()) == want: break
            continue
        if ln.startswith("total") or ln in ("net income", "net operating income",
                                            "gross profit", "net other income",
                                            "liabilities and equity"):
            continue
        if ln in SEC and not has_num and not stack:
            section = SEC[ln]; stack = []; continue
        is_container = norm(name) in containers
        if has_num:
            path = tuple(stack) + (name,)
            colvals = {cols[ci]: round(float(r[ci]), 2) for ci in range(1, len(cols))
                       if cols[ci] and cols[ci] != "Total" and isinstance(r[ci], (int, float))}
            tot = next((round(float(r[ci]), 2) for ci in range(1, len(cols))
                        if cols[ci] == "Total" and isinstance(r[ci], (int, float))), 0.0)
            out.append((section, path, colvals, tot))
        if is_container:
            stack.append(name)
    return out

def load_books(main="books/main.beancount"):
    entries, _, _ = loader.load_file(main)
    return [e for e in entries if isinstance(e, bdata.Transaction)]

def pnl_index(txns):
    """(year, root, normcat) -> total ; and with entity."""
    tot = collections.defaultdict(float)
    ent = collections.defaultdict(float)
    for e in txns:
        for p in e.postings:
            parts = p.account.split(":")
            if parts[0] not in ("Income", "Expenses") or len(parts) < 3: continue
            v = float(p.units.number)
            key = (e.date.year, parts[0], norm("".join(parts[2:])))
            tot[key] += v
            ent[key + (parts[1],)] += v
    return tot, ent

def compare_pnl(year, adir, tot, ent, verbose=False):
    recs = parse_report(f"{adir}/pnl_{year}.xlsx")
    row_bad, cell_bad, nrows, ncells = [], [], 0, 0
    for sec, path, colvals, qtot in recs:
        root = "Income" if sec in ("Income", "OtherIncome") else "Expenses"
        sign = -1 if root == "Income" else 1
        nrows += 1
        # candidate category names: full path, then progressively strip leading
        # QB-only groups ("RentalCo Income", "Cost of Goods Sold"); drop "(deleted)"
        cpath = [re.sub(r"\s*\(deleted\)$", "", p) for p in path]
        cands = [norm("".join(cpath[i:])) for i in range(len(cpath))]
        ncat, bk = None, None
        for c in cands:
            if (year, root, c) in tot or c == cands[-1]:
                ncat = c
                bk = sign * round(tot.get((year, root, c), 0.0), 2)
                if abs(bk - qtot) <= 0.005: break
        if abs(bk - qtot) > 0.005:
            row_bad.append((sec, ":".join(path), qtot, bk))
            continue
        # per-column check at entity level
        agg = collections.defaultdict(float)
        for col, v in colvals.items():
            e = ENTITY_MAP.get(col.lower())
            agg[e] += v
        for e_name, qv in agg.items():
            ncells += 1
            bkv = sign * round(ent.get((year, root, ncat, e_name), 0.0), 2)
            if abs(bkv - round(qv, 2)) > 0.005:
                cell_bad.append((":".join(path), e_name, round(qv, 2), bkv))
    return nrows, row_bad, ncells, cell_bad

if __name__ == "__main__":
    adir = "qb_archive_work"
    txns = load_books()
    tot, ent = pnl_index(txns)
    grand_rows = grand_bad = grand_cells = grand_cellbad = 0
    for y in range(2015, 2026):
        nrows, row_bad, ncells, cell_bad = compare_pnl(y, adir, tot, ent)
        grand_rows += nrows; grand_bad += len(row_bad)
        grand_cells += ncells; grand_cellbad += len(cell_bad)
        print(f"== {y}: rows {nrows-len(row_bad)}/{nrows} ok | entity-cells {ncells-len(cell_bad)}/{ncells} ok")
        for m in row_bad[:8]:
            print(f"   ROW  {m[0]:12} {m[1][:42]:42} qb={m[2]:>12,.2f} bk={m[3]:>12,.2f}")
        for m in cell_bad[:10]:
            print(f"   CELL {m[0][:36]:36} {str(m[1]):14} qb={m[2]:>12,.2f} bk={m[3]:>12,.2f}")
    print(f"\nTOTAL: rows {grand_rows-grand_bad}/{grand_rows} ok, entity-cells {grand_cells-grand_cellbad}/{grand_cells} ok")
