"""ホットキーに消費されたあとの物理キー押下を記録する。"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

from src.infra.debug_log import debug_log

WH_KEYBOARD_LL = 13
LLKHF_UP = 0x0080
# SendInput などで注入されたキー（Auto-Input 自身の送信を含む）。人の操作ではない。
LLKHF_INJECTED = 0x0010

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5

_SIDE_KEYS: dict[int, tuple[int, int]] = {
    VK_SHIFT: (VK_LSHIFT, VK_RSHIFT),
    VK_CONTROL: (VK_LCONTROL, VK_RCONTROL),
    VK_MENU: (VK_LMENU, VK_RMENU),
}

user32 = ctypes.WinDLL("user32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(
    LRESULT,
    ctypes.c_int,
    wintypes.WPARAM,
    wintypes.LPARAM,
)
user32.SetWindowsHookExW.argtypes = [
    ctypes.c_int,
    HOOKPROC,
    wintypes.HINSTANCE,
    wintypes.DWORD,
]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [
    ctypes.c_void_p,
    ctypes.c_int,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL

_lock = threading.Lock()
_down: set[int] = set()
# 人がキーを押した回数（注入されたキーは数えない）。実行中の利用者操作の検知に使う。
_user_key_downs = 0
_hook: int | None = None
_proc: object | None = None


class KBDLLHOOKSTRUCT(ctypes.Structure):
    """低レベルキーボードフックのキー情報。"""

    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


def note_key(vk: int, *, is_up: bool) -> None:
    """物理キーの押下または解放を記録する。"""
    code = int(vk)
    with _lock:
        if is_up:
            _down.discard(code)
            return
        _down.add(code)


def note_user_key_down() -> None:
    """人がキーを押したことを記録する。"""
    global _user_key_downs
    with _lock:
        _user_key_downs += 1


def user_key_down_count() -> int:
    """これまでに人がキーを押した回数（注入キーを除く）。"""
    with _lock:
        return _user_key_downs


def is_down(vk: int) -> bool:
    """記録上、そのキーまたは左右の側キーが押されているか。"""
    code = int(vk)
    with _lock:
        if code in _down:
            return True
        sides = _SIDE_KEYS.get(code)
        if sides is None:
            return False
        return any(side in _down for side in sides)


def clear() -> None:
    """記録を消す。テスト用。"""
    with _lock:
        _down.clear()


def _on_hook(n_code: int, w_param: int, l_param: int) -> int:
    """キーイベントを記録して次のフックへ渡す。"""
    if n_code >= 0 and l_param:
        try:
            info = ctypes.cast(
                l_param,
                ctypes.POINTER(KBDLLHOOKSTRUCT),
            ).contents
            is_up = bool(info.flags & LLKHF_UP)
            note_key(int(info.vkCode), is_up=is_up)
            if not is_up and not info.flags & LLKHF_INJECTED:
                note_user_key_down()
        except Exception as exc:
            debug_log(
                "physical_keys.hook_callback_failed",
                error=repr(exc),
            )
    try:
        return int(user32.CallNextHookEx(_hook or 0, n_code, w_param, l_param))
    except Exception as exc:
        debug_log(
            "physical_keys.call_next_hook_failed",
            error=repr(exc),
        )
        return 0


def install_hook() -> bool:
    """このスレッドのメッセージループで物理キーを監視する。"""
    global _hook, _proc
    if _hook:
        return True
    try:
        _proc = HOOKPROC(_on_hook)
        handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, _proc, None, 0)
    except Exception as exc:
        debug_log(
            "physical_keys.install_hook_failed",
            error=repr(exc),
        )
        _proc = None
        return False
    if not handle:
        debug_log(
            "physical_keys.install_hook_rejected",
            win_error=ctypes.get_last_error(),
        )
        _proc = None
        return False
    _hook = int(handle)
    return True


def uninstall_hook() -> None:
    """監視を外す。"""
    global _hook, _proc
    handle = _hook
    _hook = None
    _proc = None
    if handle:
        try:
            removed = bool(user32.UnhookWindowsHookEx(handle))
        except Exception as exc:
            debug_log(
                "physical_keys.uninstall_hook_failed",
                error=repr(exc),
            )
        else:
            if not removed:
                debug_log(
                    "physical_keys.uninstall_hook_rejected",
                    win_error=ctypes.get_last_error(),
                )
    clear()
