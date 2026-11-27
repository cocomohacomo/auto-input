"""flow_label のテスト。"""

import unittest

from src.domain.flow_label import MAX_FLOW_LABEL_LENGTH, validate_flow_label


class TestFlowLabel(unittest.TestCase):
    """項目名バリデーション。"""

    def test_valid_label(self) -> None:
        ok, message = validate_flow_label("ステップ1")
        self.assertTrue(ok)
        self.assertEqual(message, "")

    def test_reject_tab(self) -> None:
        ok, message = validate_flow_label("a\tb")
        self.assertFalse(ok)
        self.assertIn("タブ", message)

    def test_reject_too_long(self) -> None:
        ok, message = validate_flow_label("x" * (MAX_FLOW_LABEL_LENGTH + 1))
        self.assertFalse(ok)
        self.assertIn("200", message)


if __name__ == "__main__":
    unittest.main()
