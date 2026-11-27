"""Java Access Bridge ラッパーのテスト。"""

import unittest
from unittest.mock import patch

from src.infra import win_java_bridge


class TestWinJavaBridge(unittest.TestCase):
    """JAB 補助関数。"""

    def test_is_java_window_class(self) -> None:
        self.assertTrue(win_java_bridge.is_java_window_class("SunAwtFrame"))
        self.assertTrue(win_java_bridge.is_java_window_class("SunAwtCanvas"))
        self.assertFalse(win_java_bridge.is_java_window_class("Notepad"))
        self.assertFalse(win_java_bridge.is_java_window_class(""))

    @patch("src.infra.win_java_bridge._context_from_hwnd", return_value=None)
    @patch("src.infra.win_java_bridge.is_java_window", return_value=True)
    def test_collect_snapshot_empty_without_context(
        self,
        _is_java,
        _context,
    ) -> None:
        snapshot = win_java_bridge.collect_java_accessible_snapshot(100)
        self.assertEqual(snapshot.descriptions, ())
        self.assertEqual(snapshot.display_texts, ())

    @patch("src.infra.win_java_bridge.is_java_window", return_value=False)
    def test_collect_snapshot_skips_non_java(self, _is_java) -> None:
        snapshot = win_java_bridge.collect_java_accessible_snapshot(100)
        self.assertEqual(snapshot.all_texts, ())


if __name__ == "__main__":
    unittest.main()
