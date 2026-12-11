"""実行ログの段階と 5MB 上限。"""

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.infra import app_log
from src.infra.debug_log import debug_log


class TestAppLog(unittest.TestCase):
    """ファイル出力と上限。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "Auto-Input.log"
        self.env = patch.dict(
            os.environ,
            {"AUTO_INPUT_LOG": str(self.path)},
            clear=False,
        )
        self.env.start()
        app_log.configure("info")

    def tearDown(self) -> None:
        self.env.stop()
        app_log.configure(app_log.DEFAULT_LOG_LEVEL)
        self.tmp.cleanup()

    def test_info_keeps_info_and_skips_debug(self) -> None:
        app_log.write("debug", "hidden")
        app_log.write("info", "shown")
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("hidden", text)
        self.assertIn("INFO shown", text)

    def test_off_writes_nothing(self) -> None:
        app_log.configure("off")
        app_log.write("error", "nope")
        self.assertFalse(self.path.exists())

    def test_unknown_level_is_info(self) -> None:
        self.assertEqual(app_log.normalize_log_level("nope"), "info")
        self.assertEqual(app_log.normalize_log_level("デバッグ"), "debug")

    def test_file_stays_within_limit(self) -> None:
        app_log.configure("debug")
        with patch.object(app_log, "MAX_LOG_BYTES", 120):
            for index in range(30):
                app_log.write("debug", f"line-{index:02d}")
        self.assertLessEqual(self.path.stat().st_size, 120)
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("line-29", text)
        self.assertNotIn("line-00", text)
        self.assertEqual(list(self.path.parent.glob(".Auto-Input.log.*.rotate.tmp")), [])

    def test_small_writes_keep_earlier_lines(self) -> None:
        app_log.write("info", "first")
        app_log.write("info", "second")
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("first", text)
        self.assertIn("second", text)
        self.assertEqual(list(self.path.parent.glob(".Auto-Input.log.*.rotate.tmp")), [])

    def test_default_path_is_in_data_folder(self) -> None:
        with patch.dict(os.environ, {"AUTO_INPUT_LOG": ""}, clear=False):
            with patch(
                "src.infra.app_log.data_dir",
                return_value=Path(self.tmp.name),
            ):
                path = app_log.log_path()
        self.assertEqual(path, Path(self.tmp.name) / "Auto-Input.log")

    def test_exception_message_is_never_written(self) -> None:
        secret = "CELL_SECRET_4815"
        try:
            raise ValueError(f"bad cell: {secret}")
        except ValueError as exc:
            app_log.write_exception("error", "test.exception", exc, with_traceback=True)
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("error_type='ValueError'", text)
        self.assertNotIn(secret, text)
        self.assertNotIn("bad cell", text)

    def test_raw_exception_fields_are_redacted(self) -> None:
        secret = "CLIPBOARD_SECRET_5927"
        app_log.write("error", "test.raw_exception", error=secret, traceback=secret)
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn(secret, text)
        self.assertEqual(text.count("<redacted>"), 2)

    def test_debug_sinks_redact_exception_fields(self) -> None:
        secret = "DEBUG_CELL_SECRET_6842"
        debug_path = Path(self.tmp.name) / "debug.log"
        stdout = io.StringIO()
        with (
            patch.dict(os.environ, {
                "AUTO_INPUT_DEBUG": "1",
                "AUTO_INPUT_DEBUG_LOG": str(debug_path),
            }),
            patch("sys.stdout", stdout),
        ):
            debug_log("test.debug", error=secret, traceback=secret)
        self.assertNotIn(secret, stdout.getvalue())
        self.assertNotIn(secret, debug_path.read_text(encoding="utf-8"))
        self.assertEqual(stdout.getvalue().count("<redacted>"), 2)

    def test_debug_log_follows_level(self) -> None:
        with patch.dict(os.environ, {"AUTO_INPUT_DEBUG": ""}, clear=False):
            debug_log("hidden-debug")
            app_log.configure("debug")
            debug_log("visible-debug")
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("hidden-debug", text)
        self.assertIn("visible-debug", text)
