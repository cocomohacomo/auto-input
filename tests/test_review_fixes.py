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


    def test_queue_is_bounded_and_counts_dropped_normal_tasks(self) -> None:
        dispatcher = MainThreadDispatcher(lambda _ms, _fn: None, max_pending=2)
        ran: list[int] = []
        self.assertTrue(dispatcher.post(lambda: ran.append(1)))
        self.assertTrue(dispatcher.post(lambda: ran.append(2)))
        self.assertFalse(dispatcher.post(lambda: ran.append(3)))
        self.assertEqual(dispatcher.pending_count, 2)
        self.assertEqual(dispatcher.dropped_count, 1)
        self.assertEqual(dispatcher.run_pending(), 2)
        self.assertEqual(ran, [1, 2])

    def test_coalesced_updates_keep_latest_callback_and_one_queue_slot(self) -> None:
        dispatcher = MainThreadDispatcher(lambda _ms, _fn: None, max_pending=2)
        ran: list[int] = []
        self.assertTrue(dispatcher.post(lambda: ran.append(1), key="progress"))
        self.assertTrue(dispatcher.post(lambda: ran.append(2), key="progress"))
        self.assertTrue(dispatcher.post(lambda: ran.append(3), key="row"))
        self.assertEqual(dispatcher.pending_count, 2)
        self.assertEqual(dispatcher.run_pending(), 2)
        self.assertEqual(ran, [2, 3])

    def test_important_tasks_run_before_normal_tasks(self) -> None:
        dispatcher = MainThreadDispatcher(lambda _ms, _fn: None)
        ran: list[str] = []
        dispatcher.post(lambda: ran.append("normal"))
        dispatcher.post(lambda: ran.append("terminal"), key="terminal", important=True)
        self.assertEqual(dispatcher.run_pending(), 2)
        self.assertEqual(ran, ["terminal", "normal"])

    def test_important_overflow_lane_preserves_events_without_blocking(self) -> None:
        dispatcher = MainThreadDispatcher(
            lambda _ms, _fn: None,
            max_important=1,
            max_important_overflow=1,
        )
        ran: list[int] = []
        self.assertTrue(dispatcher.post(lambda: ran.append(1), key="terminal", important=True))
        accepted: list[bool] = []
        worker = threading.Thread(
            target=lambda: accepted.append(
                dispatcher.post(lambda: ran.append(2), key="warning", important=True)
            )
        )
        worker.start()
        worker.join(timeout=0.2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(accepted, [True])
        self.assertEqual(dispatcher.pending_count, 2)
        self.assertEqual(dispatcher.run_pending(), 2)
        self.assertEqual(ran, [1, 2])

    def test_important_task_rejects_without_blocking_when_queue_is_full(self) -> None:
        dispatcher = MainThreadDispatcher(lambda _ms, _fn: None, max_important=1, max_important_overflow=0)
        ran: list[int] = []
        self.assertTrue(dispatcher.post(lambda: ran.append(1), key="terminal", important=True))

        accepted: list[bool] = []
        worker = threading.Thread(
            target=lambda: accepted.append(
                dispatcher.post(lambda: ran.append(2), key="warning", important=True)
            )
        )
        worker.start()
        worker.join(timeout=0.2)
        self.assertFalse(worker.is_alive(), "important producer must never wait for UI queue capacity")
        self.assertEqual(accepted, [False])
        self.assertEqual(dispatcher.pending_count, 1)
        self.assertEqual(dispatcher.rejected_important_count, 1)
        dispatcher.run_pending()
        self.assertEqual(ran, [1])

    def test_ui_waiting_for_producer_cannot_deadlock_on_important_queue(self) -> None:
        dispatcher = MainThreadDispatcher(lambda _ms, _fn: None, max_important=1, max_important_overflow=0)
        dispatcher.post(lambda: None, key="first", important=True)
        producer_done = threading.Event()
        accepted: list[bool] = []

        def producer() -> None:
            accepted.append(dispatcher.post(lambda: None, key="second", important=True))
            producer_done.set()

        worker = threading.Thread(target=producer)
        worker.start()
        # This is the former deadlock shape: UI waits for worker while worker
        # attempted to wait for UI to drain a full important queue.
        self.assertTrue(producer_done.wait(0.2))
        worker.join(timeout=0.2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(accepted, [False])
        dispatcher.close()

    def test_close_releases_important_producer_waiting_for_capacity(self) -> None:
        dispatcher = MainThreadDispatcher(
            lambda _ms, _fn: None,
            max_important=1,
            max_important_overflow=0,
        )
        accepted: list[bool] = []
        dispatcher.post(lambda: None, key="first", important=True)
        worker = threading.Thread(
            target=lambda: accepted.append(
                dispatcher.post(lambda: None, key="second", important=True)
            )
        )
        worker.start()
        dispatcher.close()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(accepted, [False])
        self.assertEqual(dispatcher.pending_count, 0)

    def test_close_and_post_are_synchronized(self) -> None:
        dispatcher = MainThreadDispatcher(lambda _ms, _fn: None, max_pending=5000)
        barrier = threading.Barrier(3)
        accepted: list[bool] = []

        def producer() -> None:
            barrier.wait()
            for _ in range(1000):
                accepted.append(dispatcher.post(lambda: None))

        workers = [threading.Thread(target=producer) for _ in range(2)]
        for worker in workers:
            worker.start()
        barrier.wait()
        dispatcher.close()
        for worker in workers:
            worker.join()
        self.assertTrue(dispatcher.closed)
        self.assertEqual(dispatcher.pending_count, 0)
        self.assertFalse(dispatcher.post(lambda: None))
        self.assertEqual(dispatcher.run_pending(), 0)

    def test_queue_age_metric_updates_when_task_is_drained(self) -> None:
        dispatcher = MainThreadDispatcher(lambda _ms, _fn: None)
        dispatcher.post(lambda: None)
        dispatcher.run_pending()
        self.assertGreaterEqual(dispatcher.max_queue_age_ms, 0.0)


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


class TestStepDelayScopedToRun(unittest.TestCase):
    """キー送信間隔は実行の間だけ有効（R-36）。"""

    def test_engine_restores_default_after_run(self) -> None:
        from unittest.mock import MagicMock, patch

        from src.domain.models import ExecutionContext, InputStep, WindowTarget
        from src.infra import hardware_keyboard
        from src.services.input_engine import InputEngine

        seen: list[float] = []
        with (
            patch("src.services.input_engine.win_window") as window,
            patch("src.services.input_engine.win_clipboard"),
            patch("src.services.input_engine.time.sleep"),
            patch(
                "src.services.input_router.execute_token",
                side_effect=lambda *_a, **_k: seen.append(
                    hardware_keyboard.configured_step_delay_sec(),
                ),
            ),
        ):
            window.is_foreground.return_value = True
            window.is_own_process_window.return_value = False
            window.get_foreground_hwnd.return_value = 1
            engine = InputEngine(on_complete=MagicMock())
            context = ExecutionContext(image_templates={}, hardware_key_step_delay_ms=7)
            engine.start([InputStep(order=1, tokens=["tab"])], WindowTarget(1, "T"), 0, context)
            engine._thread.join(timeout=5)
        self.assertEqual(seen, [0.007])
        self.assertEqual(
            hardware_keyboard.configured_step_delay_sec(),
            hardware_keyboard.DEFAULT_STEP_DELAY_SEC,
        )
