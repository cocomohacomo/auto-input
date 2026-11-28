"""ステータスバーの内容（状態・開始/停止の方法・対象範囲）。"""

from __future__ import annotations

import unittest

from src.controller.status_view import (
    ACTION_EDIT_COMMAND,
    ACTION_FIX_INVALID,
    ACTION_LOAD_DATA,
    KIND_BLOCKED,
    KIND_ERROR,
    KIND_READY,
    KIND_RUNNING,
    STOP_HINT,
    STOP_HINT_USER_INPUT,
    build_status_view,
)


def _view(**overrides):
    base = dict(
        is_inputting=False,
        running_message="",
        processing_flow=0,
        flow_count=3,
        hotkey="Ctrl+Shift+I",
        block_reason=None,
        invalid_flows=[],
        data_not_ready_reason="データ未準備",
        command_not_set_reason="コマンド未設定",
        last_message="",
        row_text="行 2 / 10",
        stop_on_user_input=False,
    )
    base.update(overrides)
    return build_status_view(**base)


class TestStatusView(unittest.TestCase):
    def test_ready_shows_hotkey_and_scope(self) -> None:
        view = _view(last_message="データ読込完了")
        self.assertEqual(view.kind, KIND_READY)
        self.assertIn("Ctrl+Shift+I で開始", view.hint)
        self.assertIn("データ読込完了", view.hint)
        self.assertEqual(view.scope, "対象 3 フロー・行 2 / 10")
        self.assertIsNone(view.action)

    def test_running_shows_flow_and_stop_method(self) -> None:
        view = _view(is_inputting=True, processing_flow=2)
        self.assertEqual(view.kind, KIND_RUNNING)
        self.assertIn("フロー2", view.text)
        self.assertIn(STOP_HINT, view.hint)
        view = _view(is_inputting=True, stop_on_user_input=True)
        self.assertIn(STOP_HINT_USER_INPUT, view.hint)

    def test_invalid_rows_take_priority_and_jump(self) -> None:
        view = _view(invalid_flows=[3, 5], block_reason="データ未準備")
        self.assertEqual((view.kind, view.action), (KIND_ERROR, ACTION_FIX_INVALID))
        self.assertIn("フロー3", view.text)
        self.assertIn("ほか 1 行", view.text)

    def test_block_reasons_link_to_fix(self) -> None:
        self.assertEqual(_view(block_reason="データ未準備").action, ACTION_LOAD_DATA)
        view = _view(block_reason="コマンド未設定")
        self.assertEqual((view.kind, view.action), (KIND_BLOCKED, ACTION_EDIT_COMMAND))
        other = _view(block_reason="シートがありません")
        self.assertIsNone(other.action)
        self.assertIn("シートがありません", other.text)


if __name__ == "__main__":
    unittest.main()
