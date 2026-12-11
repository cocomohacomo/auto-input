"""setting_store v3 のテスト。"""

import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from src.domain.flow_control import FlowControl, flow_control_to_dict
from src.infra import setting_store
from src.paths import APP_VERSION


class TestSettingStoreV3(unittest.TestCase):
    """config.json v3 読書・移行。"""

    def setUp(self) -> None:
        setting_store.reset_cache()

    def tearDown(self) -> None:
        setting_store.reset_cache()

    def test_save_and_load_v3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    r"C:\data",
                    "Ctrl+Shift+I",
                    50,
                    ["[Tab],[Tab]", "[Tab],[100]"],
                    flow_labels=["a", "b"],
                    recent_nav_tokens=["[Tab]"],
                )
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.data_folder, r"C:\data")
            self.assertEqual(loaded.data_file, "")
            self.assertEqual(loaded.trigger_command, "Ctrl+Shift+I")
            self.assertEqual(loaded.command_interval_ms, 50)
            self.assertEqual(loaded.commands, ["[Tab],[Tab]", "[Tab],[100]"])
            self.assertEqual(loaded.flow_labels, ["a", "b"])
            self.assertEqual(loaded.recent_nav_tokens, ["[Tab]"])
            self.assertNotIn("image_match_engine", json.loads(path.read_text(encoding="utf-8")))
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["version"], 3)
            self.assertEqual(setting_store.CONFIG_VERSION, 3)
            self.assertEqual(APP_VERSION, "2.9.0")
            self.assertNotIn("app_mode", data)
            self.assertNotIn("wait_ms", data["flows"][0])
            self.assertNotIn("field", data["flows"][0])

    def test_save_and_load_data_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            csv_path = Path(tmp) / "sample.csv"
            csv_path.write_text("a,b\n1,2\n", encoding="utf-8")
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    str(csv_path.parent),
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    data_file=str(csv_path),
                )
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.data_file, str(csv_path.resolve()))
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["data_file"], str(csv_path.resolve()))

    def test_save_without_data_file_keeps_current(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            remembered = r"C:\data\keep.csv"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    r"C:\data",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    data_file=remembered,
                )
                setting_store.save_settings(
                    r"C:\data",
                    "Ctrl+Shift+I",
                    100,
                    ["[Tab]"],
                )
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.data_file, remembered)
            self.assertEqual(loaded.commands, ["[Tab]"])

    def test_normalize_flow_column_widths(self) -> None:
        valid = {
            "order": 40,
            "label": 80,
            "command": 200,
            "sent": 100,
            "flow": 150,
        }
        self.assertEqual(
            setting_store.normalize_flow_column_widths(valid),
            valid,
        )
        self.assertEqual(
            setting_store.normalize_flow_column_widths({"order": 40}),
            {},
        )
        invalid = dict(valid)
        invalid["label"] = 10
        self.assertEqual(
            setting_store.normalize_flow_column_widths(invalid),
            {},
        )
        self.assertEqual(
            setting_store.normalize_flow_column_widths(None),
            {},
        )

    def test_save_and_load_flow_column_widths(self) -> None:
        widths = {
            "order": 40,
            "label": 80,
            "command": 200,
            "sent": 100,
            "flow": 150,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    flow_column_widths=widths,
                )
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.flow_column_widths, widths)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["flow_column_widths"], widths)

    def test_save_without_flow_column_widths_keeps_current(self) -> None:
        widths = {
            "order": 48,
            "label": 84,
            "command": 204,
            "sent": 108,
            "flow": 156,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    flow_column_widths=widths,
                )
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    ["[Tab]"],
                )
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.flow_column_widths, widths)
            self.assertEqual(loaded.commands, ["[Tab]"])

    def test_clear_clipboard_per_flow_default_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
            self.assertFalse(loaded.clear_clipboard_per_flow)

    def test_save_and_load_clear_clipboard_per_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    clear_clipboard_per_flow=True,
                )
                loaded = setting_store.load_settings()
            self.assertTrue(loaded.clear_clipboard_per_flow)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(data["clear_clipboard_per_flow"])

    def test_always_on_top_default_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
            self.assertFalse(loaded.always_on_top)

    def test_save_and_load_always_on_top(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    always_on_top=True,
                )
                loaded = setting_store.load_settings()
            self.assertTrue(loaded.always_on_top)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(data["always_on_top"])

    def test_data_view_mode_default_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            setting_store.reset_cache()
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.data_view_mode, "table")

    def test_data_view_mode_legacy_row_loads_as_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"version": 3, "data_view_mode": "row"}),
                encoding="utf-8",
            )
            setting_store.reset_cache()
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.data_view_mode, "table")

    def test_save_legacy_row_writes_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            setting_store.reset_cache()
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    data_view_mode="row",
                )
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.data_view_mode, "table")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["data_view_mode"], "table")

    def test_save_and_load_data_view_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    data_view_mode="sheet",
                )
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.data_view_mode, "sheet")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["data_view_mode"], "sheet")

    def test_image_match_full_desktop_default_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
            self.assertFalse(loaded.image_match_full_desktop)

    def test_save_and_load_image_match_full_desktop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    image_match_full_desktop=True,
                )
                loaded = setting_store.load_settings()
            self.assertTrue(loaded.image_match_full_desktop)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(data["image_match_full_desktop"])

    def test_max_skip_count_default_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"version": 3, "command_interval_ms": 100}),
                encoding="utf-8",
            )
            setting_store.reset_cache()
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.max_skip_count, 10)

    def test_save_and_load_max_skip_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    max_skip_count=3,
                )
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.max_skip_count, 3)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["max_skip_count"], 3)

    def test_save_and_load_unlimited_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    max_skip_count=None,
                )
                loaded = setting_store.load_settings()
            self.assertIsNone(loaded.max_skip_count)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsNone(data["max_skip_count"])

    def test_invalid_max_skip_count_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"version": 3, "max_skip_count": 0}),
                encoding="utf-8",
            )
            setting_store.reset_cache()
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.max_skip_count, 10)

    def test_migrate_v2_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 2,
                        "app_mode": "data_input",
                        "data_folder": "",
                        "trigger_command": "Ctrl+Shift+I",
                        "command_interval_ms": 100,
                        "flows": [
                            {
                                "label": "氏名",
                                "nav_command": "[Tab]",
                                "field": "Name",
                                "wait_ms": "200",
                                "flow_control": flow_control_to_dict(FlowControl()),
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.commands, ["[Tab],[200]"])
            self.assertEqual(loaded.migration_fields, ["Name"])

    def test_record_recent_nav_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    ["[Tab]"],
                )
                setting_store.record_recent_nav_tokens("[Tab],[Space]")
                self.assertEqual(
                    setting_store.get_recent_nav_tokens(),
                    ["[Tab]", "[Space]"],
                )


class TestScenarioIo(unittest.TestCase):
    """シナリオ JSON の検証と config.json 上書き。"""

    def setUp(self) -> None:
        setting_store.reset_cache()

    def tearDown(self) -> None:
        setting_store.reset_cache()

    def test_missing_name_defaults_to_scenario(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"version": 3, "flows": []}),
                encoding="utf-8",
            )
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.scenario_name, "Scenario")

    def test_invalid_command_is_rejected_without_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    ["[Tab]"],
                    scenario_name="Keep",
                )
                before = path.read_text(encoding="utf-8")
                settings, error = setting_store.validate_scenario_text(
                    json.dumps(
                        {
                            "version": 3,
                            "scenario_name": "Next",
                            "flows": [{"command": "[NotACommand]"}],
                        },
                    ),
                )
                self.assertIsNone(settings)
                self.assertIn("フロー 1", error or "")
                self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_valid_import_overwrites_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            payload = {
                "version": 3,
                "scenario_name": "Morning",
                "flows": [{"label": "a", "command": "[Tab]"}],
            }
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    ["[Enter]"],
                    scenario_name="Old",
                )
                settings, error = setting_store.validate_scenario_text(
                    json.dumps(payload),
                )
                self.assertIsNone(error)
                assert settings is not None
                setting_store.replace_settings(settings)
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.scenario_name, "Morning")
            self.assertEqual(loaded.commands, ["[Tab]"])
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["scenario_name"], "Morning")
            self.assertFalse(path.read_bytes()[:2] == b"\x1f\x8b")

    def test_export_text_is_plain_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    ["[Tab]"],
                    scenario_name="Scenario",
                )
                text = setting_store.scenario_json_text()
            data = json.loads(text)
            self.assertEqual(data["scenario_name"], "Scenario")
            self.assertIn("\n", text)
            self.assertTrue(text.startswith("{"))

    def test_scenario_name_rejects_path_chars(self) -> None:
        self.assertIsNotNone(setting_store.scenario_name_error("a/b"))
        self.assertIsNone(setting_store.scenario_name_error("朝礼"))


class TestConfigDurability(unittest.TestCase):
    """壊れた config の退避と、読めないファイルの上書き防止。"""

    def setUp(self) -> None:
        setting_store.reset_cache()

    def tearDown(self) -> None:
        setting_store.reset_cache()

    def test_corrupt_json_is_backed_up(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            original = '{"version": 3, "flows": ['
            path.write_text(original, encoding="utf-8")
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
                warning = setting_store.consume_load_warning()
            self.assertEqual(loaded.commands, [""])
            self.assertIn("config.json.bak", warning or "")
            backup = path.with_name("config.json.bak")
            self.assertEqual(backup.read_text(encoding="utf-8"), original)
            self.assertFalse(path.with_name("config.json.tmp").exists())

    def test_second_corrupt_file_does_not_replace_bak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("AAA", encoding="utf-8")
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.load_settings()
                setting_store.reset_cache()
                path.write_text("BBB", encoding="utf-8")
                setting_store.load_settings()
            backup = path.with_name("config.json.bak")
            broken = path.with_name("config.json.broken")
            self.assertEqual(backup.read_text(encoding="utf-8"), "AAA")
            self.assertEqual(broken.read_text(encoding="utf-8"), "BBB")

    def test_existing_broken_backups_are_never_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            backup = path.with_name("config.json.bak")
            broken = path.with_name("config.json.broken")
            broken1 = path.with_name("config.json.broken.1")
            backup.write_text("preserve-bak", encoding="utf-8")
            broken.write_text("preserve-broken", encoding="utf-8")
            broken1.write_text("preserve-broken-1", encoding="utf-8")
            path.write_text("CCC", encoding="utf-8")

            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.load_settings()
                setting_store.reset_cache()
                path.write_text("DDD", encoding="utf-8")
                setting_store.load_settings()

            self.assertEqual(backup.read_text(encoding="utf-8"), "preserve-bak")
            self.assertEqual(broken.read_text(encoding="utf-8"), "preserve-broken")
            self.assertEqual(broken1.read_text(encoding="utf-8"), "preserve-broken-1")
            self.assertEqual(
                path.with_name("config.json.broken.2").read_text(encoding="utf-8"),
                "CCC",
            )
            self.assertEqual(
                path.with_name("config.json.broken.3").read_text(encoding="utf-8"),
                "DDD",
            )

    def test_failed_backup_copy_removes_partial_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("broken-json", encoding="utf-8")
            with patch("src.infra.setting_store.config_path", return_value=path):
                with patch(
                    "src.infra.setting_store.shutil.copyfileobj",
                    side_effect=OSError("copy failed"),
                ):
                    setting_store.load_settings()
                warning = setting_store.consume_load_warning()

            self.assertIn("退避コピーは作成できませんでした", warning or "")
            self.assertTrue(path.is_file())
            self.assertFalse(path.with_name("config.json.bak").exists())

    def test_bad_fields_do_not_drop_flows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "version": "nope",
                        "image_default_confidence": "bad",
                        "flows": [
                            {
                                "command": "[Tab]",
                                "flow_control": {
                                    "enabled": True,
                                    "target_flow": "x",
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
                warning = setting_store.consume_load_warning()
            self.assertIsNone(warning)
            self.assertEqual(loaded.commands, ["[Tab]"])
            self.assertEqual(loaded.image_default_confidence, 0.9)
            self.assertEqual(loaded.flow_controls[0].target_flow, 0)
            self.assertFalse(path.with_name("config.json.bak").exists())

    def test_unreadable_file_blocks_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text('{"version": 3, "flows": []}', encoding="utf-8")
            with patch("src.infra.setting_store.config_path", return_value=path):
                with patch.object(Path, "read_text", side_effect=OSError("locked")):
                    loaded = setting_store.load_settings()
                warning = setting_store.consume_load_warning()
                with self.assertRaises(OSError):
                    setting_store.save_settings(
                        r"C:\data",
                        "Ctrl+Shift+I",
                        100,
                        ["[Tab]"],
                    )
            self.assertEqual(loaded.commands, [""])
            self.assertIn("変更していません", warning or "")
            self.assertEqual(
                path.read_text(encoding="utf-8"),
                '{"version": 3, "flows": []}',
            )

    def test_atomic_write_replaces_without_temp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scenario.json"
            path.write_text("old", encoding="utf-8")
            setting_store.atomic_write_text(path, "new\n")
            self.assertEqual(path.read_text(encoding="utf-8"), "new\n")
            self.assertFalse(path.with_name("scenario.json.tmp").exists())

    def test_existing_fixed_tmp_file_is_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scenario.json"
            legacy_tmp = path.with_name("scenario.json.tmp")
            legacy_tmp.write_text("keep-me", encoding="utf-8")

            setting_store.atomic_write_text(path, "new\n")

            self.assertEqual(path.read_text(encoding="utf-8"), "new\n")
            self.assertEqual(legacy_tmp.read_text(encoding="utf-8"), "keep-me")
            self.assertEqual(list(path.parent.glob(".scenario.json.*.tmp")), [])

    def test_fdopen_failure_preserves_destination_and_cleans_temp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scenario.json"
            path.write_text("old", encoding="utf-8")

            with patch(
                "src.infra.setting_store.os.fdopen",
                side_effect=OSError("open stream failed"),
            ):
                with self.assertRaisesRegex(OSError, "open stream failed"):
                    setting_store.atomic_write_text(path, "new")

            self.assertEqual(path.read_text(encoding="utf-8"), "old")
            self.assertEqual(list(path.parent.glob(".scenario.json.*.tmp")), [])

    def test_replace_failure_preserves_destination_and_cleans_temp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scenario.json"
            path.write_text("old", encoding="utf-8")

            with patch(
                "src.infra.setting_store.os.replace",
                side_effect=OSError("replace failed"),
            ):
                with self.assertRaisesRegex(OSError, "replace failed"):
                    setting_store.atomic_write_text(path, "new")

            self.assertEqual(path.read_text(encoding="utf-8"), "old")
            self.assertEqual(list(path.parent.glob(".scenario.json.*.tmp")), [])

    def test_concurrent_writes_use_distinct_temporary_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scenario.json"
            barrier = threading.Barrier(2)

            def write_payload(payload: str) -> None:
                barrier.wait()
                setting_store.atomic_write_text(path, payload)

            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [
                    executor.submit(write_payload, "writer-a\n"),
                    executor.submit(write_payload, "writer-b\n"),
                ]
                for future in futures:
                    future.result()

            self.assertIn(
                path.read_text(encoding="utf-8"),
                {"writer-a\n", "writer-b\n"},
            )
            self.assertEqual(list(path.parent.glob(".scenario.json.*.tmp")), [])

    def test_save_leaves_no_temp_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    r"C:\data",
                    "Ctrl+Shift+I",
                    100,
                    ["[Tab]"],
                )
            self.assertTrue(path.is_file())
            self.assertFalse(path.with_name("config.json.tmp").exists())
            self.assertEqual(list(path.parent.glob(".config.json.*.tmp")), [])
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["flows"][0]["command"], "[Tab]")


class TestConfigBackwardCompatibility(unittest.TestCase):
    """スキーマ 1〜3 と、後から増えたキーの欠落を読む。"""

    def setUp(self) -> None:
        setting_store.reset_cache()

    def tearDown(self) -> None:
        setting_store.reset_cache()

    def _load(self, path: Path, payload: dict | None = None, *, raw: str | None = None):
        if raw is None:
            path.write_text(
                json.dumps(payload, ensure_ascii=False),
                encoding="utf-8",
            )
        else:
            path.write_text(raw, encoding="utf-8")
        setting_store.reset_cache()
        with patch("src.infra.setting_store.config_path", return_value=path):
            return setting_store.load_settings()

    def test_version_2_keeps_field_across_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            loaded = self._load(
                path,
                {
                    "version": 2,
                    "app_mode": "data_input",
                    "excel_path": r"C:\old\book.xlsx",
                    "trigger_command": "Ctrl+Shift+I",
                    "command_interval_ms": 80,
                    "flows": [
                        {
                            "label": "氏名",
                            "nav_command": "[Tab]",
                            "field": "Name",
                            "wait_ms": "200",
                            "flow_control": {
                                "enabled": False,
                                "reference_id": 4,
                                "operator": "equals",
                                "value": "x",
                            },
                        }
                    ],
                },
            )
            self.assertEqual(loaded.commands, ["[Tab],[200]"])
            self.assertEqual(loaded.migration_fields, ["Name"])
            self.assertEqual(loaded.data_file, r"C:\old\book.xlsx")
            self.assertEqual(loaded.command_interval_ms, 80)
            self.assertEqual(loaded.flow_controls[0].value, "x")
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    loaded.data_folder,
                    loaded.trigger_command,
                    loaded.command_interval_ms,
                    loaded.commands,
                )
                saved = json.loads(path.read_text(encoding="utf-8"))
                setting_store.clear_cache()
                again = setting_store.load_settings()
            self.assertEqual(saved["version"], 3)
            self.assertNotIn("app_mode", saved)
            self.assertNotIn("reference_id", saved["flows"][0]["flow_control"])
            self.assertEqual(saved["flows"][0]["field"], "Name")
            self.assertEqual(saved["flows"][0]["command"], "[Tab],[200]")
            self.assertNotIn("wait_ms", saved["flows"][0])
            self.assertEqual(again.migration_fields, ["Name"])
            self.assertEqual(again.commands, ["[Tab],[200]"])

    def test_resolved_field_is_omitted_on_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            self._load(
                path,
                {
                    "version": 3,
                    "flows": [
                        {
                            "command": "[Tab]",
                            "field": "Name",
                        }
                    ],
                },
            )
            with patch("src.infra.setting_store.config_path", return_value=path):
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    ["[Tab],[Table:1]"],
                    migration_fields=[""],
                )
                saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotIn("field", saved["flows"][0])

    def test_older_v3_missing_keys_use_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            loaded = self._load(
                path,
                {"version": "3", "flows": [{"command": "[Enter]"}]},
            )
            self.assertEqual(loaded.commands, ["[Enter]"])
            self.assertEqual(loaded.scenario_name, "Scenario")
            self.assertEqual(loaded.max_skip_count, 10)
            self.assertFalse(loaded.clear_clipboard_per_flow)
            self.assertFalse(loaded.always_on_top)
            self.assertFalse(loaded.image_match_full_desktop)
            self.assertEqual(loaded.data_view_mode, "table")
            self.assertEqual(loaded.flow_column_widths, {})
            self.assertEqual(loaded.migration_fields, [""])

    def test_version_omitted_reads_legacy_flows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            loaded = self._load(
                path,
                {"flows": [{"nav_command": "[Space]", "wait_ms": "40"}]},
            )
            self.assertEqual(loaded.commands, ["[Space],[40]"])

    def test_utf8_bom_is_readable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_bytes(
                "\ufeff".encode("utf-8")
                + json.dumps(
                    {"version": 3, "flows": [{"command": "[Tab]"}]},
                ).encode("utf-8")
            )
            setting_store.reset_cache()
            with patch("src.infra.setting_store.config_path", return_value=path):
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.commands, ["[Tab]"])
            self.assertIsNone(setting_store.consume_load_warning())

    def test_import_accepts_version_2(self) -> None:
        text = json.dumps(
            {
                "version": 2,
                "flows": [{"nav_command": "[Tab]", "field": "City"}],
            },
        )
        settings, error = setting_store.validate_scenario_text(text)
        self.assertIsNone(error)
        assert settings is not None
        self.assertEqual(settings.commands, ["[Tab]"])
        self.assertEqual(settings.migration_fields, ["City"])

    def test_log_level_defaults_and_roundtrips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"version": 3, "command_interval_ms": 100}),
                encoding="utf-8",
            )
            with patch(
                "src.infra.setting_store.config_path",
                return_value=path,
            ):
                loaded = setting_store.load_settings()
                self.assertEqual(loaded.log_level, "info")
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    log_level="debug",
                )
                setting_store.clear_cache()
                again = setting_store.load_settings()
            self.assertEqual(again.log_level, "debug")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["log_level"], "debug")
            self.assertEqual(data["version"], 3)

    def test_hardening_fields_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"version": 3, "flows": [{"command": ""}]}),
                encoding="utf-8",
            )
            with patch(
                "src.infra.setting_store.config_path",
                return_value=path,
            ):
                setting_store.clear_cache()
                setting_store.save_settings(
                    "",
                    "Ctrl+Shift+I",
                    100,
                    [""],
                    on_empty_data="error",
                    stop_on_user_input=True,
                    notify_on_finish=True,
                    hardware_key_step_delay_ms=75,
                )
                setting_store.clear_cache()
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.on_empty_data, "error")
            self.assertTrue(loaded.stop_on_user_input)
            self.assertTrue(loaded.notify_on_finish)
            self.assertEqual(loaded.hardware_key_step_delay_ms, 75)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["on_empty_data"], "error")
            self.assertTrue(data["stop_on_user_input"])
            self.assertTrue(data["notify_on_finish"])
            self.assertEqual(data["hardware_key_step_delay_ms"], 75)

    def test_hardening_fields_default_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"version": 3, "flows": [{"command": ""}]}),
                encoding="utf-8",
            )
            with patch(
                "src.infra.setting_store.config_path",
                return_value=path,
            ):
                setting_store.reset_cache()
                loaded = setting_store.load_settings()
            self.assertEqual(loaded.on_empty_data, "skip")
            self.assertFalse(loaded.stop_on_user_input)
            self.assertFalse(loaded.notify_on_finish)
            self.assertEqual(loaded.hardware_key_step_delay_ms, 50)


if __name__ == "__main__":
    unittest.main()


class TestSaveSettingsTable(unittest.TestCase):
    """save_settings は項目の表（_FIELD_NORMALIZERS）に沿って保存する（リファクタ D）。"""

    def _save(self, **changes):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(setting_store, "config_path", return_value=Path(tmp) / "config.json"):
                setting_store.reset_cache()
                setting_store.save_settings("", "Ctrl+Shift+I", 100, ["[Tab]"], **changes)
                return setting_store.load_settings()

    def test_unknown_name_is_rejected(self) -> None:
        with self.assertRaises(TypeError):
            self._save(max_skip_cuont=3)

    def test_none_keeps_or_means_unlimited_per_field(self) -> None:
        self.assertIsNone(self._save(max_skip_count=None).max_skip_count)  # None は「上限なし」
        self.assertEqual(self._save(data_view_mode=None).data_view_mode, "table")  # None は「今の値」

    def test_state_fields_exist_on_app_state(self) -> None:
        from src.controller.app_state import AppState

        state = AppState()
        for name in setting_store.STATE_FIELDS:
            self.assertTrue(hasattr(state, name), name)


class TestSettingsRepositorySnapshotSafety(unittest.TestCase):
    def test_load_settings_returns_isolated_mutable_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = setting_store.SettingsRepository(Path(tmp) / "config.json")
            first = repo.load_settings()
            first.commands.append("[Tab]")
            first.flow_labels.append("external")
            first.flow_column_widths["order"] = 999
            second = repo.load_settings()
            self.assertEqual(second.commands, [""])
            self.assertEqual(second.flow_labels, [])
            self.assertNotIn("order", second.flow_column_widths)

    def test_concurrent_recent_token_updates_are_serialized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = setting_store.SettingsRepository(Path(tmp) / "config.json")
            lines = ["[Tab]", "[Enter]", "[Space]", "[Esc]"] * 20
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(repo.record_recent_nav_tokens, lines))
            tokens = repo.get_recent_nav_tokens()
            self.assertTrue(tokens)
            self.assertLessEqual(len(tokens), setting_store._MAX_RECENT)
            self.assertEqual(len(tokens), len(set(tokens)))

class TestSettingsRepositoryIsolation(unittest.TestCase):
    """SettingsRepository のインスタンス間で状態が混線しないこと。"""

    def test_paths_and_cached_settings_are_independent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path_a = Path(tmp) / "a" / "config.json"
            path_b = Path(tmp) / "b" / "config.json"
            repo_a = setting_store.SettingsRepository(path_a)
            repo_b = setting_store.SettingsRepository(lambda: path_b)

            loaded_a = repo_a.load_settings()
            loaded_b = repo_b.load_settings()
            self.assertIsNot(loaded_a, loaded_b)

            repo_a.save_settings("folder-a", "Ctrl+Shift+I", 100, ["[Tab]"])
            self.assertEqual(repo_a.load_settings().data_folder, "folder-a")
            self.assertEqual(repo_b.load_settings().data_folder, "")
            self.assertTrue(path_a.exists())
            self.assertFalse(path_b.exists())

    def test_load_warning_is_independent_between_instances(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            corrupt_path = Path(tmp) / "corrupt.json"
            valid_path = Path(tmp) / "valid.json"
            corrupt_path.write_text("{broken", encoding="utf-8")
            valid_path.write_text(
                json.dumps({"version": 3, "flows": [{"command": ""}]}),
                encoding="utf-8",
            )
            corrupt_repo = setting_store.SettingsRepository(corrupt_path)
            valid_repo = setting_store.SettingsRepository(valid_path)

            corrupt_repo.load_settings()
            valid_repo.load_settings()

            warning = corrupt_repo.consume_load_warning()
            self.assertIsNotNone(warning)
            self.assertIn("壊れていた", warning or "")
            self.assertIsNone(valid_repo.consume_load_warning())
            self.assertIsNone(corrupt_repo.consume_load_warning())

    def test_write_blocked_state_is_independent_between_instances(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            blocked_path = Path(tmp) / "config.json"
            blocked_path.mkdir()
            writable_path = Path(tmp) / "other" / "config.json"
            blocked_repo = setting_store.SettingsRepository(blocked_path)
            writable_repo = setting_store.SettingsRepository(writable_path)

            blocked_repo.load_settings()
            with self.assertRaises(OSError):
                blocked_repo.save_settings("", "Ctrl+Shift+I", 100, [""])
            writable_repo.save_settings(
                "writable",
                "Ctrl+Shift+I",
                100,
                [""],
            )
            self.assertTrue(writable_path.exists())
            self.assertEqual(writable_repo.load_settings().data_folder, "writable")

