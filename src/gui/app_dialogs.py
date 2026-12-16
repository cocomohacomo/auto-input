"""AutoInputApp の一部: 画像登録・設定・シナリオの取り込み/書き出しを開く。

AutoInputApp（src/gui/app.py）が継承する。部品（self.tree・self.controller など）は
AutoInputApp が用意する。
"""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from src.gui.app_host import AppHost
from src.infra import fs_safe
from src.infra.setting_store import atomic_write_text
from src.messages import SCENARIO_EXPORTED, SCENARIO_EXPORTING, SCENARIO_EXPORT_WRITE_FAILED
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

    def _ask_run_confirm(self, message: str, cancelled: threading.Event) -> bool:
        """[Confirm]: 停止要求で閉じられるモーダル確認画面。"""
        root = self.root
        keep_topmost = bool(self.controller.state.always_on_top)
        dialog = tk.Toplevel(root)
        result = {"ok": False}
        poll_id: str | None = None

        def close(answer: bool = False) -> None:
            result["ok"] = answer
            try:
                if dialog.winfo_exists():
                    dialog.destroy()
            except tk.TclError:
                pass

        def poll_cancel() -> None:
            nonlocal poll_id
            if cancelled.is_set():
                close(False)
                return
            try:
                if dialog.winfo_exists():
                    poll_id = root.after(50, poll_cancel)
            except tk.TclError:
                return

        try:
            root.attributes("-topmost", True)
            root.lift()
            root.focus_force()
            dialog.title("実行の確認")
            dialog.transient(root)
            dialog.resizable(False, False)
            dialog.protocol("WM_DELETE_WINDOW", lambda: close(False))
            dialog.bind("<Escape>", lambda _event: close(False))
            dialog.bind("<Return>", lambda _event: close(True))
            body = ttk.Frame(dialog, padding=16)
            body.pack(fill=tk.BOTH, expand=True)
            ttk.Label(
                body,
                text=f"{message}\n\nOK で続けます。キャンセルで実行を終了します。",
                justify=tk.LEFT,
                wraplength=460,
            ).pack(fill=tk.X)
            buttons = ttk.Frame(body)
            buttons.pack(fill=tk.X, pady=(16, 0))
            ttk.Button(buttons, text="キャンセル", command=lambda: close(False)).pack(side=tk.RIGHT)
            ttk.Button(buttons, text="OK", command=lambda: close(True)).pack(side=tk.RIGHT, padx=(0, 8))
            dialog.grab_set()
            dialog.update_idletasks()
            dialog.lift()
            dialog.focus_force()
            poll_id = root.after(50, poll_cancel)
            root.wait_window(dialog)
            return result["ok"] and not cancelled.is_set()
        finally:
            if poll_id is not None:
                try:
                    root.after_cancel(poll_id)
                except tk.TclError:
                    pass
            try:
                root.attributes("-topmost", keep_topmost)
            except tk.TclError:
                pass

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
        self._write_export_in_background(parent, Path(path), text)

    def _write_export_in_background(self, parent: tk.Misc, target: Path, text: str) -> None:
        """書き出し先への書き込みを裏で行い、終わったら画面スレッドで結果を出す。

        共有フォルダなどでは書き込みに数秒かかることがあり、画面スレッドで書くとその間固まる。
        """
        self.controller.state.status_message = f"{SCENARIO_EXPORTING}: {target.name}"
        self.controller.notify_change()

        def finish(error: OSError | None) -> None:
            if not self._ui_alive():
                return
            owner = parent if _exists(parent) else self.root
            if error is not None:
                self.controller.state.status_message = ""
                self.controller.notify_change()
                messagebox.showerror(
                    "シナリオのエクスポート",
                    f"{SCENARIO_EXPORT_WRITE_FAILED}{fs_safe.access_error_reason(error) or ''} ({error})",
                    parent=owner,
                )
                return
            self.controller.state.status_message = f"{SCENARIO_EXPORTED}: {target.name}"
            self.controller.remember_scenario(str(target))

        def work() -> None:
            error: OSError | None = None
            try:
                atomic_write_text(target, text)
            except OSError as exc:
                error = exc
            self._call_on_main(lambda: finish(error), important=True)

        threading.Thread(target=work, name="scenario-export", daemon=True).start()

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


def _exists(widget: tk.Misc) -> bool:
    """ウィジェットがまだ在るか（閉じた設定画面を親にしない）。"""
    try:
        return bool(widget.winfo_exists())
    except tk.TclError:
        return False
