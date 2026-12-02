"""起動まわりの安全策: データフォルダ（P0-2）、例外の記録（P0-3）、二重起動の防止（P0-4）。"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from src import paths
from src.infra import app_log, crash_report, single_instance


class TestDataFolder(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.exe_dir = root / "app"
        self.appdata = root / "roaming"
        self.exe_dir.mkdir()
        self.appdata.mkdir()
        env = {"APPDATA": str(self.appdata), "AUTO_INPUT_DATA_DIR": ""}
        patches = [
            patch.dict(os.environ, env),
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "executable", str(self.exe_dir / "Auto-Input.exe")),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_frozen_exe_keeps_settings_in_appdata(self) -> None:
        self.assertFalse(paths.is_portable())
        self.assertEqual(paths.data_dir(), self.appdata / "Auto-Input")
        self.assertEqual(paths.config_path(), self.appdata / "Auto-Input" / "config.json")

    def test_portable_marker_keeps_settings_beside_the_exe(self) -> None:
        (self.exe_dir / paths.PORTABLE_MARKER).write_text("", encoding="utf-8")
        self.assertTrue(paths.is_portable())
        self.assertEqual(paths.config_path(), self.exe_dir / "config.json")

    def test_override_wins(self) -> None:
        with patch.dict(os.environ, {"AUTO_INPUT_DATA_DIR": str(self.exe_dir / "x")}):
            self.assertEqual(paths.data_dir(), self.exe_dir / "x")

    def test_log_and_error_folder_follow_the_data_folder(self) -> None:
        with patch.dict(os.environ, {"AUTO_INPUT_LOG": ""}):
            self.assertEqual(app_log.log_path(), self.appdata / "Auto-Input" / "Auto-Input.log")

    def test_old_config_beside_the_exe_is_copied_once(self) -> None:
        old = self.exe_dir / "config.json"
        old.write_text('{"version": 3}', encoding="utf-8")
        self.assertEqual(paths.migrate_legacy_data(), ["config.json"])
        new = self.appdata / "Auto-Input" / "config.json"
        self.assertEqual(new.read_text(encoding="utf-8"), '{"version": 3}')
        self.assertTrue(old.exists(), "旧版に戻せるよう元は残す")
        new.write_text('{"version": 3, "changed": true}', encoding="utf-8")
        self.assertEqual(paths.migrate_legacy_data(), [], "2 回目は上書きしない")
        self.assertIn("changed", new.read_text(encoding="utf-8"))

    def test_no_migration_in_portable_mode(self) -> None:
        (self.exe_dir / paths.PORTABLE_MARKER).write_text("", encoding="utf-8")
        (self.exe_dir / "config.json").write_text("{}", encoding="utf-8")
        self.assertEqual(paths.migrate_legacy_data(), [])

    def test_migration_failure_does_not_stop_startup(self) -> None:
        (self.exe_dir / "config.json").write_text("{}", encoding="utf-8")
        with patch("src.paths.shutil.copy2", side_effect=PermissionError("denied")):
            self.assertEqual(paths.migrate_legacy_data(), [])


class TestCrashReport(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / "Auto-Input.log"
        env = patch.dict(os.environ, {"AUTO_INPUT_LOG": str(self.log)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(app_log.configure, app_log.log_level())

    def test_startup_failure_is_logged_and_shown(self) -> None:
        def broken() -> None:
            raise RuntimeError("no display")

        with patch.object(crash_report, "show_error_box") as box:
            self.assertEqual(crash_report.run_guarded(broken), 1)
        text = self.log.read_text(encoding="utf-8")
        self.assertIn("crash.startup", text)
        self.assertIn("RuntimeError: no display", text)
        shown = box.call_args.args[0]
        self.assertIn("起動できませんでした", shown)
        self.assertIn(str(self.log), shown)

    def test_crash_is_logged_even_when_logging_is_off(self) -> None:
        app_log.configure("off")
        with patch.object(crash_report, "show_error_box"):
            crash_report.run_guarded(lambda: (_ for _ in ()).throw(ValueError("x")))
        self.assertIn("ValueError", self.log.read_text(encoding="utf-8"))
        self.assertEqual(app_log.log_level(), "off")

    def test_thread_exceptions_are_logged(self) -> None:
        def worker() -> None:
            raise KeyError("lost")

        previous = threading.excepthook
        self.addCleanup(setattr, threading, "excepthook", previous)
        threading.excepthook = crash_report._thread_hook
        thread = threading.Thread(target=worker, name="runner")
        thread.start()
        thread.join()
        text = self.log.read_text(encoding="utf-8")
        self.assertIn("crash.thread_unhandled[runner]", text)
        self.assertIn("KeyError", text)

    def test_success_returns_zero(self) -> None:
        self.assertEqual(crash_report.run_guarded(lambda: None), 0)


class TestSingleInstance(unittest.TestCase):
    def test_second_instance_is_refused(self) -> None:
        with patch.object(single_instance.kernel32, "CreateMutexW", return_value=7), patch(
            "src.infra.single_instance.ctypes.get_last_error", return_value=single_instance.ERROR_ALREADY_EXISTS
        ), patch.object(single_instance.kernel32, "CloseHandle") as close:
            guard = single_instance.SingleInstance()
            self.assertFalse(guard.acquire())
        self.assertTrue(guard.already_running)
        close.assert_called_once_with(7)

    def test_first_instance_holds_the_mutex_until_release(self) -> None:
        with patch.object(single_instance.kernel32, "CreateMutexW", return_value=9), patch(
            "src.infra.single_instance.ctypes.get_last_error", return_value=0
        ), patch.object(single_instance.kernel32, "CloseHandle") as close:
            guard = single_instance.SingleInstance()
            self.assertTrue(guard.acquire())
            close.assert_not_called()
            guard.release()
            guard.release()
        close.assert_called_once_with(9)

    def test_mutex_failure_does_not_block_startup(self) -> None:
        with patch.object(single_instance.kernel32, "CreateMutexW", return_value=None):
            self.assertTrue(single_instance.SingleInstance().acquire())

    def test_run_app_brings_the_first_window_forward(self) -> None:
        from src.gui import app

        with patch("src.infra.single_instance.SingleInstance.acquire", return_value=False), patch(
            "src.infra.single_instance.bring_existing_to_front", return_value=True
        ) as front, patch("src.gui.app.tk.Tk") as tk_root:
            self.assertEqual(app.run_app(), 0)
        front.assert_called_once()
        tk_root.assert_not_called()


if __name__ == "__main__":
    unittest.main()
