"""Win32 ウィンドウ（入力先の情報・前面化・自アプリ判定）。"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from src.domain.models import WindowTarget

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SendMessageW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.SendMessageW.restype = wintypes.LPARAM

SW_RESTORE = 9
SW_SHOW = 5
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
VK_MENU = 0x12


class WindowError(Exception):
    """ウィンドウ操作失敗。"""


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


EnumWindowsProc = ctypes.WINFUNCTYPE(
    wintypes.BOOL,
    wintypes.HWND,
    wintypes.LPARAM,
)


def _get_window_text(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _get_class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _get_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return 0, 0, 0, 0
    return rect.left, rect.top, rect.right, rect.bottom


def get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """対象ウィンドウの現在の画面矩形。失敗時は空矩形。"""
    if not hwnd:
        return 0, 0, 0, 0
    return _get_rect(int(hwnd))


def make_target(hwnd: int) -> WindowTarget:
    """HWND から WindowTarget を生成する。"""
    return _make_target(hwnd)


def _make_target(hwnd: int) -> WindowTarget:
    left, top, right, bottom = _get_rect(hwnd)
    return WindowTarget(
        hwnd=hwnd,
        title=_get_window_text(hwnd),
        class_name=_get_class_name(hwnd),
        width=max(0, right - left),
        height=max(0, bottom - top),
        left=left,
        top=top,
        is_child=False,
    )


def is_valid_target(hwnd: int, *, self_hwnd: int) -> bool:
    """選択済み HWND がまだ有効か。"""
    if not hwnd or hwnd == self_hwnd:
        return False
    return bool(user32.IsWindow(hwnd))


def is_own_process_window(hwnd: int) -> bool:
    """Auto-Input 自身のプロセスのウィンドウか（メイン・設定・パレット等すべて）。"""
    import os

    if not hwnd:
        return False
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value) == os.getpid()


GA_ROOT = 2


def own_process_window_rects() -> list[tuple[int, int, int, int]]:
    """画面に表示中の、Auto-Input 自身のトップレベルウィンドウの矩形。

    「最前面固定」で入力先に重なっていることがあるため、画像マッチで
    自分の画面を拾ったり、自分の画面をクリックしたりしないよう使う。
    """
    rects: list[tuple[int, int, int, int]] = []

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        if not is_own_process_window(int(hwnd)):
            return True
        left, top, right, bottom = _get_rect(int(hwnd))
        if right > left and bottom > top:
            rects.append((left, top, right, bottom))
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return rects


def is_own_process_window_at(x: int, y: int) -> bool:
    """画面上の点 (x, y) に Auto-Input 自身のウィンドウがあるか。"""
    hwnd = user32.WindowFromPoint(POINT(int(x), int(y)))
    if not hwnd:
        return False
    root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    return is_own_process_window(int(root))


def window_title(hwnd: int) -> str:
    """ウィンドウのタイトル。取れなければ空文字。"""
    if not hwnd:
        return ""
    try:
        return _get_window_text(int(hwnd))
    except Exception:
        return ""


def get_foreground_hwnd() -> int:
    """前面ウィンドウの HWND。"""
    return int(user32.GetForegroundWindow())


def is_foreground(hwnd: int) -> bool:
    """指定 HWND が前面ウィンドウか。"""
    return user32.GetForegroundWindow() == hwnd


def _is_foreground(hwnd: int) -> bool:
    return is_foreground(hwnd)


def _activate_with_thread_input(hwnd: int) -> bool:
    foreground = user32.GetForegroundWindow()
    fg_thread = (
        user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    )
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)
    attached = False
    try:
        if fg_thread and fg_thread != target_thread:
            attached = bool(
                user32.AttachThreadInput(fg_thread, target_thread, True)
            )
        user32.BringWindowToTop(hwnd)
        user32.ShowWindow(hwnd, SW_SHOW)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(fg_thread, target_thread, False)
    return _is_foreground(hwnd)


def _activate_with_topmost(hwnd: int) -> bool:
    flags = SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
    user32.SetForegroundWindow(hwnd)
    return _is_foreground(hwnd)


def _activate_with_alt_trick(hwnd: int) -> bool:
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY, 0)
    try:
        user32.SetForegroundWindow(hwnd)
    finally:
        user32.keybd_event(
            VK_MENU, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0
        )
    return _is_foreground(hwnd)


def _activate_with_switch(hwnd: int) -> bool:
    try:
        switch = user32.SwitchToThisWindow
    except AttributeError:
        return False
    switch(hwnd, True)
    return _is_foreground(hwnd)


def activate(hwnd: int) -> None:
    """ウィンドウを前面に表示してアクティブ化する。"""
    if not user32.IsWindow(hwnd):
        raise WindowError("Invalid window handle")
    if _is_foreground(hwnd):
        return

    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)

    for attempt in (
        _activate_with_thread_input,
        _activate_with_topmost,
        _activate_with_alt_trick,
        _activate_with_switch,
    ):
        if attempt(hwnd):
            return

    raise WindowError("SetForegroundWindow failed")
