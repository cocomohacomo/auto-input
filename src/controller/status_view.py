"""ステータスバーに出す内容（状態・開始/停止の方法・対象範囲）を決める。画面に依存しない。"""

from __future__ import annotations

from dataclasses import dataclass

# 状態の種類（画面は色を、action はクリックしたときの動作を決める）
KIND_READY = "ready"
KIND_RUNNING = "running"
KIND_BLOCKED = "blocked"
KIND_ERROR = "error"

ACTION_FIX_INVALID = "fix_invalid"
ACTION_LOAD_DATA = "load_data"
ACTION_EDIT_COMMAND = "edit_command"

STOP_HINT = "停止: マウスを画面の左上へ"
STOP_HINT_USER_INPUT = "停止: マウスを画面の左上へ／キー・マウスを操作"


@dataclass(frozen=True)
class StatusView:
    """ステータスバー 1 本分。"""

    kind: str
    text: str
    hint: str = ""
    scope: str = ""
    action: str | None = None


def build_status_view(
    *,
    is_inputting: bool,
    running_message: str,
    processing_flow: int,
    flow_count: int,
    hotkey: str,
    block_reason: str | None,
    invalid_flows: list[int],
    data_not_ready_reason: str,
    command_not_set_reason: str,
    last_message: str,
    row_text: str,
    stop_on_user_input: bool,
) -> StatusView:
    """状態に応じた表示。invalid_flows は 1 始まりのフロー番号。"""
    scope = f"対象 {flow_count} フロー" if flow_count else ""
    if row_text and flow_count:
        scope = f"{scope}・{row_text}"
    if is_inputting:
        text = f"● 実行中　フロー{processing_flow}" if processing_flow > 0 else "● 実行中"
        hint = running_message if running_message and running_message != "実行中" else ""
        stop = STOP_HINT_USER_INPUT if stop_on_user_input else STOP_HINT
        return StatusView(KIND_RUNNING, text, f"{hint}　{stop}".strip("　"), scope)
    if invalid_flows:
        others = f"（ほか {len(invalid_flows) - 1} 行）" if len(invalid_flows) > 1 else ""
        return StatusView(
            KIND_ERROR,
            f"⚠ フロー{invalid_flows[0]} の書き方に誤りがあります{others}",
            "クリックで修正",
            scope,
            ACTION_FIX_INVALID,
        )
    if block_reason:
        if block_reason == data_not_ready_reason:
            return StatusView(
                KIND_BLOCKED,
                "○ データが読み込まれていません",
                "クリックでファイルを選択",
                scope,
                ACTION_LOAD_DATA,
            )
        if block_reason == command_not_set_reason:
            return StatusView(
                KIND_BLOCKED,
                "○ コマンドが未入力です",
                "クリックでフロー1 に入力",
                scope,
                ACTION_EDIT_COMMAND,
            )
        return StatusView(KIND_BLOCKED, f"○ {block_reason}", "", scope)
    hint = f"{hotkey} で開始"
    if last_message:
        hint = f"{hint}　｜　{last_message}"
    return StatusView(KIND_READY, "● 待機中", hint, scope)
