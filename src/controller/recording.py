"""AppController の一部: 操作の記録（C1）。記録した操作をフローとして入れる。

AppController（src/app_controller.py）が継承する。run_control.py から分けた（P2-16）。
"""

from __future__ import annotations

from src.controller.host import ControllerHost
from src.domain.trigger_parse import HotkeyFormatError, parse_hotkey_strict
from src.messages import RECORD_BLOCKED_RUNNING, RECORD_EMPTY, RECORD_START_FAILED


class RecordingMixin(ControllerHost):
    """操作の記録の開始・終了。"""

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
            try:
                recorder.stop()
            except Exception as exc:
                from src.infra.app_log import write_exception

                write_exception("error", "recorder.start_cleanup_failed", exc)
                # Hook cleanup could not be confirmed. Retain ownership so the
                # user can retry stop instead of losing the only thread handle.
                self._recorder = recorder
                self.state.is_recording = True
                self.state.status_message = (
                    "記録の開始に失敗し、フックの解除も確認できません。停止を再試行してください"
                )
                self.notify_change()
                return self.state.status_message
            return RECORD_START_FAILED
        self._recorder = recorder
        self.state.is_recording = True
        self.notify_change()
        return None

    def stop_recording(self) -> int | None:
        """記録を終え、記録した操作をフローとして入れる。入れたフローの位置（0 始まり）。"""
        recorder = self._recorder
        if recorder is None:
            self.state.is_recording = False
            self.notify_change()
            return None
        from datetime import datetime

        from src.domain.recording import recording_to_line

        # stop() がフック解除を確認できない場合は状態と参照を保持する。
        # UI上だけ停止済みに見せてフックを残すことを防ぐ。
        events = recorder.stop()
        overflowed = getattr(recorder, "overflowed", False) is True
        self._recorder = None
        self.state.is_recording = False
        line = recording_to_line(events)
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
        if overflowed:
            self.state.status_message += (
                "。記録上限に達したため、後半の操作は記録されていません"
            )
        self.notify_change()
        return row
