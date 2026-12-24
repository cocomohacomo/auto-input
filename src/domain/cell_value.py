"""Excel セル値の型変換。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Final

# Excel の 1900 年方式の起点（openpyxl.utils.datetime.CALENDAR_WINDOWS_1900 と同じ値）。
# openpyxl は読み込みに時間とメモリがかかる（numpy も連れてくる）ので、
# シリアル値の変換が要るときにだけ読み込む（起動を速くする）。
CALENDAR_WINDOWS_1900: Final = datetime(1899, 12, 30)


def to_excel(value: object, epoch: datetime = CALENDAR_WINDOWS_1900) -> float:
    """日時 → Excel のシリアル値（openpyxl の変換をそのまま使う）。"""
    from openpyxl.utils.datetime import to_excel as _to_excel

    return _to_excel(value, epoch=epoch)


def from_excel(value: float, epoch: datetime = CALENDAR_WINDOWS_1900) -> object:
    """Excel のシリアル値 → 日時（openpyxl の変換をそのまま使う）。"""
    from openpyxl.utils.datetime import from_excel as _from_excel

    return _from_excel(value, epoch=epoch)

VALUE_KIND_DISPLAY: Final = "display"
VALUE_KINDS: Final = frozenset({
    "date",
    "datetime",
    "time",
    "serial",
    "text",
})

_DATE_STRING_FORMATS: Final = (
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y-%m-%d %H:%M",
    "%Y/%m/%d",
    "%Y-%m-%d",
    "%H:%M:%S",
    "%H:%M",
)


@dataclass(frozen=True, slots=True)
class CellRaw:
    """セルの生値と Excel 表示書式。

    表のセルの数だけ作る（2 万行 × 25 列なら 50 万個）ので、__dict__ を持たない slots にして
    1 個あたりのメモリを抑える。
    """

    value: object = None
    number_format: str = ""


def format_cell_value(
    value: object,
    number_format: str = "",
    kind: str = VALUE_KIND_DISPLAY,
    *,
    epoch: datetime | None = None,
) -> str:
    """セル値を指定した値型の送信文字列にする。"""
    if value is None:
        return ""
    if isinstance(value, str) and not value.strip():
        return ""
    normalized = (kind or VALUE_KIND_DISPLAY).casefold()
    if normalized == "text":
        return _format_text(value)
    if normalized == "serial":
        return _format_serial(value, epoch=epoch)
    if normalized == "date":
        moment = _to_datetime(value, epoch=epoch)
        return moment.strftime("%Y/%m/%d")
    if normalized == "datetime":
        moment = _to_datetime(value, epoch=epoch)
        return moment.strftime("%Y/%m/%d %H:%M:%S")
    if normalized == "time":
        moment = _to_datetime(value, epoch=epoch)
        return moment.strftime("%H:%M:%S")
    return _format_display(value, number_format)


def format_cached_cell(
    cached: object,
    kind: str = VALUE_KIND_DISPLAY,
    *,
    epoch: datetime | None = None,
) -> str:
    """キャッシュ済みセル（生値または表示文字列）を整形する。"""
    if isinstance(cached, CellRaw):
        return format_cell_value(
            cached.value,
            cached.number_format,
            kind,
            epoch=epoch,
        )
    if cached is None:
        return ""
    normalized = (kind or VALUE_KIND_DISPLAY).casefold()
    if isinstance(cached, str) and normalized in {
        VALUE_KIND_DISPLAY,
        "text",
        "",
    }:
        return cached
    return format_cell_value(cached, "", kind, epoch=epoch)


def _format_display(value: object, number_format: str) -> str:
    """現行互換の表示近似。"""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        if number_format and "h" in number_format.lower():
            return value.strftime("%Y/%m/%d %H:%M:%S")
        return value.strftime("%Y/%m/%d")
    if isinstance(value, date):
        return value.strftime("%Y/%m/%d")
    if isinstance(value, time):
        return value.strftime("%H:%M:%S")
    if isinstance(value, float) and number_format:
        fmt = number_format.split(";")[0]
        if "%" in fmt:
            return f"{value * 100:.0f}%"
        if fmt.count("0") + fmt.count("#") > 0 and "." in fmt:
            prec = len(fmt.split(".")[-1])
            return f"{value:.{prec}f}"
    return str(value).strip()


def _format_text(value: object) -> str:
    """型変換せず文字列化する。"""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _format_serial(
    value: object,
    *,
    epoch: datetime | None,
) -> str:
    """Excel シリアルを数字文字列にする。"""
    calendar = epoch if epoch is not None else CALENDAR_WINDOWS_1900
    if isinstance(value, bool):
        raise ValueError("値を serial に変換できません。")
    if isinstance(value, (int, float)):
        return _serial_text(float(value))
    if isinstance(value, datetime):
        return _serial_text(float(to_excel(value, epoch=calendar)))
    if isinstance(value, date):
        moment = datetime.combine(value, time.min)
        return _serial_text(float(to_excel(moment, epoch=calendar)))
    if isinstance(value, time):
        base = calendar.date() if isinstance(calendar, datetime) else date(
            1899,
            12,
            30,
        )
        moment = datetime.combine(base, value)
        return _serial_text(float(to_excel(moment, epoch=calendar)))
    if isinstance(value, str):
        number = _try_parse_number(value)
        if number is not None:
            return _serial_text(number)
        moment = _parse_datetime_string(value)
        return _serial_text(float(to_excel(moment, epoch=calendar)))
    raise ValueError("値を serial に変換できません。")


def _to_datetime(
    value: object,
    *,
    epoch: datetime | None,
) -> datetime:
    """セル値を datetime へ解釈する。"""
    calendar = epoch if epoch is not None else CALENDAR_WINDOWS_1900
    if isinstance(value, bool):
        raise ValueError("値を日時に変換できません。")
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    if isinstance(value, time):
        return datetime.combine(date(1899, 12, 30), value)
    if isinstance(value, (int, float)):
        converted = from_excel(float(value), epoch=calendar)
        if isinstance(converted, datetime):
            return converted
        if isinstance(converted, date):
            return datetime.combine(converted, time.min)
        if isinstance(converted, time):
            return datetime.combine(date(1899, 12, 30), converted)
        raise ValueError("値を日時に変換できません。")
    if isinstance(value, str):
        number = _try_parse_number(value)
        if number is not None:
            return _to_datetime(number, epoch=epoch)
        return _parse_datetime_string(value)
    raise ValueError("値を日時に変換できません。")


def _parse_datetime_string(text: str) -> datetime:
    """日付・時刻文字列を解釈する。"""
    stripped = text.strip()
    for pattern in _DATE_STRING_FORMATS:
        try:
            return datetime.strptime(stripped, pattern)
        except ValueError:
            continue
    raise ValueError(f"値「{stripped}」を日時に変換できません。")


def _try_parse_number(text: str) -> float | None:
    """数値文字列なら float、それ以外は None。"""
    stripped = text.strip().replace(",", "")
    if not stripped:
        return None
    try:
        return float(stripped)
    except ValueError:
        return None


def _serial_text(value: float) -> str:
    """整数日は小数なし、それ以外は必要桁の数字。"""
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    text = f"{value:.10f}".rstrip("0").rstrip(".")
    return text


def column_letter(index: int) -> str:
    """1 始まりの列番号 → Excel の列記号（1 → A、27 → AA。openpyxl の get_column_letter と同じ）。"""
    if not 1 <= index <= 18278:
        raise ValueError(f"Invalid column index {index}")
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters
