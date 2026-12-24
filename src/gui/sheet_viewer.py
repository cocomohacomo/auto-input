"""tksheet による読み取り専用 Excel ビュー。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from src.domain.cell_value import column_letter as get_column_letter
from tksheet import Sheet

from src.domain.models import SheetGrid
from src.domain.nav_parse import format_data_cell_token
from src.infra.debug_log import debug_log

MENU_APPEND_CURRENT = "現在フロー行に追加"
MENU_INSERT_BEFORE = "現在フロー行の前に挿入"
MENU_INSERT_AFTER = "現在フロー行の後に挿入"

_VIEW_BINDINGS = (
    "single_select",
    "rc_select",
    "column_width_resize",
    "double_click_column_resize",
    "arrowkeys",
    "copy",
    "find",
)
_MULTI_SELECT_BINDINGS = (
    "toggle_select",
    "drag_select",
    "column_select",
    "row_select",
    "ctrl_select",
)
# toggle_select の disable は single_select も落とすため対象外。
_DISABLE_SELECT_BINDINGS = (
    "drag_select",
    "column_select",
    "row_select",
    "ctrl_select",
)
_EDIT_BINDINGS = (
    "edit_cell",
    "edit_header",
    "edit_index",
    "paste",
    "cut",
    "delete",
    "undo",
    "redo",
)


def build_sheet_cell_token(sheet_name: str, address: str) -> str:
    """選択セルから [Data:シート名,A1] を作る。"""
    return format_data_cell_token(sheet_name, address)


class SheetViewer(tk.Frame):
    """行番号・列記号付きのシート表示。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        on_select: Callable[[str], None] | None = None,
        on_insert_flow: Callable[[str, bool], None] | None = None,
        on_append_flow: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_select = on_select
        self._on_insert_flow = on_insert_flow
        self._on_append_flow = on_append_flow
        self._grid_key = ""
        self._sheet_name = ""
        self._menu_enabled = True
        self._collapsing = False
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.sheet = Sheet(
            self,
            show_row_index=True,
            show_header=True,
            default_header="letters",
            default_row_index="numbers",
            data=[[""]],
            theme="light blue",
            default_column_width=80,
            default_row_index_width=48,
        )
        self.sheet.enable_bindings(*_VIEW_BINDINGS)
        self.sheet.disable_bindings(*_EDIT_BINDINGS)
        self.sheet.disable_bindings(*_DISABLE_SELECT_BINDINGS)
        self.sheet.enable_bindings("single_select", "rc_select")
        self._menu = self._build_context_menu()
        self._bind_select_events()
        self.sheet.grid(row=0, column=0, sticky=tk.NSEW)

    def _build_context_menu(self) -> tk.Menu:
        """セル右クリック用メニューを作る。"""
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(
            label=MENU_APPEND_CURRENT,
            command=self._request_append,
        )
        menu.add_command(
            label=MENU_INSERT_BEFORE,
            command=lambda: self._request_insert(before=True),
        )
        menu.add_command(
            label=MENU_INSERT_AFTER,
            command=lambda: self._request_insert(before=False),
        )
        return menu

    def context_menu_labels(self) -> tuple[str, ...]:
        """右クリックメニューの表示名。"""
        last = self._menu.index(tk.END)
        if last is None:
            return ()
        return tuple(
            str(self._menu.entrycget(index, "label"))
            for index in range(int(last) + 1)
        )

    def set_menu_enabled(self, enabled: bool) -> None:
        """右クリック挿入の有効/無効。"""
        self._menu_enabled = enabled
        state = tk.NORMAL if enabled else tk.DISABLED
        last = self._menu.index(tk.END)
        if last is None:
            return
        for index in range(int(last) + 1):
            self._menu.entryconfig(index, state=state)

    def _bind_select_events(self) -> None:
        """選択イベントを登録する。API 差は握りつぶす。"""
        try:
            self.sheet.bind("<<SheetSelect>>", self._on_select_event)
        except (tk.TclError, AttributeError, TypeError) as exc:
            debug_log(
                "gui.sheet_viewer.select_binding_failed",
                error=repr(exc),
            )
        try:
            self.sheet.extra_bindings(
                "all_select_events",
                self._on_select_event,
            )
        except (AttributeError, TypeError, ValueError, KeyError):
            try:
                self.sheet.extra_bindings(
                    [
                        ("cell_select", self._on_select_event),
                        ("shift_cell_select", self._on_select_event),
                    ]
                )
            except (AttributeError, TypeError, ValueError, KeyError) as exc:
                debug_log(
                    "gui.sheet_viewer.extra_bindings_failed",
                    error=repr(exc),
                )
        try:
            self.sheet.bind("<3>", self._on_right_click)
        except (tk.TclError, AttributeError, TypeError) as exc:
            debug_log(
                "gui.sheet_viewer.right_click_binding_failed",
                error=repr(exc),
            )

    def clear(self) -> None:
        """空表にする。"""
        self._grid_key = ""
        self._sheet_name = ""
        self.sheet.set_sheet_data([[""]])
        self.sheet.headers(["A"])
        self.sheet.row_index(["1"])

    def show_grid(self, grid: SheetGrid | None) -> None:
        """グリッドを表示する。同一寸法でも中身が違えば再描画する。"""
        if grid is None:
            self.clear()
            return
        values = grid.values or [[""]]
        sample = repr(values[0])
        if len(values) > 1:
            sample += repr(values[-1])
        key = (
            f"{grid.name}:{grid.row_count}x{grid.column_count}:"
            f"{len(values)}:{sample}"
        )
        if key == self._grid_key:
            return
        self._grid_key = key
        self._sheet_name = grid.name
        self.sheet.set_sheet_data(values)
        cols = max(1, grid.column_count)
        rows = max(1, grid.row_count)
        self.sheet.headers(
            [get_column_letter(index) for index in range(1, cols + 1)],
        )
        self.sheet.row_index(
            [str(index) for index in range(1, rows + 1)],
        )

    def selected_address(self) -> str:
        """選択セルの A1 番地。未選択は空文字。"""
        selected = self.sheet.get_currently_selected()
        if not selected:
            return ""
        row = getattr(selected, "row", None)
        column = getattr(selected, "column", None)
        if row is None or column is None:
            return ""
        return f"{get_column_letter(int(column) + 1)}{int(row) + 1}"

    def selected_data_token(self) -> str:
        """選択セルの [Data:シート,A1]。未選択は空。"""
        return build_sheet_cell_token(
            self._sheet_name,
            self.selected_address(),
        )

    def select_only_cell(self, row: int, column: int) -> None:
        """既存選択を消して指定セルだけ選ぶ。"""
        if self._collapsing:
            return
        self._collapsing = True
        try:
            self.sheet.deselect("all", redraw=False)
            self.sheet.select_cell(
                int(row),
                int(column),
                redraw=True,
                run_binding_func=False,
            )
            try:
                self.sheet.set_currently_selected(int(row), int(column))
            except (AttributeError, TypeError, ValueError) as exc:
                debug_log(
                    "gui.sheet_viewer.current_selection_failed",
                    error=repr(exc),
                )
        except (AttributeError, TypeError, tk.TclError, ValueError) as exc:
            debug_log(
                "gui.sheet_viewer.select_only_cell_failed",
                error=repr(exc),
            )
        finally:
            self._collapsing = False

    def _selected_cell_count(self) -> int:
        try:
            cells = self.sheet.get_selected_cells()
        except (AttributeError, TypeError):
            return 0
        if not cells:
            return 0
        return len(cells)

    def _on_select_event(self, _event: object = None) -> None:
        if self._collapsing:
            return
        selected = self.sheet.get_currently_selected()
        row = getattr(selected, "row", None) if selected else None
        column = getattr(selected, "column", None) if selected else None
        if (
            row is not None
            and column is not None
            and self._selected_cell_count() > 1
        ):
            self.select_only_cell(int(row), int(column))
        self._emit_select()

    def _emit_select(self, _event: object = None) -> None:
        if self._on_select is None:
            return
        self._on_select(self.selected_address())

    def _can_show_insert_menu(self) -> bool:
        if not self._menu_enabled:
            return False
        if self._on_insert_flow is None and self._on_append_flow is None:
            return False
        return bool(self.selected_data_token())

    def _on_right_click(self, event: tk.Event | None = None) -> None:
        if event is None or not hasattr(event, "x"):
            return
        try:
            region = self.sheet.identify_region(event)
        except tk.TclError as exc:
            debug_log(
                "gui.sheet_viewer.identify_region_failed",
                error=repr(exc),
            )
            return
        except (AttributeError, TypeError):
            return
        if region != "table":
            return
        try:
            row = self.sheet.identify_row(event, allow_end=False)
            column = self.sheet.identify_column(event, allow_end=False)
        except tk.TclError as exc:
            debug_log(
                "gui.sheet_viewer.identify_cell_failed",
                error=repr(exc),
            )
            return
        except (AttributeError, TypeError):
            return
        if row is None or column is None:
            return
        self.select_only_cell(int(row), int(column))
        self._emit_select()
        if not self._can_show_insert_menu():
            return
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                self._menu.grab_release()
            except tk.TclError as exc:
                debug_log(
                    "gui.sheet_viewer.menu_release_failed",
                    error=repr(exc),
                )

    def _request_insert(self, *, before: bool) -> None:
        if not self._can_show_insert_menu():
            return
        token = self.selected_data_token()
        if not token or self._on_insert_flow is None:
            return
        self._on_insert_flow(token, before)

    def _request_append(self) -> None:
        if not self._can_show_insert_menu():
            return
        token = self.selected_data_token()
        if not token or self._on_append_flow is None:
            return
        self._on_append_flow(token)
