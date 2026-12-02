"""回数を書かない [Loop]（上限なし）の書き方・実行・試行（v2.8.3）。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from src.domain.flow_control import ON_MATCH_SKIP_TO, FlowControl
from src.domain.models import ExcelData, ExecutionContext, WindowTarget
from src.domain.nav_catalog import build_catalog
from src.domain.nav_parse import (
    LOOP_UNLIMITED,
    format_nav_line,
    is_loop_count_token,
    is_unlimited_loop_token,
    loop_token_count,
    parse_nav_line,
    validate_nav_line,
)
from src.domain.scope import build_flow_steps, find_invalid_command
from src.services.engine_loops import DRY_RUN_UNLIMITED_LAPS
from src.services.input_engine import InputEngine


def run(
    commands: list[str],
    controls: list[FlowControl] | None = None,
    *,
    rows: int = 5,
    stop_after_tabs: int | None = None,
    dry_run: bool = False,
):
    """エンジンを実行し、(送った操作, 終了区分, お知らせ) を返す。"""
    log: list[str] = []
    notices: list[str] = []
    end: dict[str, tuple[str, str | None]] = {}
    engine = InputEngine(
        on_complete=lambda m: end.setdefault("end", ("complete", m)),
        on_error=lambda m: end.setdefault("end", ("error", m)),
        on_stopped=lambda m: end.setdefault("end", ("stopped", m)),
        on_notice=notices.append,
    )

    def press(token: str, **_kwargs) -> None:
        log.append(token)
        if stop_after_tabs is not None and log.count("tab") >= stop_after_tabs:
            engine._stop.set()  # 停止キーを押したのと同じ

    engine._press_token = press  # type: ignore[method-assign]
    engine._sleep_ms = lambda _ms: None  # type: ignore[method-assign]
    engine._transmit_data_value = lambda _token, value: log.append(f"send:{value}")  # type: ignore[method-assign]
    context = ExecutionContext(
        image_templates={},
        excel=ExcelData(headers=["v"], rows=[[f"r{i + 1}"] for i in range(rows)]),
        dry_run=dry_run,
    )
    steps = build_flow_steps(commands, controls)
    with (
        patch("src.services.input_engine.win_window") as window,
        patch("src.services.input_engine.win_keyboard"),
        patch("src.infra.win_window_snap.set_snap_target_hwnd"),
        patch("src.infra.hardware_keyboard.release_stuck_modifiers", return_value=[]),
    ):
        window.is_foreground.return_value = True
        window.is_own_process_window.return_value = False
        window.get_foreground_hwnd.return_value = 1
        window.window_exists.return_value = True
        engine._run(steps, WindowTarget(1, "t"), 0, context, None)
    return log, end.get("end"), notices


class TestNotation(unittest.TestCase):
    def test_parse_and_format(self) -> None:
        tokens = parse_nav_line("[Loop],[Tab],[EndLoop]")
        self.assertTrue(is_unlimited_loop_token(tokens[0]))
        self.assertTrue(is_loop_count_token(tokens[0]))
        self.assertEqual(loop_token_count(tokens[0]), LOOP_UNLIMITED)
        self.assertEqual(format_nav_line(tokens), "[Loop],[Tab],[EndLoop]")
        self.assertTrue(validate_nav_line("[loop],[Tab],[EndLoop]").ok)

    def test_numbered_loop_unchanged(self) -> None:
        self.assertEqual(loop_token_count(parse_nav_line("[Loop:3]")[0]), 3)
        self.assertFalse(validate_nav_line("[Loop:1000],[Tab],[EndLoop]").ok)

    def test_listed_in_palette(self) -> None:
        self.assertIn("[Loop]", [item.token for item in build_catalog()])


class TestValidation(unittest.TestCase):
    def _error(self, commands: list[str]) -> str | None:
        found = find_invalid_command(commands)
        return None if found is None else found[1].error_message

    def test_body_needs_an_action(self) -> None:
        self.assertIn("操作がありません", self._error(["[Loop],[EndLoop]"]) or "")
        self.assertIn("操作がありません", self._error(["[Loop],[500],[EndLoop]"]) or "")
        self.assertIn("操作がありません", self._error(["[Loop]", "[500]", "[EndLoop]"]) or "")
        self.assertIsNone(self._error(["[Loop],[Tab],[EndLoop]"]))
        self.assertIsNone(self._error(["[Loop]", "[Tab]", "[EndLoop]"]))
        self.assertIsNone(self._error(["[Loop],[Loop:2],[Tab],[EndLoop],[EndLoop]"]))

    def test_looprows_inside_is_refused(self) -> None:
        message = self._error(["[Loop]", "[LoopRows]", "[Table:1]", "[EndLoop]", "[EndLoop]"]) or ""
        self.assertIn("[Loop] / [Loop:N] の中に [LoopRows] は置けません", message)

    def test_missing_end_names_loop(self) -> None:
        self.assertIn("[EndLoop] がありません", self._error(["[Loop],[Tab]"]) or "")
        self.assertIn("[Loop] に対応する [EndLoop]", self._error(["[Loop]", "[Tab]"]) or "")


class TestExecution(unittest.TestCase):
    def test_runs_until_stop_key(self) -> None:
        log, end, _ = run(["[Loop],[Tab],[EndLoop]", "[Enter]"], stop_after_tabs=50)
        self.assertEqual(log.count("tab"), 50)
        self.assertNotIn("enter", log)
        self.assertEqual(end[0], "stopped")

    def test_cross_flow_runs_until_stop_key(self) -> None:
        log, end, _ = run(["[Loop]", "[Tab]", "[EndLoop]", "[Enter]"], stop_after_tabs=30)
        self.assertEqual(log.count("tab"), 30)
        self.assertEqual(end[0], "stopped")

    def test_condition_jumps_out_of_loop(self) -> None:
        control = FlowControl(
            enabled=True,
            source="data_column",
            operator="equals",
            value="r3",
            on_match=ON_MATCH_SKIP_TO,
            target_flow=5,
            data_column=1,
        )
        log, end, _ = run(
            ["[Loop]", "[Table:1]", "[CurrentRowDown:1]", "[EndLoop]", "[Enter]"],
            [FlowControl(), control, FlowControl(), FlowControl(), FlowControl()],
        )
        self.assertEqual([item for item in log if item.startswith("send:")], ["send:r1", "send:r2"])
        self.assertEqual(log[-1], "enter")
        self.assertEqual(end[0], "complete")

    def test_stop_command_ends_loop(self) -> None:
        log, end, _ = run(["[Loop],[Tab],[Stop],[EndLoop]", "[Enter]"])
        self.assertEqual(log, ["tab"])
        self.assertEqual(end[0], "complete")

    def test_dry_run_is_cut_off(self) -> None:
        log, end, notices = run(["[Loop],[Tab],[EndLoop]", "[Enter]"], dry_run=True)
        self.assertEqual(end[0], "complete")
        self.assertTrue(any("上限なし" in notice for notice in notices))
        # 試行では送らない（送る処理はこのテストでは記録に置き換えている）。周回は打ち切られて次へ進む。
        self.assertEqual(log, ["tab"] * DRY_RUN_UNLIMITED_LAPS + ["enter"])


if __name__ == "__main__":
    unittest.main()
