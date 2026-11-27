"""サブウィンドウ配置ユーティリティ。"""

from __future__ import annotations

import tkinter as tk


def center_toplevel(
    window: tk.Misc,
    *,
    width: int | None = None,
    height: int | None = None,
) -> None:
    """Toplevel を画面中央に配置する。"""
    window.update_idletasks()
    w = width if width is not None else window.winfo_width()
    h = height if height is not None else window.winfo_height()
    if w <= 1:
        w = window.winfo_reqwidth()
    if h <= 1:
        h = window.winfo_reqheight()
    sw = window.winfo_screenwidth()
    sh = window.winfo_screenheight()
    x = max(0, (sw - w) // 2)
    y = max(0, (sh - h) // 2)
    window.geometry(f"{w}x{h}+{x}+{y}")
