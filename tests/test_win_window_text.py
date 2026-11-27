"""ウィンドウ内テキスト収集のテスト。"""

import unittest
from unittest.mock import patch

from src.infra import win_window
from src.infra.win_accessible import AccessibleTextSnapshot, collect_accessible_texts


class TestWinWindowText(unittest.TestCase):
    """表示テキスト収集。"""

    @patch("src.infra.win_window._get_treeview_texts", return_value=[])
    @patch("src.infra.win_window._get_listview_texts", return_value=[])
    @patch("src.infra.win_window._get_combobox_texts", return_value=[])
    @patch("src.infra.win_window._get_listbox_texts", return_value=[])
    @patch("src.infra.win_window._get_message_text", return_value="入力値")
    @patch("src.infra.win_window._get_window_text", return_value="")
    @patch("src.infra.win_window._get_class_name", return_value="Edit")
    def test_edit_uses_message_text(
        self,
        _class_name,
        _window_text,
        _message_text,
        _combo,
        _listbox,
        _listview,
        _tree,
    ) -> None:
        texts = win_window._get_element_display_texts(10)
        self.assertIn("入力値", texts)

    @patch("src.infra.win_java_bridge.is_java_window", return_value=False)
    @patch("src.infra.win_accessible.collect_accessible_snapshot")
    @patch("src.infra.win_window._collect_all_descendant_hwnds", return_value=[20])
    @patch(
        "src.infra.win_window._get_element_display_texts",
        side_effect=[["親タイトル"], ["子ボタン"]],
    )
    @patch("src.infra.win_window._get_window_text", return_value="親タイトル")
    def test_collect_snapshot_includes_all_display_texts(
        self,
        _title,
        _element_texts,
        _children,
        mock_acc,
        _java,
    ) -> None:
        mock_acc.side_effect = [
            AccessibleTextSnapshot(
                descriptions=("子Description",),
                display_texts=("子Name", "子Value"),
            ),
            AccessibleTextSnapshot(
                descriptions=("親Description",),
                display_texts=("親Label",),
            ),
        ]
        snapshot = win_window.collect_window_text_snapshot(10)
        self.assertIn("子ボタン", snapshot.all_display_texts)
        self.assertIn("子Name", snapshot.all_display_texts)
        self.assertIn("子Value", snapshot.all_display_texts)
        self.assertIn("親Description", snapshot.descriptions)
        self.assertIn("子description", snapshot.search_blob)

    def test_filter_snapshots_uses_display_text(self) -> None:
        snapshot = win_window.WindowTextSnapshot(
            1,
            "業務",
            descriptions=("登録画面",),
            display_texts=("保存", "キャンセル"),
        )
        matched = win_window.filter_snapshots_by_content(
            [snapshot],
            ["キャンセル"],
        )
        self.assertEqual(len(matched), 1)

    @patch("src.infra.win_accessible.collect_accessible_snapshot")
    def test_collect_accessible_texts_compat(self, mock_snapshot) -> None:
        mock_snapshot.return_value = AccessibleTextSnapshot(
            descriptions=("Desc",),
            display_texts=("Name", "Value"),
        )
        texts = collect_accessible_texts(1)
        self.assertIn("Desc", texts)
        self.assertIn("Name", texts)


if __name__ == "__main__":
    unittest.main()
