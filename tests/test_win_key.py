"""Win キー単押しとスナップ対象 HWND のテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from src.infra import win_keyboard
from src.infra.win_window_snap import (
    apply_win_arrow_actions,
    set_snap_target_hwnd,
)


class TestPressWinKey(unittest.TestCase):
    """[Win] 単押し。"""

    def tearDown(self) -> None:
        from src.infra.win_key import clear_win_search_session

        clear_win_search_session()

    @patch("src.infra.win_key._is_start_menu_open", return_value=True)
    @patch("src.infra.win_key._focus_desktop_for_win_key", return_value=1)
    @patch("src.infra.win_key._try_shell_start_menu", return_value=False)
    @patch("src.infra.win_key._try_sendinput_win", return_value=False)
    @patch("src.infra.win_key._try_sendinput_win_vk", return_value=False)
    @patch("src.infra.win_key._try_keybd_event_win", return_value=True)
    @patch("src.infra.win_key._restore_focus_after_failed_win")
    def test_press_token_win_uses_keybd_after_keyboard_attempts(
        self,
        restore: MagicMock,
        keybd: MagicMock,
        _send_vk: MagicMock,
        _send: MagicMock,
        _shell: MagicMock,
        _focus: MagicMock,
        _verify: MagicMock,
    ) -> None:
        win_keyboard.press_token("win")
        keybd.assert_called_once()
        restore.assert_not_called()

    @patch("src.infra.win_key._is_start_menu_open", return_value=True)
    @patch("src.infra.win_key._focus_desktop_for_win_key", return_value=1)
    @patch("src.infra.win_key._try_shell_start_menu", return_value=True)
    @patch("src.infra.win_key._try_sendinput_win", return_value=False)
    @patch("src.infra.win_key._try_sendinput_win_vk", return_value=False)
    @patch("src.infra.win_key._try_keybd_event_win", return_value=False)
    @patch("src.infra.win_key._restore_focus_after_failed_win")
    def test_press_win_key_falls_back_to_shell(
        self,
        restore: MagicMock,
        _keybd: MagicMock,
        _send: MagicMock,
        _send_vk: MagicMock,
        shell: MagicMock,
        _focus: MagicMock,
        _verify: MagicMock,
    ) -> None:
        from src.infra.win_key import press_win_key

        press_win_key()
        shell.assert_called_once()
        restore.assert_not_called()

    @patch("src.infra.win_key._is_start_menu_open", return_value=True)
    @patch("src.infra.win_key._focus_desktop_for_win_key", return_value=1)
    @patch("src.infra.win_key._try_shell_start_menu", return_value=False)
    @patch("src.infra.win_key._try_sendinput_win", return_value=False)
    @patch("src.infra.win_key._try_sendinput_win_vk", return_value=True)
    @patch("src.infra.win_key._try_keybd_event_win", return_value=False)
    @patch("src.infra.win_key._restore_focus_after_failed_win")
    def test_press_win_key_prefers_sendinput_vk(
        self,
        restore: MagicMock,
        _keybd: MagicMock,
        send_vk: MagicMock,
        _send: MagicMock,
        _shell: MagicMock,
        _focus: MagicMock,
        _verify: MagicMock,
    ) -> None:
        from src.infra.win_key import press_win_key

        press_win_key()
        send_vk.assert_called_once()
        _keybd.assert_not_called()
        restore.assert_not_called()

    @patch("src.infra.win_key._is_start_menu_open", return_value=False)
    @patch("src.infra.win_key._focus_desktop_for_win_key", return_value=1)
    @patch("src.infra.win_key._try_shell_start_menu", return_value=False)
    @patch("src.infra.win_key._try_sendinput_win", return_value=False)
    @patch("src.infra.win_key._try_sendinput_win_vk", return_value=False)
    @patch("src.infra.win_key._try_keybd_event_win", return_value=False)
    @patch("src.infra.win_key._restore_focus_after_failed_win")
    def test_press_win_key_raises_when_all_fail(
        self,
        restore: MagicMock,
        _keybd: MagicMock,
        _send_vk: MagicMock,
        _send: MagicMock,
        _shell: MagicMock,
        _focus: MagicMock,
        _verify: MagicMock,
    ) -> None:
        from src.infra.win_key import press_win_key

        with self.assertRaises(win_keyboard.KeyboardError):
            press_win_key()
        restore.assert_called_once_with(1)

    @patch("src.infra.win_key.window_process_name", return_value="searchui.exe")
    @patch("src.infra.win_key.user32.GetForegroundWindow", return_value=11)
    @patch(
        "src.infra.win_key._window_class_name",
        return_value="Windows.UI.Core.CoreWindow",
    )
    def test_start_open_when_foreground_is_start_ui(
        self,
        _cls: MagicMock,
        _fg: MagicMock,
        _exe: MagicMock,
    ) -> None:
        from src.infra.win_key import _is_start_menu_open

        self.assertTrue(_is_start_menu_open())

    @patch(
        "src.infra.win_key.window_process_name",
        return_value="systemsettings.exe",
    )
    @patch("src.infra.win_key.user32.GetForegroundWindow", return_value=11)
    @patch(
        "src.infra.win_key._window_class_name",
        return_value="Windows.UI.Core.CoreWindow",
    )
    def test_start_not_open_when_settings_is_foreground(
        self,
        _cls: MagicMock,
        _fg: MagicMock,
        _exe: MagicMock,
    ) -> None:
        from src.infra.win_key import _is_start_menu_open

        self.assertFalse(_is_start_menu_open())

    @patch("src.infra.win_key.user32.EnumWindows")
    @patch("src.infra.win_key.user32.GetForegroundWindow", return_value=22)
    @patch("src.infra.win_key._window_class_name", return_value="Progman")
    def test_start_not_open_when_desktop_is_foreground(
        self,
        _cls: MagicMock,
        _fg: MagicMock,
        enum_windows: MagicMock,
    ) -> None:
        from src.infra.win_key import _is_start_menu_open

        self.assertFalse(_is_start_menu_open())
        enum_windows.assert_not_called()

    @patch("src.infra.win_key.time.sleep")
    @patch("src.infra.win_key.user32.SendInput", return_value=1)
    @patch("src.infra.win_key._win_scan_code", return_value=91)
    def test_sendinput_vk_splits_down_and_up(
        self,
        _scan: MagicMock,
        send: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        from src.infra.win_key import _try_sendinput_win_vk

        self.assertTrue(_try_sendinput_win_vk())
        self.assertEqual(send.call_count, 2)


class TestSnapTargetHwnd(unittest.TestCase):
    """対象 HWND 指定での Win+矢印 API。"""

    def tearDown(self) -> None:
        set_snap_target_hwnd(None)

    @patch("src.infra.win_window_snap.user32.GetAncestor", return_value=12345)
    @patch("src.infra.win_window_snap.maximize_window", return_value=True)
    @patch("src.infra.win_window.activate")
    @patch("src.infra.win_window.is_foreground", return_value=False)
    @patch("src.infra.win_window_snap.user32.IsWindow", return_value=True)
    @patch(
        "src.infra.win_window_snap.placement_signature",
        side_effect=[
            (False, False, (0, 0, 1, 1)),
            (True, False, (0, 0, 100, 100)),
        ],
    )
    def test_uses_target_hwnd_when_foreground_lost(
        self,
        _placement: MagicMock,
        _is_window: MagicMock,
        _is_fg: MagicMock,
        activate: MagicMock,
        maximize: MagicMock,
        _ancestor: MagicMock,
    ) -> None:
        set_snap_target_hwnd(12345)
        self.assertTrue(apply_win_arrow_actions(["up"]))
        activate.assert_called_once_with(12345)
        maximize.assert_called_once_with(12345)

    @patch(
        "src.infra.win_window_snap.placement_signature",
        return_value=(False, False, (1, 2, 3, 4)),
    )
    @patch("src.infra.win_window_snap.maximize_window", return_value=True)
    @patch("src.infra.win_window.activate")
    @patch("src.infra.win_window.is_foreground", return_value=True)
    @patch("src.infra.win_window_snap.user32.IsWindow", return_value=True)
    def test_unchanged_placement_is_failure(
        self,
        _is_window: MagicMock,
        _is_fg: MagicMock,
        _activate: MagicMock,
        _maximize: MagicMock,
        _placement: MagicMock,
    ) -> None:
        set_snap_target_hwnd(12345)
        self.assertFalse(apply_win_arrow_actions(["up"]))


class TestWinSearchLaunchActivate(unittest.TestCase):
    """[Win]→検索→Enter 後の起動アプリ前面化。"""

    def tearDown(self) -> None:
        from src.infra.win_key import clear_win_search_session

        clear_win_search_session()

    def test_activate_skipped_when_not_armed(self) -> None:
        from src.infra.win_key import activate_launched_app_after_start_search

        self.assertFalse(activate_launched_app_after_start_search(timeout_sec=0.1))

    @patch("src.infra.win_keyboard._grant_foreground_permission")
    @patch("src.infra.win_window.activate")
    @patch("src.infra.win_window.is_own_process_window", return_value=False)
    @patch("src.infra.win_key._is_shell_noise_window", return_value=False)
    @patch("src.infra.win_key._is_start_menu_open", return_value=False)
    @patch("src.infra.win_key.user32.GetForegroundWindow", return_value=99)
    def test_activate_launched_foreground(
        self,
        _fg: MagicMock,
        _start: MagicMock,
        _noise: MagicMock,
        _own: MagicMock,
        activate: MagicMock,
        _grant_kb: MagicMock,
    ) -> None:
        from src.infra.win_key import (
            activate_launched_app_after_start_search,
            arm_win_search_session,
            win_search_session_armed,
        )

        arm_win_search_session()
        self.assertTrue(win_search_session_armed())
        self.assertTrue(activate_launched_app_after_start_search(timeout_sec=0.5))
        activate.assert_called_once_with(99)
        self.assertFalse(win_search_session_armed())


if __name__ == "__main__":
    unittest.main()
