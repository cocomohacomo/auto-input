"""Loop / LoopRows / EndLoop の枠・検証（純粋関数）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from src.domain.nav_parse import (
    current_row_token_action,
    is_current_row_token,
    parse_nav_commands,
)
from src.domain.nav_parse.command import Command, CommandKind, to_commands

LoopKind = Literal["count", "rows"]


@dataclass
class LoopFrame:
    """回数ループ／行ループの 1 段。

    body_start / end は、同一フロー内ならトークン添字、
    フローまたぎなら実行 PC（フロー添字）。
    """

    kind: LoopKind
    body_start: int
    end: int
    remaining: int = 0  # 回数ループの残り周回。負なら上限なし（[Loop]）
    laps: int = 0  # 回り終えた周回数
    empty_column: int = 0  # 行ループ: この列が空の行だけ回す（0 は全行）

    @property
    def is_rows(self) -> bool:
        """行ループか。"""
        return self.kind == "rows"


def keep_loops_containing(frames: list[LoopFrame], target: int) -> list[LoopFrame]:
    """ジャンプ先 target を本体（[EndLoop] を含む）に含む、外側から続く枠だけを返す。

    外側から順に見て、含まない枠が出たらそこから内側は捨てる（入れ子の内側だけ残すことはしない）。
    """
    kept: list[LoopFrame] = []
    for frame in frames:
        if frame.body_start <= target <= frame.end:
            kept.append(frame)
        else:
            break
    return kept


def count_loop_wraps_rows_error_commands(
    commands_by_flow: list[list[Command]],
) -> tuple[int, str] | None:
    """型付きCommand列で、回数ループ内のLoopRowsを検出する。"""
    stack: list[str] = []
    for index, commands in enumerate(commands_by_flow):
        for command in commands:
            if command.kind is CommandKind.LOOP_START and not command.loop_rows:
                stack.append("count")
            elif command.kind is CommandKind.LOOP_START and command.loop_rows:
                if "count" in stack:
                    return index + 1, (
                        "[Loop] / [Loop:N] の中に [LoopRows] は置けません"
                        "（2 周目以降は最後の行から始まり、最後の行を二重に入力します）。"
                        "行ごとに N 回なら [LoopRows] の中に [Loop:N] を置いてください"
                    )
                stack.append("rows")
            elif command.kind is CommandKind.LOOP_END and stack:
                stack.pop()
    return None


def count_loop_wraps_rows_error(tokens_by_flow: list[list[str]]) -> tuple[int, str] | None:
    """公開文字列API互換adapter。"""
    return count_loop_wraps_rows_error_commands(
        [to_commands(tokens) for tokens in tokens_by_flow]
    )


def unlimited_loop_without_action_error_commands(
    commands_by_flow: list[list[Command]],
) -> tuple[int, str] | None:
    """型付きCommand列で、操作のない上限なしループを検出する。"""
    stack: list[list] = []  # [開始フロー番号, 上限なしか, 中に操作があったか]
    for index, commands in enumerate(commands_by_flow):
        for command in commands:
            if command.kind is CommandKind.LOOP_START:
                stack.append([
                    index + 1,
                    not command.loop_rows and command.loop_count < 0,
                    False,
                ])
                continue
            if command.kind is CommandKind.LOOP_END:
                if not stack:
                    continue
                start_flow, unlimited, has_action = stack.pop()
                if unlimited and not has_action:
                    return start_flow, (
                        "[Loop]（上限なし）の中に操作がありません。"
                        "キー入力などの操作を 1 つ以上入れてください"
                    )
                if has_action and stack:
                    stack[-1][2] = True
                continue
            if command.kind is CommandKind.DELAY:
                continue
            for frame in stack:
                frame[2] = True
    return None


def unlimited_loop_without_action_error(
    tokens_by_flow: list[list[str]],
) -> tuple[int, str] | None:
    """公開文字列API互換adapter。"""
    return unlimited_loop_without_action_error_commands(
        [to_commands(tokens) for tokens in tokens_by_flow]
    )


def marker_kind_commands(commands: list[Command]) -> str | None:
    """型付きCommand列から単独ループマーカーを返す。"""
    if len(commands) != 1:
        return None
    command = commands[0]
    if command.kind is CommandKind.LOOP_START:
        return "rows" if command.loop_rows else "count"
    if command.kind is CommandKind.LOOP_END:
        return "end"
    return None


def marker_kind(tokens: list[str]) -> str | None:
    """公開文字列API互換adapter。"""
    return marker_kind_commands(to_commands(tokens))


def is_loop_marker_command(command: str) -> bool:
    """コマンド行がループ開始／終了の単独マーカーか。"""
    text = command.strip()
    if not text:
        return False
    return marker_kind_commands(parse_nav_commands(text)) is not None


def find_command_loop_end(commands: list[Command], start: int) -> int | None:
    """型付きCommand列の開始に対応するEndLoop添字。"""
    depth = 1
    index = start + 1
    while index < len(commands):
        if commands[index].kind is CommandKind.LOOP_START:
            depth += 1
        elif commands[index].kind is CommandKind.LOOP_END:
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def find_token_loop_end(tokens: list[str], start: int) -> int | None:
    """公開文字列API互換adapter。"""
    return find_command_loop_end(to_commands(tokens), start)


def loop_rows_forbidden_row_token_error(token: str) -> str | None:
    """LoopRows 本体内で禁止する行操作なら理由文。"""
    if not is_current_row_token(token):
        return None
    action = current_row_token_action(token)
    if action in ("up", "set"):
        return (
            "[LoopRows] の中では [CurrentRowUp] / [CurrentRowSet] は使えません"
            "（行送りはループが行います。[CurrentRowDown] のみ可）"
        )
    return None


def loop_rows_body_row_op_error_commands(commands: list[Command]) -> str | None:
    """型付きCommand列でLoopRows本体内（入れ子含む）の禁止行操作を検出する。"""
    stack: list[str] = []
    for command in commands:
        if command.kind is CommandKind.LOOP_START:
            stack.append("rows" if command.loop_rows else "count")
            continue
        if command.kind is CommandKind.LOOP_END:
            if stack:
                stack.pop()
            continue
        if "rows" in stack:
            detail = loop_rows_forbidden_row_token_error(command.token)
            if detail:
                return detail
    return None


def loop_rows_body_row_op_error(tokens: list[str]) -> str | None:
    """公開文字列API互換adapter。"""
    return loop_rows_body_row_op_error_commands(to_commands(tokens))


def cross_flow_loop_rows_body_row_op_error(
    commands: list[str],
    limit: int,
) -> tuple[int, str] | None:
    """フローまたぎ LoopRows の本体に禁止行操作があれば (フロー番号, 理由)。"""
    from src.domain.scope import is_blank_command

    stack: list[str] = []
    for index in range(limit):
        line = commands[index]
        if is_blank_command(line):
            continue
        commands_in_line = parse_nav_commands(line)
        kind = marker_kind_commands(commands_in_line)
        if kind == "rows":
            stack.append("rows")
            continue
        if kind == "count":
            stack.append("count")
            continue
        if kind == "end":
            if stack:
                stack.pop()
            continue
        if "rows" not in stack:
            continue
        # 本体フローには LoopRows 印が無いので、禁止トークンを直接見る
        for command in commands_in_line:
            forbidden = loop_rows_forbidden_row_token_error(command.token)
            if forbidden:
                return index + 1, forbidden
    return None


def start_inside_loop_error(
    commands: list[str],
    start_flow_index: int,
    *,
    exec_count: int | None = None,
) -> str | None:
    """実行開始フローがループ本体の途中なら理由文。

    最外のループ開始マーカー自身なら可。入れ子の内側開始・本体・
    EndLoop 上は不可（B1）。start_flow_index は 0 始まりのコマンド添字。
    """
    from src.domain.scope import calc_execution_flow_count, is_blank_command

    natural = calc_execution_flow_count(commands)
    if exec_count is None:
        limit = natural
    else:
        limit = min(exec_count, natural, len(commands))
    if start_flow_index <= 0 or start_flow_index >= limit:
        return None
    # フローまたぎマーカーの入れ子深度（開始マーカー通過後〜EndLoop 前）
    depth = 0
    for index in range(limit):
        line = commands[index]
        if is_blank_command(line):
            continue
        commands_in_line = parse_nav_commands(line)
        kind = marker_kind_commands(commands_in_line)
        if index == start_flow_index:
            if kind in ("rows", "count"):
                # 外側ループの内側にある開始マーカーから始めると、
                # 外側の EndLoop が枠なしで落ちるため拒否する。
                if depth > 0:
                    return (
                        f"フロー{start_flow_index + 1} は入れ子ループの途中です。"
                        "一番外側のループ開始フローから実行してください"
                    )
                return None
            if depth > 0:
                return (
                    f"フロー{start_flow_index + 1} はループの途中です。"
                    "ループの開始フローから実行してください"
                )
            # 同一フロー内ループの途中トークンは、開始フロー＝そのフローなので
            # 「フローから実行」ではフロー先頭から走る。ここではまたぎのみ対象。
            return None
        if kind in ("rows", "count"):
            depth += 1
        elif kind == "end":
            if depth > 0:
                depth -= 1
        else:
            # 非マーカーフロー内の同一フロー Loop は start_flow 単位では検知しない
            pass
    return None


def tokens_contain_loop_rows(tokens: list[str]) -> bool:
    """互換token列をCommandへ解析して、同一フロー内のLoopRowsを判定する。"""
    return any(
        command.kind is CommandKind.LOOP_START and command.loop_rows
        for command in to_commands(tokens)
    )


def strip_marker_flow_controls(
    commands: list[str],
    controls: list,
) -> list[str]:
    """マーカーフローの条件分岐を無効化したときのお知らせ文一覧。"""
    notices: list[str] = []
    for index, command in enumerate(commands):
        if index >= len(controls):
            break
        if not is_loop_marker_command(command):
            continue
        control = controls[index]
        enabled = bool(getattr(control, "enabled", False))
        if not enabled:
            continue
        control.enabled = False
        notices.append(
            f"フロー{index + 1}: ループマーカーには条件分岐を付けられないため無効にしました",
        )
    return notices
