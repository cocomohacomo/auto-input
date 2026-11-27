"""キー名の一覧（コマンド・開始ホットキー・キー送信で共通）。

どこでキー名を読むときも、この表だけを見る。
- コマンド:       [Tab] / [Ctrl+PgUp] / ^c など（nav_parse）
- 開始ホットキー: Ctrl+Shift+I など（trigger_parse）
- 送信:           名前 → 仮想キーコード（win_keyboard）

名前は大文字小文字を区別しない。別名は読むときだけ受け付け、書き出すときは
正式名（label）に直す。
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class KeyName:
    """1 つのキー。"""

    name: str  # 内部名（小文字）。トークンに使う
    label: str  # 表示・保存に使う正式名
    vk: int  # Windows の仮想キーコード
    extended: bool = False  # SendInput で KEYEVENTF_EXTENDEDKEY を付けるか
    aliases: tuple[str, ...] = ()


# 名前で書くキー（英数字・F キー以外）。並び順は候補一覧の並び順。
NAMED_KEYS: tuple[KeyName, ...] = (
    KeyName("tab", "Tab", 0x09),
    KeyName("space", "Space", 0x20),
    KeyName("enter", "Enter", 0x0D, aliases=("return",)),
    KeyName("up", "Up", 0x26, extended=True),
    KeyName("down", "Down", 0x28, extended=True),
    KeyName("left", "Left", 0x25, extended=True),
    KeyName("right", "Right", 0x27, extended=True),
    KeyName("esc", "Esc", 0x1B, aliases=("escape",)),
    KeyName("home", "Home", 0x24, extended=True),
    KeyName("end", "End", 0x23, extended=True),
    KeyName("prtsc", "PrtSc", 0x2C, extended=True, aliases=("printscreen",)),
    KeyName("backspace", "Backspace", 0x08, aliases=("bksp",)),
    KeyName("delete", "Delete", 0x2E, extended=True, aliases=("del",)),
    KeyName("pageup", "PageUp", 0x21, extended=True, aliases=("pgup",)),
    KeyName("pagedown", "PageDown", 0x22, extended=True, aliases=("pgdn",)),
    KeyName("insert", "Insert", 0x2D, extended=True, aliases=("ins",)),
)

# 修飾キー。vk は左側のキー（押したままにするときに使う）。
MODIFIER_KEYS: tuple[KeyName, ...] = (
    KeyName("ctrl", "Ctrl", 0xA2, aliases=("control",)),
    KeyName("alt", "Alt", 0xA4),
    KeyName("shift", "Shift", 0xA0),
    KeyName("win", "Win", 0x5B, extended=True, aliases=("windows",)),
)

VK_F1 = 0x70
FUNCTION_KEY_COUNT = 12
_F_KEY_RE = re.compile(r"f(\d{1,2})", re.IGNORECASE)


def _index(keys: tuple[KeyName, ...]) -> dict[str, KeyName]:
    table: dict[str, KeyName] = {}
    for key in keys:
        for spelling in (key.name, *key.aliases):
            table[spelling.casefold()] = key
    return table


_NAMED = _index(NAMED_KEYS)
_MODIFIERS = _index(MODIFIER_KEYS)


def function_key(number: int) -> KeyName | None:
    """F1〜F12。"""
    if 1 <= number <= FUNCTION_KEY_COUNT:
        return KeyName(f"f{number}", f"F{number}", VK_F1 + number - 1)
    return None


def character_key(char: str) -> KeyName | None:
    """半角英数 1 文字のキー。全角・かな・記号は対象外。"""
    if len(char) == 1 and char.isascii() and char.isalnum():
        return KeyName(char.casefold(), char.upper(), ord(char.upper()))
    return None


def lookup_key(text: str) -> KeyName | None:
    """名前・別名・F キー・英数 1 文字からキーを返す（修飾キーは含めない）。"""
    spelling = text.strip()
    if not spelling:
        return None
    named = _NAMED.get(spelling.casefold())
    if named is not None:
        return named
    match = _F_KEY_RE.fullmatch(spelling)
    if match:
        return function_key(int(match.group(1)))
    return character_key(spelling)


def lookup_modifier(text: str) -> KeyName | None:
    """修飾キー名（別名を含む）からキーを返す。"""
    return _MODIFIERS.get(text.strip().casefold())


def key_from_vk(vk: int) -> KeyName | None:
    """仮想キーコードからキーを返す（修飾キー以外）。"""
    for key in NAMED_KEYS:
        if key.vk == vk:
            return key
    if VK_F1 <= vk < VK_F1 + FUNCTION_KEY_COUNT:
        return function_key(vk - VK_F1 + 1)
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return character_key(chr(vk))
    return None


def named_key_spellings() -> list[tuple[str, str]]:
    """(書き方, 内部名) の一覧。別名を含む（キー名の読み取り用）。"""
    pairs: list[tuple[str, str]] = []
    for key in NAMED_KEYS:
        for spelling in (key.name, *key.aliases):
            pairs.append((spelling.casefold(), key.name))
    return pairs


def modifier_spellings() -> dict[str, str]:
    """修飾キーの書き方 → 内部名。"""
    return {
        spelling.casefold(): key.name
        for key in MODIFIER_KEYS
        for spelling in (key.name, *key.aliases)
    }


def display_labels() -> dict[str, str]:
    """内部名 → 正式名（名前で書くキーと修飾キー）。"""
    labels = {key.name: key.label for key in NAMED_KEYS}
    labels.update({key.name: key.label for key in MODIFIER_KEYS})
    return labels
