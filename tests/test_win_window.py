"""win_window のテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from src.infra import win_window


class TestWinWindowActivate(unittest.TestCase):
    """activate のフォールバック。"""

    @patch.object(win_window.user32, "SwitchToThisWindow", create=True)
    @patch.object(win_window.user32, "keybd_event")
    @patch.object(win_window.user32, "SetWindowPos")
    @patch.object(win_window.user32, "AttachThreadInput")
    @patch.object(win_window.user32, "SetForegroundWindow")
    @patch.object(win_window.user32, "ShowWindow")
    @patch.object(win_window.user32, "BringWindowToTop")
    @patch.object(win_window.user32, "IsIconic", return_value=False)
    @patch.object(win_window.user32, "IsWindow", return_value=True)
    @patch.object(win_window.user32, "GetForegroundWindow")
    @patch.object(win_window.user32, "GetWindowThreadProcessId")
    def test_activate_uses_thread_input(
        self,
        mock_thread: MagicMock,
        mock_fg: MagicMock,
        mock_is_window: MagicMock,
        mock_iconic: MagicMock,
        mock_bring: MagicMock,
        mock_show: MagicMock,
        mock_set_fg: MagicMock,
        mock_attach: MagicMock,
        mock_pos: MagicMock,
        mock_keybd: MagicMock,
        mock_switch: MagicMock,
    ) -> None:
        mock_thread.side_effect = [10, 20]
        mock_fg.side_effect = [100, 200, 200]
        mock_attach.return_value = True
        win_window.activate(200)
        mock_set_fg.assert_called()
        mock_attach.assert_called()

    @patch.object(win_window.user32, "SwitchToThisWindow", create=True)
    @patch.object(win_window.user32, "keybd_event")
    @patch.object(win_window.user32, "SetWindowPos")
    @patch.object(win_window.user32, "AttachThreadInput", return_value=False)
    @patch.object(win_window.user32, "SetForegroundWindow")
    @patch.object(win_window.user32, "ShowWindow")
    @patch.object(win_window.user32, "BringWindowToTop")
    @patch.object(win_window.user32, "IsIconic", return_value=False)
    @patch.object(win_window.user32, "IsWindow", return_value=True)
    @patch.object(win_window.user32, "GetForegroundWindow")
    @patch.object(win_window.user32, "GetWindowThreadProcessId", return_value=1)
    def test_activate_raises_when_all_fail(
        self,
        mock_thread: MagicMock,
        mock_fg: MagicMock,
        mock_is_window: MagicMock,
        mock_iconic: MagicMock,
        mock_bring: MagicMock,
        mock_show: MagicMock,
        mock_set_fg: MagicMock,
        mock_attach: MagicMock,
        mock_pos: MagicMock,
        mock_keybd: MagicMock,
        mock_switch: MagicMock,
    ) -> None:
        mock_fg.return_value = 100
        with self.assertRaises(win_window.WindowError):
            win_window.activate(200)


if __name__ == "__main__":
    unittest.main()
