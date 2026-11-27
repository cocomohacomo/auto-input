"""遷移コマンドのパレット UI。"""

from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from tkinter import messagebox, ttk

from src.domain.nav_catalog import NAV_COMMAND_CATALOG
from src.domain.nav_parse import DISPLAY_LABELS, _format_hotkey_token, _format_token
from src.domain.nav_suggestions import data_column_count, data_sheet_names, image_templates

PALETTE_CATEGORY_COLUMNS: dict[str, int] = {
    "移動": 3,
    "待機": 4,
    "制御": 2,
    "文字列": 1,
}
PALETTE_DATA_COLUMNS = 2
PALETTE_WINDOW_WIDTH = 380
PALETTE_WINDOW_HEIGHT = 440
PALETTE_WRAPLENGTH = 360
PALETTE_KEY_CHAR_PX = 10
PALETTE_KEY_PAD_PX = 4
PALETTE_KEY_SIDE_MARGIN = 24
PALETTE_BODY_HEIGHT = 340


@dataclass(frozen=True)
class PaletteKeyRows:
    """キーボタン用の 4 段レイアウト（Fn / 数字 / 英字 / 特殊）。"""

    function: tuple[str, ...]
    numbers: tuple[str, ...]
    letters: tuple[str, ...]
    special: tuple[str, ...]


def _palette_button_width(text: str, *, min_width: int = 4, max_width: int = 28) -> int:
    return max(min_width, min(max_width, len(text)))


def _palette_key_label(key: str) -> str:
    """修飾キータブのキー表示名（見切れ防止のため適切な大小文字）。"""
    if key in DISPLAY_LABELS:
        return DISPLAY_LABELS[key]
    if re.fullmatch(r"f\d{1,2}", key, re.IGNORECASE):
        return key.upper()
    if len(key) == 1:
        return key
    return key


def _palette_key_button_width(key: str) -> int:
    """キー表示に合わせたボタン幅（文字数）。ttk 余白分を加算。"""
    label = _palette_key_label(key)
    if len(label) == 1:
        return 3
    return len(label) + 1


def _palette_key_button_px(key: str) -> int:
    """キーボタンの推定ピクセル幅。"""
    return (
        _palette_key_button_width(key) * PALETTE_KEY_CHAR_PX
        + PALETTE_KEY_PAD_PX
    )


def _palette_grid_columns_for_keys(
    keys: tuple[str, ...],
    *,
    window_width: int = PALETTE_WINDOW_WIDTH,
) -> int:
    """ウィンドウ幅内に収まる最大列数（全キーが見切れないよう折り返す）。"""
    if not keys:
        return 1
    avail = window_width - PALETTE_KEY_SIDE_MARGIN
    upper = min(len(keys), 12)
    for cols in range(upper, 0, -1):
        col = 0
        row_width = 0
        fits = True
        for key in keys:
            if col == 0:
                row_width = 0
            row_width += _palette_key_button_px(key)
            if row_width > avail:
                fits = False
                break
            col += 1
            if col >= cols:
                col = 0
        if fits:
            return cols
    return 1


def _palette_key_rows() -> PaletteKeyRows:
    """サポート済みキーの 4 段レイアウト。"""
    function = tuple(f"f{n}" for n in range(1, 13))
    numbers = tuple(str(n) for n in range(10))
    letters = tuple(chr(code) for code in range(ord("a"), ord("z") + 1))
    special = (
        "esc",
        "prtsc",
        "tab",
        "space",
        "enter",
        "backspace",
        "delete",
        "home",
        "end",
        "pageup",
        "pagedown",
        "up",
        "down",
        "left",
        "right",
        "shift",
        "ctrl",
        "alt",
        "win",
    )
    return PaletteKeyRows(
        function=function,
        numbers=numbers,
        letters=letters,
        special=special,
    )


def _palette_supported_keys() -> frozenset[str]:
    rows = _palette_key_rows()
    keys: set[str] = set()
    for row in (rows.function, rows.numbers, rows.letters, rows.special):
        keys.update(row)
    return frozenset(keys)


class MiniNavPalette(tk.Toplevel):
    """修飾キー + キー選択のミニパレット。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        current: str,
        on_insert: Callable[[str], None],
        get_current: Callable[[], str] | None = None,
        anchor: tk.Misc | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_insert = on_insert
        self._get_current = get_current
        self.title("コマンドパレット")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        notebook = ttk.Notebook(self, padding=8)
        notebook.pack(fill=tk.BOTH, expand=True)
        notebook.configure(height=PALETTE_BODY_HEIGHT)

        self._ctrl = tk.BooleanVar(value=False)
        self._shift = tk.BooleanVar(value=False)
        self._alt = tk.BooleanVar(value=False)
        self._win = tk.BooleanVar(value=False)

        move_frame = ttk.Frame(notebook, padding=4)
        notebook.add(move_frame, text="キー")
        self._build_standalone_keys(move_frame)

        mod_frame = ttk.Frame(notebook, padding=4)
        notebook.add(mod_frame, text="修飾キー付き")
        mod_bar = ttk.Frame(mod_frame)
        mod_bar.pack(fill=tk.X, pady=(0, 6))
        for label, var in (
            ("Ctrl", self._ctrl),
            ("Shift", self._shift),
            ("Alt", self._alt),
            ("Win", self._win),
        ):
            ttk.Checkbutton(mod_bar, text=label, variable=var).pack(
                side=tk.LEFT,
                padx=4,
            )
        self._build_modifier_keys(mod_frame)

        delay_frame = ttk.Frame(notebook, padding=4)
        notebook.add(delay_frame, text="待機")
        self._build_key_grid(delay_frame, category="待機")

        image_frame = ttk.Frame(notebook, padding=4)
        notebook.add(image_frame, text="画像")
        self._build_image_grid(image_frame)

        data_frame = ttk.Frame(notebook, padding=4)
        notebook.add(data_frame, text="データ")
        self._build_data_grid(data_frame)

        control_frame = ttk.Frame(notebook, padding=4)
        notebook.add(control_frame, text="制御")
        self._build_key_grid(control_frame, category="制御")

        text_frame = ttk.Frame(notebook, padding=4)
        notebook.add(text_frame, text="文字列")
        self._build_key_grid(text_frame, category="文字列")

        self._current_label = ttk.Label(
            self,
            text=self._current_display(),
            wraplength=PALETTE_WRAPLENGTH,
        )
        self._current_label.pack(anchor=tk.W, padx=8, pady=(0, 4))

        btn_row = ttk.Frame(self, padding=(8, 0, 8, 8))
        btn_row.pack(fill=tk.X)
        ttk.Button(btn_row, text="閉じる", command=self.destroy).pack(
            side=tk.RIGHT,
        )

        self.update_idletasks()
        anchor_widget = anchor or parent
        parent_x = anchor_widget.winfo_rootx()
        parent_y = (
            anchor_widget.winfo_rooty() + anchor_widget.winfo_height()
        )
        self.geometry(
            f"{PALETTE_WINDOW_WIDTH}x{PALETTE_WINDOW_HEIGHT}"
            f"+{parent_x}+{parent_y}",
        )
        self.minsize(PALETTE_WINDOW_WIDTH, PALETTE_WINDOW_HEIGHT)
        self.maxsize(PALETTE_WINDOW_WIDTH, PALETTE_WINDOW_HEIGHT)

    def _current_display(self) -> str:
        """入力欄の現在値表示。"""
        if self._get_current is not None:
            text = self._get_current()
        else:
            text = ""
        return f"現在: {text or '（空）'}"

    def _insert_token(self, token: str) -> None:
        self._on_insert(token)
        self._current_label.config(text=self._current_display())

    def _build_button_grid(
        self,
        parent: ttk.Frame,
        buttons: list[tuple[str, Callable[[], None]]],
        *,
        columns: int,
        min_button_width: int = 4,
    ) -> None:
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.BOTH, expand=True)
        for col in range(columns):
            frame.columnconfigure(col, weight=1)
        row = 0
        column = 0
        for text, command in buttons:
            width = _palette_button_width(text, min_width=min_button_width)
            ttk.Button(
                frame,
                text=text,
                width=width,
                command=command,
            ).grid(row=row, column=column, padx=2, pady=2, sticky=tk.EW)
            column += 1
            if column >= columns:
                column = 0
                row += 1

    def _build_key_grid(self, parent: ttk.Frame, *, category: str) -> None:
        columns = PALETTE_CATEGORY_COLUMNS.get(category, 3)
        buttons: list[tuple[str, Callable[[], None]]] = []
        for item in NAV_COMMAND_CATALOG:
            if item.category != category:
                continue
            token = item.token
            buttons.append(
                (token, lambda t=token: self._insert_token(t)),
            )
        self._build_button_grid(parent, buttons, columns=columns)

    def _build_standalone_keys(self, parent: ttk.Frame) -> None:
        self._build_key_button_rows(
            parent,
            on_key=lambda key: self._insert_token(_format_token(key)),
        )

    def _build_modifier_keys(self, parent: ttk.Frame) -> None:
        self._build_key_button_rows(parent, on_key=self._insert_hotkey)

    def _build_key_button_rows(
        self,
        parent: ttk.Frame,
        *,
        on_key: Callable[[str], None],
    ) -> None:
        rows = _palette_key_rows()
        container = ttk.Frame(parent)
        container.pack(anchor=tk.NW, fill=tk.X)
        for keys in (rows.function, rows.numbers, rows.letters, rows.special):
            section = ttk.Frame(container)
            section.pack(anchor=tk.W, fill=tk.X, pady=(0, 6))
            columns = _palette_grid_columns_for_keys(keys)
            col = 0
            grid_row = 0
            for key in keys:
                label = _palette_key_label(key)
                width = _palette_key_button_width(key)
                ttk.Button(
                    section,
                    text=label,
                    width=width,
                    command=lambda k=key: on_key(k),
                ).grid(row=grid_row, column=col, padx=1, pady=1, sticky=tk.W)
                col += 1
                if col >= columns:
                    col = 0
                    grid_row += 1

    def _build_image_grid(self, parent: ttk.Frame) -> None:
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.BOTH, expand=True)
        templates = list(image_templates())
        if not templates:
            ttk.Label(
                frame,
                text="画像テンプレートが未登録です。\nGUIの「画像テンプレート」から登録してください。",
                foreground="#666666",
                justify=tk.LEFT,
                wraplength=PALETTE_WRAPLENGTH,
            ).pack(anchor=tk.W)
            return
        for template in templates:
            label = template.label or template.template_id
            for prefix, tip_suffix, suffix in (
                ("Image", "クリック", ""),
                ("Image", "見つからなければ続行", ",skip"),
                ("WaitImage", "出現待ち", ""),
                ("WaitImage", "出なければ続行", ",skip"),
            ):
                token = f"[{prefix}:{template.template_id}{suffix}]"
                row = ttk.Frame(frame)
                row.pack(fill=tk.X, anchor=tk.W, pady=2)
                width = _palette_button_width(
                    token,
                    min_width=4,
                    max_width=22,
                )
                ttk.Button(
                    row,
                    text=token,
                    width=width,
                    command=lambda t=token: self._insert_token(t),
                ).pack(side=tk.LEFT, padx=(0, 6))
                ttk.Label(
                    row,
                    text=f"{label}（{tip_suffix}）",
                    foreground="#666666",
                ).pack(side=tk.LEFT, anchor=tk.CENTER)

    def _build_scrollable_body(
        self,
        parent: ttk.Frame,
    ) -> ttk.Frame:
        """タブ内スクロール領域の中身フレームを返す。"""
        container = ttk.Frame(parent)
        container.pack(fill=tk.BOTH, expand=True)
        canvas = tk.Canvas(
            container,
            highlightthickness=0,
            borderwidth=0,
        )
        scrollbar = ttk.Scrollbar(
            container,
            orient=tk.VERTICAL,
            command=canvas.yview,
        )
        inner = ttk.Frame(canvas)
        window_id = canvas.create_window((0, 0), window=inner, anchor=tk.NW)

        def _sync_scroll_region(_event: tk.Event | None = None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _sync_inner_width(event: tk.Event) -> None:
            canvas.itemconfigure(window_id, width=event.width)

        def _on_mousewheel(event: tk.Event) -> str | None:
            delta = int(getattr(event, "delta", 0))
            if delta == 0:
                return None
            steps = -1 if delta > 0 else 1
            canvas.yview_scroll(steps, "units")
            return "break"

        inner.bind("<Configure>", _sync_scroll_region)
        canvas.bind("<Configure>", _sync_inner_width)
        canvas.bind("<Enter>", lambda _e: canvas.bind_all(
            "<MouseWheel>",
            _on_mousewheel,
        ))
        canvas.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        return inner

    def _build_data_grid(self, parent: ttk.Frame) -> None:
        from src.domain.nav_catalog import data_suggestions_for

        frame = self._build_scrollable_body(parent)
        for col in range(PALETTE_DATA_COLUMNS):
            frame.columnconfigure(col, weight=1)
        items = data_suggestions_for(
            data_column_count(),
            data_sheet_names(),
        )
        if not items:
            ttk.Label(
                frame,
                text=(
                    "データファイルが未読込です。\n"
                    "右ペインからファイルを選択してください。"
                ),
                foreground="#666666",
                justify=tk.LEFT,
            ).pack(anchor=tk.W)
            return
        column = 0
        row = 0
        for item in items:
            width = _palette_button_width(item.token)
            ttk.Button(
                frame,
                text=item.token,
                width=width,
                command=lambda t=item.token: self._insert_token(t),
            ).grid(
                row=row,
                column=column,
                padx=2,
                pady=2,
                sticky=tk.EW,
            )
            ttk.Label(
                frame,
                text=item.tip,
                foreground="#666666",
                wraplength=220,
            ).grid(
                row=row + 1,
                column=column,
                padx=2,
                pady=(0, 6),
                sticky=tk.W,
            )
            column += 1
            if column >= PALETTE_DATA_COLUMNS:
                column = 0
                row += 2

    def _insert_hotkey(self, key: str) -> None:
        modifiers: list[str] = []
        if self._ctrl.get():
            modifiers.append("ctrl")
        if self._alt.get():
            modifiers.append("alt")
        if self._shift.get():
            modifiers.append("shift")
        if self._win.get():
            modifiers.append("win")
        if not modifiers:
            if key.isdigit():
                messagebox.showinfo(
                    "修飾キー付き",
                    "0〜9 は待機 [N] と区別されるため、\n"
                    "Ctrl / Alt 等の修飾キーと組み合わせて使ってください。",
                    parent=self,
                )
                return
            token = _format_token(key)
        else:
            from src.domain.nav_parse import _build_hotkey_token

            token = _format_hotkey_token(_build_hotkey_token(modifiers, key))
        self._insert_token(token)
