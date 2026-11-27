"""win_window 検索のテスト。"""

import unittest
from unittest.mock import patch

from src.domain.models import WindowMatch, WindowTarget
from src.infra import win_window
from src.infra.win_window import WindowTextSnapshot


class TestWinWindowSearch(unittest.TestCase):
    """ウィンドウ検索。"""

    @patch("src.infra.win_window._make_target")
    @patch("src.infra.win_window.filter_snapshots_by_content")
    @patch("src.infra.win_window.collect_window_text_snapshot")
    @patch("src.infra.win_window.find_windows_by_title")
    def test_search_windows_uses_staged_flow(
        self,
        mock_find,
        mock_collect,
        mock_filter,
        mock_make_target,
    ) -> None:
        mock_find.return_value = [100, 200]
        snapshot_a = WindowTextSnapshot(100, "A", ("保存",))
        snapshot_b = WindowTextSnapshot(200, "B", ("削除",))
        mock_collect.side_effect = [snapshot_a, snapshot_b]
        mock_filter.return_value = [snapshot_a]
        mock_make_target.return_value = WindowTarget(100, "A")

        result = win_window.search_windows("業務", ["保存"], self_hwnd=999)

        mock_find.assert_called_once_with("業務", self_hwnd=999)
        self.assertEqual(mock_collect.call_count, 2)
        mock_filter.assert_called_once_with(
            [snapshot_a, snapshot_b],
            ["保存"],
        )
        self.assertEqual(len(result), 1)
        mock_make_target.assert_called_once_with(100)

    @patch("src.infra.win_window.user32.IsWindow", return_value=True)
    @patch("src.infra.win_window.user32.EnumWindows")
    @patch("src.infra.win_window._get_window_text")
    def test_find_windows_by_title_only_top_level(
        self,
        mock_text,
        mock_enum,
        _is_window,
    ) -> None:
        mock_text.side_effect = lambda hwnd: {
            100: "Notepad A",
            200: "Notepad B",
            999: "Auto-Input",
        }.get(hwnd, "")

        def enum_top(callback, _lparam):
            for hwnd in (100, 200, 999):
                callback(hwnd, 0)
            return True

        mock_enum.side_effect = enum_top

        result = win_window.find_windows_by_title("Notepad", self_hwnd=999)

        self.assertEqual(result, [100, 200])

    def test_filter_snapshots_by_content_and(self) -> None:
        snapshots = [
            WindowTextSnapshot(1, "A", ("保存", "確認")),
            WindowTextSnapshot(2, "B", ("保存",)),
        ]
        matched = win_window.filter_snapshots_by_content(
            snapshots,
            ["保存", "確認"],
        )
        self.assertEqual([item.hwnd for item in matched], [1])

    def test_find_windows_compat(self) -> None:
        with patch(
            "src.infra.win_window.search_windows",
            return_value=[WindowTarget(1, "A")],
        ):
            match, items = win_window.find_windows("A")
        self.assertEqual(match, WindowMatch.CANDIDATES)
        self.assertEqual(len(items), 1)

    @patch("src.infra.win_window._make_target")
    @patch("src.infra.win_window.pick_frontmost_hwnd", return_value=200)
    @patch("src.infra.win_window.filter_snapshots_by_content")
    @patch("src.infra.win_window.collect_window_text_snapshot")
    @patch("src.infra.win_window.find_windows_by_title")
    def test_search_windows_picks_frontmost_when_multiple(
        self,
        mock_find,
        mock_collect,
        mock_filter,
        mock_pick,
        mock_make_target,
    ) -> None:
        mock_find.return_value = [100, 200]
        snapshot_a = WindowTextSnapshot(100, "A")
        snapshot_b = WindowTextSnapshot(200, "B")
        mock_collect.side_effect = [snapshot_a, snapshot_b]
        mock_filter.return_value = [snapshot_a, snapshot_b]
        mock_make_target.return_value = WindowTarget(200, "B")

        result = win_window.search_windows("業務", self_hwnd=999)

        mock_pick.assert_called_once_with([100, 200])
        self.assertEqual(len(result), 1)
        mock_make_target.assert_called_once_with(200)

    @patch("src.infra.win_window.user32.GetWindow")
    @patch("src.infra.win_window.user32.GetForegroundWindow", return_value=1000)
    def test_pick_frontmost_hwnd_from_z_order(
        self,
        _fg,
        mock_get_window,
    ) -> None:
        chain = {1000: 200, 200: 150, 150: 0}
        mock_get_window.side_effect = lambda hwnd, _cmd: chain.get(hwnd, 0)

        picked = win_window.pick_frontmost_hwnd([100, 150, 300])
        self.assertEqual(picked, 150)

    def test_pick_frontmost_hwnd_single(self) -> None:
        self.assertEqual(win_window.pick_frontmost_hwnd([42]), 42)


if __name__ == "__main__":
    unittest.main()
