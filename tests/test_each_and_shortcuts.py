"""1 文字ごとに押すキー each=（Q-22）と、OS ショートカット表（Q-18）のテスト。"""

import unittest
from unittest.mock import MagicMock, call, patch

from src.domain.models import ExcelData, ExecutionContext, InputStep, WindowTarget
from src.domain.nav_parse import (
    normalize_nav_line,
    parse_nav_line,
    validate_nav_line,
    value_send_each,
    value_send_mode,
)
from src.infra import shell_shortcut_fallback as shortcuts
from src.infra import win_keyboard


class TestEachSyntax(unittest.TestCase):
    """どの値コマンドにも type / key のあとに each=キー を付けられる。"""

    def test_all_value_commands(self) -> None:
        cases = {
            "[Table:1,key,each=Tab]": ("key", "tab"),
            "[Table:1,date,type,each=Right]": ("type", "right"),
            "[Data:Sheet1,A1,key,each=Tab]": ("key", "tab"),
            "[Data:[Now:00],A1,type,each=Tab]": ("type", "tab"),
            '["123456",key,each=Tab]': ("key", "tab"),
            '["123456",type,each=Right]': ("type", "right"),
            "[Now:HHmm,key,each=Tab]": ("key", "tab"),
            "[CurrentSheet,type,each=Tab]": ("type", "tab"),
        }
        for text, expected in cases.items():
            tokens = parse_nav_line(text)
            self.assertEqual(len(tokens), 1, text)
            self.assertEqual(
                (value_send_mode(tokens[0]), value_send_each(tokens[0])),
                expected,
                text,
            )
            self.assertEqual(parse_nav_line(normalize_nav_line(text)), tokens, text)

    def test_key_alias_is_normalized(self) -> None:
        self.assertEqual(
            normalize_nav_line("[Table:1,key,each=pgdn]"),
            "[Table:1,key,each=PageDown]",
        )

    def test_without_each_unchanged(self) -> None:
        token = parse_nav_line("[Table:1,key]")[0]
        self.assertIsNone(value_send_each(token))

    def test_each_needs_type_or_key(self) -> None:
        for text in ("[Table:1,each=Tab]", "[Table:1,paste,each=Tab]", '["1",paste,each=Tab]'):
            message = validate_nav_line(text).error_message
            self.assertIn("type / key", message, text)

    def test_each_needs_a_key_name(self) -> None:
        for text in ("[Table:1,key,each=Foo]", "[Table:1,key,each=]", "[Table:1,key,each=Ctrl]"):
            message = validate_nav_line(text).error_message
            self.assertIn("キー名", message, text)

    def test_not_allowed_on_nested_value(self) -> None:
        self.assertFalse(validate_nav_line("[Data:[Now:00,key,each=Tab],A1]").ok)


def _fake_vk_scan(char: str) -> int:
    return ord(char.upper()) if char.isalnum() else -1


class TestEachSending(unittest.TestCase):
    """文字と文字の間でだけキーを押す（最後の文字のあとには押さない）。"""

    def test_type_keys_presses_between_characters(self) -> None:
        events: list[object] = []
        with (
            patch.object(win_keyboard.user32, "VkKeyScanW", side_effect=_fake_vk_scan),
            patch.object(win_keyboard, "_check_failsafe"),
            patch.object(win_keyboard, "_char_step_delay_sec", return_value=0),
            patch(
                "src.infra.hardware_keyboard.send_chord_hold",
                side_effect=lambda _m, vks, **_k: events.append(chr(vks[0])),
            ),
            patch.object(
                win_keyboard,
                "press_token",
                side_effect=lambda name: events.append(f"<{name}>"),
            ),
        ):
            win_keyboard.type_keys("482", between="tab")
        self.assertEqual(events, ["4", "<tab>", "8", "<tab>", "2"])

    def test_type_text_presses_between_characters(self) -> None:
        events: list[object] = []
        with (
            patch.object(
                win_keyboard,
                "_send_unicode_units",
                side_effect=lambda units: events.append(chr(units[0])),
            ),
            patch.object(win_keyboard, "_check_failsafe"),
            patch.object(win_keyboard, "_char_step_delay_sec", return_value=0),
            patch.object(
                win_keyboard,
                "press_token",
                side_effect=lambda name: events.append(f"<{name}>"),
            ),
        ):
            win_keyboard.type_text("ab", between="right")
        self.assertEqual(events, ["a", "<right>", "b"])

    def test_bad_between_key_fails_before_sending(self) -> None:
        with (
            patch.object(win_keyboard, "_send_unicode_units") as send,
            patch.object(win_keyboard, "_check_failsafe"),
        ):
            with self.assertRaises(win_keyboard.KeyboardError):
                win_keyboard.type_text("ab", between="nosuchkey")
        send.assert_not_called()

    def test_send_text_rejects_each_with_paste(self) -> None:
        from src.services.input_router import send_text

        with self.assertRaises(ValueError):
            send_text("x", "paste", each="tab", clipboard=MagicMock(), keyboard=MagicMock())

    def test_send_text_passes_each(self) -> None:
        from src.services.input_router import send_text

        keyboard = MagicMock()
        send_text("12", "key", each="tab", clipboard=MagicMock(), keyboard=keyboard)
        keyboard.type_keys.assert_called_once_with("12", between="tab")
        keyboard = MagicMock()
        send_text("12", "type", each="right", clipboard=MagicMock(), keyboard=keyboard)
        keyboard.type_text.assert_called_once_with("12", between="right")

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_keyboard")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_engine_passes_each_for_table(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        mock_keyboard: MagicMock,
        _press: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        from src.services.input_engine import InputEngine

        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        mock_keyboard.mouse_button_down.return_value = False
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["code"], rows=[["482913"]]),
        )
        steps = [InputStep(order=1, tokens=parse_nav_line("[Table:1,key,each=Tab]"))]
        engine.start(steps, WindowTarget(1, "t"), 0, context)
        engine._thread.join(timeout=2)
        mock_keyboard.type_keys.assert_called_once_with("482913", between="tab")
        mock_clipboard.set_text.assert_not_called()
        done.assert_called_once()

    @patch("src.infra.win_keyboard.type_keys")
    def test_router_passes_each_for_text(self, type_keys: MagicMock) -> None:
        from src.services.input_router import execute_token

        execute_token(parse_nav_line('["123",key,each=Tab]')[0])
        type_keys.assert_called_once_with("123", between="tab")


class TestShortcutTable(unittest.TestCase):
    """Q-18: 効果確認・代わりの起動は表 1 つで決まる。"""

    def test_lookup_is_order_independent(self) -> None:
        found = shortcuts.find_shell_shortcut(["win", "shift"], ["S"])
        self.assertIsNotNone(found)
        assert found is not None
        self.assertEqual(found.action, "s")
        self.assertIsNone(shortcuts.find_shell_shortcut(["win"], ["tab"]))
        self.assertIsNone(shortcuts.find_shell_shortcut(["win"], ["e", "e"]))

    def test_every_entry_has_a_launch_and_known_entries(self) -> None:
        keys = {(tuple(sorted(item.hold)), item.action) for item in shortcuts.SHELL_SHORTCUTS}
        self.assertIn((("win",), "e"), keys)
        self.assertIn((("shift", "win"), "s"), keys)
        self.assertIn((("win",), "r"), keys)
        self.assertIn((("win",), "i"), keys)
        for item in shortcuts.SHELL_SHORTCUTS:
            self.assertTrue(callable(item.launch), item.name)

    @patch("src.infra.shell_shortcut_fallback.time.sleep")
    def test_entry_without_verify_is_not_checked(self, sleep: MagicMock) -> None:
        self.assertTrue(shortcuts.confirm_verifiable_shortcut(["win"], ["r"], verify_sec=1))
        sleep.assert_not_called()

    def test_new_entry_only_needs_a_table_row(self) -> None:
        """表に 1 行足すだけで、確認と代わりの起動が使われる（一般化の確認）。"""
        seen = iter([False, True])
        launch = MagicMock(return_value=True)
        entry = shortcuts.ShellShortcut(
            hold=frozenset({"win"}),
            action="a",
            name="テスト用",
            launch=launch,
            effect_visible=lambda: next(seen),
            verify_after_send=True,
        )
        with patch.object(shortcuts, "SHELL_SHORTCUTS", (entry,)):
            self.assertTrue(shortcuts.is_known_shell_shortcut(["win"], ["a"]))
            self.assertTrue(
                shortcuts.confirm_verifiable_shortcut(["win"], ["a"], verify_sec=0),
            )
            self.assertTrue(shortcuts.try_shell_shortcut_fallback(["win"], ["a"]))
        self.assertEqual(launch.call_args_list, [call(), call()])

    def test_fallback_uses_table_launch(self) -> None:
        with patch.object(shortcuts, "_launch_uri", return_value=True) as launch_uri:
            self.assertTrue(shortcuts.try_shell_shortcut_fallback(["shift", "win"], ["s"]))
        launch_uri.assert_called_once_with("ms-screenclip:")
        self.assertFalse(shortcuts.try_shell_shortcut_fallback(["win"], ["tab"]))


if __name__ == "__main__":
    unittest.main()
