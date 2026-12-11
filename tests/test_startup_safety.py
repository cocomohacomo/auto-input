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
        saved = dict(paths._writable_cache)
        self.addCleanup(lambda: (paths._writable_cache.clear(), paths._writable_cache.update(saved)))

    def _deny_exe_dir(self) -> None:
        """exe のフォルダに書き込めない状態（Program Files など）にする。"""
        paths._writable_cache[self.exe_dir] = False

    def test_settings_beside_the_exe_by_default(self) -> None:
        self.assertEqual(paths.data_dir(), self.exe_dir)
        self.assertEqual(paths.config_path(), self.exe_dir / "config.json")
        self.assertEqual(list(self.exe_dir.iterdir()), [], "試し書きのファイルを残さない")

    def test_falls_back_to_appdata_when_exe_dir_is_not_writable(self) -> None:
        self._deny_exe_dir()
        self.assertEqual(paths.data_dir(), self.appdata / "Auto-Input")
        self.assertEqual(paths.config_path(), self.appdata / "Auto-Input" / "config.json")

    def test_write_probe_detects_permission_error(self) -> None:
        paths._writable_cache.pop(self.exe_dir, None)
        with patch("src.paths.tempfile.mkstemp", side_effect=PermissionError("denied")):
            self.assertFalse(paths.is_writable_dir(self.exe_dir))
        self.assertEqual(paths.data_dir(), self.appdata / "Auto-Input", "結果は起動中保たれる")

    def test_write_probe_does_not_touch_predictable_legacy_name(self) -> None:
        legacy = self.exe_dir / f".auto-input-write-test-{os.getpid()}"
        legacy.write_bytes(b"preserve-me")
        paths._writable_cache.pop(self.exe_dir, None)

        self.assertTrue(paths.is_writable_dir(self.exe_dir))

        self.assertEqual(legacy.read_bytes(), b"preserve-me")
        self.assertEqual(
            [p.name for p in self.exe_dir.iterdir()],
            [legacy.name],
            "一意な試験ファイルだけを作成し、後始末する",
        )

    def test_write_probe_remains_writable_when_cleanup_fails(self) -> None:
        paths._writable_cache.pop(self.exe_dir, None)
        real_unlink = Path.unlink

        def fail_probe_unlink(path: Path, missing_ok: bool = False) -> None:
            if path.name.startswith(".auto-input-write-test-"):
                raise PermissionError("cleanup denied")
            real_unlink(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", fail_probe_unlink):
            self.assertTrue(paths.is_writable_dir(self.exe_dir))
        leftovers = list(self.exe_dir.glob(".auto-input-write-test-*"))
        self.assertEqual(len(leftovers), 1)
        leftovers[0].unlink()

    def test_write_probe_returns_false_when_close_fails(self) -> None:
        paths._writable_cache.pop(self.exe_dir, None)
        real_close = os.close

        def close_then_fail(fd: int) -> None:
            real_close(fd)
            raise OSError("close failed")

        with patch("src.paths.os.close", side_effect=close_then_fail):
            self.assertFalse(paths.is_writable_dir(self.exe_dir))
        self.assertEqual(list(self.exe_dir.iterdir()), [])

    def test_no_appdata_keeps_exe_dir(self) -> None:
        self._deny_exe_dir()
        with patch.dict(os.environ, {"APPDATA": ""}):
            self.assertEqual(paths.data_dir(), self.exe_dir)

    def test_override_wins(self) -> None:
        with patch.dict(os.environ, {"AUTO_INPUT_DATA_DIR": str(self.exe_dir / "x")}):
            self.assertEqual(paths.data_dir(), self.exe_dir / "x")

    def test_log_follows_the_data_folder(self) -> None:
        with patch.dict(os.environ, {"AUTO_INPUT_LOG": ""}):
            self.assertEqual(app_log.log_path(), self.exe_dir / "Auto-Input.log")
            self._deny_exe_dir()
            self.assertEqual(app_log.log_path(), self.appdata / "Auto-Input" / "Auto-Input.log")

    def test_config_beside_the_exe_is_copied_to_appdata_once(self) -> None:
        old = self.exe_dir / "config.json"
        old.write_text('{"version": 3}', encoding="utf-8")
        self._deny_exe_dir()
        self.assertEqual(paths.migrate_legacy_data(), ["config.json"])
        new = self.appdata / "Auto-Input" / "config.json"
        self.assertEqual(new.read_text(encoding="utf-8"), '{"version": 3}')
        self.assertTrue(old.exists(), "元は残す")
        new.write_text('{"version": 3, "changed": true}', encoding="utf-8")
        self.assertEqual(paths.migrate_legacy_data(), [], "2 回目は上書きしない")
        self.assertIn("changed", new.read_text(encoding="utf-8"))

    def test_config_in_appdata_is_copied_beside_the_exe(self) -> None:
        roaming = self.appdata / "Auto-Input"
        roaming.mkdir()
        (roaming / "config.json").write_text('{"version": 3}', encoding="utf-8")
        self.assertEqual(paths.migrate_legacy_data(), ["config.json"])
        self.assertEqual((self.exe_dir / "config.json").read_text(encoding="utf-8"), '{"version": 3}')

    def test_nothing_to_migrate(self) -> None:
        (self.exe_dir / "config.json").write_text("{}", encoding="utf-8")
        self.assertEqual(paths.migrate_legacy_data(), [])

    def test_migration_failure_does_not_publish_partial_config(self) -> None:
        old = self.exe_dir / "config.json"
        old.write_bytes(b'{"version": 3, "value": "original"}')
        self._deny_exe_dir()

        def copy_partial(_source: Path, destination: Path) -> None:
            destination.write_bytes(b'{"version":')
            raise OSError("simulated interrupted copy")

        with patch("src.paths.shutil.copy2", side_effect=copy_partial):
            self.assertEqual(paths.migrate_legacy_data(), [])

        new = self.appdata / "Auto-Input" / "config.json"
        self.assertFalse(new.exists())
        self.assertEqual(old.read_bytes(), b'{"version": 3, "value": "original"}')
        self.assertEqual(list(new.parent.glob("*.migration.tmp")), [])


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
        self.assertIn("error_type='RuntimeError'", text)
        self.assertNotIn("no display", text)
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

    def test_mutex_failure_fails_closed(self) -> None:
        with patch.object(single_instance.kernel32, "CreateMutexW", return_value=None), patch(
            "src.infra.single_instance.ctypes.get_last_error", return_value=5
        ):
            guard = single_instance.SingleInstance()
            self.assertFalse(guard.acquire())
        self.assertTrue(guard.acquire_failed)
        self.assertEqual(guard.acquire_error, 5)

    def test_run_app_stops_when_mutex_creation_fails(self) -> None:
        from src.gui import app

        def fail_acquire(instance: single_instance.SingleInstance) -> bool:
            instance.acquire_failed = True
            instance.acquire_error = 5
            return False

        with patch.object(single_instance.SingleInstance, "acquire", autospec=True, side_effect=fail_acquire), patch(
            "src.gui.app.crash_report.show_error_box"
        ) as show, patch("src.gui.app.tk.Tk") as tk_root:
            self.assertEqual(app.run_app(), 1)
        show.assert_called_once()
        tk_root.assert_not_called()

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
