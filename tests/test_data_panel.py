"""DataPanel のシート/テーブル切替テスト。"""

import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.domain.models import DATA_VIEW_SHEET, DATA_VIEW_TABLE, SheetGrid
from src.gui.data_panel import (
    DATA_FILE_TYPES,
    DataPanel,
    build_table_column_token,
)
from src.gui.sheet_viewer import (
    MENU_APPEND_CURRENT,
    MENU_INSERT_AFTER,
    MENU_INSERT_BEFORE,
)


class TestBuildTableColumnToken(unittest.TestCase):
    """[Table:N] トークン生成。"""

    def test_valid_ids(self) -> None:
        self.assertEqual(build_table_column_token(1), "[Table:1]")
        self.assertEqual(build_table_column_token("12"), "[Table:12]")
        self.assertEqual(build_table_column_token(" 3 "), "[Table:3]")

    def test_invalid_ids(self) -> None:
        self.assertEqual(build_table_column_token(0), "")
        self.assertEqual(build_table_column_token(-1), "")
        self.assertEqual(build_table_column_token(""), "")
        self.assertEqual(build_table_column_token("x"), "")


class TestDataPanelSheetView(unittest.TestCase):
    """シート表示時に Treeview スクロールを隠す。"""

    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.mode = DATA_VIEW_TABLE
        self.inserted: list[tuple[str, bool]] = []
        self.appended: list[str] = []
        self.preview_rows: list[tuple[int, str, str]] = [
            (1, "氏名", "山田"),
            (2, "住所", "東京"),
        ]
        self.grid = SheetGrid(
            name="data",
            values=[["A1", "B1"], ["A2", "B2"]],
            row_count=2,
            column_count=2,
        )

    def tearDown(self) -> None:
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass
        self.root.destroy()

    def _make_panel(self) -> DataPanel:
        panel = DataPanel(
            self.root,
            data_folder="",
            on_load=lambda _path: None,
            on_clear=lambda: None,
            on_prev=lambda: None,
            on_next=lambda: None,
            on_first=lambda: None,
            on_last=lambda: None,
            table_preview=lambda: list(self.preview_rows),
            row_label_text=lambda: "行: -",
            excel_path=lambda: "",
            is_blocked=lambda: False,
            can_navigate_rows=lambda: False,
            view_mode=lambda: self.mode,
            set_view_mode=lambda value: setattr(self, "mode", value),
            sheet_names=lambda: ["data"],
            current_sheet=lambda: "data",
            set_current_sheet=lambda _name: None,
            sheet_grid=lambda: self.grid,
            on_insert_data_cell=self._on_insert,
            on_append_data_cell=self._on_append,
        )
        panel.grid(row=0, column=0, sticky=tk.NSEW)
        return panel

    def _on_insert(self, token: str, before: bool) -> None:
        self.inserted.append((token, before))

    def _on_append(self, token: str) -> None:
        self.appended.append(token)

    def test_refresh_skips_rebuild_when_preview_is_unchanged(self) -> None:
        panel = self._make_panel()
        panel.refresh(busy=False)
        self.root.update_idletasks()
        first = panel.tree.get_children()
        panel.refresh(busy=True)
        self.root.update_idletasks()
        self.assertEqual(panel.tree.get_children(), first)
        self.assertEqual(str(panel.file_btn.cget("state")), "disabled")

    def test_refresh_rebuilds_when_preview_changes(self) -> None:
        panel = self._make_panel()
        panel.refresh(busy=False)
        self.preview_rows = [(1, "氏名", "佐藤"), (2, "住所", "大阪")]
        panel.refresh(busy=False)
        self.root.update_idletasks()
        values = panel.tree.item(panel.tree.get_children()[0], "values")
        self.assertEqual(values[2], "佐藤")

    def test_sheet_view_hides_tree_scrollbars(self) -> None:
        panel = self._make_panel()
        self.mode = DATA_VIEW_SHEET
        panel.refresh(busy=False)
        self.root.update_idletasks()
        self.assertEqual(panel.tree.winfo_manager(), "")
        self.assertEqual(panel._vscroll.winfo_manager(), "")
        self.assertEqual(panel._hscroll.winfo_manager(), "")
        self.assertEqual(panel.sheet_viewer.winfo_manager(), "grid")
        self.assertTrue(panel._sheet_visible)

    def test_table_view_shows_tree_vscroll(self) -> None:
        panel = self._make_panel()
        self.mode = DATA_VIEW_TABLE
        panel.refresh(busy=False)
        self.root.update_idletasks()
        self.assertEqual(panel.tree.winfo_manager(), "grid")
        self.assertEqual(panel._vscroll.winfo_manager(), "grid")
        self.assertEqual(panel.sheet_viewer.winfo_manager(), "")
        self.assertFalse(panel._sheet_visible)

    def test_sheet_insert_forwards_token(self) -> None:
        panel = self._make_panel()
        panel._on_sheet_insert("[Data:data,A1]", True)
        self.assertEqual(self.inserted, [("[Data:data,A1]", True)])

    def test_sheet_append_forwards_token(self) -> None:
        panel = self._make_panel()
        panel._on_sheet_append("[Data:data,B2]")
        self.assertEqual(self.appended, ["[Data:data,B2]"])

    def test_table_context_menu_labels(self) -> None:
        panel = self._make_panel()
        self.assertEqual(
            panel.table_context_menu_labels(),
            (
                MENU_APPEND_CURRENT,
                MENU_INSERT_BEFORE,
                MENU_INSERT_AFTER,
            ),
        )

    def test_table_selected_token(self) -> None:
        panel = self._make_panel()
        panel.refresh(busy=False)
        children = panel.tree.get_children()
        self.assertEqual(panel.selected_table_token(), "")
        panel.tree.selection_set(children[1])
        self.assertEqual(panel.selected_table_token(), "[Table:2]")

    def test_table_append_forwards_token(self) -> None:
        panel = self._make_panel()
        panel.refresh(busy=False)
        panel.tree.selection_set(panel.tree.get_children()[0])
        panel._request_table_append()
        self.assertEqual(self.appended, ["[Table:1]"])
        self.assertEqual(self.inserted, [])

    def test_table_insert_before_and_after(self) -> None:
        panel = self._make_panel()
        panel.refresh(busy=False)
        panel.tree.selection_set(panel.tree.get_children()[1])
        panel._request_table_insert(before=True)
        panel._request_table_insert(before=False)
        self.assertEqual(
            self.inserted,
            [("[Table:2]", True), ("[Table:2]", False)],
        )

    def test_table_menu_hidden_when_busy(self) -> None:
        panel = self._make_panel()
        panel.refresh(busy=True)
        panel.tree.selection_set(panel.tree.get_children()[0])
        self.assertFalse(panel._can_show_table_menu())
        panel._request_table_append()
        self.assertEqual(self.appended, [])

    def test_table_right_click_selects_row(self) -> None:
        panel = self._make_panel()
        panel.refresh(busy=False)
        item = panel.tree.get_children()[1]
        event = SimpleNamespace(x=10, y=20, x_root=1, y_root=1)
        with (
            patch.object(
                panel.tree,
                "identify_region",
                return_value="cell",
            ),
            patch.object(
                panel.tree,
                "identify_row",
                return_value=item,
            ),
            patch.object(panel._table_menu, "tk_popup") as popup,
            patch.object(panel._table_menu, "grab_release"),
        ):
            panel._on_table_right_click(event)
        self.assertEqual(panel.tree.selection(), (item,))
        self.assertEqual(panel.selected_table_token(), "[Table:2]")
        popup.assert_called_once()

    def test_table_right_click_ignores_heading(self) -> None:
        panel = self._make_panel()
        panel.refresh(busy=False)
        event = SimpleNamespace(x=10, y=2, x_root=1, y_root=1)
        with (
            patch.object(
                panel.tree,
                "identify_region",
                return_value="heading",
            ),
            patch.object(panel._table_menu, "tk_popup") as popup,
        ):
            panel._on_table_right_click(event)
        popup.assert_not_called()
        self.assertEqual(self.appended, [])

    def test_row_nav_packs_with_sheet_combo(self) -> None:
        panel = self._make_panel()
        self.assertIs(panel.row_label.master, panel.sheet_combo.master)
        self.assertIs(panel.first_btn.master, panel.sheet_combo.master)
        # 行の移動は 2 段目にまとめ、ファイル操作の段とは分ける（窓が狭くても見える）。
        self.assertIsNot(panel.first_btn.master, panel.file_btn.master)
        slaves = panel.sheet_combo.master.pack_slaves()
        self.assertLess(slaves.index(panel.last_btn), slaves.index(panel.row_label))
        self.assertLess(slaves.index(panel.row_label), slaves.index(panel.sheet_combo))

    def test_file_dialog_accepts_xls(self) -> None:
        patterns = " ".join(pattern for _label, pattern in DATA_FILE_TYPES)
        self.assertIn("*.xls", patterns)
        self.assertIn("*.xlsx", patterns)
        self.assertIn("*.csv", patterns)
