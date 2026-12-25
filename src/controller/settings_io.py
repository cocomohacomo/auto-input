"""AppController の一部: 設定の読込・保存、シナリオの取り込み・書き出し、設定画面の反映。

AppController（src/app_controller.py）が継承する。状態は AppController.__init__ が用意する
（self.state・self._engine など）。docs/CODE_REVIEW.md R-31。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from src.controller.host import ControllerHost
from src.controller import nav_lists
from src.domain.nav_parse import notify_image_labels_changed
from src.domain.flow_control import normalize_max_skip_count
from src.domain.scope import invalid_command_orders
from src.domain.trigger_parse import DEFAULT_HOTKEY, hotkey_error
from src.infra import fs_safe, setting_store
from src.infra.setting_schema import OPTION_FIELDS

if TYPE_CHECKING:
    from src.infra.setting_schema import SettingFile
from src.messages import (
    CONFIG_SAVE_ERROR,
    SCENARIO_EXPORT_BLOCKED_RUNNING,
    SCENARIO_IMPORTED,
    SCENARIO_IMPORT_BLOCKED_RUNNING,
    SCENARIO_NOT_A_SCENARIO_FILE,
    SCENARIO_RENAME_BLOCKED_RUNNING,
    SETTINGS_BLOCKED_RUNNING,
    invalid_commands_loaded_message,
)


class SettingsMixin(ControllerHost):
    """設定の読込・保存、シナリオの取り込み・書き出し、設定画面の反映。"""

    def _load_settings(self) -> None:
        settings = setting_store.load_settings()
        self.state.commands = list(settings.commands) or [""]
        self.state.flow_labels = list(settings.flow_labels)
        self.state.flow_controls = list(settings.flow_controls)
        self.state.migration_fields = list(settings.migration_fields)
        self.state.image_templates = list(settings.image_templates)
        notify_image_labels_changed()
        self.state.image_default_confidence = max(
            0.1,
            min(1.0, float(settings.image_default_confidence)),
        )
        self.state.data_folder = settings.data_folder
        self.state.excel_path = settings.data_file
        self.state.trigger_command = settings.trigger_command or DEFAULT_HOTKEY
        self.state.command_interval_ms = settings.command_interval_ms
        self.state.flow_interval_ms = settings.flow_interval_ms
        self.state.max_skip_count = settings.max_skip_count
        self.state.clear_clipboard_per_flow = settings.clear_clipboard_per_flow
        self.state.always_on_top = settings.always_on_top
        self.state.image_match_full_desktop = settings.image_match_full_desktop
        self.state.data_view_mode = settings.data_view_mode
        self.state.flow_column_widths = dict(
            settings.flow_column_widths
        )
        self.state.scenario_name = settings.scenario_name
        self.state.log_level = settings.log_level
        self.state.on_empty_data = settings.on_empty_data
        self.state.stop_on_user_input = settings.stop_on_user_input
        self.state.notify_on_finish = settings.notify_on_finish
        for name in OPTION_FIELDS:
            value = getattr(settings, name)
            setattr(self.state, name, list(value) if isinstance(value, list) else value)
        self.state.hardware_key_step_delay_ms = (
            settings.hardware_key_step_delay_ms
        )
        from src.infra.app_log import configure

        configure(settings.log_level)
        nav_lists.ensure_flow_controls(
            self.state.flow_controls,
            len(self.state.commands),
        )
        nav_lists.ensure_length(self.state.flow_labels, len(self.state.commands), "")
        notices: list[str] = []
        warning = setting_store.consume_load_warning()
        if warning:
            notices.append(warning)
        for notice in getattr(settings, "load_notices", []) or []:
            if notice and notice not in notices:
                notices.append(notice)
        invalid_orders = invalid_command_orders(self.state.commands)
        if invalid_orders:
            notices.append(invalid_commands_loaded_message(invalid_orders))
        if notices:
            self.pending_error = "\n\n".join(notices)

    def try_save(self, *, force: bool = False, background: bool = False) -> str | None:
        """設定を保存する。成功時 None、失敗時メッセージ。

        実行中は既定で保存しない。終了時は force=True で永続化する。
        background=True（編集のたびの自動保存）は、画面から使うとき裏スレッドで書き、
        書き終わりを待たない。裏での失敗は _on_background_save_error で知らせる。
        """
        if self.state.is_inputting and not force:
            return None
        try:
            changes = {name: getattr(self.state, name) for name in setting_store.STATE_FIELDS}
            setting_store.save_settings(
                self.state.data_folder,
                self.state.trigger_command,
                self.state.command_interval_ms,
                self.state.commands,
                data_file=self.state.excel_path,
                recent_nav_tokens=setting_store.get_recent_nav_tokens(),
                options={name: getattr(self.state, name) for name in OPTION_FIELDS},
                background=background,
                **changes,
            )
            return None
        except OSError as exc:
            return _save_error_message(exc)

    def set_always_on_top(self, enabled: bool) -> None:
        """最前面固定の ON/OFF。"""
        if self.state.is_inputting:
            return
        self.state.always_on_top = enabled
        self._autosave()

    def set_flow_column_widths(self, widths: dict[str, int]) -> None:
        """左ペインの列幅を保存する。"""
        if self.state.is_inputting:
            return
        normalized = setting_store.normalize_flow_column_widths(widths)
        if not normalized:
            return
        if normalized == self.state.flow_column_widths:
            return
        self.state.flow_column_widths = normalized
        self._autosave()

    def set_scenario_name(self, name: str) -> str | None:
        """シナリオ名を更新する。不正ならメッセージ。"""
        if self.state.is_inputting:
            return SCENARIO_RENAME_BLOCKED_RUNNING
        error = setting_store.scenario_name_error(name)
        if error:
            return error
        self.state.scenario_name = name.strip()
        self._autosave()
        self.notify_change()
        return None

    def scenario_launch_commands(self, text: str) -> list[tuple[int, str]]:
        """読み込む前の確認用: シナリオ内の [Run] / [Window]。形式が不正なら空（読み込みで誤りを出す）。"""
        from src.domain.scenario_review import launch_commands

        settings, error = setting_store.validate_scenario_text(text)
        if error or settings is None:
            return []
        return launch_commands(settings.commands)

    def inspect_scenario_text(
        self, text: str
    ) -> tuple[SettingFile | None, str | None, list[tuple[int, str]]]:
        """読み込む前の検証: (設定, エラー, [Run]・[Window] の一覧)。

        画面の状態には触らないので、裏スレッドから呼べる。
        """
        from src.domain.scenario_review import launch_commands

        settings, error = setting_store.validate_scenario_text(text)
        if error or settings is None:
            return None, error or SCENARIO_NOT_A_SCENARIO_FILE, []
        return settings, None, launch_commands(settings.commands)

    def import_scenario_text(
        self,
        text: str,
        *,
        source_path: str | None = None,
        validated: SettingFile | None = None,
        on_data_ready: Callable[[str | None], None] | None = None,
    ) -> str | None:
        """検証後に config.json を上書きし、画面状態へ反映する。

        validated: 裏スレッドで検証済みの設定（あれば検証を省く）。
        on_data_ready: シナリオのデータファイルを読み終えたら（無ければすぐ）呼ぶ。
        引数はデータファイルの読み込みエラー（無ければ None）。画面があるときデータファイルは裏で読む。
        """
        if self.state.is_inputting:
            return SCENARIO_IMPORT_BLOCKED_RUNNING
        if validated is not None:
            settings: SettingFile | None = validated
            error: str | None = None
        else:
            settings, error = setting_store.validate_scenario_text(text)
        if error or settings is None:
            return error or SCENARIO_NOT_A_SCENARIO_FILE
        if source_path and settings.data_file.strip():
            from pathlib import Path

            from src.infra.setting_schema import resolve_data_file_for_scenario

            settings.data_file = resolve_data_file_for_scenario(
                settings.data_file,
                Path(source_path).parent,
            )
            settings.data_folder = str(Path(settings.data_file).parent) if settings.data_file else settings.data_folder
        # 最近使ったシナリオの一覧と停止・一時停止キーはアプリの持ち物なので、読み込んだファイルの値で消さない。
        settings.recent_scenarios = list(self.state.recent_scenarios)
        try:
            setting_store.replace_settings(settings)
        except OSError as exc:
            return f"{CONFIG_SAVE_ERROR} ({exc})"
        self._release_excel()
        self.state.excel = None
        self.state.current_row_index = 0
        self.state.current_sheet_name = ""
        self._sheet_grid_cache.clear()
        self._load_settings()
        self._recalc_scope()
        self._sync_nav_suggestions()
        self._note_hotkey_error(self._restart_hotkey_listener())
        if not self._restore_data_file(on_data_ready):
            self.state.status_message = SCENARIO_IMPORTED
            self.notify_change()
            if on_data_ready is not None:
                on_data_ready(None)
        return None

    def remember_scenario(self, path: str) -> None:
        """開いた・保存したシナリオを「最近使ったシナリオ」の先頭へ（C5）。"""
        from src.infra.setting_schema import normalize_recent_scenarios

        text = str(path).strip()
        if not text:
            return
        self.state.recent_scenarios = normalize_recent_scenarios(
            [text, *[item for item in self.state.recent_scenarios if item != text]],
        )
        self._autosave()
        self.notify_change()

    def forget_scenario(self, path: str) -> None:
        """見つからなくなったシナリオを一覧から外す。"""
        self.state.recent_scenarios = [item for item in self.state.recent_scenarios if item != path]
        self._autosave()
        self.notify_change()

    def export_scenario_text(self) -> tuple[str | None, str | None]:
        """現在の config.json と同じ JSON を返す。"""
        if self.state.is_inputting:
            return None, SCENARIO_EXPORT_BLOCKED_RUNNING
        # 書き出す内容はメモリ上の設定から作る。config.json の保存は裏に任せ、書き終わりを待たない。
        error = self.try_save(background=True)
        if error:
            return None, error
        return setting_store.scenario_json_text(), None

    def apply_settings(
        self,
        trigger_command: str,
        command_interval_ms: int,
        max_skip_count: int | None,
        clear_clipboard_per_flow: bool,
        image_match_full_desktop: bool,
        scenario_name: str,
        log_level: str | None = None,
        *,
        on_empty_data: str | None = None,
        stop_on_user_input: bool | None = None,
        notify_on_finish: bool | None = None,
        options: dict[str, object] | None = None,
        hardware_key_step_delay_ms: int | None = None,
        flow_interval_ms: int | None = None,
    ) -> str | None:
        """設定ダイアログからの適用。シナリオ名が不正ならメッセージ。"""
        from src.domain.empty_data_policy import normalize_on_empty_data
        from src.infra.app_log import configure, normalize_log_level, write
        from src.infra.hardware_keyboard import normalize_step_delay_ms

        if self.state.is_inputting:
            return SETTINGS_BLOCKED_RUNNING
        trigger_error = hotkey_error(trigger_command.strip() or DEFAULT_HOTKEY)
        if trigger_error:
            return trigger_error
        error = setting_store.scenario_name_error(scenario_name)
        if error:
            return error
        self.state.scenario_name = scenario_name.strip()
        self.state.trigger_command = trigger_command.strip() or DEFAULT_HOTKEY
        self.state.command_interval_ms = max(0, command_interval_ms)
        self.state.max_skip_count = normalize_max_skip_count(max_skip_count)
        self.state.clear_clipboard_per_flow = clear_clipboard_per_flow
        self.state.image_match_full_desktop = image_match_full_desktop
        chosen = self.state.log_level if log_level is None else log_level
        self.state.log_level = normalize_log_level(chosen)
        if on_empty_data is not None:
            self.state.on_empty_data = normalize_on_empty_data(on_empty_data)
        if stop_on_user_input is not None:
            self.state.stop_on_user_input = bool(stop_on_user_input)
        if notify_on_finish is not None:
            self.state.notify_on_finish = bool(notify_on_finish)
        if options:
            from src.infra.setting_schema import normalize_options

            current = {name: getattr(self.state, name) for name in OPTION_FIELDS}
            current.update(options)
            for name, value in normalize_options(current).items():
                setattr(self.state, name, value)
        if flow_interval_ms is not None:
            self.state.flow_interval_ms = max(0, int(flow_interval_ms))
        if hardware_key_step_delay_ms is not None:
            self.state.hardware_key_step_delay_ms = normalize_step_delay_ms(
                hardware_key_step_delay_ms,
            )
        configure(self.state.log_level)
        write("info", "settings.updated", log_level=self.state.log_level)
        self.apply_hotkey()
        return None

    def _enable_background_save(self) -> None:
        """自動保存を裏スレッドで行う（画面から使うとき。set_main_thread_runner から呼ぶ）。"""

        def on_error(exc: OSError) -> None:
            # 裏スレッドから呼ばれる。画面の状態は画面スレッドで変える。
            message = _save_error_message(exc)
            self._schedule_main(lambda: self._on_background_save_error(message), important=True)

        def on_success() -> None:
            # bound method には目印を付けられないので lambda で包む。
            self._schedule_main(lambda: self._on_background_save_ok(), key="config-save-ok")

        self._background_save = True
        setting_store.enable_background_writes(on_error, on_success)

    def _on_background_save_ok(self) -> None:
        """裏で保存できたとき（画面スレッド）。次に失敗したら、また画面で知らせる。"""
        self._autosave_error_shown = None

    def _on_background_save_error(self, message: str) -> None:
        """裏で保存に失敗したとき（画面スレッド）。"""
        if self._closing:
            return
        self._report_autosave_error(message)
        self.notify_change()

    def _autosave(self) -> None:
        err = self.try_save(background=True)
        if not err:
            # 裏で書くときは、書き終えた結果（_on_background_save_ok / _error）で決める。
            if not self._background_save:
                self._autosave_error_shown = None
            return
        self._report_autosave_error(err)

    def _report_autosave_error(self, err: str) -> None:
        # 保存できないフォルダ（アクセス権が無いなど）では編集のたびに失敗する。
        # 同じ失敗は 1 回だけ画面で知らせ、あとはステータスバーに出す。
        if err == getattr(self, "_autosave_error_shown", None):
            self.state.status_message = err
            return
        self._autosave_error_shown = err
        self.pending_error = err


def _save_error_message(exc: OSError) -> str:
    """保存できなかったときの表示文。"""
    reason = fs_safe.access_error_reason(exc)
    if reason:
        return f"{CONFIG_SAVE_ERROR}{reason}。（{exc}）"
    return f"{CONFIG_SAVE_ERROR} ({exc})"
