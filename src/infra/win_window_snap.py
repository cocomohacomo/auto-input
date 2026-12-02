"""Win+矢印相当のウィンドウ操作（SendInput を使わない）。"""

from __future__ import annotations

import ctypes
from collections.abc import Callable

from src.infra.win32_api import MONITORINFO, RECT, user32


SW_RESTORE = 9
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
GA_ROOT = 2
MONITOR_DEFAULTTONEAREST = 2


def _root_hwnd(hwnd: int) -> int:
    root = int(user32.GetAncestor(hwnd, GA_ROOT) or 0)
    return root or hwnd


def _resolve_snap_hwnd(target: int | None) -> int | None:
    """スナップ操作対象の HWND を解決する。対象が無ければ前面のウィンドウ。"""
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


def maximize_foreground(target: int | None = None) -> bool:
    """対象（無ければ前面）のウィンドウを最大化する。"""
    hwnd = _resolve_snap_hwnd(target)
    if hwnd is None:
        return False
    return maximize_window(hwnd)


def minimize_or_restore_foreground(target: int | None = None) -> bool:
    """対象（無ければ前面）のウィンドウを最小化、または最大化解除する。"""
    hwnd = _resolve_snap_hwnd(target)
    if hwnd is None:
        return False
    return minimize_or_restore_window(hwnd)


def snap_foreground(target: int | None = None, *, left: bool) -> bool:
    """対象（無ければ前面）のウィンドウを左右半分にスナップする。"""
    hwnd = _resolve_snap_hwnd(target)
    if hwnd is None:
        return False
    return snap_window(hwnd, left=left)


_WIN_ARROW_HANDLERS: dict[str, Callable[[int | None], bool]] = {
    "up": maximize_foreground,
    "down": minimize_or_restore_foreground,
    "left": lambda target: snap_foreground(target, left=True),
    "right": lambda target: snap_foreground(target, left=False),
}


def _hwnd_for_placement(target: int | None) -> int | None:
    """配置比較用の HWND。操作と同じルートウィンドウを見る。"""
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


def apply_win_arrow_actions(action_keys: list[str], target_hwnd: int | None = None) -> bool:
    """Win+矢印相当の操作を API で実行する。

    対象は target_hwnd（実行中の入力先）。無ければ前面のウィンドウ。以前はスレッドごとの
    変数で渡していたが、呼び出しの引数にした（P2-17）。
    API が成功を返しても、配置が変わっていなければ失敗とする。
    """
    if not action_keys:
        return False
    for key in action_keys:
        handler = _WIN_ARROW_HANDLERS.get(key.casefold())
        if handler is None:
            return False
        hwnd = _hwnd_for_placement(target_hwnd)
        before = placement_signature(hwnd) if hwnd is not None else None
        if not handler(target_hwnd):
            return False
        after = placement_signature(hwnd) if hwnd is not None else None
        if before is not None and after is not None and before == after:
            return False
    return True
