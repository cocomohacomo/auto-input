"""Win32 クリップボード操作。"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
CLIPBOARD_RETRIES = 5
CLIPBOARD_RETRY_MS = 50


class ClipboardError(Exception):
    """クリップボード操作失敗。"""


kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE


def _open_clipboard(owner: int | None = None) -> None:
    """クリップボードを開く（他プロセス占有時は短時間リトライ）。"""
    hwnd = owner if owner is not None else None
    for attempt in range(CLIPBOARD_RETRIES):
        if user32.OpenClipboard(hwnd):
            return
        if attempt + 1 < CLIPBOARD_RETRIES:
            time.sleep(CLIPBOARD_RETRY_MS / 1000.0)
    err = ctypes.get_last_error()
    raise ClipboardError(f"OpenClipboard failed (error={err})")


def set_text(text: str, *, owner: int | None = None) -> None:
    """Unicode テキストをクリップボードへ設定する。"""
    _open_clipboard(owner)
    h_global = None
    transferred = False
    try:
        if not user32.EmptyClipboard():
            err = ctypes.get_last_error()
            raise ClipboardError(f"EmptyClipboard failed (error={err})")

        data = text.encode("utf-16-le") + b"\x00\x00"
        h_global = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h_global:
            err = ctypes.get_last_error()
            raise ClipboardError(f"GlobalAlloc failed (error={err})")

        locked = kernel32.GlobalLock(h_global)
        if not locked:
            err = ctypes.get_last_error()
            raise ClipboardError(f"GlobalLock failed (error={err})")

        try:
            ctypes.memmove(locked, data, len(data))
        finally:
            kernel32.GlobalUnlock(h_global)

        if not user32.SetClipboardData(CF_UNICODETEXT, h_global):
            err = ctypes.get_last_error()
            raise ClipboardError(
                f"SetClipboardData failed (error={err})",
            )
        transferred = True
    finally:
        if h_global and not transferred:
            kernel32.GlobalFree(h_global)
        user32.CloseClipboard()


def clear(*, owner: int | None = None) -> None:
    """クリップボードを空にする（EmptyClipboard）。"""
    _open_clipboard(owner)
    try:
        if not user32.EmptyClipboard():
            err = ctypes.get_last_error()
            raise ClipboardError(f"EmptyClipboard failed (error={err})")
    finally:
        user32.CloseClipboard()


def get_sequence_number() -> int:
    """クリップボード更新シーケンス番号。"""
    return int(user32.GetClipboardSequenceNumber())


def get_text(*, owner: int | None = None) -> str:
    """クリップボードの Unicode テキストを取得する。"""
    _open_clipboard(owner)
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        locked = kernel32.GlobalLock(handle)
        if not locked:
            err = ctypes.get_last_error()
            raise ClipboardError(
                f"クリップボードを読めません (error={err})",
            )
        try:
            return ctypes.wstring_at(locked)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()
