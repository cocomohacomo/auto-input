"""コマンドパレット（キーボード・コマンド一覧）。

- 「コマンド」タブ: 検索欄と、分類ごとの一覧（コマンドと説明）。↓ で一覧へ、Enter / ダブルクリックで挿入。
  画像やデータの列が多くてもスクロールで全部出す。
- 「キー」タブ: 修飾キー（Ctrl / Shift / Alt / Win）を選んでからキーを押す。何も選ばなければ単独のキー。
  ボタンは実際の幅で折り返すので、DPI や文字の大きさが違っても見切れない。
- 挿入先は入力欄のカーソル位置。続けて何個でも挿入でき、Esc か「閉じる」で閉じる。
"""

from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from tkinter import ttk

from src.domain.nav_catalog import NavCommandSuggestion
from src.domain.nav_parse import DISPLAY_LABELS, _format_token, chord_token
from src.domain.nav_suggestions import (
    CATEGORY_ORDER,
    palette_suggestions,
    search_suggestions,
)
from src.gui.popup_geometry import flow_positions, place_below_or_above

PALETTE_MIN_WIDTH = 520
PALETTE_MIN_HEIGHT = 440
MODIFIERS: tuple[tuple[str, str], ...] = (
    ("ctrl", "Ctrl"),
    ("shift", "Shift"),
    ("alt", "Alt"),
    ("win", "Win"),
)
COLOR_MUTED = "#5f6b7a"


@dataclass(frozen=True)
class PaletteKeyRows:
    """キーボタンの 4 グループ（Fn / 数字 / 英字 / 特殊）。"""

    function: tuple[str, ...]
    numbers: tuple[str, ...]
    letters: tuple[str, ...]
    special: tuple[str, ...]

    def groups(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        return (
            ("ファンクション", self.function),
            ("数字", self.numbers),
            ("英字", self.letters),
            ("特殊キー", self.special),
        )


def _palette_key_label(key: str) -> str:
    """キーボタンの表示名。"""
    if key in DISPLAY_LABELS:
        return DISPLAY_LABELS[key]
    if re.fullmatch(r"f\d{1,2}", key, re.IGNORECASE):
        return key.upper()
    return key


def _palette_key_rows() -> PaletteKeyRows:
    """パレットに並べるキー。"""
    return PaletteKeyRows(
        function=tuple(f"f{n}" for n in range(1, 13)),
        numbers=tuple(str(n) for n in range(10)),
        letters=tuple(chr(code) for code in range(ord("a"), ord("z") + 1)),
        special=(
            "esc", "prtsc", "tab", "space", "enter", "backspace", "delete", "insert",
            "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
            "shift", "ctrl", "alt", "win",
        ),
    )


def _palette_supported_keys() -> frozenset[str]:
    rows = _palette_key_rows()
    return frozenset(key for _, keys in rows.groups() for key in keys)


def key_token(key: str, modifiers: list[str]) -> str:
    """キーと修飾キーから挿入する表記。数字キー単独は [Key:1]（[1] は待機になるため）。"""
    if not modifiers:
        return _format_token(key)
    return _format_token(chord_token(modifiers, [key]))


class FlowFrame(ttk.Frame):
    """子の部品を、実際の幅で左から並べて折り返す枠。"""

    def __init__(self, parent: tk.Misc, *, gap: int = 2) -> None:
        super().__init__(parent)
        self._gap = gap
        self._width = 0
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event: tk.Event) -> None:
        if event.width != self._width:
            self._width = event.width
            self.relayout()

    def relayout(self) -> None:
        children = self.winfo_children()
        width = self._width or self.winfo_width()
        if not children or width <= 1:
            return
        sizes = [(child.winfo_reqwidth(), child.winfo_reqheight()) for child in children]
        positions, height = flow_positions(sizes, width, gap=self._gap)
        for child, (x, y) in zip(children, positions):
            child.place(x=x, y=y)
        if int(self.cget("height") or 0) != height:
            self.configure(height=height)
            self.event_generate("<<FlowResized>>", when="tail")


class MiniNavPalette(tk.Toplevel):
    """コマンドパレット。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        on_insert: Callable[[str], None],
        get_current: Callable[[], str] | None = None,
        anchor: tk.Misc | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_insert = on_insert
        self._get_current = get_current or (lambda: "")
        self.title("コマンドパレット")
        self.transient(parent.winfo_toplevel())
        self.minsize(PALETTE_MIN_WIDTH, PALETTE_MIN_HEIGHT)

        self._notebook = ttk.Notebook(self)
        self._notebook.pack(fill=tk.BOTH, expand=True, padx=8, pady=(8, 4))
        self._items = palette_suggestions()
        self._build_command_tab()
        self._build_key_tab()

        footer = ttk.Frame(self, padding=(8, 0, 8, 8))
        footer.pack(fill=tk.X)
        ttk.Button(footer, text="閉じる", command=self.destroy).pack(side=tk.RIGHT)
        self._current_label = ttk.Label(footer, foreground=COLOR_MUTED)
        self._current_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        footer.bind(
            "<Configure>",
            lambda e: self._current_label.configure(wraplength=max(120, e.width - 90)),
        )
        self._refresh_current()

        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<<FlowResized>>", lambda _e: self.after_idle(self._grow_to_fit))
        self._place_near(anchor or parent)
        self.grab_set()
        self._search.focus_set()

    # --- 配置 ---

    def _place_near(self, anchor: tk.Misc) -> None:
        self.update_idletasks()
        width = max(PALETTE_MIN_WIDTH, self.winfo_reqwidth())
        height = max(PALETTE_MIN_HEIGHT, self.winfo_reqheight())
        x, y = place_below_or_above(
            anchor_x=anchor.winfo_rootx(),
            anchor_top=anchor.winfo_rooty(),
            anchor_bottom=anchor.winfo_rooty() + anchor.winfo_height(),
            width=width,
            height=height,
            screen_width=self.winfo_screenwidth(),
            screen_height=self.winfo_screenheight(),
        )
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _grow_to_fit(self) -> None:
        """キーの折り返しで中身が高くなったら、画面に収まる範囲で窓を広げる。"""
        if not self.winfo_exists():
            return
        self.update_idletasks()
        needed = self.winfo_reqheight()
        if needed <= self.winfo_height():
            return
        top = self.winfo_y()
        height = min(needed, self.winfo_screenheight() - top - 40)
        if height > self.winfo_height():
            self.geometry(f"{self.winfo_width()}x{height}+{self.winfo_x()}+{top}")

    # --- 挿入 ---

    def _insert(self, token: str) -> None:
        self._on_insert(token)
        self._refresh_current()

    def _refresh_current(self) -> None:
        current = self._get_current()
        self._current_label.configure(text=f"現在: {current or '（空）'}")

    # --- コマンドタブ ---

    def _build_command_tab(self) -> None:
        tab = ttk.Frame(self._notebook, padding=6)
        self._notebook.add(tab, text="コマンド")
        search_row = ttk.Frame(tab)
        search_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(search_row, text="検索").pack(side=tk.LEFT, padx=(0, 6))
        self._query = tk.StringVar(self)
        self._search = ttk.Entry(search_row, textvariable=self._query)
        self._search.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._query.trace_add("write", lambda *_a: self._fill_tree())
        self._search.bind("<Down>", self._focus_tree)
        self._search.bind("<Return>", self._insert_first_match)

        body = ttk.Frame(tab)
        body.pack(fill=tk.BOTH, expand=True)
        self._tree = ttk.Treeview(body, columns=("tip",), show="tree headings", selectmode="browse")
        self._tree.heading("#0", text="コマンド", anchor=tk.W)
        self._tree.heading("tip", text="説明", anchor=tk.W)
        self._tree.column("#0", width=200, minwidth=120, stretch=False)
        self._tree.column("tip", width=280, minwidth=120, stretch=True)
        scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=scroll.set)
        self._tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self._tree.bind("<Double-1>", self._insert_selected)
        self._tree.bind("<Return>", self._insert_selected)
        ttk.Label(
            tab,
            text="Enter・ダブルクリックで挿入（続けて挿入できます）",
            foreground=COLOR_MUTED,
        ).pack(anchor=tk.W, pady=(4, 0))
        self._fill_tree()

    def _fill_tree(self) -> None:
        tree = self._tree
        tree.delete(*tree.get_children())
        query = self._query.get().strip()
        items = search_suggestions(self._items, query) if query else self._items
        groups: dict[str, list[NavCommandSuggestion]] = {}
        for item in items:
            groups.setdefault(item.category, []).append(item)
        order = [c for c in CATEGORY_ORDER if c in groups] + [c for c in groups if c not in CATEGORY_ORDER]
        for category in order:
            parent = tree.insert("", tk.END, text=f"{category}（{len(groups[category])}）", open=True)
            for item in groups[category]:
                tree.insert(parent, tk.END, text=item.token, values=(item.tip,), tags=("command",))
        if not items:
            tree.insert("", tk.END, text="（一致するコマンドがありません）")

    def _command_rows(self) -> list[str]:
        return [
            child
            for parent in self._tree.get_children()
            for child in self._tree.get_children(parent)
        ]

    def _focus_tree(self, _event: tk.Event | None = None) -> str:
        rows = self._command_rows()
        if rows:
            self._tree.focus_set()
            self._tree.selection_set(rows[0])
            self._tree.focus(rows[0])
            self._tree.see(rows[0])
        return "break"

    def _insert_first_match(self, _event: tk.Event | None = None) -> str:
        rows = self._command_rows()
        if self._query.get().strip() and rows:
            self._insert(self._tree.item(rows[0], "text"))
        return "break"

    def _insert_selected(self, _event: tk.Event | None = None) -> str:
        focus = self._tree.focus()
        if not focus:
            return "break"
        if "command" in self._tree.item(focus, "tags"):
            self._insert(self._tree.item(focus, "text"))
        else:
            self._tree.item(focus, open=not self._tree.item(focus, "open"))
        return "break"

    # --- キータブ ---

    def _build_key_tab(self) -> None:
        tab = ttk.Frame(self._notebook, padding=6)
        self._notebook.add(tab, text="キー")
        mod_row = ttk.Frame(tab)
        mod_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(mod_row, text="修飾キー").pack(side=tk.LEFT, padx=(0, 6))
        self._modifier_vars = {name: tk.BooleanVar(self, value=False) for name, _ in MODIFIERS}
        for name, label in MODIFIERS:
            ttk.Checkbutton(mod_row, text=label, variable=self._modifier_vars[name]).pack(
                side=tk.LEFT,
                padx=4,
            )
        ttk.Label(
            tab,
            text="修飾キーを選んでからキーを押すと組み合わせ（例: Ctrl + C）を挿入します。",
            foreground=COLOR_MUTED,
        ).pack(anchor=tk.W, pady=(0, 4))
        style = ttk.Style(self)
        style.configure("PaletteKey.TButton", padding=(6, 2))
        for title, keys in _palette_key_rows().groups():
            ttk.Label(tab, text=title, foreground=COLOR_MUTED).pack(anchor=tk.W)
            flow = FlowFrame(tab)
            flow.pack(fill=tk.X, pady=(0, 6))
            for key in keys:
                ttk.Button(
                    flow,
                    text=_palette_key_label(key),
                    style="PaletteKey.TButton",
                    width=-3,
                    takefocus=False,
                    command=lambda k=key: self._insert_key(k),
                )

    def _selected_modifiers(self) -> list[str]:
        return [name for name, _ in MODIFIERS if self._modifier_vars[name].get()]

    def _insert_key(self, key: str) -> None:
        self._insert(key_token(key, self._selected_modifiers()))
