"""コマンド入力欄（候補ポップアップ）とコマンドパレットの画面テスト。"""

from __future__ import annotations

import sys
import tkinter as tk
import unittest
from types import SimpleNamespace


class _GuiCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.geometry("800x500+0+0")
        self.commits: list[bool] = []
        from src.gui.nav_autocomplete import NavCommandAutocomplete

        self.editor = NavCommandAutocomplete(
            self.root,
            on_commit=lambda *_a, cancel=False: self.commits.append(cancel),
        )
        self.editor.place(x=10, y=10, width=400)
        self.pump()

    def tearDown(self) -> None:
        self.editor.destroy()
        self.root.destroy()

    def pump(self) -> None:
        for _ in range(5):
            self.root.update()

    def type_text(self, text: str) -> None:
        self.editor.entry.insert(tk.INSERT, text)
        self.pump()


class TestAutocomplete(_GuiCase):
    def test_bracket_opens_popup_and_return_accepts(self) -> None:
        self.type_text("[Sp")
        popup = self.editor._popup
        self.assertTrue(popup.visible())
        self.assertEqual([item.token for item in popup.items], ["[Space]"])
        self.editor._on_return(SimpleNamespace())
        self.pump()
        self.assertEqual(self.editor.get(), "[Space]")
        self.assertFalse(popup.visible())
        self.assertEqual(self.commits, [])

    def test_down_moves_selection_and_tab_accepts(self) -> None:
        self.type_text("[Ta")
        self.editor._on_down(SimpleNamespace())
        selected = self.editor._popup.items[self.editor._popup.selected()].token
        self.editor._on_tab(SimpleNamespace())
        self.pump()
        self.assertEqual(self.editor.get(), selected)

    def test_accept_replaces_command_at_cursor_only(self) -> None:
        self.editor.entry.insert(0, "[Tab],[En,[Space]")
        self.editor.entry.icursor(len("[Tab],[En"))
        self.editor._open_suggestions()
        self.editor._on_return(SimpleNamespace())
        self.pump()
        self.assertEqual(self.editor.get(), "[Tab],[Enter],[Space]")
        self.assertEqual(int(self.editor.entry.index(tk.INSERT)), len("[Tab],[Enter]"))

    def test_escape_closes_popup_first_then_cancels(self) -> None:
        self.type_text("[Ta")
        self.editor._on_escape(SimpleNamespace())
        self.assertFalse(self.editor._popup.visible())
        self.assertEqual(self.commits, [])
        self.editor._on_escape(SimpleNamespace())
        self.assertEqual(self.commits, [True])

    def test_return_without_popup_commits(self) -> None:
        self.type_text("t")
        self.assertFalse(self.editor._popup.visible())
        self.editor._on_return(SimpleNamespace())
        self.assertEqual(self.commits, [False])

    def test_status_shows_hint_while_typing_and_error_otherwise(self) -> None:
        from src.gui.nav_autocomplete import COLOR_ERROR, status_line

        self.assertNotEqual(status_line("[Ta")[1], COLOR_ERROR)
        self.assertEqual(status_line("[Tab],[Zzz]")[1], COLOR_ERROR)
        self.assertIn("Ctrl+C", status_line("^c")[0])

    def test_status_prefers_selected_tip_while_editing(self) -> None:
        from src.gui.nav_autocomplete import status_line

        message, _color = status_line(
            "^c",
            selected_tip="Ctrl+C を送信",
        )
        self.assertEqual(message, "Ctrl+C を送信")
        # 再編集中も文脈 Tip を正規化より優先する。
        tip, _ = status_line("[CurrentSheet]")
        self.assertIn("貼り付け", tip)

    def test_fit_one_line(self) -> None:
        import tkinter.font as tkfont

        from src.gui.nav_autocomplete import fit_one_line

        font = tkfont.nametofont("TkDefaultFont")
        text = "とても長い説明 " * 20
        fitted = fit_one_line(text, font, 200)
        self.assertTrue(fitted.endswith("…"))
        self.assertLessEqual(font.measure(fitted), 200)
        self.assertEqual(fit_one_line("短い", font, 200), "短い")

    def test_topmost_popup_does_not_freeze_event_loop(self) -> None:
        """最前面ONで候補を出すと Configure 連鎖で固まる回帰を防ぐ。"""
        import time

        self.root.attributes("-topmost", True)
        self.type_text("[")
        self.assertTrue(self.editor._popup.visible())
        t0 = time.perf_counter()
        updates = 0
        while time.perf_counter() - t0 < 0.4:
            self.root.update()
            updates += 1
        self.assertGreater(updates, 10)
        self.assertTrue(self.editor._popup.visible())

    # 最前面はウィンドウマネージャが受け持つ。Xvfb などマネージャの無い画面では確かめられない。
    @unittest.skipUnless(sys.platform == "win32", "最前面の扱いは Windows で確かめる")
    def test_bracket_popup_stays_above_topmost_parent(self) -> None:
        """[ 入力の候補が、最前面の親窓の裏に回ったままにならない。"""
        self.root.attributes("-topmost", True)
        self.type_text("[")
        popup = self.editor._popup
        self.assertTrue(popup.visible())
        self.assertGreater(popup.window.winfo_height(), 20)
        # 親を前面にしても、再表示経路では lift され候補が再び手前に来る。
        self.root.lift()
        self.pump()
        popup.show(popup.items, self.editor)
        self.pump()
        self.assertTrue(popup.visible())
        self.assertEqual(bool(popup.window.attributes("-topmost")), True)


class TestPalette(_GuiCase):
    def open_palette(self):
        self.editor.open_palette()
        self.pump()
        return self.editor._active_palette

    def test_insert_at_cursor_and_keep_open(self) -> None:
        self.editor.entry.insert(0, "[Tab],[Space]")
        self.editor.entry.icursor(2)
        palette = self.open_palette()
        palette._insert("[Enter]")
        palette._insert("[Esc]")
        self.assertEqual(self.editor.get(), "[Tab],[Enter],[Esc],[Space]")
        self.assertTrue(palette.winfo_exists())
        palette.destroy()

    def test_search_filters_and_return_inserts_first(self) -> None:
        palette = self.open_palette()
        palette._query.set("stop")
        self.pump()
        rows = palette._command_rows()
        self.assertEqual([palette._tree.item(row, "text") for row in rows], ["[Stop]"])
        palette._insert_first_match()
        self.assertEqual(self.editor.get(), "[Stop]")
        palette.destroy()

    def test_key_with_modifiers(self) -> None:
        palette = self.open_palette()
        palette._modifier_vars["ctrl"].set(True)
        palette._modifier_vars["shift"].set(True)
        palette._insert_key("s")
        self.assertEqual(self.editor.get(), "[Ctrl+Shift+S]")
        palette.destroy()

    def test_key_buttons_do_not_overlap_or_overflow(self) -> None:
        palette = self.open_palette()
        palette._notebook.select(1)
        for _ in range(8):
            self.pump()
        flows = palette._key_flows
        self.assertEqual(len(flows), 4)
        for flow in flows:
            self.assertGreater(
                flow.winfo_height(),
                1,
                "FlowFrame の高さが 0 のまま（キーが見切れます）",
            )
            width = flow.winfo_width()
            boxes = [
                (
                    b.winfo_x(),
                    b.winfo_y(),
                    b.winfo_x() + b.winfo_width(),
                    b.winfo_y() + b.winfo_height(),
                )
                for b in flow.winfo_children()
            ]
            for _left, _top, right, bottom in boxes:
                self.assertLessEqual(right, width)
                self.assertLessEqual(bottom, flow.winfo_height())
            for i, a in enumerate(boxes):
                for b in boxes[i + 1 :]:
                    overlap = (
                        a[0] < b[2]
                        and b[0] < a[2]
                        and a[1] < b[3]
                        and b[1] < a[3]
                    )
                    self.assertFalse(overlap)
        palette.destroy()

    def test_key_tab_keyboard_inserts_chord(self) -> None:
        palette = self.open_palette()
        palette._notebook.select(1)
        self.pump()
        palette._modifier_vars["ctrl"].set(True)
        palette.focus_force()
        self.pump()
        palette.event_generate("<KeyPress-c>", when="now")
        self.pump()
        self.assertEqual(self.editor.get(), "[Ctrl+C]")
        palette.destroy()

    def test_escape_closes(self) -> None:
        palette = self.open_palette()
        self.assertTrue(palette.bind("<Escape>"))
        palette.destroy()


if __name__ == "__main__":
    unittest.main()


class TestMainWindowLayout(unittest.TestCase):
    """最小の窓でも、操作が窓の外にはみ出さず、誤りのある行が分かる。"""

    def test_controls_fit_and_invalid_rows_marked(self) -> None:
        import pathlib
        import tempfile
        from unittest.mock import patch

        from src.gui.tree_highlight import INVALID_TAG

        root = tk.Tk()
        try:
            with patch(
                "src.infra.setting_store.config_path",
                return_value=pathlib.Path(tempfile.mkdtemp()) / "config.json",
            ):
                from src.gui.app import AutoInputApp

                app = AutoInputApp(root)
                root.geometry("%dx%d" % AutoInputApp.MIN_WINDOW_SIZE)
                app.controller.set_command(0, "[Tab],[Zzz]")
                for _ in range(30):
                    root.update()
                width = root.winfo_width()
                buttons = [
                    app.move_up_btn, app.settings_btn, app.topmost_btn,
                    app.data_panel.last_btn, app.data_panel.file_btn, app.data_panel.row_label,
                ]
                for widget in buttons:
                    right = widget.winfo_rootx() - root.winfo_rootx() + widget.winfo_width()
                    self.assertLessEqual(right, width, str(widget))
                first = app.tree.get_children()[0]
                self.assertIn(INVALID_TAG, app.tree.item(first, "tags"))
                self.assertIn("フロー1", app.status_bar.text())
                columns = sum(int(app.tree.column(c, "width")) for c in app.tree["columns"])
                self.assertLessEqual(columns, app.tree.winfo_width())
                app.controller.shutdown(skip_save=True)
        finally:
            root.destroy()


class TestFlowControlPanel(unittest.TestCase):
    """フロー制御の詳細欄（ダイアログの代わり）。"""

    def setUp(self) -> None:
        from src.gui.flow_control_panel import FlowControlPanel

        self.root = tk.Tk()
        self.changes: list = []
        self.panel = FlowControlPanel(self.root, on_change=lambda row, c: self.changes.append((row, c)))
        self.panel.pack(fill=tk.X)
        self.root.update()

    def tearDown(self) -> None:
        self.root.destroy()

    def test_load_does_not_report_change_and_hides_details_when_disabled(self) -> None:
        from src.domain.flow_control import FlowControl

        self.panel.load(1, FlowControl(), flow_count=3)
        self.root.update()
        self.assertEqual(self.changes, [])
        self.assertFalse(self.panel._detail.winfo_ismapped())
        self.assertIn("フロー2", self.panel.cget("text"))

    def test_enable_and_edit_apply_immediately(self) -> None:
        from src.domain.flow_control import ON_MATCH_SKIP_TO, FlowControl

        self.panel.load(0, FlowControl(), flow_count=3)
        self.panel.enabled_var.set(True)
        self.panel._on_enabled()
        self.root.update()
        self.assertTrue(self.panel._detail.winfo_ismapped())
        self.assertTrue(self.changes[-1][1].enabled)
        self.panel.value_var.set("NG")
        self.panel._apply_value_now()
        self.panel.action_var.set(ON_MATCH_SKIP_TO)
        self.panel.target_var.set("3")
        self.panel._apply()
        row, control = self.changes[-1]
        self.assertEqual((row, control.value, control.on_match, control.target_flow), (0, "NG", ON_MATCH_SKIP_TO, 3))

    def test_pending_value_is_flushed_to_previous_flow_on_switch(self) -> None:
        from src.domain.flow_control import FlowControl

        self.panel.load(0, FlowControl(enabled=True), flow_count=3)
        self.panel.value_var.set("abc")
        self.panel.load(2, FlowControl(), flow_count=3)
        self.assertEqual((self.changes[-1][0], self.changes[-1][1].value), (0, "abc"))

    def test_marker_command_locks_radios_and_enabled(self) -> None:
        from src.domain.flow_control import FlowControl

        self.panel.load(
            0,
            FlowControl(enabled=True),
            flow_count=3,
            command="[LoopRows]",
        )
        self.root.update()
        self.assertTrue(self.panel.marker_locked)
        self.assertFalse(self.panel.enabled_var.get())
        self.assertTrue(self.panel.abort_radio.instate(["disabled"]))
        self.assertTrue(self.panel.skip_radio.instate(["disabled"]))
        self.assertTrue(self.panel.next_row_radio.instate(["disabled"]))
        before = len(self.changes)
        self.panel.enabled_var.set(True)
        self.panel._apply()
        self.assertEqual(len(self.changes), before)


class TestV27Gui(unittest.TestCase):
    """メニュー・設定画面・フロー制御欄の v2.7 追加分。"""

    def setUp(self) -> None:
        import pathlib
        import tempfile
        from unittest.mock import patch

        self.root = tk.Tk()
        self._patch = patch(
            "src.infra.setting_store.config_path",
            return_value=pathlib.Path(tempfile.mkdtemp()) / "config.json",
        )
        self._patch.start()
        from src.infra import setting_store

        setting_store.reset_cache()
        from src.gui.app import AutoInputApp

        self.app = AutoInputApp(self.root)
        for _ in range(10):
            self.root.update()

    def tearDown(self) -> None:
        self.app.controller.shutdown(skip_save=True)
        self.root.destroy()
        self._patch.stop()

    def pump(self) -> None:
        for _ in range(5):
            self.root.update()

    def test_menu_follows_state(self) -> None:
        app = self.app
        menus = app._menus
        self.assertEqual(
            [app._menubar.entrycget(i, "label") for i in range(1, 6)],
            ["ファイル", "編集", "実行", "ツール", "ヘルプ"],
        )
        app.controller.set_run_options(batch_mode=True, dry_run=True)
        self.pump()
        self.assertTrue(app.batch_var.get())
        self.assertTrue(app.dry_run_var.get())
        run = menus["run"].menu
        self.assertEqual(str(run.entrycget(menus["run"].index["stop"], "state")), "disabled")
        self.assertIn("Ctrl+Alt+F12", run.entrycget(menus["run"].index["stop"], "label"))
        app.controller.state.is_inputting = True
        app._sync_menu()
        app._sync_toolbar()
        self.assertEqual(str(run.entrycget(menus["run"].index["batch"], "state")), "disabled")
        self.assertEqual(str(run.entrycget(menus["run"].index["pause"], "state")), "normal")
        self.assertEqual(str(app.pause_btn.cget("state")), "normal")
        self.assertEqual(str(app.settings_btn.cget("state")), "disabled")
        app.controller.state.is_inputting = False
        app._sync_toolbar()
        self.assertEqual(str(app.pause_btn.cget("state")), "disabled")

    def test_settings_and_tools_reachable_from_menu(self) -> None:
        menus = self.app._menus
        self.assertIn("settings", menus["tools"].index)
        self.assertIn("images", menus["edit"].index)
        self.assertIn("record", menus["edit"].index)

    def test_toolbar_groups_in_workflow_order(self) -> None:
        app = self.app
        groups = app.toolbar.winfo_children()
        titles = [group.winfo_children()[0].cget("text") for group in groups]
        self.assertEqual(titles, ["作る", "実行", "環境"])
        self.assertIs(app.record_btn.master, groups[0])
        self.assertIs(app.batch_check.master, groups[1])
        self.assertIs(app.settings_btn.master, groups[2])

    def test_record_toggle_label_and_menu(self) -> None:
        app = self.app
        app.controller.state.is_recording = True
        app._sync_toolbar()
        app._sync_menu()
        self.assertEqual(app.record_btn.cget("text"), "■ 記録終了")
        self.assertEqual(app._menus["edit"].menu.entrycget(app._menus["edit"].index["record"], "label"), "記録を終える")
        self.assertEqual(str(app.stop_btn.cget("state")), "normal")
        self.assertEqual(str(app.add_flow_btn.cget("state")), "disabled")
        app.controller.state.is_recording = False
        app._sync_toolbar()
        self.assertEqual(app.record_btn.cget("text"), "● 記録")

    def test_toolbar_wraps_without_overflow_at_min_width(self) -> None:
        from src.gui.app import AutoInputApp

        self.root.geometry("%dx%d" % AutoInputApp.MIN_WINDOW_SIZE)
        for _ in range(4):
            self.pump()
        bar = self.app.toolbar
        for group in bar.winfo_children():
            self.assertLessEqual(group.winfo_x() + group.winfo_width(), bar.winfo_width())
        panel = self.app.data_panel
        radios = [w for g in panel.file_btn.master.master.winfo_children() for w in g.winfo_children()]
        for widget in radios:
            right = widget.winfo_rootx() - self.root.winfo_rootx() + widget.winfo_width()
            self.assertLessEqual(right, self.root.winfo_width())

    def test_recent_menu(self) -> None:
        app = self.app
        app._fill_recent_menu()
        self.assertEqual(str(app._recent_menu.entrycget(0, "state")), "disabled")
        app.controller.remember_scenario("C:/a.json")
        app._fill_recent_menu()
        self.assertEqual(app._recent_menu.entrycget(0, "label"), "C:/a.json")

    def test_settings_dialog_applies_options(self) -> None:
        import src.gui.settings_dialog as sd

        self.app._open_settings()
        self.pump()
        dialog = [w for w in self.root.winfo_children() if isinstance(w, sd.SettingsDialog)][0]
        self.assertEqual(dialog.stop_hotkey_var.get(), "Ctrl+Alt+F12")
        dialog.stop_hotkey_var.set("ctrl+alt+f10")
        dialog.ime_off_var.set(True)
        dialog.error_screenshot_var.set(False)
        dialog._apply()
        self.pump()
        state = self.app.controller.state
        self.assertEqual((state.stop_hotkey, state.ime_off_on_start, state.error_screenshot), ("Ctrl+Alt+F10", True, False))

    def test_settings_dialog_rejects_duplicate_hotkey(self) -> None:
        from unittest.mock import patch

        import src.gui.settings_dialog as sd

        self.app._open_settings()
        self.pump()
        dialog = [w for w in self.root.winfo_children() if isinstance(w, sd.SettingsDialog)][0]
        dialog.pause_hotkey_var.set(dialog.trigger_var.get())
        with patch("src.gui.settings_dialog.messagebox.showwarning") as warn:
            self.assertFalse(dialog._commit_form())
        warn.assert_called_once()
        self.assertEqual(dialog._notebook.index("current"), 0)
        dialog.destroy()

    def test_flow_panel_data_column(self) -> None:
        from src.domain.flow_control import ON_MATCH_NEXT_ROW, SOURCE_DATA_COLUMN, FlowControl

        panel = self.app.flow_panel
        panel.load(0, FlowControl(enabled=True, source=SOURCE_DATA_COLUMN, operator="empty", data_column=3, on_match=ON_MATCH_NEXT_ROW), flow_count=1)
        self.pump()
        self.assertTrue(panel.column_spin.winfo_ismapped())
        self.assertTrue(panel.operator_box.winfo_ismapped())
        self.assertGreater(panel.operator_box.winfo_width(), 20)
        self.assertEqual(panel.current_control().data_column, 3)
        panel.load(0, FlowControl(enabled=True), flow_count=1)
        self.pump()
        self.assertFalse(panel.column_spin.winfo_ismapped())
