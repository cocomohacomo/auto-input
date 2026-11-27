"""[Now] の意味の統一とシート欄の書式チェック（Q-17）のテスト。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.domain.nav_parse import (
    now_sheet_format_error,
    parse_nav_line,
    upgrade_legacy_notation,
    validate_nav_line,
)
from src.infra import setting_store


class TestOneMeaningForNow(unittest.TestCase):
    def test_standalone_now_unchanged(self) -> None:
        self.assertEqual(parse_nav_line("[Now]"), ["now:"])

    def test_bare_now_in_sheet_field_needs_format(self) -> None:
        for text in ("[Data:[Now],A2]", "[Data:Now,A2]", "[Data:[now],B3,key]", "[Data:now ,A2]"):
            result = validate_nav_line(text)
            self.assertFalse(result.ok, text)
            self.assertIn("書式", result.error_message, text)

    def test_explicit_formats_are_fine(self) -> None:
        for fmt in ("00", "MMdd", "yyyy-MM", "yyyy年M月", "dd日"):
            self.assertTrue(validate_nav_line(f"[Data:[Now:{fmt}],A2]").ok, fmt)
        self.assertEqual(parse_nav_line("[Data:Now:00,A2]"), ["data:cell:now:00:A2"])

    def test_literal_sheet_names_starting_with_now_are_literal(self) -> None:
        self.assertEqual(parse_nav_line("[Data:Nowhere,A2]"), ["data:cell:Nowhere:A2"])


class TestSheetFormatCheck(unittest.TestCase):
    """シート名にならない書式は、入力時に止める（以前は実行前チェックまで分からなかった）。"""

    def test_invalid_characters(self) -> None:
        for fmt, char in (
            ("yyyy/MM", "/"),
            ("HH:mm", ":"),
            ("dd?", "?"),
            ("dd*", "*"),
            ("yyyy\\MM", "\\"),
        ):
            message = validate_nav_line(f"[Data:[Now:{fmt}],A1]").error_message
            self.assertIn(char, message, fmt)
            self.assertIn("シート名", message, fmt)

    def test_too_long(self) -> None:
        fmt = "yyyyMMddHHmmss-yyyyMMddHHmmss-yy"
        self.assertIn("31", now_sheet_format_error(fmt) or "")
        self.assertFalse(validate_nav_line(f"[Data:[Now:{fmt}],A1]").ok)

    def test_standalone_now_may_use_any_format(self) -> None:
        # 単独の [Now:書式] は文字を入力するだけなので、/ や : を使ってよい。
        self.assertEqual(parse_nav_line("[Now:yyyy/MM/dd HH:mm]"), ["now:yyyy/MM/dd HH:mm"])


class TestLegacyUpgrade(unittest.TestCase):
    """保存済みの [Data:[Now],A2] は、読込時に同じ意味の [Now:00] へ書き換える。"""

    def test_upgrade_rewrites_only_bare_sheet_now(self) -> None:
        line = "[Tab],[Data:[Now],A2],[data:Now,B3,type],[Now],[Data:[Now:MMdd],A2]"
        upgraded = upgrade_legacy_notation(line)
        self.assertEqual(
            parse_nav_line(upgraded),
            [
                "tab",
                "data:cell:now:00:A2",
                "data:cell:now:00:B3:type",
                "now:",
                "data:cell:now:MMdd:A2",
            ],
        )
        self.assertEqual(upgrade_legacy_notation(upgraded), upgraded)

    def test_config_load_and_import(self) -> None:
        setting_store.reset_cache()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            data = {"version": 3, "flows": [{"command": "[Data:[Now],A2],[Tab]"}]}
            cfg.write_text(json.dumps(data), encoding="utf-8")
            with patch("src.infra.setting_store.config_path", return_value=cfg):
                loaded = setting_store.load_settings()
                self.assertEqual(loaded.commands, ["[Data:[Now:00],A2],[Tab]"])
                settings, error = setting_store.validate_scenario_text(
                    json.dumps(data),
                )
                self.assertIsNone(error)
                assert settings is not None
                self.assertEqual(settings.commands, ["[Data:[Now:00],A2],[Tab]"])

                from src.app_controller import AppController

                controller = AppController()
                self.assertIsNone(controller.pending_error)
            setting_store.reset_cache()


if __name__ == "__main__":
    unittest.main()
