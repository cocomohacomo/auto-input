"""二重起動の防止（名前付きミューテックス）と、先に開いている画面の呼び出し。

2 つ目の Auto-Input を開くと、同じ config.json を 2 つの画面が書き換えて設定が消えたり、
同じホットキーを取り合って開始キーが効かなくなったりする。2 つ目は開かず、1 つ目を前面に出す。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from src.infra.win32_api import WNDENUMPROC, kernel32, user32

# ログオン中のユーザーごとに 1 つ（Local\）。別ユーザーのセッションとは別に数える。
MUTEX_NAME = "Local\\Auto-Input.SingleInstance"
ERROR_ALREADY_EXISTS = 183
SW_RESTORE = 9
_TK_WINDOW_CLASS = "TkTopLevel"
_TITLE_PREFIX = "Auto-Input v"


class SingleInstance:
    """起動中ずっと持っておくミューテックス。release() かプロセス終了で放す。"""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self._name = name
        self._handle: object = None
        self.already_running = False
        self.acquire_failed = False
        self.acquire_error: int | None = None

    def acquire(self) -> bool:
        """自分が 1 つ目なら True。2 つ目なら False（ミューテックスは持たない）。

        ミューテックスを作れない（権限・API の失敗）ときは安全側に倒して False を返す。
        """
        handle = kernel32.CreateMutexW(None, False, self._name)
        last_error = ctypes.get_last_error()
        if not handle:
            self.acquire_failed = True
            self.acquire_error = last_error
            return False
        if last_error == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            self.already_running = True
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is not None:
            kernel32.CloseHandle(self._handle)
            self._handle = None


def _window_text(hwnd: int, getter) -> str:  # noqa: ANN001 - user32 の関数
    buffer = ctypes.create_unicode_buffer(256)
    getter(hwnd, buffer, len(buffer))
    return buffer.value


def find_existing_window() -> int:
    """ほかのプロセスで開いている Auto-Input の画面。無ければ 0。"""
    own_pid = int(kernel32.GetCurrentProcessId() or 0)
    found: list[int] = []

    def _visit(hwnd, _lparam) -> bool:  # noqa: ANN001 - EnumWindows のコールバック
        if not user32.IsWindowVisible(hwnd):
            return True
        if _window_text(hwnd, user32.GetClassNameW) != _TK_WINDOW_CLASS:
            return True
        if not _window_text(hwnd, user32.GetWindowTextW).startswith(_TITLE_PREFIX):
            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if own_pid and pid.value == own_pid:
            return True
        found.append(int(hwnd or 0))
        return False

    user32.EnumWindows(WNDENUMPROC(_visit), 0)
    return found[0] if found else 0


def bring_existing_to_front() -> bool:
    """先に開いている画面を元の大きさに戻して前面に出す。見つかれば True。"""
    hwnd = find_existing_window()
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
    return True
