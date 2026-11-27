"""行操作 [CurrentRow…] の規則（Q-03）と、[Repeat] 中のジャンプのテスト。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.app_controller import AppController
from src.domain.flow_control import ON_MATCH_ABORT, ON_MATCH_SKIP_TO, FlowControl
from src.domain.models import ExcelData, ExecutionContext, WindowTarget
from src.domain.nav_catalog import build_catalog
from src.domain.nav_parse import parse_nav_line
from src.domain.scope import build_flow_steps
from src.infra import setting_store
from src.messages import DATA_NOT_READY
from src.services.input_engine import InputEngine


def run_scenario(
    commands: list[str],
    controls: list[FlowControl] | None = None,
    *,
    rows: int = 5,
    start_row: int = 0,
    max_skip: int | None = 10,
) -> tuple[list[str], tuple[str, str | None] | None, int]:
    """エンジンを実行し、(送った操作の記録, 終了区分, 終了後の行 1 始まり) を返す。"""
    log: list[str] = []
    end: dict[str, tuple[str, str | None]] = {}
    engine = InputEngine(
        on_complete=lambda m: end.setdefault("end", ("complete", m)),
        on_error=lambda m: end.setdefault("end", ("error", m)),
        on_stopped=lambda m: end.setdefault("end", ("stopped", m)),
        on_current_row=lambda i: log.append(f"row->{i + 1}"),
    )
    engine._press_token = lambda t, **_k: log.append(t)  # type: ignore[method-assign]
    engine._sleep_ms = lambda _ms: None  # type: ignore[method-assign]
    engine._abort_check = lambda: None  # type: ignore[method-assign]
    engine._transmit_data_value = (  # type: ignore[method-assign]
        lambda _token, value: log.append(f"send:{value}")
    )
    context = ExecutionContext(
        image_templates={},
        excel=ExcelData(
            headers=["v"],
            rows=[[f"r{i + 1}"] for i in range(rows)],
        ),
        current_row_index=start_row,
    )
    steps = build_flow_steps(commands, controls)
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
        engine._run(steps, WindowTarget(1, "t"), 0, context, max_skip)
    return log, end.get("end"), context.current_row_index + 1


class TestRowEdge(unittest.TestCase):
    """データの端を越える行操作は、実行を終える（同じ行を送り直さない）。"""

    def test_down_past_last_row_ends_without_duplicate(self) -> None:
        log, end, row = run_scenario(
            ["[Repeat:7],[Table:1],[CurrentRowDown:1],[EndRepeat]"],
        )
        sends = [item for item in log if item.startswith("send:")]
        self.assertEqual(sends, ["send:r1", "send:r2", "send:r3", "send:r4", "send:r5"])
        self.assertEqual(end, ("complete", "終了（フロー1: 最終行を越えたため）"))
        self.assertEqual(row, 5)

    def test_down_by_more_than_remaining_rows_does_not_move(self) -> None:
        log, end, row = run_scenario(["[CurrentRowDown:3]"], start_row=3)
        self.assertEqual(row, 4)
        self.assertNotIn("row->5", log)
        assert end is not None
        self.assertIn("最終行", end[1] or "")

    def test_up_past_first_row_ends(self) -> None:
        _log, end, row = run_scenario(["[Table:1],[CurrentRowUp:1]"])
        self.assertEqual(row, 1)
        assert end is not None
        self.assertEqual(end[0], "complete")
        self.assertIn("先頭行", end[1] or "")

    def test_set_out_of_range_is_error(self) -> None:
        _log, end, _row = run_scenario(["[CurrentRowSet:9]"])
        assert end is not None
        self.assertEqual(end[0], "error")


class TestJumpInsideRepeat(unittest.TestCase):
    """[Repeat] の途中でジャンプすると、繰り返しの状態は捨てられる。"""

    def test_backward_skip_restarts_repeat_from_first_iteration(self) -> None:
        log, end, _row = run_scenario(
            ["[Enter]", "[Repeat:3],[Tab],[Skip:1],[EndRepeat]"],
            max_skip=2,
        )
        # フロー2 に戻るたびに [Repeat:3] の 1 回目から始まる（回数は引き継がない）。
        self.assertEqual(log, ["enter", "tab", "enter", "tab", "enter", "tab"])
        self.assertEqual(end, ("error", "スキップ回数の上限に達しました"))

    def test_forward_skip_abandons_remaining_iterations(self) -> None:
        log, end, _row = run_scenario(
            ["[Repeat:3],[Tab],[Skip:3],[EndRepeat]", "[Space]", "[Enter]"],
        )
        self.assertEqual(log, ["tab", "enter"])
        self.assertEqual(end, ("complete", None))

    def test_flow_control_abort_keeps_row_at_matched_row(self) -> None:
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="r3",
            on_match=ON_MATCH_ABORT,
        )
        log, end, row = run_scenario(
            ["[Repeat:5],[Table:1],[CurrentRowDown:1],[EndRepeat]"],
            [control],
        )
        self.assertEqual(
            [item for item in log if item.startswith("send:")],
            ["send:r1", "send:r2"],
        )
        self.assertEqual(row, 3)
        assert end is not None
        self.assertEqual(end[0], "complete")

    def test_flow_control_skip_leaves_row_at_skipped_row(self) -> None:
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="r2",
            on_match=ON_MATCH_SKIP_TO,
            target_flow=2,
        )
        log, end, row = run_scenario(
            ["[Repeat:5],[Table:1],[CurrentRowDown:1],[EndRepeat]", "[Enter]"],
            [control],
        )
        self.assertEqual(log, ["send:r1", "row->2", "enter"])
        self.assertEqual(row, 2)
        self.assertEqual(end, ("complete", None))


class _ControllerCase(unittest.TestCase):
    def setUp(self) -> None:
        setting_store.reset_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.patcher = patch(
            "src.infra.setting_store.config_path",
            return_value=Path(self.tmp.name) / "config.json",
        )
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        setting_store.reset_cache()
        self.tmp.cleanup()

    def controller(self, commands: list[str], *, rows: int = 5) -> AppController:
        controller = AppController()
        controller.state.commands = list(commands)
        controller._recalc_scope()
        if rows:
            controller.state.excel = ExcelData(
                headers=["v"],
                rows=[[f"r{i + 1}"] for i in range(rows)],
            )
        return controller

    def start(self, controller: AppController) -> None:
        with (
            patch.object(controller, "_resolve_target_hwnd", return_value=1),
            patch(
                "src.app_controller.win_window.is_valid_target",
                return_value=True,
            ),
            patch(
                "src.app_controller.win_window.is_foreground",
                return_value=True,
            ),
            patch(
                "src.app_controller.win_window.make_target",
                return_value=MagicMock(),
            ),
            patch.object(controller._engine, "start", return_value=True),
        ):
            self.assertIsNone(controller.start_input())


class TestControllerRowPolicy(_ControllerCase):
    """完了時の自動行送りと、実行前チェック。"""

    def test_row_operation_needs_data_rows(self) -> None:
        controller = self.controller(["[CurrentRowDown:1]"], rows=0)
        self.assertEqual(controller.input_block_reason(), DATA_NOT_READY)

    def test_without_row_operation_row_advances(self) -> None:
        controller = self.controller(["[Table:1]"])
        self.start(controller)
        controller._on_input_complete(None)
        self.assertEqual(controller.state.current_row_index, 1)

    def test_with_row_operation_row_does_not_auto_advance(self) -> None:
        controller = self.controller(
            ["[Repeat:3],[Table:1],[CurrentRowDown:1],[EndRepeat]"],
        )
        self.start(controller)
        # 実行中に行操作で行 4（index 3）まで進んだ
        controller._on_engine_current_row(3)
        controller._on_input_complete(None)
        # 以前はここで +1 され、行 4 を処理せずに次回が行 5 から始まっていた。
        self.assertEqual(controller.state.current_row_index, 3)
        self.assertFalse(controller.state.is_inputting)


class TestNestedNotation(unittest.TestCase):
    """[Table:[CurrentRow…]] は読込互換だけ。候補には出さない。"""

    def test_still_parses_as_two_tokens(self) -> None:
        self.assertEqual(
            parse_nav_line("[Table:[CurrentRowDown:1],2]"),
            ["currentrowdown:1", "table:2"],
        )

    def test_not_in_catalog(self) -> None:
        tokens = {item.token for item in build_catalog(data_column_count=2)}
        self.assertIn("[CurrentRowDown:1]", tokens)
        self.assertFalse(any(token.startswith("[Table:[") for token in tokens))


if __name__ == "__main__":
    unittest.main()
