"""人のキー・マウス操作を記録する（C1）。専用スレッドで低レベルフックを張る。

- Auto-Input 自身が送った操作（注入フラグ付き）と、自分のウィンドウ上の操作は記録しない
- 停止・一時停止のホットキーとして使うキーは記録しない（記録を止める操作が残らないように）
- フックの中では重い処理をしない（ウィンドウのタイトルは送信待ちの無い関数で取る）
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

from src.domain.recording import RecordedEvent
from src.infra import win_window
from src.infra.debug_log import debug_log

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_MOUSEWHEEL = 0x020A
WM_QUIT = 0x0012
LLKHF_INJECTED = 0x10
LLMHF_INJECTED = 0x01
GA_ROOT = 2

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
PM_NOREMOVE = 0

# ctypes.WinDLL は呼ぶたびに別の関数オブジェクトになるので、このモジュールでも型を宣言する。
# 宣言しないと 64bit 版で lParam（ポインタ）が 32bit 整数に入らず CallNextHookEx が例外になる。
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.InternalGetWindowText.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PeekMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


def _quick_title(hwnd: int) -> str:
    """ウィンドウのタイトル（応答しないウィンドウでも待たない）。"""
    buffer = ctypes.create_unicode_buffer(256)
    user32.InternalGetWindowText(wintypes.HWND(hwnd), buffer, 256)
    return buffer.value


class InputRecorder:
    """start() から stop() までの人の操作を集める。"""

    def __init__(self, *, ignore_vks: set[int] | None = None) -> None:
        self._ignore_vks = set(ignore_vks or ())
        self._events: list[RecordedEvent] = []
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._ok = False
        self._procs: list[object] = []

    @property
    def events(self) -> list[RecordedEvent]:
        with self._lock:
            return list(self._events)

    def start(self) -> bool:
        """記録を始める。フックを張れたら True。"""
        self._thread = threading.Thread(target=self._run, daemon=True, name="input-recorder")
        self._thread.start()
        self._ready.wait(timeout=3.0)
        return self._ok

    def stop(self) -> list[RecordedEvent]:
        """記録を止め、集めた操作を返す。"""
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        return self.events

    def _add(self, event: RecordedEvent) -> None:
        with self._lock:
            self._events.append(event)

    def _on_key(self, n_code: int, w_param: int, l_param: int) -> int:
        try:
            if n_code >= 0 and l_param:
                info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(info.vkCode)
                if not info.flags & LLKHF_INJECTED and vk not in self._ignore_vks:
                    hwnd = int(user32.GetForegroundWindow() or 0)
                    if hwnd and not win_window.is_own_process_window(hwnd):
                        self._add(
                            RecordedEvent(
                                time=time.monotonic(),
                                kind="key",
                                vk=vk,
                                up=w_param in (WM_KEYUP, WM_SYSKEYUP),
                                window_title=_quick_title(hwnd),
                            )
                        )
        except Exception as exc:  # noqa: BLE001 - フックで例外を出さない
            debug_log("recorder.key_failed", error=repr(exc))
        return int(user32.CallNextHookEx(None, n_code, w_param, l_param))

    def _on_mouse(self, n_code: int, w_param: int, l_param: int) -> int:
        try:
            if n_code >= 0 and l_param and w_param in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MOUSEWHEEL):
                info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if not info.flags & LLMHF_INJECTED:
                    self._add_mouse(w_param, info)
        except Exception as exc:  # noqa: BLE001
            debug_log("recorder.mouse_failed", error=repr(exc))
        return int(user32.CallNextHookEx(None, n_code, w_param, l_param))

    def _add_mouse(self, w_param: int, info: MSLLHOOKSTRUCT) -> None:
        x, y = int(info.pt.x), int(info.pt.y)
        if w_param == WM_MOUSEWHEEL:
            delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value // 120
            self._add(RecordedEvent(time=time.monotonic(), kind="wheel", delta=delta))
            return
        point = wintypes.POINT(x, y)
        hwnd = int(user32.GetAncestor(user32.WindowFromPoint(point), GA_ROOT) or 0)
        if not hwnd or win_window.is_own_process_window(hwnd):
            return
        left, top, _right, _bottom = win_window.get_window_rect(hwnd)
        self._add(
            RecordedEvent(
                time=time.monotonic(),
                kind="click",
                button="right" if w_param == WM_RBUTTONDOWN else "left",
                x=x - left,
                y=y - top,
                window_title=_quick_title(hwnd),
            )
        )

    def _run(self) -> None:
        self._thread_id = int(kernel32.GetCurrentThreadId())
        # stop() の WM_QUIT を必ず受け取れるよう、準備完了を知らせる前にメッセージキューを作る。
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)
        key_proc = HOOKPROC(self._on_key)
        mouse_proc = HOOKPROC(self._on_mouse)
        self._procs = [key_proc, mouse_proc]
        key_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, key_proc, None, 0)
        mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, mouse_proc, None, 0)
        self._ok = bool(key_hook and mouse_hook)
        self._ready.set()
        try:
            if not self._ok:
                debug_log("recorder.hook_failed", error=ctypes.get_last_error())
                return
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hook in (key_hook, mouse_hook):
                if hook:
                    user32.UnhookWindowsHookEx(hook)
