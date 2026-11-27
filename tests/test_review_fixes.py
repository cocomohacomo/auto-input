"""コードレビュー段階 1 のバグ修正（R-10 / R-11 / R-12）のテスト。"""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from src.gui.main_thread import MainThreadDispatcher
from src.infra import app_log, setting_store


class TestMainThreadDispatcher(unittest.TestCase):
    """R-12: ほかのスレッドは Tk に触れず、キューに入れるだけ。"""

    def make(self) -> tuple[MainThreadDispatcher, list[tuple[int, object]]]:
        scheduled: list[tuple[int, object]] = []
        dispatcher = MainThreadDispatcher(lambda ms, fn: scheduled.append((ms, fn)))
        return dispatcher, scheduled

    def test_post_from_worker_does_not_schedule(self) -> None:
        dispatcher, scheduled = self.make()
        ran: list[int] = []
        worker = threading.Thread(target=lambda: dispatcher.post(lambda: ran.append(1)))
        worker.start()
        worker.join()
        self.assertEqual(scheduled, [])  # ワーカーからは schedule（root.after）を呼ばない
        self.assertEqual(ran, [])
        self.assertEqual(dispatcher.run_pending(), 1)
        self.assertEqual(ran, [1])

    def test_runs_in_order_and_survives_errors(self) -> None:
        dispatcher, _scheduled = self.make()
        ran: list[str] = []
        dispatcher.post(lambda: ran.append("a"))
        dispatcher.post(lambda: 1 / 0)
        dispatcher.post(lambda: ran.append("b"))
        dispatcher.run_pending()
        self.assertEqual(ran, ["a", "b"])

    def test_start_and_reschedule(self) -> None:
        dispatcher, scheduled = self.make()
        dispatcher.start()
        dispatcher.start()
        self.assertEqual(len(scheduled), 1)
        _ms, drain = scheduled[0]
        drain()  # type: ignore[operator]
        self.assertEqual(len(scheduled), 2)

    def test_close_discards_and_stops(self) -> None:
        dispatcher, scheduled = self.make()
        ran: list[int] = []
        dispatcher.start()
        dispatcher.post(lambda: ran.append(1))
        dispatcher.close()
        dispatcher.post(lambda: ran.append(2))
        _ms, drain = scheduled[0]
        drain()  # type: ignore[operator]
        self.assertEqual(ran, [])
        self.assertEqual(len(scheduled), 1)  # 閉じたあとは予約し直さない


class TestRecentTokens(unittest.TestCase):
    """R-10: カンマを含むコマンドを分断しない。"""

    def setUp(self) -> None:
        setting_store.reset_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "config.json"
        self.patcher = patch("src.infra.setting_store.config_path", return_value=self.cfg)
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        setting_store.reset_cache()
        self.tmp.cleanup()

    def test_record_keeps_commands_whole(self) -> None:
        setting_store.record_recent_nav_tokens(
            '[Tab],[Table:1,key,each=Tab],["a,b"],[Image:1,0.8,3000]',
        )
        self.assertEqual(
            setting_store.get_recent_nav_tokens()[:4],
            ["[Tab]", "[Table:1,key,each=Tab]", '["a,b"]', "[Image:1,0.8,3000]"],
        )

    def test_broken_fragments_are_dropped_on_load(self) -> None:
        self.cfg.write_text(
            json.dumps(
                {
                    "version": 3,
                    "recent_nav_tokens": ["[Tab]", "[Table:1", "氏名", "key]", "[Ctrl+C]"],
                },
            ),
            encoding="utf-8",
        )
        self.assertEqual(setting_store.get_recent_nav_tokens(), ["[Tab]", "[Ctrl+C]"])


class TestLogTrim(unittest.TestCase):
    """R-11: 上限に達しても、毎行ファイル全体を書き直さない。"""

    def test_trim_once_then_append(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Auto-Input.log"
            with (
                patch.object(app_log, "MAX_LOG_BYTES", 10_000),
                patch.object(app_log, "TRIM_RATIO", 0.8),
            ):
                path.write_bytes(b"x" * 99 + b"\n" * 1 + (b"y" * 99 + b"\n") * 99)
                self.assertEqual(path.stat().st_size, 10_000)
                app_log._append(path, "a" * 50)
                trimmed = path.stat().st_size
                self.assertLessEqual(trimmed, 8_000)
                rewrites: list[int] = []
                original = Path.read_bytes

                def counting(self_path: Path) -> bytes:
                    rewrites.append(1)
                    return original(self_path)

                with patch.object(Path, "read_bytes", counting):
                    for _ in range(10):
                        app_log._append(path, "b" * 50)
                self.assertEqual(rewrites, [])  # 削ったあとは追記だけ
                self.assertTrue(path.read_bytes().endswith(b"b" * 50 + b"\n"))
            self.assertFalse(os.path.exists(str(path) + ".tmp"))


if __name__ == "__main__":
    unittest.main()
