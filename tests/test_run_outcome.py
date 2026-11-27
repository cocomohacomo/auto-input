"""実行の終わり方（終了区分）のテスト（Q-14）。

完了: 全フローを最後まで実行した → カレント行を進める
終了: [Stop] / フロー制御の終了条件 / 行操作が端を越えた → 行は進めない
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.app_controller import AppController
from src.domain.flow_control import (
    ON_MATCH_ABORT,
    FlowControl,
    format_flow_control_summary,
)
from src.domain.models import ExcelData, ExecutionContext, WindowTarget
from src.domain.scope import build_flow_steps
from src.infra import setting_store
from src.messages import (
    FINISH_NOTIFY_COMPLETE_TITLE,
    FINISH_NOTIFY_ENDED_TITLE,
    ended_by_stop_message,
    skip_notice_message,
)
from src.services.input_engine import InputEngine


def run_engine(
    commands: list[str],
    controls: list[FlowControl] | None = None,
) -> tuple[MagicMock, MagicMock, MagicMock]:
    """(on_complete, on_ended, on_notice) のモックを返す。"""
    complete, ended, notice = MagicMock(), MagicMock(), MagicMock()
    engine = InputEngine(on_complete=complete, on_ended=ended, on_notice=notice)
    engine._press_token = lambda *_a, **_k: None  # type: ignore[method-assign]
    engine._sleep_ms = lambda _ms: None  # type: ignore[method-assign]
    engine._abort_check = lambda: None  # type: ignore[method-assign]
    engine._transmit_data_value = lambda *_a: None  # type: ignore[method-assign]
    context = ExecutionContext(
        image_templates={},
        excel=ExcelData(headers=["v"], rows=[["stop"], ["x"]]),
    )
    with (
        patch("src.services.input_engine.win_window") as window,
        patch("src.services.input_engine.win_keyboard"),
        patch("src.infra.win_window_snap.set_snap_target_hwnd"),
        patch(
            "src.infra.hardware_keyboard.release_stuck_modifiers",
            return_value=[],
        ),
    ):
        window.is_foreground.return_value = True
        window.is_own_process_window.return_value = False
        window.get_foreground_hwnd.return_value = 1
        window.window_exists.return_value = True
        engine._run(build_flow_steps(commands, controls), WindowTarget(1, "t"), 0, context)
    return complete, ended, notice


class TestEngineOutcome(unittest.TestCase):
    def test_full_run_is_complete(self) -> None:
        complete, ended, _notice = run_engine(["[Tab]", "[Enter]"])
        complete.assert_called_once_with(None)
        ended.assert_not_called()

    def test_stop_is_ended_not_complete(self) -> None:
        complete, ended, _notice = run_engine(["[Tab]", "[Stop]", "[Enter]"])
        complete.assert_not_called()
        ended.assert_called_once_with(ended_by_stop_message(2))

    def test_flow_control_end_is_ended(self) -> None:
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="stop",
            on_match=ON_MATCH_ABORT,
        )
        complete, ended, _notice = run_engine(["[Table:1]"], [control])
        complete.assert_not_called()
        ended.assert_called_once()
        self.assertIn("フロー制御の条件が成立", ended.call_args.args[0])

    def test_row_edge_is_ended(self) -> None:
        complete, ended, _notice = run_engine(["[CurrentRowDown:5]"])
        complete.assert_not_called()
        self.assertIn("最終行を越えたため", ended.call_args.args[0])

    def test_skip_notice_does_not_say_complete(self) -> None:
        complete, _ended, notice = run_engine(["[Skip:3]", "[Tab]", "[Enter]"])
        complete.assert_called_once_with(None)
        messages = [c.args[0] for c in notice.call_args_list]
        self.assertIn(skip_notice_message(1, 3), messages)
        self.assertFalse(any("完了" in m for m in messages))

    def test_without_on_ended_falls_back_to_on_complete(self) -> None:
        complete = MagicMock()
        engine = InputEngine(on_complete=complete)
        engine._notify_ended("終了（フロー1: [Stop]）")
        complete.assert_called_once_with("終了（フロー1: [Stop]）")


class TestControllerOutcome(unittest.TestCase):
    def setUp(self) -> None:
        setting_store.reset_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.patcher = patch(
            "src.infra.setting_store.config_path",
            return_value=Path(self.tmp.name) / "config.json",
        )
        self.patcher.start()
        self.controller = AppController()
        self.controller.state.excel = ExcelData(
            headers=["v"],
            rows=[["a"], ["b"], ["c"]],
        )
        self.controller.state.notify_on_finish = True

    def tearDown(self) -> None:
        self.patcher.stop()
        setting_store.reset_cache()
        self.tmp.cleanup()

    def test_engine_is_wired_to_ended_handler(self) -> None:
        self.assertEqual(
            self.controller._engine._on_ended,
            self.controller._on_input_ended,
        )

    def test_complete_advances_and_titles_complete(self) -> None:
        self.controller.state.is_inputting = True
        self.controller._on_input_complete(None)
        self.assertEqual(self.controller.state.current_row_index, 1)
        assert self.controller.pending_finish_notice is not None
        self.assertEqual(
            self.controller.pending_finish_notice[0],
            FINISH_NOTIFY_COMPLETE_TITLE,
        )

    def test_ended_keeps_row_and_titles_ended(self) -> None:
        self.controller.state.is_inputting = True
        reason = ended_by_stop_message(2)
        self.controller._on_input_ended(reason)
        self.assertEqual(self.controller.state.current_row_index, 0)
        self.assertEqual(self.controller.state.status_message, reason)
        self.assertEqual(
            self.controller.pending_finish_notice,
            (FINISH_NOTIFY_ENDED_TITLE, reason, "info"),
        )
        self.assertIsNone(self.controller.pending_error)


class TestLabels(unittest.TestCase):
    def test_flow_control_summary_says_end(self) -> None:
        control = FlowControl(
            enabled=True,
            operator="empty",
            on_match=ON_MATCH_ABORT,
        )
        summary = format_flow_control_summary(control)
        self.assertTrue(summary.endswith("→ 終了"), summary)


if __name__ == "__main__":
    unittest.main()
