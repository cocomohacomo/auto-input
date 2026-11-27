"""キー名の表の共通化（Q-23）と、開始ホットキーの入力チェックのテスト。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.domain import key_names
from src.domain.nav_parse import normalize_nav_line, parse_nav_line
from src.domain.nav_parse.constants import DISPLAY_LABELS, KEY_ALIASES, MODIFIER_ALIASES
from src.domain.trigger_parse import (
    DEFAULT_HOTKEY,
    HotkeyFormatError,
    format_hotkey,
    hotkey_error,
    parse_hotkey,
    parse_hotkey_strict,
)
from src.infra import setting_store, win_keyboard


def all_spellings() -> list[tuple[str, key_names.KeyName]]:
    return [
        (spelling, key)
        for key in key_names.NAMED_KEYS
        for spelling in (key.name, key.label, *key.aliases)
    ]


class TestOneTable(unittest.TestCase):
    """コマンド・開始ホットキー・送信が同じ表を使う。"""

    def test_every_command_key_name_works_as_hotkey_key(self) -> None:
        for spelling, key in all_spellings():
            spec = parse_hotkey_strict(f"Ctrl+Shift+{spelling}")
            self.assertEqual(spec.vk, key.vk, spelling)

    def test_hotkey_vk_matches_sending_vk(self) -> None:
        for key in key_names.NAMED_KEYS:
            self.assertEqual(win_keyboard.TOKEN_TO_VK[key.name], key.vk, key.name)
            self.assertEqual(
                key.name in win_keyboard.EXTENDED_KEYS,
                key.extended,
                key.name,
            )

    def test_every_spelling_parses_in_commands(self) -> None:
        for spelling, key in all_spellings():
            self.assertEqual(parse_nav_line(f"[{spelling}]"), [key.name], spelling)
            self.assertEqual(normalize_nav_line(f"[{spelling}]"), f"[{key.label}]")

    def test_parser_tables_come_from_key_names(self) -> None:
        self.assertEqual(
            dict(KEY_ALIASES),
            dict(key_names.named_key_spellings()),
        )
        self.assertEqual(DISPLAY_LABELS, key_names.display_labels())
        self.assertEqual(MODIFIER_ALIASES, key_names.modifier_spellings())

    def test_function_and_character_keys(self) -> None:
        self.assertEqual(key_names.lookup_key("F12").vk, 0x7B)
        self.assertIsNone(key_names.lookup_key("F13"))
        self.assertEqual(key_names.lookup_key("a").vk, ord("A"))
        self.assertEqual(key_names.lookup_key("7").vk, ord("7"))
        self.assertIsNone(key_names.lookup_key("あ"))
        self.assertEqual(key_names.key_from_vk(0x21).label, "PageUp")


class TestHotkeyFormat(unittest.TestCase):
    """開始ホットキーの保存表記は正式名にそろう。"""

    def test_aliases_are_normalized(self) -> None:
        cases = {
            "Ctrl+Shift+Return": "Ctrl+Shift+Enter",
            "ctrl+alt+pgup": "Ctrl+Alt+PageUp",
            "Control+Shift+i": "Ctrl+Shift+I",
            "Alt+Shift+Ctrl+F5": "Ctrl+Shift+Alt+F5",
            "Ctrl+Del": "Ctrl+Delete",
            "Shift+Alt+Ins": "Shift+Alt+Insert",
            "Ctrl+Shift+Escape": "Ctrl+Shift+Esc",
        }
        for text, expected in cases.items():
            self.assertEqual(format_hotkey(parse_hotkey_strict(text)), expected, text)

    def test_new_keys_usable_as_hotkey(self) -> None:
        for text in ("Ctrl+Shift+Up", "Ctrl+Alt+Home", "Ctrl+Shift+PrtSc"):
            self.assertIsNone(hotkey_error(text), text)


class TestHotkeyErrors(unittest.TestCase):
    """打ち間違いを黙って既定値にしない。"""

    def test_typo_in_modifier(self) -> None:
        message = hotkey_error("Ctrl+Shft+I")
        self.assertIsNotNone(message)
        self.assertIn("Shft", message or "")

    def test_win_is_rejected_with_reason(self) -> None:
        self.assertIn("Win", hotkey_error("Win+I") or "")

    def test_modifier_required(self) -> None:
        self.assertIn("いずれか", hotkey_error("I") or "")

    def test_last_part_must_be_a_key(self) -> None:
        self.assertIsNotNone(hotkey_error("Ctrl+Shift"))

    def test_unknown_or_non_ascii_key(self) -> None:
        self.assertIsNotNone(hotkey_error("Ctrl+あ"))
        self.assertIsNotNone(hotkey_error("Ctrl+Foo"))

    def test_empty_and_broken(self) -> None:
        self.assertIsNotNone(hotkey_error(""))
        self.assertIsNotNone(hotkey_error("Ctrl++I"))

    def test_strict_raises_value_error_subclass(self) -> None:
        with self.assertRaises(ValueError):
            parse_hotkey_strict("Ctrl+Shft+I")
        with self.assertRaises(HotkeyFormatError):
            parse_hotkey_strict("Ctrl+Shft+I")

    def test_lenient_parse_still_falls_back_for_config(self) -> None:
        self.assertEqual(
            format_hotkey(parse_hotkey("Ctrl+Shft+I")),
            DEFAULT_HOTKEY,
        )


class TestControllerRejectsBadHotkey(unittest.TestCase):
    def setUp(self) -> None:
        setting_store.reset_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.patcher = patch(
            "src.infra.setting_store.config_path",
            return_value=Path(self.tmp.name) / "config.json",
        )
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        setting_store.reset_cache()
        self.tmp.cleanup()

    def test_apply_settings_returns_error_and_keeps_hotkey(self) -> None:
        from src.app_controller import AppController

        controller = AppController()
        before = controller.state.trigger_command
        error = controller.apply_settings(
            "Ctrl+Shft+I",
            100,
            10,
            False,
            False,
            "Scenario",
        )
        self.assertIsNotNone(error)
        self.assertIn("Shft", error or "")
        self.assertEqual(controller.state.trigger_command, before)


if __name__ == "__main__":
    unittest.main()
