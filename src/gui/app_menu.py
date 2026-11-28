"""AutoInputApp の一部: メニューバー（シナリオ・実行・記録）と、フロー表の右クリックメニュー。

ツールバーの幅を増やさないよう、使う頻度が低めの操作はメニューにまとめる。
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox

MAX_RECENT_LABEL = 60


def _short_path(path: str) -> str:
    """メニューに出すパス（長ければ先頭を省く）。"""
    return path if len(path) <= MAX_RECENT_LABEL else "…" + path[-(MAX_RECENT_LABEL - 1) :]


class AppMenuMixin:
    """メニューバーと右クリックメニュー。"""

    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)
        self.root.configure(menu=menubar)
        self._menubar = menubar

        scenario = tk.Menu(menubar, tearoff=False, postcommand=self._fill_recent_menu)
        scenario.add_command(label="開く…", accelerator="Ctrl+O", command=self._menu_open_scenario)
        scenario.add_command(label="名前を付けて保存…", accelerator="Ctrl+Shift+S", command=self._menu_save_scenario)
        scenario.add_separator()
        self._recent_menu = tk.Menu(scenario, tearoff=False)
        scenario.add_cascade(label="最近使ったシナリオ", menu=self._recent_menu)
        menubar.add_cascade(label="シナリオ", menu=scenario)
        self._scenario_menu = scenario

        run = tk.Menu(menubar, tearoff=False)
        self.batch_var = tk.BooleanVar(self.root, value=False)
        self.step_var = tk.BooleanVar(self.root, value=False)
        self.dry_run_var = tk.BooleanVar(self.root, value=False)
        run.add_checkbutton(
            label="連続実行（最後の行まで続ける）",
            variable=self.batch_var,
            command=lambda: self.controller.set_run_options(batch_mode=self.batch_var.get(), batch_end_row=None),
        )
        run.add_checkbutton(
            label="ステップ実行（1 フローごとに一時停止）",
            variable=self.step_var,
            command=lambda: self.controller.set_run_options(step_mode=self.step_var.get()),
        )
        run.add_checkbutton(
            label="送らずに試す（入力・クリックをしない）",
            variable=self.dry_run_var,
            command=lambda: self.controller.set_run_options(dry_run=self.dry_run_var.get()),
        )
        run.add_separator()
        run.add_command(label="選んだフローから実行（次の開始だけ）", command=self._menu_run_from_flow)
        run.add_command(label="失敗した行へ移動", command=self._menu_go_failed_row)
        run.add_separator()
        run.add_command(label="一時停止 / 再開", command=self.controller._on_pause_hotkey)
        run.add_command(label="停止", command=self.controller._on_stop_hotkey)
        menubar.add_cascade(label="実行", menu=run)
        self._run_menu = run

        record = tk.Menu(menubar, tearoff=False)
        record.add_command(label="記録を始める", command=self._menu_start_recording)
        record.add_command(label="記録を終える", command=self._menu_stop_recording)
        menubar.add_cascade(label="記録", menu=record)
        self._record_menu = record

        self.root.bind("<Control-o>", lambda _e: self._shortcut(self._menu_open_scenario))
        self.root.bind("<Control-O>", lambda _e: self._shortcut(self._menu_open_scenario))
        self.root.bind("<Control-S>", lambda _e: self._shortcut(self._menu_save_scenario))

        self._grid_menu = tk.Menu(self.root, tearoff=False)
        self._grid_menu.add_command(label="このフローから実行（次の開始だけ）", command=self._menu_run_from_flow)
        self._grid_menu.add_separator()
        self._grid_menu.add_command(label="下にフローを挿入", command=self._add_flow)
        self._grid_menu.add_command(label="フローを削除", command=self._remove_flow)
        self.tree.bind("<Button-3>", self._on_grid_right_click, add="+")

    def _sync_menu(self) -> None:
        """実行中は編集系の項目を使えなくし、チェックを状態に合わせる。"""
        state = self.controller.state
        busy = state.is_inputting
        recording = state.is_recording
        self.batch_var.set(state.batch_mode)
        self.step_var.set(state.step_mode)
        self.dry_run_var.set(state.dry_run)
        normal, disabled = tk.NORMAL, tk.DISABLED
        for index in (0, 1):
            self._scenario_menu.entryconfigure(index, state=disabled if busy or recording else normal)
        for index in (0, 1, 2, 4, 5):
            self._run_menu.entryconfigure(index, state=disabled if busy else normal)
        for index in (7, 8):
            self._run_menu.entryconfigure(index, state=normal if busy else disabled)
        self._record_menu.entryconfigure(0, state=disabled if busy or recording else normal)
        self._record_menu.entryconfigure(1, state=normal if recording else disabled)

    def _fill_recent_menu(self) -> None:
        menu = self._recent_menu
        menu.delete(0, tk.END)
        paths = list(self.controller.state.recent_scenarios)
        if not paths:
            menu.add_command(label="（まだありません）", state=tk.DISABLED)
            return
        for path in paths:
            menu.add_command(
                label=_short_path(path),
                command=lambda p=path: self._open_scenario_path(p, self.root),
            )

    def _menu_open_scenario(self) -> None:
        if not self.controller.state.is_inputting:
            self._import_scenario(self.root)

    def _menu_save_scenario(self) -> None:
        if not self.controller.state.is_inputting:
            self._export_scenario(self.root, self.controller.state.scenario_name)

    def _menu_run_from_flow(self) -> None:
        self.grid_editor._ensure_focus()
        self.controller.run_from_flow(self.grid_editor.focus_row_index)

    def _menu_go_failed_row(self) -> None:
        if not self.controller.go_to_first_failed_row():
            messagebox.showinfo("失敗した行", "失敗した行はありません。", parent=self.root)

    def _menu_start_recording(self) -> None:
        error = self.controller.start_recording()
        if error:
            messagebox.showwarning("記録", error, parent=self.root)

    def _menu_stop_recording(self) -> None:
        row = self.controller.stop_recording()
        if row is not None:
            self.grid_editor.focus_row_index = row
            self.grid_editor._ensure_focus()

    def _on_grid_right_click(self, event: tk.Event) -> str | None:
        if self.controller.state.is_inputting:
            return None
        item = self.tree.identify_row(event.y)
        if not item:
            return None
        self.grid_editor.focus_row_index = self.tree.index(item)
        self.grid_editor._ensure_focus()
        try:
            self._grid_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._grid_menu.grab_release()
        return "break"


def scenario_exists(path: str) -> bool:
    return Path(path).is_file()
