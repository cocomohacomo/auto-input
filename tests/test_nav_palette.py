"""nav_palette のテスト。"""

import unittest

from src.gui.nav_palette import (
    _palette_button_width,
    _palette_grid_columns_for_keys,
    _palette_key_button_width,
    _palette_key_label,
    _palette_key_rows,
    _palette_supported_keys,
)


class TestNavPaletteHelpers(unittest.TestCase):
    """パレット表示ヘルパー。"""

    def test_key_label_uses_display_labels(self) -> None:
        self.assertEqual(_palette_key_label("backspace"), "Backspace")
        self.assertEqual(_palette_key_label("pageup"), "PageUp")
        self.assertEqual(_palette_key_label("f1"), "F1")
        self.assertEqual(_palette_key_label("a"), "a")
        self.assertEqual(_palette_key_label("5"), "5")

    def test_button_width_matches_text(self) -> None:
        self.assertEqual(_palette_button_width("Backspace"), 9)
        self.assertEqual(_palette_button_width("a", min_width=3), 3)

    def test_supported_keys_layout_includes_core_keys(self) -> None:
        keys = _palette_supported_keys()
        self.assertIn("0", keys)
        self.assertIn("9", keys)
        self.assertIn("z", keys)
        self.assertIn("space", keys)
        self.assertIn("f12", keys)
        self.assertIn("pageup", keys)
        self.assertIn("pagedown", keys)
        self.assertIn("win", keys)

    def test_win_commands_use_modifier_category(self) -> None:
        from src.domain.nav_catalog import NAV_COMMAND_CATALOG

        categories = {
            item.token: item.category
            for item in NAV_COMMAND_CATALOG
            if item.token in ("[Win]", "[Win+Left]", "[Shift+Win+S]")
        }
        self.assertEqual(categories["[Win]"], "修飾キー")
        self.assertEqual(categories["[Win+Left]"], "修飾キー")
        self.assertEqual(categories["[Shift+Win+S]"], "修飾キー")
        self.assertFalse(
            any(item.category == "Win" for item in NAV_COMMAND_CATALOG),
        )

    def test_key_layout_four_rows(self) -> None:
        rows = _palette_key_rows()
        self.assertEqual(rows.function[0], "f1")
        self.assertEqual(rows.function[-1], "f12")
        self.assertEqual(rows.numbers, tuple(str(n) for n in range(10)))
        self.assertEqual(rows.letters[0], "a")
        self.assertEqual(rows.letters[-1], "z")
        self.assertEqual(rows.special[0], "esc")
        self.assertEqual(rows.special[1], "prtsc")
        self.assertEqual(rows.special[2], "tab")
        self.assertIn("win", rows.special)
        self.assertEqual(len(_palette_supported_keys()), 68)  # Insert を含む

    def test_key_button_width_fits_label(self) -> None:
        self.assertEqual(_palette_key_button_width("backspace"), 10)
        self.assertEqual(_palette_key_button_width("home"), 5)
        self.assertEqual(_palette_key_button_width("pageup"), 7)
        self.assertEqual(_palette_key_button_width("pagedown"), 9)
        self.assertEqual(_palette_key_button_width("down"), 5)
        self.assertEqual(_palette_key_button_width("prtsc"), 6)
        self.assertEqual(_palette_key_button_width("esc"), 4)

    def test_grid_columns_wraps_within_window(self) -> None:
        rows = _palette_key_rows()
        fn_cols = _palette_grid_columns_for_keys(rows.function)
        self.assertGreaterEqual(fn_cols, 4)
        self.assertLess(fn_cols, len(rows.function))
        special_cols = _palette_grid_columns_for_keys(rows.special)
        self.assertGreaterEqual(special_cols, 2)
        self.assertLess(special_cols, len(rows.special))
        for keys in (rows.function, rows.numbers, rows.letters, rows.special):
            cols = _palette_grid_columns_for_keys(keys)
            rows_needed = (len(keys) + cols - 1) // cols
            self.assertGreaterEqual(cols * rows_needed, len(keys))


if __name__ == "__main__":
    unittest.main()
