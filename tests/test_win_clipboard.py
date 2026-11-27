"""win_clipboard のテスト。"""

import ctypes
import unittest
from unittest.mock import MagicMock, patch

from src.infra import win_clipboard


class TestWinClipboard(unittest.TestCase):
    """クリップボード API シグネチャと set_text。"""

    def test_global_alloc_restype_is_pointer_sized(self) -> None:
        self.assertEqual(
            ctypes.sizeof(win_clipboard.kernel32.GlobalAlloc.restype),
            ctypes.sizeof(ctypes.c_void_p),
        )

    @patch("src.infra.win_clipboard.ctypes.memmove")
    @patch.object(win_clipboard.user32, "CloseClipboard")
    @patch.object(win_clipboard.user32, "SetClipboardData", return_value=1)
    @patch.object(win_clipboard.kernel32, "GlobalUnlock")
    @patch.object(win_clipboard.kernel32, "GlobalLock")
    @patch.object(win_clipboard.kernel32, "GlobalAlloc")
    @patch.object(win_clipboard.user32, "EmptyClipboard", return_value=True)
    @patch.object(win_clipboard.user32, "OpenClipboard", return_value=True)
    def test_set_text_success(
        self,
        mock_open: MagicMock,
        mock_empty: MagicMock,
        mock_alloc: MagicMock,
        mock_lock: MagicMock,
        mock_unlock: MagicMock,
        mock_set: MagicMock,
        mock_close: MagicMock,
        mock_memmove: MagicMock,
    ) -> None:
        mock_alloc.return_value = ctypes.c_void_p(0x10000)
        mock_lock.return_value = ctypes.c_void_p(0x20000)
        win_clipboard.set_text("test")
        mock_set.assert_called_once()
        mock_close.assert_called_once()
        mock_unlock.assert_called_once_with(mock_alloc.return_value)

    @patch.object(win_clipboard.user32, "CloseClipboard")
    @patch.object(win_clipboard.user32, "EmptyClipboard", return_value=True)
    @patch.object(win_clipboard.user32, "OpenClipboard", return_value=True)
    @patch.object(win_clipboard.user32, "SetClipboardData")
    def test_clear_empties_without_setting_text(
        self,
        mock_set: MagicMock,
        mock_open: MagicMock,
        mock_empty: MagicMock,
        mock_close: MagicMock,
    ) -> None:
        win_clipboard.clear()
        mock_open.assert_called_once()
        mock_empty.assert_called_once()
        mock_set.assert_not_called()
        mock_close.assert_called_once()

    @patch.object(win_clipboard.kernel32, "GlobalFree")
    @patch("src.infra.win_clipboard.ctypes.memmove")
    @patch.object(win_clipboard.user32, "CloseClipboard")
    @patch.object(
        win_clipboard.user32,
        "SetClipboardData",
        return_value=0,
    )
    @patch.object(win_clipboard.kernel32, "GlobalUnlock")
    @patch.object(win_clipboard.kernel32, "GlobalLock")
    @patch.object(win_clipboard.kernel32, "GlobalAlloc")
    @patch.object(
        win_clipboard.user32,
        "EmptyClipboard",
        return_value=True,
    )
    @patch.object(
        win_clipboard.user32,
        "OpenClipboard",
        return_value=True,
    )
    def test_set_text_frees_memory_when_set_fails(
        self,
        _open: MagicMock,
        _empty: MagicMock,
        mock_alloc: MagicMock,
        mock_lock: MagicMock,
        _unlock: MagicMock,
        _set: MagicMock,
        _close: MagicMock,
        _memmove: MagicMock,
        mock_free: MagicMock,
    ) -> None:
        handle = ctypes.c_void_p(0x10000)
        mock_alloc.return_value = handle
        mock_lock.return_value = ctypes.c_void_p(0x20000)
        with self.assertRaises(win_clipboard.ClipboardError):
            win_clipboard.set_text("test")
        mock_free.assert_called_once_with(handle)

    @patch.object(win_clipboard.user32, "CloseClipboard")
    @patch.object(win_clipboard.kernel32, "GlobalUnlock")
    @patch.object(
        win_clipboard.kernel32,
        "GlobalLock",
        return_value=None,
    )
    @patch.object(win_clipboard.user32, "GetClipboardData")
    @patch.object(
        win_clipboard.user32,
        "OpenClipboard",
        return_value=True,
    )
    def test_get_text_raises_when_lock_fails(
        self,
        _open: MagicMock,
        mock_get: MagicMock,
        _lock: MagicMock,
        _unlock: MagicMock,
        _close: MagicMock,
    ) -> None:
        mock_get.return_value = ctypes.c_void_p(0x10000)
        with self.assertRaises(win_clipboard.ClipboardError):
            win_clipboard.get_text()
        _unlock.assert_not_called()

    @patch("src.infra.win_clipboard.ctypes.wstring_at", return_value="hello")
    @patch.object(win_clipboard.user32, "CloseClipboard")
    @patch.object(win_clipboard.kernel32, "GlobalUnlock")
    @patch.object(win_clipboard.kernel32, "GlobalLock")
    @patch.object(win_clipboard.user32, "GetClipboardData")
    @patch.object(win_clipboard.user32, "OpenClipboard", return_value=True)
    def test_get_text_unlocks_clipboard_handle(
        self,
        _open: MagicMock,
        mock_get: MagicMock,
        mock_lock: MagicMock,
        mock_unlock: MagicMock,
        _close: MagicMock,
        _text: MagicMock,
    ) -> None:
        handle = ctypes.c_void_p(0x10000)
        mock_get.return_value = handle
        mock_lock.return_value = ctypes.c_void_p(0x20000)
        self.assertEqual(win_clipboard.get_text(), "hello")
        mock_unlock.assert_called_once_with(handle)


if __name__ == "__main__":
    unittest.main()
