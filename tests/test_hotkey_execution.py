"""ホットキー起点の実行フロー検証。"""

from __future__ import annotations

import threading
import unittest
from unittest.mock import MagicMock, patch

from src.app_controller import AppController
from src.domain.models import WindowTarget
from src.domain.nav_parse import parse_nav_line
from src.domain.trigger_parse import parse_hotkey
from src.infra import win_keyboard
from src.infra.hotkey_listener import HotkeyListener
from src.services.input_engine import InputEngine


class TestHotkeyListenerExecution(unittest.TestCase):
    """RegisterHotKey → コールバック。"""

    @patch("src.infra.hotkey_listener.user32.UnregisterHotKey")
    @patch("src.infra.hotkey_listener.user32.RegisterHotKey", return_value=1)
    def test_enabled_callback_invoked(
        self,
        _register: MagicMock,
        _unregister: MagicMock,
    ) -> None:
        fired: list[str] = []

        def on_hotkey() -> None:
            fired.append("run")

        listener = HotkeyListener(
            parse_hotkey("Ctrl+Shift+I"),
            on_hotkey,
            is_enabled=lambda: True,
        )
        listener._on_hotkey()
        self.assertEqual(fired, ["run"])

    @patch("src.infra.hotkey_listener.user32.UnregisterHotKey")
    @patch("src.infra.hotkey_listener.user32.RegisterHotKey", return_value=1)
    def test_disabled_callback_skipped(
        self,
        _register: MagicMock,
        _unregister: MagicMock,
    ) -> None:
        fired: list[str] = []

        listener = HotkeyListener(
            parse_hotkey("Ctrl+Shift+I"),
            lambda: fired.append("run"),
            is_enabled=lambda: False,
        )
        if listener._is_enabled():
            listener._on_hotkey()
        self.assertEqual(fired, [])


class TestAppControllerHotkeyExecution(unittest.TestCase):
    """AppController: ホットキー発火 → InputEngine 実行。"""

    def setUp(self) -> None:
        self.controller = AppController()
        self.controller.set_self_hwnd(0x00DEAD)
        self.controller.state.commands = [
            "[Tab],[Alt+Tab*2]",
            "[Ctrl+Win+Right*2]",
        ]
        self.controller.state.command_interval_ms = 0
        self.controller._recalc_scope()

    @patch("src.app_controller.win_window.activate")
    @patch("src.app_controller.win_window.make_target")
    @patch("src.app_controller.win_window.is_foreground", return_value=True)
    @patch("src.app_controller.win_window.is_valid_target", return_value=True)
    @patch("src.app_controller.win_window.get_foreground_hwnd", return_value=12345)
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    def test_handle_hotkey_fired_executes_commands(
        self,
        mock_execute: MagicMock,
        _sleep: MagicMock,
        _clipboard: MagicMock,
        _fg: MagicMock,
        _valid: MagicMock,
        _is_fg: MagicMock,
        mock_make_target: MagicMock,
        _activate: MagicMock,
    ) -> None:
        mock_make_target.return_value = WindowTarget(12345, "Target")
        self.controller._handle_hotkey_fired()
        thread = self.controller._engine._thread
        self.assertIsNotNone(thread)
        thread.join(timeout=5)
        self.assertFalse(self.controller.state.is_inputting)
        pressed = [call.args[0] for call in mock_execute.call_args_list]
        self.assertEqual(
            pressed,
            ["tab", "chord:alt|tab|tab", "chord:ctrl+win|right|right"],
        )

    @patch("src.app_controller.win_window.get_foreground_hwnd", return_value=None)
    def test_handle_hotkey_fired_without_foreground_target(
        self,
        _fg: MagicMock,
    ) -> None:
        self.controller._handle_hotkey_fired()
        self.assertFalse(self.controller.state.is_inputting)
        self.assertIsNotNone(self.controller.pending_error)


class TestHotkeyCommandSendInput(unittest.TestCase):
    """コマンド内ホットキー *N → SendInput シーケンス。"""

    def _capture_press_nav(
        self,
        line: str,
        *,
        system: bool = False,
    ) -> list[tuple[int, bool]]:
        events: list[tuple[int, bool]] = []

        def hook(count, ptr, size):
            for index in range(count):
                inp = ptr[index]
                is_up = bool(inp.ki.dwFlags & win_keyboard.KEYEVENTF_KEYUP)
                events.append((inp.ki.wVk, is_up))
            return count

        token = parse_nav_line(line)[0]
        with patch.object(win_keyboard.user32, "SendInput", side_effect=hook):
            if system:
                win_keyboard.press_system_hotkey_token(token, restore_hwnd=None)
            else:
                win_keyboard.press_nav_token(token)
        return events

    def test_alt_tab_repeat_holds_alt(self) -> None:
        events = self._capture_press_nav("[Alt+Tab*3]")
        alt_downs = [
            index
            for index, (vk, is_up) in enumerate(events)
            if vk == win_keyboard.VK_LMENU and not is_up
        ]
        tab_downs = [
            vk
            for vk, is_up in events
            if vk == win_keyboard.VK_TAB and not is_up
        ]
        self.assertEqual(len(alt_downs), 1)
        self.assertEqual(len(tab_downs), 3)

    @patch("src.infra.win_virtual_desktop.move_virtual_desktop", return_value=2)
    def test_ctrl_win_right_repeat_holds_modifiers(self, move_mock: MagicMock) -> None:
        token = parse_nav_line("[Ctrl+Win+Right*2]")[0]
        win_keyboard.press_system_hotkey_token(token, restore_hwnd=0xBEEF)
        move_mock.assert_called_once_with("right", 2)

    @patch("src.infra.win_keyboard._restore_foreground")
    @patch("src.infra.win_virtual_desktop.move_virtual_desktop", return_value=2)
    def test_virtual_desktop_nav_skips_foreground_restore(
        self,
        _move: MagicMock,
        restore: MagicMock,
    ) -> None:
        win_keyboard.press_system_hotkey_token(
            "chord:ctrl+win|right|right",
            restore_hwnd=0xBEEF,
        )
        restore.assert_not_called()

    def test_is_virtual_desktop_nav_spec(self) -> None:
        self.assertTrue(
            win_keyboard.is_virtual_desktop_nav_spec("ctrl+win+right")
        )
        self.assertFalse(
            win_keyboard.is_virtual_desktop_nav_spec("ctrl+win+d")
        )

    def test_four_key_combo_holds_three_modifiers(self) -> None:
        events = self._capture_press_nav("[Ctrl+Alt+Shift+Tab*3]")
        self._assert_modifiers_held(
            events,
            mod_vks=[
                win_keyboard.VK_LCONTROL,
                win_keyboard.VK_LMENU,
                win_keyboard.VK_LSHIFT,
            ],
            key_vk=win_keyboard.VK_TAB,
            repeat=3,
        )

    def _assert_modifiers_held(
        self,
        events: list[tuple[int, bool]],
        *,
        mod_vks: list[int],
        key_vk: int,
        repeat: int,
    ) -> None:
        mod_downs = {vk: 0 for vk in mod_vks}
        key_downs = 0
        for vk, is_up in events:
            if is_up:
                continue
            if vk in mod_downs:
                mod_downs[vk] += 1
            elif vk == key_vk:
                key_downs += 1
        for vk in mod_vks:
            self.assertEqual(mod_downs[vk], 1, f"modifier {vk} down count")
        self.assertEqual(key_downs, repeat)
        first_key_down = next(
            index for index, (vk, is_up) in enumerate(events) if vk == key_vk and not is_up
        )
        last_key_up = max(
            index for index, (vk, is_up) in enumerate(events) if vk == key_vk and is_up
        )
        for index, (vk, is_up) in enumerate(events):
            if first_key_down < index < last_key_up and vk in mod_vks:
                self.assertFalse(is_up, "modifier must stay down between key repeats")


class TestInputEngineHotkeyFlow(unittest.TestCase):
    """InputEngine がホットキーコマンド列を順次実行する。"""

    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_window")
    def test_engine_runs_hotkey_tokens_in_order(
        self,
        mock_window: MagicMock,
        mock_execute: MagicMock,
        _sleep: MagicMock,
        _clipboard: MagicMock,
    ) -> None:
        from src.domain.models import InputStep

        done = MagicMock()
        engine = InputEngine(on_complete=done)
        tokens = parse_nav_line("[Tab],[Alt+Tab*2]")
        steps = [InputStep(order=1, tokens=tokens)]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 0)
        engine._thread.join(timeout=5)
        self.assertEqual(
            [call.args[0] for call in mock_execute.call_args_list],
            tokens,
        )
        done.assert_called_once()

    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_window")
    def test_engine_uses_system_hotkey_for_ctrl_win_right(
        self,
        mock_window: MagicMock,
        mock_execute: MagicMock,
        _sleep: MagicMock,
        _clipboard: MagicMock,
    ) -> None:
        from src.domain.models import InputStep

        done = MagicMock()
        engine = InputEngine(on_complete=done)
        tokens = parse_nav_line("[Ctrl+Win+Right*2]")
        steps = [InputStep(order=1, tokens=tokens)]
        target = WindowTarget(99, "Test")
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 99
        engine.start(steps, target, 0)
        engine._thread.join(timeout=5)
        mock_execute.assert_called_once()
        call = mock_execute.call_args
        self.assertEqual(call.args[0], tokens[0])
        self.assertEqual(call.args[1].restore_hwnd, 99)
        self.assertEqual(call.args[1].target_hwnd, 99)
        self.assertIsNotNone(call.kwargs.get("ui_invoke"))
        done.assert_called_once()

    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_window")
    def test_engine_dispatches_system_hotkey_on_ui_thread(
        self,
        mock_window: MagicMock,
        _sleep: MagicMock,
        _clipboard: MagicMock,
    ) -> None:
        from src.domain.models import InputStep
        from src.services import input_router

        invoked_on: list[str] = []

        def invoke(fn) -> None:
            invoked_on.append(threading.current_thread().name)
            fn()

        done = MagicMock()
        engine = InputEngine(on_complete=done)
        engine.set_ui_thread_invoke(invoke)
        tokens = parse_nav_line("[Ctrl+Win+Right*2]")
        steps = [InputStep(order=1, tokens=tokens)]
        target = WindowTarget(99, "Test")
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        with patch.object(
            input_router,
            "execute_token",
            wraps=input_router.execute_token,
        ) as mock_execute:
            with patch(
                "src.services.input_router._execute_win_token",
            ) as win_exec:
                engine.start(steps, target, 0)
                engine._thread.join(timeout=5)
                mock_execute.assert_called_once()
                win_exec.assert_called_once()
        self.assertEqual(len(invoked_on), 1)
        done.assert_called_once()


if __name__ == "__main__":
    unittest.main()
