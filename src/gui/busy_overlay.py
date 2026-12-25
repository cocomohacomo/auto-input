"""読み込み・保存の間に出す「進み具合」の窓。

裏スレッドでファイルを読んでいる間も画面は動くが、編集や開始はできない。そのことが分かるよう、
メインウィンドウの中央に、何をしているか・動いている印（流れるバー）・経過秒数を出す。
窓を出している間は、メインウィンドウへの操作を受け付けない（grab）。
すぐ終わる処理で窓がちらつかないよう、SHOW_DELAY_MS 経っても終わらないときだけ窓を出す。
それまでもマウスカーソルは待ちの形にする。
"""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk

from src.infra.debug_log import debug_log
from src.messages import BUSY_ELAPSED, BUSY_TITLE_LOADING

SHOW_DELAY_MS = 150
TICK_MS = 250
BAR_STEP_MS = 15


class BusyOverlay:
    """state.busy_message に合わせて窓を出し入れする（画面スレッドだけで使う）。"""

    def __init__(self, root: tk.Misc) -> None:
        self._root = root
        self._message = ""
        self._title = BUSY_TITLE_LOADING
        self._window: tk.Toplevel | None = None
        self._label: ttk.Label | None = None
        self._elapsed: ttk.Label | None = None
        self._bar: ttk.Progressbar | None = None
        self._started = 0.0
        self._show_after: str | None = None
        self._tick_after: str | None = None
        self._saved_cursor: str | None = None

    @property
    def message(self) -> str:
        return self._message

    @property
    def is_visible(self) -> bool:
        return self._window is not None

    def sync(self, message: str, title: str = BUSY_TITLE_LOADING) -> None:
        """message が空なら閉じ、空でなければ出す（出ていれば文言だけ変える）。"""
        if message:
            self.show(message, title)
        else:
            self.hide()

    def show(self, message: str, title: str = BUSY_TITLE_LOADING) -> None:
        if message == self._message and title == self._title:
            return
        first = not self._message
        self._message = message
        self._title = title
        if first:
            self._started = time.monotonic()
            self._set_cursor("watch")
        if self._window is not None:
            self._update_texts()
            return
        if self._show_after is None:
            try:
                self._show_after = self._root.after(SHOW_DELAY_MS, self._open)
            except tk.TclError as exc:
                debug_log("busy_overlay.schedule_failed", error=repr(exc))

    def hide(self) -> None:
        if not self._message and self._window is None:
            return
        self._message = ""
        for attribute in ("_show_after", "_tick_after"):
            after_id = getattr(self, attribute)
            if after_id is not None:
                try:
                    self._root.after_cancel(after_id)
                except tk.TclError as exc:
                    debug_log("busy_overlay.cancel_failed", error=repr(exc))
                setattr(self, attribute, None)
        window = self._window
        self._window = None
        self._label = self._elapsed = self._bar = None
        if window is not None:
            try:
                window.grab_release()
                window.destroy()
            except tk.TclError as exc:
                debug_log("busy_overlay.destroy_failed", error=repr(exc))
        self._set_cursor(None)

    def _open(self) -> None:
        self._show_after = None
        if not self._message or self._window is not None:
            return
        try:
            window = tk.Toplevel(self._root)
            window.withdraw()
            window.title(self._title)
            window.resizable(False, False)
            window.transient(self._root.winfo_toplevel())
            # 閉じるボタンでは閉じない（読み終われば自動で閉じる）。
            window.protocol("WM_DELETE_WINDOW", lambda: None)
            body = ttk.Frame(window, padding=(20, 16))
            body.pack(fill=tk.BOTH, expand=True)
            label = ttk.Label(body, text=self._message, wraplength=360, justify=tk.LEFT)
            label.pack(anchor=tk.W)
            bar = ttk.Progressbar(body, mode="indeterminate", length=360)
            bar.pack(fill=tk.X, pady=(12, 6))
            elapsed = ttk.Label(body, text="", foreground="#5f6b7a")
            elapsed.pack(anchor=tk.E)
            self._window, self._label, self._bar, self._elapsed = window, label, bar, elapsed
            self._update_texts()
            self._place(window)
            window.deiconify()
            bar.start(BAR_STEP_MS)
            try:
                window.grab_set()
            except tk.TclError as exc:
                # 別の窓が grab 中など。窓は出したまま続ける。
                debug_log("busy_overlay.grab_failed", error=repr(exc))
            self._tick_after = self._root.after(TICK_MS, self._tick)
        except tk.TclError as exc:
            debug_log("busy_overlay.open_failed", error=repr(exc))
            self._window = None

    def _place(self, window: tk.Toplevel) -> None:
        """メインウィンドウの中央に置く。"""
        window.update_idletasks()
        owner = self._root.winfo_toplevel()
        width = window.winfo_reqwidth()
        height = window.winfo_reqheight()
        x = owner.winfo_rootx() + max(0, (owner.winfo_width() - width) // 2)
        y = owner.winfo_rooty() + max(0, (owner.winfo_height() - height) // 3)
        window.geometry(f"+{x}+{y}")

    def _tick(self) -> None:
        self._tick_after = None
        if self._window is None:
            return
        self._update_texts()
        try:
            self._tick_after = self._root.after(TICK_MS, self._tick)
        except tk.TclError as exc:
            debug_log("busy_overlay.tick_failed", error=repr(exc))

    def _update_texts(self) -> None:
        if self._window is None or self._label is None or self._elapsed is None:
            return
        seconds = int(time.monotonic() - self._started)
        try:
            self._window.title(self._title)
            self._label.configure(text=f"{self._message}…")
            self._elapsed.configure(text=BUSY_ELAPSED.format(seconds=seconds))
        except tk.TclError as exc:
            debug_log("busy_overlay.update_failed", error=repr(exc))

    def _set_cursor(self, cursor: str | None) -> None:
        owner = self._root.winfo_toplevel()
        try:
            if cursor is not None:
                if self._saved_cursor is None:
                    self._saved_cursor = str(owner.cget("cursor"))
                owner.configure(cursor=cursor)
            elif self._saved_cursor is not None:
                owner.configure(cursor=self._saved_cursor)
                self._saved_cursor = None
        except tk.TclError as exc:
            debug_log("busy_overlay.cursor_failed", error=repr(exc))
