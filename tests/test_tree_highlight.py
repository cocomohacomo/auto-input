"""実行中フロー行ハイライトのテスト。"""

import tkinter as tk
from tkinter import ttk
import unittest

from src.gui.grid_editor import DataGridEditor
from src.gui.tree_highlight import (
    PROCESSING_TAG,
    configure_processing_tag,
    processing_row_index,
    row_tags_for_index,
    yview_for_highlight_row,
)


class TestProcessingRowIndex(unittest.TestCase):
    """ハイライト対象行の算出。"""

    def test_none_when_idle(self) -> None:
        self.assertIsNone(
            processing_row_index(
                is_inputting=False,
                processing_flow_order=1,
            )
        )

    def test_none_when_order_zero(self) -> None:
        self.assertIsNone(
            processing_row_index(
                is_inputting=True,
                processing_flow_order=0,
            )
        )

    def test_zero_based_index(self) -> None:
        self.assertEqual(
            processing_row_index(
                is_inputting=True,
                processing_flow_order=3,
            ),
            2,
        )


class TestRowTagsForIndex(unittest.TestCase):
    """行タグの付与。"""

    def test_processing_row_gets_tag(self) -> None:
        self.assertEqual(row_tags_for_index(1, 1), (PROCESSING_TAG,))
        self.assertEqual(row_tags_for_index(0, 1), ())
        self.assertEqual(row_tags_for_index(0, None), ())


class TestYviewForHighlightRow(unittest.TestCase):
    """表示末端・画面外のハイライトでスクロール位置を決める。"""

    def test_none_when_all_visible(self) -> None:
        self.assertIsNone(yview_for_highlight_row(5, 8, 0.0, 1.0))

    def test_none_when_inside_view(self) -> None:
        self.assertIsNone(yview_for_highlight_row(3, 20, 0.0, 0.4))

    def test_scrolls_at_display_end(self) -> None:
        target = yview_for_highlight_row(7, 20, 0.0, 0.4)
        self.assertIsNotNone(target)
        self.assertAlmostEqual(target or 0.0, 0.05)

    def test_no_scroll_on_last_row_at_end(self) -> None:
        self.assertIsNone(yview_for_highlight_row(19, 20, 0.6, 1.0))

    def test_scrolls_when_below_view(self) -> None:
        target = yview_for_highlight_row(10, 20, 0.0, 0.4)
        self.assertAlmostEqual(target or 0.0, 0.15)

    def test_scrolls_when_above_view(self) -> None:
        target = yview_for_highlight_row(1, 20, 0.4, 0.8)
        self.assertAlmostEqual(target or 0.0, 0.05)


class TestProcessingTagOnTree(unittest.TestCase):
    """Treeview へのタグ適用。"""

    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.tree = ttk.Treeview(
            self.root,
            columns=("order", "label", "command", "sent", "flow"),
            show="headings",
        )
        configure_processing_tag(self.tree)

    def tearDown(self) -> None:
        self.root.destroy()

    def test_insert_applies_processing_tag(self) -> None:
        highlight = 1
        items = []
        for index in range(3):
            item = self.tree.insert(
                "",
                tk.END,
                values=(str(index + 1), "", "", "", ""),
                tags=row_tags_for_index(index, highlight),
            )
            items.append(item)
        self.assertEqual(self.tree.item(items[1], "tags"), (PROCESSING_TAG,))
        self.assertFalse(self.tree.item(items[0], "tags"))


class TestAfterRefreshProcessing(unittest.TestCase):
    """実行中はフォーカスリング更新を抑止する。"""

    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.tree = ttk.Treeview(
            self.root,
            columns=("order", "label", "command", "sent", "flow"),
            show="headings",
        )
        self.editor = DataGridEditor(
            self.root,
            self.tree,
            is_blocked=lambda: True,
            on_command_commit=lambda _row, _value: None,
        )

    def tearDown(self) -> None:
        self.root.destroy()

    def test_processing_skips_selection_override(self) -> None:
        first = self.tree.insert("", tk.END, values=("1", "", "", "", ""))
        second = self.tree.insert("", tk.END, values=("2", "", "", "", ""))
        self.editor.focus_row_index = 0
        self.tree.selection_set(first)
        self.editor.after_refresh(processing=True)
        self.assertEqual(self.tree.selection(), (first,))
        self.tree.selection_set(second)
        self.editor.after_refresh(processing=True)
        self.assertEqual(self.tree.selection(), (second,))


if __name__ == "__main__":
    unittest.main()
