"""schedule_e: mapping completeness checks."""
import unittest
import schedule_e as se


class TestMapping(unittest.TestCase):
    def test_no_category_both_mapped_and_excluded(self):
        self.assertFalse(set(se.LINE_MAP) & se.EXCLUDED)

    def test_all_mapped_lines_exist_on_form(self):
        valid = {ln for ln, _ in se.LINES}
        self.assertTrue(set(se.LINE_MAP.values()) <= valid)


if __name__ == "__main__":
    unittest.main()
