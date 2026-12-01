"""Windows 以外（Linux の CI など）でテストを動かすための Win32 の代用品。

src は import 時に ctypes.WinDLL("user32") などを読む。Windows 以外にはこれが無いので、
呼び出しを記録するだけの偽物に差し替える。Windows では何もしない（本物の API を使う）。
"""

from __future__ import annotations

import ctypes
import importlib.util
import sys
import threading
import types
import weakref
from unittest import mock

ACTIVE = sys.platform != "win32"


WM_QUIT = 0x0012
_quit_events: weakref.WeakKeyDictionary[threading.Thread, threading.Event] = weakref.WeakKeyDictionary()
_quit_lock = threading.Lock()


def _quit_event(thread: threading.Thread) -> threading.Event:
    with _quit_lock:
        return _quit_events.setdefault(thread, threading.Event())


def _get_message(*_args: object) -> int:
    """Windows と同じく、WM_QUIT が届くまで待ってから 0 を返す。

    すぐ戻すと、ホットキー監視や記録のスレッドが始まってすぐ終わり、
    「登録できたか」の判定が順番しだいで変わる（CI でたまに失敗した）。
    """
    _quit_event(threading.current_thread()).wait()
    return 0


def _post_thread_message(thread_id: object, message: object, *_args: object) -> int:
    """WM_QUIT を、その番号で生きているスレッドへ届ける。

    Python は終わったスレッドの番号を使い回すので、番号ではなくスレッドそのものに結び付ける。
    """
    if message == WM_QUIT:
        thread = threading._active.get(int(thread_id))  # type: ignore[attr-defined]
        if thread is not None:
            _quit_event(thread).set()
    return 1


def _fake_dll(*_args: object, **_kwargs: object) -> mock.MagicMock:
    dll = mock.MagicMock()
    dll.GetCursorPos.return_value = 0  # FAILSAFE（画面の隅）を誤って発動させない
    dll.GetAsyncKeyState.return_value = 0  # どのキーも押されていない
    dll.SendInput.side_effect = lambda count, *_rest: count  # 渡した数だけ送れた
    dll.GetMessageW.side_effect = _get_message
    dll.PostThreadMessageW.side_effect = _post_thread_message
    dll.GetCurrentThreadId.side_effect = threading.get_ident
    return dll


if ACTIVE and not hasattr(ctypes, "WinDLL"):
    ctypes.WinDLL = _fake_dll  # type: ignore[attr-defined]
    ctypes.windll = mock.MagicMock()  # type: ignore[attr-defined]
    ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE  # type: ignore[attr-defined]
    ctypes.get_last_error = lambda: 0  # type: ignore[attr-defined]


def _pyvda_usable() -> bool:
    """pyvda を読み込めるか。Windows 以外と、仮想デスクトップの無い Windows（Server など）では読めない。"""
    if importlib.util.find_spec("pyvda") is None:
        return False
    try:
        importlib.import_module("pyvda")
    except Exception:  # noqa: BLE001 - NotImplementedError（Windows 10 以降のデスクトップ版だけ）など
        return False
    return True


# テストは pyvda の関数を差し替えて使うので、読み込めない環境では差し替え先になる空のモジュールを置く。
if not _pyvda_usable():
    _pyvda = types.ModuleType("pyvda")
    _pyvda.VirtualDesktop = mock.MagicMock()  # type: ignore[attr-defined]
    _pyvda.get_virtual_desktops = mock.MagicMock(return_value=[])  # type: ignore[attr-defined]
    sys.modules["pyvda"] = _pyvda
