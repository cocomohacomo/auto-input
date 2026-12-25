"""コントローラの mixin が互いに使う属性・メソッドの型（型チェック専用）。

AppController は FlowEditingMixin・DataSessionMixin・RunControlMixin・HotkeyMixin・RecordingMixin・
SettingsMixin を合わせて作る。
mixin は単独では相手の属性やメソッドを知らないので、型チェッカーには `self.state` などが見えない。
ここで「合わせた後に在るもの」を宣言し、各 mixin はこれを継承する。実行時は何も足さない
（TYPE_CHECKING の中だけ）。定義と型が食い違うと、型チェックが知らせる。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.controller.app_state import AppState
    from src.domain.image_template import ImageTemplate
    from src.domain.models import ExecutionContext, SheetGrid
    from src.infra.hotkey_listener import HotkeyListener
    from src.infra.input_recorder import InputRecorder
    from src.services.input_engine import InputEngine


class ControllerHost:
    if TYPE_CHECKING:
        # AppController.__init__ で作る
        state: AppState
        pending_error: str | None
        # (表題, 本文, 種類) 種類: info / warning / error
        pending_finish_notice: tuple[str, str, str] | None
        _engine: InputEngine
        _self_hwnd: int | None
        _main_thread_runner: Callable[[Callable[[], None]], None] | None
        _background_save: bool
        _autosave_error_shown: str | None
        _closing: bool
        _sheet_grid_cache: dict[str, SheetGrid]
        _busy_token: int
        _data_load_token: int
        _data_load_waiters: list[Callable[[str | None], None]]
        _hotkey_listener: HotkeyListener
        _stale_hotkey_listeners: list[HotkeyListener]
        _recorder: InputRecorder | None

        # AppController
        def notify_change(self) -> None: ...
        def _schedule_main(
            self,
            callback: Callable[[], None],
            *,
            key: object | None = None,
            important: bool = False,
        ) -> None: ...
        def _sync_nav_suggestions(self) -> None: ...
        def _recalc_scope(self) -> None: ...

        # FlowEditingMixin
        def image_template_map(self) -> dict[str, ImageTemplate]: ...
        def insert_flow_after(self, row_index: int) -> int | None: ...
        def invalid_flow_errors(self) -> dict[int, str]: ...
        def set_command(self, row_index: int, value: str) -> None: ...
        def set_label(self, row_index: int, value: str) -> None: ...
        def _apply_field_migration(self) -> None: ...

        # DataSessionMixin
        def data_row_label_text(self) -> str: ...
        def _release_excel(self) -> None: ...
        def _restore_data_file(self, on_done: Callable[[str | None], None] | None = None) -> bool: ...

        # RunControlMixin
        def _build_execution_context(self) -> ExecutionContext: ...
        def _active_commands(self) -> list[str]: ...
        def stop_input(self) -> None: ...
        def _on_hotkey_fired(self) -> None: ...
        def _trigger_enabled(self) -> bool: ...
        def _waiting_status_message(self) -> str: ...

        # HotkeyMixin
        def _note_hotkey_error(self, error: str | None) -> None: ...
        def _restart_hotkey_listener(self) -> str | None: ...
        def apply_hotkey(self) -> None: ...

        # RecordingMixin
        def stop_recording(self) -> int | None: ...

        # SettingsMixin
        def _autosave(self) -> None: ...
