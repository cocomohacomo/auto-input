"""アプリケーション状態とユースケース。"""

from __future__ import annotations

import threading

from typing import Callable

from src.controller.app_state import AppState
from src.domain.models import SheetGrid
from src.domain.nav_parse import set_nav_label_providers
from src.domain import nav_suggestions
from src.domain.scope import calc_execution_flow_count

from src.infra import setting_store
from src.infra.hotkey_listener import HotkeyListener
from src.services.input_engine import UI_INVOKE_TIMEOUT_SEC, InputEngine
from src.controller.data_session import DataSessionMixin
from src.controller.flow_editing import FlowEditingMixin
from src.controller.hotkeys import HotkeyMixin
from src.controller.recording import RecordingMixin
from src.controller.run_control import RunControlMixin
from src.controller.settings_io import SettingsMixin


class AppController(
    FlowEditingMixin,
    DataSessionMixin,
    RunControlMixin,
    HotkeyMixin,
    RecordingMixin,
    SettingsMixin,
):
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
            on_evaluated_value=self._on_evaluated_value,
            on_notice=self._on_execution_notice,
            on_warning=self._on_execution_warning,
            on_current_row=self._on_engine_current_row,
        )
        self._self_hwnd: int | None = None
        self._main_thread_runner: Callable[[Callable[[], None]], None] | None = None
        # 自動保存を裏スレッドで書くか（set_main_thread_runner で有効にする）。
        self._background_save = False
        self._autosave_error_shown: str | None = None
        self._closing = False
        self._sheet_grid_cache: dict[str, SheetGrid] = {}
        # 裏の処理（run_busy_task）・データの読み込みの通し番号。古い結果を捨てるのに使う。
        self._busy_token = 0
        self._data_load_token = 0
        self._data_load_waiters: list[Callable[[str | None], None]] = []
        # 停止を要求したが終わらなかったホットキー監視（Q-19）。
        self._stale_hotkey_listeners: list[HotkeyListener] = []
        # 完了時にカレント行を自動で次へ進めるか（実行開始時に決める）。
        self._auto_advance_row = True
        self._load_settings()
        self._run_row_index = 0
        self._dry_running = False
        self._recorder = None
        self._hotkey_listener = self._new_hotkey_listener()
        self._recalc_scope()
        self._sync_nav_suggestions()

    def _sync_nav_suggestions(self) -> None:
        nav_suggestions.set_data_column_provider(self.data_column_count)
        nav_suggestions.set_recent_tokens_provider(setting_store.get_recent_nav_tokens)
        nav_suggestions.set_sheet_names_provider(self.data_sheet_names)
        nav_suggestions.set_image_templates_provider(
            lambda: list(self.state.image_templates),
        )
        set_nav_label_providers(
            data_name=self._data_header_name,
            image_label=self._image_template_label,
        )

    def set_self_hwnd(self, hwnd: int) -> None:
        """自ウィンドウ HWND を登録する。"""
        self._self_hwnd = hwnd

    def notify_change(self) -> None:
        """View 更新を要求する。"""
        if self._on_change:
            self._on_change()

    def set_confirm_dialog(self, ask: Callable[[str, threading.Event], bool] | None) -> None:
        """[Confirm] で出す確認ダイアログ（UI スレッドで呼ばれ、OK なら True）を登録する。"""

        def post(callback: Callable[[], None]) -> None:
            if self._main_thread_runner is None:
                callback()
                return
            self._schedule_main(callback, important=True)

        self._engine.set_confirm_handler(post, ask)

    def set_main_thread_runner(
        self,
        runner: Callable[[Callable[[], None]], None],
    ) -> None:
        """フックスレッドから GUI スレッドへ処理を委譲する。"""
        self._main_thread_runner = runner
        self._engine.set_ui_thread_invoke(self._invoke_on_main_sync)
        # 画面から使うときは、編集のたびの保存で画面が止まらないよう裏で書く。
        self._enable_background_save()

    def _schedule_main(
        self,
        callback: Callable[[], None],
        *,
        key: object | None = None,
        important: bool = False,
    ) -> None:
        if self._closing:
            return
        if self._main_thread_runner:
            if key is not None:
                setattr(callback, "_dispatcher_key", key)
            if important:
                setattr(callback, "_dispatcher_important", True)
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

    def shutdown(self, *, skip_save: bool = False) -> None:
        """終了時処理（入力停止・ホットキー停止・必要なら保存）。"""
        recorder = self._recorder
        if recorder is not None:
            try:
                recorder.stop()
            except Exception as exc:  # noqa: BLE001 - hookが残る可能性がある間は終了しない
                from src.infra.app_log import write_exception

                write_exception("error", "recorder.shutdown_failed", exc)
                self.pending_error = (
                    "入力記録フックの終了を確認できませんでした。"
                    "記録を停止してから、もう一度終了してください。"
                )
                self.state.status_message = self.pending_error
                self.notify_change()
                return
            self._recorder = None
            self.state.is_recording = False
        # 録画フックの停止を確認してから終了状態へ移る。
        # 失敗時は _closing=False のままなので、UIから再試行できる。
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

    def status_bar_text(self) -> str:
        """左ペインステータスバー表示文言。"""
        if self.state.is_inputting:
            return self.state.status_message
        trigger = self.trigger_status_label()
        msg = self.state.status_message.strip()
        if msg and msg != trigger and msg != "待機中":
            return self.state.status_message
        return trigger

    def _recalc_scope(self) -> None:
        self.state.execution_flow_count = calc_execution_flow_count(
            self.state.commands,
        )
















































