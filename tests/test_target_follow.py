"""入力先の追従（Q-11）・利用者操作での停止（Q-12）・フロー間隔（Q-20）のテスト。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.domain.models import ExecutionContext, WindowTarget
from src.domain.scope import build_flow_steps
from src.infra import physical_keys, setting_store
from src.messages import (
    NO_FOREGROUND_WINDOW,
    TARGET_IS_SELF,
    USER_INPUT_STOPPED,
)
from src.services.input_engine import InputEngine


class _Run:
    """エンジンを 1 回実行し、送った操作・待機・通知・終了を記録する。"""

    def __init__(
        self,
        commands: list[str],
        *,
        foreground: list[int] | None = None,
        own_process: set[int] | None = None,
        context: ExecutionContext | None = None,
        on_press=None,
    ) -> None:
        self.log: list[object] = []
        self.end: tuple[str, object] | None = None
        engine = InputEngine(
            on_complete=lambda m: self._finish("complete", m),
            on_ended=lambda m: self._finish("ended", m),
            on_error=lambda m: self._finish("error", m),
            on_stopped=lambda m: self._finish("stopped", m),
            on_notice=lambda m: self.log.append(f"notice:{m}"),
        )
        self.engine = engine

        def press(token, **_kwargs):
            self.log.append(f"{token}@{engine._target_hwnd(WindowTarget(1, ''))}")
            if on_press is not None:
                on_press(token)

        engine._press_token = press  # type: ignore[method-assign]
        engine._sleep_ms = lambda ms: self.log.append(ms) if ms else None  # type: ignore[method-assign]
        fg_values = list(foreground or [1])
        owned = own_process or set()

        def next_fg() -> int:
            return fg_values.pop(0) if len(fg_values) > 1 else fg_values[0]

        with (
            patch("src.services.input_engine.win_window") as window,
            patch("src.services.input_engine.win_keyboard") as keyboard,
            patch("src.infra.win_window_snap.set_snap_target_hwnd"),
            patch(
                "src.infra.hardware_keyboard.release_stuck_modifiers",
                return_value=[],
            ),
        ):
            keyboard.mouse_button_down.return_value = False
            window.is_foreground.return_value = True
            window.get_foreground_hwnd.side_effect = next_fg
            window.is_own_process_window.side_effect = lambda h: h in owned
            window.window_title.side_effect = lambda h: f"win{h}"
            self.keyboard = keyboard
            engine._run(
                build_flow_steps(commands),
                WindowTarget(1, "start"),
                0,
                context or ExecutionContext(image_templates={}),
            )

    def _finish(self, kind: str, message: object) -> None:
        if self.end is None:
            self.end = (kind, message)


class TestFollowForeground(unittest.TestCase):
    """入力先は、いま前面にあるウィンドウに追従する。"""

    def test_switch_is_followed_and_noticed(self) -> None:
        run = _Run(["[Alt+Tab],[Tab],[Enter]"], foreground=[1, 2, 2])
        presses = [item for item in run.log if isinstance(item, str) and "@" in item]
        self.assertEqual(
            presses,
            ["chord:alt|tab@1", "tab@2", "enter@2"],
        )
        self.assertIn("notice:入力先: win2", run.log)
        self.assertEqual(run.end, ("complete", None))

    def test_auto_input_itself_in_front_stops(self) -> None:
        run = _Run(["[Tab]", "[Enter]"], foreground=[1, 5], own_process={5})
        self.assertEqual(run.end, ("stopped", TARGET_IS_SELF))
        self.assertNotIn("enter@5", run.log)

    def test_no_foreground_waits_then_continues(self) -> None:
        run = _Run(["[Tab],[Enter]"], foreground=[1, 0, 0, 3])
        self.assertIn("enter@3", run.log)
        self.assertEqual(run.end, ("complete", None))

    def test_no_foreground_for_too_long_stops(self) -> None:
        run = _Run(["[Tab],[Enter]"], foreground=[1, 0])
        self.assertEqual(run.end, ("stopped", NO_FOREGROUND_WINDOW))

    def test_image_search_uses_current_window(self) -> None:
        engine = InputEngine()
        engine._current_hwnd = 2
        with patch("src.services.input_engine.win_window") as window:
            window.get_window_rect.return_value = (10, 20, 110, 220)
            rect = engine._match_rect(
                WindowTarget(1, "start", width=50, height=50),
                ExecutionContext(image_templates={}),
            )
        self.assertEqual(rect, (10, 20, 110, 220))


class TestStopOnUserInput(unittest.TestCase):
    """人の操作を検知したら止める（シナリオの切り替えでは止めない）。"""

    def setUp(self) -> None:
        self.context = ExecutionContext(image_templates={}, stop_on_user_input=True)

    def test_user_key_press_stops(self) -> None:
        run = _Run(
            ["[Tab],[Tab],[Enter]"],
            context=self.context,
            on_press=lambda token: physical_keys.note_user_key_down(),
        )
        self.assertEqual(run.end, ("stopped", USER_INPUT_STOPPED))
        self.assertEqual(
            [item for item in run.log if isinstance(item, str) and "@" in item],
            ["tab@1"],
        )

    def test_window_switch_by_scenario_does_not_stop(self) -> None:
        run = _Run(
            ["[Alt+Tab],[Tab]"],
            foreground=[1, 2, 2],
            context=self.context,
        )
        self.assertEqual(run.end, ("complete", None))

    def test_mouse_button_stops(self) -> None:
        engine_end: list[object] = []
        with patch("src.services.input_engine.win_keyboard") as keyboard:
            keyboard.mouse_button_down.return_value = True
            engine = InputEngine()
            engine._stop_on_user_input = True
            engine._user_key_baseline = physical_keys.user_key_down_count()
            with self.assertRaises(Exception) as ctx:
                engine._abort_check()
            engine_end.append(str(ctx.exception))
        self.assertEqual(engine_end, [USER_INPUT_STOPPED])

    def test_disabled_ignores_user_input(self) -> None:
        run = _Run(
            ["[Tab],[Enter]"],
            on_press=lambda token: physical_keys.note_user_key_down(),
        )
        self.assertEqual(run.end, ("complete", None))

    def test_injected_keys_are_not_counted(self) -> None:
        before = physical_keys.user_key_down_count()
        info = physical_keys.KBDLLHOOKSTRUCT(
            vkCode=0x41,
            flags=physical_keys.LLKHF_INJECTED,
        )
        import ctypes

        with patch.object(physical_keys.user32, "CallNextHookEx", return_value=0):
            physical_keys._on_hook(0, 0x100, ctypes.addressof(info))
            self.assertEqual(physical_keys.user_key_down_count(), before)
            human = physical_keys.KBDLLHOOKSTRUCT(vkCode=0x41, flags=0)
            physical_keys._on_hook(0, 0x100, ctypes.addressof(human))
        self.assertEqual(physical_keys.user_key_down_count(), before + 1)
        physical_keys.clear()


class TestFlowInterval(unittest.TestCase):
    """フロー間隔はコマンド間隔とは別。フローとフローの間にだけ入る。"""

    def run_flows(self, commands: list[str], flow_ms: int) -> list[object]:
        context = ExecutionContext(image_templates={}, flow_interval_ms=flow_ms)
        return _Run(commands, context=context).log

    def test_between_flows_only(self) -> None:
        log = self.run_flows(["[Tab]", "[Enter]", "[Space]"], 300)
        self.assertEqual(log, ["tab@1", 300, "enter@1", 300, "space@1"])

    def test_zero_keeps_previous_behaviour(self) -> None:
        log = self.run_flows(["[Tab]", "[Enter]"], 0)
        self.assertEqual(log, ["tab@1", "enter@1"])

    def test_added_to_trailing_and_leading_delay(self) -> None:
        log = self.run_flows(["[Tab],[200]", "[100],[Enter]"], 300)
        self.assertEqual(log, ["tab@1", 200, 300, 100, "enter@1"])

    def test_applies_after_jump(self) -> None:
        log = self.run_flows(["[Skip:3]", "[Tab]", "[Enter]"], 300)
        presses_and_waits = [item for item in log if not str(item).startswith("notice:")]
        self.assertEqual(presses_and_waits, [300, "enter@1"])

    def test_command_interval_is_separate(self) -> None:
        context = ExecutionContext(image_templates={}, flow_interval_ms=300)
        run = _Run(["[Tab],[Enter]", "[Space]"], context=context)
        # _run の第 3 引数（コマンド間隔）は 0。フロー内は待たず、フロー間だけ 300。
        self.assertEqual(run.log, ["tab@1", "enter@1", 300, "space@1"])


class TestSettings(unittest.TestCase):
    def setUp(self) -> None:
        setting_store.reset_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "config.json"
        self.patcher = patch(
            "src.infra.setting_store.config_path",
            return_value=self.cfg,
        )
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        setting_store.reset_cache()
        self.tmp.cleanup()

    def write(self, data: dict) -> None:
        self.cfg.write_text(json.dumps({"version": 3, **data}), encoding="utf-8")

    def test_flow_interval_defaults_to_zero(self) -> None:
        self.write({})
        self.assertEqual(setting_store.load_settings().flow_interval_ms, 0)

    def test_flow_interval_round_trip(self) -> None:
        self.write({"flow_interval_ms": 250, "command_interval_ms": 80})
        loaded = setting_store.load_settings()
        self.assertEqual(loaded.flow_interval_ms, 250)
        self.assertEqual(loaded.command_interval_ms, 80)
        setting_store.save_settings("", "Ctrl+Shift+I", 80, ["[Tab]"])
        saved = json.loads(self.cfg.read_text(encoding="utf-8"))
        self.assertEqual(saved["flow_interval_ms"], 250)

    def test_legacy_focus_loss_key_is_read_as_user_input_stop(self) -> None:
        self.write({"pause_on_focus_loss": True})
        self.assertTrue(setting_store.load_settings().stop_on_user_input)
        setting_store.save_settings("", "Ctrl+Shift+I", 100, ["[Tab]"])
        saved = json.loads(self.cfg.read_text(encoding="utf-8"))
        self.assertTrue(saved["stop_on_user_input"])
        self.assertNotIn("pause_on_focus_loss", saved)

    def test_controller_passes_flow_interval_to_engine(self) -> None:
        from src.app_controller import AppController

        self.write({"flow_interval_ms": 400})
        controller = AppController()
        self.assertEqual(controller.state.flow_interval_ms, 400)
        self.assertEqual(controller._build_execution_context().flow_interval_ms, 400)
        self.assertIsNone(
            controller.apply_settings(
                "Ctrl+Shift+I",
                100,
                10,
                False,
                False,
                "Scenario",
                flow_interval_ms=150,
            ),
        )
        self.assertEqual(controller.state.flow_interval_ms, 150)


if __name__ == "__main__":
    unittest.main()
