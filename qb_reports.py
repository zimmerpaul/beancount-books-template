#!/usr/bin/env python3
"""
QuickBooks-style Profit & Loss and Balance Sheet from the Beancount ledger.

Outputs QB's report structure (which Fava's plain tree doesn't show):
  P&L:  Income -> COGS -> GROSS PROFIT -> Operating Expenses -> NET OPERATING INCOME
        -> Other Income / Other Expense -> NET INCOME
  P&L by Business: full line items, one column per entity (QB "by Class")
  BS:   Current/Fixed Assets ; Current/Long-Term Liabilities ; Equity (+ Net Income)

Section map is recovered from classification.json, whose ORDER preserves QB's sections.

Usage:
  python3 qb_reports.py --period 2025 --out reports/qb_2025 --format html,pdf,xlsx
  python3 qb_reports.py --period all  --out reports/qb_alldates --format pdf
  python3 qb_reports.py --period 2025-01:2025-03 --out reports/q1 --format html
"""
import sys, os, re, json, datetime as dt
from decimal import Decimal
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(HERE, "books", "main.beancount")
CLASS  = os.path.join(HERE, "classification.json")
from beancount import loader
from beancount.core import data as bdata

def comp1(s):
    s = re.sub(r"\[.*?\]|\(.*?\)", "", s); s = re.sub(r"[&/#]", " ", s)
    words = re.findall(r"[A-Za-z0-9]+", s)
    if not words: return None
    c = "".join(w.capitalize() for w in words)
    return c if (c[0].isupper() or c[0].isdigit()) else "X" + c

qb = list(json.load(open(CLASS)).items())
names = [n for n, _ in qb]
def between(a, b):
    ia, ib = names.index(a), names.index(b); return names[ia:ib+1]
FIXED_ASSETS  = {comp1(n) for n in between("1 Home Ave.", "Leasehold Improvements - 200 Oak")}
LONGTERM_LIAB = {comp1("Example Bank Mortgage")}
COGS          = {comp1(n) for n in ["Purchases - COS", "Subcontractors - COS", "Supplies & Materials - COGS"]}
OTHER_EXPENSE = {comp1(n) for n in ["Other Expenses", "Ask My Accountant", "Reconciliation Discrepancies"]}
OTHER_INCOME  = {comp1(n) for n in ["Dividend Income", "Interest Earned", "Other Portfolio Income",
                                    "Other Income", "Tax Refunds"]}
QB_ORDER = {comp1(n): i for i, n in enumerate(names) if comp1(n)}

def cat_of(a):
    p = a.split(":"); return p[2] if len(p) >= 3 else p[-1]
def entity_of(a):
    p = a.split(":"); return p[1] if len(p) >= 2 else "Personal"
def order(cat): return (QB_ORDER.get(cat, 10**6), cat)

entries, errors, options = loader.load_file(LEDGER)
if errors: print(f"WARNING: {len(errors)} ledger errors", file=sys.stderr)

def parse_period(s):
    if s in ("all", "alldates", ""): return (None, None, "All Dates")
    if ":" in s:
        a, b = s.split(":")
        sa = dt.date.fromisoformat(a + "-01") if len(a) == 7 else dt.date.fromisoformat(a)
        if len(b) == 7:
            y, m = map(int, b.split("-")); end = dt.date(y + (m == 12), (m % 12) + 1, 1) - dt.timedelta(days=1)
        else: end = dt.date.fromisoformat(b)
        return (sa, end, f"{a} to {b}")
    if len(s) == 4: y = int(s); return (dt.date(y,1,1), dt.date(y,12,31), s)
    raise SystemExit(f"bad --period: {s}")

def balances(root_re, start, end, ents=None):
    tot = defaultdict(Decimal); rx = re.compile(root_re)
    for e in (entries if ents is None else ents):
        if not isinstance(e, bdata.Transaction): continue
        if start and e.date < start: continue
        if end and e.date > end: continue
        for p in e.postings:
            if rx.match(p.account) and p.units and p.units.currency == "USD":
                tot[p.account] += p.units.number
    return tot

Z = Decimal("0.005")
LINKER = None  # optional callable(display, account_hint) -> html; set by the Fava extension
def _lbl(cat, hint=None):
    disp = prettify(cat)
    return LINKER(disp, hint if hint is not None else cat) if LINKER else disp
def money(x):
    x = Decimal(x); s = f"{abs(x):,.2f}"; return f"({s})" if x < 0 else s
def prettify(cat):
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", cat)
    s = re.sub(r"(?<=[A-Za-z])(?=\d)", " ", s); s = re.sub(r"(?<=\d)(?=[A-Za-z])", " ", s)
    return re.sub(r"\bOwner S\b", "Owner's", s)

# ---------------- compute ----------------
def compute_pnl(start, end, ents=None):
    bal = balances(r"^(Income|Expenses):", start, end, ents)
    inc, cogs, opex, oinc, oexp = (defaultdict(Decimal) for _ in range(5))
    for a, v in bal.items():
        c = cat_of(a)
        if a.startswith("Income:"): (oinc if c in OTHER_INCOME else inc)[c] += -v
        elif c in COGS: cogs[c] += v
        elif c in OTHER_EXPENSE: oexp[c] += v
        else: opex[c] += v
    def rows(d): return sorted(((k, v) for k, v in d.items() if abs(v) >= Z), key=lambda kv: order(kv[0]))
    ti, tc, to_i, to_e, top = sum(inc.values()), sum(cogs.values()), sum(oinc.values()), sum(oexp.values()), sum(opex.values())
    gross = ti - tc; noi = gross - top; net = noi + to_i - to_e
    return dict(income=rows(inc), cogs=rows(cogs), opex=rows(opex), oinc=rows(oinc), oexp=rows(oexp),
                ti=ti, tc=tc, gross=gross, top=top, noi=noi, toi=to_i, toe=to_e, net=net)


# ---------------- business (QB class) resolution ----------------
DEFAULT_BUSINESS = {"Personal": "Personal", "SideBiz": "SideBiz, Inc.",
                    "RentalCo": "Rental Holdings, LLC", "OldBiz": "OldBiz",
                    "ConsultCo": "Consult Co"}
TAG_BUSINESS = {"100-main": "100 Main St.", "102-main": "102 Main St.",
                "100-102-main": "100/102", "200-oak": "200 Oak Ave"}

def business_of(e, p):
    """QB business class for a posting: explicit metadata (historical re-tag),
    else per-property transaction tag (2026 PM statements), else entity default."""
    b = (p.meta or {}).get("business")
    if b: return str(b)
    ent = p.account.split(":")[1] if p.account.count(":") else ""
    if ent == "RentalCo":
        for t in (e.tags or ()):
            if t in TAG_BUSINESS: return TAG_BUSINESS[t]
    return DEFAULT_BUSINESS.get(ent, prettify(ent))

def biz_order(cols):
    return sorted(cols, key=lambda c: (c == "Not specified", c.lower()))

DEFUNCT = {"OldBiz"}
def compute_bybiz(start, end, ents=None):
    """P&L split by QB business class (posting metadata / tags / entity default)."""
    cols = set(); buckets = {k: defaultdict(lambda: defaultdict(Decimal)) for k in
                             ("income", "cogs", "opex", "oinc", "oexp")}
    for e in (entries if ents is None else ents):
        if not isinstance(e, bdata.Transaction): continue
        if start and e.date < start: continue
        if end and e.date > end: continue
        for p in e.postings:
            if not p.account.startswith(("Income:", "Expenses:")): continue
            if p.units is None or p.units.currency != "USD": continue
            a = p.account; v = p.units.number
            c = cat_of(a); biz = business_of(e, p); cols.add(biz)
            if a.startswith("Income:"): buckets["oinc" if c in OTHER_INCOME else "income"][c][biz] += -v
            elif c in COGS: buckets["cogs"][c][biz] += v
            elif c in OTHER_EXPENSE: buckets["oexp"][c][biz] += v
            else: buckets["opex"][c][biz] += v
    # drop all-zero columns
    def nz(col):
        return any(abs(cmap.get(col, Decimal(0))) >= Z for b in buckets.values() for cmap in b.values())
    return biz_order(c for c in cols if nz(c)), buckets

def compute_bs(asof, ents=None):
    A = balances(r"^Assets:", None, asof, ents); L = balances(r"^Liabilities:", None, asof, ents)
    E = balances(r"^Equity:", None, asof, ents)
    NI = -(sum(balances(r"^(Income|Expenses):", None, asof, ents).values()))
    cur, fix, cl, lt, eq = (defaultdict(Decimal) for _ in range(5))
    for a, v in A.items(): (fix if cat_of(a) in FIXED_ASSETS else cur)[cat_of(a)] += v
    for a, v in L.items(): (lt if cat_of(a) in LONGTERM_LIAB else cl)[cat_of(a)] += -v
    for a, v in E.items(): eq[cat_of(a)] += -v
    def rows(d): return sorted(((k, v) for k, v in d.items() if abs(v) >= Z), key=lambda kv: order(kv[0]))
    tcur, tfix, tcl, tlt = sum(cur.values()), sum(fix.values()), sum(cl.values()), sum(lt.values())
    teq = sum(eq.values()) + NI
    return dict(cur=rows(cur), fix=rows(fix), cl=rows(cl), lt=rows(lt), eq=rows(eq), ni=NI,
                tcur=tcur, tfix=tfix, ta=tcur+tfix, tcl=tcl, tlt=tlt, tl=tcl+tlt, teq=teq)

# ---------------- HTML ----------------
CSS = """
body{font:14px -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#1a1a1a;max-width:980px;margin:24px auto;padding:0 16px}
h1{font-size:20px;margin:0 0 2px} h2{font-size:16px;margin:26px 0 2px;border-bottom:2px solid #2b6cb0;padding-bottom:3px;color:#2b6cb0}
.period{color:#666;font-size:12px;margin-bottom:8px}.co{color:#666;font-size:12px;margin-bottom:18px}
table{width:100%;border-collapse:collapse;margin-bottom:8px}
td,th{padding:2px 8px;vertical-align:top}th{text-align:right;border-bottom:1px solid #ccc;font-size:12px;color:#444}th:first-child{text-align:left}
.num{text-align:right;font-variant-numeric:tabular-nums;font-family:ui-monospace,Menlo,monospace}
.ind{padding-left:22px;color:#333}.sec>td{font-weight:600;padding-top:8px}
.sub>td,.sub{border-top:1px solid #ddd;font-weight:600}.tot>td,.tot{border-top:2px solid #999;border-bottom:1px solid #999;font-weight:700}
.grand>td,.grand{border-top:2px solid #2b6cb0;border-bottom:3px double #2b6cb0;font-weight:800}
.warn{color:#b00;font-weight:700}.foot{color:#888;font-size:11px;margin-top:24px}
@media print{body{margin:0}h2{break-after:avoid}tr{break-inside:avoid}}
"""
def pnl_html(d, label):
    R = []
    def sec(title, rows, subtotal=None):
        R.append(f'<tr class="sec"><td>{title}</td><td></td></tr>')
        for k, v in rows: R.append(f'<tr><td class="ind">{_lbl(k)}</td><td class="num">{money(v)}</td></tr>')
        if subtotal is not None: R.append(f'<tr class="sub"><td>Total {title}</td><td class="num">{money(subtotal)}</td></tr>')
    sec("Income", d["income"], d["ti"])
    if d["cogs"]: sec("Cost of Goods Sold", d["cogs"], d["tc"])
    R.append(f'<tr class="tot"><td>Gross Profit</td><td class="num">{money(d["gross"])}</td></tr>')
    sec("Expenses", d["opex"], d["top"])
    R.append(f'<tr class="tot"><td>Net Operating Income</td><td class="num">{money(d["noi"])}</td></tr>')
    if d["oinc"]: sec("Other Income", d["oinc"], d["toi"])
    if d["oexp"]: sec("Other Expenses", d["oexp"], d["toe"])
    R.append(f'<tr class="grand"><td>Net Income</td><td class="num">{money(d["net"])}</td></tr>')
    return f'<h2>Profit &amp; Loss</h2><div class="period">{label}</div><table>' + "".join(R) + "</table>"

def bybiz_html(ents, b, label):
    def total_row(cat, emap):
        cells = "".join(f'<td class="num">{money(emap.get(e,0))}</td>' for e in ents)
        return cells + f'<td class="num">{money(sum(emap.values()))}</td>'
    hdr = "".join(f"<th>{e.replace(chr(38), chr(38)+chr(97)+chr(109)+chr(112)+chr(59))}</th>" for e in ents) + "<th>Total</th>"
    R = []
    def sec(title, bucket):
        cats = sorted(bucket.keys(), key=order)
        if not any(abs(sum(bucket[c].values())) >= Z for c in cats): return
        R.append(f'<tr class="sec"><td>{title}</td>' + "".join("<td></td>" for _ in range(len(ents)+1)) + "</tr>")
        for c in cats:
            if abs(sum(bucket[c].values())) < Z: continue
            R.append(f'<tr><td class="ind">{_lbl(c)}</td>{total_row(c, bucket[c])}</tr>')
    def derived(title, emap, cls):
        R.append(f'<tr class="{cls}"><td>{title}</td>{total_row(title, emap)}</tr>')
    def esum(bucket):
        out = defaultdict(Decimal)
        for c in bucket:
            for e, v in bucket[c].items(): out[e] += v
        return out
    inc, cogs, opex = esum(b["income"]), esum(b["cogs"]), esum(b["opex"])
    oinc, oexp = esum(b["oinc"]), esum(b["oexp"])
    gross = {e: inc.get(e,Decimal(0)) - cogs.get(e,Decimal(0)) for e in ents}
    noi = {e: gross[e] - opex.get(e,Decimal(0)) for e in ents}
    net = {e: noi[e] + oinc.get(e,Decimal(0)) - oexp.get(e,Decimal(0)) for e in ents}
    sec("Income", b["income"]); derived("Total Income", inc, "sub")
    if any(cogs.values()): sec("Cost of Goods Sold", b["cogs"]); derived("Total COGS", cogs, "sub")
    derived("Gross Profit", gross, "tot")
    sec("Expenses", b["opex"]); derived("Total Expenses", opex, "sub")
    derived("Net Operating Income", noi, "tot")
    if any(oinc.values()): sec("Other Income", b["oinc"]); derived("Total Other Income", oinc, "sub")
    if any(oexp.values()): sec("Other Expenses", b["oexp"]); derived("Total Other Expenses", oexp, "sub")
    derived("Net Income", net, "grand")
    return (f'<h2>Profit &amp; Loss by Business</h2><div class="period">{label}</div>'
            f'<table><tr><th>&nbsp;</th>{hdr}</tr>' + "".join(R) + "</table>")

def bs_html(d, asof):
    R = []
    def blk(title, rows, subtotal):
        R.append(f'<tr class="sec"><td>{title}</td><td></td></tr>')
        for k, v in rows: R.append(f'<tr><td class="ind">{_lbl(k)}</td><td class="num">{money(v)}</td></tr>')
        R.append(f'<tr class="sub"><td>Total {title}</td><td class="num">{money(subtotal)}</td></tr>')
    blk("Current Assets", d["cur"], d["tcur"]); blk("Fixed Assets", d["fix"], d["tfix"])
    R.append(f'<tr class="tot"><td>TOTAL ASSETS</td><td class="num">{money(d["ta"])}</td></tr>')
    blk("Current Liabilities", d["cl"], d["tcl"])
    if d["lt"]: blk("Long-Term Liabilities", d["lt"], d["tlt"])
    R.append(f'<tr class="sub"><td>Total Liabilities</td><td class="num">{money(d["tl"])}</td></tr>')
    R.append('<tr class="sec"><td>Equity</td><td></td></tr>')
    for k, v in d["eq"]: R.append(f'<tr><td class="ind">{prettify(k)}</td><td class="num">{money(v)}</td></tr>')
    R.append(f'<tr><td class="ind">Net Income</td><td class="num">{money(d["ni"])}</td></tr>')
    R.append(f'<tr class="sub"><td>Total Equity</td><td class="num">{money(d["teq"])}</td></tr>')
    R.append(f'<tr class="grand"><td>TOTAL LIABILITIES &amp; EQUITY</td><td class="num">{money(d["tl"]+d["teq"])}</td></tr>')
    chk = d["ta"] - (d["tl"] + d["teq"])
    note = "" if abs(chk) < Decimal("0.01") else f'<div class="warn">Out of balance by {money(chk)}</div>'
    return f'<h2>Balance Sheet</h2><div class="period">As of {asof}</div>' + note + "<table>" + "".join(R) + "</table>"

PROP_GROUPS = [
    ("100/102 Main St", {"100-main", "102-main", "100-102-main"}),
    ("200 Oak",              {"200-oak"}),
]
def compute_wa_by_property(start, end, ents=None):
    """Rental Holdings P&L split by property tag; untagged RentalCo activity = Unallocated."""
    cols = [g[0] for g in PROP_GROUPS] + ["Unallocated (shared)"]
    inc = defaultdict(lambda: defaultdict(Decimal)); exp = defaultdict(lambda: defaultdict(Decimal))
    for e in (entries if ents is None else ents):
        if not isinstance(e, bdata.Transaction): continue
        if start and e.date < start: continue
        if end and e.date > end: continue
        tags = e.tags or set()
        col = "Unallocated (shared)"
        for name, tset in PROP_GROUPS:
            if tags & tset: col = name; break
        for p in e.postings:
            if p.units is None or p.units.currency != "USD": continue
            a = p.account
            if a.startswith("Income:RentalCo:"):
                inc[cat_of(a)][col] += -p.units.number
            elif a.startswith("Expenses:RentalCo:"):
                exp[cat_of(a)][col] += p.units.number
    return cols, inc, exp

def wa_by_property_html(start, end, label, ents=None):
    cols, inc, exp = compute_wa_by_property(start, end, ents)
    if not inc and not exp: return ""
    hdr = "".join(f"<th>{c}</th>" for c in cols) + "<th>Total</th>"
    R = []
    def row(name, cmap, cls=""):
        cells = "".join(f'<td class="num">{money(cmap.get(c, 0))}</td>' for c in cols)
        cells += f'<td class="num">{money(sum(cmap.values()))}</td>'
        return f'<tr class="{cls}"><td>{name}</td>{cells}</tr>'
    def section(title, data):
        tot = defaultdict(Decimal)
        cats = sorted(data.keys(), key=order)
        if not cats: return tot
        R.append(f'<tr class="sec"><td>{title}</td>' + "".join("<td></td>" for _ in range(len(cols)+1)) + "</tr>")
        for c in cats:
            if abs(sum(data[c].values())) < Z: continue
            R.append(row("&nbsp;&nbsp;" + _lbl(c, "RentalCo:" + c), data[c]))
            for k, v in data[c].items(): tot[k] += v
        return tot
    ti = section("Income", inc)
    R.append(row("Total Income", ti, "sub"))
    te = section("Expenses", exp)
    R.append(row("Total Expenses", te, "sub"))
    noi = {c: ti.get(c, Decimal(0)) - te.get(c, Decimal(0)) for c in cols}
    R.append(row("Net Operating Income", noi, "grand"))
    return (f'<h2>Rental Holdings by Property</h2><div class="period">{label} · from the PM '
            f'statement tags; bank-paid shared costs (utilities, taxes) appear under Unallocated</div>'
            f'<table><tr><th>&nbsp;</th>{hdr}</tr>' + "".join(R) + "</table>")


def compute_bs_bybiz(asof, ents=None):
    """Balance Sheet split by QB business class: section -> cat -> business."""
    buckets = {k: defaultdict(lambda: defaultdict(Decimal)) for k in ("cur", "fix", "cl", "lt", "eq")}
    ni = defaultdict(Decimal); cols = set()
    for e in (entries if ents is None else ents):
        if not isinstance(e, bdata.Transaction): continue
        if e.date > asof: continue
        for p in e.postings:
            if p.units is None or p.units.currency != "USD": continue
            a = p.account; v = p.units.number
            root = a.split(":")[0]; biz = business_of(e, p); cols.add(biz)
            if root == "Assets":
                (buckets["fix"] if cat_of(a) in FIXED_ASSETS else buckets["cur"])[cat_of(a)][biz] += v
            elif root == "Liabilities":
                (buckets["lt"] if cat_of(a) in LONGTERM_LIAB else buckets["cl"])[cat_of(a)][biz] += -v
            elif root == "Equity":
                buckets["eq"][cat_of(a)][biz] += -v
            else:
                ni[biz] += -v
    def col_sum(c):
        s = abs(ni.get(c, Decimal(0)))
        for b in buckets.values():
            for cmap in b.values(): s += abs(cmap.get(c, Decimal(0)))
        return s
    cols = biz_order(c for c in cols if col_sum(c) >= Z)
    return cols, buckets, ni

def bs_bybiz_html(cols, b, ni, asof):
    hdr = "".join(f"<th>{e}</th>" for e in cols) + "<th>Total</th>"
    R = []
    def cells(cmap):
        return ("".join(f'<td class="num">{money(cmap.get(e, 0))}</td>' for e in cols)
                + f'<td class="num">{money(sum(cmap.values()))}</td>')
    def esum(*bucket_names):
        out = defaultdict(Decimal)
        for bn in bucket_names:
            for cmap in b[bn].values():
                for e, v in cmap.items(): out[e] += v
        return out
    def sec(title, bucket, extra_rows=()):
        cats = sorted(bucket.keys(), key=order)
        if not cats and not extra_rows: return
        R.append(f'<tr class="sec"><td>{title}</td>' + "".join("<td></td>" for _ in range(len(cols) + 1)) + "</tr>")
        for c in cats:
            if all(abs(v) < Z for v in bucket[c].values()): continue
            R.append(f'<tr><td class="ind">{_lbl(c)}</td>{cells(bucket[c])}</tr>')
        for name, cmap in extra_rows:
            R.append(f'<tr><td class="ind">{name}</td>{cells(cmap)}</tr>')
    def row(title, cmap, cls):
        R.append(f'<tr class="{cls}"><td>{title}</td>{cells(cmap)}</tr>')
    sec("Current Assets", b["cur"]); row("Total Current Assets", esum("cur"), "sub")
    if b["fix"]: sec("Fixed Assets", b["fix"]); row("Total Fixed Assets", esum("fix"), "sub")
    ta = esum("cur", "fix"); row("TOTAL ASSETS", ta, "tot")
    sec("Current Liabilities", b["cl"]); row("Total Current Liabilities", esum("cl"), "sub")
    if b["lt"]: sec("Long-Term Liabilities", b["lt"]); row("Total Long-Term Liabilities", esum("lt"), "sub")
    row("Total Liabilities", esum("cl", "lt"), "sub")
    sec("Equity", b["eq"], extra_rows=[("Net Income (cumulative)", ni)])
    teq = esum("eq")
    for e, v in ni.items(): teq[e] += v
    row("Total Equity", teq, "tot")
    tle = defaultdict(Decimal)
    for src_ in (esum("cl", "lt"), teq):
        for e, v in src_.items(): tle[e] += v
    row("TOTAL LIABILITIES &amp; EQUITY", tle, "grand")
    chk = sum(ta.values()) - sum(tle.values())
    note = "" if abs(chk) < Decimal("0.01") else f'<div class="warn">Out of balance by {money(chk)}</div>'
    return (f'<h2>Balance Sheet by Business</h2><div class="period">As of {asof}</div>' + note +
            f'<table><tr><th>&nbsp;</th>{hdr}</tr>' + "".join(R) + "</table>")

def report_body(start, end, label, ents=None):
    """The four report sections as an HTML fragment (shared by CLI and the Fava extension)."""
    asof = (end or dt.date.today()).isoformat()
    p = compute_pnl(start, end, ents); bents, b = compute_bybiz(start, end, ents)
    bs = compute_bs(end or dt.date.today(), ents)
    bcols, bb, bni = compute_bs_bybiz(end or dt.date.today(), ents)
    return (f'{pnl_html(p, label)}{bybiz_html(bents, b, label)}'
            f'{wa_by_property_html(start, end, label, ents)}{bs_html(bs, asof)}'
            f'{bs_bybiz_html(bcols, bb, bni, asof)}'
            f'<div class="foot">Cash basis. Investment accounts marked to market; unrealized gains sit in Equity, '
            f'so they don\'t affect Net Income.</div>')

def build_html(period):
    start, end, label = parse_period(period)
    return (f'<!doctype html><meta charset="utf-8"><title>Beancount Books — {label}</title><style>{CSS}</style>'
            f'<h1>Beancount Books</h1><div class="co">QuickBooks-format statements · generated from the Beancount ledger</div>'
            + report_body(start, end, label))

# ---------------- Excel ----------------
def build_workbook(start, end, label, ents=None):
    from openpyxl import Workbook
    from openpyxl.styles import Font, Border, Side, Alignment
    asof = (end or dt.date.today()).isoformat()
    ents_filter_holder = [ents]
    p = compute_pnl(start, end, ents); bents, b = compute_bybiz(start, end, ents); bs = compute_bs(end or dt.date.today(), ents)
    ents = bents
    NUM = '#,##0.00;(#,##0.00)'
    bold = Font(bold=True); big = Font(bold=True, size=13)
    top = Border(top=Side(style="thin")); dbl = Border(top=Side(style="double"))
    wb = Workbook()
    def money_cell(ws, r, c, v, b_=False, bd=None):
        cell = ws.cell(row=r, column=c, value=float(v)); cell.number_format = NUM
        if b_: cell.font = bold
        if bd: cell.border = bd
        return cell
    # --- P&L ---
    ws = wb.active; ws.title = "P&L"; r = 1
    ws.cell(r,1,"Beancount Books — Profit & Loss").font = big; r+=1
    ws.cell(r,1,label); r+=2
    def pl_sec(title, rows, subtotal):
        nonlocal r
        ws.cell(r,1,title).font = bold; r+=1
        for k,v in rows: ws.cell(r,2,prettify(k)); money_cell(ws,r,3,v); r+=1
        ws.cell(r,2,f"Total {title}").font=bold; money_cell(ws,r,3,subtotal,True,top); r+=1
    pl_sec("Income", p["income"], p["ti"])
    if p["cogs"]: pl_sec("Cost of Goods Sold", p["cogs"], p["tc"])
    ws.cell(r,1,"Gross Profit").font=bold; money_cell(ws,r,3,p["gross"],True,top); r+=2
    pl_sec("Expenses", p["opex"], p["top"])
    ws.cell(r,1,"Net Operating Income").font=bold; money_cell(ws,r,3,p["noi"],True,top); r+=2
    if p["oinc"]: pl_sec("Other Income", p["oinc"], p["toi"])
    if p["oexp"]: pl_sec("Other Expenses", p["oexp"], p["toe"])
    ws.cell(r,1,"Net Income").font=big; money_cell(ws,r,3,p["net"],True,dbl)
    ws.column_dimensions['A'].width=26; ws.column_dimensions['B'].width=32; ws.column_dimensions['C'].width=16
    # --- P&L by Business ---
    wb2 = wb.create_sheet("P&L by Business"); ws=wb2; r=1
    ws.cell(r,1,"Profit & Loss by Business").font=big; r+=1; ws.cell(r,1,label); r+=2
    ws.cell(r,1,"").font=bold
    for i,e in enumerate(ents): c=ws.cell(r,2+i,e); c.font=bold; c.alignment=Alignment(horizontal="right")
    tcol = 2+len(ents); ws.cell(r,tcol,"Total").font=bold; r+=1
    def esum(bucket):
        out=defaultdict(Decimal)
        for c in bucket:
            for e,v in bucket[c].items(): out[e]+=v
        return out
    def brow(label_, emap, style=None):
        nonlocal r
        cc=ws.cell(r,1,label_)
        if style: cc.font=bold
        for i,e in enumerate(ents): money_cell(ws,r,2+i,emap.get(e,0), bool(style), top if style else None)
        money_cell(ws,r,tcol,sum(emap.values()), bool(style), top if style else None); r+=1
    def sec(title,bucket):
        nonlocal r
        cats=sorted(bucket.keys(),key=order)
        if not any(abs(sum(bucket[c].values()))>=Z for c in cats): return
        ws.cell(r,1,title).font=bold; r+=1
        for c in cats:
            if abs(sum(bucket[c].values()))<Z: continue
            brow("  "+prettify(c), bucket[c])
    inc,cogs,opex=esum(b["income"]),esum(b["cogs"]),esum(b["opex"]); oinc,oexp=esum(b["oinc"]),esum(b["oexp"])
    gross={e:inc.get(e,Decimal(0))-cogs.get(e,Decimal(0)) for e in ents}
    noi={e:gross[e]-opex.get(e,Decimal(0)) for e in ents}
    net={e:noi[e]+oinc.get(e,Decimal(0))-oexp.get(e,Decimal(0)) for e in ents}
    sec("Income",b["income"]); brow("Total Income",inc,1)
    if any(cogs.values()): sec("Cost of Goods Sold",b["cogs"]); brow("Total COGS",cogs,1)
    brow("Gross Profit",gross,1)
    sec("Expenses",b["opex"]); brow("Total Expenses",opex,1)
    brow("Net Operating Income",noi,1)
    if any(oinc.values()): sec("Other Income",b["oinc"]); brow("Total Other Income",oinc,1)
    if any(oexp.values()): sec("Other Expenses",b["oexp"]); brow("Total Other Expenses",oexp,1)
    brow("Net Income",net,1)
    ws.column_dimensions['A'].width=30
    for i in range(len(ents)+1): ws.column_dimensions[chr(66+i)].width=15
    # --- Balance Sheet ---
    wb3=wb.create_sheet("Balance Sheet"); ws=wb3; r=1
    ws.cell(r,1,"Balance Sheet").font=big; r+=1; ws.cell(r,1,f"As of {asof}"); r+=2
    def bs_blk(title,rows,subtotal):
        nonlocal r
        ws.cell(r,1,title).font=bold; r+=1
        for k,v in rows: ws.cell(r,2,prettify(k)); money_cell(ws,r,3,v); r+=1
        ws.cell(r,2,f"Total {title}").font=bold; money_cell(ws,r,3,subtotal,True,top); r+=1
    bs_blk("Current Assets",bs["cur"],bs["tcur"]); bs_blk("Fixed Assets",bs["fix"],bs["tfix"])
    ws.cell(r,1,"TOTAL ASSETS").font=bold; money_cell(ws,r,3,bs["ta"],True,top); r+=2
    bs_blk("Current Liabilities",bs["cl"],bs["tcl"])
    if bs["lt"]: bs_blk("Long-Term Liabilities",bs["lt"],bs["tlt"])
    ws.cell(r,2,"Total Liabilities").font=bold; money_cell(ws,r,3,bs["tl"],True,top); r+=1
    ws.cell(r,1,"Equity").font=bold; r+=1
    for k,v in bs["eq"]: ws.cell(r,2,prettify(k)); money_cell(ws,r,3,v); r+=1
    ws.cell(r,2,"Net Income"); money_cell(ws,r,3,bs["ni"]); r+=1
    ws.cell(r,2,"Total Equity").font=bold; money_cell(ws,r,3,bs["teq"],True,top); r+=1
    ws.cell(r,1,"TOTAL LIABILITIES & EQUITY").font=big; money_cell(ws,r,3,bs["tl"]+bs["teq"],True,dbl)
    ws.column_dimensions['A'].width=26; ws.column_dimensions['B'].width=32; ws.column_dimensions['C'].width=16
    # --- Balance Sheet by Business ---
    bcols, bb, bni = compute_bs_bybiz(end or dt.date.today(), ents_filter_holder[0])
    wb4 = wb.create_sheet("BS by Business"); ws = wb4; r = 1
    ws.cell(r,1,"Balance Sheet by Business").font=big; r+=1; ws.cell(r,1,f"As of {asof}"); r+=2
    for i,e in enumerate(bcols): c=ws.cell(r,2+i,e); c.font=bold; c.alignment=Alignment(horizontal="right")
    btcol = 2+len(bcols); ws.cell(r,btcol,"Total").font=bold; r+=1
    def b_row(label_, cmap, style=None):
        nonlocal r
        cc=ws.cell(r,1,label_)
        if style: cc.font=bold
        for i,e in enumerate(bcols): money_cell(ws,r,2+i,cmap.get(e,0), bool(style), top if style else None)
        money_cell(ws,r,btcol,sum(cmap.values()), bool(style), top if style else None); r+=1
    def b_esum(*names):
        out=defaultdict(Decimal)
        for n in names:
            for cmap in bb[n].values():
                for e,v in cmap.items(): out[e]+=v
        return out
    def b_sec(title,bucket):
        nonlocal r
        if not bucket: return
        ws.cell(r,1,title).font=bold; r+=1
        for c in sorted(bucket.keys(), key=order):
            if all(abs(v)<Z for v in bucket[c].values()): continue
            b_row("  "+prettify(c), bucket[c])
    b_sec("Current Assets", bb["cur"]); b_row("Total Current Assets", b_esum("cur"), 1)
    b_sec("Fixed Assets", bb["fix"])
    b_row("TOTAL ASSETS", b_esum("cur","fix"), 1); r+=1
    b_sec("Current Liabilities", bb["cl"]); b_sec("Long-Term Liabilities", bb["lt"])
    b_row("Total Liabilities", b_esum("cl","lt"), 1); r+=1
    b_sec("Equity", bb["eq"]); b_row("  Net Income (cumulative)", bni)
    teq = b_esum("eq")
    for e,v in bni.items(): teq[e]+=v
    b_row("Total Equity", teq, 1)
    tle = defaultdict(Decimal)
    for m in (b_esum("cl","lt"), teq):
        for e,v in m.items(): tle[e]+=v
    b_row("TOTAL LIABILITIES & EQUITY", tle, 1)
    ws.column_dimensions['A'].width=30
    for i in range(len(bcols)+1): ws.column_dimensions[chr(66+i)].width=15
    return wb

def build_xlsx(period, path):
    start, end, label = parse_period(period)
    wb = build_workbook(start, end, label)
    wb.save(path); return path


def build_csv_zip(start, end, label, ents=None):
    """The four reports as CSVs in a zip (pure stdlib — no openpyxl needed).
    Returns bytes."""
    import csv as _csv, io as _io, zipfile as _zip
    asof = (end or dt.date.today()).isoformat()
    p = compute_pnl(start, end, ents); bents, b = compute_bybiz(start, end, ents)
    bs = compute_bs(end or dt.date.today(), ents)
    bcols, bb, bni = compute_bs_bybiz(end or dt.date.today(), ents)

    def render(rows):
        buf = _io.StringIO(); w = _csv.writer(buf)
        for row in rows: w.writerow(row)
        return buf.getvalue()

    # --- P&L ---
    r1 = [["Beancount Books - Profit & Loss", label], []]
    def sec1(title, rows, subtotal):
        r1.append([title])
        for k, v in rows: r1.append(["", prettify(k), f"{v:.2f}"])
        r1.append(["", f"Total {title}", f"{subtotal:.2f}"])
    sec1("Income", p["income"], p["ti"])
    if p["cogs"]: sec1("Cost of Goods Sold", p["cogs"], p["tc"])
    r1.append(["Gross Profit", "", f"{p['gross']:.2f}"])
    sec1("Expenses", p["opex"], p["top"])
    r1.append(["Net Operating Income", "", f"{p['noi']:.2f}"])
    if p["oinc"]: sec1("Other Income", p["oinc"], p["toi"])
    if p["oexp"]: sec1("Other Expenses", p["oexp"], p["toe"])
    r1.append(["Net Income", "", f"{p['net']:.2f}"])

    # --- P&L by Business ---
    def esum(bucket):
        out = defaultdict(Decimal)
        for c in bucket:
            for e, v in bucket[c].items(): out[e] += v
        return out
    r2 = [["Profit & Loss by Business", label], [],
          [""] + list(bents) + ["Total"]]
    def brow2(name, emap):
        r2.append([name] + [f"{emap.get(e, 0):.2f}" for e in bents] + [f"{sum(emap.values()):.2f}"])
    def sec2(title, bucket):
        cats = sorted(bucket.keys(), key=order)
        if not any(abs(sum(bucket[c].values())) >= Z for c in cats): return
        r2.append([title])
        for c in cats:
            if abs(sum(bucket[c].values())) < Z: continue
            brow2("  " + prettify(c), bucket[c])
    inc, cogs, opex = esum(b["income"]), esum(b["cogs"]), esum(b["opex"])
    oinc, oexp = esum(b["oinc"]), esum(b["oexp"])
    gross = {e: inc.get(e, Decimal(0)) - cogs.get(e, Decimal(0)) for e in bents}
    noi = {e: gross[e] - opex.get(e, Decimal(0)) for e in bents}
    net = {e: noi[e] + oinc.get(e, Decimal(0)) - oexp.get(e, Decimal(0)) for e in bents}
    sec2("Income", b["income"]); brow2("Total Income", inc)
    if any(cogs.values()): sec2("Cost of Goods Sold", b["cogs"]); brow2("Total COGS", cogs)
    brow2("Gross Profit", gross)
    sec2("Expenses", b["opex"]); brow2("Total Expenses", opex)
    brow2("Net Operating Income", noi)
    if any(oinc.values()): sec2("Other Income", b["oinc"]); brow2("Total Other Income", oinc)
    if any(oexp.values()): sec2("Other Expenses", b["oexp"]); brow2("Total Other Expenses", oexp)
    brow2("Net Income", net)

    # --- Balance Sheet ---
    r3 = [["Balance Sheet", f"As of {asof}"], []]
    def blk3(title, rows, subtotal):
        r3.append([title])
        for k, v in rows: r3.append(["", prettify(k), f"{v:.2f}"])
        r3.append(["", f"Total {title}", f"{subtotal:.2f}"])
    blk3("Current Assets", bs["cur"], bs["tcur"]); blk3("Fixed Assets", bs["fix"], bs["tfix"])
    r3.append(["TOTAL ASSETS", "", f"{bs['ta']:.2f}"])
    blk3("Current Liabilities", bs["cl"], bs["tcl"])
    if bs["lt"]: blk3("Long-Term Liabilities", bs["lt"], bs["tlt"])
    r3.append(["Total Liabilities", "", f"{bs['tl']:.2f}"])
    r3.append(["Equity"])
    for k, v in bs["eq"]: r3.append(["", prettify(k), f"{v:.2f}"])
    r3.append(["", "Net Income", f"{bs['ni']:.2f}"])
    r3.append(["", "Total Equity", f"{bs['teq']:.2f}"])
    r3.append(["TOTAL LIABILITIES & EQUITY", "", f"{bs['tl'] + bs['teq']:.2f}"])

    # --- BS by Business ---
    r4 = [["Balance Sheet by Business", f"As of {asof}"], [],
          [""] + list(bcols) + ["Total"]]
    def brow4(name, cmap):
        r4.append([name] + [f"{cmap.get(e, 0):.2f}" for e in bcols] + [f"{sum(cmap.values()):.2f}"])
    def besum(*names):
        out = defaultdict(Decimal)
        for n in names:
            for cmap in bb[n].values():
                for e, v in cmap.items(): out[e] += v
        return out
    def bsec4(title, bucket):
        if not bucket: return
        r4.append([title])
        for c in sorted(bucket.keys(), key=order):
            if all(abs(v) < Z for v in bucket[c].values()): continue
            brow4("  " + prettify(c), bucket[c])
    bsec4("Current Assets", bb["cur"]); brow4("Total Current Assets", besum("cur"))
    bsec4("Fixed Assets", bb["fix"])
    brow4("TOTAL ASSETS", besum("cur", "fix"))
    bsec4("Current Liabilities", bb["cl"]); bsec4("Long-Term Liabilities", bb["lt"])
    brow4("Total Liabilities", besum("cl", "lt"))
    bsec4("Equity", bb["eq"]); brow4("  Net Income (cumulative)", bni)
    teq = besum("eq")
    for e, v in bni.items(): teq[e] += v
    brow4("Total Equity", teq)
    tle = defaultdict(Decimal)
    for m in (besum("cl", "lt"), teq):
        for e, v in m.items(): tle[e] += v
    brow4("TOTAL LIABILITIES & EQUITY", tle)

    zbuf = _io.BytesIO()
    with _zip.ZipFile(zbuf, "w", _zip.ZIP_DEFLATED) as zf:
        zf.writestr("pnl.csv", render(r1))
        zf.writestr("pnl_by_business.csv", render(r2))
        zf.writestr("balance_sheet.csv", render(r3))
        zf.writestr("bs_by_business.csv", render(r4))
    return zbuf.getvalue()

# ---------------- PDF (Chromium headless) ----------------
def build_pdf(html_str, path):
    tmp = path + ".src.html"; open(tmp, "w").write(html_str)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page(); pg.goto("file://" + os.path.abspath(tmp))
        pg.pdf(path=path, format="Letter", margin={"top":"0.5in","bottom":"0.5in","left":"0.5in","right":"0.5in"}, print_background=True)
        b.close()
    os.remove(tmp); return path

def main():
    a = sys.argv[1:]
    period = a[a.index("--period")+1] if "--period" in a else "2025"
    out    = a[a.index("--out")+1]    if "--out"    in a else f"reports/qb_{period}"
    fmts   = (a[a.index("--format")+1] if "--format" in a else "html").split(",")
    stem = re.sub(r"\.(html|pdf|xlsx)$", "", out)
    os.makedirs(os.path.dirname(stem) or ".", exist_ok=True)
    html = build_html(period)
    made = []
    if "html" in fmts: open(stem+".html","w").write(html); made.append(stem+".html")
    if "pdf"  in fmts: build_pdf(html, stem+".pdf"); made.append(stem+".pdf")
    if "xlsx" in fmts: build_xlsx(period, stem+".xlsx"); made.append(stem+".xlsx")
    net = compute_pnl(*parse_period(period)[:2])["net"]
    print(f"period {period}: Net Income {money(net)} — wrote {', '.join(made)}")

if __name__ == "__main__":
    main()
