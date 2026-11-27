"""grid_editor のフォーカス管理テスト。"""

import tkinter as tk
from tkinter import ttk
import unittest

from src.gui.grid_editor import DataGridEditor


class TestDataGridEditorFocus(unittest.TestCase):
    """Treeview 再描画後のフォーカス item 同期。"""

    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.tree = ttk.Treeview(
            self.root,
            columns=("order", "label", "command", "sent", "flow"),
            show="headings",
        )
        self.tree.pack()
        self.editor = DataGridEditor(
            self.root,
            self.tree,
            is_blocked=lambda: False,
            on_command_commit=lambda _row, _value: None,
        )

    def tearDown(self) -> None:
        self.root.destroy()

    def test_update_focus_ring_after_tree_refresh(self) -> None:
        item = self.tree.insert("", tk.END, values=("1", "", "", "", ""))
        self.editor._set_focus(item, DataGridEditor.COMMAND_COL)
        self.assertEqual(self.editor._focus_item, item)

        self.tree.delete(item)
        new_item = self.tree.insert("", tk.END, values=("1", "", "", "", ""))
        self.editor.focus_row_index = 0

        self.assertFalse(self.editor._is_valid_tree_item(item))
        self.editor._update_focus_ring()
        self.assertEqual(self.editor._focus_item, new_item)

    def test_tree_bbox_ignores_missing_item(self) -> None:
        self.assertIsNone(self.editor._tree_bbox("I999", column="command"))

    def test_on_tree_scrolled_updates_ring_when_idle(self) -> None:
        item = self.tree.insert("", tk.END, values=("1", "", "", "", ""))
        self.editor._set_focus(item, DataGridEditor.COMMAND_COL)
        calls: list[bool] = []
        original = self.editor._update_focus_ring

        def _tracked() -> bool:
            calls.append(True)
            return original()

        self.editor._update_focus_ring = _tracked  # type: ignore[method-assign]
        self.editor.on_tree_scrolled()
        self.assertEqual(calls, [True])
        self.assertEqual(self.editor._focus_item, item)

    def test_on_tree_scrolled_repositions_edit_entry(self) -> None:
        item = self.tree.insert("", tk.END, values=("1", "a", "", "", ""))
        self.editor._edit_item = item
        self.editor._edit_column = DataGridEditor.LABEL_COL
        entry = ttk.Entry(self.tree)
        self.editor._edit_entry = entry
        self.editor.on_tree_scrolled()
        self.assertTrue(entry.winfo_manager() in ("", "place"))


if __name__ == "__main__":
    unittest.main()
