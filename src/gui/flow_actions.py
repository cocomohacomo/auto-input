"""AutoInputApp の一部: フローの操作（移動・挿入・削除・ショートカット）と、フロー制御欄・ステータスバーからの操作。

AutoInputApp（src/gui/app.py）が継承する。部品（self.tree・self.controller など）は
AutoInputApp が用意する。
"""

from __future__ import annotations

from tkinter import messagebox

from src.gui.app_host import AppHost
from src.domain.loop_control import is_loop_marker_command
from src.gui.grid_editor import DataGridEditor
from src.controller.status_view import ACTION_EDIT_COMMAND, ACTION_FAILED_ROW, ACTION_FIX_INVALID, ACTION_LOAD_DATA


class FlowActionsMixin(AppHost):
    """フローの操作（移動・挿入・削除・ショートカット）と、フロー制御欄・ステータスバーからの操作。"""

    def _move_flow_up(self) -> None:
        if self.controller.state.is_inputting:
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        if self.controller.move_flow_up(row_index):
            self.grid_editor.focus_row_index = max(0, row_index - 1)

    def _move_flow_down(self) -> None:
        if self.controller.state.is_inputting:
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        if self.controller.move_flow_down(row_index):
            self.grid_editor.focus_row_index = row_index + 1

    def _add_flow(self) -> None:
        if self.controller.state.is_inputting:
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        new_index = self.controller.insert_flow_after(row_index)
        if new_index is not None:
            self.grid_editor.focus_row_index = new_index

    def _insert_data_cell_flow(
        self,
        token: str,
        before: bool,
    ) -> None:
        """データトークンを現在フロー行の前/後に挿入する。"""
        if self.controller.state.is_inputting:
            return
        if not token.strip():
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        new_index = self.controller.insert_flow_command(
            row_index,
            token,
            before=before,
        )
        if new_index is not None:
            self.grid_editor.focus_row_index = new_index

    def _append_data_cell_flow(self, token: str) -> None:
        """データトークンを現在フロー行へ追加する。"""
        if self.controller.state.is_inputting:
            return
        if not token.strip():
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        new_index = self.controller.append_flow_command(row_index, token)
        if new_index is not None:
            self.grid_editor.focus_row_index = new_index

    def _remove_flow(self) -> None:
        if self.controller.state.is_inputting:
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        new_index = self.controller.remove_flow_at(row_index)
        if new_index is not None:
            self.grid_editor.focus_row_index = new_index

    def _edit_flow_control(self) -> None:
        """表のフロー制御列で F2 / ダブルクリック: 下の詳細欄へ移る。"""
        if self.controller.state.is_inputting:
            return
        self._sync_flow_panel()
        self.flow_panel.focus_editor()

    def _sync_flow_panel(self) -> None:
        """詳細欄を、表で選んでいるフローに合わせる。"""
        commands = self.controller.state.commands
        if not commands or not hasattr(self, "grid_editor"):
            return
        row_index = max(0, min(self.grid_editor.focus_row_index, len(commands) - 1))
        control = self.controller.get_flow_control(row_index).normalized()
        command = commands[row_index]
        marker = is_loop_marker_command(command)
        busy = self.controller.state.is_inputting
        self.flow_panel.set_enabled(not busy)
        same_row = self.flow_panel.row_index == row_index
        same_control = self.flow_panel.current_control() == control
        same_marker = self.flow_panel.marker_locked == marker
        if same_row and same_control and same_marker:
            # 同じ内容なら作り直さない（比較値を打っている途中のカーソルを動かさない）。
            # コマンドをマーカー⇔通常に変えたときはロック状態が変わるので再読込する。
            self.flow_panel.set_target_count(len(commands))
            return
        self.flow_panel.load(
            row_index,
            self.controller.get_flow_control(row_index),
            flow_count=len(commands),
            command=command,
        )

    def _on_status_action(self, action: str) -> None:
        """ステータスバーのクリック: 開始できない原因の場所へ。"""
        if self.controller.state.is_inputting:
            return
        if action == ACTION_FIX_INVALID:
            self._jump_to_first_invalid()
        elif action == ACTION_LOAD_DATA:
            self.data_panel._browse()
        elif action == ACTION_FAILED_ROW:
            self.controller.go_to_first_failed_row()
        elif action == ACTION_EDIT_COMMAND:
            items = self.tree.get_children()
            if items:
                self.grid_editor.focus_row_index = 0
                self.grid_editor._begin_cell_edit(items[0], DataGridEditor.COMMAND_COL)

    def _shortcut(self, action) -> str | None:
        """画面全体のショートカット。セル編集中・実行中は入力欄に任せる。"""
        if self.controller.state.is_inputting or self.grid_editor.is_editing:
            return None
        action()
        return "break"

    def _on_grid_delete_key(self, _event=None) -> str | None:
        """Delete でフローを削除する。中身がある行は確認してから。"""
        if self.controller.state.is_inputting or self.grid_editor.is_editing:
            return None
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        commands = self.controller.state.commands
        command = commands[row_index] if 0 <= row_index < len(commands) else ""
        if command.strip() and not messagebox.askyesno(
            "フロー削除",
            f"フロー{row_index + 1} を削除しますか？\n{command}",
            parent=self.root,
        ):
            return "break"
        self._remove_flow()
        return "break"
