"""Unit tests for mcp_beancount's pure helpers (rules, parsing, keys)."""
import unittest
from tests.ledger_fixture import ROOT  # sets sys.path/cwd
import mcp_beancount as core


class TestNorm(unittest.TestCase):
    def test_punctuation_insensitive(self):
        self.assertEqual(core._norm("White's Plumbing #12"), "WHITESPLUMBING12")
        self.assertEqual(core._norm("  zelle:  recurring "), "ZELLERECURRING")

    def test_none_safe(self):
        self.assertEqual(core._norm(None), "")


class TestExpand(unittest.TestCase):
    def test_bare_leaf_expands_to_entity_expense(self):
        self.assertEqual(core._expand("Dining", "Joint"), "Expenses:Joint:Dining")

    def test_full_path_passthrough(self):
        self.assertEqual(core._expand("Equity:{e}:Transfers", "SideBiz"),
                         "Equity:SideBiz:Transfers")

    def test_root_account_untouched(self):
        self.assertEqual(core._expand("Assets:Personal:VanguardIndividualBrokerage", "X"),
                         "Assets:Personal:VanguardIndividualBrokerage")


SIMPLE_BLOCK = '''2026-05-18 * "Walgreens" "WALGREENS #9034          ARVADA       CO"
  sfid: "TRN-abc"
  Assets:Joint:JointChecking                             -3.01 USD
  Expenses:Joint:Household'''

MULTILEG_BLOCK = '''2026-04-30 * "Property Manager" "200 Oak Ave #1A" #200-oak
  Assets:RentalCo:PMClearing                 1580.00 USD
  Income:RentalCo:Rents                      -2000.00 USD
  Expenses:RentalCo:CommissionsFees            200.00 USD
  Expenses:RentalCo:Gardening                  220.00 USD'''


class TestParseBlock(unittest.TestCase):
    def test_simple_two_leg(self):
        t = core._parse_block(SIMPLE_BLOCK)
        self.assertEqual(t["sfid"], "TRN-abc")
        self.assertEqual(t["amount"], -3.01)
        self.assertEqual(t["bank_account"], "Assets:Joint:JointChecking")
        self.assertEqual(t["category"], "Expenses:Joint:Household")
        self.assertEqual(core._key(t), "TRN-abc")

    def test_key_without_sfid(self):
        t = core._parse_block(SIMPLE_BLOCK.replace('  sfid: "TRN-abc"\n', ""))
        self.assertEqual(core._key(t), "2026-05-18|-3.01|Walgreens")

    def test_multileg_never_treated_as_simple(self):
        # _parse_block's model is 2-leg; the important invariant is that a
        # multi-leg block yields NO bare category leg (so hybrid-save queues it)
        t = core._parse_block(MULTILEG_BLOCK)
        self.assertIsNone(t["category"])


class TestLedgerConfig(unittest.TestCase):
    def test_joint_backfill_is_editable(self):
        self.assertIn("backfill.beancount", core.LEDGERS["joint"]["editable"])

    def test_unknown_ledger_raises(self):
        with self.assertRaises(ValueError):
            core._L("nonsense")


if __name__ == "__main__":
    unittest.main()
