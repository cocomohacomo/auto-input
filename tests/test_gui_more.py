"""画面の操作テスト（P2-18 で追加）: 表のキー操作・クリック・ラベル編集、ツールチップ、窓の配置。"""

from __future__ import annotations

import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_gui_operations import _AppCase


def _key(keysym: str, char: str = "", state: int = 0) -> SimpleNamespace:
    return SimpleNamespace(keysym=keysym, char=char, state=state)


class TestGridKeyboard(_AppCase):
    def setUp(self) -> None:
        super().setUp()
        self.controller.set_command(0, "[Tab]")
        self.controller.insert_flow_after(0)
        self.controller.set_command(1, "[Enter]")
        self.pump()
        self.editor = self.app.grid_editor
        self.editor.focus_row_index = 0
        self.editor._focus_col = self.editor.GRID_COLS[0]
        self.editor._ensure_focus()

    def test_arrows_move_between_cells_and_rows(self) -> None:
        editor = self.editor
        cols = editor.GRID_COLS
        editor._on_grid_key(_key("Right"))
        self.assertEqual(editor._focus_col, cols[1])
        editor._on_grid_key(_key("Left"))
        self.assertEqual(editor._focus_col, cols[0])
        editor._on_grid_key(_key("Down"))
        self.assertEqual(editor.focus_row_index, 1)
        editor._on_grid_key(_key("Down"))
        self.assertEqual(editor.focus_row_index, 1, "最後の行より下へは行かない")
        editor._on_grid_key(_key("Up"))
        self.assertEqual(editor.focus_row_index, 0)

    def test_enter_moves_right_and_wraps_to_the_next_row(self) -> None:
        editor = self.editor
        cols = editor.GRID_COLS
        editor._focus_col = cols[-1]
        editor._on_grid_key(_key("Return"))
        self.assertEqual((editor.focus_row_index, editor._focus_col), (1, cols[0]))
        editor._on_grid_key(_key("Left"))
        self.assertEqual((editor.focus_row_index, editor._focus_col), (0, cols[-1]))

    def test_f2_edits_the_command_cell(self) -> None:
        editor = self.editor
        editor._focus_col = editor.COMMAND_COL
        editor._on_grid_f2(None)
        self.pump()
        self.assertTrue(editor.is_editing)
        self.assertEqual(editor._edit_entry.get(), "[Tab]")
        editor._commit_cell_edit(cancel=True)
        self.assertFalse(editor.is_editing)

    def test_ctrl_keys_do_not_start_editing(self) -> None:
        editor = self.editor
        editor._focus_col = editor.COMMAND_COL
        self.assertIsNone(editor._typable_command_char(_key("c", "c", state=0x0004)))
        self.assertEqual(editor._typable_command_char(_key("a", "a")), "a")
        self.assertEqual(editor._typable_command_char(_key("space", "")), " ")

    def test_keys_do_nothing_while_running(self) -> None:
        editor = self.editor
        self.controller.state.is_inputting = True
        try:
            self.assertIsNone(editor._on_grid_key(_key("Down")))
            self.assertEqual(editor.focus_row_index, 0)
            self.assertEqual(editor._on_grid_f2(None), "break")
            self.assertFalse(editor.is_editing)
        finally:
            self.controller.state.is_inputting = False

    def _cell_point(self, row: int, column: str) -> SimpleNamespace:
        tree = self.app.tree
        item = tree.get_children()[row]
        tree.see(item)
        self.pump()
        bbox = tree.bbox(item, column)
        self.assertTrue(bbox, "セルが画面に出ていない")
        x, y, width, height = bbox
        return SimpleNamespace(x=x + width // 2, y=y + height // 2)

    def test_click_moves_focus_and_double_click_edits(self) -> None:
        editor = self.editor
        point = self._cell_point(1, editor.COMMAND_COL)
        editor._on_tree_click(point)
        self.assertEqual((editor.focus_row_index, editor._focus_col), (1, editor.COMMAND_COL))
        self.assertEqual(editor._on_tree_double_click(point), "break")
        self.pump()
        self.assertTrue(editor.is_editing)
        self.assertEqual(editor._edit_entry.get(), "[Enter]")
        editor._commit_cell_edit(cancel=True)

    def test_label_edit_commits_and_cancels(self) -> None:
        editor = self.editor
        item = self.app.tree.get_children()[0]
        editor._begin_cell_edit(item, editor.LABEL_COL)
        self.pump()
        self.assertTrue(editor.is_editing)
        entry = editor._edit_entry
        entry.delete(0, tk.END)
        entry.insert(0, "ログイン")
        editor._label_commit()
        self.pump()
        self.assertEqual(self.controller.state.flow_labels[0], "ログイン")
        editor._begin_cell_edit(item, editor.LABEL_COL)
        self.pump()
        editor._edit_entry.insert(tk.END, "（変更）")
        editor._label_cancel_edit()
        self.pump()
        self.assertEqual(self.controller.state.flow_labels[0], "ログイン")


class TestTooltips(_AppCase):
    def test_tooltip_shows_and_hides(self) -> None:
        from src.gui.widgets import Tooltip

        button = tk.Button(self.root, text="x")
        button.pack()
        self.pump()
        tip = Tooltip(button, "説明")
        tip._show()
        self.pump()
        window = tip._tip._window
        self.assertIsNotNone(window)
        self.assertEqual(window.state(), "normal")
        tip._cancel()
        self.assertEqual(window.state(), "withdrawn")

    def test_tree_cell_tooltip_uses_the_provider(self) -> None:
        from src.gui.widgets import TreeCellTooltip

        tree = self.app.tree
        asked: list[tuple[str, str]] = []

        def provider(item: str, column: str) -> str:
            asked.append((item, column))
            return "全文"

        tip = TreeCellTooltip(tree, provider)
        item = tree.get_children()[0]
        tip._cell = (item, "#1")
        tip._show((item, "#1"), 10, 10)
        self.pump()
        self.assertEqual(asked, [(item, "#1")])
        self.assertEqual(tip._tip._window.state(), "normal")
        tip._show(("gone", "#1"), 10, 10)
        self.assertEqual(len(asked), 1, "別のセルへ移った後は出さない")
        tip._hide()
        self.assertEqual(tip._tip._window.state(), "withdrawn")


class TestWindowPlacement(_AppCase):
    def test_center_toplevel_places_the_window_on_screen(self) -> None:
        from src.gui.window_utils import center_toplevel

        window = tk.Toplevel(self.root)
        try:
            center_toplevel(window, width=200, height=100)
            self.pump()
            geometry = window.geometry()
            self.assertTrue(geometry.startswith("200x100+"), geometry)
            x, y = (int(v) for v in geometry.split("+")[1:3])
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
        finally:
            window.destroy()

    def test_shrink_file_dialog_gives_up_quietly_without_a_dialog(self) -> None:
        from src.gui import window_utils

        with patch.object(window_utils.time, "sleep"):
            window_utils._shrink_open_file_dialog_worker(title="開く", width=10, height=10, timeout_sec=0.01)


if __name__ == "__main__":
    unittest.main()


class TestFlowActions(_AppCase):
    def setUp(self) -> None:
        super().setUp()
        self.controller.set_command(0, "[Tab]")
        self.pump()
        self.app.grid_editor.focus_row_index = 0

    def test_insert_and_append_data_cell_flows(self) -> None:
        self.app._insert_data_cell_flow("[Table:1]", before=True)
        self.pump()
        self.assertEqual(self.commands()[:2], ["[Table:1]", "[Tab]"])
        self.app.grid_editor.focus_row_index = 1
        self.app._append_data_cell_flow("[Table:2]")
        self.pump()
        self.assertIn("[Table:2]", self.commands()[1])
        before = self.commands()
        self.app._insert_data_cell_flow("   ", before=False)
        self.app._append_data_cell_flow("")
        self.assertEqual(self.commands(), before, "空のトークンは入れない")

    def test_actions_are_ignored_while_running(self) -> None:
        self.controller.state.is_inputting = True
        try:
            before = self.commands()
            self.app._add_flow()
            self.app._remove_flow()
            self.app._insert_data_cell_flow("[Table:1]", before=True)
            self.app._append_data_cell_flow("[Table:1]")
            self.app._move_flow_down()
            self.assertEqual(self.commands(), before)
            self.assertIsNone(self.app._shortcut(lambda: self.fail("実行中は動かない")))
        finally:
            self.controller.state.is_inputting = False

    def test_status_bar_click_starts_editing_the_first_command(self) -> None:
        from src.controller.status_view import ACTION_EDIT_COMMAND

        self.app._on_status_action(ACTION_EDIT_COMMAND)
        self.pump()
        self.assertTrue(self.app.grid_editor.is_editing)
        self.app.grid_editor._commit_cell_edit(cancel=True)

    def test_flow_column_edit_moves_to_the_detail_panel(self) -> None:
        with patch.object(self.app.flow_panel, "focus_editor") as focus:
            self.app._edit_flow_control()
        focus.assert_called_once()
        self.assertEqual(self.app.flow_panel.row_index, 0)

    def test_delete_key_asks_before_removing_a_filled_flow(self) -> None:
        self.controller.insert_flow_after(0)
        self.pump()
        with patch("src.gui.flow_actions.messagebox.askyesno", return_value=False) as ask:
            self.app._on_grid_delete_key()
        ask.assert_called_once()
        self.assertEqual(len(self.commands()), 2)
        self.app.grid_editor.focus_row_index = 1
        with patch("src.gui.flow_actions.messagebox.askyesno") as ask_empty:
            self.app._on_grid_delete_key()
        ask_empty.assert_not_called()
        self.assertEqual(self.commands(), ["[Tab]"])


class TestSheetViewerSelection(unittest.TestCase):
    def setUp(self) -> None:
        from src.domain.models import SheetGrid
        from src.gui.sheet_viewer import SheetViewer

        self.root = tk.Tk()
        self.selected: list[str] = []
        self.inserted: list[tuple[str, bool]] = []
        self.appended: list[str] = []
        self.viewer = SheetViewer(
            self.root,
            on_select=self.selected.append,
            on_insert_flow=lambda token, before: self.inserted.append((token, before)),
            on_append_flow=self.appended.append,
        )
        self.viewer.pack(fill=tk.BOTH, expand=True)
        grid = SheetGrid(name="請求書", values=[["a", "b"], ["c", "d"]], row_count=2, column_count=2)
        self.viewer.show_grid(grid)
        self.root.update()

    def tearDown(self) -> None:
        self.root.destroy()

    def test_selecting_a_cell_reports_its_address_and_token(self) -> None:
        self.viewer.select_only_cell(1, 1)
        self.viewer._on_select_event()
        self.assertEqual(self.selected[-1], "B2")
        self.assertEqual(self.viewer.selected_data_token(), "[Data:請求書,B2]")

    def test_insert_and_append_requests_carry_the_token(self) -> None:
        self.viewer.select_only_cell(0, 0)
        self.viewer._request_insert(before=True)
        self.viewer._request_insert(before=False)
        self.viewer._request_append()
        self.assertEqual(self.inserted, [("[Data:請求書,A1]", True), ("[Data:請求書,A1]", False)])
        self.assertEqual(self.appended, ["[Data:請求書,A1]"])

    def test_menu_disabled_blocks_requests(self) -> None:
        self.viewer.select_only_cell(0, 0)
        self.viewer.set_menu_enabled(False)
        self.viewer._request_insert(before=True)
        self.viewer._request_append()
        self.assertEqual((self.inserted, self.appended), ([], []))

    def test_clear_removes_the_selection(self) -> None:
        self.viewer.select_only_cell(0, 1)
        self.viewer.clear()
        self.assertEqual(self.viewer.selected_data_token(), "")

    def test_right_click_outside_the_table_does_nothing(self) -> None:
        self.viewer._on_right_click(None)
        with patch.object(self.viewer.sheet, "identify_region", return_value="header"):
            self.viewer._on_right_click(SimpleNamespace(x=1, y=1, x_root=1, y_root=1))
        self.assertEqual(self.selected, [])

    def test_right_click_on_a_cell_selects_it_and_opens_the_menu(self) -> None:
        event = SimpleNamespace(x=5, y=5, x_root=5, y_root=5)
        with patch.object(self.viewer.sheet, "identify_region", return_value="table"), patch.object(
            self.viewer.sheet, "identify_row", return_value=1
        ), patch.object(self.viewer.sheet, "identify_column", return_value=0), patch.object(
            self.viewer._menu, "tk_popup"
        ) as popup:
            self.viewer._on_right_click(event)
        self.assertEqual(self.selected[-1], "A2")
        popup.assert_called_once_with(5, 5)


class TestRefreshAndClose(_AppCase):
    def tearDown(self) -> None:
        if not self.app._closed:
            super().tearDown()
            return
        self._config.stop()

    def test_finish_notice_and_pending_error_are_shown_once(self) -> None:
        self.controller.pending_finish_notice = ("実行完了", "おわり", "warning")
        self.controller.pending_error = "失敗"
        with patch("src.gui.app.messagebox.showwarning") as warn, patch("src.gui.app.messagebox.showerror") as error:
            self.app._apply_refresh()
            self.app._apply_refresh()
        warn.assert_called_once_with("実行完了", "おわり")
        error.assert_called_once_with("エラー", "失敗")

    def test_info_and_error_notices_use_their_own_dialogs(self) -> None:
        for kind, name in (("info", "showinfo"), ("error", "showerror")):
            self.controller.pending_finish_notice = ("題", "本文", kind)
            with patch(f"src.gui.app.messagebox.{name}") as shown:
                self.app._apply_refresh()
            shown.assert_called_once_with("題", "本文")

    def test_topmost_toggle_is_saved(self) -> None:
        self.app.topmost_var.set(True)
        self.app._toggle_always_on_top()
        self.assertTrue(self.controller.state.always_on_top)
        self.app.topmost_var.set(False)
        self.app._toggle_always_on_top()
        self.assertFalse(self.controller.state.always_on_top)

    def test_close_while_running_can_be_cancelled(self) -> None:
        self.controller.state.is_inputting = True
        try:
            with patch("src.gui.app.messagebox.askokcancel", return_value=False):
                self.app._on_close()
            self.assertFalse(self.app._closed)
        finally:
            self.controller.state.is_inputting = False

    def test_close_when_the_engine_does_not_stop_is_refused(self) -> None:
        self.controller.state.is_inputting = True
        try:
            with patch("src.gui.app.messagebox.askokcancel", return_value=True), patch.object(
                self.controller, "stop_and_wait_input", return_value=False
            ), patch("src.gui.app.messagebox.showwarning") as warn:
                self.app._on_close()
            warn.assert_called_once()
            self.assertFalse(self.app._closed)
        finally:
            self.controller.state.is_inputting = False

    def test_save_failure_on_close_asks_before_quitting(self) -> None:
        with patch.object(self.controller, "try_save", return_value="書けません"), patch(
            "src.gui.app.messagebox.showwarning"
        ), patch("src.gui.app.messagebox.askokcancel", return_value=False):
            self.app._on_close()
        self.assertFalse(self.app._closed)
        with patch.object(self.controller, "try_save", return_value="書けません"), patch(
            "src.gui.app.messagebox.showwarning"
        ), patch("src.gui.app.messagebox.askokcancel", return_value=True):
            self.app._on_close()
        self.assertTrue(self.app._closed)

    def test_normal_close_saves_and_destroys_the_window(self) -> None:
        with patch.object(self.controller, "try_save", return_value=None) as save:
            self.app._on_close()
        save.assert_called_once_with(force=True)
        self.assertTrue(self.app._closed)


class TestSettingsDialogValidation(unittest.TestCase):
    def setUp(self) -> None:
        from src.gui.settings_dialog import SettingsDialog, SettingsForm

        self.root = tk.Tk()
        self.applied: list[tuple] = []
        self.exported: list[str] = []
        self.form = SettingsForm(
            trigger_command="Ctrl+Shift+I",
            command_interval_ms=100,
            max_skip_count=10,
            clear_clipboard_per_flow=False,
            image_match_full_desktop=False,
            scenario_name="テスト",
        )
        self.imported: SettingsForm | None = None
        self.dialog = SettingsDialog(
            self.root,
            form=self.form,
            on_apply=lambda *args, **kwargs: self.applied.append((args, kwargs)) or None,
            on_import=lambda _parent, loaded: loaded(self.imported) if self.imported is not None else None,
            on_export=lambda _parent, name: self.exported.append(name),
        )
        self.root.update()

    def tearDown(self) -> None:
        if self.dialog.winfo_exists():
            self.dialog.destroy()
        self.root.destroy()

    def commit_with_warning(self) -> str:
        with patch("src.gui.settings_dialog.messagebox.showwarning") as warn:
            self.assertFalse(self.dialog._commit_form())
        warn.assert_called_once()
        return warn.call_args.args[1]

    def test_valid_form_is_applied(self) -> None:
        self.assertTrue(self.dialog._commit_form())
        args, kwargs = self.applied[-1]
        self.assertEqual(args[:3], ("Ctrl+Shift+I", 100, 10))
        self.assertEqual(kwargs["options"]["error_screenshot"], True)

    def test_bad_numbers_are_reported(self) -> None:
        self.dialog.interval_var.set("abc")
        self.assertIn("コマンド間隔", self.commit_with_warning())
        self.dialog.interval_var.set("100")
        self.dialog.flow_interval_var.set("x")
        self.assertIn("フロー間隔", self.commit_with_warning())
        self.dialog.flow_interval_var.set("0")
        self.dialog.skip_limit_var.set("0")
        self.assertIn("スキップ上限", self.commit_with_warning())
        self.dialog.skip_unlimited_var.set(True)
        self.dialog._sync_skip_limit_entry()
        self.assertTrue(self.dialog.skip_entry.instate(["disabled"]))
        self.assertTrue(self.dialog._commit_form())
        self.assertIsNone(self.applied[-1][0][2], "上限なし")

    def test_hotkey_mistakes_are_reported(self) -> None:
        self.dialog.stop_hotkey_var.set("Ctrl+Shift+I")
        self.assertIn("同じ", self.commit_with_warning())
        self.dialog.stop_hotkey_var.set("Shft+Q")
        self.assertIn("停止キー", self.commit_with_warning())
        self.dialog.stop_hotkey_var.set("")
        self.dialog.trigger_var.set("Ctrl+Shft+I")
        self.assertIn("Shft", self.commit_with_warning())

    def test_controller_rejection_keeps_the_dialog_open(self) -> None:
        self.dialog._on_apply = lambda *_a, **_k: "実行中は設定を変更できません。"
        with patch("src.gui.settings_dialog.messagebox.showwarning"):
            self.dialog._apply()
        self.assertTrue(self.dialog.winfo_exists())

    def test_import_replaces_the_shown_values(self) -> None:
        from dataclasses import replace

        self.imported = replace(self.form, command_interval_ms=250, scenario_name="別", max_skip_count=None)
        self.dialog._import_scenario()
        self.assertEqual(self.dialog.interval_var.get(), "250")
        self.assertEqual(self.dialog.scenario_name_var.get(), "別")
        self.assertTrue(self.dialog.skip_unlimited_var.get())
        self.imported = None
        self.dialog._import_scenario()
        self.assertEqual(self.dialog.scenario_name_var.get(), "別", "取り消したら変えない")

    def test_export_applies_first(self) -> None:
        self.dialog._export_scenario()
        self.assertEqual(self.exported, ["テスト"])
        self.assertEqual(len(self.applied), 1)

    def test_return_in_a_combobox_does_not_apply(self) -> None:
        from tkinter import ttk

        combo = ttk.Combobox(self.dialog)
        self.assertEqual(self.dialog._on_return(SimpleNamespace(widget=combo)), "break")
        self.assertEqual(self.applied, [])
        self.dialog._on_return(SimpleNamespace(widget=self.dialog))
        self.assertFalse(self.dialog.winfo_exists())


class TestImageCaptureOverlay(unittest.TestCase):
    def setUp(self) -> None:
        from PIL import Image

        from src.gui.image_capture_overlay import ImageCaptureOverlay

        self.root = tk.Tk()
        self.captured: list = []
        self.cancelled: list[bool] = []
        self.overlay = ImageCaptureOverlay(
            self.root, on_capture=self.captured.append, on_cancel=lambda: self.cancelled.append(True)
        )
        self.root.update()
        self.Image = Image

    def tearDown(self) -> None:
        self.root.destroy()

    @staticmethod
    def event(x: int, y: int) -> SimpleNamespace:
        return SimpleNamespace(x=x, y=y, x_root=x, y_root=y)

    def test_drag_selects_a_region_and_captures_it(self) -> None:
        image = self.Image.new("RGB", (40, 30))
        self.overlay._on_press(self.event(10, 10))
        self.overlay._on_drag(self.event(30, 25))
        with patch("src.gui.image_capture_overlay.capture_overlay_bbox", return_value=image) as capture:
            self.overlay._on_release(self.event(50, 40))
        self.assertEqual(capture.call_args.args[0], (10, 10, 50, 40))
        self.assertEqual(self.captured, [image])
        self.assertEqual(self.cancelled, [])

    def test_tiny_selection_cancels(self) -> None:
        self.overlay._on_press(self.event(10, 10))
        self.overlay._on_release(self.event(12, 12))
        self.assertEqual((self.captured, self.cancelled), ([], [True]))

    def test_tiny_capture_cancels(self) -> None:
        self.overlay._on_press(self.event(0, 0))
        with patch(
            "src.gui.image_capture_overlay.capture_overlay_bbox", return_value=self.Image.new("RGB", (2, 2))
        ):
            self.overlay._on_release(self.event(50, 50))
        self.assertEqual((self.captured, self.cancelled), ([], [True]))

    def test_escape_cancels(self) -> None:
        self.overlay._cancel()
        self.assertEqual(self.cancelled, [True])


class TestFlowGridView(_AppCase):
    def test_invalid_row_tooltip_and_jump(self) -> None:
        self.controller.set_command(0, "[NoSuchKey]")
        self.app._apply_refresh()
        self.pump()
        item = self.app.tree.get_children()[0]
        tip = self.app._grid_cell_tooltip(item, self.app.grid_editor.COMMAND_COL)
        self.assertTrue(tip)
        self.app._jump_to_first_invalid()
        self.pump()
        self.assertTrue(self.app.grid_editor.is_editing)
        self.app.grid_editor._commit_cell_edit(cancel=True)

    def test_long_values_get_a_tooltip_short_ones_do_not(self) -> None:
        self.controller.set_command(0, "[Tab]")
        self.controller.set_label(0, "あ" * 200)
        self.app._apply_refresh()
        self.pump()
        item = self.app.tree.get_children()[0]
        self.assertEqual(self.app._grid_cell_tooltip(item, "#2"), "あ" * 200)
        self.assertIsNone(self.app._grid_cell_tooltip(item, "#1"))
        self.assertIsNone(self.app._grid_cell_tooltip(item, "#99"))

    def test_wheel_and_scroll_handlers(self) -> None:
        self.assertIsNone(self.app._on_grid_shift_wheel(SimpleNamespace(state=0, delta=120)))
        self.assertEqual(self.app._on_hscroll_wheel(SimpleNamespace(state=0, delta=-120)), "break")
        self.app._on_tree_yscroll(0.0, 1.0)
        self.app._on_tree_xscroll(0.0, 1.0)

    def test_column_resize_saves_widths(self) -> None:
        with patch.object(self.app.tree, "identify_region", return_value="separator"):
            self.app._on_grid_column_resize(SimpleNamespace(x=1, y=1))
        widths = self.controller.state.flow_column_widths
        self.assertTrue(widths)
        with patch.object(self.app.tree, "identify_region", return_value="cell"), patch.object(
            self.controller, "set_flow_column_widths"
        ) as save:
            self.app._on_grid_column_resize(SimpleNamespace(x=1, y=1))
        save.assert_not_called()
