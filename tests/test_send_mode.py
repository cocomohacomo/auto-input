"""値コマンドの送信モード統一（Q-02）のテスト。

値コマンド: ["文字列"] / [Now…] / [CurrentSheet] / [Table:…] / [Data:…]
送信モード: paste（貼り付け）/ type（Unicode 直接入力）/ key（実キー打鍵）
"""

import unittest
from unittest.mock import MagicMock, call, patch

from src.domain.models import ExcelData, ExecutionContext, InputStep, WindowTarget
from src.domain.nav_parse import (
    normalize_nav_line,
    parse_nav_line,
    validate_nav_line,
    value_send_mode,
)
from src.infra import win_keyboard


class TestSendModeSyntax(unittest.TestCase):
    """どの値コマンドにも同じ送信モードを付けられる。"""

    def setUp(self) -> None:
        # 他のテストが残した項目名・画像ラベルの表示設定に左右されないようにする。
        from src.domain.nav_parse import set_nav_label_providers

        set_nav_label_providers(data_name=lambda _i: None, image_label=lambda _i: None)

    def test_defaults(self) -> None:
        cases = {
            '["abc"]': "type",
            "[Now]": "type",
            "[Now:yyyyMMdd]": "type",
            "[CurrentSheet]": "type",
            "[Table:1]": "paste",
            "[Data:Sheet1,A1]": "paste",
        }
        for text, mode in cases.items():
            token = parse_nav_line(text)[0]
            self.assertEqual(value_send_mode(token), mode, text)

    def test_every_value_command_accepts_every_mode(self) -> None:
        bases = (
            '["123456"',
            "[Now",
            "[Now:yyyyMMdd",
            "[CurrentSheet",
            "[Table:1",
            "[Table:1,date",
            "[Data:Sheet1,A1",
            "[Data:[Now:00],A1",
        )
        for base in bases:
            for mode in ("paste", "type", "key"):
                text = f"{base},{mode}]"
                tokens = parse_nav_line(text)
                self.assertEqual(len(tokens), 1, text)
                self.assertEqual(value_send_mode(tokens[0]), mode, text)
                normalized = normalize_nav_line(text)
                self.assertEqual(parse_nav_line(normalized), tokens, text)

    def test_default_mode_is_omitted_when_normalized(self) -> None:
        self.assertEqual(normalize_nav_line('["abc",type]'), '["abc"]')
        self.assertEqual(normalize_nav_line("[Now,type]"), "[Now]")
        self.assertEqual(normalize_nav_line("[Table:1,paste]"), "[Table:1]")

    def test_mode_like_text_inside_quotes_is_literal(self) -> None:
        tokens = parse_nav_line('["x,key"]')
        self.assertEqual(tokens, ["text:x,key"])
        self.assertEqual(value_send_mode(tokens[0]), "type")

    def test_now_format_with_comma_is_not_a_mode(self) -> None:
        self.assertEqual(parse_nav_line("[Now:yyyy,MM]"), ["now:yyyy,MM"])

    def test_nested_value_cannot_take_send_mode(self) -> None:
        for text in (
            "[Data:[Now:00,key],A1]",
            "[Data:[CurrentSheet,paste],A1]",
        ):
            result = validate_nav_line(text)
            self.assertFalse(result.ok, text)
            self.assertIn("入れ子", result.error_message)

    def test_send_mode_goes_on_outer_command(self) -> None:
        token = parse_nav_line("[Data:[Now:00],A1,key]")[0]
        self.assertEqual(value_send_mode(token), "key")

    def test_unknown_mode_is_invalid(self) -> None:
        self.assertFalse(validate_nav_line('["abc",foo]').ok)


class TestSendTextDispatch(unittest.TestCase):
    """送信の出口は 1 つ（input_router.send_text）。"""

    @patch("src.infra.win_keyboard.type_keys")
    @patch("src.infra.win_keyboard.type_text")
    @patch("src.infra.win_keyboard.hotkey_ctrl_v")
    @patch("src.infra.win_clipboard.set_text")
    def test_generated_text_modes(
        self,
        set_text: MagicMock,
        ctrl_v: MagicMock,
        type_text: MagicMock,
        type_keys: MagicMock,
    ) -> None:
        from src.services.input_router import execute_token

        execute_token(parse_nav_line('["123456",key]')[0])
        type_keys.assert_called_once_with("123456")
        execute_token(parse_nav_line('["abc"]')[0])
        type_text.assert_called_once_with("abc")
        execute_token(parse_nav_line('["xyz",paste]')[0])
        set_text.assert_called_once_with("xyz")
        ctrl_v.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_keyboard")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_table_key_mode_types_keys(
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
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["code"], rows=[["482913"]]),
        )
        steps = [InputStep(order=1, tokens=parse_nav_line("[Table:1,key]"))]
        engine.start(steps, WindowTarget(1, "t"), 0, context)
        engine._thread.join(timeout=2)
        mock_keyboard.type_keys.assert_called_once_with("482913")
        mock_clipboard.set_text.assert_not_called()
        done.assert_called_once()


class TestTypeTextPacing(unittest.TestCase):
    """type は 1 文字ずつ、文字の間にキー打鍵間隔を空ける。"""

    def test_one_send_per_char_with_delay_between(self) -> None:
        events: list[str] = []
        with (
            patch.object(
                win_keyboard,
                "_send_unicode_units",
                side_effect=lambda units: events.append(f"send:{units}"),
            ),
            patch.object(win_keyboard, "_check_failsafe"),
            patch.object(win_keyboard, "_char_step_delay_sec", return_value=0.05),
            patch.object(
                win_keyboard.time,
                "sleep",
                side_effect=lambda sec: events.append(f"sleep:{sec}"),
            ),
        ):
            win_keyboard.type_text("123")
        self.assertEqual(
            events,
            [
                "send:[49]",
                "sleep:0.05",
                "send:[50]",
                "sleep:0.05",
                "send:[51]",
            ],
        )

    def test_surrogate_pair_is_one_char(self) -> None:
        sent: list[list[int]] = []
        with (
            patch.object(win_keyboard, "_send_unicode_units", side_effect=sent.append),
            patch.object(win_keyboard, "_check_failsafe"),
            patch.object(win_keyboard, "_char_step_delay_sec", return_value=0),
        ):
            win_keyboard.type_text("a😀")
        self.assertEqual(len(sent), 2)
        self.assertEqual(len(sent[1]), 2)


def _fake_vk_scan(char: str) -> int:
    """US 配列相当の VkKeyScanW。"""
    if char.isdigit() or ("a" <= char <= "z"):
        return ord(char.upper())
    if "A" <= char <= "Z":
        return 0x100 | ord(char)
    if char == "!":
        return 0x100 | 0x31
    return -1


class TestTypeKeys(unittest.TestCase):
    """key は実キーで打鍵する。"""

    def test_plan_maps_shift_and_plain_keys(self) -> None:
        with patch.object(win_keyboard.user32, "VkKeyScanW", side_effect=_fake_vk_scan):
            strokes = win_keyboard.plan_key_strokes("a1A!\n")
        self.assertEqual(
            strokes,
            [
                ([], ord("A")),
                ([], ord("1")),
                ([win_keyboard.VK_LSHIFT], ord("A")),
                ([win_keyboard.VK_LSHIFT], 0x31),
                ([], win_keyboard.VK_RETURN),
            ],
        )

    def test_unmappable_char_fails_before_sending_anything(self) -> None:
        with (
            patch.object(win_keyboard.user32, "VkKeyScanW", side_effect=_fake_vk_scan),
            patch("src.infra.hardware_keyboard.send_chord_hold") as hold,
        ):
            with self.assertRaises(win_keyboard.KeyboardError) as ctx:
                win_keyboard.type_keys("12あ34")
        hold.assert_not_called()
        self.assertIn("あ", str(ctx.exception))

    def test_passcode_is_sent_one_key_per_box(self) -> None:
        """1 文字 1 欄のワンタイムコード: 6 桁を 6 回の打鍵で、間隔を空けて送る。"""
        with (
            patch.object(win_keyboard.user32, "VkKeyScanW", side_effect=_fake_vk_scan),
            patch.object(win_keyboard, "_check_failsafe"),
            patch.object(win_keyboard, "_char_step_delay_sec", return_value=0.05),
            patch("src.infra.hardware_keyboard.send_chord_hold") as hold,
        ):
            win_keyboard.type_keys("482913")
        self.assertEqual(
            hold.call_args_list,
            [
                call([], [ord(char)], step_delay_sec=0.05)
                for char in "482913"
            ],
        )


if __name__ == "__main__":
    unittest.main()
