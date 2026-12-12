"""ログに送った値やフォルダの場所を残さない（P1-12、docs/LOGGING_POLICY.md）。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.domain.nav_parse import parse_nav_line
from src.infra import app_log
from src.infra.log_privacy import loggable_token, mask_paths, safe_exception_fields, safe_log_fields


class TestLogPrivacy(unittest.TestCase):
    def test_paths_keep_only_the_file_name(self) -> None:
        self.assertEqual(mask_paths(r"C:\Users\yamada\Desktop\顧客.xlsx"), "<path>\\顧客.xlsx")
        self.assertEqual(mask_paths(r"\\server\share\a\b.csv を読めません"), "<path>\\b.csv を読めません")
        self.assertEqual(mask_paths("/home/yamada/x.json"), "<path>\\x.json")
        self.assertEqual(mask_paths("[Tab] 3 rows"), "[Tab] 3 rows")

    def test_sent_text_is_replaced_by_its_length(self) -> None:
        # 文字列を作って送るトークン（内部表現 text:…）。送信モード付きも同じ。
        self.assertEqual(loggable_token("text:秘密の値"), "text:<4 chars>")
        self.assertEqual(loggable_token("tab"), "tab")
        self.assertEqual([loggable_token(t) for t in parse_nav_line("[Tab],[Data:1]")], ["tab", "table:1"])

    def test_exception_fields_do_not_include_message_or_source_line(self) -> None:
        secret = "CUSTOMER_CELL_SECRET_7391"
        try:
            raise ValueError(f"invalid value: {secret}")
        except ValueError as exc:
            fields = safe_exception_fields(exc)
        rendered = repr(fields)
        self.assertIn("ValueError", rendered)
        self.assertNotIn(secret, rendered)
        self.assertNotIn("invalid value", rendered)

    def test_sensitive_field_names_are_redacted(self) -> None:
        fields = safe_log_fields({
            "error": "cell secret",
            "traceback": "traceback with secret",
            "error_type": "ValueError",
            "event_id": "E123",
        })
        self.assertEqual(fields["error"], "<redacted>")
        self.assertEqual(fields["traceback"], "<redacted>")
        self.assertEqual(fields["error_type"], "ValueError")
        self.assertEqual(fields["event_id"], "E123")

    def test_free_form_messages_and_window_titles_are_redacted(self) -> None:
        secret = "PRIVATE_WINDOW_TITLE_9281"
        fields = safe_log_fields({
            "message": f"window changed: {secret}",
            "window_title": secret,
            "title": secret,
            "text": secret,
        })
        self.assertNotIn(secret, repr(fields))
        self.assertTrue(all(value == "<redacted>" for value in fields.values()))

    def test_engine_notice_cannot_leak_window_title_to_debug_log(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO

        from src.services.input_engine import InputEngine

        secret = "PRIVATE_WINDOW_TITLE_9281"
        output = StringIO()
        with patch.dict(os.environ, {"AUTO_INPUT_DEBUG": "1"}), redirect_stdout(output):
            InputEngine()._notice(secret)
        self.assertNotIn(secret, output.getvalue())
        self.assertIn("<redacted>", output.getvalue())

    def test_log_lines_are_masked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "a.log"
            with patch.dict(os.environ, {"AUTO_INPUT_LOG": str(log)}):
                app_log.write("error", "x", path=r"C:\Users\yamada\data.csv")
            text = log.read_text(encoding="utf-8")
        self.assertNotIn("yamada", text)
        self.assertIn("data.csv", text)


if __name__ == "__main__":
    unittest.main()
