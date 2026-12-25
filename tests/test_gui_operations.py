"""よく使う画面操作のテスト（画像管理・フロー操作・セル編集・シナリオの読み書き）。

カバレッジの低かった部品（画像管理 12%、フロー操作 28%、セル編集 37%、ダイアログ 34%）の安全網。
"""

from __future__ import annotations

import pathlib
import tempfile
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from src.domain.image_template import ImageTemplate
from src.infra.image_codec import encode_png


def _template(template_id: str, label: str = "") -> ImageTemplate:
    return ImageTemplate(
        template_id=template_id,
        label=label or f"画像{template_id}",
        data=encode_png(Image.new("RGB", (30, 20), (200, 10, 10))),
    )


class _AppCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.geometry("1000x650+0+0")
        self._config = patch(
            "src.infra.setting_store.config_path",
            return_value=pathlib.Path(tempfile.mkdtemp()) / "config.json",
        )
        self._config.start()
        from src.infra import setting_store

        setting_store.reset_cache()
        from src.gui.app import AutoInputApp

        self.app = AutoInputApp(self.root)
        self.controller = self.app.controller
        self.pump()

    def tearDown(self) -> None:
        from src.gui.image_template_manager import ImageTemplateManager

        if ImageTemplateManager._instance is not None:
            ImageTemplateManager._instance.abandon()
        self.controller.shutdown(skip_save=True)
        self.root.destroy()
        self._config.stop()

    def pump(self, times: int = 6) -> None:
        for _ in range(times):
            self.root.update()

    def export_and_wait(self, name: str, path: pathlib.Path) -> None:
        """書き出しは裏で書くので、「最近使ったシナリオ」に入る（書き終えた）まで画面を回す。"""
        with patch("src.gui.app_dialogs.filedialog.asksaveasfilename", return_value=str(path)):
            self.app._export_scenario(self.root, name)
        deadline = time.monotonic() + 5
        while str(path) not in self.controller.state.recent_scenarios and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertIn(str(path), self.controller.state.recent_scenarios, "書き出しが終わらない")

    def wait_until_idle(self, timeout: float = 10) -> None:
        """裏の読み込み（シナリオ・データファイル）が終わり、結果のダイアログが出るまで画面を回す。"""
        deadline = time.monotonic() + timeout
        self.pump(2)
        while self.controller.state.busy_message and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.pump()
        self.assertEqual(self.controller.state.busy_message, "", "読み込みが終わらない")

    def commands(self) -> list[str]:
        return list(self.controller.state.commands)


class TestFlowOperations(_AppCase):
    def _three_flows(self) -> None:
        self.controller.set_command(0, "[Tab]")
        self.controller.insert_flow_after(0)
        self.controller.set_command(1, "[Enter]")
        self.controller.insert_flow_after(1)
        self.controller.set_command(2, "[Esc]")
        self.pump()

    def test_add_inserts_after_the_focused_row_and_moves_focus(self) -> None:
        self._three_flows()
        self.app.grid_editor.focus_row_index = 0
        self.app._add_flow()
        self.pump()
        self.assertEqual(self.commands(), ["[Tab]", "", "[Enter]", "[Esc]"])
        self.assertEqual(self.app.grid_editor.focus_row_index, 1)
        self.assertEqual(len(self.app.tree.get_children()), 4)

    def test_move_up_and_down_follow_the_row(self) -> None:
        self._three_flows()
        self.app.grid_editor.focus_row_index = 2
        self.app._move_flow_up()
        self.pump()
        self.assertEqual(self.commands(), ["[Tab]", "[Esc]", "[Enter]"])
        self.assertEqual(self.app.grid_editor.focus_row_index, 1)
        self.app._move_flow_down()
        self.pump()
        self.assertEqual(self.commands(), ["[Tab]", "[Enter]", "[Esc]"])
        self.assertEqual(self.app.grid_editor.focus_row_index, 2)

    def test_delete_key_asks_only_when_the_row_has_a_command(self) -> None:
        self._three_flows()
        self.app.grid_editor.focus_row_index = 1
        with patch("src.gui.flow_actions.messagebox.askyesno", return_value=False) as ask:
            self.app._on_grid_delete_key()
        ask.assert_called_once()
        self.assertEqual(len(self.commands()), 3)  # いいえ → 消さない
        with patch("src.gui.flow_actions.messagebox.askyesno", return_value=True):
            self.app._on_grid_delete_key()
        self.pump()
        self.assertEqual(self.commands(), ["[Tab]", "[Esc]"])
        self.controller.insert_flow_after(1)  # 空の行は確認しない
        self.pump()
        self.app.grid_editor.focus_row_index = 2
        with patch("src.gui.flow_actions.messagebox.askyesno") as ask:
            self.app._on_grid_delete_key()
        ask.assert_not_called()
        self.assertEqual(self.commands(), ["[Tab]", "[Esc]"])

    def test_nothing_changes_while_running(self) -> None:
        self._three_flows()
        self.controller.state.is_inputting = True
        try:
            self.app._add_flow()
            self.app._remove_flow()
            self.app._move_flow_up()
            self.assertIsNone(self.app._shortcut(self.app._add_flow))
        finally:
            self.controller.state.is_inputting = False
        self.assertEqual(len(self.commands()), 3)

    def test_status_bar_action_opens_the_first_command_cell(self) -> None:
        from src.controller.status_view import ACTION_EDIT_COMMAND

        self.app._on_status_action(ACTION_EDIT_COMMAND)
        self.pump()
        self.assertTrue(self.app.grid_editor.is_editing)
        self.assertEqual(self.app.grid_editor.focus_row_index, 0)


class TestCellEditing(_AppCase):
    def _edit_command(self, row: int = 0):
        item = self.app.tree.get_children()[row]
        self.app.grid_editor._begin_cell_edit(item, self.app.grid_editor.COMMAND_COL)
        self.pump()
        return self.app.grid_editor._edit_entry

    def test_commit_normalizes_and_saves(self) -> None:
        entry = self._edit_command().entry
        entry.delete(0, tk.END)
        entry.insert(0, "[tab],[enter]")
        self.app.grid_editor._commit_cell_edit()
        self.pump()
        self.assertFalse(self.app.grid_editor.is_editing)
        self.assertEqual(self.commands()[0], "[Tab],[Enter]")

    def test_cancel_keeps_the_old_command(self) -> None:
        self.controller.set_command(0, "[Tab]")
        self.pump()
        entry = self._edit_command().entry
        entry.delete(0, tk.END)
        entry.insert(0, "[Enter]")
        self.app.grid_editor._commit_cell_edit(cancel=True)
        self.pump()
        self.assertEqual(self.commands()[0], "[Tab]")

    def test_typing_on_a_command_cell_starts_editing_with_that_character(self) -> None:
        editor = self.app.grid_editor
        editor.focus_row_index = 0
        editor._focus_col = editor.COMMAND_COL
        editor._ensure_focus()
        editor._on_grid_key(SimpleNamespace(keysym="bracketleft", char="[", state=0))
        self.pump()
        self.assertTrue(editor.is_editing)
        self.assertEqual(editor._edit_entry.get(), "[")
        editor._commit_cell_edit(cancel=True)

    def test_alt_up_down_moves_the_flow(self) -> None:
        self.controller.set_command(0, "[Tab]")
        self.controller.insert_flow_after(0)
        self.controller.set_command(1, "[Enter]")
        self.pump()
        editor = self.app.grid_editor
        editor.focus_row_index = 1
        editor._ensure_focus()
        editor._on_grid_key(SimpleNamespace(keysym="Up", char="", state=0x20000))
        self.pump()
        self.assertEqual(self.commands(), ["[Enter]", "[Tab]"])
        self.assertEqual(editor.focus_row_index, 0)


class TestImageTemplateManager(_AppCase):
    def _open(self, templates: list[ImageTemplate] | None = None):
        from src.gui.image_template_manager import ImageTemplateManager

        self.controller.set_image_templates(list(templates or []))
        self.app._open_image_templates()
        self.pump()
        return ImageTemplateManager._instance

    def _form(self):
        from src.gui.image_template_manager import ImageTemplateFormDialog

        forms = [w for w in self.app._image_manager.winfo_children() if isinstance(w, ImageTemplateFormDialog)]
        return forms[-1]

    def test_register_a_new_image(self) -> None:
        manager = self._open()
        manager._open_new()
        self.pump()
        form = self._form()
        self.assertEqual(form.id_var.get(), "1")
        form._captured_image = Image.new("RGB", (24, 16), (0, 0, 0))
        form.label_var.set("OK ボタン")
        with patch("src.gui.image_template_manager.messagebox.showinfo") as info:
            form._save()
        self.pump()
        info.assert_called_once()
        saved = self.controller.state.image_templates
        self.assertEqual([(t.template_id, t.label) for t in saved], [("1", "OK ボタン")])
        self.assertEqual(manager.tree.get_children(), ("1",))

    def test_save_without_capture_or_with_a_used_id_is_refused(self) -> None:
        manager = self._open([_template("1")])
        manager._open_new()
        self.pump()
        form = self._form()
        with patch("src.gui.image_template_manager.messagebox.showwarning") as warn:
            form._save()
        warn.assert_called_once()
        form._captured_image = Image.new("RGB", (8, 8))
        form.id_var.set("1")
        with patch("src.gui.image_template_manager.messagebox.showerror") as error:
            form._save()
        self.assertIn("同じ ID", error.call_args.args[1])
        self.assertEqual(len(self.controller.state.image_templates), 1)

    def test_edit_preview_and_remove(self) -> None:
        manager = self._open([_template("1"), _template("2")])
        manager.tree.selection_set("2")
        manager._on_select()
        self.pump()
        self.assertGreater(manager._preview_size[0], 0)  # プレビューが出た
        manager._open_edit()
        self.pump()
        form = self._form()
        self.assertEqual(form.label_var.get(), "画像2")
        form.label_var.set("閉じる")
        with patch("src.gui.image_template_manager.messagebox.showinfo"):
            form._save()
        self.pump()
        self.assertEqual(self.controller.state.image_templates[1].label, "閉じる")
        manager.tree.selection_set("1")
        manager._remove_selected()
        self.pump()
        self.assertEqual([t.template_id for t in self.controller.state.image_templates], ["2"])
        self.assertEqual(manager.preview_label.cget("text"), "（未選択）")

    def test_broken_image_data_shows_no_preview(self) -> None:
        broken = ImageTemplate(template_id="1", label="x", data="not-an-image")
        manager = self._open([broken])
        manager.tree.selection_set("1")
        manager._on_select()
        self.assertEqual(manager.preview_label.cget("text"), "プレビュー不可")

    def test_invalid_common_confidence_is_reported(self) -> None:
        manager = self._open([_template("1")])
        manager._common_confidence_var.set("abc")
        with patch("src.gui.image_template_manager.messagebox.showerror") as error:
            manager._open_new()
        error.assert_called_once()


class TestScenarioFiles(_AppCase):
    def test_export_then_import_round_trip(self) -> None:
        self.controller.set_command(0, "[Tab],[Table:1,date,type]")
        self.pump()
        path = pathlib.Path(tempfile.mkdtemp()) / "scenario.json"
        self.export_and_wait("テスト", path)
        self.assertTrue(path.is_file())
        self.controller.set_command(0, "[Esc]")
        with patch("src.gui.app_dialogs.filedialog.askopenfilename", return_value=str(path)), patch(
            "src.gui.app_dialogs.messagebox.showinfo"
        ) as shown:
            self.app._import_scenario(self.root)
            self.wait_until_idle()
        shown.assert_called_once()
        self.assertEqual(self.commands()[0], "[Tab],[Table:1,date,type]")
        self.assertIn(str(path), self.controller.state.recent_scenarios)

    def test_export_write_failure_is_reported_without_freezing(self) -> None:
        path = pathlib.Path(tempfile.mkdtemp()) / "denied.json"

        def slow_denied(_path: pathlib.Path, _text: str) -> None:
            time.sleep(0.3)
            raise PermissionError(13, "denied")

        with patch("src.gui.app_dialogs.filedialog.asksaveasfilename", return_value=str(path)), patch(
            "src.gui.app_dialogs.atomic_write_text", side_effect=slow_denied
        ), patch("src.gui.app_dialogs.messagebox.showerror") as error:
            started = time.monotonic()
            self.app._export_scenario(self.root, "失敗")
            self.assertLess(time.monotonic() - started, 0.25, "書き込みの終わりを画面スレッドで待たない")
            deadline = time.monotonic() + 5
            while not error.called and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
        error.assert_called_once()
        self.assertNotIn(str(path), self.controller.state.recent_scenarios)

    def test_unreadable_scenario_is_reported(self) -> None:
        path = pathlib.Path(tempfile.mkdtemp()) / "broken.json"
        path.write_text("{ not json", encoding="utf-8")
        with patch("src.gui.app_dialogs.filedialog.askopenfilename", return_value=str(path)), patch(
            "src.gui.app_dialogs.messagebox.showerror"
        ) as error:
            self.app._import_scenario(self.root)
            self.wait_until_idle()
        error.assert_called_once()

    def _export_with_run(self) -> pathlib.Path:
        self.controller.set_command(0, '[Run:"notepad.exe"],[Enter]')
        self.pump()
        path = pathlib.Path(tempfile.mkdtemp()) / "launch.json"
        self.export_and_wait("起動あり", path)
        self.controller.set_command(0, "[Esc]")
        # 自分で書き出したものは「最近使ったシナリオ」に入り確認を省くので、人から受け取った想定で外す。
        self.controller.state.recent_scenarios.clear()
        return path

    def test_scenario_that_launches_apps_asks_first(self) -> None:
        path = self._export_with_run()
        with patch("src.gui.app_dialogs.messagebox.askyesno", return_value=False) as ask:
            self.app._open_scenario_path(str(path), self.root)
            self.wait_until_idle()
        self.assertIn('[Run:"notepad.exe"]', ask.call_args.args[1])
        self.assertEqual(self.commands()[0], "[Esc]", "断ったら読み込まない")
        with patch("src.gui.app_dialogs.messagebox.askyesno", return_value=True), patch(
            "src.gui.app_dialogs.messagebox.showinfo"
        ):
            self.app._open_scenario_path(str(path), self.root)
            self.wait_until_idle()
        self.assertTrue(self.commands()[0].startswith("[Run:"))
        with patch("src.gui.app_dialogs.messagebox.askyesno") as again, patch(
            "src.gui.app_dialogs.messagebox.showinfo"
        ):
            self.app._open_scenario_path(str(path), self.root)
            self.wait_until_idle()
        again.assert_not_called()


if __name__ == "__main__":
    unittest.main()
