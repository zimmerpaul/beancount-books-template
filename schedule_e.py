#!/usr/bin/env python3
"""Generate yearly IRS Schedule E (Part I) worksheets per property.

Usage:  python3 schedule_e.py [out.xlsx]

One sheet per year (2015..current), properties in columns A/B/C like the form,
rows = Schedule E lines. Values come from the by-business P&L
(qb_reports.compute_bybiz): shared "100/102" costs split 50/50, entity-level
"Rental Holdings, LLC" costs allocated pro-rata by rent. Depreciation (line 18)
is left for the accountant - the books do not track it. Personal / non-rental
categories are excluded and listed on the Notes sheet.

This is a tax-prep WORKSHEET for the accountant, not a filing.
"""
import sys
import datetime as dt
from decimal import Decimal
from collections import defaultdict

import qb_reports as qr

PROPS = ["100 Main St.", "102 Main St.", "200 Oak Ave"]
SHARED, ENTITY = "100/102", "Rental Holdings, LLC"

# ledger category (leaf, possibly with subaccounts) -> Schedule E line
LINE_MAP = {
    "Promotional": 5,
    "AutoExpense": 6, "Travel": 6, "Transportation": 6, "Parking": 6,
    "CleaningMaintenance": 7, "Gardening": 7, "PestControl": 7, "Housecleaning": 7,
    "Insurance": 9, "InsuranceLiability": 9, "Homeowners": 9,
    "LegalProfessionalFees": 10, "TaxAccounting": 10,
    "CommissionsFees": 11,          # the PM management fees
    "InterestExpense": 13,
    "RepairMaintenance": 14, "SubcontractorsCos": 14,
    "Supplies": 15, "JobMaterials": 15,
    "PropertyTaxes": 16, "LicensesFees": 16, "Property": 16,
    "Utilities": 17,
    "DuesSubscriptions": 19, "BanksChargesFinanceCharges": 19,
    "PostageAndDelivery": 19, "Miscellaneous": 19, "MovingAndStorageExpense": 19,
    "OtherGeneralAndAdminExpenses": 19, "BooksReferences": 19,
    "ComputersElectronics": 19, "OfficeExpenses": 19, "AmazonPaypal": 19,
}
EXCLUDED = {  # non-rental / personal / review-only: never on Schedule E
    "Meals", "KidExpenses", "Gifts", "CharitableContributions", "IncomeTaxes",
    "CashWithdrawals", "AskMyAccountant", "EntertainmentRecreational",
    "PersonalCareClothing", "GroceriesDrugstores", "UnappliedCashBillPaymentExpense",
    "SideBizCard", "Bike", "CellPhone",
}
LINES = [
    (3,  "Rents received"),
    (5,  "Advertising"),
    (6,  "Auto and travel"),
    (7,  "Cleaning and maintenance"),
    (8,  "Commissions"),
    (9,  "Insurance"),
    (10, "Legal and other professional fees"),
    (11, "Management fees"),
    (12, "Mortgage interest paid to banks"),
    (13, "Other interest"),
    (14, "Repairs"),
    (15, "Supplies"),
    (16, "Taxes"),
    (17, "Utilities"),
    (18, "Depreciation expense or depletion"),
    (19, "Other"),
]


def leaf_of(cat):
    return cat.split(":")[0]


def year_schedule(year):
    """Returns (lines[lineno][prop] = Decimal, excluded[cat] = Decimal, other_detail)."""
    cols, sec = qr.compute_bybiz(dt.date(year, 1, 1), dt.date(year, 12, 31))
    out = defaultdict(lambda: defaultdict(Decimal))
    excl = defaultdict(Decimal)
    unmapped = defaultdict(Decimal)
    other_detail = defaultdict(lambda: defaultdict(Decimal))

    def fold(by):
        d = dict(by)
        s = d.pop(SHARED, Decimal(0))
        d["100 Main St."] = d.get("100 Main St.", Decimal(0)) + s / 2
        d["102 Main St."] = d.get("102 Main St.", Decimal(0)) + s / 2
        return d

    # income -> line 3
    rent_by = defaultdict(Decimal)
    for cat, by in sec["income"].items():
        for biz, v in fold(by).items():
            if biz in PROPS:
                out[3][biz] += v
                rent_by[biz] += v
            elif biz == ENTITY:
                rent_by["__entity__"] += v  # entity-level income spread below
    # allocation weights: pro-rata by classed rents; in early years with no
    # per-property classes (everything in the entity column), equal split
    # across the properties that existed (200 Oak purchased Feb 2018)
    exists = [p for p in PROPS if year >= 2018 or p != "200 Oak Ave"]
    total_rent = sum(out[3][p] for p in PROPS)
    if total_rent > 0:
        weights = {p: out[3][p] / total_rent for p in PROPS}
    else:
        weights = {p: (Decimal(1) / len(exists) if p in exists else Decimal(0)) for p in PROPS}
    ent_inc = rent_by.pop("__entity__", Decimal(0))
    for p in PROPS:
        out[3][p] += ent_inc * weights[p]

    # expenses
    ent_by_line = defaultdict(Decimal)
    for section in ("opex", "oexp", "cogs"):
        for cat, by in sec[section].items():
            leaf = leaf_of(cat)
            line = LINE_MAP.get(leaf)
            for biz, v in fold(by).items():
                if line is None:
                    if leaf in EXCLUDED or any(cat.startswith(x) for x in EXCLUDED):
                        if biz in PROPS or biz == ENTITY:
                            excl[cat] += v
                        continue
                    line19 = 19
                    if biz in PROPS:
                        out[line19][biz] += v
                        other_detail[cat][biz] += v
                        unmapped[cat] += v
                    elif biz == ENTITY:
                        ent_by_line[line19] += v
                        unmapped[cat] += v
                    continue
                if biz in PROPS:
                    out[line][biz] += v
                    if line == 19:
                        other_detail[cat][biz] += v
                elif biz == ENTITY:
                    ent_by_line[line] += v
    # allocate entity-level expenses using the same weights
    for line, amt in ent_by_line.items():
        for p in PROPS:
            out[line][p] += amt * weights[p]
    return out, excl, unmapped


def build(out_path):
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    wb = openpyxl.Workbook()
    ARIAL = "Arial"
    bold = Font(name=ARIAL, bold=True)
    norm = Font(name=ARIAL)
    money = "#,##0;(#,##0);-"
    yellow = PatternFill("solid", fgColor="FFFF00")
    thin = Border(bottom=Side(style="thin", color="DDDDDD"))

    years = [y for y in range(2015, dt.date.today().year + 1)]
    notes_rows = []

    readme = wb.active
    readme.title = "README"
    txt = [
        ("Schedule E worksheets — Rental Holdings, LLC", True),
        (f"Generated from Beancount Books ledger, {dt.date.today()}. Worksheet for the accountant, NOT a filing.", False),
        ("", False),
        ("One sheet per year; property columns A/B/C as on Form 1040 Schedule E Part I.", False),
        ("Shared 100/102 costs split 50/50. Entity-level LLC costs (bank fees, the rent portal,", False),
        ("state filings, tax prep) allocated pro-rata by rents received.", False),
        ("YELLOW cells (line 18, Depreciation) are for the accountant to fill in —", False),
        ("the books do not track depreciation. Example format: 12,345", False),
        ("Personal/non-rental categories are excluded; see the Notes sheet.", False),
        (f"Current year ({years[-1]}) is year-to-date, not annualized.", False),
    ]
    for i, (t, b) in enumerate(txt, 1):
        c = readme.cell(row=i, column=1, value=t)
        c.font = bold if b else norm
    readme.column_dimensions["A"].width = 95

    for year in years:
        lines, excl, unmapped = year_schedule(year)
        ws = wb.create_sheet(str(year))
        ws.cell(row=1, column=1, value=f"Schedule E (Part I) worksheet — {year}"
                + (" — YTD" if year == years[-1] and dt.date.today().month <= 12 else "")).font = bold
        hdr = ["Line", "Description"] + ["A: " + PROPS[0], "B: " + PROPS[1], "C: " + PROPS[2], "Total"]
        for j, h in enumerate(hdr, 1):
            c = ws.cell(row=3, column=j, value=h)
            c.font = bold
            c.alignment = Alignment(horizontal="right" if j > 2 else "left")
        r = 4
        first_data, exp_rows = r, []
        for ln, label in LINES:
            ws.cell(row=r, column=1, value=ln).font = norm
            ws.cell(row=r, column=2, value=label).font = norm
            for j, p in enumerate(PROPS, 3):
                v = lines.get(ln, {}).get(p, Decimal(0))
                c = ws.cell(row=r, column=j)
                if ln == 18:
                    c.fill = yellow  # accountant fills depreciation
                else:
                    c.value = round(float(v), 2) if v else 0
                c.font = norm
                c.number_format = money
                c.border = thin
            tc = ws.cell(row=r, column=6, value=f"=SUM(C{r}:E{r})")
            tc.font = norm
            tc.number_format = money
            tc.border = thin
            if ln >= 5:
                exp_rows.append(r)
            if ln == 3:
                income_row = r
            r += 1
        # line 20/21 with formulas
        ws.cell(row=r, column=1, value=20).font = norm
        ws.cell(row=r, column=2, value="Total expenses (lines 5–19)").font = bold
        for j in range(3, 7):
            col = chr(64 + j)
            c = ws.cell(row=r, column=j, value=f"=SUM({col}{exp_rows[0]}:{col}{exp_rows[-1]})")
            c.font = bold
            c.number_format = money
        r += 1
        ws.cell(row=r, column=1, value=21).font = norm
        ws.cell(row=r, column=2, value="Income or (loss): line 3 minus line 20").font = bold
        for j in range(3, 7):
            col = chr(64 + j)
            c = ws.cell(row=r, column=j, value=f"={col}{income_row}-{col}{r-1}")
            c.font = bold
            c.number_format = money
        ws.column_dimensions["A"].width = 6
        ws.column_dimensions["B"].width = 36
        for col in "CDEF":
            ws.column_dimensions[col].width = 17
        for cat, v in sorted(excl.items(), key=lambda kv: -kv[1]):
            if abs(v) > 0.005:
                notes_rows.append((year, "excluded (personal/non-rental)", cat, float(v)))
        for cat, v in sorted(unmapped.items(), key=lambda kv: -kv[1]):
            if abs(v) > 0.005:
                notes_rows.append((year, "unmapped -> line 19 Other (review)", cat, float(v)))

    ns = wb.create_sheet("Notes")
    for j, h in enumerate(["Year", "Treatment", "Ledger category", "Amount"], 1):
        ns.cell(row=1, column=j, value=h).font = bold
    for i, (y, t, cat, v) in enumerate(notes_rows, 2):
        ns.cell(row=i, column=1, value=y).font = norm
        ns.cell(row=i, column=2, value=t).font = norm
        ns.cell(row=i, column=3, value=cat).font = norm
        c = ns.cell(row=i, column=4, value=v)
        c.font = norm
        c.number_format = money
    ns.column_dimensions["B"].width = 34
    ns.column_dimensions["C"].width = 42
    ns.column_dimensions["D"].width = 14
    wb.save(out_path)
    return out_path


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "reports/Schedule_E_worksheets.xlsx"
    import os
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    print(build(out))
