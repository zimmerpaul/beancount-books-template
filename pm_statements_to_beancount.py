#!/usr/bin/env python3
"""
Parse Property Manager monthly owner statements (one .xlsx per property,
one tab per door) into Beancount, grossing up the net owner disbursement into
gross rent + itemized expenses. The net offsets a clearing account
(Assets:RentalCo:PMClearing) that the bank feed's the PM deposits
also hit, so the two sides net to zero when cash arrives.

The workbooks are accretive (each month = full YTD), so this regenerates the
whole year from the latest file. Idempotent: overwrite books/pm_<year>.beancount.

Usage:
  python3 pm_statements_to_beancount.py --dir /path/to/statements --year 2026 --out books/pm_2026.beancount
"""
import sys, os, re, glob, calendar, datetime as dt
import openpyxl

ENTITY = "RentalCo"
CLEARING = f"Assets:{ENTITY}:PMClearing"
RENTS    = f"Income:{ENTITY}:Rents"
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}

def num(v):
    return float(v) if isinstance(v, (int, float)) else 0.0

def categorize(desc):
    d = desc.lower()
    if "mgmt fee" in d or "management" in d:                         return "CommissionsFees"
    if any(k in d for k in ["leasing","lease renewal","renewal leasing","tenant leasing"]): return "CommissionsFees"
    if any(k in d for k in ["nursery","lawn","landscap","garden","courtyard","hedge","mow"]): return "Gardening"
    if any(k in d for k in ["pest","termite","extermin"]):          return "PestControl"
    if any(k in d for k in ["water","sewer","electric","utilit","garbage","trash"]): return "Utilities"
    if "insurance" in d:                                            return "Insurance:Homeowners"
    if any(k in d for k in ["tax"]):                                return "PropertyTaxes"
    # default: repairs & maintenance (caulk, blinds, cleaning, plumbing, paint, appliance, etc.)
    return "RepairMaintenance"

def prop_name(fn, a1):
    base = re.sub(r"\s*\d{4}\s*$", "", str(a1 or "")).strip()
    return base or os.path.basename(fn)

def prop_tag(prop):
    """Beancount tag per property, so Fava and qb_reports can slice by building."""
    p = prop.lower()
    if "100" in p: return "100-main"
    if "102" in p: return "102-main"
    if "200" in p or "oak" in p: return "200-oak"
    return re.sub(r"[^a-z0-9]+", "-", p).strip("-")

def parse_sheet(ws, year):
    blocks, cur = [], None
    for r in range(1, ws.max_row + 1):
        a = str(ws.cell(r, 1).value or "").strip()
        al = a.lower()
        if al in MONTHS:
            if cur: blocks.append(cur)
            cur = {"m": MONTHS[al], "rent": 0.0, "date": None, "exp": [], "net": 0.0}
            continue
        if cur is None:
            continue
        if al.startswith("rent"):
            cur["rent"] = num(ws.cell(r, 3).value)
            b = ws.cell(r, 2).value
            cur["date"] = b if isinstance(b, dt.datetime) else None
        elif "paid to the owner" in al:
            cur["net"] = num(ws.cell(r, 7).value)
            blocks.append(cur); cur = None
        else:
            d = num(ws.cell(r, 4).value); e = num(ws.cell(r, 5).value); f = num(ws.cell(r, 6).value)
            if d: cur["exp"].append((a, d))
            if e: cur["exp"].append((a + " (credit)", -e))     # credits reduce expense/increase net
            if f: cur["exp"].append((a + " (owner-direct)", f))
    if cur: blocks.append(cur)
    return blocks

def q(s): return str(s or "").replace('"', "'").strip()

def main():
    a = sys.argv[1:]
    d   = a[a.index("--dir")+1]  if "--dir"  in a else "."
    year= int(a[a.index("--year")+1]) if "--year" in a else 2026
    out = a[a.index("--out")+1]  if "--out"  in a else f"books/pm_{year}.beancount"
    # Collect workbooks, skipping Excel lock files (~$...), and when several
    # files cover the SAME property (e.g. an original plus a "revised" copy),
    # keep only the newest by mtime — corrections supersede originals.
    candidates = [f for f in glob.glob(os.path.join(d, "*.xlsx"))
                  if not os.path.basename(f).startswith("~$")]
    by_prop = {}
    for f in sorted(candidates):
        try:
            wb0 = openpyxl.load_workbook(f, read_only=True, data_only=True)
            p0 = prop_name(f, wb0[wb0.sheetnames[0]].cell(1, 1).value)
            wb0.close()
        except Exception:
            print(f"  (skipping unreadable {os.path.basename(f)})")
            continue
        if p0 not in by_prop or os.path.getmtime(f) > os.path.getmtime(by_prop[p0]):
            by_prop[p0] = f
    files = sorted(by_prop.values())
    for p0, f in sorted(by_prop.items()):
        print(f"  using {os.path.basename(f)} for {p0}")
    lines = [f';; Property Manager owner statements -> gross-up entries ({year}).',
             ';; Net owner disbursement offsets Assets:RentalCo:PMClearing, which the',
             ';; bank feed\'s the PM Real deposits also hit -> clearing nets to zero.',
             ';; Generated from the accretive monthly workbooks; regenerate to refresh.', '']
    unknown = set(); ndoor = 0; ntxn = 0; grand_net = 0.0
    per_prop = {}
    for fn in files:
        wb = openpyxl.load_workbook(fn, data_only=True)
        prop = prop_name(fn, wb[wb.sheetnames[0]].cell(1, 1).value)
        for tab in wb.sheetnames:
            ndoor += 1
            door = f"{prop} #{tab}"
            for blk in parse_sheet(wb[tab], year):
                if abs(blk["rent"]) < 0.005 and not blk["exp"]:
                    continue
                # date at month-end so activity attributes to the statement month
                date = dt.date(year, blk["m"], calendar.monthrange(year, blk["m"])[1])
                # build postings
                post = [(CLEARING, round(blk["net"], 2))]
                if blk["rent"]: post.append((RENTS, -round(blk["rent"], 2)))
                for desc, amt in blk["exp"]:
                    cat = categorize(desc)
                    if cat == "RepairMaintenance" and not any(k in desc.lower() for k in
                        ["maint","repair","caulk","blind","clean","paint","plumb","appliance","install","replace",
                         "hvac","mildew","fix","rekey","lock","backflow","diagnostic","air control","estimate","key"]):
                        unknown.add(desc[:50])
                    post.append((f"Expenses:{ENTITY}:{cat}", round(amt, 2)))
                # balance check
                tot = round(sum(p[1] for p in post), 2)
                if abs(tot) >= 0.01:
                    post.append((f"Expenses:{ENTITY}:Miscellaneous", -tot))   # safety; should not trigger
                lines.append(f'{date} * "Property Manager" "{q(door)} — {calendar.month_name[blk["m"]]}" #{prop_tag(prop)}')
                for acct, amt in post:
                    lines.append(f'  {acct:44} {amt:>12.2f} USD')
                lines.append("")
                ntxn += 1
                per_prop[prop] = per_prop.get(prop, 0.0) + blk["net"]
                grand_net += blk["net"]
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    open(out, "w").write("\n".join(lines))
    print(f"wrote {out}: {ntxn} monthly entries across {ndoor} doors")
    for p, v in per_prop.items(): print(f"  {p:28} net YTD {v:,.2f}")
    print(f"  {'GRAND TOTAL net':28} {grand_net:,.2f}")
    if unknown:
        print("\nExpense descriptions defaulted to RepairMaintenance (verify):")
        for u in sorted(unknown): print(f"  - {u}")

if __name__ == "__main__":
    main()
