"""キーの書き方（Q-06 / Q-07 / Q-10）と、最前面固定時の画像クリックの安全策のテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from src.domain.nav_parse import (
    normalize_nav_line,
    parse_nav_line,
    validate_nav_line,
)
from src.infra import win_keyboard
from src.infra.image_match.win32_capture import MASK_COLOR, mask_boxes


class TestAsciiKeysOnly(unittest.TestCase):
    """Q-06: キーとして押せるのは半角英数とキー名だけ。"""

    def test_full_width_and_kana_are_rejected_with_hint(self) -> None:
        for text in ("[あ]", "[Ａ]"):
            result = validate_nav_line(text)
            self.assertFalse(result.ok, text)
            self.assertIn("キーとして押せません", result.error_message)
            self.assertIn('["', result.error_message)

    def test_full_width_in_chord_is_rejected(self) -> None:
        result = validate_nav_line("[Ctrl+あ]")
        self.assertFalse(result.ok)
        self.assertIn("キーとして押せません", result.error_message)

    def test_full_width_digits_are_a_delay(self) -> None:
        # 全角数字の [５００] は従来どおり待機（IME オンのままでも書ける）。
        self.assertEqual(parse_nav_line("[５００]"), ["delay:500"])

    def test_quoted_text_is_still_allowed(self) -> None:
        self.assertEqual(parse_nav_line('["あ"]'), ["text:あ"])

    def test_keyboard_refuses_non_ascii_single_char(self) -> None:
        with self.assertRaises(win_keyboard.KeyboardError):
            win_keyboard.press_token("あ")
        self.assertIsNone(win_keyboard._resolve_key_vk("あ"))
        self.assertEqual(win_keyboard._resolve_key_vk("a"), ord("A"))


class TestDigitKey(unittest.TestCase):
    """Q-07: 数字キーは [Key:1]。[1] は 1ms の待機のまま。"""

    def test_bare_digit_is_still_delay(self) -> None:
        self.assertEqual(parse_nav_line("[1]"), ["delay:1"])

    def test_key_prefix_presses_digit(self) -> None:
        self.assertEqual(parse_nav_line("[Key:1]"), ["1"])
        self.assertEqual(parse_nav_line("[Key:0*3]"), ["0*3"])
        self.assertEqual(normalize_nav_line("[key:7]"), "[Key:7]")
        self.assertEqual(normalize_nav_line("[Key:1*3]"), "[Key:1*3]")

    def test_digit_key_round_trips(self) -> None:
        for text in ("[Key:1]", "[Key:9*2]", "[Tab],[Key:5],[Enter]"):
            normalized = normalize_nav_line(text)
            self.assertEqual(parse_nav_line(normalized), parse_nav_line(text))

    def test_key_prefix_accepts_other_keys(self) -> None:
        self.assertEqual(normalize_nav_line("[Key:Tab]"), "[Tab]")
        self.assertEqual(normalize_nav_line("[Key:a]"), "[A]")

    def test_key_prefix_rejects_bad_values(self) -> None:
        for text in ("[Key:]", "[Key:12]", "[Key:あ]"):
            self.assertFalse(validate_nav_line(text).ok, text)

    def test_digit_with_modifier_unchanged(self) -> None:
        self.assertEqual(normalize_nav_line("[Ctrl+1]"), "[Ctrl+1]")

    def test_digit_key_sends_vk(self) -> None:
        with patch.object(win_keyboard, "_send_vk") as send:
            win_keyboard.press_token("1")
        send.assert_called_once_with(ord("1"), extended=False)


class TestKeyAliases(unittest.TestCase):
    """Q-10: よく使う別名。正規化すると正式名になる。"""

    def test_aliases(self) -> None:
        cases = {
            "[Del]": "[Delete]",
            "[Ins]": "[Insert]",
            "[Insert]": "[Insert]",
            "[PgUp]": "[PageUp]",
            "[PgDn]": "[PageDown]",
            "[Return]": "[Enter]",
            "[Bksp]": "[Backspace]",
            "[Ctrl+Del]": "[Ctrl+Delete]",
        }
        for text, expected in cases.items():
            self.assertEqual(normalize_nav_line(text), expected, text)

    def test_caret_del_keeps_abbreviation_meaning(self) -> None:
        # キャレット記法の d / e / l は Down / Enter / Left の略記のまま。
        self.assertEqual(parse_nav_line("del"), ["down", "enter", "left"])

    def test_insert_key_is_extended(self) -> None:
        with patch.object(win_keyboard, "_send_vk") as send:
            win_keyboard.press_token("insert")
        send.assert_called_once_with(win_keyboard.VK_INSERT, extended=True)


class TestOwnWindowMask(unittest.TestCase):
    """最前面固定の Auto-Input を画像マッチの対象から外す。"""

    def test_mask_paints_boxes(self) -> None:
        image = Image.new("RGB", (10, 10), (0, 0, 0))
        mask_boxes(image, [(2, 2, 5, 5), (8, 8, 20, 20)])
        self.assertEqual(image.getpixel((2, 2)), MASK_COLOR)
        self.assertEqual(image.getpixel((4, 4)), MASK_COLOR)
        self.assertEqual(image.getpixel((5, 5)), (0, 0, 0))
        self.assertEqual(image.getpixel((9, 9)), MASK_COLOR)

    def test_no_boxes_keeps_image(self) -> None:
        image = Image.new("RGB", (4, 4), (1, 2, 3))
        self.assertIs(mask_boxes(image, []), image)
        self.assertEqual(image.getpixel((0, 0)), (1, 2, 3))


class TestClickGuard(unittest.TestCase):
    """クリック位置が Auto-Input の上なら、クリックせずに中断する。"""

    @patch("src.infra.image_click.win_keyboard.click_at")
    @patch("src.infra.image_click._locate_image_token", return_value=(50, 60, "1"))
    def test_click_on_own_window_is_blocked(
        self,
        _locate: MagicMock,
        click_at: MagicMock,
    ) -> None:
        from src.infra.image_click import ImageClickBlocked, press_image_token

        with patch(
            "src.infra.win_window.is_own_process_window_at",
            return_value=True,
        ):
            with self.assertRaises(ImageClickBlocked):
                press_image_token(
                    "image:1:skip",
                    templates={},
                    engine_name="opencv",
                    window_rect=(0, 0, 100, 100),
                )
        click_at.assert_not_called()

    @patch("src.infra.image_click.win_keyboard.click_at")
    @patch("src.infra.image_click._locate_image_token", return_value=(50, 60, "1"))
    def test_click_elsewhere_proceeds(
        self,
        _locate: MagicMock,
        click_at: MagicMock,
    ) -> None:
        from src.infra.image_click import press_image_token

        with patch(
            "src.infra.win_window.is_own_process_window_at",
            return_value=False,
        ):
            self.assertEqual(
                press_image_token(
                    "image:1",
                    templates={},
                    engine_name="opencv",
                    window_rect=(0, 0, 100, 100),
                ),
                "1",
            )
        click_at.assert_called_once_with(50, 60, button="left", double=False)

    def test_engine_reports_blocked_click_as_stopped(self) -> None:
        from src.domain.models import ExecutionContext, InputStep, WindowTarget
        from src.infra.image_click import IMAGE_CLICK_BLOCKED, ImageClickBlocked
        from src.services.input_engine import InputEngine

        stopped = MagicMock()
        error = MagicMock()
        engine = InputEngine(on_stopped=stopped, on_error=error)

        def blocked(*_a, **_k):
            raise ImageClickBlocked(IMAGE_CLICK_BLOCKED)

        engine._press_token = blocked  # type: ignore[method-assign]
        with (
            patch("src.services.input_engine.win_window") as window,
            patch("src.services.input_engine.win_keyboard") as keyboard,
            patch("src.infra.win_window_snap.set_snap_target_hwnd"),
            patch(
                "src.infra.hardware_keyboard.release_stuck_modifiers",
                return_value=[],
            ),
        ):
            keyboard.mouse_button_down.return_value = False
            window.is_foreground.return_value = True
            window.get_foreground_hwnd.return_value = 1
            window.is_own_process_window.return_value = False
            engine._run(
                [InputStep(order=1, tokens=["image:1"])],
                WindowTarget(1, "t"),
                0,
                ExecutionContext(image_templates={}),
            )
        stopped.assert_called_once_with(IMAGE_CLICK_BLOCKED)
        error.assert_not_called()


if __name__ == "__main__":
    unittest.main()
