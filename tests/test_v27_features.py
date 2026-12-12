"""v2.7 で追加した機能（A1〜C5・C1）のテスト。"""

from __future__ import annotations

import json
import pathlib
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

from src.domain.flow_control import (
    ON_MATCH_NEXT_ROW,
    SOURCE_DATA_COLUMN,
    FlowControl,
    flow_control_from_dict,
    flow_control_to_dict,
    format_flow_control_summary,
)
from src.domain.models import ExcelData, ExecutionContext, InputStep, WindowTarget
from src.domain.nav_parse import action_parts, normalize_nav_line, parse_nav_line, validate_nav_line
from src.services.input_engine import InputEngine


# --- 操作コマンドの書き方（A2・A3・B1・B2・B5） ---


class TestActionCommands(unittest.TestCase):
    def test_normalizes_to_canonical_form(self) -> None:
        cases = {
            "[ime:OFF]": "[IME:off]",
            "[Click:10,20,Right]": "[Click:10,20,right]",
            "[Click:10,20,left]": "[Click:10,20]",
            '[window:"メモ帳"]': '[Window:"メモ帳"]',
            '[Run:"C:\\a b\\x.exe","-n"]': '[Run:"C:\\a b\\x.exe","-n"]',
            '[WaitWindow:"保存, 完了",3000]': '[WaitWindow:"保存, 完了",3000]',
            "[WaitImageGone:btn1]": "[WaitImageGone:btn1]",
            "[Scroll:-3],[Move:5,5],[Drag:1,2,3,4]": "[Scroll:-3],[Move:5,5],[Drag:1,2,3,4]",
            "[Save:値1],[Load:値1]": "[Save:値1],[Load:値1]",
            '[Window:"a ""b"""]': '[Window:"a ""b"""]',
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(normalize_nav_line(text), expected)

    def test_quoted_title_keeps_commas_and_quotes(self) -> None:
        name, args = action_parts(parse_nav_line('[Window:"a ""b"", c"]')[0])
        self.assertEqual((name, args), ("window", ['a "b", c']))

    def test_errors_explain_the_form(self) -> None:
        for text, fragment in (
            ("[Click:1]", "[Click:x,y]"),
            ("[Scroll:0]", "0 は不可"),
            ("[Save:a b]", "[Save:名前]"),
            ("[IME:maybe]", "[IME:on]"),
            ("[WaitWindow:x,abc]", "待つ時間"),
            ('[Window:"abc]', "引用符"),
        ):
            with self.subTest(text=text):
                result = validate_nav_line(text)
                self.assertFalse(result.ok)
                self.assertIn(fragment, result.error_message)

    def test_catalog_entries_are_valid(self) -> None:
        from src.domain.nav_catalog import NAV_COMMAND_CATALOG

        new = [item for item in NAV_COMMAND_CATALOG if item.category in ("ウィンドウ", "マウス")]
        self.assertGreaterEqual(len(new), 10)
        for item in new:
            self.assertEqual(normalize_nav_line(item.token), item.token)


# --- 記録（C1） ---


class TestRecording(unittest.TestCase):
    def test_events_become_commands(self) -> None:
        from src.domain import key_names
        from src.domain.recording import RecordedEvent as E
        from src.domain.recording import recording_to_line

        def vk(name: str) -> int:
            return {"ctrl": 0xA2, "alt": 0xA4, "shift": 0xA0}.get(name) or key_names.lookup_key(name).vk

        note = "無題 - メモ帳"
        events = [
            E(0.0, "key", vk("a"), window_title=note),
            E(0.05, "key", vk("a"), up=True),
            E(0.1, "key", vk("b"), window_title=note),
            E(0.2, "key", vk("ctrl")),
            E(0.25, "key", vk("s"), window_title=note),
            E(0.3, "key", vk("s"), up=True),
            E(0.35, "key", vk("ctrl"), up=True),
            E(1.5, "key", vk("tab"), window_title=note),
            E(1.6, "key", vk("tab"), window_title=note),
            E(2.0, "click", x=10, y=20, window_title="Book1 - Excel"),
            E(2.2, "click", x=11, y=20, window_title="Book1 - Excel"),
            E(3.0, "wheel", delta=-1),
            E(3.05, "wheel", delta=-2),
            E(3.5, "click", button="right", x=5, y=6, window_title="Book1 - Excel"),
        ]
        self.assertEqual(
            recording_to_line(events),
            '[Window:"メモ帳"],["ab",key],[Ctrl+S],[1200],[Tab*2],'
            '[Window:"Excel"],[Click:10,20,double],[800],[Scroll:-3],[Click:5,6,right]',
        )

    def test_modifier_only_tap_and_empty(self) -> None:
        from src.domain.recording import RecordedEvent as E
        from src.domain.recording import recording_to_line

        self.assertEqual(recording_to_line([]), "")
        self.assertEqual(recording_to_line([E(0, "key", 0xA4), E(0.1, "key", 0xA4, up=True)]), "[Alt]")

    def test_controller_puts_recording_into_empty_flow(self) -> None:
        from src.domain.recording import RecordedEvent as E

        controller = _controller()
        recorder = MagicMock()
        recorder.start.return_value = True
        recorder.stop.return_value = [E(0, "click", x=1, y=2, window_title="App")]
        with patch("src.infra.input_recorder.InputRecorder", return_value=recorder):
            self.assertIsNone(controller.start_recording())
            self.assertTrue(controller.state.is_recording)
            self.assertIsNotNone(controller.input_block_reason())
            row = controller.stop_recording()
        self.assertEqual(row, 0)
        self.assertEqual(controller.state.commands[0], '[Window:"App"],[Click:1,2]')
        self.assertFalse(controller.state.is_recording)

    def test_failed_hook_shutdown_keeps_recording_active(self) -> None:
        controller = _controller()
        recorder = MagicMock()
        recorder.start.return_value = True
        recorder.stop.side_effect = RuntimeError("hook still active")
        with patch("src.infra.input_recorder.InputRecorder", return_value=recorder):
            self.assertIsNone(controller.start_recording())
            with self.assertRaisesRegex(RuntimeError, "hook still active"):
                controller.stop_recording()
        self.assertTrue(controller.state.is_recording)
        self.assertIs(controller._recorder, recorder)


    def test_input_recorder_caps_event_memory_and_reports_overflow(self) -> None:
        from src.domain.recording import RecordedEvent
        from src.infra.input_recorder import InputRecorder

        recorder = InputRecorder()
        with patch("src.infra.input_recorder.MAX_RECORDED_EVENTS", 1):
            recorder._add(RecordedEvent(0.0, "key", 0x41))
            recorder._add(RecordedEvent(0.1, "key", 0x42))
        self.assertEqual(len(recorder.events), 1)
        self.assertTrue(recorder.overflowed)


class TestInputRecorderLifecycle(unittest.TestCase):
    def test_successful_stop_unhooks_both_hooks(self) -> None:
        from src.infra import input_recorder

        recorder = input_recorder.InputRecorder()
        with (
            patch.object(input_recorder.kernel32, "GetCurrentThreadId", return_value=123),
            patch.object(input_recorder.user32, "PeekMessageW", return_value=1),
            patch.object(input_recorder.user32, "SetWindowsHookExW", side_effect=[11, 22]),
            patch.object(input_recorder.user32, "GetMessageW", return_value=0),
            patch.object(input_recorder.user32, "UnhookWindowsHookEx", return_value=1) as unhook,
        ):
            self.assertTrue(recorder.start())
            recorder.stop()
        self.assertEqual(unhook.call_count, 2)
        self.assertTrue(recorder._stopped.is_set())

    def test_partial_hook_setup_is_cleaned_up(self) -> None:
        from src.infra import input_recorder

        recorder = input_recorder.InputRecorder()
        with (
            patch.object(input_recorder.kernel32, "GetCurrentThreadId", return_value=123),
            patch.object(input_recorder.user32, "PeekMessageW", return_value=1),
            patch.object(input_recorder.user32, "SetWindowsHookExW", side_effect=[11, 0]),
            patch.object(input_recorder.user32, "UnhookWindowsHookEx", return_value=1) as unhook,
        ):
            self.assertFalse(recorder.start())
            recorder.stop()
        unhook.assert_called_once_with(11)

    def test_unhook_failure_is_not_reported_as_stopped(self) -> None:
        from src.infra import input_recorder

        recorder = input_recorder.InputRecorder()
        with (
            patch.object(input_recorder.kernel32, "GetCurrentThreadId", return_value=123),
            patch.object(input_recorder.user32, "PeekMessageW", return_value=1),
            patch.object(input_recorder.user32, "SetWindowsHookExW", side_effect=[11, 22]),
            patch.object(input_recorder.user32, "GetMessageW", return_value=0),
            patch.object(input_recorder.user32, "UnhookWindowsHookEx", return_value=0),
        ):
            self.assertTrue(recorder.start())
            with self.assertRaisesRegex(RuntimeError, "解除を確認"):
                recorder.stop()


# --- ホットキー（A1） ---


class TestExtraHotkeys(unittest.TestCase):
    def test_extra_hotkeys_registered_and_dispatched(self) -> None:
        from src.domain.trigger_parse import parse_hotkey
        from src.infra import hotkey_listener

        fired: list[str] = []
        listener = hotkey_listener.HotkeyListener(
            parse_hotkey("Ctrl+Shift+I"),
            lambda: fired.append("start"),
            is_enabled=lambda: False,
            extra_hotkeys=[(parse_hotkey("Ctrl+Alt+F12"), lambda: fired.append("stop"))],
        )
        calls: list[int] = []
        with patch.object(
            hotkey_listener.user32,
            "RegisterHotKey",
            side_effect=lambda _h, hotkey_id, _m, _vk: calls.append(hotkey_id) or (hotkey_id == 1),
        ), patch.object(hotkey_listener.user32, "UnregisterHotKey"):
            self.assertTrue(listener._register())
        self.assertEqual(calls, [1, 2])
        self.assertEqual(len(listener.extra_failed), 1)
        listener._dispatch_extra(2)
        self.assertEqual(fired, ["stop"])  # 開始が無効でも停止は届く

    def test_controller_stop_and_pause_hotkeys(self) -> None:
        controller = _controller()
        controller.state.is_inputting = True
        controller.state.batch_mode = True
        with patch.object(controller._engine, "toggle_pause", return_value=True):
            controller._on_pause_hotkey()
        self.assertTrue(controller.state.is_paused)
        with patch.object(controller, "stop_input") as stop:
            controller._on_stop_hotkey()
        stop.assert_called_once()
        self.assertFalse(controller.state.batch_mode)


# --- エンジン（A2〜A4・B1・B2・B4・B5・C2〜C4） ---


def _run_engine(tokens_by_flow, context=None, *, controls=None, until_paused=False, setup=None):
    """エンジンを Windows 無しで動かし、(結果, 送ったトークン, 送った文字, モック) を返す。"""
    outcome: dict[str, object] = {}
    sent_tokens: list[str] = []
    sent_text: list[str] = []
    done = threading.Event()

    def finish(kind):
        def callback(message=None):
            outcome[kind] = message
            done.set()

        return callback

    engine = InputEngine(
        on_complete=finish("complete"),
        on_ended=finish("ended"),
        on_error=finish("error"),
        on_stopped=finish("stopped"),
        on_notice=lambda message: outcome.setdefault("notices", []).append(message),
    )
    steps = [
        InputStep(order=index + 1, tokens=parse_nav_line(line), flow_control=(controls or {}).get(index))
        for index, line in enumerate(tokens_by_flow)
    ]
    mocks = {
        "window": patch("src.services.input_engine.win_window"),
        "clipboard": patch("src.services.input_engine.win_clipboard"),
        "sleep": patch("src.services.input_engine.time.sleep"),
        "execute": patch("src.services.input_router.execute_token", side_effect=lambda t, *a, **k: sent_tokens.append(t)),
        "send_text": patch("src.services.input_router.send_text", side_effect=lambda v, *a, **k: sent_text.append(v)),
        # 使う側（実行エンジン）の名前を差し替える。
        "actions": patch("src.services.input_engine.win_actions"),
    }
    started = {name: mock.start() for name, mock in mocks.items()}
    try:
        started["window"].is_foreground.return_value = True
        started["window"].is_own_process_window.return_value = False
        started["window"].get_foreground_hwnd.return_value = 7
        started["clipboard"].get_text.return_value = "クリップ"
        started["actions"].ActionError = RuntimeError
        started["actions"].window_point.side_effect = lambda _h, x, y: (100 + x, 200 + y)
        started["actions"].wait_until.side_effect = lambda condition, **_k: condition()
        started["actions"].save_screenshot.return_value = pathlib.Path("/tmp/x/e.png")
        if setup is not None:
            setup(started)
        engine.start(steps, WindowTarget(7, "T"), 0, context or ExecutionContext(image_templates={}))
        if until_paused:
            for _ in range(200):
                if engine.is_paused:
                    break
                threading.Event().wait(0.01)
            outcome["paused_after"] = list(sent_tokens)
            engine.toggle_pause()
        done.wait(5)
        engine.join(5)
    finally:
        for mock in mocks.values():
            mock.stop()
    return outcome, sent_tokens, sent_text, started


class TestEngineActions(unittest.TestCase):
    def test_mouse_and_window_actions_use_window_relative_points(self) -> None:
        outcome, _tokens, _text, mocks = _run_engine(
            ['[Click:10,20,double],[Move:1,2],[Drag:1,1,5,5],[Scroll:-3],[Window:"メモ帳"],[Run:"x.exe"],[IME:off]']
        )
        actions = mocks["actions"]
        self.assertIn("complete", outcome)
        actions.click.assert_called_once_with(110, 220, "double")
        actions.move_to.assert_called_once_with(101, 202)
        actions.drag.assert_called_once_with(101, 201, 105, 205)
        actions.scroll.assert_called_once_with(-3)
        actions.activate_window.assert_called_once_with("メモ帳")
        actions.run_program.assert_called_once_with("x.exe", "")
        actions.set_ime_open.assert_called_once()

    def test_save_and_load(self) -> None:
        outcome, _tokens, text, _mocks = _run_engine(["[Save:a],[Tab],[Load:a]"])
        self.assertIn("complete", outcome)
        self.assertEqual(text, ["クリップ"])

    def test_load_without_save_is_an_error(self) -> None:
        outcome, *_ = _run_engine(["[Load:x]"])
        self.assertIn("[Save:x]", str(outcome.get("error")))

    def test_wait_window_timeout_is_an_error(self) -> None:
        def setup(mocks):
            mocks["actions"].foreground_title_contains.return_value = False

        with patch("src.services.input_engine.InputEngine._follow_foreground"):
            outcome, _t, _x, mocks = _run_engine(['[WaitWindow:"保存",100]'], setup=setup)
        self.assertIn("前面に来ませんでした", str(outcome.get("error")))

    def test_dry_run_sends_nothing_and_summarizes(self) -> None:
        context = ExecutionContext(image_templates={}, dry_run=True)
        engine_outcome, tokens, text, mocks = _run_engine(['[Tab],[Ctrl+C],[Click:1,1],["abc"]'], context)
        self.assertIn("complete", engine_outcome)
        self.assertEqual(tokens, [])
        self.assertEqual(text, [])
        mocks["actions"].click.assert_not_called()

    def test_start_flow_index_and_step_mode(self) -> None:
        context = ExecutionContext(image_templates={}, start_flow_index=1, step_mode=True)
        outcome, tokens, _text, _mocks = _run_engine(["[Esc]", "[Tab]", "[Enter]"], context, until_paused=True)
        self.assertEqual(outcome["paused_after"], ["tab"])  # フロー2 から始まり、フロー2 の後で止まる
        self.assertEqual(tokens, ["tab", "enter"])
        self.assertIn("complete", outcome)

    def test_data_column_condition_skips_row(self) -> None:
        excel = ExcelData(headers=["a", "b"], rows=[["x", ""]])
        context = ExecutionContext(image_templates={}, excel=excel)
        control = FlowControl(enabled=True, source=SOURCE_DATA_COLUMN, operator="empty", data_column=2, on_match=ON_MATCH_NEXT_ROW)
        outcome, tokens, *_ = _run_engine(["[Tab]", "[Enter]"], context, controls={0: control})
        self.assertEqual(tokens, [])
        self.assertIsNone(outcome["complete"])  # 「完了」として行が進む
        self.assertTrue(any("飛ばしました" in n for n in outcome["notices"]))

    def test_restore_clipboard(self) -> None:
        context = ExecutionContext(image_templates={}, restore_clipboard=True)
        _outcome, _tokens, _text, mocks = _run_engine(["[Tab]"], context)
        mocks["clipboard"].set_text.assert_called_once_with("クリップ")

    def test_error_screenshot_path_in_message(self) -> None:
        context = ExecutionContext(image_templates={}, error_screenshot_dir="/tmp/x")
        with patch("src.services.input_engine.InputEngine._run_command_action", side_effect=ValueError("失敗")):
            outcome, *_ = _run_engine(["[Click:1,1]"], context)
        self.assertIn("e.png", str(outcome["error"]))


class TestPause(unittest.TestCase):
    def test_toggle_pause_only_while_running(self) -> None:
        engine = InputEngine()
        self.assertFalse(engine.toggle_pause())
        self.assertFalse(engine.is_paused)


# --- フロー制御の拡張（B4） ---


class TestFlowControlDataColumn(unittest.TestCase):
    def test_round_trip_and_summary(self) -> None:
        control = FlowControl(enabled=True, source=SOURCE_DATA_COLUMN, operator="empty", data_column=5, on_match=ON_MATCH_NEXT_ROW)
        restored = flow_control_from_dict(flow_control_to_dict(control))
        self.assertEqual(restored, control.normalized())
        self.assertEqual(format_flow_control_summary(control), "列5: 空 → この行を飛ばす")

    def test_old_dict_defaults_column(self) -> None:
        self.assertEqual(flow_control_from_dict({"enabled": True}).data_column, 1)


# --- 設定（A1・A2・A4・C4・C5） ---


class TestSettingsOptions(unittest.TestCase):
    def test_defaults_when_missing_and_round_trip(self) -> None:
        from src.infra import setting_store

        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "config.json"
            with patch.object(setting_store, "config_path", return_value=path):
                setting_store.reset_cache()
                path.write_text(json.dumps({"version": 3, "flows": []}), encoding="utf-8")
                loaded = setting_store.load_settings()
                self.assertEqual((loaded.stop_hotkey, loaded.pause_hotkey), ("Ctrl+Alt+F12", "Ctrl+Alt+F11"))
                self.assertTrue(loaded.error_screenshot)
                setting_store.save_settings(
                    "", "Ctrl+Shift+I", 100, ["[Tab]"],
                    options={"stop_hotkey": "", "ime_off_on_start": True, "recent_scenarios": ["a.json", "a.json", "b.json"]},
                )
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(data["stop_hotkey"], "")
                self.assertTrue(data["ime_off_on_start"])
                self.assertEqual(data["recent_scenarios"], ["a.json", "b.json"])
                setting_store.save_settings("", "Ctrl+Shift+I", 100, ["[Tab]"])
                self.assertTrue(json.loads(path.read_text(encoding="utf-8"))["ime_off_on_start"])
                setting_store.reset_cache()

    def test_invalid_hotkey_falls_back(self) -> None:
        from src.infra.setting_schema import normalize_options

        self.assertEqual(normalize_options({"pause_hotkey": "Zzz+Q"})["pause_hotkey"], "Ctrl+Alt+F11")

    def test_recent_scenarios_kept_on_import_and_ordered(self) -> None:
        controller = _controller()
        controller.remember_scenario("a.json")
        controller.remember_scenario("b.json")
        controller.remember_scenario("a.json")
        self.assertEqual(controller.state.recent_scenarios, ["a.json", "b.json"])
        from src.infra import setting_store

        text = setting_store.scenario_json_text()
        self.assertIsNone(controller.import_scenario_text(text))
        self.assertEqual(controller.state.recent_scenarios, ["a.json", "b.json"])
        controller.forget_scenario("b.json")
        self.assertEqual(controller.state.recent_scenarios, ["a.json"])


# --- 行ごとの結果と連続実行（A5・B3） ---


class TestRowResultsAndBatch(unittest.TestCase):
    def test_results_failed_rows_and_resume(self) -> None:
        controller = _controller(rows=3)
        controller.state.commands = ["[Tab]"]
        controller._recalc_scope()
        controller._run_row_index = 1
        controller._on_input_error("だめ")
        controller._run_row_index = 2
        controller._on_input_stopped("FAILSAFE")
        self.assertEqual(controller.failed_rows(), [1, 2])
        self.assertTrue(controller.go_to_first_failed_row())
        self.assertEqual(controller.state.current_row_index, 1)
        self.assertIn("前回: エラー", controller.data_row_label_text())
        self.assertEqual(controller.status_view().action, "failed_row")

    def test_batch_continues_until_last_row(self) -> None:
        controller = _controller(rows=3)
        controller.set_run_options(batch_mode=True)
        starts: list[int] = []
        with patch.object(controller, "start_input", side_effect=lambda: starts.append(controller.state.current_row_index)):
            controller._run_row_index = 0
            controller._on_input_complete()
            controller._run_row_index = 1
            controller._on_input_complete()
            controller._run_row_index = 2
            controller._on_input_complete()
        self.assertEqual(starts, [1, 2])
        self.assertFalse(controller.state.batch_mode)
        self.assertEqual({row for row, (status, _m) in controller.state.row_results.items() if status == "complete"}, {0, 1, 2})

    def test_batch_stops_on_error(self) -> None:
        controller = _controller(rows=3)
        controller.set_run_options(batch_mode=True)
        controller._on_input_error("x")
        self.assertFalse(controller.state.batch_mode)

    def test_run_from_flow_and_modes_text(self) -> None:
        controller = _controller()
        controller.state.commands = ["[Tab]", "[Enter]", "[Esc]"]
        controller._recalc_scope()
        controller.run_from_flow(1)
        controller.set_run_options(dry_run=True, step_mode=True)
        self.assertEqual(controller._start_step_index(), 1)
        self.assertIn("フロー2 から", controller.run_modes_text())
        self.assertIn("送らずに試す", controller.run_modes_text())


def _controller(*, rows: int = 0):
    from src.app_controller import AppController
    from src.infra import setting_store

    folder = tempfile.mkdtemp()
    patcher = patch.object(setting_store, "config_path", return_value=pathlib.Path(folder) / "config.json")
    patcher.start()
    setting_store.reset_cache()
    controller = AppController()
    controller._main_thread_runner = None
    if rows:
        controller.state.excel = ExcelData(headers=["a"], rows=[[str(i)] for i in range(rows)])
    unittest.TestCase().addCleanup(patcher.stop)
    _PATCHERS.append(patcher)
    return controller


_PATCHERS: list = []


def tearDownModule() -> None:  # noqa: N802
    for patcher in _PATCHERS:
        patcher.stop()


if __name__ == "__main__":
    unittest.main()
