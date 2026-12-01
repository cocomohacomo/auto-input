"""フロー制御（中止・スキップ）。"""

from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_MAX_SKIP_COUNT = 10


def normalize_max_skip_count(value: object) -> int | None:
    """スキップ上限を正規化する。

    None は上限なし。1 未満や解釈できない値は既定回数に戻す。
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return DEFAULT_MAX_SKIP_COUNT
    if isinstance(value, int):
        count = value
    elif isinstance(value, float):
        if not value.is_integer():
            return DEFAULT_MAX_SKIP_COUNT
        count = int(value)
    else:
        text = str(value).strip()
        if not text:
            return DEFAULT_MAX_SKIP_COUNT
        try:
            count = int(text)
        except ValueError:
            return DEFAULT_MAX_SKIP_COUNT
    if count < 1:
        return DEFAULT_MAX_SKIP_COUNT
    return count

SOURCE_CLIPBOARD = "clipboard"
SOURCE_NUMERIC = "numeric"
SOURCE_IMAGE = "image"
# カレント行のデータ列の値（フローの最初に評価する。B4）
SOURCE_DATA_COLUMN = "data_column"
SOURCES = frozenset({SOURCE_CLIPBOARD, SOURCE_NUMERIC, SOURCE_IMAGE, SOURCE_DATA_COLUMN})
SOURCE_LABELS: dict[str, str] = {
    SOURCE_CLIPBOARD: "評価値文字列",
    SOURCE_NUMERIC: "評価値数値",
    SOURCE_IMAGE: "画像マッチ ID",
    SOURCE_DATA_COLUMN: "データ列の値",
}
SOURCE_LABEL_ORDER: tuple[str, ...] = (
    SOURCE_CLIPBOARD,
    SOURCE_NUMERIC,
    SOURCE_IMAGE,
    SOURCE_DATA_COLUMN,
)

TEXT_OPERATORS = frozenset(
    {
        "equals",
        "not_equals",
        "contains",
        "not_contains",
        "empty",
        "not_empty",
    }
)
NUMERIC_OPERATORS = frozenset({"gt", "gte", "lt", "lte", "equals", "not_equals"})

OPERATORS = TEXT_OPERATORS | NUMERIC_OPERATORS

OPERATOR_LABELS: dict[str, str] = {
    "equals": "等しい",
    "not_equals": "等しくない",
    "contains": "含む",
    "not_contains": "含まない",
    "empty": "空",
    "not_empty": "空でない",
    "gt": "より大きい",
    "gte": "以上",
    "lt": "より小さい",
    "lte": "以下",
}
TEXT_OPERATOR_LABEL_ORDER: tuple[str, ...] = (
    "equals",
    "not_equals",
    "contains",
    "not_contains",
    "empty",
    "not_empty",
)
NUMERIC_OPERATOR_LABEL_ORDER: tuple[str, ...] = (
    "gt",
    "gte",
    "lt",
    "lte",
    "equals",
    "not_equals",
)
IMAGE_OPERATOR_LABEL_ORDER: tuple[str, ...] = ("equals", "not_equals")
ON_MATCH_ABORT = "abort"
ON_MATCH_SKIP_TO = "skip_to"
# この行を飛ばす（この行の実行を完了扱いで終え、次の行へ進む）
ON_MATCH_NEXT_ROW = "next_row"
ON_MATCHES = (ON_MATCH_ABORT, ON_MATCH_SKIP_TO, ON_MATCH_NEXT_ROW)


def source_display_label(source: str) -> str:
    """内部ソースキーを UI 表示用ラベルへ変換する。"""
    if source in SOURCE_LABELS:
        return SOURCE_LABELS[source]
    return SOURCE_LABELS[SOURCE_CLIPBOARD]


def source_from_display(label: str) -> str:
    """UI 表示ラベル（または内部キー）をソースキーへ正規化する。"""
    text = label.strip()
    if text in SOURCES:
        return text
    for key, jp in SOURCE_LABELS.items():
        if jp == text:
            return key
    return SOURCE_CLIPBOARD


def operator_display_label(operator: str) -> str:
    """内部演算子キーを UI 表示用の日本語ラベルへ変換する。"""
    if operator in OPERATOR_LABELS:
        return OPERATOR_LABELS[operator]
    if not operator:
        return OPERATOR_LABELS["equals"]
    return operator


def operator_from_display(label: str) -> str:
    """UI 表示ラベル（または内部キー）を演算子キーへ正規化する。"""
    text = label.strip()
    if text in OPERATORS:
        return text
    for key, jp in OPERATOR_LABELS.items():
        if jp == text:
            return key
    return text


def operators_for_source(source: str) -> tuple[str, ...]:
    """ソースに応じた演算子一覧を返す。"""
    if source == SOURCE_NUMERIC:
        return NUMERIC_OPERATOR_LABEL_ORDER
    if source == SOURCE_IMAGE:
        return IMAGE_OPERATOR_LABEL_ORDER
    return TEXT_OPERATOR_LABEL_ORDER


def format_flow_control_summary(control: FlowControl | None) -> str:
    """データグリッド表示用にフロー制御を日本語へ正規化する。"""
    if control is None or not control.enabled:
        return ""
    item = control.normalized()
    src = source_display_label(item.source)
    op_label = operator_display_label(item.operator)
    if item.source == SOURCE_DATA_COLUMN:
        src = f"列{item.data_column}"
    if item.operator in ("empty", "not_empty"):
        condition = f"{src}: {op_label}"
    else:
        condition = f"{src}: {op_label} '{item.value}'"
    if item.on_match == ON_MATCH_SKIP_TO:
        action = f"フロー{item.target_flow}へスキップ"
    elif item.on_match == ON_MATCH_NEXT_ROW:
        action = "この行を飛ばす"
    else:
        action = "終了"
    return f"{condition} → {action}"


@dataclass
class FlowControl:
    """フロー単位の制御条件。"""

    enabled: bool = False
    source: str = SOURCE_CLIPBOARD
    operator: str = "equals"
    value: str = ""
    on_match: str = ON_MATCH_ABORT
    target_flow: int = 0
    case_insensitive: bool = True
    data_column: int = 1

    def normalized(self) -> FlowControl:
        """正規化コピーを返す。"""
        source = source_from_display(self.source)
        if source not in SOURCES:
            source = SOURCE_CLIPBOARD
        operator = operator_from_display(self.operator)
        if not operator:
            operator = "equals"
        # ソースに無い演算子は等しい等へ置き換えない。評価は不一致になる。
        on_match = self.on_match if self.on_match in ON_MATCHES else ON_MATCH_ABORT
        return FlowControl(
            enabled=self.enabled,
            source=source,
            operator=operator,
            value=self.value,
            on_match=on_match,
            target_flow=max(0, self.target_flow),
            case_insensitive=self.case_insensitive,
            data_column=max(1, int(self.data_column or 1)),
        )


_TRUE_TEXT = frozenset({"1", "true", "yes", "on"})
_FALSE_TEXT = frozenset({"0", "false", "no", "off"})


def _parse_bool(value: object, default: bool) -> bool:
    """真偽値・0/1・既知の文字列だけを解釈する。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value == 1:
            return True
        if value == 0:
            return False
        return default
    if isinstance(value, str):
        text = value.strip().casefold()
        if text in _TRUE_TEXT:
            return True
        if text in _FALSE_TEXT:
            return False
    return default


def _parse_target_flow(value: object) -> int:
    """スキップ先フロー番号。解釈できない値は 0。"""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def flow_control_from_dict(data: dict | None) -> FlowControl:
    """辞書から FlowControl を構築する。"""
    if not isinstance(data, dict):
        return FlowControl()
    return FlowControl(
        enabled=_parse_bool(data.get("enabled", False), False),
        source=str(data.get("source", SOURCE_CLIPBOARD)),
        operator=str(data.get("operator", "equals")),
        value=str(data.get("value", "")),
        on_match=str(data.get("on_match", ON_MATCH_ABORT)),
        target_flow=_parse_target_flow(data.get("target_flow", 0)),
        case_insensitive=_parse_bool(
            data.get("case_insensitive", True),
            True,
        ),
        data_column=_parse_target_flow(data.get("data_column", 1)) or 1,
    ).normalized()


def flow_control_to_dict(control: FlowControl) -> dict:
    """FlowControl を辞書化する。"""
    item = control.normalized()
    return {
        "enabled": item.enabled,
        "source": item.source,
        "operator": item.operator,
        "value": item.value,
        "on_match": item.on_match,
        "target_flow": item.target_flow,
        "case_insensitive": item.case_insensitive,
        "data_column": item.data_column,
    }


def _normalize_text(text: str, *, case_insensitive: bool) -> str:
    return text.casefold() if case_insensitive else text


def _parse_number(text: str) -> float | None:
    cleaned = text.strip().replace(",", "")
    if not cleaned:
        return None
    match = re.match(r"^[+-]?\d+(?:\.\d+)?$", cleaned)
    if not match:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _evaluate_text(control: FlowControl, actual: str) -> bool:
    left = _normalize_text(actual, case_insensitive=control.case_insensitive)
    right = _normalize_text(control.value, case_insensitive=control.case_insensitive)
    if control.operator == "equals":
        return left == right
    if control.operator == "not_equals":
        return left != right
    if control.operator == "contains":
        return right in left
    if control.operator == "not_contains":
        return right not in left
    if control.operator == "empty":
        return not actual.strip()
    if control.operator == "not_empty":
        return bool(actual.strip())
    return False


def _evaluate_numeric(control: FlowControl, actual: str) -> bool:
    left = _parse_number(actual)
    right = _parse_number(control.value)
    if left is None or right is None:
        return False
    if control.operator == "gt":
        return left > right
    if control.operator == "gte":
        return left >= right
    if control.operator == "lt":
        return left < right
    if control.operator == "lte":
        return left <= right
    if control.operator == "equals":
        return left == right
    if control.operator == "not_equals":
        return left != right
    return False


def _evaluate_image(control: FlowControl, template_id: str) -> bool:
    left = template_id.strip()
    right = control.value.strip()
    if control.operator == "equals":
        return left == right
    if control.operator == "not_equals":
        return left != right
    return False


def evaluate_flow_control(
    control: FlowControl | None,
    actual: str,
    *,
    image_template_id: str | None = None,
) -> bool:
    """条件が成立するか。"""
    if control is None or not control.enabled:
        return False
    item = control.normalized()
    if item.source == SOURCE_IMAGE:
        if image_template_id is None:
            return False
        return _evaluate_image(item, image_template_id)
    if item.source == SOURCE_NUMERIC:
        return _evaluate_numeric(item, actual)
    return _evaluate_text(item, actual)
