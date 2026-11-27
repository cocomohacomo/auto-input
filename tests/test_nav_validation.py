"""nav_parse 検証 API のテスト。"""

import unittest

from src.domain.nav_parse import (
    preview_normalize,
    validate_nav_line,
)


class TestNavValidation(unittest.TestCase):
    """検証・プレビュー。"""

    def test_preview_normalize(self) -> None:
        self.assertEqual(
            preview_normalize("tts^c^v"),
            "[Tab],[Tab],[Space],[Ctrl+C],[Ctrl+V]",
        )
        self.assertEqual(preview_normalize("invalid"), "")

    def test_validate_success(self) -> None:
        result = validate_nav_line("^c")
        self.assertTrue(result.ok)
        self.assertEqual(result.normalized, "[Ctrl+C]")

    def test_validate_stream_error(self) -> None:
        result = validate_nav_line("invalid")
        self.assertFalse(result.ok)
        self.assertIsNotNone(result.error_index)
        self.assertTrue(result.error_message)

    def test_validate_bracket_error(self) -> None:
        result = validate_nav_line("[Unknown]")
        self.assertFalse(result.ok)
        self.assertIn("不明", result.error_message)

    def test_validate_mixed_bracket_caret(self) -> None:
        result = validate_nav_line("[Tab]^c")
        self.assertTrue(result.ok)
        self.assertEqual(result.normalized, "[Tab],[Ctrl+C]")

    def test_validate_standalone_key_repeat(self) -> None:
        result = validate_nav_line("[Tab*5]")
        self.assertTrue(result.ok)
        self.assertEqual(result.normalized, "[Tab*5]")
        caret = validate_nav_line("t*5")
        self.assertTrue(caret.ok)
        self.assertEqual(caret.normalized, "[Tab*5]")
        invalid = validate_nav_line("[Tab*0]")
        self.assertFalse(invalid.ok)
        capped = validate_nav_line("[Tab*999]")
        self.assertTrue(capped.ok)
        huge = validate_nav_line("[Tab*1000]")
        self.assertFalse(huge.ok)

    def test_repeat_nest_must_balance(self) -> None:
        matched = validate_nav_line("[Repeat:2],[Tab],[EndRepeat]")
        self.assertTrue(matched.ok)
        nested = validate_nav_line(
            "[Repeat:2],[Repeat:1],[Tab],[EndRepeat],[EndRepeat]",
        )
        self.assertTrue(nested.ok)
        missing_end = validate_nav_line("[Repeat:2],[Tab]")
        self.assertFalse(missing_end.ok)
        self.assertIn("EndRepeat", missing_end.error_message or "")
        stray = validate_nav_line("[EndRepeat]")
        self.assertFalse(stray.ok)
        self.assertIn("Repeat", stray.error_message or "")
        zero = validate_nav_line("[Repeat:0],[Tab],[EndRepeat]")
        self.assertTrue(zero.ok)
        self.assertEqual(zero.normalized, "[Repeat:0],[Tab],[EndRepeat]")
        over = validate_nav_line("[Repeat:1000],[Tab],[EndRepeat]")
        self.assertFalse(over.ok)


if __name__ == "__main__":
    unittest.main()
