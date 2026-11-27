"""セル番地・シート名の検証。"""

from __future__ import annotations

from src.domain.nav_parse.constants import (
    CELL_ADDRESS_RE,
    EXCEL_INVALID_SHEET_CHARS,
    EXCEL_MAX_COL,
    EXCEL_MAX_ROW,
    EXCEL_MAX_SHEET_NAME,
)

def _excel_column_index(col_letters: str) -> int:
    """A1 列記号を 1 始まりインデックスへ変換する。"""
    index = 0
    for char in col_letters.upper():
        if not ("A" <= char <= "Z"):
            return 0
        index = index * 26 + (ord(char) - 64)
    return index

def normalize_cell_address(text: str) -> str | None:
    """A1 形式を大文字・相対参照へ正規化する。"""
    match = CELL_ADDRESS_RE.fullmatch(text.strip())
    if not match:
        return None
    col = match.group(1).upper()
    row = int(match.group(2))
    if _excel_column_index(col) > EXCEL_MAX_COL:
        return None
    if row > EXCEL_MAX_ROW:
        return None
    return f"{col}{row}"

def is_valid_sheet_name(name: str) -> bool:
    """Excel シート名として有効か。"""
    text = name.strip()
    if not text or len(text) > EXCEL_MAX_SHEET_NAME:
        return False
    if any(char in EXCEL_INVALID_SHEET_CHARS for char in text):
        return False
    if text.startswith("'") or text.endswith("'"):
        return False
    return True

