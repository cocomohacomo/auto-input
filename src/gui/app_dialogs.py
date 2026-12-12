"""AutoInputApp の一部: 画像登録・設定・シナリオの取り込み/書き出しを開く。

AutoInputApp（src/gui/app.py）が継承する。部品（self.tree・self.controller など）は
AutoInputApp が用意する。
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from src.gui.app_host import AppHost
from src.infra import fs_safe
from src.infra.setting_store import atomic_write_text
from src.gui.image_template_manager import ImageTemplateManager
from src.gui.settings_dialog import SettingsDialog, SettingsForm


class AppDialogsMixin(AppHost):
    """画像登録・設定・シナリオの取り込み/書き出しを開く。"""

    def _open_image_templates(self) -> None:
        if self.controller.state.is_inputting:
            return
        if ImageTemplateManager.focus_existing():
            return

        def on_change(templates, common_confidence) -> None:
            self.controller.set_image_templates(templates)
            self.controller.set_image_default_confidence(common_confidence)

        def on_closed() -> None:
            self._image_manager = None

        self._image_manager = ImageTemplateManager(
            self.root,
            templates=list(self.controller.state.image_templates),
            image_default_confidence=(
                self.controller.state.image_default_confidence
            ),
            on_change=on_change,
            on_closed=on_closed,
        )

    def _import_scenario(self, parent: tk.Misc) -> SettingsForm | None:
        """シナリオ JSON を読み込む。成功時は設定欄用の値を返す。"""
        if self.controller.state.is_inputting:
            return None
        path = filedialog.askopenfilename(
            parent=parent,
            title="シナリオのインポート",
            filetypes=[("JSON", "*.json"), ("すべて", "*.*")],
        )
        if not path:
            return None
        return self._open_scenario_path(path, parent)

    def _open_scenario_path(self, path: str, parent: tk.Misc) -> SettingsForm | None:
        """シナリオファイルを開く（メニュー・最近使ったシナリオ・設定画面から）。"""
        if self.controller.state.is_inputting:
            return None
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except OSError as exc:
            messagebox.showerror(
                "シナリオのインポート",
                f"ファイルを読み取れません。{fs_safe.access_error_reason(exc) or ''} ({exc})",
                parent=parent,
            )
            # 消えたときだけ一覧から外す（アクセス権が無いだけなら残す。確認で例外にしない）。
            if not fs_safe.exists(path) and isinstance(exc, FileNotFoundError):
                self.controller.forget_scenario(path)
            return None
        if not self._confirm_launch_commands(text, path, parent):
            return None
        error = self.controller.import_scenario_text(text, source_path=path)
        if error:
            messagebox.showerror(
                "シナリオのインポート",
                error,
                parent=parent,
            )
            return None
        if self._image_manager is not None:
            self._image_manager.abandon()
            self._image_manager = None
        self._apply_imported_view()
        self.controller.remember_scenario(path)
        messagebox.showinfo(
            "シナリオのインポート",
            f"シナリオを読み込みました。\n{path}",
            parent=parent,
        )
        return self._settings_form()

    def _confirm_launch_commands(self, text: str, path: str, parent: tk.Misc) -> bool:
        """アプリの起動・ウィンドウ切り替えを含むシナリオは、読み込む前に確認する。

        一度読み込んだシナリオ（最近使ったシナリオにあるもの）は、毎回は聞かない。
        """
        if path in self.controller.state.recent_scenarios:
            return True
        from src.domain.scenario_review import launch_confirmation_text

        found = self.controller.scenario_launch_commands(text)
        if not found:
            return True
        return bool(
            messagebox.askyesno(
                "シナリオのインポート", launch_confirmation_text(found), icon=messagebox.WARNING, parent=parent
            )
        )

    def _ask_run_confirm(self, message: str) -> bool:
        """[Confirm]: 実行を止めて人に確かめる。OK で続け、キャンセルで終了する。"""
        root = self.root
        keep_topmost = bool(self.controller.state.always_on_top)
        try:
            root.attributes("-topmost", True)
            root.lift()
            root.focus_force()
            return bool(
                messagebox.askokcancel(
                    "実行の確認",
                    f"{message}\n\nOK で続けます。キャンセルで実行を終了します。",
                    icon=messagebox.QUESTION,
                    parent=root,
                )
            )
        finally:
            root.attributes("-topmost", keep_topmost)

    def _apply_imported_view(self) -> None:
        """インポート後の最前面と列幅を画面へ反映する。"""
        state = self.controller.state
        self.topmost_var.set(state.always_on_top)
        self.root.attributes("-topmost", state.always_on_top)
        if state.flow_column_widths:
            self._apply_grid_column_widths(state.flow_column_widths)

    def _export_scenario(self, parent: tk.Misc, scenario_name: str) -> None:
        """表示中のシナリオ名をファイル名にして JSON を書き出す。"""
        if self.controller.state.is_inputting:
            return
        path = filedialog.asksaveasfilename(
            parent=parent,
            title="シナリオのエクスポート",
            initialfile=f"{scenario_name}.json",
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
            confirmoverwrite=True,
        )
        if not path:
            return
        error = self.controller.set_scenario_name(scenario_name)
        if error:
            messagebox.showwarning("シナリオ名", error, parent=parent)
            return
        text, export_error = self.controller.export_scenario_text()
        if export_error or text is None:
            messagebox.showerror(
                "シナリオのエクスポート",
                export_error or "シナリオを書き出せません。",
                parent=parent,
            )
            return
        try:
            atomic_write_text(Path(path), text)
        except OSError as exc:
            messagebox.showerror(
                "シナリオのエクスポート",
                f"ファイルを保存できません。{fs_safe.access_error_reason(exc) or ''} ({exc})",
                parent=parent,
            )
            return
        self.controller.remember_scenario(path)

    def _settings_form(self) -> SettingsForm:
        """現在の状態から設定ウィンドウの表示値を作る。"""
        state = self.controller.state
        return SettingsForm(
            stop_hotkey=state.stop_hotkey,
            pause_hotkey=state.pause_hotkey,
            ime_off_on_start=state.ime_off_on_start,
            restore_clipboard=state.restore_clipboard,
            error_screenshot=state.error_screenshot,
            output_folder=state.output_folder,
            trigger_command=state.trigger_command,
            command_interval_ms=state.command_interval_ms,
            max_skip_count=state.max_skip_count,
            clear_clipboard_per_flow=state.clear_clipboard_per_flow,
            image_match_full_desktop=state.image_match_full_desktop,
            scenario_name=state.scenario_name,
            log_level=state.log_level,
            on_empty_data=state.on_empty_data,
            stop_on_user_input=state.stop_on_user_input,
            notify_on_finish=state.notify_on_finish,
            hardware_key_step_delay_ms=state.hardware_key_step_delay_ms,
            flow_interval_ms=state.flow_interval_ms,
        )

    def _open_settings(self) -> None:
        if self.controller.state.is_inputting:
            return
        SettingsDialog(
            self.root,
            form=self._settings_form(),
            on_apply=self.controller.apply_settings,
            on_import=self._import_scenario,
            on_export=self._export_scenario,
        )
