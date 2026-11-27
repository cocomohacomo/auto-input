"""Win+矢印相当のウィンドウ操作（SendInput を使わない）。"""

from __future__ import annotations

import ctypes
import threading
from collections.abc import Callable
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

SW_RESTORE = 9
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
GA_ROOT = 2
MONITOR_DEFAULTTONEAREST = 2

_snap_state = threading.local()

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsZoomed.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMODULE
user32.GetMonitorInfoW.argtypes = [wintypes.HMODULE, ctypes.c_void_p]
user32.GetMonitorInfoW.restype = wintypes.BOOL


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def set_snap_target_hwnd(hwnd: int | None) -> None:
    """Win+矢印 API の対象ウィンドウを指定する（スレッドローカル）。"""
    _snap_state.hwnd = hwnd if hwnd else None


def get_snap_target_hwnd() -> int | None:
    """指定済みの対象ウィンドウ HWND。"""
    return getattr(_snap_state, "hwnd", None)


def _root_hwnd(hwnd: int) -> int:
    root = int(user32.GetAncestor(hwnd, GA_ROOT) or 0)
    return root or hwnd


def _resolve_snap_hwnd() -> int | None:
    """スナップ操作対象の HWND を解決する。"""
    target = get_snap_target_hwnd()
    if target and user32.IsWindow(target):
        hwnd = target
        try:
            from src.infra.win_window import WindowError, activate, is_foreground

            if not is_foreground(hwnd):
                activate(hwnd)
        except WindowError:
            pass
        return _root_hwnd(hwnd)
    fg = int(user32.GetForegroundWindow() or 0)
    if not fg:
        return None
    return _root_hwnd(fg)


def maximize_window(hwnd: int) -> bool:
    """ウィンドウを最大化する。

    ShowWindow の戻り値は成否ではなく、変更前に見えていたかである。
    配置が変わったかは呼び出し側が比較する。
    """
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.ShowWindow(hwnd, SW_MAXIMIZE)
    return True


def minimize_or_restore_window(hwnd: int) -> bool:
    """ウィンドウを最小化、または最大化解除する。"""
    if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_MINIMIZE)
    return True


def snap_window(hwnd: int, *, left: bool) -> bool:
    """ウィンドウを左右半分にスナップする。"""
    monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    if not monitor:
        return False
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return False
    work = info.rcWork
    width = (work.right - work.left) // 2
    height = work.bottom - work.top
    x = work.left if left else work.left + width
    return bool(
        user32.SetWindowPos(
            hwnd,
            0,
            x,
            work.top,
            width,
            height,
            SWP_NOZORDER | SWP_NOACTIVATE,
        )
    )


def maximize_foreground() -> bool:
    """前面ウィンドウを最大化する。"""
    hwnd = _resolve_snap_hwnd()
    if hwnd is None:
        return False
    return maximize_window(hwnd)


def minimize_or_restore_foreground() -> bool:
    """前面ウィンドウを最小化、または最大化解除する。"""
    hwnd = _resolve_snap_hwnd()
    if hwnd is None:
        return False
    return minimize_or_restore_window(hwnd)


def snap_foreground(*, left: bool) -> bool:
    """前面ウィンドウを左右半分にスナップする。"""
    hwnd = _resolve_snap_hwnd()
    if hwnd is None:
        return False
    return snap_window(hwnd, left=left)


_WIN_ARROW_HANDLERS: dict[str, Callable[[], bool]] = {
    "up": maximize_foreground,
    "down": minimize_or_restore_foreground,
    "left": lambda: snap_foreground(left=True),
    "right": lambda: snap_foreground(left=False),
}


def _hwnd_for_placement() -> int | None:
    """配置比較用の HWND。操作と同じルートウィンドウを見る。"""
    target = get_snap_target_hwnd()
    if target and user32.IsWindow(target):
        return _root_hwnd(target)
    hwnd = int(user32.GetForegroundWindow() or 0)
    if not hwnd:
        return None
    return _root_hwnd(hwnd)


def placement_signature(
    hwnd: int,
) -> tuple[bool, bool, tuple[int, int, int, int]] | None:
    """最大化・最小化・矩形。取得できないときは None。"""
    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (
        bool(user32.IsZoomed(hwnd)),
        bool(user32.IsIconic(hwnd)),
        (
            int(rect.left),
            int(rect.top),
            int(rect.right),
            int(rect.bottom),
        ),
    )


def apply_win_arrow_actions(action_keys: list[str]) -> bool:
    """Win+矢印相当の操作を API で実行する。

    API が成功を返しても、配置が変わっていなければ失敗とする。
    """
    if not action_keys:
        return False
    for key in action_keys:
        handler = _WIN_ARROW_HANDLERS.get(key.casefold())
        if handler is None:
            return False
        hwnd = _hwnd_for_placement()
        before = placement_signature(hwnd) if hwnd is not None else None
        if not handler():
            return False
        after = placement_signature(hwnd) if hwnd is not None else None
        if before is not None and after is not None and before == after:
            return False
    return True
