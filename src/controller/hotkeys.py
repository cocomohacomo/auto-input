"""AppController の一部: 開始・停止・一時停止のホットキーの登録と、押されたときの動き。

AppController（src/app_controller.py）が継承する。run_control.py から分けた（P2-16）。
"""

from __future__ import annotations

import functools
from typing import Callable

from src.controller.host import ControllerHost
from src.domain.trigger_parse import HotkeyFormatError, HotkeySpec, parse_hotkey, parse_hotkey_strict
from src.infra import win_keyboard
from src.infra.hotkey_listener import HotkeyListener
from src.messages import HOTKEY_PREVIOUS_STILL_RUNNING, HOTKEY_REGISTER_FAILED, STATUS_PAUSED, STATUS_RUNNING


class HotkeyMixin(ControllerHost):
    """ホットキー監視（HotkeyListener）の作り直しと、停止・一時停止キーの処理。"""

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
