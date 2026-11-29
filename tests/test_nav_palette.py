"""nav_palette のテスト。"""

import unittest

from src.gui.nav_palette import (
    _option_int,
    _palette_key_label,
    _palette_key_rows,
    _palette_supported_keys,
    key_token,
    palette_key_from_keysym,
)
from src.gui.popup_geometry import flow_positions, place_below_or_above


class TestNavPaletteHelpers(unittest.TestCase):
    """パレット表示ヘルパー。"""

    def test_key_label_uses_display_labels(self) -> None:
        self.assertEqual(_palette_key_label("backspace"), "Backspace")
        self.assertEqual(_palette_key_label("pageup"), "PageUp")
        self.assertEqual(_palette_key_label("f1"), "F1")
        self.assertEqual(_palette_key_label("a"), "a")
        self.assertEqual(_palette_key_label("5"), "5")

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

    def test_key_token(self) -> None:
        self.assertEqual(key_token("c", ["ctrl"]), "[Ctrl+C]")
        self.assertEqual(key_token("1", []), "[Key:1]")
        self.assertEqual(key_token("tab", []), "[Tab]")

    def test_palette_key_from_keysym(self) -> None:
        self.assertEqual(palette_key_from_keysym("c"), "c")
        self.assertEqual(palette_key_from_keysym("F5"), "f5")
        self.assertEqual(palette_key_from_keysym("Escape"), "esc")
        self.assertEqual(palette_key_from_keysym("Prior"), "pageup")
        self.assertIsNone(palette_key_from_keysym("Caps_Lock"))

    def test_option_int_accepts_tcl_like_values(self) -> None:
        self.assertEqual(_option_int("40"), 40)
        self.assertEqual(_option_int(0), 0)
        self.assertEqual(_option_int(""), 0)


class TestPopupGeometry(unittest.TestCase):
    """はみ出さない配置と折り返し。"""

    def test_flow_wraps_by_real_width(self) -> None:
        positions, height = flow_positions([(40, 20), (40, 20), (40, 20)], 90, gap=2)
        self.assertEqual(positions, [(0, 0), (42, 0), (0, 22)])
        self.assertEqual(height, 42)

    def test_flow_puts_too_wide_item_on_its_own_row(self) -> None:
        positions, _ = flow_positions([(30, 10), (200, 10), (30, 10)], 100, gap=0)
        self.assertEqual(positions, [(0, 0), (0, 10), (0, 20)])

    def test_flow_empty(self) -> None:
        self.assertEqual(flow_positions([], 100), ([], 0))

    def test_place_below_when_room(self) -> None:
        self.assertEqual(
            place_below_or_above(
                anchor_x=100, anchor_top=100, anchor_bottom=120,
                width=300, height=200, screen_width=1280, screen_height=800,
            ),
            (100, 120),
        )

    def test_place_above_near_bottom_and_clamp_right(self) -> None:
        x, y = place_below_or_above(
            anchor_x=1200, anchor_top=700, anchor_bottom=720,
            width=300, height=200, screen_width=1280, screen_height=800,
        )
        self.assertEqual((x, y), (980, 500))


if __name__ == "__main__":
    unittest.main()
