"""解釈できないコマンド行の扱い（Q-09）のテスト。

RPA として、解釈できない行は「黙って打ち切る」「黙って飛ばす」のどちらもしない。
1 キーも送る前に実行を止め、どのフローの何文字目かを示す。原文は消さない。
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.app_controller import AppController
from src.domain.scope import (
    build_flow_steps,
    calc_execution_flow_count,
    find_invalid_command,
    invalid_command_orders,
    is_blank_command,
)
from src.infra import setting_store


class TestScopeInvalidCommand(unittest.TestCase):
    """実行範囲と不正行の検出。"""

    def test_blank_line_ends_execution_range(self) -> None:
        self.assertTrue(is_blank_command("   "))
        self.assertEqual(
            calc_execution_flow_count(["[Tab]", "", "[Enter]"]),
            1,
        )

    def test_invalid_line_is_inside_execution_range(self) -> None:
        # 以前は不正行で打ち切り、1 件だけ実行して「完了」になっていた。
        self.assertEqual(
            calc_execution_flow_count(["[Tab]", "[Foo]", "[Enter]"]),
            3,
        )

    def test_find_invalid_command_reports_flow_and_position(self) -> None:
        found = find_invalid_command(["[Tab]", "[Tab],[Foo]", "[Enter]"])
        self.assertIsNotNone(found)
        assert found is not None
        order, result = found
        self.assertEqual(order, 2)
        self.assertEqual(result.error_index, 6)
        self.assertIn("[Foo]", result.error_message)

    def test_unbalanced_repeat_is_invalid(self) -> None:
        found = find_invalid_command(["[Repeat:2],[Tab]"])
        self.assertIsNotNone(found)

    def test_invalid_line_after_blank_is_out_of_range(self) -> None:
        commands = ["[Tab]", "", "[Foo]"]
        exec_count = calc_execution_flow_count(commands)
        self.assertIsNone(find_invalid_command(commands, exec_count))
        self.assertEqual(invalid_command_orders(commands), [3])

    def test_build_flow_steps_refuses_invalid_line(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            build_flow_steps(["[Tab]", "[Foo]", "[Enter]"])
        self.assertIn("フロー2", str(ctx.exception))

    def test_build_flow_steps_stops_at_blank(self) -> None:
        steps = build_flow_steps(["[Tab]", "[Enter]", "", "[Foo]"])
        self.assertEqual([step.order for step in steps], [1, 2])


class _ControllerCase(unittest.TestCase):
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

    def make_controller(self, commands: list[str]) -> AppController:
        controller = AppController()
        controller.state.commands = list(commands)
        controller._recalc_scope()
        return controller


class TestControllerBlocksInvalidCommand(_ControllerCase):
    """実行前チェック。"""

    def test_block_reason_names_flow(self) -> None:
        controller = self.make_controller(["[Tab]", "[Foo]", "[Enter]"])
        reason = controller.input_block_reason()
        self.assertIsNotNone(reason)
        assert reason is not None
        self.assertIn("フロー2", reason)
        self.assertIn("[Foo]", reason)
        self.assertFalse(controller.can_input())
        self.assertEqual(controller.trigger_status_label(), reason)

    def test_start_input_sends_nothing(self) -> None:
        controller = self.make_controller(["[Tab]", "[Foo]"])
        with patch.object(controller._engine, "start") as start:
            message = controller.start_input()
        start.assert_not_called()
        self.assertIn("フロー2", message or "")
        self.assertFalse(controller.state.is_inputting)

    def test_unbalanced_repeat_blocks_before_sending(self) -> None:
        controller = self.make_controller(["[Tab]", "[Repeat:2],[Tab]"])
        reason = controller.input_block_reason() or ""
        self.assertTrue(
            "EndLoop" in reason or "EndRepeat" in reason,
            msg=reason,
        )

    def test_invalid_line_after_blank_does_not_block(self) -> None:
        controller = self.make_controller(["[Tab]", "", "[Foo]"])
        self.assertIsNone(controller.input_block_reason())

    def test_valid_scenario_still_runs(self) -> None:
        controller = self.make_controller(["[Tab]", "[Enter]"])
        with (
            patch.object(controller, "_resolve_target_hwnd", return_value=1),
            patch(
                "src.infra.win_window.is_valid_target",
                return_value=True,
            ),
            patch(
                "src.infra.win_window.is_foreground",
                return_value=True,
            ),
            patch(
                "src.infra.win_window.make_target",
                return_value=MagicMock(),
            ),
            patch.object(
                controller._engine,
                "start",
                return_value=True,
            ) as start,
        ):
            self.assertIsNone(controller.start_input())
        steps = start.call_args.args[0]
        self.assertEqual([step.order for step in steps], [1, 2])


class TestControllerKeepsRawText(_ControllerCase):
    """解釈できない行の原文を消さない。"""

    def test_set_command_keeps_invalid_text(self) -> None:
        controller = self.make_controller(["[Tab]", "[Enter]"])
        controller.set_command(0, "[Tab],[Foo]")
        self.assertEqual(controller.state.commands[0], "[Tab],[Foo]")
        self.assertEqual(controller.state.execution_flow_count, 2)

    def test_append_to_invalid_line_keeps_text(self) -> None:
        controller = self.make_controller(["[Foo]"])
        controller.append_flow_command(0, "[Tab]")
        self.assertEqual(controller.state.commands[0], "[Foo],[Tab]")

    def test_valid_text_is_still_normalized(self) -> None:
        controller = self.make_controller([""])
        controller.set_command(0, "tt^c")
        self.assertEqual(controller.state.commands[0], "[Tab],[Tab],[Ctrl+C]")


class TestLoadNotifiesInvalidCommand(_ControllerCase):
    """config.json を読込んだときの通知。"""

    def write_config(self, commands: list[str]) -> None:
        self.cfg.write_text(
            json.dumps(
                {
                    "version": 3,
                    "flows": [{"command": text} for text in commands],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def test_invalid_lines_are_kept_and_reported(self) -> None:
        self.write_config(["[Tab]", "[Foo]", "", "[Bar]"])
        controller = AppController()
        self.assertEqual(
            controller.state.commands,
            ["[Tab]", "[Foo]", "", "[Bar]"],
        )
        notice = controller.pending_error or ""
        self.assertIn("フロー2", notice)
        self.assertIn("フロー4", notice)
        self.assertIn("フロー2", controller.input_block_reason() or "")

    def test_valid_config_has_no_notice(self) -> None:
        self.write_config(["[Tab]", "[Enter]"])
        controller = AppController()
        self.assertIsNone(controller.pending_error)


if __name__ == "__main__":
    unittest.main()
