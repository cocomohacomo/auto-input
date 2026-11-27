"""空データトークンの扱い。"""

from __future__ import annotations

ON_EMPTY_SKIP = "skip"
ON_EMPTY_WARN = "warn"
ON_EMPTY_ERROR = "error"
ON_EMPTY_MODES = frozenset(
    {ON_EMPTY_SKIP, ON_EMPTY_WARN, ON_EMPTY_ERROR},
)
DEFAULT_ON_EMPTY_DATA = ON_EMPTY_SKIP


def normalize_on_empty_data(value: object) -> str:
    """空データポリシーを正規化する。不正値は skip。"""
    text = str(value or "").strip().casefold()
    if text in ON_EMPTY_MODES:
        return text
    return DEFAULT_ON_EMPTY_DATA


def empty_data_notice(flow_order: int) -> str:
    """空データスキップの表示文。"""
    return f"フロー{flow_order}: 空データのためスキップ"


def empty_data_warn(flow_order: int) -> str:
    """空データ警告の表示文（確認ダイアログ向け）。"""
    return (
        f"【警告】フロー{flow_order}: "
        "空データのためスキップしました（要確認）"
    )


def empty_data_error(flow_order: int) -> str:
    """空データで停止するときの表示文。"""
    return f"フロー{flow_order}: 空データのため入力を停止しました"
