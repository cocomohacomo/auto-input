"""現在日時の書式展開。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

# 長い指定子を先に照合する（Excel 風 + 日付("00")）。
_SPECIFIERS: tuple[tuple[str, Callable[[datetime], str]], ...] = (
    ("yyyy", lambda when: f"{when.year:04d}"),
    ("yy", lambda when: f"{when.year % 100:02d}"),
    ("MM", lambda when: f"{when.month:02d}"),
    ("dd", lambda when: f"{when.day:02d}"),
    ("HH", lambda when: f"{when.hour:02d}"),
    ("hh", lambda when: f"{when.hour % 12 or 12:02d}"),
    ("mm", lambda when: f"{when.minute:02d}"),
    ("ss", lambda when: f"{when.second:02d}"),
    ("00", lambda when: f"{when.day:02d}"),
    ("M", lambda when: str(when.month)),
    ("d", lambda when: str(when.day)),
    ("H", lambda when: str(when.hour)),
)

# 和暦（元号）。開始日・正式名・略字・ローマ字。
_ERAS: tuple[tuple[datetime, str, str, str], ...] = (
    (datetime(2019, 5, 1), "令和", "令", "R"),
    (datetime(1989, 1, 8), "平成", "平", "H"),
    (datetime(1926, 12, 25), "昭和", "昭", "S"),
    (datetime(1912, 7, 30), "大正", "大", "T"),
    (datetime(1868, 10, 23), "明治", "明", "M"),
)


def _era(when: datetime) -> tuple[datetime, str, str, str]:
    for era in _ERAS:
        if when >= era[0]:
            return era
    raise ValueError("明治より前の日付は和暦にできません")


def _era_year(when: datetime) -> int:
    return when.year - _era(when)[0].year + 1


# 和暦の指定子（Excel と同じ。ggg=令和 gg=令 g=R ee=08 e=8）。
# 以前の書式の中の e / g の文字を変えないよう、書式に g を含むときだけ使う。
_ERA_SPECIFIERS: tuple[tuple[str, Callable[[datetime], str]], ...] = (
    ("ggg", lambda when: _era(when)[1]),
    ("gg", lambda when: _era(when)[2]),
    ("g", lambda when: _era(when)[3]),
    ("ee", lambda when: f"{_era_year(when):02d}"),
    ("e", lambda when: str(_era_year(when))),
)


def _specifiers_for(pattern: str) -> tuple[tuple[str, Callable[[datetime], str]], ...]:
    if "g" in pattern:
        return _ERA_SPECIFIERS + _SPECIFIERS
    return _SPECIFIERS


# 旧版でシート欄の書式なし [Now] が意味していた書式（日の 2 桁）。読込時の書き換えに使う。
LEGACY_SHEET_NOW_FORMAT = "00"
# 単独 [Now] 用。yyyy=年, MM=月, dd=日, HH=0-23時, mm=分。
STANDALONE_NOW_FORMAT = "yyyy/MM/dd HH:mm"
MAX_NOW_FORMAT_LEN = 64
_INVALID_FORMAT_CHARS = frozenset("[]")


def local_now() -> datetime:
    """ローカル現在日時を返す（テストでパッチ可能）。"""
    return datetime.now()


def is_valid_now_format(pattern: str) -> bool:
    """[Now:書式] として使える書式か。"""
    text = pattern.strip()
    if not text or len(text) > MAX_NOW_FORMAT_LEN:
        return False
    if any(char in _INVALID_FORMAT_CHARS for char in text):
        return False
    return _has_specifier(text)


def format_now(
    pattern: str,
    when: datetime | None = None,
) -> str:
    """書式に従い日時文字列を返す。"""
    moment = when if when is not None else local_now()
    parts: list[str] = []
    index = 0
    specifiers = _specifiers_for(pattern)
    while index < len(pattern):
        matched = False
        for spec, renderer in specifiers:
            if pattern.startswith(spec, index):
                parts.append(renderer(moment))
                index += len(spec)
                matched = True
                break
        if not matched:
            parts.append(pattern[index])
            index += 1
    return "".join(parts)


def _has_specifier(pattern: str) -> bool:
    """書式に日時指定子が 1 つ以上含まれるか。"""
    index = 0
    found = False
    specifiers = _specifiers_for(pattern)
    while index < len(pattern):
        matched = False
        for spec, _renderer in specifiers:
            if pattern.startswith(spec, index):
                found = True
                index += len(spec)
                matched = True
                break
        if not matched:
            index += 1
    return found
