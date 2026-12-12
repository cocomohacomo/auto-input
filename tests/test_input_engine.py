"""input_engine のテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from src.domain.flow_control import FlowControl, ON_MATCH_ABORT, ON_MATCH_SKIP_TO
from src.domain.models import ExcelData, ExecutionContext, InputStep, WindowTarget
from src.domain.nav_parse import parse_nav_line
from src.services.input_engine import InputEngine


class TestInputEngine(unittest.TestCase):
    """入力エンジン（infra モック）。"""

    def test_unhandled_error_uses_type_name(self) -> None:
        errors: list[str] = []
        engine = InputEngine(on_error=errors.append)

        class BlankError(RuntimeError):
            def __str__(self) -> str:
                return ""

        with patch(
            "src.services.input_engine.win_keyboard.wait_for_physical_release",
        ):
            with patch(
                "src.services.input_engine.win_window.is_foreground",
                return_value=True,
            ):
                with patch.object(
                    engine,
                    "_execute_flow_tokens",
                    side_effect=BlankError(),
                ):
                    engine._run(
                        [InputStep(order=1, tokens=["Enter"])],
                        WindowTarget(hwnd=1, title="t"),
                        0,
                        ExecutionContext(image_templates={}),
                    )
        self.assertEqual(errors, ["BlankError"])

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_data_token_sends_value(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        mock_press: MagicMock,
        mock_hotkey: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_complete=done, on_evaluated_value=sent)
        steps = [
            InputStep(order=1, tokens=["data:1"]),
        ]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["name"], rows=[["Alice"]]),
            current_row_index=0,
            clear_clipboard_per_flow=True,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        mock_clipboard.set_text.assert_called_once_with("Alice")
        mock_hotkey.assert_called_once()
        mock_clipboard.clear.assert_called()
        sent.assert_called_once_with(1, "Alice")
        done.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_empty_data_skips_clipboard(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        _press: MagicMock,
        mock_hotkey: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        steps = [InputStep(order=1, tokens=["data:1"])]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["name"], rows=[[""]]),
            current_row_index=0,
            clear_clipboard_per_flow=True,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        mock_clipboard.set_text.assert_not_called()
        mock_hotkey.assert_not_called()
        mock_clipboard.clear.assert_called()
        done.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_standalone_now_does_not_record_evaluation(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        _press: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_complete=done, on_evaluated_value=sent)
        steps = [
            InputStep(order=1, tokens=parse_nav_line("[Now]")),
            InputStep(order=2, tokens=parse_nav_line("[CurrentSheet]")),
        ]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(
            steps,
            WindowTarget(1, "Test"),
            0,
            ExecutionContext(image_templates={}),
        )
        engine._thread.join(timeout=2)
        sent.assert_not_called()
        mock_clipboard.get_text.assert_not_called()
        done.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_window.is_foreground", return_value=True)
    def test_data_without_excel_reports_error(
        self,
        _foreground: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        err = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_error=err, on_evaluated_value=sent)
        steps = [
            InputStep(order=1, tokens=parse_nav_line("[Data:sheet1,A1]")),
        ]
        engine.start(
            steps,
            WindowTarget(1, "Test"),
            0,
            ExecutionContext(image_templates={}),
        )
        engine._thread.join(timeout=2)
        err.assert_called_once_with("データが読み込まれていません。")
        sent.assert_not_called()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_window.is_foreground", return_value=True)
    def test_column_row_out_of_range_reports_error(
        self,
        _foreground: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        err = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_error=err, on_evaluated_value=sent)
        steps = [InputStep(order=1, tokens=["table:1"])]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["name"], rows=[["Alice"]]),
            current_row_index=3,
        )
        engine.start(steps, WindowTarget(1, "Test"), 0, context)
        engine._thread.join(timeout=2)
        err.assert_called_once_with("カレント行が範囲外です。")
        sent.assert_not_called()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_window.is_foreground", return_value=True)
    def test_unknown_key_reports_error(
        self,
        _foreground: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        err = MagicMock()
        engine = InputEngine(on_error=err)
        steps = [InputStep(order=1, tokens=["notakey"])]
        engine.start(
            steps,
            WindowTarget(1, "Test"),
            0,
            ExecutionContext(image_templates={}),
        )
        engine._thread.join(timeout=2)
        err.assert_called_once()
        self.assertIn("notakey", err.call_args[0][0])

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_window.is_foreground", return_value=True)
    def test_stray_end_repeat_reports_error(
        self,
        _foreground: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        err = MagicMock()
        engine = InputEngine(on_error=err)
        steps = [InputStep(order=1, tokens=["endrepeat"])]
        engine.start(
            steps,
            WindowTarget(1, "Test"),
            0,
            ExecutionContext(image_templates={}),
        )
        engine._thread.join(timeout=2)
        err.assert_called_once()
        message = err.call_args[0][0]
        self.assertTrue(
            "EndLoop" in message or "EndRepeat" in message,
            msg=message,
        )

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_cell_data_token_sends_value(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        mock_press: MagicMock,
        mock_hotkey: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        from src.domain.models import CellWorkbook

        done = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_complete=done, on_evaluated_value=sent)
        steps = [
            InputStep(order=1, tokens=parse_nav_line("[Data:sheet1,A2]")),
        ]
        workbook = CellWorkbook(
            sheet_names=["sheet1"],
            sheet_name_map={"sheet1": "sheet1"},
            cells={"sheet1": {"A2": "帳票値"}},
        )
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=[], rows=[], workbook=workbook),
            current_row_index=0,
            clear_clipboard_per_flow=True,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        mock_clipboard.set_text.assert_called_once_with("帳票値")
        mock_hotkey.assert_called_once()
        sent.assert_called_once_with(1, "帳票値")
        done.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_csv_grid_cell_token_sends_value(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        mock_press: MagicMock,
        mock_hotkey: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        from src.services.data_reader import (
            cell_workbook_from_grids,
            table_as_cell_grid,
        )

        done = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_complete=done, on_evaluated_value=sent)
        steps = [
            InputStep(order=1, tokens=parse_nav_line("[Data:sample,B2]")),
        ]
        workbook = cell_workbook_from_grids(
            {"sample": table_as_cell_grid(
                ["name", "rel"],
                [["Yamada", "Tokyo"]],
            )},
        )
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(
                headers=["name", "rel"],
                rows=[["Yamada", "Tokyo"]],
                workbook=workbook,
            ),
            current_row_index=0,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        mock_clipboard.set_text.assert_called_once_with("Tokyo")
        mock_hotkey.assert_called_once()
        sent.assert_called_once_with(1, "Tokyo")
        done.assert_called_once()
        workbook.close()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_clipboard_not_cleared_between_flows_when_disabled(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        _press: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        steps = [
            InputStep(order=1, tokens=["tab"]),
            InputStep(order=2, tokens=["space"]),
        ]
        context = ExecutionContext(
            image_templates={},
            clear_clipboard_per_flow=False,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 0, context)
        engine._thread.join(timeout=2)
        mock_clipboard.clear.assert_not_called()
        done.assert_called_once()

    @patch("src.services.input_engine.press_image_token")
    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_image_match_uses_target_window_by_default(
        self,
        mock_window: MagicMock,
        _clipboard: MagicMock,
        _sleep: MagicMock,
        mock_press_image: MagicMock,
    ) -> None:
        from src.domain.image_template import ImageTemplate

        done = MagicMock()
        engine = InputEngine(on_complete=done)
        template = ImageTemplate(
            template_id="1",
            label="btn",
            description="",
            data="",
            default_confidence=0.9,
        )
        steps = [InputStep(order=1, tokens=["image:1"])]
        target = WindowTarget(1, "Test", width=800, height=600, left=10, top=20)
        context = ExecutionContext(
            image_templates={"1": template},
            image_match_full_desktop=False,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, target, 0, context)
        engine._thread.join(timeout=2)
        mock_press_image.assert_called_once()
        self.assertEqual(mock_press_image.call_args.kwargs["window_rect"], target.rect)
        self.assertEqual(mock_press_image.call_args.kwargs["target_hwnd"], 1)
        self.assertFalse(mock_press_image.call_args.kwargs["full_desktop"])
        done.assert_called_once()

    @patch("src.services.input_engine.virtual_screen_rect", return_value=(0, 0, 1920, 1080))
    @patch("src.services.input_engine.press_image_token")
    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_image_match_uses_full_desktop_when_enabled(
        self,
        mock_window: MagicMock,
        _clipboard: MagicMock,
        _sleep: MagicMock,
        mock_press_image: MagicMock,
        _screen_rect: MagicMock,
    ) -> None:
        from src.domain.image_template import ImageTemplate

        done = MagicMock()
        engine = InputEngine(on_complete=done)
        template = ImageTemplate(
            template_id="1",
            label="btn",
            description="",
            data="",
            default_confidence=0.9,
        )
        steps = [InputStep(order=1, tokens=["image:1"])]
        target = WindowTarget(1, "Test", width=800, height=600, left=10, top=20)
        context = ExecutionContext(
            image_templates={"1": template},
            image_match_full_desktop=True,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, target, 0, context)
        engine._thread.join(timeout=2)
        mock_press_image.assert_called_once()
        self.assertEqual(
            mock_press_image.call_args.kwargs["window_rect"],
            (0, 0, 1920, 1080),
        )
        self.assertIsNone(mock_press_image.call_args.kwargs["target_hwnd"])
        self.assertTrue(mock_press_image.call_args.kwargs["full_desktop"])
        done.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_delay_overrides_default_interval(
        self,
        mock_window: MagicMock,
        _clipboard: MagicMock,
        mock_press: MagicMock,
        _hotkey: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        steps = [
            InputStep(order=1, tokens=["tab", "delay:200", "space"]),
        ]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 100)
        engine._thread.join(timeout=2)
        self.assertEqual(mock_press.call_count, 2)
        slept = sum(c.args[0] for c in mock_sleep.call_args_list)
        self.assertAlmostEqual(slept, 0.2, delta=0.06)
        done.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_standalone_key_repeat_uses_command_interval(
        self,
        mock_window: MagicMock,
        _clipboard: MagicMock,
        mock_press: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        tokens = parse_nav_line("[Tab*3]")
        steps = [InputStep(order=1, tokens=tokens)]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 100)
        engine._thread.join(timeout=2)
        self.assertEqual(mock_press.call_count, 3)
        pressed = [call.args[0] for call in mock_press.call_args_list]
        self.assertEqual(pressed, ["tab", "tab", "tab"])
        slept = sum(call.args[0] for call in mock_sleep.call_args_list)
        self.assertAlmostEqual(slept, 0.2, delta=0.06)
        done.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_hotkey_repeat_is_single_engine_press(
        self,
        mock_window: MagicMock,
        _clipboard: MagicMock,
        mock_press: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        tokens = parse_nav_line("[Alt+Tab*3]")
        steps = [InputStep(order=1, tokens=tokens)]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 100)
        engine._thread.join(timeout=2)
        self.assertEqual(mock_press.call_count, 1)
        done.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_flow_control_abort_on_clipboard(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        _press: MagicMock,
        mock_hotkey: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="stop",
            on_match=ON_MATCH_ABORT,
        )
        steps = [
            InputStep(
                order=1,
                tokens=["data:1"],
                flow_control=control,
            ),
        ]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["x"], rows=[["stop"]]),
            current_row_index=0,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        mock_clipboard.set_text.assert_not_called()
        mock_hotkey.assert_not_called()
        done.assert_called_once()
        self.assertIn("フロー制御の条件が成立", done.call_args[0][0])

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_flow_control_skip_does_not_send_data(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        _press: MagicMock,
        mock_hotkey: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_complete=done, on_evaluated_value=sent)
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="back",
            on_match=ON_MATCH_SKIP_TO,
            target_flow=1,
        )
        steps = [
            InputStep(order=1, tokens=["tab"]),
            InputStep(
                order=2,
                tokens=["data:1"],
                flow_control=control,
            ),
        ]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["x"], rows=[["back"]]),
            current_row_index=0,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 0, context)
        engine._thread.join(timeout=2)
        mock_clipboard.set_text.assert_not_called()
        mock_hotkey.assert_not_called()
        sent.assert_called_with(2, "back")

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.type_text")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_data_type_mode_uses_unicode(
        self,
        mock_window: MagicMock,
        _clipboard: MagicMock,
        mock_type_text: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        steps = [InputStep(order=1, tokens=["data:1:type"])]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["name"], rows=[["Alice"]]),
            current_row_index=0,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        mock_type_text.assert_called_once_with("Alice")
        done.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_stop_token_aborts(
        self,
        mock_window: MagicMock,
        _clipboard: MagicMock,
        _press: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        steps = [InputStep(order=1, tokens=["stop"])]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 0)
        engine._thread.join(timeout=2)
        done.assert_called_once()
        self.assertIn("Stop", done.call_args[0][0])

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_flow_control_abort_immediately_after_ctrl_c(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        mock_execute: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_complete=done, on_evaluated_value=sent)
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="stop",
            on_match=ON_MATCH_ABORT,
        )
        tokens = parse_nav_line("[Ctrl+C],[Tab]")
        steps = [InputStep(order=1, tokens=tokens, flow_control=control)]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        reads = {"count": 0}

        def _clipboard_text() -> str:
            reads["count"] += 1
            return "before" if reads["count"] == 1 else "stop"

        mock_clipboard.get_text.side_effect = _clipboard_text

        engine.start(
            steps,
            WindowTarget(1, "Test"),
            100,
            ExecutionContext(image_templates={}),
        )
        engine._thread.join(timeout=2)

        done.assert_called_once()
        self.assertIn("フロー制御の条件が成立", done.call_args[0][0])
        mock_execute.assert_called_once_with(
            tokens[0],
            unittest.mock.ANY,
            command=unittest.mock.ANY,
            ui_invoke=unittest.mock.ANY,
        )
        sent.assert_called_once_with(1, "stop")
        mock_clipboard.get_text.assert_called()


class TestInputEngineSkip(unittest.TestCase):
    """スキップ（前方・後方）。"""

    def test_skip_token_targets_earlier_flow(self) -> None:
        engine = InputEngine()
        steps = [
            InputStep(order=1, tokens=["tab"]),
            InputStep(order=2, tokens=["space"]),
            InputStep(order=3, tokens=parse_nav_line("[Skip:1]")),
        ]
        action, skip_index, message = engine._execute_flow_tokens(
            steps[2],
            0,
            target=WindowTarget(1, "Test"),
            context=ExecutionContext(image_templates={}),
            steps=steps,
            pc=2,
        )
        self.assertEqual(action, "skip")
        self.assertEqual(skip_index, 0)
        self.assertIn("フロー1へスキップ", message or "")

    def test_flow_control_skip_to_earlier_flow(self) -> None:
        engine = InputEngine()
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="back",
            on_match=ON_MATCH_SKIP_TO,
            target_flow=1,
        )
        steps = [
            InputStep(order=1, tokens=["tab"]),
            InputStep(order=2, tokens=["space"]),
            InputStep(order=3, tokens=["data:1"], flow_control=control),
        ]
        action, skip_index, message = engine._resolve_flow_action(
            control,
            actual="back",
            steps=steps,
            pc=2,
        )
        self.assertEqual(action, "skip")
        self.assertEqual(skip_index, 0)
        self.assertIn("フロー1へスキップ", message or "")

    def test_invalid_skip_to_self_notices(self) -> None:
        notice = MagicMock()
        engine = InputEngine(on_notice=notice)
        steps = [
            InputStep(order=1, tokens=parse_nav_line("[Skip:1]")),
        ]
        engine._execute_flow_tokens(
            steps[0],
            0,
            target=WindowTarget(1, "Test"),
            context=ExecutionContext(image_templates={}),
            steps=steps,
            pc=0,
        )
        notice.assert_called_once()
        self.assertIn("自フロー", notice.call_args[0][0])

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_window")
    def test_forward_skip_then_finish_is_normal_completion(
        self,
        mock_window: MagicMock,
        _press: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        notice = MagicMock()
        engine = InputEngine(on_complete=done, on_notice=notice)
        steps = [
            InputStep(order=1, tokens=parse_nav_line("[Skip:2]")),
            InputStep(order=2, tokens=["tab"]),
        ]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(
            steps,
            WindowTarget(1, "Test"),
            0,
            ExecutionContext(image_templates={}),
        )
        assert engine._thread is not None
        engine.join(timeout=5)
        self.assertFalse(engine.is_running)
        done.assert_called_once_with(None)
        self.assertIn("フロー2へスキップ", notice.call_args[0][0])
        _press.assert_called_once()

    def test_invalid_flow_control_skip_notices(self) -> None:
        notice = MagicMock()
        engine = InputEngine(on_notice=notice)
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="x",
            on_match=ON_MATCH_SKIP_TO,
            target_flow=99,
        )
        engine._resolve_flow_action(
            control,
            actual="x",
            steps=[InputStep(order=1, tokens=["tab"])],
            pc=0,
        )
        notice.assert_called_once()
        self.assertIn("存在しません", notice.call_args[0][0])

    def test_unknown_on_match_aborts_without_skip(self) -> None:
        engine = InputEngine()
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="x",
            on_match="jump",
            target_flow=1,
        )
        steps = [
            InputStep(order=1, tokens=["tab"]),
            InputStep(order=2, tokens=["space"], flow_control=control),
        ]
        action, skip_index, _message = engine._resolve_flow_action(
            control,
            actual="x",
            steps=steps,
            pc=1,
        )
        self.assertEqual(action, "end")
        self.assertIsNone(skip_index)

    def test_repeat_zero_skips_body(self) -> None:
        engine = InputEngine()
        tokens = parse_nav_line("[Repeat:0],[Tab],[EndRepeat]")
        steps = [InputStep(order=1, tokens=tokens)]
        with patch.object(engine, "_press_token") as press:
            action, _skip, _message = engine._execute_flow_tokens(
                steps[0],
                0,
                target=WindowTarget(1, "Test"),
                context=ExecutionContext(image_templates={}),
                steps=steps,
                pc=0,
            )
        press.assert_not_called()
        self.assertEqual(action, "continue")

    @patch("src.services.input_engine.UI_INVOKE_TIMEOUT_SEC", 0.01)
    def test_invoke_ui_timeout(self) -> None:
        engine = InputEngine()
        engine.set_ui_thread_invoke(lambda _fn: None)
        with self.assertRaises(TimeoutError) as ctx:
            engine._invoke_ui(lambda: None)
        self.assertIn("画面の処理", str(ctx.exception))

    @patch("src.services.input_engine.win_keyboard.check_failsafe")
    @patch("src.services.input_engine.time.sleep")
    @patch(
        "src.services.input_engine.win_clipboard.get_text",
        side_effect=["old", "new"],
    )
    @patch(
        "src.services.input_engine.time.monotonic",
        side_effect=[0.0, 0.01],
    )
    def test_clipboard_wait_returns_on_change(
        self,
        _clock: MagicMock,
        _text: MagicMock,
        _sleep: MagicMock,
        _failsafe: MagicMock,
    ) -> None:
        engine = InputEngine()
        self.assertEqual(engine._wait_clipboard_text("old"), "new")

    @patch("src.services.input_engine.win_keyboard.check_failsafe")
    @patch("src.services.input_engine.time.sleep")
    @patch(
        "src.services.input_engine.win_clipboard.get_sequence_number",
        return_value=1,
    )
    @patch(
        "src.services.input_engine.win_clipboard.get_text",
        return_value="same",
    )
    @patch(
        "src.services.input_engine.time.monotonic",
        side_effect=[0.0, 0.0, 10.0],
    )
    def test_unchanged_clipboard_is_noticed(
        self,
        _clock: MagicMock,
        _text: MagicMock,
        _seq: MagicMock,
        _sleep: MagicMock,
        _failsafe: MagicMock,
    ) -> None:
        notice = MagicMock()
        engine = InputEngine(on_notice=notice)
        action, _skip, _message = engine._check_flow_control_after_clipboard(
            None,
            steps=[InputStep(order=1, tokens=["tab"])],
            pc=0,
            flow_order=1,
            previous="same",
            previous_sequence=1,
        )
        self.assertEqual(action, "continue")
        notice.assert_called_once()
        self.assertIn("クリップボードが変わりませんでした", notice.call_args[0][0])

    @patch("src.infra.hardware_keyboard.release_stuck_modifiers")
    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_window")
    def test_closed_start_window_is_followed_not_error(
        self,
        mock_window: MagicMock,
        press: MagicMock,
        _sleep: MagicMock,
        _release: MagicMock,
    ) -> None:
        """開始時のウィンドウが閉じても、前面に出たウィンドウへ続けて送る（Q-11）。"""
        err = MagicMock()
        done = MagicMock()
        notice = MagicMock()
        engine = InputEngine(on_error=err, on_complete=done, on_notice=notice)
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.window_exists.return_value = False
        # 1 つ目は開始時のウィンドウ 7、Alt+F4 などで閉じて 2 つ目は 8 が前面
        mock_window.get_foreground_hwnd.side_effect = [7, 8, 8]
        mock_window.window_title.return_value = "保存の確認"
        engine.start(
            [InputStep(order=1, tokens=["tab", "enter"])],
            WindowTarget(7, "Test"),
            0,
            ExecutionContext(image_templates={}),
        )
        assert engine._thread is not None
        engine._thread.join(timeout=2)
        err.assert_not_called()
        done.assert_called_once_with(None)
        self.assertEqual(
            [c.args[1].target_hwnd for c in press.call_args_list],
            [7, 8],
        )
        notice.assert_any_call("入力先: 保存の確認")

    @patch("src.infra.hardware_keyboard.release_stuck_modifiers")
    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_window")
    def test_run_sweeps_stuck_modifiers(
        self,
        mock_window: MagicMock,
        _press: MagicMock,
        _sleep: MagicMock,
        release: MagicMock,
    ) -> None:
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        mock_window.window_exists.return_value = False
        engine.start(
            [InputStep(order=1, tokens=["tab"])],
            WindowTarget(1, "Test"),
            0,
            ExecutionContext(image_templates={}),
        )
        assert engine._thread is not None
        engine._thread.join(timeout=2)
        done.assert_called_once_with(None)
        release.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_window")
    def test_backward_skip_integration_hits_max_skip_count(
        self,
        mock_window: MagicMock,
        mock_execute: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        err = MagicMock()
        engine = InputEngine(on_error=err)
        steps = [
            InputStep(order=1, tokens=["tab"]),
            InputStep(order=2, tokens=["space"]),
            InputStep(order=3, tokens=parse_nav_line("[Skip:1]")),
        ]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(
            steps,
            WindowTarget(1, "Test"),
            0,
            ExecutionContext(image_templates={}),
        )
        engine._thread.join(timeout=2)
        err.assert_called_once_with("スキップ回数の上限に達しました")
        self.assertGreaterEqual(mock_execute.call_count, 2)

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_window")
    def test_custom_skip_limit_stops_on_second_skip(
        self,
        mock_window: MagicMock,
        _execute: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        err = MagicMock()
        engine = InputEngine(on_error=err)
        steps = [
            InputStep(order=1, tokens=["tab"]),
            InputStep(order=2, tokens=["space"]),
            InputStep(order=3, tokens=parse_nav_line("[Skip:1]")),
        ]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(
            steps,
            WindowTarget(1, "Test"),
            0,
            ExecutionContext(image_templates={}),
            max_skip_count=1,
        )
        engine._thread.join(timeout=2)
        err.assert_called_once_with("スキップ回数の上限に達しました")

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_window")
    def test_unlimited_skip_does_not_stop_at_default(
        self,
        mock_window: MagicMock,
        mock_execute: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        err = MagicMock()
        engine = InputEngine(on_error=err)
        steps = [
            InputStep(order=1, tokens=["tab"]),
            InputStep(order=2, tokens=["space"]),
            InputStep(order=3, tokens=parse_nav_line("[Skip:1]")),
        ]

        def _stop_after_many(*_args: object, **_kwargs: object) -> None:
            if mock_execute.call_count >= 24:
                engine.stop()

        mock_execute.side_effect = _stop_after_many
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(
            steps,
            WindowTarget(1, "Test"),
            0,
            ExecutionContext(image_templates={}),
            max_skip_count=None,
        )
        engine._thread.join(timeout=2)
        err.assert_not_called()
        self.assertGreaterEqual(mock_execute.call_count, 22)
        self.assertFalse(engine.is_running)

    def test_append_data_value_triggers_flow_control_skip(self) -> None:
        engine = InputEngine()
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="back",
            on_match=ON_MATCH_SKIP_TO,
            target_flow=1,
        )
        steps = [
            InputStep(order=1, tokens=["tab"]),
            InputStep(order=2, tokens=["data:1:append"], flow_control=control),
        ]
        action, skip_index, message = engine._evaluate_flow_control(
            control,
            clipboard_updated=True,
            image_template_id=None,
            steps=steps,
            pc=1,
            clipboard_text="back",
        )
        self.assertEqual(action, "skip")
        self.assertEqual(skip_index, 0)
        self.assertIn("フロー1へスキップ", message or "")

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.type_text")
    @patch("src.services.input_engine.win_window")
    def test_type_data_token_triggers_flow_control_abort(
        self,
        mock_window: MagicMock,
        mock_type_text: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_complete=done, on_evaluated_value=sent)
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="stop",
            on_match=ON_MATCH_ABORT,
        )
        steps = [
            InputStep(
                order=1,
                tokens=["data:1:type"],
                flow_control=control,
            ),
        ]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["name"], rows=[["stop"]]),
            current_row_index=0,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 0, context)
        engine._thread.join(timeout=2)
        mock_type_text.assert_not_called()
        sent.assert_called_once_with(1, "stop")
        done.assert_called_once()
        self.assertIn("フロー制御の条件が成立", done.call_args[0][0])

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_column_date_kind_converts_serial(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        _press: MagicMock,
        mock_hotkey: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        from datetime import datetime

        from openpyxl.utils.datetime import to_excel

        from src.domain.cell_value import CellRaw

        serial = float(to_excel(datetime(2023, 1, 1)))
        done = MagicMock()
        engine = InputEngine(on_complete=done)
        steps = [InputStep(order=1, tokens=["data:1:date"])]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(
                headers=["day"],
                rows=[[str(serial)]],
                raw_rows=[[CellRaw(serial, "General")]],
            ),
            current_row_index=0,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        mock_clipboard.set_text.assert_called_once_with("2023/01/01")
        mock_hotkey.assert_called_once()
        done.assert_called_once()

    def test_start_returns_false_when_already_running(self) -> None:
        engine = InputEngine()
        alive = MagicMock()
        alive.is_alive.return_value = True
        engine._thread = alive
        started = engine.start([], WindowTarget(1, "t"), 0)
        self.assertFalse(started)
        alive.start.assert_not_called()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_complete_callback_error_does_not_stick(
        self,
        mock_window: MagicMock,
        _clipboard: MagicMock,
        _press: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        def boom(_message: str | None = None) -> None:
            raise RuntimeError("ui")

        errors = MagicMock()
        engine = InputEngine(on_complete=boom, on_error=errors)
        steps = [InputStep(order=1, tokens=["tab"])]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(
            steps,
            WindowTarget(1, "Test"),
            0,
            ExecutionContext(image_templates={}),
        )
        assert engine._thread is not None
        engine._thread.join(timeout=2)
        errors.assert_not_called()
        self.assertFalse(engine.is_running)


if __name__ == "__main__":
    unittest.main()
