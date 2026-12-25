"""アクセス権の無い場所・ほかのアプリが使用中のファイルでも、止まらずに理由を伝える（v2.8.3）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.infra import fs_safe, setting_store


def _denied(*_args, **_kwargs):
    raise PermissionError(13, "アクセスが拒否されました")


class TestFsSafe(unittest.TestCase):
    def test_checks_return_false_instead_of_raising(self) -> None:
        with patch("pathlib.Path.stat", side_effect=_denied):
            self.assertFalse(fs_safe.exists("X:/secret/data.csv"))
            self.assertFalse(fs_safe.is_file("X:/secret/data.csv"))
            self.assertFalse(fs_safe.is_dir("X:/secret"))

    def test_can_list_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(fs_safe.can_list_dir(tmp))
            with patch("src.infra.fs_safe.os.scandir", side_effect=_denied):
                self.assertFalse(fs_safe.can_list_dir(tmp))

    def test_access_error_reason(self) -> None:
        self.assertIn("アクセス権", fs_safe.access_error_reason(PermissionError(13, "x")) or "")
        locked = PermissionError(13, "x")
        locked.winerror = 32  # type: ignore[attr-defined] - Windows の共有違反
        self.assertIn("使用中", fs_safe.access_error_reason(locked) or "")
        self.assertIsNone(fs_safe.access_error_reason(FileNotFoundError(2, "x")))
        self.assertIsNone(fs_safe.access_error_reason(ValueError("x")))


class TestDataFileInDeniedFolder(unittest.TestCase):
    """報告の事例: 設定のデータファイルが、アクセス権の無いフォルダに実在する。"""

    def test_dialog_skips_folder_that_cannot_be_listed(self) -> None:
        from tests.test_data_file_missing import TestDataFileMissing

        case = TestDataFileMissing("test_starts_in_nearest_existing_folder")
        case.setUp()
        try:
            secret = case.base / "secret"
            secret.mkdir()
            (secret / "data.csv").write_text("a\n1\n", encoding="utf-8")
            case.path = str(secret / "data.csv")
            case.panel.set_data_folder(str(secret))
            real_scandir = fs_safe.os.scandir

            def scandir(path):
                if Path(path) == secret:
                    raise PermissionError(13, "アクセスが拒否されました")
                return real_scandir(path)

            with patch("src.infra.fs_safe.os.scandir", side_effect=scandir):
                ask = case._browse(return_value="")
            self.assertEqual(ask.call_args.kwargs["initialdir"], str(case.base))
        finally:
            case.tearDown()

    def test_load_reports_permission_clearly(self) -> None:
        from tests.test_v27_features import _controller

        controller = _controller()
        with patch("src.controller.data_session.read_data", side_effect=PermissionError(13, "denied")):
            message = controller.load_data("C:/secret/data.csv") or ""
        self.assertIn("アクセス権がありません", message)
        self.assertIn("data.csv", message)
        locked = PermissionError(13, "x")
        locked.winerror = 32  # type: ignore[attr-defined]
        with patch("src.controller.data_session.read_data", side_effect=locked):
            self.assertIn("使用中", controller.load_data("C:/data.xlsx") or "")


class TestConfigInDeniedFolder(unittest.TestCase):
    def test_unreadable_config_does_not_crash_startup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            setting_store, "config_path", return_value=Path(tmp) / "config.json"
        ), patch("pathlib.Path.exists", side_effect=_denied):
            settings = setting_store._load_from_disk()
            self.assertEqual(settings.commands, [""])
            self.assertIsNotNone(setting_store.consume_load_warning())

    def test_save_failure_is_shown_once(self) -> None:
        from tests.test_v27_features import _controller

        controller = _controller()
        with patch("src.infra.setting_store.save_settings", side_effect=PermissionError(13, "denied")):
            controller._autosave()
            first = controller.pending_error
            controller.pending_error = None
            controller._autosave()
            controller._autosave()
        self.assertIn("アクセス権", first or "")
        self.assertIsNone(controller.pending_error)  # 同じ失敗は画面で何度も知らせない
        self.assertIn("アクセス権", controller.state.status_message)
        controller._autosave()  # 保存できるようになれば、次の失敗はまた知らせる
        self.assertIsNone(getattr(controller, "_autosave_error_shown", None))


class TestScenarioInDeniedFolder(unittest.TestCase):
    def test_open_keeps_recent_entry_and_explains(self) -> None:
        import tkinter as tk

        from src.gui.app_dialogs import AppDialogsMixin

        dialogs = AppDialogsMixin.__new__(AppDialogsMixin)
        from tests.test_v27_features import _controller

        dialogs.controller = _controller()
        dialogs.controller.state.recent_scenarios = ["C:/secret/s.json"]
        dialogs._ui_alive = lambda: True  # type: ignore[method-assign]
        root = tk.Tk()
        root.withdraw()
        try:
            with patch("pathlib.Path.read_text", side_effect=_denied), patch(
                "pathlib.Path.stat", side_effect=_denied
            ), patch("src.gui.app_dialogs.messagebox.showerror") as shown:
                dialogs._open_scenario_path("C:/secret/s.json", root)
        finally:
            root.destroy()
        self.assertIn("アクセス権", shown.call_args.args[1])
        self.assertEqual(dialogs.controller.state.recent_scenarios, ["C:/secret/s.json"])

    def test_scenario_exists_is_safe(self) -> None:
        from src.gui.app_menu import scenario_exists

        with patch("pathlib.Path.stat", side_effect=_denied):
            self.assertFalse(scenario_exists("C:/secret/s.json"))


if __name__ == "__main__":
    unittest.main()
