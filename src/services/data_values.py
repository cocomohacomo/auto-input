"""[Table:…] / [Data:…] の値を、読み込んだデータから取り出す（純粋な関数。R-33）。"""

from __future__ import annotations

from src.domain.models import ExecutionContext
from src.domain.nav_parse import (
    data_token_address,
    data_token_index,
    data_token_sheet,
    data_token_value_kind,
    is_current_sheet_token,
    is_data_cell_token,
    is_valid_sheet_name,
    normalize_cell_address,
    resolve_dynamic_sheet_name,
)
from src.domain.scope import resolve_cell_value, resolve_data_value
from src.messages import (
    CELL_REF_NO_SHEET,
    CURRENT_ROW_OUT_OF_RANGE,
    CURRENT_SHEET_NOT_SELECTED,
    DATA_NOT_LOADED,
    invalid_cell_address_message,
    invalid_sheet_name_message,
    missing_data_id_message,
    missing_sheet_message,
)


def resolve_data_token_value(token: str, context: ExecutionContext) -> str | None:
    """送信する値を返す。空なら None。取り出せないときは ValueError（利用者向けの説明）。"""
    if context.excel is None:
        raise ValueError(DATA_NOT_LOADED)
    if is_data_cell_token(token):
        value = _resolve_cell_value(token, context)
    else:
        value = _resolve_column_value(token, context)
    if value is None or not str(value).strip():
        return None
    return value


def _resolve_column_value(token: str, context: ExecutionContext) -> str | None:
    assert context.excel is not None
    data_id = data_token_index(token)
    kind = data_token_value_kind(token)
    row_index = context.current_row_index
    if row_index < 0 or row_index >= len(context.excel.rows):
        raise ValueError(CURRENT_ROW_OUT_OF_RANGE)
    value = resolve_data_value(context.excel, row_index, data_id, kind=kind)
    if value is None:
        raise ValueError(missing_data_id_message(data_id))
    return value


def _resolve_cell_value(token: str, context: ExecutionContext) -> str | None:
    assert context.excel is not None
    sheet_key = data_token_sheet(token)
    if is_current_sheet_token(sheet_key) and not context.current_sheet_name.strip():
        raise ValueError(CURRENT_SHEET_NOT_SELECTED)
    sheet = resolve_dynamic_sheet_name(sheet_key, context.current_sheet_name)
    address = data_token_address(token)
    kind = data_token_value_kind(token)
    if context.excel.workbook is None:
        raise ValueError(CELL_REF_NO_SHEET)
    if not is_valid_sheet_name(sheet):
        raise ValueError(invalid_sheet_name_message(sheet))
    if normalize_cell_address(address) is None:
        raise ValueError(invalid_cell_address_message(address))
    value = resolve_cell_value(context.excel, sheet, address, kind=kind)
    if value is None:
        raise ValueError(missing_sheet_message(sheet))
    return value
