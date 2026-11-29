"""コマンド入力欄（候補ポップアップ・入力の確認表示・パレット呼び出し）。

操作:
- 入力欄にフォーカスを置いたまま、↑↓ で候補を選び、Enter / Tab で確定、Esc で候補を閉じる
  （候補が出ていないときの Esc は編集の取り消し）。
- [ ^ ! # を打つと候補が出る。Ctrl+Space / Alt+↓ でいつでも出せる。
- 候補は「カーソルがあるコマンド」に対して出し、確定するとそのコマンドを置き換える。
- 入力欄の下の 1 行に、エラー → 正規化した表記 → 書き方のヒントの順で 1 つだけ出す。
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from collections.abc import Callable
from tkinter import ttk

from src.domain.nav_catalog import NavCommandSuggestion
from src.domain.nav_parse import validate_nav_line
from src.domain.nav_suggestions import (
    _input_fragment,
    context_tip_for,
    filter_suggestions,
    insert_token,
    replace_fragment,
)
from src.gui.popup_geometry import place_below_or_above
from src.infra.debug_log import debug_log

COLOR_BG = "#ffffff"
COLOR_BORDER = "#9aa4b2"
COLOR_MUTED = "#5f6b7a"
COLOR_ERROR = "#b00020"
COLOR_PREVIEW = "#0b5cad"
COLOR_SELECT = "#0078d4"
STATUS_DELAY_MS = 80
FOCUS_CHECK_MS = 50


def _is_auto_open_fragment(fragment: str) -> bool:
    """打っている途中で候補を自動で出す断片か（[…、^c / !Tab / #Up など）。"""
    if not fragment:
        return False
    if fragment[0] in "^!#":
        return True
    return fragment.startswith("[") and "]" not in fragment


class SuggestionPopup:
    """入力欄の下（入りきらなければ上）に出す候補一覧。フォーカスは取らない。"""

    MAX_ROWS = 8
    MIN_WIDTH = 320
    MAX_WIDTH = 640

    def __init__(self, owner: tk.Misc, on_accept: Callable[[int], None]) -> None:
        self._owner = owner
        self._on_accept = on_accept
        self.items: list[NavCommandSuggestion] = []
        self._placing = False
        self._last_geometry = ""
        self._last_topmost: bool | None = None
        self.window = tk.Toplevel(owner)
        self.window.withdraw()
        self.window.overrideredirect(True)
        frame = tk.Frame(
            self.window,
            bg=COLOR_BG,
            highlightthickness=1,
            highlightbackground=COLOR_BORDER,
        )
        frame.pack(fill=tk.BOTH, expand=True)
        self._font = tkfont.nametofont("TkDefaultFont")
        body = tk.Frame(frame, bg=COLOR_BG)
        body.pack(fill=tk.BOTH, expand=True, padx=2, pady=(2, 0))
        self.listbox = tk.Listbox(
            body,
            activestyle=tk.NONE,
            exportselection=False,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            takefocus=0,
            selectbackground=COLOR_SELECT,
            selectforeground="#ffffff",
            bg=COLOR_BG,
            font=self._font,
        )
        self._scrollbar = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=self._scrollbar.set)
        self.listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.tip = tk.Label(
            frame,
            anchor=tk.W,
            justify=tk.LEFT,
            bg=COLOR_BG,
            fg=COLOR_MUTED,
            padx=4,
            pady=2,
        )
        self.tip.pack(fill=tk.X)
        # クリックで入力欄からフォーカスを奪わない（Listbox 既定の束縛を通さない）。
        self.listbox.bind("<Button-1>", self._on_click)
        self.listbox.bind("<Motion>", self._on_motion)

    def visible(self) -> bool:
        try:
            return bool(self.window.winfo_ismapped())
        except tk.TclError:
            return False

    def selected(self) -> int | None:
        selection = self.listbox.curselection()
        return int(selection[0]) if selection else None

    def show(self, items: list[NavCommandSuggestion], anchor: tk.Misc) -> None:
        self.items = items
        self.listbox.delete(0, tk.END)
        for item in items:
            self.listbox.insert(tk.END, f" {item.token}    {item.tip}")
        rows = min(len(items), self.MAX_ROWS)
        self.listbox.configure(height=rows)
        if len(items) > self.MAX_ROWS:
            self._scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        else:
            self._scrollbar.pack_forget()
        self.select(0)
        # 入力中の再表示では前面に出す。Configure 追従では lift しない（固まり防止）。
        self._place(anchor, raise_window=True)

    def _place(self, anchor: tk.Misc, *, raise_window: bool = False) -> None:
        # 最前面ウィンドウでは geometry / topmost / lift のたびに Configure が
        # 飛び、追従バインドと組み合わさると update が戻らなくなる。
        if self._placing:
            return
        self._placing = True
        try:
            widest = max(
                (
                    self._font.measure(self.listbox.get(i))
                    for i in range(len(self.items))
                ),
                default=0,
            )
            width = max(
                anchor.winfo_width(),
                self.MIN_WIDTH,
                min(widest + 32, self.MAX_WIDTH),
            )
            try:
                current_wrap = int(str(self.tip.cget("wraplength") or "0"))
            except ValueError:
                current_wrap = 0
            if current_wrap != width - 12:
                self.tip.configure(wraplength=width - 12)
            self.window.update_idletasks()
            height = max(1, int(self.window.winfo_reqheight()))
            x, y = place_below_or_above(
                anchor_x=anchor.winfo_rootx(),
                anchor_top=anchor.winfo_rooty(),
                anchor_bottom=anchor.winfo_rooty() + anchor.winfo_height(),
                width=width,
                height=height,
                screen_width=anchor.winfo_screenwidth(),
                screen_height=anchor.winfo_screenheight(),
            )
            geometry = f"{width}x{height}+{x}+{y}"
            if geometry != self._last_geometry:
                self.window.geometry(geometry)
                self._last_geometry = geometry
            # 最前面固定のメイン画面の後ろに隠れないよう、親の最前面設定に合わせる。
            try:
                topmost = bool(anchor.winfo_toplevel().attributes("-topmost"))
            except tk.TclError:
                topmost = False
            if topmost != self._last_topmost:
                try:
                    self.window.attributes("-topmost", topmost)
                except tk.TclError:
                    pass
                self._last_topmost = topmost
            if not self.visible():
                self.window.deiconify()
                raise_window = True
            # overrideredirect の候補は、入力フォーカスが親にあると裏に回る。
            # show 経路でのみ lift し、Configure 追従では呼ばない。
            if raise_window:
                self.window.lift()
        finally:
            self._placing = False

    def reposition(self, anchor: tk.Misc) -> None:
        if self.visible() and not self._placing:
            self._place(anchor, raise_window=False)

    def select(self, index: int) -> None:
        if not self.items:
            self.tip.configure(text="")
            return
        index = max(0, min(index, len(self.items) - 1))
        self.listbox.selection_clear(0, tk.END)
        self.listbox.selection_set(index)
        self.listbox.activate(index)
        self.listbox.see(index)
        item = self.items[index]
        example = f"　入力例: {item.caret}" if item.caret else ""
        self.tip.configure(text=f"{item.tip}{example}　（Enter / Tab で確定）")
        # Tip が折り返すと固定高さでは下端が切れるので、表示中だけ高さを追従する。
        if self.visible() and not self._placing:
            self._fit_tip_height()

    def _fit_tip_height(self) -> None:
        """現在の幅のまま、Tip 折り返し分だけ窓高さを合わせる。"""
        try:
            width = max(self.MIN_WIDTH, int(self.window.winfo_width()))
        except tk.TclError:
            return
        self.window.update_idletasks()
        height = max(1, int(self.window.winfo_reqheight()))
        try:
            x = int(self.window.winfo_x())
            y = int(self.window.winfo_y())
        except tk.TclError:
            return
        geometry = f"{width}x{height}+{x}+{y}"
        if geometry != self._last_geometry:
            self.window.geometry(geometry)
            self._last_geometry = geometry

    def move(self, delta: int) -> None:
        current = self.selected()
        self.select((current if current is not None else -1) + delta)

    def hide(self) -> None:
        try:
            self.window.withdraw()
        except tk.TclError:
            pass
        # 次回 show で geometry / lift を必ずやり直す。
        self._last_geometry = ""

    def destroy(self) -> None:
        try:
            self.window.destroy()
        except tk.TclError:
            pass

    def _on_click(self, event: tk.Event) -> str:
        index = self.listbox.nearest(event.y)
        if 0 <= index < len(self.items):
            self.select(index)
            self._on_accept(index)
        return "break"

    def _on_motion(self, event: tk.Event) -> None:
        index = self.listbox.nearest(event.y)
        if 0 <= index < len(self.items) and index != self.selected():
            self.select(index)


class NavCommandAutocomplete(ttk.Frame):
    """コマンド入力欄。グリッドのセルの上に place して使う。"""

    def __init__(self, parent: tk.Misc, *, on_commit: Callable[..., None]) -> None:
        super().__init__(parent)
        self._parent = parent
        self._on_commit = on_commit
        self._status_job: str | None = None
        self._follow_job: str | None = None
        self._active_palette: tk.Toplevel | None = None

        row = ttk.Frame(self)
        row.pack(fill=tk.X)
        self._text = tk.StringVar(self)
        self.entry = ttk.Entry(row, textvariable=self._text)
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._palette_btn = ttk.Button(
            row,
            text="…",
            width=3,
            takefocus=False,
            command=self.open_palette,
        )
        self._palette_btn.pack(side=tk.LEFT)
        self._status = tk.Label(
            self,
            anchor=tk.W,
            justify=tk.LEFT,
            bg=COLOR_BG,
            fg=COLOR_MUTED,
            padx=4,
            highlightthickness=1,
            highlightbackground=COLOR_BORDER,
        )
        self._status.pack(fill=tk.X)
        self._status_font = tkfont.nametofont(self._status.cget("font"))
        self._status.bind("<Configure>", lambda _e: self._schedule_status())

        self._popup = SuggestionPopup(self, self._accept)
        self._text.trace_add("write", self._on_text_changed)
        for sequence, handler in (
            ("<Down>", self._on_down),
            ("<Up>", self._on_up),
            ("<Next>", lambda _e: self._page(1)),
            ("<Prior>", lambda _e: self._page(-1)),
            ("<Return>", self._on_return),
            ("<KP_Enter>", self._on_return),
            ("<Tab>", self._on_tab),
            ("<Escape>", self._on_escape),
            ("<Control-space>", self._open_suggestions),
            ("<Alt-Down>", self._open_suggestions),
            ("<FocusOut>", self._on_focus_out),
            ("<KeyRelease-Left>", self._on_cursor_moved),
            ("<KeyRelease-Right>", self._on_cursor_moved),
            ("<KeyRelease-Home>", self._on_cursor_moved),
            ("<KeyRelease-End>", self._on_cursor_moved),
            ("<ButtonRelease-1>", self._on_cursor_moved),
        ):
            self.entry.bind(sequence, handler)
        self._follow_tag = f"NavAutocompleteFollow{id(self)}"
        toplevel = self.winfo_toplevel()
        toplevel.bindtags((self._follow_tag, *toplevel.bindtags()))
        # Configure のたびに同期で置き直すと、最前面時にイベントが連鎖して固まる。
        self.bind_class(self._follow_tag, "<Configure>", self._schedule_follow)
        self._schedule_status()

    # --- 外から使う操作（grid_editor） ---

    def focus_set(self) -> None:
        self.entry.focus_set()

    def insert(self, index: str | int, text: str) -> None:
        self.entry.insert(index, text)

    def select_range(self, start: str | int, end: str | int) -> None:
        self.entry.select_range(start, end)

    def get(self) -> str:
        return self._text.get()

    def unbind_focus_out(self) -> None:
        self.entry.unbind("<FocusOut>")

    def bind_focus_out(self) -> None:
        """警告ダイアログの後に、フォーカス外れでの確定を戻す。"""
        self.entry.bind("<FocusOut>", self._on_focus_out)

    def open_suggestions_if_typing(self) -> None:
        """入力途中（[… や ^ など）なら候補を出す。セルへの直接入力で編集を始めたとき用。"""
        if _is_auto_open_fragment(self._fragment()):
            self._refresh_popup()

    def destroy(self) -> None:
        for job in (self._status_job, self._follow_job):
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
        self._status_job = None
        self._follow_job = None
        try:
            toplevel = self.winfo_toplevel()
            toplevel.bindtags(tuple(tag for tag in toplevel.bindtags() if tag != self._follow_tag))
        except tk.TclError:
            pass
        self._popup.destroy()
        super().destroy()

    def _schedule_follow(self, _event: tk.Event | None = None) -> None:
        """親窓の移動・リサイズに候補を追従させる（アイドルへまとめる）。"""
        if self._follow_job is not None:
            return
        self._follow_job = self.after_idle(self._follow_popup)

    def _follow_popup(self) -> None:
        self._follow_job = None
        if self.winfo_exists():
            self._popup.reposition(self)

    # --- パレット ---

    def open_palette(self) -> None:
        from src.gui.nav_palette import MiniNavPalette

        self._popup.hide()
        palette = MiniNavPalette(
            self.winfo_toplevel(),
            on_insert=self.insert_at_cursor,
            get_current=self.get,
            anchor=self,
        )
        self._active_palette = palette

        def on_closed(_event: tk.Event | None = None) -> None:
            if self._active_palette is palette:
                self._active_palette = None
            if self.entry.winfo_exists():
                self.entry.focus_set()

        palette.bind("<Destroy>", on_closed, add="+")

    def insert_at_cursor(self, token: str) -> None:
        """パレットから選んだトークンを、カーソル位置のコマンドの後ろへ足す。"""
        value, cursor = insert_token(self.get(), self._cursor(), token)
        self._set_value(value, cursor)

    # --- 内部 ---

    def _cursor(self) -> int:
        return int(self.entry.index(tk.INSERT))

    def _fragment(self) -> str:
        return _input_fragment(self.get(), self._cursor())

    def _set_value(self, value: str, cursor: int) -> None:
        self._text.set(value)
        self.entry.icursor(cursor)
        self.entry.xview_moveto(1.0 if cursor >= len(value) else 0.0)
        self.entry.focus_set()

    def _on_text_changed(self, *_args: object) -> None:
        self._schedule_status()
        # 文字の挿入はこの通知の後でカーソルが進むので、描画前に判定する。
        self.after_idle(self._update_popup_for_typing)

    def _update_popup_for_typing(self) -> None:
        if not self.entry.winfo_exists():
            return
        if self._popup.visible() or _is_auto_open_fragment(self._fragment()):
            self._refresh_popup()

    def _on_cursor_moved(self, _event: tk.Event | None = None) -> None:
        self._schedule_status()
        if self._popup.visible():
            self._refresh_popup()

    def _refresh_popup(self) -> None:
        items = filter_suggestions(self.get(), self._cursor())
        if not items:
            self._popup.hide()
            return
        self._popup.show(items, self)

    def _open_suggestions(self, _event: tk.Event | None = None) -> str:
        self._refresh_popup()
        return "break"

    def _accept(self, index: int) -> None:
        if not 0 <= index < len(self._popup.items):
            return
        token = self._popup.items[index].token
        self._popup.hide()
        value, cursor = replace_fragment(self.get(), self._cursor(), token)
        self._set_value(value, cursor)
        # 確定直後に同じ候補を出し直さない。
        self.after_idle(self._popup.hide)

    def _on_down(self, _event: tk.Event) -> str:
        if self._popup.visible():
            self._popup.move(1)
            self._schedule_status()
        else:
            self._refresh_popup()
        return "break"

    def _on_up(self, _event: tk.Event) -> str | None:
        if self._popup.visible():
            self._popup.move(-1)
            self._schedule_status()
            return "break"
        return None

    def _page(self, direction: int) -> str | None:
        if self._popup.visible():
            self._popup.move(direction * SuggestionPopup.MAX_ROWS)
            self._schedule_status()
            return "break"
        return None

    def _on_return(self, _event: tk.Event) -> str:
        index = self._popup.selected() if self._popup.visible() else None
        if index is not None:
            self._accept(index)
            return "break"
        self._popup.hide()
        self._on_commit()
        return "break"

    def _on_tab(self, _event: tk.Event) -> str | None:
        index = self._popup.selected() if self._popup.visible() else None
        if index is not None:
            self._accept(index)
            return "break"
        return None

    def _on_escape(self, _event: tk.Event) -> str:
        if self._popup.visible():
            self._popup.hide()
            return "break"
        self._on_commit(cancel=True)
        return "break"

    def _on_focus_out(self, _event: tk.Event) -> None:
        self.after(FOCUS_CHECK_MS, self._check_focus_out)

    def _check_focus_out(self) -> None:
        if not self.entry.winfo_exists():
            return
        try:
            focus = self.focus_get()
        except (KeyError, tk.TclError):
            return
        if self._should_keep_editing(focus):
            return
        self._popup.hide()
        self._on_commit()

    def _should_keep_editing(self, focus: tk.Misc | None) -> bool:
        """フォーカス先がコマンド編集を続けるべき部品か（入力欄・候補・パレット）。"""
        keep = (self.entry, self._palette_btn, self._popup.window, self._popup.listbox)
        if focus in keep:
            return True
        palette = self._active_palette
        if palette is None or not palette.winfo_exists():
            return False
        widget = focus
        try:
            while widget is not None:
                if widget == palette:
                    return True
                widget = widget.master
        except tk.TclError as exc:
            debug_log("gui.nav_autocomplete.palette_parent_failed", error=repr(exc))
        return False

    def _schedule_status(self) -> None:
        if self._status_job is not None:
            self.after_cancel(self._status_job)
        self._status_job = self.after(STATUS_DELAY_MS, self._update_status)

    def _update_status(self) -> None:
        self._status_job = None
        if not self._status.winfo_exists():
            return
        message, color = status_line(
            self.get(),
            self._cursor(),
            selected_tip=self._selected_suggestion_tip(),
        )
        width = self._status.winfo_width() - 12
        self._status.configure(
            text=fit_one_line(message, self._status_font, width),
            fg=color,
        )

    def _selected_suggestion_tip(self) -> str | None:
        """候補が開いていれば、選択中コマンドの説明を返す。"""
        if not self._popup.visible():
            return None
        index = self._popup.selected()
        if index is None or not (0 <= index < len(self._popup.items)):
            return None
        item = self._popup.items[index]
        example = f"　入力例: {item.caret}" if item.caret else ""
        return f"{item.tip}{example}"


def fit_one_line(text: str, font: tkfont.Font, width: int) -> str:
    """1 行に収まらなければ末尾を「…」で省く（折り返して下の行を隠さないため）。"""
    text = " ".join(text.split())
    if width <= 0 or font.measure(text) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if font.measure(text[:middle] + "…") <= width:
            low = middle
        else:
            high = middle - 1
    return text[:low] + "…"


def status_line(
    text: str,
    cursor: int | None = None,
    *,
    selected_tip: str | None = None,
) -> tuple[str, str]:
    """入力欄の下に出す 1 行（文言, 色）。

    優先順: エラー（書きかけ以外） → 選択中候補の Tip → 文脈 Tip → 正規化。
    初めての入力・再編集中も Tip を優先して見せる。
    """
    typing = _is_auto_open_fragment(_input_fragment(text, cursor))
    if text.strip():
        result = validate_nav_line(text)
        # 書きかけの [… は誤りではないので、エラーではなくヒントを出す。
        if not result.ok and not typing:
            return f"エラー: {result.error_message}", COLOR_ERROR
    if selected_tip:
        return selected_tip, COLOR_MUTED
    hint = context_tip_for(text, cursor)
    if text.strip():
        result = validate_nav_line(text)
        if (
            result.ok
            and result.normalized
            and result.normalized != text.strip()
            and not typing
            and hint.startswith("Tip: 省略記法")
        ):
            # 一般 Tip しか無いときだけ正規化を出す（再編集中の文脈 Tip を隠さない）。
            return f"正規化: {result.normalized}", COLOR_PREVIEW
    return hint, COLOR_MUTED
