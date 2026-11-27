"""アプリケーション状態とユースケース。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from src.controller.app_state import MIN_FLOWS, AppState
from src.controller import nav_lists
from src.domain.image_template import (
    DEFAULT_CONFIDENCE,
    ImageTemplate,
    MAX_IMAGE_TEMPLATES,
    validate_template_id,
)
from src.domain.flow_control import (
    FlowControl,
    format_flow_control_summary,
    normalize_max_skip_count,
)
from src.domain.models import (
    DATA_VIEW_SHEET,
    DATA_VIEW_TABLE,
    ExecutionContext,
    SheetGrid,
)
from src.domain.nav_parse import (
    is_current_sheet_token,
    is_valid_sheet_name,
    normalize_nav_line,
    resolve_dynamic_sheet_name,
    set_nav_label_providers,
)
from src.domain import nav_suggestions
from src.domain.scope import (
    active_commands,
    build_flow_steps,
    calc_execution_flow_count,
    find_invalid_command,
    flow_requires_cell_data,
    flow_requires_column_data,
    flow_requires_current_row,
    flow_requires_current_sheet,
    header_name_to_data_id,
    invalid_command_orders,
    referenced_data_ids,
    referenced_data_sheets,
)
from src.domain.trigger_parse import (
    DEFAULT_HOTKEY,
    hotkey_description,
    hotkey_error,
    parse_hotkey,
)
from src.infra import setting_store, win_keyboard, win_window
from src.infra.hotkey_listener import HotkeyListener
from src.messages import (
    CELL_REF_NO_SHEET,
    COMMAND_NOT_SET,
    CONFIG_SAVE_ERROR,
    CURRENT_SHEET_NOT_SELECTED,
    DATA_NOT_READY,
    ENGINE_BUSY,
    FAILSAFE_STOPPED,
    FINISH_NOTIFY_COMPLETE_DEFAULT,
    FINISH_NOTIFY_COMPLETE_TITLE,
    FINISH_NOTIFY_ENDED_TITLE,
    FINISH_NOTIFY_ERROR_TITLE,
    FINISH_NOTIFY_STOPPED_DEFAULT,
    FINISH_NOTIFY_STOPPED_TITLE,
    HOTKEY_PREVIOUS_STILL_RUNNING,
    HOTKEY_REGISTER_FAILED,
    INPUT_COMPLETE_LAST_ROW,
    NO_EXECUTION_TARGET,
    UI_THREAD_TIMEOUT,
    NO_FOREGROUND_TARGET,
    NO_HEADER,
    NOT_INPUT_READY,
    TARGET_NOT_FOUND,
    invalid_command_message,
    invalid_commands_loaded_message,
    invalid_sheet_name_message,
    missing_data_id_message,
    missing_sheet_message,
)
from src.services.data_reader import read_data, sheet_grid_from_table
from src.services.input_engine import UI_INVOKE_TIMEOUT_SEC, InputEngine
from src.infra.debug_log import debug_log


class AppController:
    """GUI とサービス層を仲介する。"""

    def __init__(self, on_change: Callable[[], None] | None = None) -> None:
        self._on_change = on_change
        self.pending_error: str | None = None
        # (title, message, kind) kind: info / warning / error
        self.pending_finish_notice: tuple[str, str, str] | None = None
        self.state = AppState()
        self._engine = InputEngine(
            on_complete=self._on_input_complete,
            on_ended=self._on_input_ended,
            on_error=self._on_input_error,
            on_stopped=self._on_input_stopped,
            on_progress=self._on_input_progress,
            on_sent_data=self._on_sent_data,
            on_notice=self._on_execution_notice,
            on_warning=self._on_execution_warning,
            on_current_row=self._on_engine_current_row,
        )
        self._self_hwnd: int | None = None
        self._main_thread_runner: Callable[[Callable[[], None]], None] | None = None
        self._closing = False
        self._sheet_grid_cache: dict[str, SheetGrid] = {}
        # 停止を要求したが終わらなかったホットキー監視（Q-19）。
        self._stale_hotkey_listeners: list[HotkeyListener] = []
        # 完了時にカレント行を自動で次へ進めるか（実行開始時に決める）。
        self._auto_advance_row = True
        self._load_settings()
        self._hotkey_listener = HotkeyListener(
            parse_hotkey(self.state.trigger_command),
            self._on_hotkey_fired,
            is_enabled=self._trigger_enabled,
        )
        self._recalc_scope()
        self._sync_nav_suggestions()

    def _sync_nav_suggestions(self) -> None:
        nav_suggestions.set_data_column_provider(self.data_column_count)
        nav_suggestions.set_sheet_names_provider(self.data_sheet_names)
        nav_suggestions.set_image_templates_provider(
            lambda: list(self.state.image_templates),
        )
        set_nav_label_providers(
            data_name=self._data_header_name,
            image_label=self._image_template_label,
        )

    def _data_header_name(self, data_id: int) -> str | None:
        """列 ID に対応するヘッダー名を返す。"""
        excel = self.state.excel
        if excel is None or data_id < 1 or data_id > excel.column_count:
            return None
        name = excel.headers[data_id - 1].strip()
        return name or None

    def _image_template_label(self, template_id: str) -> str | None:
        """画像テンプレート ID に対応するラベルを返す。"""
        for template in self.state.image_templates:
            if template.template_id == template_id:
                label = template.label.strip()
                return label or None
        return None

    def _load_settings(self) -> None:
        settings = setting_store.load_settings()
        self.state.commands = list(settings.commands) or [""]
        self.state.flow_labels = list(settings.flow_labels)
        self.state.flow_controls = list(settings.flow_controls)
        self.state.migration_fields = list(settings.migration_fields)
        self.state.image_templates = list(settings.image_templates)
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
        self.state.hardware_key_step_delay_ms = (
            settings.hardware_key_step_delay_ms
        )
        from src.infra.app_log import configure
        from src.infra.hardware_keyboard import configure_step_delay_ms

        configure(settings.log_level)
        configure_step_delay_ms(settings.hardware_key_step_delay_ms)
        nav_lists.ensure_flow_controls(
            self.state.flow_controls,
            len(self.state.commands),
        )
        nav_lists.ensure_length(self.state.flow_labels, len(self.state.commands), "")
        notices: list[str] = []
        warning = setting_store.consume_load_warning()
        if warning:
            notices.append(warning)
        invalid_orders = invalid_command_orders(self.state.commands)
        if invalid_orders:
            notices.append(invalid_commands_loaded_message(invalid_orders))
        if notices:
            self.pending_error = "\n\n".join(notices)

    def set_self_hwnd(self, hwnd: int) -> None:
        """自ウィンドウ HWND を登録する。"""
        self._self_hwnd = hwnd

    def notify_change(self) -> None:
        """View 更新を要求する。"""
        if self._on_change:
            self._on_change()

    def set_main_thread_runner(
        self,
        runner: Callable[[Callable[[], None]], None],
    ) -> None:
        """フックスレッドから GUI スレッドへ処理を委譲する。"""
        self._main_thread_runner = runner
        self._engine.set_ui_thread_invoke(self._invoke_on_main_sync)

    def _invoke_on_main_sync(self, fn: Callable[[], None]) -> None:
        """ワーカーから GUI スレッドへ同期的に処理を委譲する。"""
        if self._main_thread_runner is None:
            fn()
            return
        if threading.current_thread() is threading.main_thread():
            fn()
            return
        from src.infra.ui_invoke import invoke_sync

        invoke_sync(
            self._main_thread_runner,
            fn,
            timeout_sec=UI_INVOKE_TIMEOUT_SEC,
        )

    def _schedule_main(self, callback: Callable[[], None]) -> None:
        if self._closing:
            return
        if self._main_thread_runner:
            self._main_thread_runner(callback)
        else:
            callback()

    def startup(self) -> None:
        """起動時処理。"""
        self.state.is_trigger_armed = True
        hotkey_error = self._restart_hotkey_listener()
        self._note_hotkey_error(hotkey_error)
        if self._restore_data_file():
            return
        self.state.status_message = hotkey_error or self._waiting_status_message()

    def _restore_data_file(self) -> bool:
        """前回のデータファイルを読み直す。読込を試したら True。"""
        path = self.state.excel_path.strip()
        if not path:
            return False
        err = self.load_data(path)
        if err:
            self.state.status_message = err
            self.notify_change()
        return True

    def shutdown(self, *, skip_save: bool = False) -> None:
        """終了時処理（入力停止・ホットキー停止・必要なら保存）。"""
        self._closing = True
        self._hotkey_listener.stop()
        self._stop_stale_hotkey_listeners()
        self._engine.stop()
        self._engine.join(timeout=UI_INVOKE_TIMEOUT_SEC + 1.0)
        self._release_excel()
        if skip_save:
            return
        err = self.try_save(force=True)
        if err:
            self.pending_error = err

    def try_save(self, *, force: bool = False) -> str | None:
        """設定を保存する。成功時 None、失敗時メッセージ。

        実行中は既定で保存しない。終了時は force=True で永続化する。
        """
        if self.state.is_inputting and not force:
            return None
        try:
            setting_store.save_settings(
                self.state.data_folder,
                self.state.trigger_command,
                self.state.command_interval_ms,
                self.state.commands,
                flow_labels=self.state.flow_labels,
                flow_controls=self.state.flow_controls,
                image_templates=self.state.image_templates,
                image_default_confidence=self.state.image_default_confidence,
                recent_nav_tokens=setting_store.get_recent_nav_tokens(),
                migration_fields=self.state.migration_fields,
                clear_clipboard_per_flow=self.state.clear_clipboard_per_flow,
                always_on_top=self.state.always_on_top,
                image_match_full_desktop=self.state.image_match_full_desktop,
                data_view_mode=self.state.data_view_mode,
                data_file=self.state.excel_path,
                flow_column_widths=self.state.flow_column_widths,
                max_skip_count=self.state.max_skip_count,
                scenario_name=self.state.scenario_name,
                log_level=self.state.log_level,
                on_empty_data=self.state.on_empty_data,
                stop_on_user_input=self.state.stop_on_user_input,
                notify_on_finish=self.state.notify_on_finish,
                hardware_key_step_delay_ms=(
                    self.state.hardware_key_step_delay_ms
                ),
                flow_interval_ms=self.state.flow_interval_ms,
            )
            return None
        except OSError as exc:
            return f"{CONFIG_SAVE_ERROR} ({exc})"

    def stop_input(self) -> None:
        """実行中の入力を中止する。"""
        if self.state.is_inputting or self._engine.is_running:
            self._engine.stop()

    def stop_and_wait_input(self, timeout: float = 6.0) -> bool:
        """入力を中止し、ワーカー終了を待つ。

        終了できたとき True。タイムアウトで生存中なら False。
        """
        self.stop_input()
        self._engine.join(timeout=timeout)
        return not self._engine.is_running

    def is_engine_running(self) -> bool:
        """入力ワーカーが生存しているか。"""
        return self._engine.is_running

    def _restart_hotkey_listener(self) -> str | None:
        """ホットキーを再登録する。失敗時は説明を返す。

        古い監視が終わりきらない場合は参照を残し、次の再登録・終了時に
        もう一度止める（そのスレッドが登録を持ったままだと新しい登録は失敗する）。
        """
        previous = self._hotkey_listener
        if previous.is_running and not previous.stop():
            self._stale_hotkey_listeners.append(previous)
        self._stop_stale_hotkey_listeners()
        self._hotkey_listener = HotkeyListener(
            parse_hotkey(self.state.trigger_command),
            self._on_hotkey_fired,
            is_enabled=self._trigger_enabled,
        )
        if not self.state.is_trigger_armed:
            return None
        if self._hotkey_listener.start():
            return None
        if self._stale_hotkey_listeners:
            return HOTKEY_PREVIOUS_STILL_RUNNING
        return HOTKEY_REGISTER_FAILED

    def _stop_stale_hotkey_listeners(self, timeout: float = 0.5) -> None:
        """終わりきらなかった古い監視を、もう一度止める。"""
        self._stale_hotkey_listeners = [
            listener
            for listener in self._stale_hotkey_listeners
            if not listener.stop(timeout=timeout)
        ]

    def _note_hotkey_error(self, error: str | None) -> None:
        """登録失敗をダイアログ表示用に残す。"""
        if error and not self.pending_error:
            self.pending_error = error

    def set_trigger_command(self, command: str) -> None:
        """開始ホットキー文字列を保持する。"""
        if self.state.is_inputting:
            return
        self.state.trigger_command = command.strip() or DEFAULT_HOTKEY

    def apply_hotkey(self) -> None:
        """ホットキー監視を現在の設定で再登録する。"""
        if self.state.is_inputting:
            return
        hotkey_error = self._restart_hotkey_listener()
        self._note_hotkey_error(hotkey_error)
        if not self.state.is_inputting:
            self.state.status_message = (
                hotkey_error or self._waiting_status_message()
            )
            self._autosave()
            self.notify_change()

    def set_command_interval_ms(self, value: int) -> None:
        """デフォルトコマンド送信間隔 ms。"""
        if self.state.is_inputting:
            return
        self.state.command_interval_ms = max(0, value)
        self._autosave()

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
            return "実行中はシナリオ名を変更できません。"
        error = setting_store.scenario_name_error(name)
        if error:
            return error
        self.state.scenario_name = name.strip()
        self._autosave()
        self.notify_change()
        return None

    def import_scenario_text(self, text: str) -> str | None:
        """検証後に config.json を上書きし、画面状態へ反映する。"""
        if self.state.is_inputting:
            return "実行中はシナリオを読み込めません。"
        settings, error = setting_store.validate_scenario_text(text)
        if error or settings is None:
            return error or "シナリオファイルの形式ではありません。"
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
        if self.state.excel_path.strip():
            self._restore_data_file()
        else:
            self.state.status_message = "シナリオを読み込みました。"
            self.notify_change()
        return None

    def export_scenario_text(self) -> tuple[str | None, str | None]:
        """現在の config.json と同じ JSON を返す。"""
        if self.state.is_inputting:
            return None, "実行中はシナリオを書き出せません。"
        error = self.try_save()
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
        hardware_key_step_delay_ms: int | None = None,
        flow_interval_ms: int | None = None,
    ) -> str | None:
        """設定ダイアログからの適用。シナリオ名が不正ならメッセージ。"""
        from src.domain.empty_data_policy import normalize_on_empty_data
        from src.infra.app_log import configure, normalize_log_level, write
        from src.infra.hardware_keyboard import (
            configure_step_delay_ms,
            normalize_step_delay_ms,
        )

        if self.state.is_inputting:
            return "実行中は設定を変更できません。"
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
        if flow_interval_ms is not None:
            self.state.flow_interval_ms = max(0, int(flow_interval_ms))
        if hardware_key_step_delay_ms is not None:
            self.state.hardware_key_step_delay_ms = normalize_step_delay_ms(
                hardware_key_step_delay_ms,
            )
        configure(self.state.log_level)
        configure_step_delay_ms(self.state.hardware_key_step_delay_ms)
        write("info", "settings.updated", log_level=self.state.log_level)
        self.apply_hotkey()
        return None

    def insert_flow_after(self, row_index: int) -> int | None:
        """指定行の直下にフローを挿入する。"""
        return self._insert_flow_at(row_index + 1)

    def insert_flow_before(self, row_index: int) -> int | None:
        """指定行の直前にフローを挿入する。"""
        return self._insert_flow_at(row_index)

    def insert_flow_command(
        self,
        row_index: int,
        command: str,
        *,
        before: bool = False,
    ) -> int | None:
        """指定行の前または後にコマンド付きフローを挿入する。"""
        insert_at = row_index if before else row_index + 1
        return self._insert_flow_at(insert_at, command=command)

    def append_flow_command(self, row_index: int, token: str) -> int | None:
        """現在フロー行にトークンを追加する。

        行が空ならそのまま置き、既存コマンドがあればカンマでつなぐ。
        """
        if self.state.is_inputting:
            return None
        addition = token.strip()
        if not addition:
            return None
        count = len(self.state.commands)
        if count < 1:
            return None
        index = max(0, min(int(row_index), count - 1))
        current = self.state.commands[index].strip()
        combined = addition if not current else f"{current},{addition}"
        self.set_command(index, combined)
        return index

    def _insert_flow_at(
        self,
        insert_at: int,
        *,
        command: str = "",
        label: str = "",
    ) -> int | None:
        """指定位置にフローを挿入する。"""
        if self.state.is_inputting:
            return None
        count = len(self.state.commands)
        insert_at = max(0, min(insert_at, count))
        nav_lists.ensure_length(
            self.state.flow_sent_data,
            count,
            "",
        )
        nav_lists.insert_at(
            self.state.commands,
            insert_at,
            flow_labels=self.state.flow_labels,
            flow_controls=self.state.flow_controls,
            flow_sent_data=self.state.flow_sent_data,
        )
        self.state.migration_fields.insert(insert_at, "")
        text = command.strip()
        if text:
            self.state.commands[insert_at] = self._normalized_or_raw(text)
        label_text = label.strip()
        if label_text:
            nav_lists.set_at(
                self.state.flow_labels,
                insert_at,
                label_text,
                fill="",
            )
        self._recalc_scope()
        self._autosave()
        self.notify_change()
        return insert_at

    def remove_flow_at(self, row_index: int) -> int | None:
        """指定行のフローを削除する。"""
        if self.state.is_inputting:
            return None
        if row_index < 0 or row_index >= len(self.state.commands):
            return None
        if len(self.state.commands) <= MIN_FLOWS:
            return None
        nav_lists.ensure_length(
            self.state.flow_sent_data,
            len(self.state.commands),
            "",
        )
        nav_lists.remove_at(
            self.state.commands,
            row_index,
            flow_labels=self.state.flow_labels,
            flow_controls=self.state.flow_controls,
            flow_sent_data=self.state.flow_sent_data,
        )
        if row_index < len(self.state.migration_fields):
            del self.state.migration_fields[row_index]
        self._recalc_scope()
        self._autosave()
        self.notify_change()
        return min(row_index, len(self.state.commands) - 1)

    def move_flow_up(self, row_index: int) -> bool:
        """フローを上へ入れ替える。"""
        if self.state.is_inputting:
            return False
        if row_index <= 0 or row_index >= len(self.state.commands):
            return False
        nav_lists.ensure_length(
            self.state.flow_labels,
            len(self.state.commands),
            "",
        )
        nav_lists.ensure_length(
            self.state.migration_fields,
            len(self.state.commands),
            "",
        )
        nav_lists.ensure_flow_controls(
            self.state.flow_controls,
            len(self.state.commands),
        )
        nav_lists.ensure_length(
            self.state.flow_sent_data,
            len(self.state.commands),
            "",
        )
        nav_lists.swap_at(
            self.state.commands,
            row_index - 1,
            row_index,
            flow_labels=self.state.flow_labels,
            flow_controls=self.state.flow_controls,
            flow_sent_data=self.state.flow_sent_data,
        )
        if row_index < len(self.state.migration_fields):
            fields = self.state.migration_fields
            fields[row_index - 1], fields[row_index] = (
                fields[row_index],
                fields[row_index - 1],
            )
        self._recalc_scope()
        self._autosave()
        self.notify_change()
        return True

    def move_flow_down(self, row_index: int) -> bool:
        """フローを下へ入れ替える。"""
        if self.state.is_inputting:
            return False
        if row_index < 0 or row_index >= len(self.state.commands) - 1:
            return False
        nav_lists.ensure_length(
            self.state.flow_labels,
            len(self.state.commands),
            "",
        )
        nav_lists.ensure_length(
            self.state.migration_fields,
            len(self.state.commands),
            "",
        )
        nav_lists.ensure_flow_controls(
            self.state.flow_controls,
            len(self.state.commands),
        )
        nav_lists.ensure_length(
            self.state.flow_sent_data,
            len(self.state.commands),
            "",
        )
        nav_lists.swap_at(
            self.state.commands,
            row_index,
            row_index + 1,
            flow_labels=self.state.flow_labels,
            flow_controls=self.state.flow_controls,
            flow_sent_data=self.state.flow_sent_data,
        )
        if row_index + 1 < len(self.state.migration_fields):
            fields = self.state.migration_fields
            fields[row_index], fields[row_index + 1] = (
                fields[row_index + 1],
                fields[row_index],
            )
        self._recalc_scope()
        self._autosave()
        self.notify_change()
        return True

    def _apply_field_migration(self) -> None:
        if self.state.excel is None:
            return
        headers = self.state.excel.headers
        changed = False
        for idx, field_name in enumerate(self.state.migration_fields):
            if not field_name or idx >= len(self.state.commands):
                continue
            command = self.state.commands[idx]
            if "[data:" in command.casefold():
                continue
            data_id = header_name_to_data_id(headers, field_name)
            if data_id is None:
                continue
            suffix = f"[Table:{data_id}]"
            self.state.commands[idx] = (
                f"{command},{suffix}" if command.strip() else suffix
            )
            self.state.migration_fields[idx] = ""
            changed = True
        if changed:
            self._recalc_scope()

    def load_data(self, path: str) -> str | None:
        """データファイルを読込む。エラー時はメッセージ、成功時 None。"""
        if self.state.is_inputting:
            return "実行中はデータを読み込めません。"
        try:
            excel = read_data(path)
        except FileNotFoundError:
            return "ファイルが見つかりません。"
        except ValueError as exc:
            return str(exc)
        except OSError as exc:
            return f"ファイルの読み込みに失敗しました: {exc}"

        if not excel.headers:
            workbook = excel.workbook
            if workbook is None:
                return NO_HEADER
            if not workbook.sheet_names:
                workbook.close()
                return "シートがありません。"
        self._release_excel()
        resolved = setting_store.normalize_data_file_path(path)
        self.state.excel = excel
        self.state.excel_path = resolved or str(Path(path))
        self.state.data_folder = str(Path(self.state.excel_path).parent)
        self.state.current_row_index = 0
        self._sheet_grid_cache.clear()
        names = self.data_sheet_names()
        self.state.current_sheet_name = names[0] if names else ""
        self._apply_field_migration()
        self._recalc_scope()
        self._sync_nav_suggestions()
        self.state.status_message = "データ読込完了"
        self._autosave()
        self.notify_change()
        return None

    def clear_data(self) -> None:
        """読込データをクリアする。データフォルダ設定は維持する。"""
        if self.state.is_inputting:
            return
        self._release_excel()
        self.state.excel = None
        self.state.excel_path = ""
        self.state.current_row_index = 0
        self.state.current_sheet_name = ""
        self._sheet_grid_cache.clear()
        self.state.flow_sent_data = [""] * len(self.state.commands)
        self._sync_nav_suggestions()
        self.state.status_message = "データをクリアしました"
        self._autosave()
        self.notify_change()

    def _release_excel(self) -> None:
        """読込済みブックの遅延ハンドルを閉じる。"""
        excel = self.state.excel
        if excel is not None and excel.workbook is not None:
            excel.workbook.close()

    def has_excel_rows(self) -> bool:
        """データ行（ヘッダー以外）があるか。"""
        return bool(self.state.excel and self.state.excel.rows)

    def data_row_label_text(self) -> str:
        """データパネルの行表示文言。"""
        excel = self.state.excel
        if excel is None:
            return "行: -"
        if not excel.rows:
            commands = self._active_commands()
            if (
                flow_requires_cell_data(commands)
                and not flow_requires_column_data(commands)
            ):
                return "セル参照"
            return "行: -"
        return (
            f"行 {self.state.current_row_index + 1} / {len(excel.rows)}"
        )

    def status_bar_text(self) -> str:
        """左ペインステータスバー表示文言。"""
        if self.state.is_inputting:
            return self.state.status_message
        trigger = self.trigger_status_label()
        msg = self.state.status_message.strip()
        if msg and msg != trigger and msg != "待機中":
            return self.state.status_message
        return trigger

    def _autosave(self) -> None:
        err = self.try_save()
        if err:
            self.pending_error = err

    def _recalc_scope(self) -> None:
        self.state.execution_flow_count = calc_execution_flow_count(
            self.state.commands,
        )

    def set_command(self, row_index: int, value: str) -> None:
        """コマンド定義を更新する。"""
        if self.state.is_inputting:
            return
        text = value.strip()
        nav_lists.set_at(
            self.state.commands,
            row_index,
            self._normalized_or_raw(text) if text else "",
            fill="",
        )
        self._recalc_scope()
        self._autosave()
        self.notify_change()

    @staticmethod
    def _normalized_or_raw(text: str) -> str:
        """正規化した行。解釈できない行は消さずに原文のまま残す。

        空にすると、そこが実行対象の終わりになり後続フローが黙って実行されなくなる。
        原文を残し、実行前チェック（input_block_reason）で止める。
        """
        return normalize_nav_line(text) or text

    def set_label(self, row_index: int, value: str) -> None:
        """ラベル列を更新する。"""
        if self.state.is_inputting:
            return
        nav_lists.set_at(
            self.state.flow_labels,
            row_index,
            value.strip(),
            fill="",
        )
        self._autosave()
        self.notify_change()

    def set_flow_control(self, row_index: int, control: FlowControl) -> None:
        """フロー制御設定を更新する。"""
        if self.state.is_inputting:
            return
        nav_lists.ensure_flow_controls(
            self.state.flow_controls,
            row_index + 1,
        )
        self.state.flow_controls[row_index] = control.normalized()
        self._autosave()
        self.notify_change()

    def get_flow_control(self, row_index: int) -> FlowControl:
        """フロー制御設定を取得する。"""
        if row_index < 0 or row_index >= len(self.state.flow_controls):
            return FlowControl()
        return self.state.flow_controls[row_index].normalized()

    def image_template_map(self) -> dict[str, ImageTemplate]:
        """画像テンプレート ID → オブジェクト。"""
        return {item.template_id: item for item in self.state.image_templates}

    def set_image_templates(self, templates: list[ImageTemplate]) -> None:
        """画像テンプレート一覧を置き換える。"""
        if self.state.is_inputting:
            return
        self.state.image_templates = templates[:MAX_IMAGE_TEMPLATES]
        self._autosave()
        self.notify_change()

    def add_image_template(self, item: ImageTemplate) -> str | None:
        """画像テンプレートを追加する。エラー時はメッセージ。"""
        if self.state.is_inputting:
            return "実行中は画像テンプレートを変更できません。"
        if len(self.state.image_templates) >= MAX_IMAGE_TEMPLATES:
            return f"画像テンプレートは最大{MAX_IMAGE_TEMPLATES}件です。"
        ok, message = validate_template_id(item.template_id)
        if not ok:
            return message
        for existing in self.state.image_templates:
            if existing.template_id == item.template_id:
                return "同じ ID の画像が既に登録されています。"
        self.state.image_templates.append(item)
        self._autosave()
        self.notify_change()
        return None

    def remove_image_template(self, template_id: str) -> None:
        """画像テンプレートを削除する。"""
        if self.state.is_inputting:
            return
        self.state.image_templates = [
            item
            for item in self.state.image_templates
            if item.template_id != template_id
        ]
        self._autosave()
        self.notify_change()

    def set_image_default_confidence(self, value: float) -> None:
        """画像マッチの規定一致度（共通）を設定する。"""
        if self.state.is_inputting:
            return
        try:
            num = float(value)
        except (TypeError, ValueError):
            return
        normalized = max(0.1, min(1.0, num))
        self.state.image_default_confidence = normalized
        for template in self.state.image_templates:
            template.default_confidence = normalized
        self._autosave()
        self.notify_change()

    def _build_execution_context(self) -> ExecutionContext:
        return ExecutionContext(
            image_templates=self.image_template_map(),
            image_default_confidence=self.state.image_default_confidence,
            excel=self.state.excel,
            current_row_index=self.state.current_row_index,
            current_sheet_name=self.state.current_sheet_name,
            clear_clipboard_per_flow=self.state.clear_clipboard_per_flow,
            image_match_full_desktop=self.state.image_match_full_desktop,
            on_empty_data=self.state.on_empty_data,
            stop_on_user_input=self.state.stop_on_user_input,
            hardware_key_step_delay_ms=(
                self.state.hardware_key_step_delay_ms
            ),
            flow_interval_ms=self.state.flow_interval_ms,
            self_hwnd=int(self._self_hwnd or 0),
        )

    def prev_row(self) -> None:
        if self.state.is_inputting:
            return
        if self.state.current_row_index > 0:
            self.state.current_row_index -= 1
            self.notify_change()

    def next_row(self) -> None:
        if self.state.is_inputting:
            return
        if (
            self.state.excel
            and self.state.current_row_index < len(self.state.excel.rows) - 1
        ):
            self.state.current_row_index += 1
            self.notify_change()

    def first_row(self) -> None:
        if self.state.is_inputting:
            return
        if (
            self.state.excel
            and self.state.excel.rows
            and self.state.current_row_index > 0
        ):
            self.state.current_row_index = 0
            self.notify_change()

    def last_row(self) -> None:
        if self.state.is_inputting:
            return
        if self.state.excel and self.state.excel.rows:
            last_index = len(self.state.excel.rows) - 1
            if self.state.current_row_index < last_index:
                self.state.current_row_index = last_index
                self.notify_change()

    def set_current_row_index(self, index: int) -> None:
        """データ行インデックスを設定する。"""
        if self.state.is_inputting:
            return
        if self.state.excel is None or not self.state.excel.rows:
            return
        bounded = max(0, min(index, len(self.state.excel.rows) - 1))
        if bounded != self.state.current_row_index:
            self.state.current_row_index = bounded
            self.notify_change()

    def _on_engine_current_row(self, index: int) -> None:
        """実行中のカレント行変更を UI 状態へ反映する。"""

        def apply() -> None:
            if self.state.excel is None or not self.state.excel.rows:
                return
            bounded = max(0, min(index, len(self.state.excel.rows) - 1))
            if bounded == self.state.current_row_index:
                return
            self.state.current_row_index = bounded
            self.notify_change()

        self._schedule_main(apply)

    def _trigger_enabled(self) -> bool:
        return (
            self.state.is_trigger_armed
            and not self.state.is_inputting
            and self.can_input()
        )

    def _waiting_status_message(self) -> str:
        hotkey = hotkey_description(self.state.trigger_command)
        return f"待機中（{hotkey} で実行）"

    def _on_hotkey_fired(self) -> None:
        self._schedule_main(self._handle_hotkey_fired)

    def _handle_hotkey_fired(self) -> None:
        debug_log(
            "controller.hotkey_fired",
            thread=threading.current_thread().name,
            self_hwnd=int(self._self_hwnd or 0),
        )
        err = self.start_input()
        if err:
            self.pending_error = err
            self.state.status_message = err
            self.notify_change()

    def _resolve_target_hwnd(self) -> int | None:
        hwnd = win_window.get_foreground_hwnd()
        if hwnd and hwnd != self._self_hwnd:
            return hwnd
        return None

    def _active_commands(self) -> list[str]:
        """空白フローで打ち切られる前のコマンドだけを返す。"""
        return active_commands(
            self.state.commands,
            self.state.execution_flow_count,
        )

    def _validate_data_ids(self, commands: list[str]) -> str | None:
        if self.state.excel is None:
            return None
        for data_id in referenced_data_ids(commands):
            if data_id < 1 or data_id > self.state.excel.column_count:
                return missing_data_id_message(data_id)
        return None

    def _validate_data_sheets(self, commands: list[str]) -> str | None:
        excel = self.state.excel
        if excel is None:
            return None
        if not flow_requires_cell_data(commands):
            return None
        if excel.workbook is None:
            return CELL_REF_NO_SHEET
        known = {name.casefold() for name in excel.workbook.sheet_names}
        current = self.state.current_sheet_name
        for sheet in referenced_data_sheets(commands):
            if is_current_sheet_token(sheet) and not current.strip():
                return CURRENT_SHEET_NOT_SELECTED
            try:
                resolved = resolve_dynamic_sheet_name(sheet, current)
            except ValueError as exc:
                return str(exc)
            if not is_valid_sheet_name(resolved):
                return invalid_sheet_name_message(resolved)
            if resolved.casefold() not in known:
                return missing_sheet_message(resolved)
        return None

    def _validate_current_sheet(self, commands: list[str]) -> str | None:
        if not flow_requires_current_sheet(commands):
            return None
        if not self.state.current_sheet_name.strip():
            return CURRENT_SHEET_NOT_SELECTED
        return None

    def input_block_reason(self) -> str | None:
        """開始できない理由。開始できるときは None。"""
        if self.state.is_inputting:
            return NOT_INPUT_READY
        commands = self._active_commands()
        if not commands:
            return COMMAND_NOT_SET
        invalid = find_invalid_command(commands)
        if invalid is not None:
            order, result = invalid
            return invalid_command_message(order, result)
        needs_column = flow_requires_column_data(commands)
        needs_cell = flow_requires_cell_data(commands)
        excel = self.state.excel
        if flow_requires_current_row(commands):
            if excel is None or not excel.rows:
                return DATA_NOT_READY
        if needs_column or needs_cell:
            if excel is None:
                return DATA_NOT_READY
        if needs_column:
            if excel is None or not excel.rows:
                return DATA_NOT_READY
            data_err = self._validate_data_ids(commands)
            if data_err:
                return data_err
        if needs_cell:
            sheet_err = self._validate_data_sheets(commands)
            if sheet_err:
                return sheet_err
        current_err = self._validate_current_sheet(commands)
        if current_err:
            return current_err
        return None

    def can_input(self) -> bool:
        return self.input_block_reason() is None

    def start_input(self) -> str | None:
        """入力開始。前面ウィンドウを対象とする。エラー時メッセージ。"""
        reason = self.input_block_reason()
        if reason:
            return reason

        hwnd = self._resolve_target_hwnd()
        if hwnd is None:
            debug_log("controller.start_input.no_target")
            return NO_FOREGROUND_TARGET
        debug_log(
            "controller.start_input.target",
            hwnd=int(hwnd),
            self_hwnd=int(self._self_hwnd or 0),
        )
        if not win_window.is_valid_target(
            hwnd,
            self_hwnd=self._self_hwnd or 0,
        ):
            debug_log("controller.start_input.invalid_target", hwnd=int(hwnd))
            return TARGET_NOT_FOUND

        try:
            steps = build_flow_steps(
                self.state.commands,
                self.state.flow_controls,
                exec_count=self.state.execution_flow_count,
            )
        except ValueError as exc:
            return str(exc)
        if not steps:
            return NO_EXECUTION_TARGET

        target = win_window.make_target(hwnd)
        try:
            if not win_window.is_foreground(hwnd):
                debug_log("controller.start_input.activate", hwnd=int(hwnd))
                win_window.activate(hwnd)
        except win_window.WindowError as exc:
            debug_log("controller.start_input.activate_failed", hwnd=int(hwnd), error=str(exc))
            return str(exc)

        self.state.flow_sent_data = [""] * len(self.state.commands)
        # 行操作（[CurrentRow…]）を使うシナリオは、行の移動をシナリオ自身が
        # 受け持つ。完了時の自動行送りを重ねると、処理していない行を飛ばす。
        self._auto_advance_row = not flow_requires_current_row(
            self._active_commands(),
        )
        self.state.is_inputting = True
        self.state.processing_flow_order = steps[0].order
        self.state.status_message = "実行中..."
        from src.infra.app_log import write

        try:
            write("info", "scenario.start", flows=len(steps))
            self.notify_change()
            trigger = parse_hotkey(self.state.trigger_command)
            started = self._engine.start(
                steps,
                target,
                self.state.command_interval_ms,
                self._build_execution_context(),
                release_vks=win_keyboard.physical_vks_for_trigger(
                    trigger.modifiers,
                    trigger.vk,
                ),
                max_skip_count=self.state.max_skip_count,
            )
        except Exception as exc:
            self.state.is_inputting = False
            self.state.processing_flow_order = 0
            self.notify_change()
            return str(exc).strip() or type(exc).__name__
        if not started:
            self.state.is_inputting = False
            self.state.processing_flow_order = 0
            self.notify_change()
            return ENGINE_BUSY
        return None

    def _on_execution_notice(self, message: str) -> None:
        def apply() -> None:
            self.state.status_message = message
            self.notify_change()

        self._schedule_main(apply)

    def _on_execution_warning(self, message: str) -> None:
        """実行は継続しつつ、完了後に確認ダイアログを出す。"""

        def apply() -> None:
            self.state.status_message = message
            self.pending_error = message
            self.notify_change()

        self._schedule_main(apply)

    def _on_sent_data(self, flow_order: int, text: str) -> None:
        def apply() -> None:
            idx = flow_order - 1
            nav_lists.ensure_length(self.state.flow_sent_data, flow_order, "")
            if idx < len(self.state.flow_sent_data):
                self.state.flow_sent_data[idx] = text
            self.notify_change()

        self._schedule_main(apply)

    def _on_input_progress(self, flow_order: int) -> None:
        def apply() -> None:
            if not self.state.is_inputting:
                return
            self.state.processing_flow_order = max(0, int(flow_order))
            self.notify_change()

        self._schedule_main(apply)

    def trigger_status_label(self) -> str:
        if self.state.is_inputting:
            return "実行中"
        reason = self.input_block_reason()
        if reason:
            return reason
        if self.state.is_trigger_armed:
            return self._waiting_status_message()
        return "停止中"

    def _queue_finish_notice(
        self,
        title: str,
        message: str,
        kind: str = "info",
    ) -> None:
        """終了通知ダイアログを予約する（フラグ ON 時のみ）。"""
        if not self.state.notify_on_finish:
            return
        text = (message or "").strip()
        if not text:
            return
        self.pending_finish_notice = (title, text, kind)

    def _on_input_complete(self, message: str | None = None) -> None:
        """完了: 全フローを最後まで実行した。

        message 付きで呼ばれたときは「終了」として扱う（旧インターフェース互換）。
        """
        if message:
            self._on_input_ended(message)
            return
        from src.infra.app_log import write

        write("info", "scenario.complete")

        def apply() -> None:
            self.state.is_inputting = False
            self.state.processing_flow_order = 0
            excel = self.state.excel
            is_last_row = bool(
                excel
                and excel.rows
                and self.state.current_row_index >= len(excel.rows) - 1
            )
            if not self._auto_advance_row:
                # 行操作を含むシナリオ: 行の移動はシナリオが受け持つ（§5.3）
                self.state.status_message = self._waiting_status_message()
                notice = FINISH_NOTIFY_COMPLETE_DEFAULT
            elif is_last_row:
                self.state.status_message = INPUT_COMPLETE_LAST_ROW
                notice = INPUT_COMPLETE_LAST_ROW
            else:
                if excel and excel.rows:
                    self.state.current_row_index += 1
                self.state.status_message = self._waiting_status_message()
                notice = FINISH_NOTIFY_COMPLETE_DEFAULT
            self._queue_finish_notice(
                FINISH_NOTIFY_COMPLETE_TITLE,
                notice,
                "info",
            )
            self.notify_change()

        self._schedule_main(apply)

    def _on_input_ended(self, reason: str) -> None:
        """終了: シナリオの指示で途中で終えた（[Stop] / フロー制御 / 行の端）。

        予定どおりの終わり方なのでエラーにはしないが、「完了」とは区別する。
        カレント行は進めない（終了した行、または行操作で動かした行のまま）。
        """
        from src.infra.app_log import write

        text = (reason or "").strip() or FINISH_NOTIFY_ENDED_TITLE
        write("info", "scenario.ended", reason=text)

        def apply() -> None:
            self.state.is_inputting = False
            self.state.processing_flow_order = 0
            self.state.status_message = text
            self._queue_finish_notice(FINISH_NOTIFY_ENDED_TITLE, text, "info")
            self.notify_change()

        self._schedule_main(apply)

    def _on_input_error(self, message: str) -> None:
        from src.infra.app_log import write

        write("error", "scenario.error", message=message)

        def apply() -> None:
            self.state.is_inputting = False
            self.state.processing_flow_order = 0
            self.state.status_message = f"エラー: {message}"
            if self.state.notify_on_finish:
                self._queue_finish_notice(
                    FINISH_NOTIFY_ERROR_TITLE,
                    message,
                    "error",
                )
            else:
                self.pending_error = message
            self.notify_change()

        self._schedule_main(apply)

    def _on_input_stopped(self, reason: str | None = None) -> None:
        from src.infra.app_log import write

        write("warning", "scenario.stopped", reason=reason or "")

        def apply() -> None:
            self.state.is_inputting = False
            self.state.processing_flow_order = 0
            notice = (reason or "").strip() or FINISH_NOTIFY_STOPPED_DEFAULT
            if reason:
                self.state.status_message = reason
            else:
                self.state.status_message = self._waiting_status_message()
            if self.state.notify_on_finish:
                self._queue_finish_notice(
                    FINISH_NOTIFY_STOPPED_TITLE,
                    notice,
                    "warning",
                )
            elif reason == FAILSAFE_STOPPED:
                self.pending_error = reason
            self.notify_change()

        self._schedule_main(apply)

    def _format_flow_control(self, control: FlowControl | None) -> str:
        return format_flow_control_summary(control)

    def grid_rows(self) -> list[tuple[int, str, str, str, str]]:
        """グリッド表示用（フロー / ラベル / コマンド / 評価値 / フロー制御）。"""
        result: list[tuple[int, str, str, str, str]] = []
        flow_count = max(MIN_FLOWS, len(self.state.commands))
        for idx in range(flow_count):
            label = (
                self.state.flow_labels[idx]
                if idx < len(self.state.flow_labels)
                else ""
            )
            command = (
                self.state.commands[idx]
                if idx < len(self.state.commands)
                else ""
            )
            sent = (
                self.state.flow_sent_data[idx]
                if idx < len(self.state.flow_sent_data)
                else ""
            )
            control = (
                self.state.flow_controls[idx]
                if idx < len(self.state.flow_controls)
                else FlowControl()
            )
            result.append(
                (
                    idx + 1,
                    label,
                    command,
                    sent,
                    self._format_flow_control(control),
                )
            )
        return result

    def table_column_preview(self) -> list[tuple[int, str, str]]:
        """テーブル表示用（列 ID / 項目名 / カレント行の値）。"""
        if self.state.excel is None:
            return []
        headers = self.state.excel.headers
        row = (
            self.state.excel.rows[self.state.current_row_index]
            if self.state.excel.rows
            else []
        )
        preview: list[tuple[int, str, str]] = []
        for idx, header in enumerate(headers):
            value = row[idx] if idx < len(row) else ""
            preview.append((idx + 1, header, value))
        return preview

    def data_column_count(self) -> int:
        """読込済みデータの列数。"""
        if self.state.excel is None:
            return 0
        return self.state.excel.column_count

    def data_sheet_names(self) -> list[str]:
        """シート表示用のシート名一覧。"""
        excel = self.state.excel
        if excel is None:
            return []
        if excel.workbook is not None:
            return list(excel.workbook.sheet_names)
        if excel.headers or excel.rows:
            return [self._csv_sheet_name()]
        return []

    def _csv_sheet_name(self) -> str:
        path = self.state.excel_path
        if path:
            return Path(path).stem or "CSV"
        return "CSV"

    def set_data_view_mode(self, mode: str) -> None:
        """右ペインの表示モードを切り替える。"""
        if self.state.is_inputting:
            return
        normalized = (
            DATA_VIEW_SHEET if mode == DATA_VIEW_SHEET else DATA_VIEW_TABLE
        )
        if self.state.data_view_mode == normalized:
            return
        self.state.data_view_mode = normalized
        self._autosave()
        self.notify_change()

    def set_current_sheet(self, name: str) -> None:
        """シートビューの表示シートを切り替える。"""
        if self.state.is_inputting:
            return
        names = self.data_sheet_names()
        if name not in names:
            return
        if self.state.current_sheet_name == name:
            return
        self.state.current_sheet_name = name
        self.notify_change()

    def current_sheet_grid(self) -> SheetGrid | None:
        """現在のシート表示データを返す。"""
        excel = self.state.excel
        if excel is None:
            return None
        names = self.data_sheet_names()
        if not names:
            return None
        sheet = self.state.current_sheet_name
        if sheet not in names:
            sheet = names[0]
            self.state.current_sheet_name = sheet
        cached = self._sheet_grid_cache.get(sheet)
        if cached is not None:
            return cached
        if excel.workbook is not None:
            grid = excel.workbook.load_grid(sheet)
        else:
            grid = sheet_grid_from_table(
                excel.headers,
                excel.rows,
                name=sheet,
            )
        if grid is not None:
            self._sheet_grid_cache[sheet] = grid
        return grid
