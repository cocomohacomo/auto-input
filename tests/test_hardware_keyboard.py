"""hardware_keyboard のテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from src.infra import win_keyboard
from src.infra.hardware_keyboard import (
    send_chord_from_names,
    send_chord_hold,
    send_chord_hotkey,
    send_chord_shell,
)


class TestSendChordShell(unittest.TestCase):
    """OS ショートカット向け shell スタイル送信。"""

    @patch("src.infra.hardware_keyboard.time.sleep")
    @patch("src.infra.win_keyboard._send_vk_hardware")
    def test_shift_win_s_press_reverse_order(
        self,
        send: MagicMock,
        sleep: MagicMock,
    ) -> None:
        send_chord_shell(
            [win_keyboard.VK_LSHIFT, win_keyboard.VK_LWIN],
            [ord("S")],
            step_delay_sec=0.05,
        )
        calls = [(args[0], kwargs.get("key_up", False)) for args, kwargs in send.call_args_list]
        self.assertEqual(
            calls,
            [
                (win_keyboard.VK_LSHIFT, False),
                (win_keyboard.VK_LWIN, False),
                (ord("S"), False),
                (ord("S"), True),
                (win_keyboard.VK_LWIN, True),
                (win_keyboard.VK_LSHIFT, True),
            ],
        )
        self.assertEqual(sleep.call_count, 6)
        sleep.assert_called_with(0.05)


class TestSendChordHotkey(unittest.TestCase):
    """修飾キー長押し + キー repeat。"""

    @patch("src.infra.hardware_keyboard.time.sleep")
    @patch("src.infra.win_keyboard._send_vk_hardware")
    def test_alt_tab_repeat(
        self,
        send: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        send_chord_hotkey(
            [win_keyboard.VK_LMENU],
            win_keyboard.VK_TAB,
            repeat=3,
            step_delay_sec=0.05,
        )
        downs = sum(
            1
            for args, kwargs in send.call_args_list
            if args[0] == win_keyboard.VK_TAB and not kwargs.get("key_up")
        )
        self.assertEqual(downs, 3)

    @patch("src.infra.hardware_keyboard.time.sleep")
    @patch("src.infra.win_keyboard._send_vk_hardware")
    @patch("src.infra.hardware_keyboard._failsafe_check")
    def test_releases_only_keys_already_down(
        self,
        failsafe: MagicMock,
        send: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        from src.infra.win_keyboard import FailSafeError

        failsafe.side_effect = [None, None, FailSafeError("stop")]
        with self.assertRaises(FailSafeError):
            send_chord_hotkey(
                [win_keyboard.VK_LMENU],
                win_keyboard.VK_TAB,
                step_delay_sec=0.05,
            )
        calls = [
            (args[0], kwargs.get("key_up", False))
            for args, kwargs in send.call_args_list
        ]
        self.assertEqual(
            calls,
            [
                (win_keyboard.VK_LMENU, False),
                (win_keyboard.VK_TAB, False),
                (win_keyboard.VK_TAB, True),
                (win_keyboard.VK_LMENU, True),
            ],
        )

    @patch("src.infra.hardware_keyboard.time.sleep")
    @patch("src.infra.win_keyboard._send_vk_hardware")
    def test_win_modifier_release_stays_extended(
        self,
        send: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        send_chord_hotkey(
            [win_keyboard.VK_LWIN],
            win_keyboard.VK_TAB,
            step_delay_sec=0,
        )
        win_ups = [
            kwargs
            for args, kwargs in send.call_args_list
            if args[0] == win_keyboard.VK_LWIN and kwargs.get("key_up")
        ]
        self.assertEqual(len(win_ups), 1)
        self.assertTrue(win_ups[0].get("extended"))


class TestSendChordHoldExtendedFlags(unittest.TestCase):
    """修飾キー長押し＋複数アクション。"""

    @patch("src.infra.hardware_keyboard.time.sleep")
    @patch("src.infra.win_keyboard._send_vk_hardware")
    def test_short_extended_flags_still_send_every_action(
        self,
        send: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        send_chord_hold(
            [win_keyboard.VK_LCONTROL],
            [win_keyboard.VK_TAB, win_keyboard.VK_LEFT],
            action_extended_flags=[False],
            step_delay_sec=0,
        )
        sent = [args[0] for args, _kwargs in send.call_args_list]
        self.assertEqual(
            sent.count(win_keyboard.VK_LEFT),
            2,
        )


class TestSendChordFromNames(unittest.TestCase):
    """名前指定からの分岐。"""

    @patch("src.infra.hardware_keyboard.send_chord_shell")
    @patch("src.infra.win_keyboard._check_failsafe")
    @patch("src.infra.win_keyboard._grant_foreground_permission")
    def test_win_combo_uses_shell_style(
        self,
        _grant: MagicMock,
        _safe: MagicMock,
        shell: MagicMock,
    ) -> None:
        send_chord_from_names(["shift", "win"], ["s"])
        shell.assert_called_once()

    @patch("src.infra.hardware_keyboard.send_chord_hotkey")
    @patch("src.infra.win_keyboard._check_failsafe")
    @patch("src.infra.win_keyboard._grant_foreground_permission")
    def test_win_repeat_uses_hotkey_style(
        self,
        _grant: MagicMock,
        _safe: MagicMock,
        hotkey: MagicMock,
    ) -> None:
        send_chord_from_names(["win"], ["tab"], repeat=2)
        hotkey.assert_called_once()

    @patch("src.infra.hardware_keyboard.send_chord_hold")
    @patch("src.infra.win_keyboard._check_failsafe")
    @patch("src.infra.win_keyboard._grant_foreground_permission")
    def test_win_multi_action_uses_hold_style(
        self,
        _grant: MagicMock,
        _safe: MagicMock,
        hold: MagicMock,
    ) -> None:
        send_chord_from_names(["win"], ["tab", "left"])
        hold.assert_called_once()

    @patch("src.infra.hardware_keyboard.send_chord_hotkey")
    @patch("src.infra.win_keyboard._check_failsafe")
    @patch("src.infra.win_keyboard._grant_foreground_permission")
    def test_non_win_hotkey_uses_hotkey_style(
        self,
        _grant: MagicMock,
        _safe: MagicMock,
        hotkey: MagicMock,
    ) -> None:
        send_chord_from_names(["alt"], ["tab"], repeat=2)
        hotkey.assert_called_once()


class TestSendChordHold(unittest.TestCase):
    """修飾キー長押し + 順次キー。"""

    @patch("src.infra.hardware_keyboard.time.sleep")
    @patch("src.infra.win_keyboard._send_vk_hardware")
    def test_hold_down_forward_up_reverse(
        self,
        send: MagicMock,
        sleep: MagicMock,
    ) -> None:
        send_chord_hold(
            [win_keyboard.VK_LMENU],
            [win_keyboard.VK_TAB, win_keyboard.VK_TAB],
            step_delay_sec=0.05,
        )
        calls = [(args[0], kwargs.get("key_up", False)) for args, kwargs in send.call_args_list]
        self.assertEqual(
            calls,
            [
                (win_keyboard.VK_LMENU, False),
                (win_keyboard.VK_TAB, False),
                (win_keyboard.VK_TAB, True),
                (win_keyboard.VK_TAB, False),
                (win_keyboard.VK_TAB, True),
                (win_keyboard.VK_LMENU, True),
            ],
        )
        self.assertEqual(sleep.call_count, 6)
        sleep.assert_called_with(0.05)


class TestModifierPressOrder(unittest.TestCase):
    """修飾キー押下順（OS 向け固定順）。"""

    @patch("src.infra.hardware_keyboard.send_chord_shell")
    @patch("src.infra.win_keyboard._check_failsafe")
    @patch("src.infra.win_keyboard._grant_foreground_permission")
    def test_shift_win_uses_win_before_shift(
        self,
        _grant: MagicMock,
        _safe: MagicMock,
        shell: MagicMock,
    ) -> None:
        send_chord_from_names(["shift", "win"], ["s"])
        shell.assert_called_once()
        mod_vks = shell.call_args.args[0]
        self.assertEqual(mod_vks[0], win_keyboard.VK_LWIN)
        self.assertEqual(mod_vks[1], win_keyboard.VK_LSHIFT)


class TestExtendedKeyFlag(unittest.TestCase):
    """Win 付き shell 送信で拡張キーフラグを維持する。"""

    @patch("src.infra.hardware_keyboard.time.sleep")
    @patch("src.infra.win_keyboard._check_failsafe")
    @patch("src.infra.win_keyboard._grant_foreground_permission")
    @patch("src.infra.win_keyboard._send_vk_hardware")
    def test_win_home_is_extended_on_down_and_up(
        self,
        send: MagicMock,
        _grant: MagicMock,
        _safe: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        send_chord_from_names(["win"], ["home"])
        home_flags = [
            kwargs.get("extended")
            for args, kwargs in send.call_args_list
            if args[0] == win_keyboard.VK_HOME
        ]
        self.assertEqual(home_flags, [True, True])


class TestReleaseStuckModifiers(unittest.TestCase):
    """修飾キーの解放。"""

    @patch("src.infra.hardware_keyboard.time.sleep")
    @patch("src.infra.win_keyboard._check_failsafe")
    @patch("src.infra.win_keyboard._send_vk_hardware")
    def test_key_up_failure_is_reported_after_sweep(
        self,
        send: MagicMock,
        _safe: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        def fail_up(
            vk: int,
            key_up: bool = False,
            extended: bool | None = None,
            on_event: object = None,
        ) -> None:
            del vk, extended, on_event
            if key_up:
                raise win_keyboard.KeyboardError("up")

        send.side_effect = fail_up
        with self.assertRaises(win_keyboard.KeyboardError) as ctx:
            send_chord_hotkey(
                [win_keyboard.VK_LMENU],
                ord("A"),
            )
        self.assertIn("解放できませんでした", str(ctx.exception))
        ups = [
            args[0]
            for args, kwargs in send.call_args_list
            if kwargs.get("key_up")
        ]
        self.assertIn(ord("A"), ups)
        self.assertIn(win_keyboard.VK_LMENU, ups)

    @patch("src.infra.win_keyboard._send_vk_hardware")
    def test_release_stuck_modifiers_keeps_going(
        self,
        send: MagicMock,
    ) -> None:
        from src.infra.hardware_keyboard import release_stuck_modifiers

        def fail_shift(
            vk: int,
            key_up: bool = False,
            extended: bool | None = None,
            on_event: object = None,
        ) -> None:
            del key_up, extended, on_event
            if vk == win_keyboard.VK_LSHIFT:
                raise win_keyboard.KeyboardError("shift")

        send.side_effect = fail_shift
        release_stuck_modifiers()
        released = [args[0] for args, _kwargs in send.call_args_list]
        for vk in win_keyboard.STUCK_MODIFIER_VKS:
            self.assertIn(vk, released)


if __name__ == "__main__":
    unittest.main()
