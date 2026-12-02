"""プロセスが管理者として（昇格して）動いているかを調べる。

Windows は、通常の権限で動くアプリから管理者として動くアプリへのキー入力を黙って捨てる（UIPI）。
入力先が管理者として動いていて Auto-Input がそうでないときは、実行しても何も入らないので、
開始前に知らせる。

調べられないとき（権限が足りない・API の失敗）は None を返し、開始は止めない。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from src.infra.win32_api import advapi32, kernel32, user32

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION = 20  # TOKEN_INFORMATION_CLASS.TokenElevation


def _token_elevated(process: object) -> bool | None:
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        elevation = wintypes.DWORD(0)
        size = wintypes.DWORD(0)
        ok = advapi32.GetTokenInformation(
            token, TOKEN_ELEVATION, ctypes.byref(elevation), ctypes.sizeof(elevation), ctypes.byref(size)
        )
        if not ok:
            return None
        return bool(elevation.value)
    finally:
        kernel32.CloseHandle(token)


def current_process_elevated() -> bool | None:
    """Auto-Input 自身が管理者として動いているか。"""
    try:
        return _token_elevated(kernel32.GetCurrentProcess())
    except (OSError, ctypes.ArgumentError):
        return None


def window_process_elevated(hwnd: int) -> bool | None:
    """ウィンドウを持つプロセスが管理者として動いているか。分からなければ None。"""
    if not hwnd:
        return None
    try:
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None
        process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not process:
            return None
        try:
            return _token_elevated(process)
        finally:
            kernel32.CloseHandle(process)
    except (OSError, ctypes.ArgumentError):
        return None


def input_blocked_by_elevation(hwnd: int) -> bool:
    """入力先が管理者として動き、Auto-Input はそうでない（入力が届かない）と確かに分かるとき True。"""
    if window_process_elevated(hwnd) is not True:
        return False
    return current_process_elevated() is False
