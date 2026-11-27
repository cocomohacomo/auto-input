"""Phase 0-5 硬化の回帰テスト。"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from src.domain.empty_data_policy import (
    ON_EMPTY_ERROR,
    ON_EMPTY_WARN,
    empty_data_error,
)
from src.domain.flow_control import (
    ON_MATCH_SKIP_TO,
    SOURCE_CLIPBOARD,
    FlowControl,
)
from src.domain.models import ExcelData, ExecutionContext, InputStep, WindowTarget
from src.infra.image_match.pillow_engine import MatchResult
from src.infra.image_match.runner import run_locate
from src.infra.ui_invoke import invoke_sync
from src.services.data_reader import read_csv, read_data
from src.services.input_engine import InputEngine


class TestForceSaveWhileInputting(unittest.TestCase):
    """実行中でも force 保存できる。"""

    def test_try_save_force_while_inputting(self) -> None:
        from src.app_controller import AppController

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            cfg.write_text(
                json.dumps({"version": 3, "flows": [{"command": ""}]}),
                encoding="utf-8",
            )
            with patch("src.paths.config_path", return_value=cfg):
                with patch(
                    "src.app_controller.setting_store.load_settings",
                ) as load:
                    from src.infra.setting_store import SettingFile

                    load.return_value = SettingFile(commands=[""])
                    controller = AppController()
                    controller.state.is_inputting = True
                    controller.state.scenario_name = "ForceSave"
                    with patch(
                        "src.app_controller.setting_store.save_settings",
                    ) as save:
                        err = controller.try_save()
                        self.assertIsNone(err)
                        save.assert_not_called()
                        err = controller.try_save(force=True)
                        self.assertIsNone(err)
                        save.assert_called_once()


class TestEmptyDataPolicy(unittest.TestCase):
    """空データポリシー。"""

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_empty_data_error_stops(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        _press: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        done = MagicMock()
        error = MagicMock()
        engine = InputEngine(on_complete=done, on_error=error)
        steps = [InputStep(order=1, tokens=["data:1"])]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["name"], rows=[[""]]),
            current_row_index=0,
            on_empty_data=ON_EMPTY_ERROR,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        mock_window.window_exists.return_value = True
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        mock_clipboard.set_text.assert_not_called()
        error.assert_called_once()
        self.assertIn("空データ", error.call_args[0][0])
        done.assert_not_called()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_empty_data_skip_notices(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        _press: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        notice = MagicMock()
        done = MagicMock()
        engine = InputEngine(on_complete=done, on_notice=notice)
        steps = [InputStep(order=2, tokens=["data:1"])]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["name"], rows=[[""]]),
            current_row_index=0,
            on_empty_data="skip",
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        mock_window.window_exists.return_value = True
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        notice.assert_called()
        self.assertIn("空データ", notice.call_args[0][0])
        done.assert_called_once()

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_empty_data_warn_calls_warning(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        _press: MagicMock,
        _sleep: MagicMock,
    ) -> None:
        warn = MagicMock()
        notice = MagicMock()
        done = MagicMock()
        engine = InputEngine(
            on_complete=done,
            on_notice=notice,
            on_warning=warn,
        )
        steps = [InputStep(order=3, tokens=["data:1"])]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=["name"], rows=[[""]]),
            current_row_index=0,
            on_empty_data=ON_EMPTY_WARN,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        mock_window.window_exists.return_value = True
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        warn.assert_called_once()
        self.assertIn("【警告】", warn.call_args[0][0])
        done.assert_called_once()


class TestClipboardUnchangedSkipsFlowControl(unittest.TestCase):
    """未更新クリップボードではフロー制御を評価しない。"""

    @patch("src.services.input_engine.win_keyboard.check_failsafe")
    @patch("src.services.input_engine.time.sleep")
    @patch(
        "src.services.input_engine.win_clipboard.get_sequence_number",
        return_value=7,
    )
    @patch(
        "src.services.input_engine.win_clipboard.get_text",
        return_value="old",
    )
    @patch(
        "src.services.input_engine.time.monotonic",
        side_effect=[0.0, 0.0, 10.0],
    )
    def test_unchanged_does_not_skip(
        self,
        _clock: MagicMock,
        _text: MagicMock,
        _seq: MagicMock,
        _sleep: MagicMock,
        _failsafe: MagicMock,
    ) -> None:
        control = FlowControl(
            enabled=True,
            source=SOURCE_CLIPBOARD,
            on_match=ON_MATCH_SKIP_TO,
            value="old",
            target_flow=2,
        )
        engine = InputEngine()
        steps = [
            InputStep(order=1, tokens=["ctrl+c"], flow_control=control),
            InputStep(order=2, tokens=["tab"]),
        ]
        action, skip, _msg = engine._check_flow_control_after_clipboard(
            control,
            steps=steps,
            pc=0,
            flow_order=1,
            previous="old",
            previous_sequence=7,
        )
        self.assertEqual(action, "continue")
        self.assertIsNone(skip)


class TestMutationGuards(unittest.TestCase):
    """実行中は設定変更を拒否する。"""

    def test_load_data_blocked_while_inputting(self) -> None:
        from src.app_controller import AppController
        from src.infra.setting_store import SettingFile

        with patch(
            "src.app_controller.setting_store.load_settings",
            return_value=SettingFile(commands=[""]),
        ):
            controller = AppController()
        controller.state.is_inputting = True
        err = controller.load_data("dummy.csv")
        self.assertIsNotNone(err)
        self.assertIn("実行中", err or "")

    def test_set_command_blocked_while_inputting(self) -> None:
        from src.app_controller import AppController
        from src.infra.setting_store import SettingFile

        with patch(
            "src.app_controller.setting_store.load_settings",
            return_value=SettingFile(commands=["[Tab]"]),
        ):
            controller = AppController()
        controller.state.commands = ["[Tab]"]
        controller.state.is_inputting = True
        controller.set_command(0, "[Enter]")
        self.assertEqual(controller.state.commands[0], "[Tab]")

    def test_flow_and_settings_mutations_blocked_while_inputting(self) -> None:
        from src.app_controller import AppController
        from src.infra.setting_store import SettingFile

        with patch(
            "src.app_controller.setting_store.load_settings",
            return_value=SettingFile(commands=["[Tab]", "[Space]"]),
        ):
            controller = AppController()
        controller.state.commands = ["[Tab]", "[Space]"]
        controller.state.is_inputting = True

        self.assertIsNone(controller.insert_flow_after(0))
        self.assertFalse(controller.move_flow_down(0))
        self.assertIsNone(controller.remove_flow_at(0))
        error = controller.apply_settings(
            "Ctrl+Shift+I",
            5,
            1,
            True,
            True,
            "Changed",
        )

        self.assertIn("実行中", error or "")
        self.assertEqual(controller.state.commands, ["[Tab]", "[Space]"])
        self.assertNotEqual(controller.state.scenario_name, "Changed")


class TestImageMatchAbortOnTimeout(unittest.TestCase):
    """タイムアウト時に abort が渡りロックが解放される。"""

    def test_timeout_signals_abort_check(self) -> None:
        from src.infra.image_match.pillow_engine import ImageMatchTimeout
        from src.infra.image_match.runner import _LOCATE_LOCK

        saw_abort = threading.Event()
        release = threading.Event()

        class _Slow:
            def locate(
                self,
                *_args: object,
                abort_check=None,
                **_kwargs: object,
            ) -> MatchResult:
                deadline = threading.Event()
                while not deadline.wait(0.02):
                    if abort_check is not None:
                        try:
                            abort_check()
                        except ImageMatchTimeout:
                            saw_abort.set()
                            raise
                return MatchResult(0, 0, 1.0)

        template = Image.new("RGB", (2, 2), color=(1, 2, 3))
        screen = Image.new("RGB", (4, 4), color=(0, 0, 0))
        try:
            with self.assertRaises(ImageMatchTimeout):
                run_locate(
                    _Slow(),
                    template,
                    screen,
                    confidence=0.5,
                    timeout_sec=0.05,
                )
        finally:
            release.set()
            self.assertTrue(_LOCATE_LOCK.acquire(timeout=2))
            _LOCATE_LOCK.release()
        self.assertTrue(saw_abort.wait(timeout=2))


class TestInvokeSyncCancel(unittest.TestCase):
    """タイムアウト後の遅延実行を抑止する。"""

    def test_cancelled_wrapper_skips_fn(self) -> None:
        ran = threading.Event()
        hold = threading.Event()

        def schedule(callback: object) -> None:
            def later() -> None:
                hold.wait(timeout=2)
                callback()  # type: ignore[operator]

            threading.Thread(target=later, daemon=True).start()

        def fn() -> None:
            ran.set()

        with self.assertRaises(TimeoutError):
            invoke_sync(schedule, fn, timeout_sec=0.05)
        hold.set()
        self.assertFalse(ran.wait(timeout=0.3))


class TestCsvDelimiterAndEncoding(unittest.TestCase):
    """CSV 区切り推定。"""

    def test_read_tsv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.tsv"
            path.write_text("name\trel\nYamada\tTokyo\n", encoding="utf-8")
            data = read_csv(path)
            try:
                self.assertEqual(data.headers, ["name", "rel"])
                self.assertEqual(data.rows, [["Yamada", "Tokyo"]])
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_read_data_accepts_tsv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.tsv"
            path.write_text("a\tb\n1\t2\n", encoding="utf-8")
            data = read_data(path)
            try:
                self.assertEqual(data.headers, ["a", "b"])
                self.assertEqual(data.rows, [["1", "2"]])
            finally:
                if data.workbook is not None:
                    data.workbook.close()


class TestCellWorkbookContext(unittest.TestCase):
    """CellWorkbook の with 対応。"""

    def test_context_manager_closes(self) -> None:
        from src.domain.models import CellWorkbook

        closed = {"ok": False}

        book = CellWorkbook(
            sheet_names=["a"],
            sheet_name_map={"a": "a"},
            _close_source=lambda: closed.__setitem__("ok", True),
        )
        with book:
            pass
        self.assertTrue(closed["ok"])


class TestEmptyDataMessage(unittest.TestCase):
    def test_error_message(self) -> None:
        self.assertIn("停止", empty_data_error(3))


if __name__ == "__main__":
    unittest.main()
