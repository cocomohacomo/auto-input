"""開始ホットキー（RegisterHotKey）の監視。"""

from __future__ import annotations

import ctypes
import threading
import time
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
# 停止要求（WM_QUIT）を送り直す間隔と、終了を待つ上限。
QUIT_RETRY_SEC = 0.1
STOP_TIMEOUT_SEC = 2.0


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
        extra_hotkeys: list[tuple[HotkeySpec, Callable[[], None]]] | None = None,
    ) -> None:
        self._hotkey = hotkey
        # 停止・一時停止など、開始以外のホットキー（ID 2 以降）。登録できなくても開始は使える。
        self._extra = {HOTKEY_ID + 1 + index: pair for index, pair in enumerate(extra_hotkeys or [])}
        self.extra_failed: list[HotkeySpec] = []
        self._on_hotkey = on_hotkey
        self._is_enabled = is_enabled or (lambda: True)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._registered = False

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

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

    @property
    def is_abandoned(self) -> bool:
        """停止を要求したが、監視スレッドが終わらなかったか。"""
        return self._stop.is_set() and self.is_running

    def _post_quit(self, thread: threading.Thread) -> bool:
        """監視スレッドへ WM_QUIT を送る。送れたら True。"""
        ident = thread.ident
        if ident is None:
            return False
        return bool(user32.PostThreadMessageW(ident, WM_QUIT, 0, 0))

    def stop(self, timeout: float = STOP_TIMEOUT_SEC) -> bool:
        """監視を止める。監視スレッドが終わったら True（Q-19）。

        RegisterHotKey(NULL, …) の登録は、登録したスレッドでしか解除できない。
        そのため解除は必ず監視スレッド自身が行う（_run の finally）。ここでは
        WM_QUIT を送って終了を待つだけで、別スレッドから UnregisterHotKey は呼ばない
        （呼んでも解除されず、登録が残ったスレッドだけが残っていた）。

        - キューの準備前などで WM_QUIT が届かないことがあるので、終わるまで送り直す
        - 時間内に終わらなければ False。そのスレッドは以後ホットキーに反応しない
          （_dispatch_hotkey が停止要求を見る）。参照は残し、あとで再び止められる
        - 監視スレッド自身から呼ばれたら、WM_QUIT を送るだけで待たない
        """
        self._stop.set()
        thread = self._thread
        if thread is None or not thread.is_alive():
            self._thread = None
            self._registered = False
            return True
        if thread is threading.current_thread():
            self._post_quit(thread)
            return True
        deadline = time.monotonic() + max(0.0, timeout)
        while thread.is_alive():
            self._post_quit(thread)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            thread.join(min(QUIT_RETRY_SEC, remaining))
        if thread.is_alive():
            write("error", "hotkey.stop_timeout", vk=self._hotkey.vk)
            debug_log("hotkey.stop_timeout", vk=self._hotkey.vk)
            return False
        self._thread = None
        self._registered = False
        return True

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
        for hotkey_id in self._extra:
            user32.UnregisterHotKey(None, hotkey_id)

    def _register(self) -> bool:
        self._unregister()
        mods = self._hotkey.modifiers_with_norepeat
        ok = user32.RegisterHotKey(None, HOTKEY_ID, mods, self._hotkey.vk)
        if not ok:
            return False
        self.extra_failed = []
        for hotkey_id, (spec, _callback) in self._extra.items():
            if not user32.RegisterHotKey(None, hotkey_id, spec.modifiers_with_norepeat, spec.vk):
                self.extra_failed.append(spec)
                write("warning", "hotkey.extra_register_failed", vk=spec.vk)
        return True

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
                    elif msg.message == WM_HOTKEY and msg.wParam in self._extra:
                        self._dispatch_extra(int(msg.wParam))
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

    def _dispatch_extra(self, hotkey_id: int) -> None:
        """停止・一時停止のホットキー。開始の有効・無効に関係なく届ける。"""
        if self._stop.is_set():
            return
        try:
            self._extra[hotkey_id][1]()
        except Exception as exc:  # noqa: BLE001 - 監視ループを止めない
            write("error", "hotkey.extra_callback_failed", error=repr(exc))

    def _dispatch_hotkey(self) -> None:
        """コールバックの例外で監視ループを止めない。"""
        try:
            if self._stop.is_set():
                # 停止を要求したあとに届いたホットキーでは実行しない
                # （終わりきらない古い監視と新しい監視の二重起動を防ぐ）。
                return
            if not self._is_enabled():
                return
            self._on_hotkey()
        except Exception as exc:
            detail = str(exc).strip() or type(exc).__name__
            write("error", "hotkey.callback_failed", error=detail)
