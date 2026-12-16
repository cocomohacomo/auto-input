"""保存で画面が止まらないこと（裏スレッドでの config.json 書き込み）。

共有フォルダ・同期フォルダ・ウイルス対策のスキャンで 1 回の書き込みが遅い環境を、
書き込みに sleep を入れて再現する。
"""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch


from src.app_controller import AppController
from src.infra import setting_store
from src.infra.background_writer import BackgroundWriter

SLOW = 0.4  # 遅いフォルダでの 1 回の書き込み（秒）


class _SlowFile:
    """書き込みを記録し、指定時間かかる（失敗も指定できる）。"""

    def __init__(self, delay: float = SLOW) -> None:
        self.delay = delay
        self.texts: list[str] = []
        self.fail: OSError | None = None
        self.lock = threading.Lock()

    def __call__(self, path: Path, text: str) -> None:
        time.sleep(self.delay)
        if self.fail is not None:
            raise self.fail
        with self.lock:
            self.texts.append(text)
        path.write_text(text, encoding="utf-8")


class TestBackgroundWriter(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "out.json"

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_submit_returns_without_waiting_for_the_write(self) -> None:
        slow = _SlowFile()
        writer = BackgroundWriter(slow)
        started = time.monotonic()
        writer.submit(self.path, "a")
        self.assertLess(time.monotonic() - started, SLOW / 4)
        self.assertTrue(writer.flush(5))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "a")

    def test_bursts_are_merged_and_the_last_content_wins(self) -> None:
        slow = _SlowFile(0.2)
        writer = BackgroundWriter(slow)
        for index in range(20):
            writer.submit(self.path, str(index))
        self.assertTrue(writer.flush(5))
        self.assertLessEqual(len(slow.texts), 2, "連続した保存は 1〜2 回の書き込みにまとまる")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "19")

    def test_write_now_is_written_after_older_background_requests(self) -> None:
        slow = _SlowFile(0.2)
        writer = BackgroundWriter(slow)
        writer.submit(self.path, "old-1")
        writer.submit(self.path, "old-2")
        writer.write_now(self.path, "final")
        self.assertTrue(writer.flush(5))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "final")
        self.assertEqual(slow.texts[-1], "final")

    def test_write_now_raises_the_failure_and_does_not_report_it_twice(self) -> None:
        slow = _SlowFile(0.01)
        slow.fail = PermissionError(13, "denied")
        errors: list[OSError] = []
        writer = BackgroundWriter(slow, on_error=errors.append)
        with self.assertRaises(PermissionError):
            writer.write_now(self.path, "x")
        self.assertEqual(errors, [])

    def test_background_failure_and_success_are_reported(self) -> None:
        slow = _SlowFile(0.01)
        slow.fail = PermissionError(13, "denied")
        errors: list[OSError] = []
        successes: list[bool] = []
        writer = BackgroundWriter(slow, on_error=errors.append, on_success=lambda: successes.append(True))
        writer.submit(self.path, "x")
        self.assertTrue(writer.flush(5))
        self.assertEqual(len(errors), 1)
        slow.fail = None
        writer.submit(self.path, "y")
        self.assertTrue(writer.flush(5))
        self.assertEqual(successes, [True])

    def test_unexpected_exception_becomes_oserror_and_thread_keeps_working(self) -> None:
        calls: list[str] = []

        def write(path: Path, text: str) -> None:
            calls.append(text)
            if text == "boom":
                raise ValueError("bad")

        writer = BackgroundWriter(write)
        with self.assertRaises(OSError):
            writer.write_now(self.path, "boom")
        writer.write_now(self.path, "ok")
        self.assertEqual(calls, ["boom", "ok"])


class TestRepositoryBackgroundSave(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.cfg = Path(self.dir.name) / "config.json"
        self.repo = setting_store.SettingsRepository(self.cfg)
        self.slow = _SlowFile()
        self.patcher = patch.object(setting_store, "_atomic_write_text", self.slow)
        self.patcher.start()
        self.repo.enable_background_writes()

    def tearDown(self) -> None:
        self.repo.flush_writes(5)
        self.patcher.stop()
        self.dir.cleanup()

    def _save(self, commands: list[str], *, background: bool) -> None:
        self.repo.save_settings("", "Ctrl+Shift+I", 100, commands, background=background)

    def test_background_save_updates_memory_at_once_and_the_file_later(self) -> None:
        started = time.monotonic()
        self._save(["[Tab]"], background=True)
        self.assertLess(time.monotonic() - started, SLOW / 4)
        self.assertEqual(self.repo.load_settings().commands, ["[Tab]"])
        self.assertTrue(self.repo.flush_writes(5))
        flows = json.loads(self.cfg.read_text(encoding="utf-8"))["flows"]
        self.assertEqual(flows[0]["command"], "[Tab]")

    def test_waiting_save_is_never_overwritten_by_an_older_background_save(self) -> None:
        self._save(["[Tab]"], background=True)
        self._save(["[Enter]"], background=False)
        self.assertTrue(self.repo.flush_writes(5))
        flows = json.loads(self.cfg.read_text(encoding="utf-8"))["flows"]
        self.assertEqual(flows[0]["command"], "[Enter]")

    def test_clear_cache_reads_the_file_after_pending_writes(self) -> None:
        self._save(["[Esc]"], background=True)
        self.repo.clear_cache()
        self.assertEqual(self.repo.load_settings().commands, ["[Esc]"])


class TestControllerDoesNotFreezeOnSave(unittest.TestCase):
    """画面から使うとき（set_main_thread_runner 後）の自動保存。"""

    def setUp(self) -> None:
        setting_store.reset_cache()
        self.dir = tempfile.TemporaryDirectory()
        self.cfg = Path(self.dir.name) / "config.json"
        self.slow = _SlowFile()
        self.patchers = [
            patch("src.infra.setting_store.config_path", return_value=self.cfg),
            patch.object(setting_store, "_atomic_write_text", self.slow),
        ]
        for patcher in self.patchers:
            patcher.start()
        self.controller = AppController()
        # 画面スレッドへの受け渡しは、その場で呼ぶ形で代用する。
        self.controller.set_main_thread_runner(lambda callback: callback())

    def tearDown(self) -> None:
        setting_store.flush_writes(5)
        for patcher in reversed(self.patchers):
            patcher.stop()
        setting_store.reset_cache()
        self.dir.cleanup()

    def _file_commands(self) -> list[str]:
        self.assertTrue(setting_store.flush_writes(5))
        data = json.loads(self.cfg.read_text(encoding="utf-8"))
        return [flow["command"] for flow in data["flows"]]

    def test_editing_returns_before_the_slow_write_finishes(self) -> None:
        started = time.monotonic()
        for index in range(5):
            self.controller.set_command(0, f"[Tab*{index + 1}]")
        self.assertLess(time.monotonic() - started, SLOW, "5 回の編集で 1 回分の書き込みも待たない")
        self.assertEqual(self._file_commands()[0], "[Tab*5]")
        self.assertLessEqual(len(self.slow.texts), 3, "編集のたびではなく、まとめて書く")

    def test_export_text_does_not_wait_for_config_writes(self) -> None:
        self.controller.set_command(0, "[Enter]")
        started = time.monotonic()
        text, error = self.controller.export_scenario_text()
        self.assertLess(time.monotonic() - started, SLOW / 2)
        self.assertIsNone(error)
        assert text is not None
        self.assertEqual(json.loads(text)["flows"][0]["command"], "[Enter]")
        self.assertEqual(self._file_commands()[0], "[Enter]")

    def test_save_on_exit_waits_and_writes_the_latest_state(self) -> None:
        self.controller.set_command(0, "[Tab]")
        self.controller.set_command(0, "[Esc]")
        self.assertIsNone(self.controller.try_save(force=True))
        data = json.loads(self.cfg.read_text(encoding="utf-8"))
        self.assertEqual(data["flows"][0]["command"], "[Esc]")

    def test_background_failure_is_shown_once_and_again_after_a_success(self) -> None:
        self.slow.delay = 0.01
        self.slow.fail = PermissionError(13, "denied")
        self.controller.set_command(0, "[Tab]")
        setting_store.flush_writes(5)
        first = self.controller.pending_error
        self.assertIsNotNone(first)
        self.controller.pending_error = None
        self.controller.set_command(0, "[Enter]")
        setting_store.flush_writes(5)
        self.assertIsNone(self.controller.pending_error, "同じ失敗は 2 回目から画面に出さない")
        self.assertEqual(self.controller.state.status_message, first)
        self.slow.fail = None
        self.controller.set_command(0, "[Esc]")
        setting_store.flush_writes(5)
        self.slow.fail = PermissionError(13, "denied")
        self.controller.set_command(0, "[Tab]")
        setting_store.flush_writes(5)
        self.assertEqual(self.controller.pending_error, first, "保存できた後の失敗は、また知らせる")


if __name__ == "__main__":
    unittest.main()
