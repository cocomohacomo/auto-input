"""キー・押下キー（Ctrl+C、(Ctrl)C、^C など）・待機・文字列の解析。"""

from __future__ import annotations

import re

from src.domain.key_chord import chord_token, is_chord_token, parse_chord_token
from src.domain.nav_parse.constants import (
    ABBREV_TO_TOKEN,
    BRACKET_ONLY_KEY_ALIASES,
    CARET_MODIFIER_CHARS,
    CARET_TO_MOD,
    DELAY_PREFIX,
    F_KEY_PATTERN,
    KEY_ALIASES,
    LEGACY_HOLD_SEP,
    MAX_COMMAND_REPEAT,
    MODIFIER_ALIASES,
    MODIFIER_NAME_ALIASES,
)
from src.domain.nav_parse.tokens import (
    _build_text_token,
    _normalize_legacy_hold_separators,
    data_token_mode,
    is_data_token,
    split_repeat_suffix,
)


def is_clipboard_update_hotkey(token: str) -> bool:
    """評価値をクリップボードから取るトークンか。

    対象は paste の [Table:] / [Data:] と、Ctrl を押したまま最後に
    C / X を押すキー組み合わせ（[Ctrl+C] / [Ctrl+X] / [Ctrl+C*2] 等）。
    [Now] と [CurrentSheet] は送信しても評価値にはしない。
    """
    if is_data_token(token) and data_token_mode(token) == "paste":
        return True
    if is_chord_token(token):
        return parse_chord_token(token).updates_clipboard
    return False


def _escape_quoted_content(content: str) -> str:
    return content.replace("\\", "\\\\").replace('"', '\\"')


def _parse_quoted_string_inner(inner: str) -> str | None:
    """["..."] 形式の文字列トークンを解析する。"""
    stripped = inner.strip()
    if not stripped.startswith('"'):
        return None
    content_chars: list[str] = []
    index = 1
    while index < len(stripped):
        char = stripped[index]
        if char == "\\":
            if index + 1 >= len(stripped):
                return None
            nxt = stripped[index + 1]
            if nxt in ('"', "\\"):
                content_chars.append(nxt)
                index += 2
                continue
            return None
        if char == '"':
            if index + 1 != len(stripped):
                return None
            return _build_text_token("".join(content_chars))
        content_chars.append(char)
        index += 1
    return None


def _parse_delay_token(inner: str) -> str | None:
    match = re.fullmatch(r"(\d+)(?:\(ms\))?", inner, re.IGNORECASE)
    if not match:
        return None
    # 全角数字（[５００]）も受け付け、内部では半角の整数にそろえる。
    return f"{DELAY_PREFIX}{int(match.group(1))}"


def _read_f_key(text: str, start: int) -> tuple[str, int] | None:
    match = F_KEY_PATTERN.match(text, start)
    if not match:
        return None
    return match.group(0).casefold(), match.end() - start


def _read_key_name(
    text: str,
    start: int,
    *,
    allow_abbrev: bool = False,
    allow_letter: bool = False,
) -> tuple[str, int] | None:
    if start >= len(text):
        return None
    f_key = _read_f_key(text, start)
    if f_key is not None:
        return f_key
    for alias, token in KEY_ALIASES:
        if allow_abbrev and alias in BRACKET_ONLY_KEY_ALIASES:
            continue
        end = start + len(alias)
        if text[start:end].casefold() == alias:
            return token, len(alias)
    for alias, token in MODIFIER_NAME_ALIASES:
        end = start + len(alias)
        if text[start:end].casefold() == alias:
            return token, len(alias)
    if allow_abbrev:
        abbrev = ABBREV_TO_TOKEN.get(text[start].casefold())
        if abbrev is not None:
            return abbrev, 1
    if allow_letter:
        char = text[start]
        # キーとして押せるのは半角英数だけ（Q-06）。全角・かな・漢字は ["…"] で送る。
        if char.isascii() and char.isalnum():
            return char.casefold(), 1
    return None


def _parse_caret_modifiers(
    text: str,
    start: int,
    *,
    for_hold_separator: bool = False,
) -> tuple[list[str], int]:
    modifiers: list[str] = []
    index = start
    while index < len(text) and text[index] in CARET_MODIFIER_CHARS:
        if (
            for_hold_separator
            and text[index] == "+"
            and "win" in modifiers
        ):
            break
        name = CARET_TO_MOD[text[index]]
        if name not in modifiers:
            modifiers.append(name)
        index += 1
    return modifiers, index - start


def _parse_key_repeat_at(
    text: str,
    start: int,
    *,
    allow_abbrev: bool = False,
    allow_letter: bool = False,
) -> tuple[str, int, int] | None:
    """start からキー名と任意の *N を読む。"""
    key_result = _read_key_name(
        text,
        start,
        allow_abbrev=allow_abbrev,
        allow_letter=allow_letter,
    )
    if key_result is None:
        return None
    key, key_len = key_result
    pos = start + key_len
    repeat = 1
    if pos < len(text) and text[pos] == "*":
        match = re.match(r"\*(\d+)", text[pos:])
        if not match:
            return None
        repeat = int(match.group(1))
        if repeat < 1 or repeat > MAX_COMMAND_REPEAT:
            return None
        pos += len(match.group(0))
    return key, repeat, pos - start


def _parse_key_with_repeat(
    text: str,
    start: int,
    *,
    allow_abbrev: bool = False,
    allow_letter: bool = False,
) -> tuple[str, int, int] | None:
    """キー名と任意の *N 接尾辞を読み取る（残り文字なし）。"""
    parsed = _parse_key_repeat_at(
        text,
        start,
        allow_abbrev=allow_abbrev,
        allow_letter=allow_letter,
    )
    if parsed is None:
        return None
    key, repeat, consumed = parsed
    if start + consumed != len(text):
        return None
    return key, repeat, consumed


def _build_key_token(key: str, *, repeat: int = 1) -> str:
    """単独キー token。*1 は省略する。"""
    if repeat <= 1:
        return key
    return f"{key}*{repeat}"


def _split_plain_key_token(token: str) -> tuple[str, int]:
    """単独キー token と *N を分解する。対象外は repeat=1。"""
    if not token or ":" in token or "|" in token:
        return token, 1
    return split_repeat_suffix(token)


def key_token_base(token: str) -> str:
    """単独キーの本体名。対象外はそのまま。"""
    base, _repeat = _split_plain_key_token(token)
    return base


def key_token_repeat(token: str) -> int:
    """単独キーの繰り返し回数。対象外は 1。"""
    _base, repeat = _split_plain_key_token(token)
    if repeat > MAX_COMMAND_REPEAT:
        raise ValueError(
            f"繰り返し回数は 1 から {MAX_COMMAND_REPEAT} にしてください。",
        )
    return max(1, repeat)


def _parse_key_label(label: str) -> str | None:
    """ブラケット内キー表示名を内部キー名へ変換する。"""
    stripped = label.strip()
    if not stripped:
        return None
    alias = MODIFIER_ALIASES.get(stripped.casefold())
    if alias is not None:
        return alias
    key_result = _read_key_name(stripped, 0, allow_letter=True)
    if key_result is None:
        return None
    key, key_len = key_result
    if key_len != len(stripped):
        return None
    return key


def _parse_hold_segment_keys(segment: str) -> list[str] | None:
    """Ctrl+Win 形式の長押しキー列を解析する。"""
    parts = [part.strip() for part in segment.split("+") if part.strip()]
    if not parts:
        return None
    keys: list[str] = []
    for part in parts:
        key = _parse_key_label(part)
        if key is None:
            return None
        keys.append(key)
    return keys


def _parse_hold_action_segment_at(
    text: str,
    start: int,
) -> tuple[list[str] | None, int]:
    """action 部分を start から読み取り (keys, consumed) を返す。"""
    index = start
    keys: list[str] = []
    while index < len(text):
        if text[index] == "+":
            index += 1
            if index >= len(text):
                return None, 0
        key_repeat = _parse_key_repeat_at(
            text,
            index,
            allow_letter=True,
        )
        if key_repeat is None:
            break
        key, repeat, consumed = key_repeat
        keys.extend([key] * repeat)
        index += consumed
        if index < len(text) and text[index] == "+":
            continue
        break
    if not keys:
        return None, 0
    return keys, index - start


def _parse_hold_action_segment(action_text: str) -> list[str] | None:
    """Right*2 や Up+Down 形式の action 部分をキー列へ。"""
    trimmed = action_text.strip()
    keys, consumed = _parse_hold_action_segment_at(trimmed, 0)
    if keys is None or consumed != len(trimmed):
        return None
    return keys


def _parse_plus_hold_bracket(inner: str) -> str | None:
    """[Ctrl+Win+Right*2] / [a+b+c] 形式を hold として解析する。"""
    stripped = inner.strip()
    if "+" not in stripped:
        return None
    parts = [part.strip() for part in stripped.split("+") if part.strip()]
    if len(parts) < 2:
        return None
    keys: list[str] = []
    repeat = 1
    for index, part in enumerate(parts):
        if index == len(parts) - 1:
            parsed = _parse_key_with_repeat(part, 0, allow_letter=True)
            if parsed is None:
                return None
            key, repeat, consumed = parsed
            if consumed != len(part):
                return None
            keys.append(key)
        else:
            hold_key = _parse_key_label(part)
            if hold_key is None:
                return None
            keys.append(hold_key)
    hold_keys = keys[:-1]
    action_keys = [keys[-1]] * repeat
    try:
        return chord_token(hold_keys, action_keys)
    except ValueError:
        return None


def _parse_paren_hold_bracket(inner: str) -> str | None:
    """[(Win)+Up] 旧形式を解析する（読込互換）。"""
    text = inner.strip()
    if not text.startswith("("):
        return None
    depth = 0
    close = -1
    for index, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                close = index
                break
    if close < 1 or close + 1 >= len(text) or text[close + 1] != "+":
        return None
    hold_keys = _parse_hold_segment_keys(text[1:close])
    if hold_keys is None:
        return None
    action_keys = _parse_hold_action_segment(text[close + 2 :].strip())
    if not action_keys:
        return None
    try:
        return chord_token(hold_keys, action_keys)
    except ValueError:
        return None


def _parse_legacy_arrow_hold_bracket(inner: str) -> str | None:
    """旧 [Ctrl+Win→Right→Right] 形式を解析する（読込互換）。"""
    text = _normalize_legacy_hold_separators(inner.strip())
    if LEGACY_HOLD_SEP not in text:
        return None
    segments = [
        segment.strip()
        for segment in text.split(LEGACY_HOLD_SEP)
        if segment.strip()
    ]
    if len(segments) < 2:
        return None
    hold_keys = _parse_hold_segment_keys(segments[0])
    if hold_keys is None:
        return None
    action_keys: list[str] = []
    for segment in segments[1:]:
        key = _parse_key_label(segment)
        if key is None:
            return None
        action_keys.append(key)
    try:
        return chord_token(hold_keys, action_keys)
    except ValueError:
        return None


def _parse_explicit_key_bracket(inner: str) -> str | None:
    """[Key:1] / [Key:1*3] / [Key:Tab] を単独キーとして解析する（Q-07）。

    [1] は待機（1ms）なので、数字キーを単独で押すときはこの記法を使う。
    """
    match = re.fullmatch(r"Key:\s*(.+?)\s*", inner, re.IGNORECASE)
    if not match:
        return None
    parsed = _parse_key_with_repeat(match.group(1), 0, allow_letter=True)
    if parsed is None:
        return None
    key, repeat, _consumed = parsed
    return _build_key_token(key, repeat=repeat)


def _parse_standalone_modifier(inner: str) -> str | None:
    """[Shift] 等の修飾キー単体を解析する。"""
    alias = MODIFIER_ALIASES.get(inner.strip().casefold())
    if alias is None:
        return None
    return alias
