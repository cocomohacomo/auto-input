"""AppController の一部: 設定の読込・保存、シナリオの取り込み・書き出し、設定画面の反映。

AppController（src/app_controller.py）が継承する。状態は AppController.__init__ が用意する
（self.state・self._engine など）。docs/CODE_REVIEW.md R-31。
"""

from __future__ import annotations

from src.controller import nav_lists
from src.domain.flow_control import normalize_max_skip_count
from src.domain.scope import invalid_command_orders
from src.domain.trigger_parse import DEFAULT_HOTKEY, hotkey_error
from src.infra import fs_safe, setting_store
from src.infra.setting_schema import OPTION_FIELDS
from src.messages import CONFIG_SAVE_ERROR, invalid_commands_loaded_message


class SettingsMixin:
    """設定の読込・保存、シナリオの取り込み・書き出し、設定画面の反映。"""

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
                options={name: getattr(self.state, name) for name in OPTION_FIELDS},
            )
            return None
        except OSError as exc:
            reason = fs_safe.access_error_reason(exc)
            if reason:
                return f"{CONFIG_SAVE_ERROR}{reason}。（{exc}）"
            return f"{CONFIG_SAVE_ERROR} ({exc})"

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

    def import_scenario_text(
        self,
        text: str,
        *,
        source_path: str | None = None,
    ) -> str | None:
        """検証後に config.json を上書きし、画面状態へ反映する。"""
        if self.state.is_inputting:
            return "実行中はシナリオを読み込めません。"
        settings, error = setting_store.validate_scenario_text(text)
        if error or settings is None:
            return error or "シナリオファイルの形式ではありません。"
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
        if self.state.excel_path.strip():
            self._restore_data_file()
        else:
            self.state.status_message = "シナリオを読み込みました。"
            self.notify_change()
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
        options: dict[str, object] | None = None,
        hardware_key_step_delay_ms: int | None = None,
        flow_interval_ms: int | None = None,
    ) -> str | None:
        """設定ダイアログからの適用。シナリオ名が不正ならメッセージ。"""
        from src.domain.empty_data_policy import normalize_on_empty_data
        from src.infra.app_log import configure, normalize_log_level, write
        from src.infra.hardware_keyboard import normalize_step_delay_ms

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

    def _autosave(self) -> None:
        err = self.try_save()
        if not err:
            self._autosave_error_shown = None
            return
        # 保存できないフォルダ（アクセス権が無いなど）では編集のたびに失敗する。
        # 同じ失敗は 1 回だけ画面で知らせ、あとはステータスバーに出す。
        if err == getattr(self, "_autosave_error_shown", None):
            self.state.status_message = err
            return
        self._autosave_error_shown = err
        self.pending_error = err
