"""trigger_parse / hotkey のテスト。"""

import unittest

from src.domain.trigger_parse import (
    DEFAULT_HOTKEY,
    HotkeySpec,
    format_hotkey,
    hotkey_description,
    parse_hotkey,
)
from src.infra.win_keyboard import VK_F1


class TestHotkeyParse(unittest.TestCase):
    """開始ホットキーのパース。"""

    def test_default_ctrl_shift_i(self) -> None:
        spec = parse_hotkey("")
        self.assertEqual(spec, HotkeySpec(0x0006, ord("I")))

    def test_parse_ctrl_shift_i(self) -> None:
        spec = parse_hotkey("Ctrl+Shift+I")
        self.assertEqual(spec.modifiers & 0x0006, 0x0006)
        self.assertEqual(spec.vk, ord("I"))

    def test_parse_ctrl_shift_f1(self) -> None:
        spec = parse_hotkey("Ctrl+Shift+F1")
        self.assertEqual(spec.vk, VK_F1)

    def test_format_hotkey(self) -> None:
        spec = parse_hotkey("Ctrl+Shift+I")
        self.assertEqual(format_hotkey(spec), "Ctrl+Shift+I")

    def test_invalid_falls_back_to_default(self) -> None:
        spec = parse_hotkey("[F1]x3")
        self.assertEqual(format_hotkey(spec), DEFAULT_HOTKEY)

    def test_hotkey_description(self) -> None:
        self.assertEqual(hotkey_description("Ctrl+Shift+I"), "Ctrl+Shift+I")


if __name__ == "__main__":
    unittest.main()
