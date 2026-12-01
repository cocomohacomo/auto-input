"""データグリッドのフォーカス・セル編集。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk

from src.domain.nav_parse import validate_nav_line
from src.gui.nav_autocomplete import NavCommandAutocomplete
from src.gui.tree_highlight import COMMAND_PLACEHOLDER
from src.infra.debug_log import debug_log
from src.infra.setting_store import record_recent_nav_tokens
from src.messages import NAV_PARSE_WARNING


class DataGridEditor:
    """Treeview グリッドのキーボード操作とインライン編集。"""

    LABEL_COL = "#2"
    COMMAND_COL = "#3"
    FLOW_COL = "#5"
    GRID_COLS = ("#1", "#2", "#3", "#4", "#5")
    DEFAULT_EDITABLE_COLS = frozenset({LABEL_COL, COMMAND_COL})
    _NAV_EDIT_KEYSYMS = frozenset({
        "bracketleft",
        "bracketright",
        "asciicircum",
        "comma",
        "space",
    })
    _GRID_IGNORE_KEYSYMS = frozenset({
        "Tab",
        "Escape",
        "Return",
        "KP_Enter",
        "BackSpace",
        "Delete",
        "Insert",
        "Home",
        "End",
        "Prior",
        "Next",
        "Left",
        "Right",
        "Up",
        "Down",
        "F1",
        "F2",
        "F3",
        "F4",
        "F5",
        "F6",
        "F7",
        "F8",
        "F9",
        "F10",
        "F11",
        "F12",
        "Shift_L",
        "Shift_R",
        "Control_L",
        "Control_R",
        "Alt_L",
        "Alt_R",
        "Meta_L",
        "Meta_R",
        "Win_L",
        "Win_R",
        "Caps_Lock",
        "Num_Lock",
        "Scroll_Lock",
    })
    COL_TO_FIELD = {
        "#1": "order",
        "#2": "label",
        "#3": "command",
        "#4": "sent",
        "#5": "flow",
    }

    def __init__(
        self,
        root: tk.Tk,
        tree: ttk.Treeview,
        *,
        is_blocked: Callable[[], bool],
        on_command_commit: Callable[[int, str], None],
        on_label_commit: Callable[[int, str], None] | None = None,
        on_move_up: Callable[[int], bool] | None = None,
        on_move_down: Callable[[int], bool] | None = None,
        can_edit_column: Callable[[str], bool] | None = None,
        on_edit_flow_control: Callable[[], None] | None = None,
    ) -> None:
        self._root = root
        self._tree = tree
        self._is_blocked = is_blocked
        self._on_command_commit = on_command_commit
        self._on_label_commit = on_label_commit
        self._on_move_up = on_move_up
        self._on_move_down = on_move_down
        self._on_edit_flow_control = on_edit_flow_control
        self._can_edit_column = can_edit_column or (
            lambda column: column in self.DEFAULT_EDITABLE_COLS
        )
        self._edit_entry: NavCommandAutocomplete | ttk.Entry | None = None
        self._edit_item: str | None = None
        self._edit_column: str | None = None
        self._committing = False
        self._focus_item: str | None = None
        self.focus_row_index: int = 0
        self._focus_col: str = self.COMMAND_COL
        self._focus_bars: list[tk.Frame] = []
        self._bind_events()

    @property
    def is_editing(self) -> bool:
        """セル編集中か。"""
        return self._edit_item is not None

    def _bind_events(self) -> None:
        self._tree.bind("<Button-1>", self._on_tree_click)
        self._tree.bind("<Double-Button-1>", self._on_tree_double_click)
        self._tree.bind("<KeyPress>", self._on_grid_key)
        self._tree.bind("<F2>", self._on_grid_f2)

    def after_refresh(self, *, processing: bool = False) -> None:
        """データ再描画後にフォーカスリングを更新する。"""
        if self.is_editing:
            return
        if processing:
            self._hide_focus_ring()
            return
        self._ensure_focus()
        self._schedule_focus_ring_update()

    def on_tree_scrolled(self) -> None:
        """スクロール後に選択枠または編集欄を現在セルへ追従させる。"""
        if self.is_editing:
            self._reposition_edit_entry()
            return
        self._update_focus_ring()

    def _reposition_edit_entry(self) -> None:
        """編集中エントリを現在のセル bbox へ合わせる。"""
        if self._edit_entry is None or self._edit_item is None:
            return
        field = self.COL_TO_FIELD.get(self._edit_column or "")
        if not field:
            return
        bbox = self._tree_bbox(self._edit_item, column=field)
        if not bbox:
            return
        x, y, w, h = bbox
        if self._edit_column == self.LABEL_COL:
            self._edit_entry.place(
                x=x, y=y, width=max(w, 160), height=h,
            )
            return
        self._edit_entry.place(x=x, y=y, width=max(w, 400))

    def _schedule_focus_ring_update(self, attempt: int = 0) -> None:
        try:
            if not self._root.winfo_exists():
                return
        except tk.TclError as exc:
            debug_log(
                "gui.grid_editor.focus_schedule_failed",
                error=repr(exc),
            )
            return
        if self.is_editing:
            return
        if not self._sync_focus_item():
            self._hide_focus_ring()
            return
        self._tree.update_idletasks()
        if self._update_focus_ring():
            return
        if attempt >= 8:
            return
        delay = 16 if attempt < 3 else 50
        self._root.after(
            delay,
            lambda: self._schedule_focus_ring_update(attempt + 1),
        )

    def _tree_items(self) -> tuple[str, ...]:
        return tuple(self._tree.get_children())

    def _is_valid_tree_item(self, item: str | None) -> bool:
        return bool(item) and item in self._tree_items()

    def _tree_bbox(self, item: str, *, column: str) -> tuple[int, int, int, int] | None:
        """Treeview の bbox を取得する。無効な item では None。"""
        if not self._is_valid_tree_item(item):
            return None
        try:
            bbox = self._tree.bbox(item, column=column)
        except tk.TclError as exc:
            debug_log(
                "gui.grid_editor.tree_bbox_failed",
                error=repr(exc),
            )
            return None
        if not bbox:
            return None
        return bbox

    def _set_focus(self, item: str, column: str) -> None:
        if column not in self.GRID_COLS:
            return
        if not self._is_valid_tree_item(item):
            if not self._sync_focus_item():
                return
            focus_item = self._focus_item
            if not focus_item:
                return
            item = focus_item
        self._focus_item = item
        self.focus_row_index = self._tree.index(item)
        self._focus_col = column
        self._tree.selection_set(item)
        self._tree.focus(item)
        self._tree.see(item)
        self._update_focus_ring()

    def _sync_focus_item(self) -> bool:
        items = self._tree_items()
        if not items:
            self._focus_item = None
            return False
        if self._focus_col not in self.GRID_COLS:
            self._focus_col = self.COMMAND_COL
        row_index = self.focus_row_index
        if row_index < 0 or row_index >= len(items):
            row_index = 0
            self.focus_row_index = 0
        self._focus_item = items[row_index]
        return True

    def _restore_keyboard_focus(self) -> None:
        if self._is_blocked() or self.is_editing:
            return
        self._ensure_focus()
        if not self._focus_item:
            return
        self._tree.selection_set(self._focus_item)
        self._tree.focus(self._focus_item)
        self._tree.focus_set()
        self._tree.see(self._focus_item)
        self._update_focus_ring()

    def _ensure_focus(self) -> None:
        if not self._sync_focus_item():
            self._hide_focus_ring()
            return
        assert self._focus_item is not None
        self._tree.selection_set(self._focus_item)
        self._tree.focus(self._focus_item)
        self._tree.see(self._focus_item)

    def _ensure_focus_bars(self) -> None:
        if self._focus_bars:
            return
        color = "#0078d4"
        for _ in range(4):
            self._focus_bars.append(
                tk.Frame(self._tree, bg=color, bd=0, highlightthickness=0)
            )

    def _update_focus_ring(self) -> bool:
        if self.is_editing or not self._sync_focus_item():
            self._hide_focus_ring()
            return False
        field = self.COL_TO_FIELD.get(self._focus_col)
        if not field or not self._focus_item:
            self._hide_focus_ring()
            return False
        bbox = self._tree_bbox(self._focus_item, column=field)
        if not bbox:
            self._hide_focus_ring()
            return False
        x, y, w, h = bbox
        if w <= 0 or h <= 0:
            self._hide_focus_ring()
            return False
        cx = max(0, x + w // 2)
        cy = max(0, y + h // 2)
        region = self._tree.identify_region(cx, cy)
        if region in ("heading", "separator"):
            self._hide_focus_ring()
            return False
        self._ensure_focus_bars()
        thickness = 2
        inset = 1
        if h <= thickness * 2 + inset * 2 or w <= thickness * 2 + inset * 2:
            self._hide_focus_ring()
            return False
        x += inset
        y += inset
        w -= inset * 2
        h -= inset * 2
        top, bottom, left, right = self._focus_bars
        top.place(x=x, y=y, width=w, height=thickness)
        bottom.place(x=x, y=y + h - thickness, width=w, height=thickness)
        left.place(x=x, y=y, width=thickness, height=h)
        right.place(x=x + w - thickness, y=y, width=thickness, height=h)
        for bar in self._focus_bars:
            bar.lift()
        return True

    def _hide_focus_ring(self) -> None:
        for bar in self._focus_bars:
            bar.place_forget()

    def _grid_move(self, *, dcol: int = 0, drow: int = 0) -> None:
        items = self._tree_items()
        if not items:
            return
        row_idx = self.focus_row_index
        if row_idx < 0 or row_idx >= len(items):
            row_idx = 0
        col_idx = self.GRID_COLS.index(self._focus_col)
        col_idx += dcol
        row_idx += drow
        while col_idx < 0:
            row_idx -= 1
            col_idx += len(self.GRID_COLS)
        while col_idx >= len(self.GRID_COLS):
            row_idx += 1
            col_idx -= len(self.GRID_COLS)
        if row_idx < 0 or row_idx >= len(items):
            return
        self.focus_row_index = row_idx
        self._focus_col = self.GRID_COLS[col_idx]
        self._set_focus(items[row_idx], self.GRID_COLS[col_idx])

    def _on_tree_click(self, event) -> str | None:
        if self._is_blocked() or self.is_editing:
            return None
        region = self._tree.identify_region(event.x, event.y)
        if region != "cell":
            return None
        column = self._tree.identify_column(event.x)
        item = self._tree.identify_row(event.y)
        if not item or column not in self.GRID_COLS:
            return None
        self._set_focus(item, column)
        self._restore_keyboard_focus()
        return None

    def _on_tree_double_click(self, event) -> str | None:
        if self._is_blocked():
            return "break"
        if self.is_editing:
            return "break"
        region = self._tree.identify_region(event.x, event.y)
        if region != "cell":
            return None
        column = self._tree.identify_column(event.x)
        item = self._tree.identify_row(event.y)
        if not item or not self._can_edit_column(column):
            return "break"
        self._set_focus(item, column)
        self._begin_cell_edit(item, column)
        return "break"

    def _on_grid_f2(self, _event) -> str:
        if self._is_blocked() or self.is_editing:
            return "break"
        self._ensure_focus()
        if not self._focus_item or not self._can_edit_column(self._focus_col):
            return "break"
        self._begin_cell_edit(self._focus_item, self._focus_col)
        return "break"

    def _on_grid_key(self, event) -> str | None:
        if self._is_blocked() or self.is_editing:
            return None
        self._ensure_focus()
        if not self._focus_item:
            return None
        keysym = event.keysym
        if event.state & 0x20000 and keysym in ("Up", "Down"):
            row_index = self.focus_row_index
            if keysym == "Up" and self._on_move_up:
                if self._on_move_up(row_index):
                    self.focus_row_index = max(0, row_index - 1)
                    self._ensure_focus()
                return "break"
            if keysym == "Down" and self._on_move_down:
                if self._on_move_down(row_index):
                    self.focus_row_index = row_index + 1
                    self._ensure_focus()
                return "break"
        if keysym in ("Left", "Right", "Up", "Down", "Return", "KP_Enter"):
            if keysym == "Left":
                self._grid_move(dcol=-1)
            elif keysym in ("Right", "Return", "KP_Enter"):
                self._grid_move(dcol=1)
            elif keysym == "Up":
                self._grid_move(drow=-1)
            elif keysym == "Down":
                self._grid_move(drow=1)
            return "break"
        if (
            self._focus_col == self.COMMAND_COL
            and self._can_edit_column(self.COMMAND_COL)
        ):
            char = self._typable_command_char(event)
            if char is not None:
                self._begin_command_edit(
                    self._focus_item,
                    replace_with=char,
                )
                return "break"
        return None

    def _typable_command_char(self, event) -> str | None:
        """コマンドセル編集を開始できる入力キーを返す。"""
        if event.state & 0x0004:
            return None
        if event.state & 0x20000:
            return None
        keysym = event.keysym
        if keysym in self._GRID_IGNORE_KEYSYMS:
            return None
        if event.char and len(event.char) == 1 and event.char.isprintable():
            return event.char
        if keysym in self._NAV_EDIT_KEYSYMS:
            return {
                "bracketleft": "[",
                "bracketright": "]",
                "asciicircum": "^",
                "comma": ",",
                "space": " ",
            }[keysym]
        return None

    def _begin_cell_edit(self, item: str, column: str) -> None:
        self.focus_row_index = self._tree.index(item)
        self._focus_col = column
        if column == self.COMMAND_COL:
            self._begin_command_edit(item)
        elif column == self.LABEL_COL:
            self._begin_label_edit(item)
        elif column == self.FLOW_COL and self._on_edit_flow_control is not None:
            self._on_edit_flow_control()

    def _begin_label_edit(self, item: str) -> None:
        if self._on_label_commit is None:
            return
        self._destroy_edit_entry()
        bbox = self._tree_bbox(item, column="label")
        if not bbox:
            return
        x, y, w, h = bbox
        values = self._tree.item(item, "values")
        current = values[1] if len(values) > 1 else ""
        self._edit_item = item
        self._edit_column = self.LABEL_COL
        self._hide_focus_ring()
        entry = ttk.Entry(self._tree)
        entry.insert(0, current)
        entry.select_range(0, tk.END)
        entry.place(x=x, y=y, width=max(w, 160), height=h)
        entry.focus_set()
        entry.bind("<Return>", self._label_commit)
        entry.bind("<Escape>", self._label_cancel_edit)
        entry.bind("<FocusOut>", self._label_focus_out)
        self._edit_entry = entry

    def _label_commit(self, _event=None) -> str:
        self._commit_cell_edit()
        return "break"

    def _label_cancel_edit(self, _event=None) -> str:
        self._commit_cell_edit(cancel=True)
        return "break"

    def _label_focus_out(self, _event=None) -> None:
        self._root.after(50, self._label_check_focus_out)

    def _label_check_focus_out(self) -> None:
        if not isinstance(self._edit_entry, ttk.Entry):
            return
        if self._edit_column != self.LABEL_COL:
            return
        if not self._edit_entry.winfo_exists():
            return
        try:
            focus = self._root.focus_get()
        except KeyError:
            return
        if focus == self._edit_entry:
            return
        self._commit_cell_edit()

    def _begin_command_edit(
        self,
        item: str,
        *,
        replace_with: str | None = None,
    ) -> None:
        self._destroy_edit_entry()
        bbox = self._tree_bbox(item, column="command")
        if not bbox:
            return
        x, y, w, h = bbox
        values = self._tree.item(item, "values")
        current = values[2] if len(values) > 2 else ""
        if current == COMMAND_PLACEHOLDER:
            current = ""
        if replace_with is not None:
            current = replace_with
        self._edit_item = item
        self._edit_column = self.COMMAND_COL
        self._hide_focus_ring()
        editor = NavCommandAutocomplete(
            self._tree, on_commit=self._commit_cell_edit
        )
        editor.insert(0, current)
        if replace_with is None:
            editor.select_range(0, tk.END)
        else:
            editor.select_range(tk.END, tk.END)
        # 最低 400px にするが、表の見えている範囲からははみ出さない（右端の「…」が隠れないように）。
        visible = self._tree.winfo_width() - x - 2
        editor.place(x=x, y=y, width=max(w, min(400, visible)))
        editor.focus_set()
        self._edit_entry = editor
        if replace_with:
            editor.entry.after_idle(editor.open_suggestions_if_typing)

    def _commit_cell_edit(
        self,
        _event=None,
        *,
        cancel: bool = False,
    ) -> None:
        if self._committing or not self._edit_entry or not self._edit_item:
            return
        self._committing = True
        try:
            entry = self._edit_entry
            item = self._edit_item
            column = self._edit_column
            if cancel:
                self._destroy_edit_entry()
                self._root.after_idle(self._restore_keyboard_focus)
                return
            if isinstance(entry, NavCommandAutocomplete):
                entry.unbind_focus_out()
            elif isinstance(entry, ttk.Entry):
                entry.unbind("<FocusOut>")
            value = entry.get().strip()
            row_index = self._tree.index(item)
            if column == self.COMMAND_COL:
                if value:
                    result = validate_nav_line(value)
                    if not result.ok:
                        messagebox.showwarning(
                            "警告",
                            result.error_message or NAV_PARSE_WARNING,
                        )
                        if isinstance(entry, NavCommandAutocomplete):
                            entry.bind_focus_out()
                        try:
                            if entry.winfo_exists():
                                entry.focus_set()
                        except tk.TclError as exc:
                            debug_log(
                                "gui.grid_editor.refocus_failed",
                                error=repr(exc),
                            )
                        return
                    record_recent_nav_tokens(result.normalized)
                self._on_command_commit(row_index, value)
            elif column == self.LABEL_COL:
                if self._on_label_commit is not None:
                    self._on_label_commit(row_index, value)
            self._destroy_edit_entry()
            self._root.after_idle(self._restore_keyboard_focus)
        finally:
            self._committing = False

    def _destroy_edit_entry(self) -> None:
        if self._edit_entry:
            self._edit_entry.destroy()
            self._edit_entry = None
        self._edit_item = None
        self._edit_column = None
