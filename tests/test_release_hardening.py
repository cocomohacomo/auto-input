"""Release hardening regression tests for shutdown, dispatcher and log privacy."""

from __future__ import annotations

import threading
import unittest
from unittest.mock import MagicMock, patch

from src.app_controller import AppController
from src.gui.main_thread import MainThreadDispatcher
from src.infra.log_privacy import safe_log_fields


class TestReleaseHardening(unittest.TestCase):
    def test_build_console_output_uses_non_failing_encoding_errors(self) -> None:
        from src import build_exe

        class Stream:
            options: dict[str, str] = {}

            def reconfigure(self, **kwargs: str) -> None:
                self.options = kwargs

        stdout = Stream()
        stderr = Stream()
        with (
            patch.object(build_exe.sys, "stdout", stdout),
            patch.object(build_exe.sys, "stderr", stderr),
        ):
            build_exe._configure_console_output()
        self.assertEqual(stdout.options, {"errors": "backslashreplace"})
        self.assertEqual(stderr.options, {"errors": "backslashreplace"})

    def test_shutdown_fails_closed_when_recorder_hook_cleanup_fails(self) -> None:
        controller = AppController()
        recorder = MagicMock()
        recorder.stop.side_effect = RuntimeError("PRIVATE_HOOK_STATE")
        controller._recorder = recorder
        controller.state.is_recording = True
        with (
            patch("src.infra.app_log.write_exception") as log_error,
            patch.object(controller._engine, "stop") as stop_engine,
            patch.object(controller._hotkey_listener, "stop") as stop_hotkey,
        ):
            controller.shutdown(skip_save=True)
        self.assertIs(controller._recorder, recorder)
        self.assertTrue(controller.state.is_recording)
        self.assertFalse(controller._closing)
        self.assertIn("終了を確認できません", controller.pending_error or "")
        stop_engine.assert_not_called()
        stop_hotkey.assert_not_called()
        log_error.assert_called_once()

    def test_log_fields_are_deny_by_default(self) -> None:
        secret = "CUSTOMER_DATA_SECRET_2026"
        fields = safe_log_fields({
            "event_id": "E-42",
            "error_type": "ValueError",
            "row": 12,
            "ok": True,
            "payload": secret,
            "details": {"cell": secret},
            "future_field": secret,
            "path": r"C:\Users\private\Documents\customer.xlsx",
        })
        self.assertEqual(fields["event_id"], "E-42")
        self.assertEqual(fields["error_type"], "ValueError")
        self.assertEqual(fields["row"], 12)
        self.assertEqual(fields["ok"], "<redacted>")
        self.assertEqual(fields["payload"], "<redacted>")
        self.assertEqual(fields["details"], "<redacted>")
        self.assertEqual(fields["future_field"], "<redacted>")
        self.assertNotIn(secret, repr(fields))
        self.assertNotIn("private", fields["path"])
        self.assertIn("customer.xlsx", fields["path"])

    def test_dispatcher_bounds_important_overflow_without_blocking_producer(self) -> None:
        dispatcher = MainThreadDispatcher(
            lambda _ms, _fn: None,
            max_important=1,
            max_important_overflow=1,
        )
        completed: list[int] = []
        self.assertTrue(dispatcher.post(lambda: completed.append(1), important=True))
        accepted: list[bool] = []

        def producer(value: int) -> None:
            accepted.append(
                dispatcher.post(lambda: completed.append(value), important=True)
            )

        overflow_worker = threading.Thread(target=producer, args=(2,))
        overflow_worker.start()
        overflow_worker.join(timeout=1)
        self.assertFalse(overflow_worker.is_alive())
        rejected_worker = threading.Thread(target=producer, args=(3,))
        rejected_worker.start()
        rejected_worker.join(timeout=1)
        self.assertFalse(rejected_worker.is_alive(), "important queue saturation blocked a worker")
        self.assertEqual(accepted, [True, False])
        self.assertEqual(dispatcher.rejected_important_count, 1)
        self.assertEqual(dispatcher.run_pending(), 2)
        self.assertEqual(completed, [1, 2])
        dispatcher.close()
        self.assertFalse(dispatcher.post(lambda: None, important=True))


if __name__ == "__main__":
    unittest.main()
