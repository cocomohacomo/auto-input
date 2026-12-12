"""app_controller のテスト。"""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.app_controller import AppController
from src.domain.models import CellWorkbook, ExcelData, SheetGrid
from src.infra import setting_store
from src.infra.hotkey_listener import HotkeyListener
from src.messages import (
    FAILSAFE_STOPPED,
    FINISH_NOTIFY_COMPLETE_DEFAULT,
    FINISH_NOTIFY_COMPLETE_TITLE,
    FINISH_NOTIFY_ENDED_TITLE,
    FINISH_NOTIFY_ERROR_TITLE,
    FINISH_NOTIFY_STOPPED_TITLE,
    HOTKEY_REGISTER_FAILED,
    INPUT_ABORTED,
    INPUT_COMPLETE_LAST_ROW,
    UI_THREAD_TIMEOUT,
)


class TestAppControllerRowNav(unittest.TestCase):
    """カレント行移動。"""

    def setUp(self) -> None:
        setting_store.reset_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "config.json"
        self.patcher = patch(
            "src.infra.setting_store.config_path",
            return_value=self.cfg,
        )
        self.patcher.start()
        self.controller = AppController()
        self.controller.state.excel = ExcelData(
            headers=["a", "b"],
            rows=[["1", "2"], ["3", "4"], ["5", "6"]],
        )
        self.controller.state.current_row_index = 1

    def tearDown(self) -> None:
        self.patcher.stop()
        setting_store.reset_cache()
        self.tmp.cleanup()

    def test_start_failure_clears_running_flag(self) -> None:
        self.controller.state.commands = ["[Enter]"]
        self.controller._recalc_scope()
        with (
            patch.object(
                self.controller,
                "_resolve_target_hwnd",
                return_value=1,
            ),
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
                self.controller._engine,
                "start",
                side_effect=RuntimeError(""),
            ),
        ):
            message = self.controller.start_input()
        self.assertEqual(message, "RuntimeError")
        self.assertFalse(self.controller.state.is_inputting)

    def test_shutdown_stops_running_input(self) -> None:
        self.controller.state.is_inputting = True
        with patch.object(self.controller._engine, "stop") as stop:
            with patch.object(self.controller._engine, "join") as join:
                self.controller.shutdown(skip_save=True)
        stop.assert_called_once()
        join.assert_called_once()
        self.assertTrue(self.controller._closing)

    def test_shutdown_stops_and_releases_recorder(self) -> None:
        recorder = MagicMock()
        self.controller._recorder = recorder
        self.controller.state.is_recording = True
        self.controller.shutdown(skip_save=True)
        recorder.stop.assert_called_once()
        self.assertIsNone(self.controller._recorder)
        self.assertFalse(self.controller.state.is_recording)

    def test_shutdown_retains_recorder_when_hook_cleanup_fails(self) -> None:
        recorder = MagicMock()
        recorder.stop.side_effect = RuntimeError("hook active")
        self.controller._recorder = recorder
        self.controller.state.is_recording = True
        with patch("src.infra.app_log.write_exception") as log:
            self.controller.shutdown(skip_save=True)
        recorder.stop.assert_called_once()
        self.assertIs(self.controller._recorder, recorder)
        self.assertTrue(self.controller.state.is_recording)
        log.assert_called_once()

    def test_ui_invoke_times_out_without_running_late(self) -> None:
        queued: list[object] = []
        ran: list[str] = []
        errors: list[BaseException] = []
        self.controller.set_main_thread_runner(queued.append)

        def worker() -> None:
            try:
                self.controller._invoke_on_main_sync(
                    lambda: ran.append("ran"),
                )
            except BaseException as exc:
                errors.append(exc)

        with patch("src.controller.run_control.UI_INVOKE_TIMEOUT_SEC", 0.05):
            thread = threading.Thread(target=worker)
            thread.start()
            thread.join(1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], TimeoutError)
        self.assertEqual(str(errors[0]), UI_THREAD_TIMEOUT)
        self.assertEqual(len(queued), 1)
        queued[0]()
        self.assertEqual(ran, [])

    def test_load_data_closes_workbook_without_sheets(self) -> None:
        closed: list[bool] = []
        book = CellWorkbook(
            sheet_names=[],
            sheet_name_map={},
            _close_source=lambda: closed.append(True),
        )
        excel = ExcelData(headers=[], rows=[], workbook=book)
        with patch("src.controller.data_session.read_data", return_value=excel):
            message = self.controller.load_data("empty.xlsx")
        self.assertEqual(message, "シートがありません。")
        self.assertEqual(closed, [True])
        self.assertEqual(self.controller.state.excel.headers, ["a", "b"])

    def test_import_scenario_replaces_commands(self) -> None:
        text = json.dumps(
            {
                "version": 3,
                "scenario_name": "Imported",
                "trigger_command": "Ctrl+Shift+I",
                "flows": [{"label": "移動", "command": "[Tab],[Enter]"}],
            },
        )
        error = self.controller.import_scenario_text(text)
        self.assertIsNone(error)
        self.assertEqual(self.controller.state.scenario_name, "Imported")
        self.assertEqual(
            self.controller.state.commands,
            ["[Tab],[Enter]"],
        )
        saved = json.loads(self.cfg.read_text(encoding="utf-8"))
        self.assertEqual(saved["scenario_name"], "Imported")

    def test_apply_settings_updates_scenario_name(self) -> None:
        error = self.controller.apply_settings(
            "Ctrl+Shift+I",
            80,
            10,
            False,
            False,
            "朝礼",
        )
        self.assertIsNone(error)
        self.assertEqual(self.controller.state.scenario_name, "朝礼")
        self.assertEqual(self.controller.state.command_interval_ms, 80)

    def test_apply_settings_reports_hotkey_failure(self) -> None:
        self.controller.state.is_trigger_armed = True
        with patch.object(HotkeyListener, "start", return_value=False):
            error = self.controller.apply_settings(
                "Ctrl+Shift+I",
                100,
                10,
                False,
                False,
                "Scenario",
            )
        self.assertIsNone(error)
        self.assertEqual(self.controller.pending_error, HOTKEY_REGISTER_FAILED)
        self.assertEqual(
            self.controller.state.status_message,
            HOTKEY_REGISTER_FAILED,
        )

    def test_apply_settings_rejects_bad_scenario_name(self) -> None:
        self.controller.state.scenario_name = "Keep"
        self.controller.state.command_interval_ms = 100
        error = self.controller.apply_settings(
            "Ctrl+Shift+I",
            50,
            10,
            False,
            False,
            "a/b",
        )
        self.assertIsNotNone(error)
        self.assertEqual(self.controller.state.scenario_name, "Keep")
        self.assertEqual(self.controller.state.command_interval_ms, 100)

    def test_corrupt_config_sets_pending_error(self) -> None:
        setting_store.reset_cache()
        self.cfg.write_text("{", encoding="utf-8")
        controller = AppController()
        self.assertIn("退避", controller.pending_error or "")
        backup = self.cfg.with_name("config.json.bak")
        self.assertEqual(backup.read_text(encoding="utf-8"), "{")

    def test_import_scenario_rejects_invalid_json(self) -> None:
        self.controller.set_command(0, "[Tab]")
        error = self.controller.import_scenario_text("{")
        self.assertIn("JSON", error or "")
        self.assertEqual(self.controller.state.commands[0], "[Tab]")

    def test_first_row(self) -> None:
        self.controller.first_row()
        self.assertEqual(self.controller.state.current_row_index, 0)

    def test_last_row(self) -> None:
        self.controller.last_row()
        self.assertEqual(self.controller.state.current_row_index, 2)

    def test_normal_completion_advances_row(self) -> None:
        self.controller.state.current_row_index = 0
        self.controller.state.is_inputting = True
        self.controller._on_input_complete(None)
        self.assertEqual(self.controller.state.current_row_index, 1)
        self.assertFalse(self.controller.state.is_inputting)
        self.assertNotEqual(
            self.controller.state.status_message,
            INPUT_COMPLETE_LAST_ROW,
        )

    def test_ended_keeps_row(self) -> None:
        self.controller.state.current_row_index = 0
        self.controller.state.is_inputting = True
        self.controller._on_input_ended("終了（フロー1: フロー制御の条件が成立）")
        self.assertEqual(self.controller.state.current_row_index, 0)
        self.assertFalse(self.controller.state.is_inputting)
        self.assertEqual(
            self.controller.state.status_message,
            "終了（フロー1: フロー制御の条件が成立）",
        )

    def test_complete_with_message_is_treated_as_ended(self) -> None:
        self.controller.state.current_row_index = 0
        self.controller.state.is_inputting = True
        self.controller._on_input_complete("終了（フロー1: [Stop]）")
        self.assertEqual(self.controller.state.current_row_index, 0)

    def test_last_row_completion_stays(self) -> None:
        self.controller.state.current_row_index = 2
        self.controller.state.is_inputting = True
        self.controller._on_input_complete(None)
        self.assertEqual(self.controller.state.current_row_index, 2)
        self.assertEqual(
            self.controller.state.status_message,
            INPUT_COMPLETE_LAST_ROW,
        )

    def test_finish_notice_off_by_default(self) -> None:
        self.controller.state.is_inputting = True
        self.controller._on_input_complete(None)
        self.assertIsNone(self.controller.pending_finish_notice)

    def test_finish_notice_on_complete(self) -> None:
        self.controller.state.notify_on_finish = True
        self.controller.state.current_row_index = 0
        self.controller.state.is_inputting = True
        self.controller._on_input_complete(None)
        self.assertEqual(
            self.controller.pending_finish_notice,
            (
                FINISH_NOTIFY_COMPLETE_TITLE,
                FINISH_NOTIFY_COMPLETE_DEFAULT,
                "info",
            ),
        )

    def test_finish_notice_on_last_row_complete(self) -> None:
        self.controller.state.notify_on_finish = True
        self.controller.state.current_row_index = 2
        self.controller.state.is_inputting = True
        self.controller._on_input_complete(None)
        self.assertEqual(
            self.controller.pending_finish_notice,
            (
                FINISH_NOTIFY_COMPLETE_TITLE,
                INPUT_COMPLETE_LAST_ROW,
                "info",
            ),
        )

    def test_finish_notice_on_ended(self) -> None:
        self.controller.state.notify_on_finish = True
        self.controller.state.is_inputting = True
        message = "終了（フロー1: [Stop]）"
        self.controller._on_input_ended(message)
        self.assertEqual(
            self.controller.pending_finish_notice,
            (FINISH_NOTIFY_ENDED_TITLE, message, "info"),
        )

    def test_finish_notice_on_stopped(self) -> None:
        self.controller.state.notify_on_finish = True
        self.controller.state.is_inputting = True
        self.controller._on_input_stopped(INPUT_ABORTED)
        self.assertEqual(
            self.controller.pending_finish_notice,
            (
                FINISH_NOTIFY_STOPPED_TITLE,
                INPUT_ABORTED,
                "warning",
            ),
        )
        self.assertIsNone(self.controller.pending_error)

    def test_finish_notice_on_failsafe_when_enabled(self) -> None:
        self.controller.state.notify_on_finish = True
        self.controller.state.is_inputting = True
        self.controller._on_input_stopped(FAILSAFE_STOPPED)
        self.assertEqual(
            self.controller.pending_finish_notice,
            (
                FINISH_NOTIFY_STOPPED_TITLE,
                FAILSAFE_STOPPED,
                "warning",
            ),
        )
        self.assertIsNone(self.controller.pending_error)

    def test_failsafe_sets_pending_error_when_notice_off(self) -> None:
        self.controller.state.is_inputting = True
        self.controller._on_input_stopped(FAILSAFE_STOPPED)
        self.assertIsNone(self.controller.pending_finish_notice)
        self.assertEqual(self.controller.pending_error, FAILSAFE_STOPPED)

    def test_finish_notice_on_error(self) -> None:
        self.controller.state.notify_on_finish = True
        self.controller.state.is_inputting = True
        self.controller._on_input_error("対象ウィンドウが見つかりません。")
        self.assertEqual(
            self.controller.pending_finish_notice,
            (
                FINISH_NOTIFY_ERROR_TITLE,
                "対象ウィンドウが見つかりません。",
                "error",
            ),
        )
        self.assertIsNone(self.controller.pending_error)

    def test_error_sets_pending_error_when_notice_off(self) -> None:
        self.controller.state.is_inputting = True
        self.controller._on_input_error("対象ウィンドウが見つかりません。")
        self.assertIsNone(self.controller.pending_finish_notice)
        self.assertEqual(
            self.controller.pending_error,
            "対象ウィンドウが見つかりません。",
        )

    def test_sheet_grid_cache_retains_only_active_sheet(self) -> None:
        workbook = CellWorkbook(
            sheet_names=["one", "two", "three"],
            sheet_name_map={"one": "one", "two": "two", "three": "three"},
            _read_grid=lambda name: SheetGrid(
                name=name,
                values=[[name]],
                row_count=1,
                column_count=1,
            ),
        )
        self.controller.state.excel = ExcelData(
            headers=[],
            rows=[],
            workbook=workbook,
        )
        self.controller.state.current_sheet_name = "one"
        first = self.controller.current_sheet_grid()
        self.assertIsNotNone(first)
        self.assertEqual(set(self.controller._sheet_grid_cache), {"one"})

        self.controller.set_current_sheet("two")
        self.assertEqual(self.controller._sheet_grid_cache, {})
        second = self.controller.current_sheet_grid()
        self.assertIsNotNone(second)
        self.assertEqual(set(self.controller._sheet_grid_cache), {"two"})

        self.controller.set_current_sheet("three")
        self.assertEqual(self.controller._sheet_grid_cache, {})
        third = self.controller.current_sheet_grid()
        self.assertIsNotNone(third)
        self.assertEqual(set(self.controller._sheet_grid_cache), {"three"})
        workbook.close()

    def test_sheet_view_for_table_data(self) -> None:
        self.assertEqual(self.controller.data_sheet_names(), ["CSV"])
        self.controller.set_current_sheet("CSV")
        grid = self.controller.current_sheet_grid()
        self.assertIsNotNone(grid)
        assert grid is not None
        self.assertEqual(grid.values[0], ["a", "b"])
        self.assertEqual(grid.values[1], ["1", "2"])
        self.controller.set_data_view_mode("sheet")
        self.assertEqual(self.controller.state.data_view_mode, "sheet")
        self.controller.set_data_view_mode("row")
        self.assertEqual(self.controller.state.data_view_mode, "table")


class TestAppControllerFlows(unittest.TestCase):
    """フロー操作・オートセーブ。"""

    def setUp(self) -> None:
        setting_store.reset_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "config.json"
        self.patcher = patch(
            "src.infra.setting_store.config_path",
            return_value=self.cfg,
        )
        self.patcher.start()
        self.controller = AppController()
        self.controller.set_command(0, "[Tab]")
        self.controller.set_command(1, "[Space]")

    def tearDown(self) -> None:
        self.patcher.stop()
        setting_store.reset_cache()
        self.tmp.cleanup()

    def test_insert_after_selected_row(self) -> None:
        self.controller.set_label(0, "Tab1")
        new_index = self.controller.insert_flow_after(0)
        self.assertEqual(new_index, 1)
        self.assertEqual(self.controller.state.commands[0], "[Tab]")
        self.assertEqual(self.controller.state.commands[1], "")
        self.assertEqual(self.controller.state.commands[2], "[Space]")
        self.assertEqual(self.controller.state.flow_labels[0], "Tab1")

    def test_swap_flows(self) -> None:
        self.controller.move_flow_down(0)
        self.assertEqual(self.controller.state.commands[0], "[Space]")
        self.assertEqual(self.controller.state.commands[1], "[Tab]")

    def test_swap_flows_moves_sent_data(self) -> None:
        self.controller.state.flow_evaluated_values = ["tab-sent", "space-sent"]
        self.controller.move_flow_down(0)
        self.assertEqual(
            self.controller.state.flow_evaluated_values,
            ["space-sent", "tab-sent"],
        )

    def test_insert_flow_keeps_sent_data_aligned(self) -> None:
        self.controller.state.flow_evaluated_values = ["tab-sent", "space-sent"]
        self.controller.insert_flow_after(0)
        self.assertEqual(
            self.controller.state.flow_evaluated_values,
            ["tab-sent", "", "space-sent"],
        )

    def test_insert_flow_before_selected_row(self) -> None:
        new_index = self.controller.insert_flow_before(1)
        self.assertEqual(new_index, 1)
        self.assertEqual(
            self.controller.state.commands,
            ["[Tab]", "", "[Space]"],
        )

    def test_insert_flow_command_before(self) -> None:
        new_index = self.controller.insert_flow_command(
            1,
            "[Data:請求書,B3]",
            before=True,
        )
        self.assertEqual(new_index, 1)
        self.assertEqual(
            self.controller.state.commands,
            ["[Tab]", "[Data:請求書,B3]", "[Space]"],
        )
        self.assertEqual(self.controller.state.flow_labels[1], "")

    def test_insert_flow_command_after(self) -> None:
        new_index = self.controller.insert_flow_command(
            0,
            "[Data:sheet1,A1]",
            before=False,
        )
        self.assertEqual(new_index, 1)
        self.assertEqual(
            self.controller.state.commands,
            ["[Tab]", "[Data:sheet1,A1]", "[Space]"],
        )

    def test_insert_flow_command_numeric_sheet_not_column(self) -> None:
        self.controller.state.excel = ExcelData(
            headers=["a", "b", "c", "1行目の値"],
            rows=[["1", "2", "3", "4"]],
        )
        new_index = self.controller.insert_flow_command(
            0,
            "[Data:04,A2]",
            before=False,
        )
        self.assertEqual(new_index, 1)
        self.assertEqual(self.controller.state.commands[1], "[Data:04,A2]")
        self.assertNotIn("1行目の値", self.controller.state.commands[1])

    def test_append_flow_command_to_empty_row(self) -> None:
        self.controller.set_command(1, "")
        new_index = self.controller.append_flow_command(
            1,
            "[Data:請求書,B3]",
        )
        self.assertEqual(new_index, 1)
        self.assertEqual(
            self.controller.state.commands,
            ["[Tab]", "[Data:請求書,B3]"],
        )

    def test_append_flow_command_joins_with_comma(self) -> None:
        new_index = self.controller.append_flow_command(
            0,
            "[Data:sheet1,A1]",
        )
        self.assertEqual(new_index, 0)
        self.assertEqual(
            self.controller.state.commands,
            ["[Tab],[Data:sheet1,A1]", "[Space]"],
        )

    def test_append_flow_command_busy_or_empty(self) -> None:
        self.controller.state.is_inputting = True
        self.assertIsNone(
            self.controller.append_flow_command(0, "[Data:data,A1]"),
        )
        self.controller.state.is_inputting = False
        self.assertIsNone(self.controller.append_flow_command(0, "  "))
        self.controller.state.commands = []
        self.assertIsNone(
            self.controller.append_flow_command(0, "[Data:data,A1]"),
        )

    def test_autosave_on_command_edit(self) -> None:
        self.controller.set_command(0, "[Enter]")
        self.assertTrue(self.cfg.exists())
        data = json.loads(self.cfg.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 3)
        self.assertEqual(data["flows"][0]["command"], "[Enter]")

    def test_set_flow_column_widths_autosaves(self) -> None:
        widths = {
            "order": 40,
            "label": 80,
            "command": 200,
            "sent": 100,
            "flow": 150,
        }
        self.controller.set_flow_column_widths(widths)
        self.assertEqual(self.controller.state.flow_column_widths, widths)
        data = json.loads(self.cfg.read_text(encoding="utf-8"))
        self.assertEqual(data["flow_column_widths"], widths)

    def test_set_flow_column_widths_rejects_invalid(self) -> None:
        self.controller.set_flow_column_widths({"order": 40})
        self.assertEqual(self.controller.state.flow_column_widths, {})

    def test_field_migration_on_load_data(self) -> None:
        self.controller.state.commands = ["[Tab]"]
        self.controller.state.migration_fields = ["a"]
        self.controller.state.excel = ExcelData(headers=["a", "b"], rows=[["1", "2"]])
        self.controller._apply_field_migration()
        self.assertIn("[Table:1]", self.controller.state.commands[0])
        self.assertEqual(self.controller.state.migration_fields[0], "")

    def test_clear_data_keeps_data_folder(self) -> None:
        self.controller.state.data_folder = r"C:\data"
        self.controller.state.excel_path = r"C:\data\sample.xlsx"
        self.controller.state.excel = ExcelData(
            headers=["a"],
            rows=[["1"]],
        )
        self.controller.clear_data()
        self.assertIsNone(self.controller.state.excel)
        self.assertEqual(self.controller.state.excel_path, "")
        self.assertEqual(self.controller.state.data_folder, r"C:\data")
        self.controller._autosave()
        data = json.loads(self.cfg.read_text(encoding="utf-8"))
        self.assertEqual(data["data_folder"], r"C:\data")
        self.assertEqual(data.get("data_file", ""), "")

    def _write_sample_csv(self) -> Path:
        path = Path(self.tmp.name) / "sample.csv"
        path.write_text("a,b\n1,2\n", encoding="utf-8")
        return path

    def test_load_data_persists_full_path(self) -> None:
        csv_path = self._write_sample_csv()
        err = self.controller.load_data(str(csv_path))
        self.assertIsNone(err)
        resolved = str(csv_path.resolve())
        self.assertEqual(self.controller.state.excel_path, resolved)
        data = json.loads(self.cfg.read_text(encoding="utf-8"))
        self.assertEqual(data["data_file"], resolved)
        self.assertEqual(data["data_folder"], str(csv_path.parent.resolve()))

    def test_startup_reloads_saved_data_file(self) -> None:
        csv_path = self._write_sample_csv()
        self.assertIsNone(self.controller.load_data(str(csv_path)))
        setting_store._active = None
        other = AppController()
        with patch.object(other, "_restart_hotkey_listener"):
            other.startup()
        try:
            self.assertIsNotNone(other.state.excel)
            assert other.state.excel is not None
            self.assertEqual(other.state.excel.headers, ["a", "b"])
            self.assertEqual(
                other.state.excel_path,
                str(csv_path.resolve()),
            )
            self.assertEqual(other.state.status_message, "データ読込完了")
        finally:
            other.shutdown(skip_save=True)

    def test_startup_missing_data_file_shows_error(self) -> None:
        missing = Path(self.tmp.name) / "gone.csv"
        self.controller.state.excel_path = str(missing)
        with patch.object(self.controller, "_restart_hotkey_listener"):
            self.controller.startup()
        self.assertIsNone(self.controller.state.excel)
        self.assertEqual(
            self.controller.state.status_message,
            "ファイルが見つかりません。",
        )
        self.assertEqual(self.controller.state.excel_path, str(missing))

    def test_clear_data_resets_flow_sent_data(self) -> None:
        self.controller.state.flow_evaluated_values = ["sent", "old"]
        self.controller.state.excel = ExcelData(
            headers=["a"],
            rows=[["1"]],
        )
        self.controller.clear_data()
        self.assertEqual(self.controller.state.flow_evaluated_values, ["", ""])

    def test_status_bar_text_shows_notice_message(self) -> None:
        self.controller.state.status_message = "無効なスキップ: フロー99（存在しません）"
        self.assertEqual(
            self.controller.status_bar_text(),
            "無効なスキップ: フロー99（存在しません）",
        )

    @patch("src.infra.setting_store.save_settings")
    def test_try_save_returns_error_on_permission_denied(
        self,
        save: MagicMock,
    ) -> None:
        save.side_effect = PermissionError("Access denied")
        err = self.controller.try_save()
        self.assertIsNotNone(err)
        self.assertIn("保存に失敗", err or "")

    @patch("src.infra.setting_store.save_settings")
    def test_autosave_sets_pending_error_on_save_failure(
        self,
        save: MagicMock,
    ) -> None:
        save.side_effect = PermissionError("Access denied")
        self.controller._autosave()
        self.assertIsNotNone(self.controller.pending_error)

    def test_on_input_progress_updates_processing_flow(self) -> None:
        self.controller.state.is_inputting = True
        self.controller._on_input_progress(3)
        self.assertEqual(self.controller.state.processing_flow_order, 3)

    def test_can_input_cell_ref_without_table_rows(self) -> None:
        from src.domain.models import CellWorkbook

        self.controller.set_command(0, "[Data:sheet1,A2]")
        self.controller.state.excel = ExcelData(
            headers=[],
            rows=[],
            workbook=CellWorkbook(
                sheet_names=["sheet1"],
                sheet_name_map={"sheet1": "sheet1"},
                cells={"sheet1": {"A2": "x"}},
            ),
        )
        self.assertTrue(self.controller.can_input())
        self.assertFalse(self.controller.has_excel_rows())
        self.assertEqual(self.controller.data_row_label_text(), "セル参照")

    def test_can_input_cell_ref_without_workbook(self) -> None:
        self.controller.set_command(0, "[Data:sheet1,A2]")
        self.controller.state.excel = ExcelData(
            headers=["a"],
            rows=[["1"]],
            workbook=None,
        )
        self.assertFalse(self.controller.can_input())

    def test_can_input_csv_data_and_table(self) -> None:
        from src.domain.scope import resolve_cell_value, resolve_data_value

        csv_path = Path(self.tmp.name) / "sample.csv"
        csv_path.write_text(
            "name,rel\nYamada,Tokyo\n",
            encoding="utf-8-sig",
        )
        err = self.controller.load_data(str(csv_path))
        self.assertIsNone(err)
        excel = self.controller.state.excel
        self.assertIsNotNone(excel)
        assert excel is not None
        self.assertEqual(self.controller.data_sheet_names(), ["sample"])
        self.controller.set_command(0, "[Table:1]")
        self.assertTrue(self.controller.can_input())
        self.assertEqual(resolve_data_value(excel, 0, 1), "Yamada")
        self.controller.set_command(0, "[Data:sample,B2]")
        self.assertTrue(self.controller.can_input())
        self.assertEqual(resolve_cell_value(excel, "sample", "B2"), "Tokyo")
        self.controller.set_command(0, "[Data:[CurrentSheet],A2]")
        self.assertTrue(self.controller.can_input())

    def test_can_input_xlsx_data_cell(self) -> None:
        from openpyxl import Workbook

        xlsx_path = Path(self.tmp.name) / "form.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "data"
        ws.append(["name", "rel"])
        ws.append(["Yamada", "Tokyo"])
        wb.save(xlsx_path)
        wb.close()
        try:
            err = self.controller.load_data(str(xlsx_path))
            self.assertIsNone(err)
            self.controller.set_command(0, "[Table:1]")
            self.assertTrue(self.controller.can_input())
            self.controller.set_command(0, "[Data:data,B2]")
            self.assertTrue(self.controller.can_input())
        finally:
            self.controller.clear_data()

    @patch("src.domain.now_format.local_now")
    def test_can_input_nested_now_sheet(
        self,
        mock_now: MagicMock,
    ) -> None:
        from datetime import datetime

        from src.domain.models import CellWorkbook

        mock_now.return_value = datetime(2026, 9, 8)
        self.controller.set_command(0, "[Data:[Now:00],A2]")
        self.controller.state.excel = ExcelData(
            headers=[],
            rows=[],
            workbook=CellWorkbook(
                sheet_names=["08"],
                sheet_name_map={"08": "08"},
                cells={"08": {"A2": "x"}},
            ),
        )
        self.assertTrue(self.controller.can_input())

    @patch("src.domain.now_format.local_now")
    def test_can_input_nested_now_missing_today_sheet(
        self,
        mock_now: MagicMock,
    ) -> None:
        from datetime import datetime

        from src.domain.models import CellWorkbook

        mock_now.return_value = datetime(2026, 9, 9)
        self.controller.set_command(0, "[Data:[Now:00],A2]")
        self.controller.state.excel = ExcelData(
            headers=[],
            rows=[],
            workbook=CellWorkbook(
                sheet_names=["08"],
                sheet_name_map={"08": "08"},
                cells={"08": {"A2": "x"}},
            ),
        )
        self.assertFalse(self.controller.can_input())

    def test_can_input_cell_ref_unknown_sheet(self) -> None:
        from src.domain.models import CellWorkbook

        self.controller.set_command(0, "[Data:missing,A1]")
        self.controller.state.excel = ExcelData(
            headers=[],
            rows=[],
            workbook=CellWorkbook(
                sheet_names=["sheet1"],
                sheet_name_map={"sheet1": "sheet1"},
                cells={"sheet1": {}},
            ),
        )
        self.assertFalse(self.controller.can_input())

    def test_can_input_current_sheet_nested(self) -> None:
        from src.domain.models import CellWorkbook

        self.controller.set_command(0, "[Data:[CurrentSheet],A2]")
        self.controller.state.excel = ExcelData(
            headers=[],
            rows=[],
            workbook=CellWorkbook(
                sheet_names=["請求書"],
                sheet_name_map={"請求書": "請求書"},
                cells={"請求書": {"A2": "x"}},
            ),
        )
        self.controller.state.current_sheet_name = "請求書"
        self.assertTrue(self.controller.can_input())

    def test_nested_current_sheet_empty_uses_selection_message(self) -> None:
        from src.domain.models import CellWorkbook

        self.controller.set_command(0, "[Data:[CurrentSheet],A1]")
        self.controller.state.excel = ExcelData(
            headers=[],
            rows=[],
            workbook=CellWorkbook(
                sheet_names=["S"],
                sheet_name_map={"s": "S"},
                cells={},
            ),
        )
        self.controller.state.current_sheet_name = "   "
        self.assertEqual(
            self.controller.input_block_reason(),
            "カレントシートが選択されていません。",
        )

    def test_can_input_current_sheet_empty_rejected(self) -> None:
        self.controller.set_command(0, "[CurrentSheet]")
        self.controller.state.current_sheet_name = ""
        self.assertFalse(self.controller.can_input())
        self.assertEqual(
            self.controller.input_block_reason(),
            "カレントシートが選択されていません。",
        )

    def test_block_reason_names_missing_sheet(self) -> None:
        from src.domain.models import CellWorkbook

        self.controller.set_command(0, "[Data:missing,A1]")
        self.controller.state.excel = ExcelData(
            headers=[],
            rows=[],
            workbook=CellWorkbook(
                sheet_names=["sheet1"],
                sheet_name_map={"sheet1": "sheet1"},
                cells={"sheet1": {}},
            ),
        )
        self.assertEqual(
            self.controller.input_block_reason(),
            "シート「missing」が見つかりません。",
        )

    def test_data_after_blank_flow_does_not_block(self) -> None:
        self.controller.set_command(0, "[Tab]")
        self.controller.set_command(1, "")
        self.controller.set_command(2, "[Data:missing,A1]")
        self.assertTrue(self.controller.can_input())


if __name__ == "__main__":
    unittest.main()
