"""AppController の一部: 実行の開始・停止、開始ホットキー、実行中の通知と終了処理。

AppController（src/app_controller.py）が継承する。状態は AppController.__init__ が用意する
（self.state・self._engine など）。docs/CODE_REVIEW.md R-31。
"""

from __future__ import annotations

import functools
import threading
from typing import Callable

from src.controller.host import ControllerHost
from src.controller import nav_lists
from src.domain.models import ExecutionContext
from src.domain.nav_parse import (
    is_current_sheet_token,
    is_valid_sheet_name,
    resolve_dynamic_sheet_name,
)
from src.domain.scope import (
    active_commands,
    build_flow_steps,
    find_invalid_command,
    flow_requires_cell_data,
    flow_requires_column_data,
    flow_requires_current_row,
    flow_requires_current_sheet,
    referenced_data_ids,
    referenced_data_sheets,
)
from src.domain.trigger_parse import (
    HotkeyFormatError,
    HotkeySpec,
    hotkey_description,
    parse_hotkey,
    parse_hotkey_strict,
)
from src.infra import process_elevation, win_keyboard, win_window
from src.infra.hotkey_listener import HotkeyListener
from src.controller.status_view import StatusView, build_status_view
from src.messages import (
    BATCH_RUN_FINISHED,
    CELL_REF_NO_SHEET,
    COMMAND_NOT_SET,
    CURRENT_SHEET_NOT_SELECTED,
    DATA_NOT_READY,
    DRY_RUN_FINISHED,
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
    NOT_INPUT_READY,
    NO_EXECUTION_TARGET,
    NO_FOREGROUND_TARGET,
    NO_INPUT_DESKTOP,
    RECORD_BLOCKED_RUNNING,
    RECORD_EMPTY,
    RECORD_START_FAILED,
    RUN_BLOCKED_RECORDING,
    STATUS_PAUSED,
    STATUS_RUNNING,
    STATUS_STOPPED,
    STATUS_WAITING,
    TARGET_ELEVATED,
    TARGET_NOT_FOUND,
    invalid_command_message,
    invalid_sheet_name_message,
    missing_data_id_message,
    missing_sheet_message,
)
from src.services.input_engine import UI_INVOKE_TIMEOUT_SEC
from src.infra.debug_log import debug_log


class RunControlMixin(ControllerHost):
    """実行の開始・停止、開始ホットキー、実行中の通知と終了処理。"""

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

    def _restart_hotkey_listener(self) -> str | None:
        """ホットキーを再登録する。失敗時は説明を返す。

        古い監視が終わりきらない場合は参照を残し、次の再登録・終了時に
        もう一度止める（そのスレッドが登録を持ったままだと新しい登録は失敗する）。
        """
        previous = self._hotkey_listener
        if previous.is_running and not previous.stop():
            self._stale_hotkey_listeners.append(previous)
        self._stop_stale_hotkey_listeners()
        self._hotkey_listener = self._new_hotkey_listener()
        if not self.state.is_trigger_armed:
            return None
        if self._hotkey_listener.start():
            return None
        if self._stale_hotkey_listeners:
            return HOTKEY_PREVIOUS_STILL_RUNNING
        return HOTKEY_REGISTER_FAILED

    def _new_hotkey_listener(self) -> HotkeyListener:
        """開始・停止・一時停止のホットキー監視を作る（停止・一時停止は空なら使わない）。"""
        trigger = parse_hotkey(self.state.trigger_command)
        extra: list[tuple[HotkeySpec, Callable[[], None]]] = []
        for text, callback in (
            (self.state.stop_hotkey, self._on_stop_hotkey),
            (self.state.pause_hotkey, self._on_pause_hotkey),
        ):
            if not text:
                continue
            try:
                spec = parse_hotkey_strict(text)
            except HotkeyFormatError:
                continue
            if spec == trigger:
                # 開始と同じキーは登録しない（開始が優先）。
                continue
            extra.append((spec, functools.partial(self._schedule_main, callback)))
        return HotkeyListener(
            trigger,
            self._on_hotkey_fired,
            is_enabled=self._trigger_enabled,
            extra_hotkeys=extra,
        )

    def _on_stop_hotkey(self) -> None:
        """停止キー（A1）: 実行・連続実行・記録を止める。"""
        if self.state.is_recording:
            self.stop_recording()
            return
        if self.state.is_inputting:
            self.state.batch_mode = False
            self.stop_input()

    def _on_pause_hotkey(self) -> None:
        """一時停止キー（A1）: 実行中なら一時停止 ⇔ 再開（ステップ実行では次のフローへ）。"""
        if not self.state.is_inputting:
            return
        release: list[int] = []
        try:
            spec = parse_hotkey_strict(self.state.pause_hotkey)
            release = win_keyboard.physical_vks_for_trigger(spec.modifiers, spec.vk)
        except HotkeyFormatError:
            pass
        paused = self._engine.toggle_pause(release_vks=release)
        self.state.is_paused = paused
        self.state.status_message = STATUS_PAUSED if paused else STATUS_RUNNING
        self.notify_change()

    def start_recording(self) -> str | None:
        """操作の記録を始める（C1）。始められないときは説明。"""
        if self.state.is_inputting:
            return RECORD_BLOCKED_RUNNING
        if self.state.is_recording:
            return None
        from src.infra.input_recorder import InputRecorder

        ignore: set[int] = set()
        for text in (self.state.stop_hotkey, self.state.pause_hotkey):
            try:
                ignore.add(parse_hotkey_strict(text).vk)
            except HotkeyFormatError:
                pass
        recorder = InputRecorder(ignore_vks=ignore)
        if not recorder.start():
            recorder.stop()
            return RECORD_START_FAILED
        self._recorder = recorder
        self.state.is_recording = True
        self.notify_change()
        return None

    def stop_recording(self) -> int | None:
        """記録を終え、記録した操作をフローとして入れる。入れたフローの位置（0 始まり）。"""
        recorder = self._recorder
        self._recorder = None
        self.state.is_recording = False
        if recorder is None:
            self.notify_change()
            return None
        from datetime import datetime

        from src.domain.recording import recording_to_line

        line = recording_to_line(recorder.stop())
        if not line:
            self.state.status_message = RECORD_EMPTY
            self.notify_change()
            return None
        commands = self.state.commands
        empty = [index for index, command in enumerate(commands) if not command.strip()]
        if empty:
            row = empty[0]
        else:
            inserted = self.insert_flow_after(len(commands) - 1)
            row = inserted if inserted is not None else len(commands) - 1
        self.set_command(row, line)
        self.set_label(row, datetime.now().strftime("記録 %H:%M"))
        self.state.status_message = f"記録した操作をフロー{row + 1} に入れました"
        self.notify_change()
        return row

    def _record_row_result(self, status: str, message: str) -> None:
        """行ごとの結果を残す（A5）。ログにも書く。"""
        from src.infra.app_log import write

        if self.state.excel is None or self._dry_running:
            return
        self.state.row_results[self._run_row_index] = (status, message)
        write("info", "row.result", row=self._run_row_index + 1, status=status, message=message)

    def failed_rows(self) -> list[int]:
        """エラー・中断で終わった行（0 始まり、昇順）。"""
        return sorted(
            row for row, (status, _message) in self.state.row_results.items() if status in ("error", "stopped")
        )

    def go_to_first_failed_row(self) -> bool:
        """失敗した最初の行をカレント行にする（そこから再開する）。"""
        rows = self.failed_rows()
        if not rows or self.state.is_inputting:
            return False
        self.state.current_row_index = rows[0]
        self.state.status_message = f"行 {rows[0] + 1}（前回: 失敗）から再開できます"
        self.notify_change()
        return True

    def set_run_options(
        self,
        *,
        batch_mode: bool | None = None,
        batch_end_row: int | None | object = ...,
        step_mode: bool | None = None,
        dry_run: bool | None = None,
    ) -> None:
        """連続実行・ステップ実行・送らずに試す（次の開始から効く）。"""
        if self.state.is_inputting:
            return
        if batch_mode is not None:
            self.state.batch_mode = bool(batch_mode)
        if batch_end_row is not ...:
            self.state.batch_end_row = batch_end_row  # type: ignore[assignment]
        if step_mode is not None:
            self.state.step_mode = bool(step_mode)
        if dry_run is not None:
            self.state.dry_run = bool(dry_run)
        self.notify_change()

    def run_from_flow(self, row_index: int) -> None:
        """次の開始を、このフローから始める（C2。1 回だけ）。"""
        if self.state.is_inputting:
            return
        self.state.start_flow_index = max(0, row_index)
        self.state.status_message = f"次の開始はフロー{row_index + 1} から"
        self.notify_change()

    def _continue_batch(self) -> None:
        """連続実行: 次の行を同じ入力先で始める（B3）。"""
        if not self.state.batch_mode or self.state.is_inputting:
            return
        # 完了の知らせは実行スレッドの後始末（修飾キーの解放・クリップボードの復元）より先に届く。
        # 終わりきるのを待ってから次の行を始める（待たないと「実行中」で止まる）。
        self._engine.join(timeout=5.0)
        error = self.start_input()
        if error:
            self.state.batch_mode = False
            self.pending_error = f"連続実行を止めました: {error}"
            self.state.status_message = error
            self.notify_change()

    def _batch_should_continue(self, advanced: bool) -> bool:
        excel = self.state.excel
        if not (self.state.batch_mode and advanced and excel and excel.rows):
            return False
        end = self.state.batch_end_row
        return end is None or self.state.current_row_index <= end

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
            ime_off_on_start=self.state.ime_off_on_start,
            restore_clipboard=self.state.restore_clipboard,
            dry_run=self.state.dry_run,
            step_mode=self.state.step_mode,
            start_flow_index=self._start_step_index(),
            error_screenshot_dir=self._error_screenshot_dir(),
        )

    def _start_step_index(self) -> int:
        """「ここから実行」のフロー番号 → 実行順の位置（実行対象の手前の空フローは数えない）。"""
        target = self.state.start_flow_index
        if target <= 0:
            return 0
        try:
            steps = build_flow_steps(
                self.state.commands,
                self.state.flow_controls,
                exec_count=self.state.execution_flow_count,
            )
        except ValueError:
            return 0
        for index, step in enumerate(steps):
            if step.order >= target + 1:
                return index
        return 0

    def _error_screenshot_dir(self) -> str:
        if not self.state.error_screenshot:
            return ""
        from src.paths import config_path

        return str(config_path().parent / "errors")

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
        if self.state.is_recording:
            return RUN_BLOCKED_RECORDING
        commands = self._active_commands()
        if not commands:
            return COMMAND_NOT_SET
        invalid = find_invalid_command(commands)
        if invalid is not None:
            order, result = invalid
            return invalid_command_message(order, result)
        from src.domain.loop_control import start_inside_loop_error

        loop_start = start_inside_loop_error(
            self.state.commands,
            self.state.start_flow_index,
            exec_count=self.state.execution_flow_count,
        )
        if loop_start:
            return loop_start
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
            if not win_window.get_foreground_hwnd():
                # 前面が何も無い = ロック画面・UAC の確認画面など、別のデスクトップが出ている。
                return NO_INPUT_DESKTOP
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
        if process_elevation.input_blocked_by_elevation(hwnd):
            from src.infra.app_log import write

            write("warning", "scenario.target_elevated")
            return TARGET_ELEVATED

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
        self._run_row_index = self.state.current_row_index
        self._dry_running = self.state.dry_run
        if self._dry_running:
            # 送らずに試すときは、行を進めない。
            self._auto_advance_row = False
        context = self._build_execution_context()
        self.state.start_flow_index = 0
        self.state.is_paused = False
        self.state.is_inputting = True
        self.state.processing_flow_order = steps[min(context.start_flow_index, len(steps) - 1)].order
        self.state.status_message = STATUS_RUNNING
        from src.infra.app_log import write, write_exception

        try:
            write("info", "scenario.start", flows=len(steps))
            self.notify_change()
            trigger = parse_hotkey(self.state.trigger_command)
            started = self._engine.start(
                steps,
                target,
                self.state.command_interval_ms,
                context,
                release_vks=win_keyboard.physical_vks_for_trigger(
                    trigger.modifiers,
                    trigger.vk,
                ),
                max_skip_count=self.state.max_skip_count,
            )
        except Exception as exc:  # noqa: BLE001 - 開始の失敗は画面に出し、ログにも残す
            write_exception("error", "scenario.start_failed", exc, with_traceback=True)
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

    def status_view(self) -> StatusView:
        """ステータスバーの表示（状態・開始/停止の方法・対象範囲）。"""
        state = self.state
        message = state.status_message.strip()
        routine = {"", STATUS_WAITING, "実行中", self._waiting_status_message()}
        invalid = [] if state.is_inputting else [index + 1 for index in sorted(self.invalid_flow_errors())]
        reason = None if state.is_inputting else self.input_block_reason()
        row_text = self.data_row_label_text()
        return build_status_view(
            is_inputting=state.is_inputting,
            running_message=message,
            processing_flow=state.processing_flow_order,
            flow_count=state.execution_flow_count,
            hotkey=hotkey_description(state.trigger_command),
            block_reason=reason,
            invalid_flows=invalid,
            data_not_ready_reason=DATA_NOT_READY,
            command_not_set_reason=COMMAND_NOT_SET,
            last_message="" if message in routine or message == reason else message,
            row_text="" if row_text in ("行: -", "セル参照") else row_text.split("（")[0],
            stop_on_user_input=state.stop_on_user_input,
            stop_hotkey=state.stop_hotkey,
            pause_hotkey=state.pause_hotkey,
            paused=self._engine.is_paused,
            run_modes=self.run_modes_text(),
            failed_rows=len(self.failed_rows()),
            recording=state.is_recording,
        )

    def run_modes_text(self) -> str:
        """有効な実行の段取り（連続・ステップ・試行・ここから）を短く。"""
        parts = []
        if self.state.dry_run:
            parts.append("送らずに試す")
        if self.state.batch_mode:
            end = self.state.batch_end_row
            parts.append("連続" if end is None else f"連続: 行 {end + 1} まで")
        if self.state.step_mode:
            parts.append("ステップ")
        if self.state.start_flow_index > 0:
            parts.append(f"フロー{self.state.start_flow_index + 1} から")
        return "・".join(parts)

    def trigger_status_label(self) -> str:
        if self.state.is_inputting:
            return "実行中"
        reason = self.input_block_reason()
        if reason:
            return reason
        if self.state.is_trigger_armed:
            return self._waiting_status_message()
        return STATUS_STOPPED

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
            self.state.is_paused = False
            self.state.processing_flow_order = 0
            self._record_row_result("complete", "")
            if self._dry_running:
                self._dry_running = False
                self.state.status_message = DRY_RUN_FINISHED
                self.pending_finish_notice = ("送らずに試す", self._engine.last_dry_run_summary, "info")
                self.notify_change()
                return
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
                if self._batch_should_continue(advanced=True):
                    self.state.status_message = f"連続実行中: 行 {self.state.current_row_index + 1} へ"
                    self.notify_change()
                    self._schedule_main(self._continue_batch)
                    return
            if self.state.batch_mode:
                self.state.batch_mode = False
                self.state.status_message = BATCH_RUN_FINISHED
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
            self.state.is_paused = False
            self.state.processing_flow_order = 0
            self.state.batch_mode = False
            self._dry_running = False
            self._record_row_result("ended", text)
            self.state.status_message = text
            self._queue_finish_notice(FINISH_NOTIFY_ENDED_TITLE, text, "info")
            self.notify_change()

        self._schedule_main(apply)

    def _on_input_error(self, message: str) -> None:
        from src.infra.app_log import write

        write("error", "scenario.error", message=message)

        def apply() -> None:
            self.state.is_inputting = False
            self.state.is_paused = False
            self.state.processing_flow_order = 0
            self.state.batch_mode = False
            self._dry_running = False
            self._record_row_result("error", message)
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
            self.state.is_paused = False
            self.state.processing_flow_order = 0
            self.state.batch_mode = False
            self._dry_running = False
            self._record_row_result("stopped", (reason or "").strip())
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
