"""Per-property real-estate metrics for the Rental Holdings portfolio.

Computed from the same by-business P&L machinery as the QB reports
(qb_reports.compute_bybiz), so every dollar ties to the books.

Conventions (documented in the report footnotes):
- Properties: 100 Main St. (4 units), 102 Main St. (4 units),
  200 Oak Ave (5 units).
- The shared "100/102" column is split 50/50 between the two buildings.
- Entity-level costs (the "Rental Holdings, LLC" column: bank fees, the rent portal,
  state filings, tax prep, etc.) are allocated pro-rata by rent collected.
- NOI excludes financing costs (InterestExpense, BanksChargesFinanceCharges)
  and non-operating noise; they are shown separately in cash flow.
- Cost basis comes from the books' fixed-asset accounts (building + land split
  50/50 between 1111 and 1113, plus each property's improvements/furniture).
- Market values are optional `custom "property-value"` directives in
  main.beancount, e.g.:
      2026-01-01 custom "property-value" "200 Oak Ave" 1250000 USD
  The latest directive on or before the report year-end is used. With no
  directive, cap rate falls back to cost basis (labelled as such).
- The rentals are currently unlevered, so unlevered cash-on-cash (on cost)
  equals cap-on-cost; the rows will diverge if a mortgage ever appears.
"""
import datetime as dt
from decimal import Decimal
from collections import defaultdict

import qb_reports as qr

PROPS = ["100 Main St.", "102 Main St.", "200 Oak Ave"]
SHARED = "100/102"
ENTITY = "Rental Holdings, LLC"
UNITS = {"100 Main St.": 4, "102 Main St.": 4, "200 Oak Ave": 5}
# 2026 scheduled rents/mo from the the rent portal coupons report (for economic occupancy)
SCHEDULED_2026 = {"100 Main St.": 5000, "102 Main St.": 5000, "200 Oak Ave": 7500}

FINANCING = {"InterestExpense", "BanksChargesFinanceCharges"}
NON_OPERATING = FINANCING | {"AskMyAccountant"}

ZERO = Decimal(0)


def _cost_basis(entries=None):
    """Book cost per property from the fixed-asset accounts."""
    from beancount.core import data as D
    ents = entries if entries is not None else qr.entries
    bal = defaultdict(Decimal)
    for e in ents:
        if isinstance(e, D.Transaction):
            for p in e.postings:
                a = p.account
                if a.startswith("Assets:RentalCo") and p.units is not None:
                    bal[a] += p.units.number
    shared = bal["Assets:RentalCo:BuildingRentalCo"] + \
             bal["Assets:RentalCo:LandRentalCo"]
    return {
        "100 Main St.": shared / 2 +
            bal["Assets:RentalCo:LeaseholdImprovements100MainSt"],
        "102 Main St.": shared / 2 +
            bal["Assets:RentalCo:LeaseholdImprovements102MainSt"],
        "200 Oak Ave": bal["Assets:RentalCo:200OakAve"] +
            bal["Assets:RentalCo:LeaseholdImprovements200Oak"] +
            bal["Assets:RentalCo:FixedAssetFurniture200OakAve"],
    }


def _market_values(entries, asof):
    """Latest custom "property-value" directive per property on/before asof."""
    from beancount.core import data as D
    vals = {}
    for e in entries:
        if isinstance(e, D.Custom) and e.type == "property-value" and e.date <= asof:
            if len(e.values) >= 2:
                prop = e.values[0].value
                amt = e.values[1].value
                num = getattr(amt, "number", amt)
                vals[prop] = (Decimal(str(num)), e.date)
    return vals


def year_metrics(year, entries=None, ents_for_period=None):
    """Full metric set for one calendar year. Returns dict per property + notes."""
    start, end = dt.date(year, 1, 1), dt.date(year, 12, 31)
    cols, sec = qr.compute_bybiz(start, end, ents=ents_for_period)

    # months of data in the year (for annualizing a partial current year)
    today = dt.date.today()
    months = 12 if year < today.year else max(1, today.month - (0 if today.day > 25 else 1))
    ann = Decimal(12) / Decimal(months)

    def col(section, cat_filter=None):
        out = defaultdict(Decimal)
        for cat, bybiz in sec[section].items():
            if cat_filter and not cat_filter(cat):
                continue
            for biz, v in bybiz.items():
                out[biz] += v
        return out

    rent = defaultdict(Decimal)
    other_inc = defaultdict(Decimal)
    for cat, bybiz in sec["income"].items():
        for biz, v in bybiz.items():
            (rent if cat == "Rents" else other_inc)[biz] += v
    opex = col("opex", lambda c: c not in NON_OPERATING)
    fin = col("opex", lambda c: c in FINANCING)

    # fold shared 50/50 into the two buildings
    def fold(d):
        s = d.pop(SHARED, ZERO)
        d["100 Main St."] += s / 2
        d["102 Main St."] += s / 2
        return d
    rent, other_inc, opex, fin = fold(rent), fold(other_inc), fold(opex), fold(fin)

    # allocate entity-level opex pro-rata by rent
    entity_opex = opex.pop(ENTITY, ZERO)
    entity_fin = fin.pop(ENTITY, ZERO)
    total_rent = sum(rent[p] for p in PROPS) or Decimal(1)
    alloc = {p: entity_opex * rent[p] / total_rent for p in PROPS}

    basis = _cost_basis(entries)
    mkt = _market_values(entries if entries is not None else qr.entries, end)

    rows = {}
    for p in PROPS:
        gross = rent[p] + other_inc[p]
        direct = opex.get(p, ZERO)
        noi = gross - direct - alloc[p]
        noi_ann = noi * ann
        cash_flow = noi - (fin.get(p, ZERO) + entity_fin * rent[p] / total_rent)
        cost = basis[p]
        mv = mkt.get(p)
        sched = SCHEDULED_2026.get(p) if year >= 2026 else None
        rows[p] = {
            "units": UNITS[p],
            "rent": rent[p], "other_income": other_inc[p],
            "opex_direct": direct, "opex_alloc": alloc[p],
            "opex_ratio": (direct + alloc[p]) / gross if gross else None,
            "noi": noi, "noi_ann": noi_ann,
            "noi_per_unit_mo": noi_ann / UNITS[p] / 12,
            "cash_flow": cash_flow, "cash_flow_ann": cash_flow * ann,
            "cost_basis": cost,
            "cap_on_cost": noi_ann / cost if cost else None,
            "market_value": mv[0] if mv else None,
            "market_value_date": mv[1] if mv else None,
            "cap_on_market": (noi_ann / mv[0]) if mv else None,
            "coc": (cash_flow * ann) / cost if cost else None,  # unlevered, on cost
            "occupancy": (rent[p] / (Decimal(sched) * months)) if sched else None,
        }
    return {"year": year, "months": months, "annualized": months < 12, "rows": rows}


def all_years(entries=None):
    from beancount.core import data as D
    ents = entries if entries is not None else qr.entries
    years = sorted({e.date.year for e in ents if isinstance(e, D.Transaction)
                    and any("RentalCo" in p.account for p in e.postings)})
    return [y for y in years if y >= 2015]
