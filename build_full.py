#!/usr/bin/env python3
"""Build a full-history Beancount ledger (2015-2026) from the QuickBooks All-Dates export."""
import pandas as pd, re, os, json
from collections import defaultdict

BASE = os.environ.get("QB_EXPORT", "./qb_export/")   # folder holding Journal.xlsx + classification.json
OUT  = "books/full.beancount"
os.makedirs(os.path.dirname(OUT), exist_ok=True)

# ---- classification: from report structure, then parent-inherit, then patterns ----
cls = json.load(open(BASE+"classification.json"))   # 162 accounts -> root

def classify(acc):
    if acc in cls: return cls[acc]
    if ":" in acc:                                   # nested -> inherit parent
        parent = acc.split(":")[0]
        if parent in cls: return cls[parent]
    a = acc.lower()
    if any(k in a for k in ["checking","savings","acc#","acc #","ira","sep","brokerage","etrade","coinbase","paypal","bitcoin","vanguard"]):
        return "Assets"
    if any(k in a for k in ["mastercard","hsbc","barclays","mc ","mc[","visa","amex","citi","credit","loan payable","line"]):
        return "Liabilities"
    if "cost of goods" in a or "cogs" in a or "purchases" in a or "subcontractors" in a:
        return "Expenses"
    return "Expenses"

def entity_of_account(acc):
    a = acc.lower()
    if "consult co" in a or "consult co" in a: return "ConsultCo"
    if any(k in a for k in ["rentalco","rent portal","rental holdings","building - rentalco","land - rentalco",
                             "tenant security","example bank","1 home ave","100 main","102 main",
                             "200 oak","furniture - 200"]): return "RentalCo"
    if any(k in a for k in ["sidebiz","401k","capital contributions - sidebiz","owner's draw - sidebiz","shareholder"]): return "SideBiz"
    if "oldbiz" in a: return "OldBiz"
    return "Personal"

def comp(s):
    s = re.sub(r"\[.*?\]|\(.*?\)", "", s)
    out=[]
    for p in re.split(r":", s):
        p = re.sub(r"[&/#]", " ", p)
        words = re.findall(r"[A-Za-z0-9]+", p)
        if not words: continue
        c = "".join(w.capitalize() for w in words)
        if not (c[0].isupper() or c[0].isdigit()): c = "X"+c
        out.append(c)
    return ":".join(out) if out else "Misc"

def bean_account(acc, txn_entity):
    r = classify(acc)
    ent = entity_of_account(acc) if r in ("Assets","Liabilities","Equity") else (txn_entity or "Personal")
    name = acc
    if name.startswith("RentalCo Income:"): name = name.split(":",1)[1]
    return f"{r}:{ent}:{comp(name)}"

BANKISH = {a for a,r in cls.items() if r in ("Assets","Liabilities")}
def is_bankish(acc):
    if acc in BANKISH: return True
    return classify(acc) in ("Assets","Liabilities")

# ---- parse full journal ----
j = pd.read_excel(BASE+"Journal.xlsx", header=None, skiprows=5)
j.columns=["blank","date","txn_type","num","name","memo","account","debit","credit"]
txns=[]; cur=None
for _,r in j.iterrows():
    if pd.notna(r["date"]):
        if cur: txns.append(cur)
        cur={"date":r["date"],"type":r["txn_type"],"name":r["name"],"lines":[]}
    if cur is not None and pd.notna(r["account"]):
        d = r["debit"] if pd.notna(r["debit"]) else 0
        c = r["credit"] if pd.notna(r["credit"]) else 0
        cur["lines"].append({"account":str(r["account"]).strip(),
                             "amount":round(float(d)-float(c),2),
                             "memo": r["memo"] if pd.notna(r["memo"]) else ""})
if cur: txns.append(cur)

def txn_entity(t):
    for l in t["lines"]:
        if is_bankish(l["account"]): return entity_of_account(l["account"])
    if any("payroll" in l["account"].lower() or "401k" in l["account"].lower() for l in t["lines"]): return "SideBiz"
    return "Personal"

def dd(v):
    try: return pd.to_datetime(v).strftime("%Y-%m-%d")
    except: return "2015-01-01"

def q(x): return str(x).replace('"',"'").replace("\\","/").strip()

accts=set(); body=[]; mindate="2100-01-01"
for t in txns:
    ent=txn_entity(t); ls=[]; tot=0.0
    for l in t["lines"]:
        ba=bean_account(l["account"], ent); accts.add(ba); ls.append((ba,l["amount"])); tot+=l["amount"]
    if abs(tot)>0.005:
        ls.append((f"Equity:{ent}:Rounding", round(-tot,2))); accts.add(f"Equity:{ent}:Rounding")
    date=dd(t["date"]); mindate=min(mindate,date)
    payee=q(t["name"]) if pd.notna(t["name"]) and str(t["name"])!="nan" else ""
    memo=q(next((l["memo"] for l in t["lines"] if l["memo"]), ""))
    narr=q(t["type"])
    desc=f'"{payee}" "{narr}: {memo[:50]}"' if payee else f'"{narr}: {memo[:50]}"'
    body.append(f'{date} * {desc}')
    for ba,amt in ls:
        body.append(f'  {ba:58} {amt:>14.2f} USD')
    body.append('')

lines=[';; Full-history QuickBooks -> Beancount (2015-2026), double-entry, entity-tagged',
       'option "title" "Beancount Books (full history, from QuickBooks)"',
       'option "operating_currency" "USD"','']
for a in sorted(accts): lines.append(f'{mindate} open {a} USD')
lines.append(''); lines.extend(body)
open(OUT,"w").write("\n".join(lines))
print(f"wrote {OUT}: {len(txns)} transactions, {len(accts)} accounts, earliest {mindate}")
