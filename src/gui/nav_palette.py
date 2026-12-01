"""コマンドパレット（キーボード・コマンド一覧）。

- 「コマンド」タブ: 検索欄と、分類ごとの一覧（コマンドと説明）。↓ で一覧へ、Enter / ダブルクリックで挿入。
  画像やデータの列が多くてもスクロールで全部出す。
- 「キー」タブ: 修飾キー（Ctrl / Shift / Alt / Win）を選んでからキーを押す。何も選ばなければ単独のキー。
  ボタンは実際の幅で折り返すので、DPI や文字の大きさが違っても見切れない。
- 挿入先は入力欄のカーソル位置。続けて何個でも挿入でき、Esc か「閉じる」で閉じる。
"""

from __future__ import annotations

import functools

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


_KEYSYM_ALIASES: dict[str, str] = {
    "escape": "esc",
    "return": "enter",
    "kp_enter": "enter",
    "backspace": "backspace",
    "delete": "delete",
    "insert": "insert",
    "prior": "pageup",
    "next": "pagedown",
    "space": "space",
    "tab": "tab",
    "print": "prtsc",
    "sys_req": "prtsc",
    "left": "left",
    "right": "right",
    "up": "up",
    "down": "down",
    "home": "home",
    "end": "end",
    "shift_l": "shift",
    "shift_r": "shift",
    "control_l": "ctrl",
    "control_r": "ctrl",
    "alt_l": "alt",
    "alt_r": "alt",
    "meta_l": "win",
    "meta_r": "win",
    "win_l": "win",
    "win_r": "win",
    "super_l": "win",
    "super_r": "win",
}


def palette_key_from_keysym(keysym: str) -> str | None:
    """Tk の keysym をパレットのキー名へ変換する。対象外は None。"""
    raw = (keysym or "").strip()
    if not raw:
        return None
    folded = raw.casefold()
    if folded in _KEYSYM_ALIASES:
        return _KEYSYM_ALIASES[folded]
    if re.fullmatch(r"f\d{1,2}", folded):
        return folded
    if re.fullmatch(r"[0-9]", folded):
        return folded
    if re.fullmatch(r"[a-z]", folded):
        return folded
    return None


def _option_int(value: object, default: int = 0) -> int:
    """Tk の cget 値（Tcl_Obj 含む）を int にする。"""
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return default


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
        # 子のウィンドウ（Toplevel）は並べない。
        children = [child for child in self.winfo_children() if isinstance(child, tk.Widget)]
        width = self._width or self.winfo_width()
        if not children or width <= 1:
            return
        sizes = [(child.winfo_reqwidth(), child.winfo_reqheight()) for child in children]
        positions, height = flow_positions(sizes, width, gap=self._gap)
        for child, (x, y) in zip(children, positions):
            child.place(x=x, y=y)
        # ttk の cget('height') は Tcl_Obj のことがあり、int() が例外になる。
        if _option_int(self.cget("height")) != height:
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
        # Tip（現在コマンド）は折り返しで高さが増えても切れないよう、
        # wraplength 変更後に窓高さを追従させる。
        self._current_label = ttk.Label(footer, foreground=COLOR_MUTED, justify=tk.LEFT)
        self._current_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._footer = footer
        footer.bind("<Configure>", self._on_footer_configure)
        self._refresh_current()

        self.bind("<Escape>", self._on_escape)
        self.bind("<KeyPress>", self._on_key_press)
        self.bind("<<FlowResized>>", lambda _e: self.after_idle(self._grow_to_fit))
        self._notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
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

    def _on_footer_configure(self, event: tk.Event) -> None:
        wrap = max(120, int(event.width) - 90)
        try:
            current = int(str(self._current_label.cget("wraplength") or "0"))
        except ValueError:
            current = 0
        if current != wrap:
            self._current_label.configure(wraplength=wrap)
            self.after_idle(self._grow_to_fit)

    def _refresh_current(self) -> None:
        current = self._get_current()
        self._current_label.configure(text=f"現在: {current or '（空）'}")
        self.after_idle(self._grow_to_fit)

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
        self._key_tab = tab
        self._notebook.add(tab, text="キー")
        # 中身が高くなっても見切れないようスクロール可能にする。
        canvas = tk.Canvas(tab, highlightthickness=0, borderwidth=0)
        scroll = ttk.Scrollbar(tab, orient=tk.VERTICAL, command=canvas.yview)
        body = ttk.Frame(canvas)
        body_window = canvas.create_window((0, 0), window=body, anchor=tk.NW)

        def sync_scroll(_event: tk.Event | None = None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))

        def sync_width(event: tk.Event) -> None:
            canvas.itemconfigure(body_window, width=event.width)

        body.bind("<Configure>", sync_scroll)
        canvas.bind("<Configure>", sync_width)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)

        def bind_wheel(_event: tk.Event) -> None:
            canvas.bind_all("<MouseWheel>", on_wheel)

        def unbind_wheel(_event: tk.Event) -> None:
            canvas.unbind_all("<MouseWheel>")

        def on_wheel(event: tk.Event) -> None:
            canvas.yview_scroll(int(-event.delta / 120), "units")

        canvas.bind("<Enter>", bind_wheel)
        canvas.bind("<Leave>", unbind_wheel)
        self.bind("<Destroy>", lambda _e: canvas.unbind_all("<MouseWheel>"), add="+")

        mod_row = ttk.Frame(body)
        mod_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(mod_row, text="修飾キー").pack(side=tk.LEFT, padx=(0, 6))
        self._modifier_vars = {
            name: tk.BooleanVar(self, value=False) for name, _ in MODIFIERS
        }
        for name, label in MODIFIERS:
            ttk.Checkbutton(
                mod_row,
                text=label,
                variable=self._modifier_vars[name],
            ).pack(side=tk.LEFT, padx=4)
        ttk.Label(
            body,
            text=(
                "修飾キーを選んでからキーを押すと組み合わせ"
                "（例: Ctrl + C）を挿入します。"
            ),
            foreground=COLOR_MUTED,
        ).pack(anchor=tk.W, pady=(0, 4))
        style = ttk.Style(self)
        style.configure("PaletteKey.TButton", padding=(6, 2))
        self._key_flows: list[FlowFrame] = []
        for title, keys in _palette_key_rows().groups():
            ttk.Label(body, text=title, foreground=COLOR_MUTED).pack(anchor=tk.W)
            flow = FlowFrame(body)
            flow.pack(fill=tk.X, pady=(0, 6))
            self._key_flows.append(flow)
            for key in keys:
                ttk.Button(
                    flow,
                    text=_palette_key_label(key),
                    style="PaletteKey.TButton",
                    width=-3,
                    takefocus=False,
                    command=functools.partial(self._insert_key, key),
                )
        self.after_idle(self._relayout_key_flows)

    def _relayout_key_flows(self) -> None:
        """キータブ表示後にボタン行の高さを確定する。"""
        for flow in getattr(self, "_key_flows", []):
            if flow.winfo_exists():
                flow.relayout()
        self.after_idle(self._grow_to_fit)

    def _on_tab_changed(self, _event: tk.Event | None = None) -> None:
        if self._is_key_tab_selected():
            self.after_idle(self._relayout_key_flows)
            self.focus_set()

    def _is_key_tab_selected(self) -> bool:
        try:
            return self._notebook.index(self._notebook.select()) == self._notebook.index(
                self._key_tab
            )
        except tk.TclError:
            return False

    def _selected_modifiers(self) -> list[str]:
        return [name for name, _ in MODIFIERS if self._modifier_vars[name].get()]

    def _insert_key(self, key: str) -> None:
        self._insert(key_token(key, self._selected_modifiers()))

    def _on_escape(self, _event: tk.Event | None = None) -> str:
        """Esc は修飾なしなら閉じる。修飾ありのキータブでは […+Esc] を入れる。"""
        if self._is_key_tab_selected() and self._selected_modifiers():
            self._insert_key("esc")
            return "break"
        self.destroy()
        return "break"

    def _on_key_press(self, event: tk.Event) -> str | None:
        """キータブで実キー入力を受け、ボタンと同じトークンを挿入する。"""
        if not self._is_key_tab_selected():
            return None
        focus = self.focus_get()
        if focus is not None and str(focus.winfo_class()) in {"TEntry", "Entry"}:
            return None
        key = palette_key_from_keysym(str(event.keysym))
        if key is None:
            return None
        # 修飾キー自体の押下はチェックボックス側で扱う（単体挿入はボタンから）。
        if key in {name for name, _ in MODIFIERS} and not self._selected_modifiers():
            return None
        if key not in _palette_supported_keys():
            return None
        self._insert_key(key)
        return "break"
