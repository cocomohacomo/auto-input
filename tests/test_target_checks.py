"""開始前の入力先の確認: 管理者として動くアプリ（P1-7）、前面ウィンドウが無い（P1-8）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.app_controller import AppController
from src.infra import process_elevation, setting_store
from src.messages import NO_FOREGROUND_TARGET, NO_INPUT_DESKTOP, TARGET_ELEVATED


class TestStartChecks(unittest.TestCase):
    def setUp(self) -> None:
        setting_store.reset_cache()
        self.tmp = tempfile.TemporaryDirectory()
        cfg = patch("src.infra.setting_store.config_path", return_value=Path(self.tmp.name) / "config.json")
        cfg.start()
        self.addCleanup(cfg.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(setting_store.reset_cache)
        self.controller = AppController()
        self.addCleanup(self.controller.shutdown)
        self.controller.state.commands = ["[Enter]"]
        self.controller._recalc_scope()

    def test_lock_screen_or_uac_gets_its_own_message(self) -> None:
        with patch("src.infra.win_window.get_foreground_hwnd", return_value=0):
            self.assertEqual(self.controller.start_input(), NO_INPUT_DESKTOP)

    def test_own_window_in_front_keeps_the_usual_message(self) -> None:
        self.controller._self_hwnd = 55
        with patch("src.infra.win_window.get_foreground_hwnd", return_value=55):
            self.assertEqual(self.controller.start_input(), NO_FOREGROUND_TARGET)

    def test_elevated_target_is_refused_before_sending(self) -> None:
        with patch.object(self.controller, "_resolve_target_hwnd", return_value=10), patch(
            "src.infra.win_window.is_valid_target", return_value=True
        ), patch.object(process_elevation, "window_process_elevated", return_value=True), patch.object(
            process_elevation, "current_process_elevated", return_value=False
        ), patch.object(self.controller._engine, "start") as start:
            self.assertEqual(self.controller.start_input(), TARGET_ELEVATED)
        start.assert_not_called()
        self.assertFalse(self.controller.state.is_inputting)


class TestElevationRule(unittest.TestCase):
    def check(self, target: bool | None, own: bool | None) -> bool:
        with patch.object(process_elevation, "window_process_elevated", return_value=target), patch.object(
            process_elevation, "current_process_elevated", return_value=own
        ):
            return process_elevation.input_blocked_by_elevation(1)

    def test_only_a_sure_mismatch_blocks(self) -> None:
        self.assertTrue(self.check(True, False))
        self.assertFalse(self.check(True, True), "両方とも管理者なら届く")
        self.assertFalse(self.check(False, False))
        self.assertFalse(self.check(None, False), "分からないときは止めない")
        self.assertFalse(self.check(True, None), "分からないときは止めない")

    def test_no_window_is_unknown(self) -> None:
        self.assertIsNone(process_elevation.window_process_elevated(0))


if __name__ == "__main__":
    unittest.main()
