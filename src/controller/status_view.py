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
ACTION_FAILED_ROW = "failed_row"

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
    stop_hotkey: str = "",
    pause_hotkey: str = "",
    paused: bool = False,
    run_modes: str = "",
    failed_rows: int = 0,
    recording: bool = False,
) -> StatusView:
    """状態に応じた表示。invalid_flows は 1 始まりのフロー番号。"""
    scope = f"対象 {flow_count} フロー" if flow_count else ""
    if row_text and flow_count:
        scope = f"{scope}・{row_text}"
    if recording:
        stop_key = f"{stop_hotkey} か" if stop_hotkey else ""
        return StatusView(
            KIND_RUNNING,
            "● 記録中",
            f"操作してください。{stop_key}メニュー「記録 → 記録を終える」で終わります",
            scope,
        )
    if is_inputting:
        if paused:
            resume = f"{pause_hotkey} で再開" if pause_hotkey else ""
            stop_key = f"{stop_hotkey} で停止" if stop_hotkey else ""
            return StatusView(KIND_BLOCKED, "⏸ 一時停止中", "　".join(p for p in (resume, stop_key) if p), scope)
        text = f"● 実行中　フロー{processing_flow}" if processing_flow > 0 else "● 実行中"
        if run_modes:
            text = f"{text}（{run_modes}）"
        hint = running_message if running_message and running_message not in ("実行中", "実行中...") else ""
        stop = STOP_HINT_USER_INPUT if stop_on_user_input else STOP_HINT
        if stop_hotkey:
            stop = stop.replace("停止: ", f"停止: {stop_hotkey}／", 1)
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
    text = f"● 待機中（{run_modes}）" if run_modes else "● 待機中"
    if failed_rows:
        return StatusView(KIND_READY, text, f"{hint}　｜　失敗した行 {failed_rows} 件（クリックで最初の行へ）", scope, ACTION_FAILED_ROW)
    return StatusView(KIND_READY, text, hint, scope)
