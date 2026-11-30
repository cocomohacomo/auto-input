"""[Loop] / [LoopRows] / [EndLoop] と旧 [Repeat] 互換のテスト。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.domain.flow_control import ON_MATCH_NEXT_ROW, FlowControl
from src.domain.nav_parse import (
    format_nav_line,
    parse_nav_line,
    validate_nav_line,
)
from src.domain.scope import build_flow_steps, find_invalid_command
from src.infra import setting_store
from src.services.input_engine import InputEngine
from src.infra.setting_schema import CONFIG_VERSION, _settings_from_data
from tests.test_current_row_policy import run_scenario


class TestLoopParseAndLegacy(unittest.TestCase):
    """解析・表示・旧記法変換。"""

    def test_parse_loop_and_looprows(self) -> None:
        tokens = parse_nav_line(
            "[Loop:2],[Tab],[LoopRows],[Enter],[EndLoop],[EndLoop]",
        )
        self.assertEqual(
            format_nav_line(tokens),
            "[Loop:2],[Tab],[LoopRows],[Enter],[EndLoop],[EndLoop]",
        )

    def test_legacy_repeat_parses_as_loop(self) -> None:
        tokens = parse_nav_line("[Repeat:3],[Tab],[EndRepeat]")
        self.assertEqual(format_nav_line(tokens), "[Loop:3],[Tab],[EndLoop]")

    def test_normalize_rewrites_repeat_without_touching_strings(self) -> None:
        result = validate_nav_line(
            "[Repeat:2],[Tab],[/EndRepeat],[Repeat:1],[EndRepeat]",
        )
        self.assertTrue(result.ok)
        self.assertEqual(
            result.normalized,
            "[Loop:2],[Tab],[EndLoop],[Loop:1],[EndLoop]",
        )
        # 文字列リテラル内の [Repeat] はコマンドではないので残る
        quoted = validate_nav_line('["[Repeat:2]"]')
        self.assertTrue(quoted.ok)
        self.assertEqual(quoted.normalized, '["[Repeat:2]"]')


class TestLoopScope(unittest.TestCase):
    """シナリオ全体のループ対応。"""

    def test_cross_flow_looprows_is_valid(self) -> None:
        commands = ["[LoopRows]", "[Table:1],[Enter]", "[EndLoop]", '["done"]']
        self.assertIsNone(find_invalid_command(commands))
        steps = build_flow_steps(commands)
        self.assertEqual(len(steps), 4)

    def test_cross_flow_requires_marker_flows(self) -> None:
        # 開始を他トークンと同居させたままフローまたぎで閉じるのは不可
        # （行内未閉じ、またはシナリオ検査の「単独フロー」制約）。
        found = find_invalid_command(
            ["[LoopRows],[Table:1]", "[Enter]", "[EndLoop]"],
        )
        self.assertIsNotNone(found)
        assert found is not None
        message = found[1].error_message or ""
        self.assertTrue(
            "EndLoop" in message or "単独" in message,
            msg=message,
        )
        found2 = find_invalid_command(
            ["[LoopRows]", "[Enter]", "[Tab],[EndLoop]"],
        )
        self.assertIsNotNone(found2)

    def test_unclosed_looprows_is_invalid(self) -> None:
        found = find_invalid_command(["[LoopRows]", "[Tab]"])
        self.assertIsNotNone(found)


class TestLoopRowsExecution(unittest.TestCase):
    """行ループの実行。"""

    def test_same_flow_looprows_then_continue(self) -> None:
        log, end, row = run_scenario(
            ["[LoopRows],[Table:1],[EndLoop],[Enter]"],
            rows=3,
        )
        sends = [item for item in log if item.startswith("send:")]
        self.assertEqual(sends, ["send:r1", "send:r2", "send:r3"])
        self.assertIn("enter", log)
        self.assertEqual(end, ("complete", None))
        self.assertEqual(row, 3)

    def test_cross_flow_looprows_then_next_flow(self) -> None:
        log, end, row = run_scenario(
            [
                "[LoopRows]",
                "[Table:1]",
                "[EndLoop]",
                "[Space]",
            ],
            rows=2,
        )
        sends = [item for item in log if item.startswith("send:")]
        self.assertEqual(sends, ["send:r1", "send:r2"])
        self.assertIn("space", log)
        self.assertEqual(end, ("complete", None))
        self.assertEqual(row, 2)

    def test_legacy_repeat_still_runs(self) -> None:
        log, end, _row = run_scenario(
            ["[Repeat:2],[Tab],[EndRepeat],[Enter]"],
            rows=1,
        )
        self.assertEqual(log, ["tab", "tab", "enter"])
        self.assertEqual(end, ("complete", None))

    def test_loop_count_alias(self) -> None:
        log, end, _row = run_scenario(
            ["[Loop:2],[Tab],[EndLoop],[Enter]"],
            rows=1,
        )
        self.assertEqual(log, ["tab", "tab", "enter"])
        self.assertEqual(end, ("complete", None))

    def test_next_row_inside_looprows_advances(self) -> None:
        # 条件は本体フロー（周回ごとに再評価される）へ付ける。
        controls = [
            FlowControl(),
            FlowControl(
                enabled=True,
                source="data_column",
                operator="equals",
                value="r2",
                on_match=ON_MATCH_NEXT_ROW,
                data_column=1,
            ),
            FlowControl(),
            FlowControl(),
        ]
        log, end, row = run_scenario(
            [
                "[LoopRows]",
                "[Table:1]",
                "[EndLoop]",
                "[Enter]",
            ],
            controls,
            rows=3,
        )
        sends = [item for item in log if item.startswith("send:")]
        # r2 は条件で飛ばされ、r1 と r3 を送り、その後 Enter
        self.assertEqual(sends, ["send:r1", "send:r3"])
        self.assertIn("enter", log)
        self.assertEqual(end, ("complete", None))
        self.assertEqual(row, 3)

    def test_next_row_inside_same_flow_looprows(self) -> None:
        control = FlowControl(
            enabled=True,
            source="data_column",
            operator="equals",
            value="r2",
            on_match=ON_MATCH_NEXT_ROW,
            data_column=1,
        )
        log, end, row = run_scenario(
            ["[LoopRows],[Table:1],[EndLoop],[Enter]"],
            [control],
            rows=3,
        )
        sends = [item for item in log if item.startswith("send:")]
        self.assertEqual(sends, ["send:r1", "send:r3"])
        self.assertIn("enter", log)
        self.assertEqual(end, ("complete", None))
        self.assertEqual(row, 3)

    def test_next_row_skips_first_row_same_flow_looprows(self) -> None:
        """先頭行飛ばしでも LoopRows 枠作成後に評価され、後続行を処理する。"""
        control = FlowControl(
            enabled=True,
            source="data_column",
            operator="equals",
            value="r1",
            on_match=ON_MATCH_NEXT_ROW,
            data_column=1,
        )
        log, end, row = run_scenario(
            ["[LoopRows],[Table:1],[EndLoop],[Enter]"],
            [control],
            rows=3,
        )
        sends = [item for item in log if item.startswith("send:")]
        self.assertEqual(sends, ["send:r2", "send:r3"])
        self.assertIn("enter", log)
        self.assertEqual(end, ("complete", None))
        self.assertEqual(row, 3)


class TestScenarioLoadMigratesRepeat(unittest.TestCase):
    """旧シナリオ読込で Repeat → Loop へ変換する。"""

    def test_settings_from_data_rewrites_commands(self) -> None:
        settings = _settings_from_data(
            {
                "version": CONFIG_VERSION,
                "flows": [
                    {
                        "command": (
                            "[Repeat:2],[Tab],[EndRepeat]"
                        ),
                    },
                ],
            },
        )
        self.assertEqual(
            settings.commands,
            ["[Loop:2],[Tab],[EndLoop]"],
        )

    def test_import_scenario_text_migrates(self) -> None:
        setting_store.reset_cache()
        payload = {
            "version": 3,
            "scenario_name": "old",
            "flows": [
                {"command": "[Repeat:1],[Enter],[EndRepeat]"},
            ],
        }
        text = json.dumps(payload, ensure_ascii=False)
        settings, error = setting_store.validate_scenario_text(text)
        self.assertIsNone(error)
        assert settings is not None
        self.assertEqual(
            settings.commands,
            ["[Loop:1],[Enter],[EndLoop]"],
        )

    def test_marker_flow_control_is_disabled_on_load(self) -> None:
        settings = _settings_from_data(
            {
                "version": CONFIG_VERSION,
                "flows": [
                    {
                        "command": "[LoopRows]",
                        "flow_control": {
                            "enabled": True,
                            "source": "clipboard",
                            "operator": "equals",
                            "value": "x",
                            "on_match": "abort",
                        },
                    },
                    {"command": "[Tab]"},
                    {"command": "[EndLoop]"},
                ],
            },
        )
        self.assertFalse(settings.flow_controls[0].enabled)


class TestLoopPolicyPackage(unittest.TestCase):
    """推奨パッケージ（A1/B1/Skip破棄/空白境界）の検証。"""

    def test_looprows_forbids_current_row_set(self) -> None:
        bad = validate_nav_line(
            "[LoopRows],[Table:1],[CurrentRowSet:1],[EndLoop]",
        )
        self.assertFalse(bad.ok)
        self.assertIn("CurrentRowSet", bad.error_message or "")
        ok = validate_nav_line(
            "[LoopRows],[Table:1],[CurrentRowDown:1],[EndLoop]",
        )
        self.assertTrue(ok.ok)

    def test_cross_flow_skip_abandons_remaining_loops(self) -> None:
        log, end, _row = run_scenario(
            [
                "[Loop:3]",
                "[Skip:4]",
                "[Tab]",
                "[EndLoop]",
                "[Enter]",
            ],
            rows=1,
            max_skip=2,
        )
        self.assertEqual(log, ["enter"])
        self.assertEqual(end, ("complete", None))

    def test_skip_into_loop_body_keeps_remaining_loops(self) -> None:
        """同じループ本体内への Skip は枠を保ち、残り回数を消化する。"""
        log, end, _row = run_scenario(
            [
                "[Loop:2]",
                "[Skip:3]",
                "[Tab]",
                "[EndLoop]",
                "[Enter]",
            ],
            rows=1,
            max_skip=2,
        )
        self.assertEqual(log, ["tab", "tab", "enter"])
        self.assertEqual(end, ("complete", None))

    def test_skip_from_outside_into_body_passes_endloop(self) -> None:
        """ループ外から本体へ Skip したあと、孤立 EndLoop を通過して続行する。"""
        log, end, _row = run_scenario(
            [
                "[Skip:3]",
                "[Loop:2]",
                "[Tab]",
                "[EndLoop]",
                "[Enter]",
            ],
            rows=1,
            max_skip=2,
        )
        self.assertEqual(log, ["tab", "enter"])
        self.assertEqual(end, ("complete", None))

    def test_start_inside_loop_is_blocked(self) -> None:
        from src.domain.loop_control import start_inside_loop_error

        commands = ["[LoopRows]", "[Tab]", "[EndLoop]"]
        self.assertIsNone(start_inside_loop_error(commands, 0))
        self.assertIsNotNone(start_inside_loop_error(commands, 1))
        self.assertIsNotNone(start_inside_loop_error(commands, 2))

    def test_nested_inner_loop_start_is_blocked(self) -> None:
        from src.domain.loop_control import start_inside_loop_error

        commands = [
            "[Loop:2]",
            "[Loop:1]",
            "[Tab]",
            "[EndLoop]",
            "[EndLoop]",
        ]
        self.assertIsNone(start_inside_loop_error(commands, 0))
        self.assertIsNotNone(start_inside_loop_error(commands, 1))

    def test_blank_cuts_loop_structure_validation(self) -> None:
        found = find_invalid_command(
            ["[LoopRows]", "[Tab]", "", "[EndLoop]"],
        )
        self.assertIsNotNone(found)
        assert found is not None
        self.assertIn("EndLoop", found[1].error_message or "")

    def test_exec_count_does_not_cross_blank(self) -> None:
        """exec_count 指定でも空白以降は構造検査しない。"""
        commands = ["[LoopRows]", "[Tab]", "[EndLoop]", "", "[EndLoop]"]
        self.assertIsNone(find_invalid_command(commands, exec_count=5))
        self.assertIsNone(find_invalid_command(commands))

    def test_resolve_data_file_prefers_scenario_dir(self) -> None:
        from src.infra.setting_schema import (
            _parse_data_file,
            normalize_data_file_path,
            resolve_data_file_for_scenario,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scenario_dir = root / "scenario"
            scenario_dir.mkdir()
            scenario_csv = scenario_dir / "data.csv"
            scenario_csv.write_text("a\n1\n", encoding="utf-8")
            cwd_csv = root / "data.csv"
            cwd_csv.write_text("b\n2\n", encoding="utf-8")
            # 相対はパース時に CWD へ解決しない
            self.assertEqual(_parse_data_file("data.csv"), "data.csv")
            # CWD 同名が存在してもシナリオ親を優先
            resolved = resolve_data_file_for_scenario(
                "data.csv",
                scenario_dir,
            )
            self.assertEqual(
                Path(resolved).resolve(),
                scenario_csv.resolve(),
            )
            # 絶対パスは従来どおり正規化
            abs_resolved = normalize_data_file_path(str(cwd_csv))
            self.assertEqual(
                Path(abs_resolved).resolve(),
                cwd_csv.resolve(),
            )

    def test_marker_strip_notices_are_collected(self) -> None:
        settings = _settings_from_data(
            {
                "version": CONFIG_VERSION,
                "flows": [
                    {
                        "command": "[LoopRows]",
                        "flow_control": {
                            "enabled": True,
                            "source": "clipboard",
                            "operator": "equals",
                            "value": "x",
                            "on_match": "abort",
                        },
                    },
                    {"command": "[Tab]"},
                    {"command": "[EndLoop]"},
                ],
            },
        )
        self.assertFalse(settings.flow_controls[0].enabled)
        self.assertTrue(
            any("マーカー" in notice for notice in settings.load_notices),
        )


if __name__ == "__main__":
    unittest.main()


class TestLoopReviewFixes(unittest.TestCase):
    """レビューで見つけた不具合の再発防止。"""

    def _ctx(self, rows, **kwargs):
        from src.domain.models import ExcelData, ExecutionContext

        return ExecutionContext(image_templates={}, excel=ExcelData(headers=["a", "b"], rows=rows), **kwargs)

    def test_inline_loop_rows_skip_first_row_processes_the_rest(self) -> None:
        from src.domain.flow_control import ON_MATCH_NEXT_ROW, SOURCE_DATA_COLUMN, FlowControl
        from tests.test_v27_features import _run_engine

        control = FlowControl(enabled=True, source=SOURCE_DATA_COLUMN, operator="empty", data_column=2, on_match=ON_MATCH_NEXT_ROW)
        context = self._ctx([["r1", ""], ["r2", "x"], ["r3", "y"]])
        outcome, _tokens, text, _mocks = _run_engine(["[LoopRows],[Table:1],[EndLoop]"], context, controls={0: control})
        self.assertEqual(text, ["r2", "r3"])
        self.assertIn("complete", outcome)

    def test_jump_into_cross_flow_loop_body_does_not_fail_after_sending(self) -> None:
        from src.domain.models import ExecutionContext
        from tests.test_v27_features import _run_engine

        outcome, tokens, *_ = _run_engine(
            ["[Loop:2]", "[Tab]", "[EndLoop]", "[Enter]", "[Skip:2]"],
            ExecutionContext(image_templates={}, ),
        )
        self.assertNotIn("[EndLoop] に対応する", str(outcome.get("error")))
        self.assertTrue(any("[EndLoop] を通過" in notice for notice in outcome.get("notices", [])))

    def test_dry_run_does_not_move_ui_current_row(self) -> None:
        moved: list[int] = []
        engine = InputEngine(on_current_row=moved.append)
        engine._dry_run = True
        engine._notify_current_row(3)
        engine._dry_run = False
        engine._notify_current_row(4)
        self.assertEqual(moved, [4])


class TestLoopValidityRules(unittest.TestCase):
    """条件分岐とループの組み合わせの決まり。"""

    def _ctx(self, rows, **kwargs):
        from src.domain.models import ExcelData, ExecutionContext

        return ExecutionContext(image_templates={}, excel=ExcelData(headers=["a", "b"], rows=rows), **kwargs)

    def test_jump_inside_loop_body_keeps_row_loop(self) -> None:
        from src.domain.flow_control import SOURCE_DATA_COLUMN, ON_MATCH_SKIP_TO
        from tests.test_v27_features import _run_engine

        jump = FlowControl(enabled=True, source=SOURCE_DATA_COLUMN, operator="empty", data_column=2, on_match=ON_MATCH_SKIP_TO, target_flow=4)
        context = self._ctx([["r1", ""], ["r2", "x"], ["r3", "x"]])
        outcome, keys, text, _ = _run_engine(
            ["[LoopRows]", "[Table:1]", "[Enter]", "[Tab]", "[EndLoop]", "[Esc]"], context, controls={2: jump}
        )
        self.assertEqual(text, ["r1", "r2", "r3"])
        self.assertEqual(keys, ["tab", "enter", "tab", "enter", "tab", "esc"])
        self.assertIn("complete", outcome)

    def test_forward_jumps_do_not_count_toward_skip_limit(self) -> None:
        from src.domain.flow_control import SOURCE_DATA_COLUMN, ON_MATCH_SKIP_TO
        from tests.test_v27_features import _run_engine

        jump = FlowControl(enabled=True, source=SOURCE_DATA_COLUMN, operator="empty", data_column=2, on_match=ON_MATCH_SKIP_TO, target_flow=4)
        context = self._ctx([[f"r{i}", ""] for i in range(15)])
        outcome, _keys, text, _ = _run_engine(["[LoopRows]", "[Table:1]", "[Enter]", "[Tab]", "[EndLoop]"], context, controls={2: jump})
        self.assertEqual(len(text), 15)
        self.assertIn("complete", outcome)

    def test_backward_jumps_still_limited(self) -> None:
        from src.domain.models import ExecutionContext
        from tests.test_v27_features import _run_engine

        outcome, keys, *_ = _run_engine(["[Tab]", "[Skip:1]"], ExecutionContext(image_templates={}))
        self.assertIn("上限", str(outcome.get("error")))
        self.assertEqual(keys.count("tab"), 11)

    def test_jump_out_of_loop_abandons_it(self) -> None:
        from src.domain.models import ExecutionContext
        from tests.test_v27_features import _run_engine

        outcome, keys, *_ = _run_engine(["[Loop:3]", "[Tab],[Skip:4]", "[EndLoop]", "[Enter]"], ExecutionContext(image_templates={}))
        self.assertEqual(keys, ["tab", "enter"])
        self.assertIn("complete", outcome)

    def test_loop_count_wrapping_loop_rows_is_invalid(self) -> None:
        for lines in (
            ["[Loop:2],[LoopRows],[Table:1],[EndLoop],[EndLoop]"],
            ["[Loop:2]", "[LoopRows]", "[Table:1]", "[EndLoop]", "[EndLoop]"],
        ):
            found = find_invalid_command(lines)
            self.assertIsNotNone(found)
            self.assertIn("二重", found[1].error_message)
        self.assertIsNone(find_invalid_command(["[LoopRows],[Loop:2],[Table:1],[EndLoop],[EndLoop]"]))

    def test_marker_flows_get_no_flow_interval(self) -> None:
        from unittest.mock import patch

        from src.services import input_engine
        from tests.test_v27_features import _run_engine

        waits: list[int] = []
        context = self._ctx([["r1", "x"], ["r2", "x"]], flow_interval_ms=500)
        with patch.object(input_engine.InputEngine, "_sleep_ms", lambda _self, ms: waits.append(ms)):
            _run_engine(["[LoopRows]", "[Table:1]", "[EndLoop]", "[Enter]"], context)
        # 作業フローの間は r1→r2 と r2→[Enter] の 2 回だけ
        self.assertEqual(waits.count(500), 2)
