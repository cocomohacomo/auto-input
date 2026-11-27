"""開始ホットキー（RegisterHotKey）の監視。"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Callable

from src.domain.trigger_parse import HotkeySpec
from src.infra.app_log import write
from src.infra.debug_log import debug_log
from src.infra.physical_keys import install_hook, uninstall_hook

user32 = ctypes.WinDLL("user32", use_last_error=True)

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_USER = 0x0400
PM_NOREMOVE = 0
HOTKEY_ID = 1


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class HotkeyListener:
    """グローバルホットキーで入力開始を検出する。"""

    def __init__(
        self,
        hotkey: HotkeySpec,
        on_hotkey: Callable[[], None],
        *,
        is_enabled: Callable[[], bool] | None = None,
    ) -> None:
        self._hotkey = hotkey
        self._on_hotkey = on_hotkey
        self._is_enabled = is_enabled or (lambda: True)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._registered = False

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def set_hotkey(self, hotkey: HotkeySpec) -> None:
        self._hotkey = hotkey

    def start(self) -> bool:
        """監視を開始する。ホットキーを登録できたら True。"""
        if self.is_running:
            return self._registered
        self._stop.clear()
        self._ready.clear()
        self._registered = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        return self._registered

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            ident = thread.ident
            if ident is not None:
                user32.PostThreadMessageW(ident, WM_QUIT, 0, 0)
            thread.join(timeout=2.0)
            if thread.is_alive():
                self._unregister()
        self._thread = None
        self._registered = False

    def _ensure_message_queue(self) -> None:
        """GetMessage より前に、このスレッドのメッセージキューを作る。

        キューが無いと PostThreadMessage の WM_QUIT が届かず、
        停止が最大 2 秒待ったあと監視スレッドが残る。
        """
        msg = MSG()
        user32.PeekMessageW(
            ctypes.byref(msg),
            None,
            WM_USER,
            WM_USER,
            PM_NOREMOVE,
        )

    def _unregister(self) -> None:
        user32.UnregisterHotKey(None, HOTKEY_ID)

    def _register(self) -> bool:
        self._unregister()
        mods = self._hotkey.modifiers_with_norepeat
        ok = user32.RegisterHotKey(None, HOTKEY_ID, mods, self._hotkey.vk)
        return bool(ok)

    def _run(self) -> None:
        try:
            self._ensure_message_queue()
            hooked = install_hook()
            try:
                if not hooked:
                    write("warning", "hotkey.hook_unavailable")
                if not self._register():
                    self._registered = False
                    debug_log(
                        "hotkey.register_failed",
                        vk=self._hotkey.vk,
                    )
                    write(
                        "error",
                        "hotkey.register_failed",
                        vk=self._hotkey.vk,
                    )
                    return
                self._registered = True
                self._ready.set()

                msg = MSG()
                while not self._stop.is_set():
                    result = user32.GetMessageW(
                        ctypes.byref(msg),
                        None,
                        0,
                        0,
                    )
                    if result <= 0:
                        break
                    if (
                        msg.message == WM_HOTKEY
                        and msg.wParam == HOTKEY_ID
                    ):
                        self._dispatch_hotkey()
                    elif msg.message == WM_QUIT:
                        break
                    else:
                        user32.TranslateMessage(ctypes.byref(msg))
                        user32.DispatchMessageW(ctypes.byref(msg))

            finally:
                self._unregister()
                self._registered = False
                uninstall_hook()
        except Exception as exc:
            detail = str(exc).strip() or type(exc).__name__
            write("error", "hotkey.listener_failed", error=detail)
        finally:
            self._ready.set()

    def _dispatch_hotkey(self) -> None:
        """コールバックの例外で監視ループを止めない。"""
        try:
            if not self._is_enabled():
                return
            self._on_hotkey()
        except Exception as exc:
            detail = str(exc).strip() or type(exc).__name__
            write("error", "hotkey.callback_failed", error=detail)
