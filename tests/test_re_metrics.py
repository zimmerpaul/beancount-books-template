"""re_metrics: allocation math on synthetic entries + real-ledger identities."""
import unittest, datetime as dt
from decimal import Decimal
from tests.ledger_fixture import ROOT
import re_metrics as rm
from beancount.core import data as D
from beancount.core.amount import Amount


def txn(date, postings, tags=frozenset()):
    ps = [D.Posting(a, Amount(Decimal(str(n)), "USD"), None, None, None, m or None)
          for a, n, m in postings]
    return D.Transaction({}, date, "*", "T", "", tags, frozenset(), ps)


def synthetic():
    """1111 rent 1000, 1113 rent 3000; shared opex 200 (splits 100/100);
    entity opex 400 (allocates 100/300 by rent); direct 1111 opex 50."""
    return [
        txn(dt.date(2025,1,1), [("Assets:RentalCo:X", 1000, None),
            ("Income:RentalCo:Rents", -1000, {"business": "100 Main St."})]),
        txn(dt.date(2025,1,1), [("Assets:RentalCo:X", 3000, None),
            ("Income:RentalCo:Rents", -3000, {"business": "102 Main St."})]),
        txn(dt.date(2025,2,1), [("Assets:RentalCo:X", -200, None),
            ("Expenses:RentalCo:RepairMaintenance", 200, {"business": "100/102"})]),
        txn(dt.date(2025,2,2), [("Assets:RentalCo:X", -400, None),
            ("Expenses:RentalCo:Supplies", 400, None)]),  # entity level
        txn(dt.date(2025,2,3), [("Assets:RentalCo:X", -50, None),
            ("Expenses:RentalCo:Gardening", 50, {"business": "100 Main St."})]),
    ]


class TestAllocation(unittest.TestCase):
    def setUp(self):
        self.r = rm.year_metrics(2025, entries=[], ents_for_period=synthetic())

    def test_shared_splits_50_50_and_entity_prorata(self):
        d = self.r["rows"]
        # 1111: direct 50 + shared 100 = 150 direct-bucket; alloc = 400*(1000/4000)=100
        self.assertEqual(d["100 Main St."]["opex_direct"], Decimal(150))
        self.assertEqual(d["100 Main St."]["opex_alloc"], Decimal(100))
        # 1113: shared 100; alloc 300
        self.assertEqual(d["102 Main St."]["opex_direct"], Decimal(100))
        self.assertEqual(d["102 Main St."]["opex_alloc"], Decimal(300))

    def test_noi_identity(self):
        for p in rm.PROPS:
            d = self.r["rows"][p]
            self.assertEqual(d["noi"],
                             d["rent"] + d["other_income"] - d["opex_direct"] - d["opex_alloc"])

    def test_financing_excluded_from_noi(self):
        ents = synthetic() + [txn(dt.date(2025,3,1),
            [("Assets:RentalCo:X", -60, None),
             ("Expenses:RentalCo:InterestExpense", 60, {"business": "100 Main St."})])]
        r2 = rm.year_metrics(2025, entries=[], ents_for_period=ents)
        d1, d2 = self.r["rows"]["100 Main St."], r2["rows"]["100 Main St."]
        self.assertEqual(d1["noi"], d2["noi"])                       # NOI unchanged
        self.assertEqual(d2["cash_flow"], d1["cash_flow"] - 60)      # cash flow hit


class TestMarketValues(unittest.TestCase):
    def test_latest_directive_on_or_before_asof_wins(self):
        from beancount import loader
        src = ('2025-01-01 custom "property-value" "200 Oak Ave" 900000 USD\n'
               '2026-01-01 custom "property-value" "200 Oak Ave" 1200000 USD\n')
        ents, _, _ = loader.load_string(src)
        v25 = rm._market_values(ents, dt.date(2025,12,31))
        v26 = rm._market_values(ents, dt.date(2026,12,31))
        self.assertEqual(v25["200 Oak Ave"][0], Decimal(900000))
        self.assertEqual(v26["200 Oak Ave"][0], Decimal(1200000))


if __name__ == "__main__":
    unittest.main()
