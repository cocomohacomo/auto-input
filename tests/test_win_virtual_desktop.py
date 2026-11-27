"""仮想デスクトップ操作のテスト。"""

from __future__ import annotations

import threading
import unittest
from unittest.mock import MagicMock, patch

from src.infra.ui_invoke_cancel import pop_cancel, push_cancel
from src.infra.win_virtual_desktop import move_virtual_desktop


class TestMoveVirtualDesktop(unittest.TestCase):
    """move_virtual_desktop。"""

    def _desktop(self, number: int, desktop_id: str) -> MagicMock:
        desktop = MagicMock()
        desktop.number = number
        desktop.id = desktop_id
        return desktop

    @patch("pyvda.get_virtual_desktops")
    @patch("pyvda.VirtualDesktop")
    def test_move_right_twice(
        self,
        mock_virtual_desktop: MagicMock,
        mock_get_desktops: MagicMock,
    ) -> None:
        desktops = [
            self._desktop(1, "a"),
            self._desktop(2, "b"),
            self._desktop(3, "c"),
        ]
        mock_get_desktops.return_value = desktops
        current = self._desktop(1, "a")
        mock_virtual_desktop.current.return_value = current

        moved = move_virtual_desktop("right", 2)

        self.assertEqual(moved, 2)
        desktops[1].go.assert_called_once()
        desktops[2].go.assert_called_once()

    @patch("pyvda.get_virtual_desktops")
    @patch("pyvda.VirtualDesktop")
    def test_move_left_stops_at_first(
        self,
        mock_virtual_desktop: MagicMock,
        mock_get_desktops: MagicMock,
    ) -> None:
        desktops = [
            self._desktop(1, "a"),
            self._desktop(2, "b"),
        ]
        mock_get_desktops.return_value = desktops
        mock_virtual_desktop.current.return_value = self._desktop(1, "a")

        moved = move_virtual_desktop("left", 2)

        self.assertEqual(moved, 0)
        desktops[0].go.assert_not_called()

    @patch("pyvda.get_virtual_desktops")
    @patch("pyvda.VirtualDesktop")
    def test_cancel_stops_before_the_next_step(
        self,
        mock_virtual_desktop: MagicMock,
        mock_get_desktops: MagicMock,
    ) -> None:
        desktops = [
            self._desktop(1, "a"),
            self._desktop(2, "b"),
            self._desktop(3, "c"),
        ]
        mock_get_desktops.return_value = desktops
        mock_virtual_desktop.current.return_value = self._desktop(1, "a")
        cancelled = threading.Event()

        def stop_after_first() -> None:
            cancelled.set()

        desktops[1].go.side_effect = stop_after_first
        push_cancel(cancelled)
        try:
            moved = move_virtual_desktop("right", 2)
        finally:
            pop_cancel(cancelled)
        self.assertEqual(moved, 1)
        desktops[2].go.assert_not_called()
