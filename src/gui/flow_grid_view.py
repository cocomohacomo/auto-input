"""AutoInputApp の一部: フロー表の表示（列幅・横スクロール・行の色・ツールチップ・誤りのある行への移動）。

AutoInputApp（src/gui/app.py）が継承する。部品（self.tree・self.controller など）は
AutoInputApp が用意する。
"""

from __future__ import annotations

import tkinter as tk

from src.gui.app_host import AppHost
from src.gui.grid_editor import DataGridEditor
from src.gui.tree_column_fit import (
    layout_widths,
    compute_column_widths,
    needs_horizontal_scroll,
    scale_xview_scroll_args,
)
from src.gui.tree_highlight import (
    COMMAND_PLACEHOLDER,
    PLACEHOLDER_TAG,
    INVALID_MARK,
    marked_row_values,
    row_tags_for_index,
)


class FlowGridViewMixin(AppHost):
    """フロー表の表示（列幅・横スクロール・行の色・ツールチップ・誤りのある行への移動）。"""

    def _grid_visible_width(self) -> int:
        return max(self.tree.winfo_width() - 2, 0)

    def _show_grid_horizontal_scroll(self, *, needed: bool) -> None:
        if needed:
            if not self._hscroll.winfo_ismapped():
                self._hscroll.grid(row=1, column=0, sticky=tk.EW)
        else:
            self._hscroll.grid_remove()
            self.tree.xview_moveto(0)

    def _on_grid_xview(self, *args: str) -> None:
        """横スクロールバー操作を列幅に見合う量で Treeview へ渡す。"""
        scaled = scale_xview_scroll_args(args)
        self.tree.xview(*scaled)

    def _on_tree_xscroll(self, first: float | str, last: float | str) -> None:
        if self._hscroll.winfo_ismapped():
            self._hscroll.set(first, last)
        self._on_grid_view_scrolled()

    def _on_tree_yscroll(self, first: float | str, last: float | str) -> None:
        self._vscroll.set(first, last)
        self._on_grid_view_scrolled()

    def _on_grid_view_scrolled(self) -> None:
        """スクロールに合わせて選択枠を追従させる。"""
        if self._resize_sync_after_id is not None:
            return
        if getattr(self, "_grid_scroll_syncing", False):
            return
        if not hasattr(self, "grid_editor"):
            return
        self._grid_scroll_syncing = True
        try:
            self.grid_editor.on_tree_scrolled()
        finally:
            self._grid_scroll_syncing = False

    def _on_grid_shift_wheel(self, event) -> str | None:
        """Shift+ホイールで左ペインを横スクロールする。"""
        if not event.state & 0x0001:
            return None
        if not self._hscroll.winfo_ismapped():
            return None
        step = -1 if int(event.delta) > 0 else 1
        self._on_grid_xview("scroll", str(step), "units")
        return "break"

    def _on_hscroll_wheel(self, event) -> str:
        """横スクロールバー上のホイール。"""
        step = -1 if int(event.delta) > 0 else 1
        self._on_grid_xview("scroll", str(step), "units")
        return "break"

    def _on_grid_column_resize(self, event) -> None:
        region = self.tree.identify_region(event.x, event.y)
        if region != "separator":
            return
        self.controller.set_flow_column_widths(
            self._current_grid_column_widths(),
        )
        self._fill_command_column()
        self._update_grid_hscroll()

    def _current_grid_column_widths(self) -> dict[str, int]:
        """表示中の左ペイン列幅。"""
        return {
            name: max(24, int(self.tree.column(name, "width")))
            for name, _ratio, _anchor in self._GRID_COL_RATIOS
        }

    def _apply_grid_column_widths(self, widths: dict[str, int]) -> None:
        """固定列幅を Treeview へ適用する。"""
        for name, _ratio, anchor in self._GRID_COL_RATIOS:
            width = max(24, int(widths.get(name, 24)))
            self.tree.column(
                name,
                width=width,
                minwidth=24,
                stretch=False,
                anchor=anchor,
            )
        self._update_grid_hscroll()

    def _layout_initial_grid_columns(self) -> None:
        """保存幅または既存比率で左ペイン列を一度だけ決める。"""
        if self._grid_columns_applied:
            return
        visible = self._grid_visible_width()
        if visible <= 2:
            return
        saved = self.controller.state.flow_column_widths
        if saved:
            self._apply_grid_column_widths(saved)
        else:
            computed = compute_column_widths(
                self._GRID_COL_RATIOS,
                visible,
            )
            if computed is None:
                return
            widths = {
                name: width
                for (name, _ratio, _anchor), width in zip(
                    self._GRID_COL_RATIOS,
                    computed,
                )
            }
            self._apply_grid_column_widths(widths)
            self.controller.set_flow_column_widths(widths)
        self._grid_columns_applied = True

    def _fill_command_column(self) -> None:
        """コマンド列に残りの幅をあてる（窓・ペインの大きさに追従する）。

        ほかの列は利用者が決めた幅（保存値）を保ち、入りきらないときだけ表示上で縮める。
        """
        visible = self._grid_visible_width()
        if visible <= 2 or not self._grid_columns_applied:
            return
        preferred = dict(self.controller.state.flow_column_widths) or self._current_grid_column_widths()
        widths = layout_widths(
            {name: preferred.get(name, 80) for name, _r, _a in self._GRID_COL_RATIOS},
            "command",
            visible,
        )
        for name, width in widths.items():
            if int(self.tree.column(name, "width")) != width:
                self.tree.column(name, width=width)

    def _update_grid_hscroll(self) -> None:
        """列幅合計が表示幅を超えたら横スクロールを出す。"""
        visible = self._grid_visible_width()
        if visible <= 2:
            return
        total = sum(
            int(self.tree.column(name, "width"))
            for name, _ratio, _anchor in self._GRID_COL_RATIOS
        )
        needed = needs_horizontal_scroll(total, visible)
        self._show_grid_horizontal_scroll(needed=needed)
        if needed:
            self._hscroll.set(*self.tree.xview())

    def _grid_cell_tooltip(self, item: str, column: str) -> str | None:
        """セルのツールチップ: 誤りのある行はエラー、ほかは列幅に収まらない全文。"""
        row_index = self.tree.index(item)
        error = getattr(self, "_invalid_rows", {}).get(row_index)
        if error and column in (DataGridEditor.COMMAND_COL, "#1"):
            return f"{INVALID_MARK} {error}"
        try:
            index = int(column.lstrip("#")) - 1
            value = str(self.tree.item(item, "values")[index])
        except (ValueError, IndexError):
            return None
        name = self._GRID_COL_RATIOS[index][0]
        width = int(self.tree.column(name, "width"))
        if value and self._grid_font.measure(value) > width - 8:
            return value
        return None

    def _jump_to_first_invalid(self, _event=None) -> None:
        """ステータスバーのクリックで、最初の誤りのある行のコマンドを編集する。"""
        invalid = getattr(self, "_invalid_rows", {})
        if not invalid or self.controller.state.is_inputting:
            return
        row_index = min(invalid)
        items = self.tree.get_children()
        if row_index >= len(items):
            return
        self.tree.see(items[row_index])
        self.grid_editor.focus_row_index = row_index
        self.grid_editor._begin_cell_edit(items[row_index], DataGridEditor.COMMAND_COL)

    def _apply_grid_rows(self, highlight: int | None) -> bool:
        """グリッドを更新する。全削除した場合 True。"""
        rows = self.controller.grid_rows()
        invalid = self._invalid_rows
        rows = [marked_row_values(row, index in invalid) for index, row in enumerate(rows)]
        # まだ何も入力していなければ、最初の行に入力例を出す。
        placeholder = not any(command.strip() for command in self.controller.state.commands)
        if placeholder and rows:
            first = rows[0]
            rows[0] = (first[0], first[1], COMMAND_PLACEHOLDER, *first[3:])

        def tags(row_index: int) -> tuple[str, ...]:
            if placeholder and row_index == 0:
                return (PLACEHOLDER_TAG,)
            return row_tags_for_index(row_index, highlight, invalid)

        shown = [(tuple(row), tags(row_index)) for row_index, row in enumerate(rows)]
        items = self.tree.get_children()
        if len(items) == len(shown):
            # 行数が同じなら、前回と違う行だけ書き換える（全行の作り直しは、フローが多いと重い）。
            # 実行中は文字が変わっても列幅を合わせ直さない（ちらつかせない）。
            previous: list = self._grid_rows_shown
            if len(previous) != len(shown):
                previous = [None] * len(shown)
            values_changed = False
            for item, now, before in zip(items, shown, previous):
                if now == before:
                    continue
                values_changed = values_changed or before is None or now[0] != before[0]
                self.tree.item(item, values=now[0], tags=now[1])
            self._grid_rows_shown = shown
            return values_changed and not self.controller.state.is_inputting
        for item in items:
            self.tree.delete(item)
        for values, row_tags in shown:
            self.tree.insert("", tk.END, values=values, tags=row_tags)
        self._grid_rows_shown = shown
        return True
