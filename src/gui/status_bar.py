"""左ペイン下のステータスバー（状態・開始/停止の方法・対象範囲）。"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from collections.abc import Callable

from src.controller.status_view import (
    KIND_BLOCKED,
    KIND_ERROR,
    KIND_READY,
    KIND_RUNNING,
    StatusView,
)

KIND_COLORS = {
    KIND_READY: "#1e7b34",
    KIND_RUNNING: "#0b5cad",
    KIND_BLOCKED: "#7a5b00",
    KIND_ERROR: "#b00020",
}
COLOR_MUTED = "#5f6b7a"
RUNNING_BG = "#e8f1fb"


class StatusBar(tk.Frame):
    """状態（色つき）・説明・対象範囲の 3 つを 1 行に並べる。原因があればクリックでそこへ。"""

    def __init__(self, parent: tk.Misc, *, on_action: Callable[[str], None]) -> None:
        super().__init__(parent, relief=tk.SUNKEN, bd=1)
        self._on_action = on_action
        self._view: StatusView | None = None
        self._bg = self.cget("bg")
        bold = tkfont.nametofont("TkDefaultFont").copy()
        bold.configure(weight="bold")
        self.state_label = tk.Label(self, anchor=tk.W, padx=8, pady=3, font=bold)
        self.state_label.pack(side=tk.LEFT)
        self.scope_label = tk.Label(self, anchor=tk.E, padx=8, fg=COLOR_MUTED)
        self.scope_label.pack(side=tk.RIGHT)
        self.hint_label = tk.Label(self, anchor=tk.W, fg=COLOR_MUTED)
        self.hint_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        for widget in (self, self.state_label, self.hint_label, self.scope_label):
            widget.bind("<Button-1>", self._clicked)

    @property
    def view(self) -> StatusView | None:
        return self._view

    def show(self, view: StatusView) -> None:
        if view == self._view:
            return
        self._view = view
        bg = RUNNING_BG if view.kind == KIND_RUNNING else self._bg
        cursor = "hand2" if view.action else ""
        for widget in (self, self.state_label, self.hint_label, self.scope_label):
            widget.configure(bg=bg, cursor=cursor)
        self.state_label.configure(text=view.text, fg=KIND_COLORS.get(view.kind, COLOR_MUTED))
        self.hint_label.configure(text=view.hint)
        self.scope_label.configure(text=view.scope)

    def text(self) -> str:
        """表示中の文言（テスト・ログ用）。"""
        return " ".join(part for part in (self.state_label.cget("text"), self.hint_label.cget("text")) if part)

    def _clicked(self, _event: tk.Event) -> None:
        if self._view is not None and self._view.action:
            self._on_action(self._view.action)
