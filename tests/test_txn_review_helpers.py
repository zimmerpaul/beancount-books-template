"""Unit tests for TxnReview's pure helpers (time parsing, rule derivation)."""
import unittest, datetime as dt
from tests.ledger_fixture import ROOT
import importlib.util, os

spec = importlib.util.spec_from_file_location(
    "fava_txn_review", os.path.join(ROOT, "books", "fava_txn_review.py"))
ftr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ftr)


class TestParseTime(unittest.TestCase):
    def test_year(self):
        self.assertEqual(ftr._parse_time("2026"), (dt.date(2026,1,1), dt.date(2026,12,31)))

    def test_month(self):
        self.assertEqual(ftr._parse_time("2026-04"), (dt.date(2026,4,1), dt.date(2026,4,30)))

    def test_december_month_end(self):
        self.assertEqual(ftr._parse_time("2025-12")[1], dt.date(2025,12,31))

    def test_range(self):
        lo, hi = ftr._parse_time("2026-04 - 2026-06")
        self.assertEqual((lo, hi), (dt.date(2026,4,1), dt.date(2026,6,30)))

    def test_full_dates(self):
        lo, hi = ftr._parse_time("2026-04-01 - 2026-06-15")
        self.assertEqual((lo, hi), (dt.date(2026,4,1), dt.date(2026,6,15)))

    def test_empty(self):
        self.assertEqual(ftr._parse_time(""), (None, None))


class TestDerivePattern(unittest.TestCase):
    def test_strips_store_numbers(self):
        self.assertEqual(ftr._derive_pattern("City Market #0428 ExampleBank"), "CITY MARKET")

    def test_keeps_ampersand_names(self):
        self.assertEqual(ftr._derive_pattern("Hog & The Hen Grand Jct"), "HOG & THE HEN GRAND JCT")

    def test_short_names_fall_through(self):
        self.assertEqual(ftr._derive_pattern("Spo"), "SPO")


if __name__ == "__main__":
    unittest.main()
