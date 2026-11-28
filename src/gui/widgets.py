"""画面の共通部品（ツールチップ）。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from src.gui.popup_geometry import place_below_or_above

TOOLTIP_DELAY_MS = 450
TOOLTIP_BG = "#ffffe8"
TOOLTIP_BORDER = "#9aa4b2"
TOOLTIP_WRAP = 480


class _TipWindow:
    """マウス位置の近くに出す小さな説明窓（1 つを使い回す）。"""

    def __init__(self, owner: tk.Misc) -> None:
        self._owner = owner
        self._window: tk.Toplevel | None = None
        self._label: tk.Label | None = None

    def show(self, text: str, x_root: int, y_root: int) -> None:
        if self._window is None or not self._window.winfo_exists():
            self._window = tk.Toplevel(self._owner)
            self._window.withdraw()
            self._window.overrideredirect(True)
            self._label = tk.Label(
                self._window,
                justify=tk.LEFT,
                bg=TOOLTIP_BG,
                padx=6,
                pady=3,
                wraplength=TOOLTIP_WRAP,
                highlightthickness=1,
                highlightbackground=TOOLTIP_BORDER,
            )
            self._label.pack()
        assert self._label is not None
        self._label.configure(text=text)
        window = self._window
        window.update_idletasks()
        width, height = window.winfo_reqwidth(), window.winfo_reqheight()
        x, y = place_below_or_above(
            anchor_x=x_root + 12,
            anchor_top=y_root - 4,
            anchor_bottom=y_root + 18,
            width=width,
            height=height,
            screen_width=window.winfo_screenwidth(),
            screen_height=window.winfo_screenheight(),
        )
        window.geometry(f"+{x}+{y}")
        try:
            topmost = bool(self._owner.winfo_toplevel().attributes("-topmost"))
            window.attributes("-topmost", topmost)
        except tk.TclError:
            pass
        window.deiconify()
        window.lift()

    def hide(self) -> None:
        if self._window is not None and self._window.winfo_exists():
            self._window.withdraw()


class Tooltip:
    """部品にマウスを乗せると説明を出す。"""

    def __init__(self, widget: tk.Misc, text: str) -> None:
        self.text = text
        self._widget = widget
        self._tip = _TipWindow(widget)
        self._job: str | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._cancel, add="+")
        widget.bind("<ButtonPress>", self._cancel, add="+")

    def _schedule(self, _event: tk.Event) -> None:
        self._cancel()
        self._job = self._widget.after(TOOLTIP_DELAY_MS, self._show)

    def _show(self) -> None:
        self._job = None
        if self.text:
            x = self._widget.winfo_rootx()
            y = self._widget.winfo_rooty() + self._widget.winfo_height() - 18
            self._tip.show(self.text, x, y)

    def _cancel(self, _event: tk.Event | None = None) -> None:
        if self._job is not None:
            self._widget.after_cancel(self._job)
            self._job = None
        self._tip.hide()


class TreeCellTooltip:
    """Treeview のセルにマウスを乗せると、provider が返す説明（全文・エラーなど）を出す。"""

    def __init__(
        self,
        tree: ttk.Treeview,
        provider: Callable[[str, str], str | None],
    ) -> None:
        self._tree = tree
        self._provider = provider
        self._tip = _TipWindow(tree)
        self._job: str | None = None
        self._cell: tuple[str, str] | None = None
        tree.bind("<Motion>", self._on_motion, add="+")
        for sequence in ("<Leave>", "<ButtonPress>", "<MouseWheel>"):
            tree.bind(sequence, self._reset, add="+")

    def _on_motion(self, event: tk.Event) -> None:
        item = self._tree.identify_row(event.y)
        column = self._tree.identify_column(event.x)
        cell = (item, column) if item and self._tree.identify_region(event.x, event.y) == "cell" else None
        if cell == self._cell:
            return
        self._hide()
        self._cell = cell
        if cell is not None:
            x, y = event.x_root, event.y_root
            self._job = self._tree.after(TOOLTIP_DELAY_MS, lambda: self._show(cell, x, y))

    def _show(self, cell: tuple[str, str], x: int, y: int) -> None:
        self._job = None
        if cell != self._cell or not self._tree.exists(cell[0]):
            return
        text = self._provider(*cell)
        if text:
            self._tip.show(text, x, y)

    def _hide(self) -> None:
        if self._job is not None:
            self._tree.after_cancel(self._job)
            self._job = None
        self._tip.hide()

    def _reset(self, _event: tk.Event | None = None) -> None:
        """マウスが離れた・押された・スクロールしたら、次に乗せたとき出し直す。"""
        self._hide()
        self._cell = None
