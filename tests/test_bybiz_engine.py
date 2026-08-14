"""business_of precedence + compute_bybiz aggregation on synthetic entries."""
import unittest, datetime as dt
from decimal import Decimal
from tests.ledger_fixture import ROOT
import qb_reports as qr
from beancount.core import data as D
from beancount.core.amount import Amount


def txn(date, postings, tags=frozenset(), payee="T"):
    ps = [D.Posting(acct, Amount(Decimal(str(n)), "USD"), None, None, None, meta or None)
          for acct, n, meta in postings]
    return D.Transaction({}, date, "*", payee, "", tags, frozenset(), ps)


class TestBusinessOf(unittest.TestCase):
    def test_metadata_beats_tag(self):
        e = txn(dt.date(2026,1,1),
                [("Expenses:RentalCo:RepairMaintenance", 10, {"business": "200 Oak Ave"})],
                tags=frozenset({"100-main"}))
        self.assertEqual(qr.business_of(e, e.postings[0]), "200 Oak Ave")

    def test_tag_beats_entity_default(self):
        e = txn(dt.date(2026,1,1),
                [("Expenses:RentalCo:RepairMaintenance", 10, None)],
                tags=frozenset({"102-main"}))
        self.assertEqual(qr.business_of(e, e.postings[0]), "102 Main St.")

    def test_entity_default(self):
        e = txn(dt.date(2026,1,1), [("Expenses:RentalCo:Supplies", 10, None)])
        self.assertEqual(qr.business_of(e, e.postings[0]), "Rental Holdings, LLC")

    def test_personal_default(self):
        e = txn(dt.date(2026,1,1), [("Expenses:Personal:Meals", 10, None)])
        self.assertEqual(qr.business_of(e, e.postings[0]), "Personal")


class TestComputeBybiz(unittest.TestCase):
    def test_income_and_opex_bucketed_by_business(self):
        ents = [
            txn(dt.date(2026,2,1), [("Assets:RentalCo:X", 100, None),
                                    ("Income:RentalCo:Rents", -100,
                                     {"business": "200 Oak Ave"})]),
            txn(dt.date(2026,2,2), [("Assets:RentalCo:X", -30, None),
                                    ("Expenses:RentalCo:RepairMaintenance", 30, None)],
                tags=frozenset({"100-main"})),
            txn(dt.date(2026,3,9), [("Assets:RentalCo:X", -5, None),
                                    ("Expenses:RentalCo:Utilities", 5, None)]),
        ]
        cols, sec = qr.compute_bybiz(dt.date(2026,1,1), dt.date(2026,12,31), ents=ents)
        self.assertEqual(sec["income"]["Rents"]["200 Oak Ave"], Decimal(100))
        self.assertEqual(sec["opex"]["RepairMaintenance"]["100 Main St."], Decimal(30))
        self.assertEqual(sec["opex"]["Utilities"]["Rental Holdings, LLC"], Decimal(5))

    def test_period_filter(self):
        ents = [txn(dt.date(2025,12,31), [("Assets:RentalCo:X", -7, None),
                                          ("Expenses:RentalCo:Utilities", 7, None)])]
        cols, sec = qr.compute_bybiz(dt.date(2026,1,1), dt.date(2026,12,31), ents=ents)
        self.assertNotIn("Utilities", sec["opex"])

    def test_not_specified_sorts_last(self):
        order = qr.biz_order(["Not specified", "100 Main St.", "Personal"])
        self.assertEqual(order[-1], "Not specified")


if __name__ == "__main__":
    unittest.main()
