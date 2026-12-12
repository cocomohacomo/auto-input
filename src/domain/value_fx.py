"""値コマンドの整形オプション（日付の書式・前後・全角半角・数字だけなど）。

[Table:3,date=yyyyMMdd] / [Table:2,digits] / [Now:yyyy/MM/dd,+1d] / ["ｶﾅ",full] のように、
値コマンドの欄に書く。内部トークンでは 1 つの部品（fx=<符号化した並び>）として持ち、
送る直前に apply_fx で値へ当てる。

- 日付の操作（date=書式・+1d などの前後・monthend / monthstart）が先、
  文字の整形（half / full / digits / trim / nospace / comma / pad=N）が後。
  文字の整形は書いた順に当てる。
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from datetime import datetime, timedelta
from urllib.parse import quote, unquote

from src.domain.now_format import format_now, is_valid_now_format

FX_PART_PREFIX = "fx="

TEXT_FILTERS = frozenset({"half", "full", "digits", "trim", "nospace", "comma"})
MONTH_EDGES = frozenset({"monthend", "monthstart"})
MAX_PAD = 30
MAX_SHIFT = 9999

_SHIFT_RE = re.compile(r"^([+-])\s*(\d{1,4})\s*([dwmy])$", re.IGNORECASE)
_PAD_RE = re.compile(r"^pad\s*=\s*(\d{1,2})$", re.IGNORECASE)
_DATE_FMT_RE = re.compile(r"^date\s*=\s*(.+)$", re.IGNORECASE | re.DOTALL)

# 値の型ごとの、date= が無いときの書式（日付の操作をしたとき）。
DEFAULT_DATE_FORMATS = {
    "date": "yyyy/MM/dd",
    "datetime": "yyyy/MM/dd HH:mm:ss",
    "time": "HH:mm:ss",
}

_DATETIME_PARSE_FORMATS = (
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y-%m-%d %H:%M",
    "%Y/%m/%d",
    "%Y-%m-%d",
    "%Y%m%d",
)


def parse_fx_word(word: str) -> str | None:
    """欄の 1 語を整形オプションの正式形にする。オプションでなければ None。"""
    text = word.strip()
    folded = text.casefold()
    if folded in TEXT_FILTERS or folded in MONTH_EDGES:
        return folded
    match = _SHIFT_RE.match(text)
    if match:
        sign, amount, unit = match.groups()
        if int(amount) > MAX_SHIFT:
            return None
        return f"{sign}{int(amount)}{unit.casefold()}"
    match = _PAD_RE.match(text)
    if match:
        width = int(match.group(1))
        return f"pad={width}" if 1 <= width <= MAX_PAD else None
    match = _DATE_FMT_RE.match(text)
    if match:
        fmt = match.group(1).strip()
        return f"date={fmt}" if is_valid_now_format(fmt) else None
    return None


def looks_like_fx_word(word: str) -> bool:
    """オプションのつもりで書いたらしい語か（書き間違いの説明に使う）。"""
    folded = word.strip().casefold()
    if re.match(r"^[+-]\s*\d", folded):
        return True
    return folded.startswith(("date=", "pad=")) or folded in TEXT_FILTERS | MONTH_EDGES


def is_date_op(item: str) -> bool:
    return item.startswith("date=") or item in MONTH_EDGES or bool(_SHIFT_RE.match(item))


def has_date_ops(fx: tuple[str, ...]) -> bool:
    return any(is_date_op(item) for item in fx)


def date_format_of(fx: tuple[str, ...]) -> str | None:
    for item in fx:
        if item.startswith("date="):
            return item[len("date=") :]
    return None


def fx_conflict(fx: tuple[str, ...]) -> str | None:
    """同じ並びの中の矛盾。問題なければ None。"""
    if sum(1 for item in fx if item.startswith("date=")) > 1:
        return "date= は 1 つだけ書けます"
    if "half" in fx and "full" in fx:
        return "half と full は一緒に書けません"
    if sum(1 for item in fx if item.startswith("pad=")) > 1:
        return "pad= は 1 つだけ書けます"
    return None


def encode_fx(fx: tuple[str, ...]) -> str:
    """内部トークンの部品（fx=…）。: と , を含まないよう符号化する。"""
    return FX_PART_PREFIX + quote("\x1f".join(fx), safe="")


def decode_fx(part: str) -> tuple[str, ...]:
    if not part.startswith(FX_PART_PREFIX):
        return ()
    body = unquote(part[len(FX_PART_PREFIX) :])
    return tuple(item for item in body.split("\x1f") if item)


def format_fx_suffix(fx: tuple[str, ...]) -> str:
    """表示用の接尾辞（,half,pad=7 など）。"""
    return "".join(f",{item}" for item in fx)


# ---------------------------------------------------------------- 実行時の変換


def apply_date_ops(moment: datetime, fx: tuple[str, ...]) -> datetime:
    """日付の前後・月初・月末を書いた順に当てる。"""
    for item in fx:
        if item == "monthend":
            last = calendar.monthrange(moment.year, moment.month)[1]
            moment = moment.replace(day=last)
            continue
        if item == "monthstart":
            moment = moment.replace(day=1)
            continue
        match = _SHIFT_RE.match(item)
        if not match:
            continue
        sign, amount, unit = match.groups()
        count = int(amount) * (-1 if sign == "-" else 1)
        unit = unit.casefold()
        try:
            if unit == "d":
                moment = moment + timedelta(days=count)
            elif unit == "w":
                moment = moment + timedelta(weeks=count)
            elif unit == "m":
                moment = _add_months(moment, count)
            else:
                moment = _add_months(moment, count * 12)
        except OverflowError as exc:
            raise ValueError("日付の前後が範囲を超えました") from exc
    return moment


def _add_months(moment: datetime, months: int) -> datetime:
    index = moment.year * 12 + (moment.month - 1) + months
    year, month = divmod(index, 12)
    if year < 1 or year > 9999:
        raise ValueError("日付の前後が範囲を超えました")
    day = min(moment.day, calendar.monthrange(year, month + 1)[1])
    return moment.replace(year=year, month=month + 1, day=day)


def parse_datetime_text(value: str) -> datetime:
    text = value.strip()
    for fmt in _DATETIME_PARSE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"値「{_short(value)}」を日付として読めません")


def apply_text_filters(value: str, fx: tuple[str, ...]) -> str:
    """文字の整形を書いた順に当てる。"""
    for item in fx:
        if item == "half":
            value = to_halfwidth(value)
        elif item == "full":
            value = to_fullwidth(value)
        elif item == "digits":
            value = "".join(ch for ch in to_halfwidth(value) if "0" <= ch <= "9")
        elif item == "trim":
            value = value.strip(" \t\r\n　")
        elif item == "nospace":
            value = re.sub(r"[ \t　]", "", value)
        elif item == "comma":
            value = _with_commas(value)
        elif item.startswith("pad="):
            width = int(item[len("pad=") :])
            sign = value[:1] if value[:1] in ("+", "-") else ""
            digits = value[1:] if sign else value
            value = sign + digits.rjust(max(0, width - len(sign)), "0")
    return value


def apply_fx_to_text(value: str, fx: tuple[str, ...], *, kind: str = "date") -> str:
    """文字の値へ整形を当てる。日付の操作があれば日付として読み、書式に従って書き直す。"""
    if not fx:
        return value
    if has_date_ops(fx) and value.strip():
        moment = apply_date_ops(parse_datetime_text(value), fx)
        fmt = date_format_of(fx) or DEFAULT_DATE_FORMATS.get(kind, DEFAULT_DATE_FORMATS["date"])
        value = format_now(fmt, moment)
    return apply_text_filters(value, fx)


def apply_fx_to_moment(moment: datetime, fmt: str, fx: tuple[str, ...]) -> str:
    """[Now] の日時へ整形を当てる。"""
    value = format_now(fmt, apply_date_ops(moment, fx))
    return apply_text_filters(value, fx)


def _with_commas(value: str) -> str:
    text = to_halfwidth(value).strip().replace(",", "")
    match = re.fullmatch(r"([+-]?)(\d+)(\.\d+)?", text)
    if not match:
        raise ValueError(f"値「{_short(value)}」を数値として読めないため、comma を当てられません")
    sign, whole, frac = match.groups()
    # int() は桁数上限に達するため、長い番号も文字列のまま3桁区切りにする。
    whole = whole.lstrip("0") or "0"
    grouped = re.sub(r"\B(?=(\d{3})+(?!\d))", ",", whole)
    return f"{sign}{grouped}{frac or ''}"


def _short(value: str) -> str:
    text = value.strip()
    return text if len(text) <= 20 else text[:20] + "…"


# ------------------------------------------------------------ 全角・半角


def _build_kana_maps() -> tuple[dict[str, str], dict[str, str]]:
    full_to_half: dict[str, str] = {}
    for code in range(0xFF61, 0xFFA0):
        half = chr(code)
        full = unicodedata.normalize("NFKC", half)
        if len(full) == 1 and full not in full_to_half:
            full_to_half[full] = half
    voiced = {"゙": "ﾞ", "゚": "ﾟ"}
    for code in range(0x30A1, 0x30FD):
        full = chr(code)
        if full in full_to_half:
            continue
        decomposed = unicodedata.normalize("NFD", full)
        if len(decomposed) == 2 and decomposed[0] in full_to_half and decomposed[1] in voiced:
            full_to_half[full] = full_to_half[decomposed[0]] + voiced[decomposed[1]]
    return full_to_half, {}


_KANA_FULL_TO_HALF, _ = _build_kana_maps()


def to_halfwidth(value: str) -> str:
    """全角の英数字・記号・空白・カタカナを半角にする。"""
    out: list[str] = []
    for ch in value:
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            out.append(chr(code - 0xFEE0))
        elif ch == "　":
            out.append(" ")
        elif ch in _KANA_FULL_TO_HALF:
            out.append(_KANA_FULL_TO_HALF[ch])
        else:
            out.append(ch)
    return "".join(out)


def to_fullwidth(value: str) -> str:
    """半角の英数字・記号・空白・カタカナを全角にする（濁点は 1 文字にまとめる）。"""
    out: list[str] = []
    kana: list[str] = []

    def flush() -> None:
        if kana:
            out.append(unicodedata.normalize("NFKC", "".join(kana)))
            kana.clear()

    for ch in value:
        code = ord(ch)
        if 0xFF61 <= code <= 0xFF9F:
            kana.append(ch)
            continue
        flush()
        if 0x21 <= code <= 0x7E:
            out.append(chr(code + 0xFEE0))
        elif ch == " ":
            out.append("　")
        else:
            out.append(ch)
    flush()
    return "".join(out)
