"""フロー実行対象の算出。"""

from __future__ import annotations

from functools import lru_cache

from src.domain.flow_control import FlowControl
from src.domain.cell_value import CellRaw, format_cell_value
from src.domain.models import ExcelData, InputStep
from src.domain.nav_validation import NavValidationResult
from src.domain.nav_parse import (
    data_cell_parts,
    data_token_index,
    data_token_sheet,
    is_current_sheet_token,
    is_data_cell_token,
    is_data_column_token,
    loop_token_label,
    parse_nav_commands,
    nav_line_error,
)
from src.domain.nav_parse.command import Command, CommandKind


def resolve_data_value(
    excel: ExcelData,
    row_index: int,
    data_id: int,
    kind: str = "display",
) -> str | None:
    """data_id（1 始まり）の列値を返す。範囲外は None。"""
    if data_id < 1 or data_id > excel.column_count:
        return None
    if row_index < 0 or row_index >= len(excel.rows):
        return ""
    col_index = data_id - 1
    row = excel.rows[row_index]
    display = row[col_index] if col_index < len(row) else ""
    if kind == "display":
        return display
    epoch = excel.workbook.epoch if excel.workbook is not None else None
    if (
        excel.raw_rows
        and row_index < len(excel.raw_rows)
        and col_index < len(excel.raw_rows[row_index])
    ):
        raw: CellRaw = excel.raw_rows[row_index][col_index]
        return format_cell_value(
            raw.value,
            raw.number_format,
            kind,
            epoch=epoch,
        )
    if not display:
        return display
    return format_cell_value(display, "", kind, epoch=epoch)


def header_name_to_data_id(headers: list[str], field_name: str) -> int | None:
    """ヘッダー名から 1 始まり data_id を返す（大文字小文字無視）。"""
    target = field_name.strip()
    if not target or target == "-":
        return None
    for index, header in enumerate(headers):
        if header.strip().casefold() == target.casefold():
            return index + 1
    return None


def resolve_cell_value(
    excel: ExcelData,
    sheet_name: str,
    address: str,
    kind: str = "display",
) -> str | None:
    """シートと番地の値を返す。シート無しは None。"""
    if excel.workbook is None:
        return None
    return excel.workbook.resolve(sheet_name, address, kind=kind)


def flow_requires_column_data(commands: list[str]) -> bool:
    """いずれかのコマンドに列 ID 形式の [Table:N] が含まれるか。"""
    for line in commands:
        for command in parse_nav_commands(line):
            if command.kind is CommandKind.DATA and is_data_column_token(command.token):
                return True
            if command.kind is CommandKind.JOIN:
                return True
    return False


def flow_requires_cell_data(commands: list[str]) -> bool:
    """いずれかのコマンドにセル参照 [Data:sheet,A1] が含まれるか。"""
    for line in commands:
        for command in parse_nav_commands(line):
            if command.kind is CommandKind.DATA and is_data_cell_token(command.token):
                return True
    return False


def flow_requires_current_row(commands: list[str]) -> bool:
    """カレント行を動かす／行ループするコマンドを含むか。

    [LoopRows] は行ポインタを進めるので、自動行送りを止め、データ必須にする。
    """
    for line in commands:
        for command in parse_nav_commands(line):
            if command.kind is CommandKind.CURRENT_ROW or (
                command.kind is CommandKind.LOOP_START and command.loop_rows
            ):
                return True
    return False


def flow_requires_data(commands: list[str]) -> bool:
    """いずれかのコマンドに [Table]/[Data]/CurrentRow が含まれるか。"""
    return (
        flow_requires_column_data(commands)
        or flow_requires_cell_data(commands)
        or flow_requires_current_row(commands)
    )


def referenced_data_ids(commands: list[str]) -> set[int]:
    """コマンド列から参照される data_id を収集する。"""
    ids: set[int] = set()
    for line in commands:
        for command in parse_nav_commands(line):
            if command.kind is CommandKind.DATA and is_data_column_token(command.token):
                ids.add(data_token_index(command.token))
    return ids


def referenced_data_sheets(commands: list[str]) -> set[str]:
    """セル参照トークンのシート名を収集する。"""
    names: set[str] = set()
    for line in commands:
        for command in parse_nav_commands(line):
            if command.kind is CommandKind.DATA and is_data_cell_token(command.token):
                sheet, _address, _mode = data_cell_parts(command.token)
                names.add(sheet)
    return names


def flow_requires_current_sheet(commands: list[str]) -> bool:
    """[CurrentSheet] または入れ子参照を含むか。"""
    for line in commands:
        for command in parse_nav_commands(line):
            if command.kind is CommandKind.CURRENT_SHEET:
                return True
            if command.kind is CommandKind.DATA and is_data_cell_token(command.token):
                if is_current_sheet_token(data_token_sheet(command.token)):
                    return True
    return False


def active_commands(
    commands: list[str],
    exec_count: int | None = None,
) -> list[str]:
    """実行対象（先頭から連続する非空白フロー）だけを返す。"""
    if exec_count is None:
        exec_count = calc_execution_flow_count(commands)
    if exec_count < 1:
        return []
    return list(commands[:exec_count])


def is_blank_command(line: str) -> bool:
    """空白だけのコマンド行か。実行対象の終わりを示す区切りになる。"""
    return not line.strip()


def calc_execution_flow_count(commands: list[str]) -> int:
    """先頭から、最初の空白行の手前までのフロー数。

    解釈できない行も数に含める。そこで黙って打ち切ると、後続フローを
    実行しないまま「完了」になり、カレント行まで進んでしまうため。
    解釈できない行は find_invalid_command で実行前に止める。
    """
    count = 0
    for line in commands:
        if is_blank_command(line):
            break
        count += 1
    return count


def _loop_structure_error(
    commands: list[str],
    limit: int,
) -> tuple[int, str] | None:
    """実行対象全体での Loop / EndLoop 対応と、フローまたぎ制約を検査する。"""
    # Command列は各フローにつき一度だけ解析する。添字は従来どおりtoken位置。
    entries: list[tuple[int, int, Command, bool]] = []
    for index in range(limit):
        line = commands[index]
        if is_blank_command(line):
            continue
        parsed = parse_nav_commands(line)
        sole = len(parsed) == 1
        for token_index, command in enumerate(parsed):
            entries.append((index + 1, token_index, command, sole))

    stack: list[tuple[int, int, Command, bool]] = []
    for flow_order, token_index, command, sole in entries:
        if command.kind is CommandKind.LOOP_START:
            stack.append((flow_order, token_index, command, sole))
            continue
        if command.kind is not CommandKind.LOOP_END:
            continue
        if not stack:
            return (
                flow_order,
                "[EndLoop] に対応する [Loop] / [LoopRows] がありません",
            )
        start_flow, _start_ti, start_command, start_sole = stack.pop()
        if start_flow != flow_order and (not start_sole or not sole):
            kind = (
                "[LoopRows]"
                if start_command.loop_rows
                else loop_token_label(start_command.token)
            )
            return (
                start_flow,
                f"{kind} をフローまたぎで使うときは、"
                "開始と [EndLoop] をそれぞれ単独のフローにしてください",
            )
    if stack:
        start_flow, _ti, start_command, _sole = stack[-1]
        kind = (
            "[LoopRows]"
            if start_command.loop_rows
            else loop_token_label(start_command.token)
        )
        return (
            start_flow,
            f"{kind} に対応する [EndLoop] がありません",
        )
    return None

def find_invalid_command(
    commands: list[str],
    exec_count: int | None = None,
) -> tuple[int, NavValidationResult] | None:
    """解釈できない最初の行を (フロー番号, 検証結果) で返す。無ければ None。

    exec_count を渡すと、その範囲（実行対象）だけを調べる。
    省略時は空白行までの実行対象に合わせる。

    画面を更新するたびに呼ばれるので、同じフロー一式の結果は覚えておく。画像コマンドは
    登録済みの画像のラベルで解釈が変わる（書き間違いの見分け）ので、含むときは毎回調べる。
    """
    key = tuple(commands)
    if any("image" in line.casefold() for line in key):
        return _find_invalid_command(key, exec_count)
    return _find_invalid_command_cached(key, exec_count)


@lru_cache(maxsize=64)
def _find_invalid_command_cached(
    commands: tuple[str, ...],
    exec_count: int | None,
) -> tuple[int, NavValidationResult] | None:
    return _find_invalid_command(commands, exec_count)


def _find_invalid_command(
    commands_in: tuple[str, ...],
    exec_count: int | None,
) -> tuple[int, NavValidationResult] | None:
    commands = list(commands_in)
    # 空白行で切る実行範囲を超えて構造検査しない（exec_count 指定時も同様）
    natural = calc_execution_flow_count(commands)
    if exec_count is None:
        limit = natural
    else:
        limit = min(exec_count, natural, len(commands))
    for index in range(limit):
        line = commands[index]
        if is_blank_command(line):
            continue
        error = nav_line_error(line)
        if error is not None:
            return index + 1, error
    structure = _loop_structure_error(commands, limit)
    if structure is not None:
        order, message = structure
        return order, NavValidationResult(
            ok=False,
            normalized="",
            error_index=0,
            error_message=message,
        )
    from src.domain.loop_control import (
        count_loop_wraps_rows_error_commands,
        cross_flow_loop_rows_body_row_op_error,
        unlimited_loop_without_action_error_commands,
    )

    # loop_controlの既存公開文字列APIへ渡す箇所だけtoken文字列へ射影する。
    # 種類の判定・ループ構造検査は上流のCommand列で完了している。
    commands_by_flow = [
        [] if is_blank_command(commands[i]) else parse_nav_commands(commands[i])
        for i in range(limit)
    ]
    for check in (
        count_loop_wraps_rows_error_commands,
        unlimited_loop_without_action_error_commands,
    ):
        found = check(commands_by_flow)
        if found is not None:
            order, message = found
            return order, NavValidationResult(
                ok=False,
                normalized="",
                error_index=0,
                error_message=message,
            )
    row_op = cross_flow_loop_rows_body_row_op_error(commands, limit)
    if row_op is not None:
        order, message = row_op
        return order, NavValidationResult(
            ok=False,
            normalized="",
            error_index=0,
            error_message=message,
        )
    return None


def invalid_command_orders(commands: list[str]) -> list[int]:
    """解釈できない行のフロー番号をすべて返す。"""
    orders: list[int] = []
    # 行単位＋実行対象の構造エラー
    found = find_invalid_command(commands)
    if found is not None:
        orders.append(found[0])
    for index, line in enumerate(commands):
        if is_blank_command(line):
            continue
        if nav_line_error(line) is not None and (index + 1) not in orders:
            orders.append(index + 1)
    return sorted(orders)


def build_flow_steps(
    commands: list[str],
    flow_controls: list[FlowControl] | None = None,
    *,
    exec_count: int | None = None,
) -> list[InputStep]:
    """実行対象フローの InputStep リストを構築する。

    実行対象に解釈できない行があれば ValueError（1 キーも送らずに止める）。
    """
    from src.messages import invalid_command_message

    if exec_count is None:
        exec_count = calc_execution_flow_count(commands)
    invalid = find_invalid_command(commands, exec_count)
    if invalid is not None:
        order, result = invalid
        raise ValueError(invalid_command_message(order, result))
    steps: list[InputStep] = []
    for order in range(1, exec_count + 1):
        idx = order - 1
        line = commands[idx] if idx < len(commands) else ""
        if is_blank_command(line):
            break
        control = (
            flow_controls[idx]
            if flow_controls is not None and idx < len(flow_controls)
            else None
        )
        steps.append(
            InputStep(
                order=order,
                tokens=[command.token for command in parse_nav_commands(line)],
                flow_control=control,
            )
        )
    return steps
