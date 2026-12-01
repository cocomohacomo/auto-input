"""テスト中の実行ログを一時フォルダへ出す。"""

import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

_LOG_DIR = Path(tempfile.mkdtemp(prefix="auto-input-log-"))
os.environ.setdefault("AUTO_INPUT_LOG", str(_LOG_DIR / "Auto-Input.log"))

_TK_CONSTRUCTOR = tk.Tk


def _test_tk(*args: object, **kwargs: object) -> tk.Tk:
    """Tk が使えない環境では実ウィジェットのテストをスキップする。"""
    try:
        return _TK_CONSTRUCTOR(*args, **kwargs)
    except tk.TclError as exc:
        raise unittest.SkipTest(
            f"Tk ランタイムを初期化できません: {exc}",
        ) from exc


tk.Tk = _test_tk  # type: ignore[misc]


try:
    import gc

    import pytest

    @pytest.fixture(autouse=True)
    def _collect_tk_objects_on_main_thread():
        """各テストの後に、画面スレッドでガベージコレクションしておく。

        画面テストが残した Tk の部品が、ほかのテストのスレッド（ホットキー監視など）で
        回収されると、Tcl が「スレッド違い」で強制終了する（Tcl_AsyncDelete）。
        """
        yield
        gc.collect()

    @pytest.fixture(autouse=True)
    def _reset_module_state():
        """前のテストが登録した提供元・キー間隔を、各テストの後に既定へ戻す（R-36）。"""
        yield
        from src.domain import nav_suggestions
        from src.domain.nav_parse.providers import reset_nav_label_providers
        from src.infra.hardware_keyboard import step_delay_reset

        nav_suggestions.reset_providers()
        reset_nav_label_providers()
        step_delay_reset()

    @pytest.fixture(autouse=True)
    def _stop_leaked_hotkey_listeners(monkeypatch):
        """テストが止め忘れたホットキー監視を、テストの後に止める。

        監視スレッドは開始・停止キーを OS に登録したまま残るので、後のテストで同じキーを
        登録できず「開始ホットキーを登録できません」になる（Windows で発生）。
        """
        from src.infra.hotkey_listener import HotkeyListener

        started: list[HotkeyListener] = []
        original_start = HotkeyListener.start

        def start(self: HotkeyListener) -> bool:
            started.append(self)
            return original_start(self)

        monkeypatch.setattr(HotkeyListener, "start", start)
        yield
        for listener in started:
            if listener.is_running:
                listener.stop()

    _DIALOG_NAMES = ("showerror", "showwarning", "showinfo", "askyesno", "askokcancel", "askyesnocancel", "askretrycancel")

    @pytest.fixture(autouse=True)
    def _no_blocking_dialogs(monkeypatch):
        """テスト中のメッセージボックスで止まらないようにする。

        本物のダイアログは押す人がいないと戻らない（CI では永久に待つ）。ここでは表示せず記録だけし、
        テストが自分で差し替えていないダイアログが出たら、その内容でテストを失敗にする。
        """
        from tkinter import messagebox

        shown: list[str] = []

        def recorder(name: str):
            def show(title: object = "", message: object = "", **_kwargs: object) -> object:
                shown.append(f"{name}: {title} / {message}")
                return False if name.startswith("ask") else "ok"

            return show

        for name in _DIALOG_NAMES:
            monkeypatch.setattr(messagebox, name, recorder(name))
        yield
        if shown:
            pytest.fail("想定していないダイアログが出ました:\n" + "\n".join(shown), pytrace=False)

except ImportError:  # pytest 以外（unittest）で実行するとき
    pass
