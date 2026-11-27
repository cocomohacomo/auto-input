"""SheetViewer の読取専用初期化テスト。"""

import tkinter as tk
import unittest

from src.domain.models import SheetGrid
from src.gui.sheet_viewer import (
    MENU_APPEND_CURRENT,
    MENU_INSERT_AFTER,
    MENU_INSERT_BEFORE,
    SheetViewer,
    _MULTI_SELECT_BINDINGS,
    _VIEW_BINDINGS,
    build_sheet_cell_token,
)


class TestBuildSheetCellToken(unittest.TestCase):
    """[Data:シート,A1] トークン生成。"""

    def test_normalizes_address(self) -> None:
        self.assertEqual(
            build_sheet_cell_token("請求書", "b3"),
            "[Data:請求書,B3]",
        )

    def test_numeric_sheet_keeps_cell_form(self) -> None:
        self.assertEqual(
            build_sheet_cell_token("04", "A2"),
            "[Data:04,A2]",
        )
        self.assertEqual(
            build_sheet_cell_token("08", "a2"),
            "[Data:08,A2]",
        )
        self.assertEqual(
            build_sheet_cell_token("1", "B3"),
            "[Data:1,B3]",
        )

    def test_named_and_spaced_sheets(self) -> None:
        self.assertEqual(
            build_sheet_cell_token("請求書", "A1"),
            "[Data:請求書,A1]",
        )
        self.assertEqual(
            build_sheet_cell_token("売上 04", "C3"),
            "[Data:売上 04,C3]",
        )
        self.assertEqual(
            build_sheet_cell_token("売上,東京", "B5"),
            "[Data:売上,東京,B5]",
        )

    def test_empty_inputs(self) -> None:
        self.assertEqual(build_sheet_cell_token("", "A1"), "")
        self.assertEqual(build_sheet_cell_token("sheet1", ""), "")
        self.assertEqual(build_sheet_cell_token("  ", "A1"), "")


class TestSheetViewer(unittest.TestCase):
    """tksheet ビューの初期化と番地表示。"""

    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.selected: list[str] = []
        self.inserted: list[tuple[str, bool]] = []
        self.appended: list[str] = []
        self.viewer = SheetViewer(
            self.root,
            on_select=self.selected.append,
            on_insert_flow=self._on_insert,
            on_append_flow=self._on_append,
        )

    def _on_insert(self, token: str, before: bool) -> None:
        self.inserted.append((token, before))

    def _on_append(self, token: str) -> None:
        self.appended.append(token)

    def tearDown(self) -> None:
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass
        self.root.destroy()

    def _sample_grid(self) -> SheetGrid:
        return SheetGrid(
            name="data",
            values=[["A1", "B1"], ["A2", "B2"]],
            row_count=2,
            column_count=2,
        )

    def test_init_does_not_raise(self) -> None:
        self.assertTrue(self.viewer.winfo_exists())

    def test_show_grid_and_clear(self) -> None:
        grid = self._sample_grid()
        self.viewer.show_grid(grid)
        self.assertEqual(self.viewer._grid_key.split(":")[0], "data")
        self.viewer.show_grid(
            SheetGrid(
                name="data",
                values=[["X1", "Y1"], ["X2", "Y2"]],
                row_count=2,
                column_count=2,
            )
        )
        self.assertIn("X1", self.viewer._grid_key)
        self.viewer.clear()
        self.assertEqual(self.viewer._grid_key, "")
        self.assertEqual(self.viewer._sheet_name, "")

    def test_selected_address_empty_when_none(self) -> None:
        self.assertEqual(self.viewer.selected_address(), "")

    def test_select_only_cell_replaces_prior(self) -> None:
        self.viewer.show_grid(self._sample_grid())
        self.viewer.select_only_cell(0, 0)
        self.viewer.select_only_cell(1, 1)
        self.assertEqual(self.viewer.selected_address(), "B2")
        cells = self.viewer.sheet.get_selected_cells()
        self.assertEqual(len(cells), 1)
        self.assertIn((1, 1), cells)

    def test_selected_data_token(self) -> None:
        self.viewer.show_grid(self._sample_grid())
        self.viewer.select_only_cell(0, 1)
        self.assertEqual(
            self.viewer.selected_data_token(),
            "[Data:data,B1]",
        )

    def test_selected_data_token_numeric_sheet(self) -> None:
        self.viewer.show_grid(
            SheetGrid(
                name="04",
                values=[["A1", "B1"], ["A2", "B2"]],
                row_count=2,
                column_count=2,
            )
        )
        self.viewer.select_only_cell(1, 0)
        self.assertEqual(
            self.viewer.selected_data_token(),
            "[Data:04,A2]",
        )
        self.viewer._request_insert(before=True)
        self.assertEqual(self.inserted, [("[Data:04,A2]", True)])

    def test_context_menu_labels(self) -> None:
        self.assertEqual(
            self.viewer.context_menu_labels(),
            (
                MENU_APPEND_CURRENT,
                MENU_INSERT_BEFORE,
                MENU_INSERT_AFTER,
            ),
        )

    def test_request_insert_before_and_after(self) -> None:
        self.viewer.show_grid(self._sample_grid())
        self.viewer.select_only_cell(1, 0)
        self.viewer._request_insert(before=True)
        self.viewer._request_insert(before=False)
        self.assertEqual(
            self.inserted,
            [
                ("[Data:data,A2]", True),
                ("[Data:data,A2]", False),
            ],
        )

    def test_request_append_current(self) -> None:
        self.viewer.show_grid(self._sample_grid())
        self.viewer.select_only_cell(0, 1)
        self.viewer._request_append()
        self.assertEqual(self.appended, ["[Data:data,B1]"])
        self.assertEqual(self.inserted, [])

    def test_menu_hidden_when_busy(self) -> None:
        self.viewer.show_grid(self._sample_grid())
        self.viewer.select_only_cell(0, 0)
        self.viewer.set_menu_enabled(False)
        self.assertFalse(self.viewer._can_show_insert_menu())

    def test_multi_select_bindings_disabled(self) -> None:
        for name in _MULTI_SELECT_BINDINGS:
            self.assertNotIn(name, _VIEW_BINDINGS)
        self.assertTrue(self.viewer.sheet.MT.single_selection_enabled)
        self.assertFalse(self.viewer.sheet.MT.toggle_selection_enabled)
        self.assertFalse(self.viewer.sheet.MT.drag_selection_enabled)
