"""コマンド行の解析（[…] の振り分け、値コマンド、^ 記法の連続入力）。値コマンドは中に別のコマンドを入れられるので、振り分けと同じモジュールに置く。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.domain.nav_parse.command import Command

from functools import lru_cache

import re

from src.domain.key_chord import chord_token, repeated_chord_token
from src.domain.now_format import LEGACY_SHEET_NOW_FORMAT, is_valid_now_format
from src.domain.nav_parse.actions import parse_action_inner
from src.domain.value_fx import fx_conflict, has_date_ops, looks_like_fx_word, parse_fx_word
from src.domain.nav_parse.constants import (
    CURRENT_ROW_BRACKET_RE,
    DATA_MODES,
    DATA_VALUE_KINDS,
    SEND_MODE_TYPE,
    SEND_MODES,
    CURRENT_SHEET_TOKEN,
    DATA_BRACKET_RE,
    DATA_PREFIX_BODY_RE,
    EXCEL_INVALID_SHEET_CHARS,
    EXCEL_MAX_SHEET_NAME,
    LOOP_COUNT_PREFIX,
    LOOP_END_TOKEN,
    LOOP_ROWS_TOKEN,
    LOOP_UNLIMITED_TOKEN,
    MAX_COMMAND_REPEAT,
    NOW_PREFIX,
    SKIP_PREFIX,
    STOP_TOKEN,
    TABLE_BRACKET_RE,
    TABLE_PREFIX_BODY_RE,
)
from src.domain.nav_parse.cell_ref import is_valid_sheet_name, normalize_cell_address
from src.domain.nav_parse.tokens import (
    EACH_MODES,
    _build_current_row_token,
    _build_data_cell_token,
    _build_data_token,
    _build_table_token,
    _each_key_name,
    _split_mode_and_kind,
    pick_column_qualifiers,
    _take_each,
    is_bare_now_token,
    now_token_format,
    wrap_send_mode,
)
from src.domain.nav_parse.parse_keys import (
    _build_key_token,
    _parse_caret_modifiers,
    _parse_delay_token,
    _parse_explicit_key_bracket,
    _parse_hold_action_segment_at,
    _parse_key_repeat_at,
    _parse_key_with_repeat,
    _parse_legacy_arrow_hold_bracket,
    _parse_paren_hold_bracket,
    _parse_plus_hold_bracket,
    _parse_quoted_string_inner,
    _parse_standalone_modifier,
)
from src.domain.nav_parse.parse_image import _parse_wait_image_bracket_inner
from src.domain.nav_parse.formatting import _parse_image_bracket_inner


_EACH_PART_RE = re.compile(r"each\s*=", re.IGNORECASE)


def _extract_fx(parts: list[str], *, anywhere: bool) -> tuple[list[str], tuple[str, ...], bool]:
    """欄から整形オプション（half・date=… など）を取り出す。(残り, オプション, 正しいか)。

    anywhere: 表の列参照のように、どの位置の欄からでも拾う（項目名は読み捨てるため）。
    それ以外（セル参照）は末尾の、送信方法・値の型・each= と並んだ欄だけを見る。
    """
    fx: list[str] = []
    if anywhere:
        rest: list[str] = []
        for part in parts:
            word = parse_fx_word(part)
            if word is None:
                if looks_like_fx_word(part):
                    return parts, (), False
                rest.append(part)
            else:
                fx.append(word)
    else:
        index = len(parts)
        tail: list[str] = []
        while index > 0:
            part = parts[index - 1]
            word = parse_fx_word(part)
            folded = part.strip().casefold()
            if word is not None:
                fx.insert(0, word)
            elif folded in DATA_MODES or folded in DATA_VALUE_KINDS or _EACH_PART_RE.match(part.strip()):
                tail.insert(0, part)
            else:
                break
            index -= 1
        rest = parts[:index] + tail
    result = tuple(fx)
    return rest, result, fx_conflict(result) is None


def _fx_fits_kind(fx: tuple[str, ...], kind: str) -> bool:
    """日付の操作は、日付として読める値の型にだけ付けられる。"""
    return not has_date_ops(fx) or kind not in ("serial", "text")


def _parse_table_bracket_inner(inner: str) -> str | None:
    """[Table:N] 列形式。セル参照にはしない。"""
    match = TABLE_BRACKET_RE.match(inner)
    if not match:
        return None
    data_id = int(match.group(1))
    if data_id < 1:
        return None
    tail = (match.group(2) or "").strip()
    if not tail:
        return _build_table_token(data_id)
    parts = [part.strip() for part in tail.split(",") if part.strip()]
    parts, fx, fx_ok = _extract_fx(parts, anywhere=True)
    parts, each, each_ok = _take_each(parts)
    _remaining, mode, kind, conflict = pick_column_qualifiers(parts)
    if conflict or not each_ok or (each is not None and mode not in EACH_MODES):
        return None
    if not fx_ok or not _fx_fits_kind(fx, kind):
        return None
    return _build_table_token(data_id, mode=mode, kind=kind, each=each, fx=fx)


def _parse_data_column_bracket(inner: str) -> str | None:
    """旧 [Data:N] 列形式。整数+A1 番地はセル参照へ譲る。"""
    match = DATA_BRACKET_RE.match(inner)
    if not match:
        return None
    data_id = int(match.group(1))
    if data_id < 1:
        return None
    tail = (match.group(2) or "").strip()
    if not tail:
        return _build_data_token(data_id)
    parts = [part.strip() for part in tail.split(",") if part.strip()]
    parts, fx, fx_ok = _extract_fx(parts, anywhere=True)
    parts, each, each_ok = _take_each(parts)
    remaining, mode, kind, conflict = pick_column_qualifiers(parts)
    if conflict or not each_ok or (each is not None and mode not in EACH_MODES):
        return None
    if not fx_ok or not _fx_fits_kind(fx, kind):
        return None
    if not remaining:
        return _build_data_token(data_id, mode=mode, kind=kind, each=each, fx=fx)
    if normalize_cell_address(remaining[-1]) is not None:
        return None
    return _build_data_token(data_id, mode=mode, kind=kind, each=each, fx=fx)


def _parse_data_cell_bracket(inner: str) -> str | None:
    match = DATA_PREFIX_BODY_RE.match(inner)
    if not match:
        return None
    body = match.group(1).strip()
    if not body:
        return None
    parts = _split_top_level_commas(body)
    if parts is None or any(not part for part in parts):
        return None
    if len(parts) < 2:
        return None
    parts, fx, fx_ok = _extract_fx(parts, anywhere=False)
    parts, each, each_ok = _take_each(parts)
    remaining, mode, kind = _split_mode_and_kind(parts)
    if not each_ok or (each is not None and mode not in EACH_MODES):
        return None
    if not fx_ok or not _fx_fits_kind(fx, kind):
        return None
    if len(remaining) < 2:
        return None
    address = normalize_cell_address(remaining[-1])
    if address is None:
        return None
    sheet_raw = ",".join(remaining[:-1]).strip()
    sheet = _parse_sheet_field(sheet_raw)
    if sheet is None:
        return None
    return _build_data_cell_token(
        sheet,
        address,
        each=each,
        mode=mode,
        kind=kind,
        fx=fx,
    )


def _parse_sheet_field(sheet_raw: str) -> str | None:
    """シート欄を固定名または動的トークンとして解釈する。"""
    now_token = _parse_now_sheet_field(sheet_raw)
    if now_token is not None:
        return now_token
    current = _parse_current_sheet_sheet_field(sheet_raw)
    if current is not None:
        return current
    if sheet_raw.strip().casefold() == "now":
        # 書式なしの Now は [Now] と同じ扱い（書式が必要）。シート名「Now」とは読まない。
        return None
    if is_valid_sheet_name(sheet_raw):
        return sheet_raw
    return None


def _parse_now_sheet_field(sheet_raw: str) -> str | None:
    """[Now:00] / Now:00 を内部 now トークンへ変換する。

    入れ子は値を作るだけで送らないので、送信モード付き（[Now:00,key]）は受け付けない。
    """
    text = sheet_raw.strip()
    inner = text[1:-1] if text.startswith("[") and text.endswith("]") else text
    if _SEND_MODE_SUFFIX_RE.match(inner):
        return None
    token = _parse_now_bracket_inner(inner)
    if token is None:
        return None
    # [Now] の意味は 1 つ（yyyy/MM/dd HH:mm）。シート名には使えないので書式を必須にする。
    if is_bare_now_token(token):
        return None
    if now_sheet_format_error(now_token_format(token)) is not None:
        return None
    return token


def now_sheet_format_error(fmt: str) -> str | None:
    """シート名を作る [Now:書式] として使えないときの説明。使えるときは None。

    指定子（yyyy / MM / dd …）は数字だけを出すので、シート名に使えない文字は
    書式に書いた文字そのもの。展開後の長さも Excel の上限（31 文字）を超えないか見る。
    """
    from src.domain.now_format import format_now

    bad = sorted({char for char in fmt if char in EXCEL_INVALID_SHEET_CHARS})
    if bad:
        shown = " ".join(bad)
        return (
            f"[Now:{fmt}] はシート名に使えない文字（{shown}）を含みます。"
            "シート名にできる書式にしてください（例: [Now:00]、[Now:MMdd]、[Now:yyyy-MM]）。"
        )
    from datetime import datetime

    longest = format_now(fmt, datetime(2000, 12, 31, 23, 59, 59))
    if len(longest) > EXCEL_MAX_SHEET_NAME:
        return f"[Now:{fmt}] で作るシート名が {EXCEL_MAX_SHEET_NAME} 文字を超えます。"
    return None


_LEGACY_BARE_SHEET_NOW_RE = re.compile(
    r"\[(\s*Data\s*:\s*)(?:\[\s*Now\s*\]|Now)(\s*,)",
    re.IGNORECASE,
)


def upgrade_legacy_notation(line: str) -> str:
    """保存済みの旧記法を、同じ意味の現在の記法へ書き換える（読込時に使う）。

    - シート欄の書式なし [Now]（[Data:[Now],A2] / [Data:Now,A2]）は、旧版では
      日の 2 桁を意味していた → [Data:[Now:00],A2]
    - [Repeat:N] / [EndRepeat] は解析時に [Loop:N] / [EndLoop] として受け、
      正規化（format）で書き出す。文字列リテラル内は触らない。
    """
    return _LEGACY_BARE_SHEET_NOW_RE.sub(
        lambda m: f"[{m.group(1)}[Now:{LEGACY_SHEET_NOW_FORMAT}]{m.group(2)}",
        line,
    )


def _parse_current_sheet_sheet_field(sheet_raw: str) -> str | None:
    """[CurrentSheet] / CurrentSheet を内部トークンへ変換する。"""
    text = sheet_raw.strip()
    if text.startswith("[") and text.endswith("]"):
        return _parse_current_sheet_bracket_inner(text[1:-1])
    return _parse_current_sheet_bracket_inner(text)


def _parse_now_bracket_inner(
    inner: str,
    *,
    bare_format: str = "",
) -> str | None:
    """[Now] / [Now:yyyyMMdd] を now:書式 にする。

    書式の省略は空書式（実行時 STANDALONE_NOW_FORMAT = yyyy/MM/dd HH:mm）。
    """
    stripped = inner.strip()
    match = re.fullmatch(r"Now(?::(.*))?", stripped, re.IGNORECASE)
    if not match:
        return None
    fmt = match.group(1)
    if fmt is None:
        return f"{NOW_PREFIX}{bare_format}"
    fmt = fmt.strip()
    if not is_valid_now_format(fmt):
        return None
    # 末尾の ,+1d や ,paste は書式ではなく指定（書き間違いを書式の文字として送らない）。
    if any(
        looks_like_fx_word(part) or part.strip().casefold() in SEND_MODES
        for part in fmt.split(",")[1:]
    ):
        return None
    return f"{NOW_PREFIX}{fmt}"


def _parse_current_sheet_bracket_inner(inner: str) -> str | None:
    """[CurrentSheet] を currentsheet にする。"""
    stripped = inner.strip()
    if stripped.casefold() != "currentsheet":
        return None
    return CURRENT_SHEET_TOKEN


def _parse_current_row_bracket_inner(inner: str) -> str | None:
    """[CurrentRowUp:N] / Down / Set を内部トークンにする。"""
    match = CURRENT_ROW_BRACKET_RE.fullmatch(inner.strip())
    if not match:
        return None
    amount = int(match.group(2))
    if amount < 1:
        return None
    return _build_current_row_token(match.group(1), amount)


def _parse_current_row_field(field: str) -> str | None:
    """入れ子／素の CurrentRow* 欄を解釈する。"""
    text = field.strip()
    if text.startswith("[") and text.endswith("]"):
        return _parse_current_row_bracket_inner(text[1:-1])
    return _parse_current_row_bracket_inner(text)


def _parse_table_bracket_tokens(inner: str) -> list[str] | None:
    """[Table:[CurrentRow*:N]] / 列付き入れ子をトークン列にする。

    通常の [Table:N] は None（既存パーサへ委譲）。
    """
    match = TABLE_PREFIX_BODY_RE.match(inner.strip())
    if not match:
        return None
    body = match.group(1).strip()
    if not body:
        return None
    parts = _split_top_level_commas(body)
    if parts is None or not parts or any(not part for part in parts):
        return None
    row_token = _parse_current_row_field(parts[0])
    if row_token is None:
        return None
    tokens = [row_token]
    if len(parts) == 1:
        return tokens
    col_inner = f"Table:{','.join(parts[1:])}"
    col_token = _parse_table_bracket_inner(col_inner)
    if col_token is None:
        return None
    tokens.append(col_token)
    return tokens


def _parse_data_bracket_inner(inner: str) -> str | None:
    stripped = inner.strip()
    table = _parse_table_bracket_inner(stripped)
    if table is not None:
        return table
    column = _parse_data_column_bracket(stripped)
    if column is not None:
        return column
    return _parse_data_cell_bracket(stripped)


def _iter_top_level_brackets(
    text: str,
) -> list[tuple[int, int, str]] | None:
    """トップレベル [inner] の (start, end, inner)。不正なら None。"""
    spans: list[tuple[int, int, str]] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "]":
            return None
        if char != "[":
            index += 1
            continue
        start = index
        depth = 1
        index += 1
        inner_start = index
        while index < length and depth:
            current = text[index]
            if current == "[":
                depth += 1
            elif current == "]":
                depth -= 1
            index += 1
        if depth != 0:
            return None
        spans.append((start, index, text[inner_start : index - 1]))
    return spans


def _split_top_level_commas(text: str) -> list[str] | None:
    """入れ子括弧を壊さずカンマ分割する。"""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for char in text:
        if char == "[":
            depth += 1
            buf.append(char)
            continue
        if char == "]":
            if depth == 0:
                return None
            depth -= 1
            buf.append(char)
            continue
        if char == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
            continue
        buf.append(char)
    if depth != 0:
        return None
    parts.append("".join(buf).strip())
    return parts


_SEND_MODE_SUFFIX_RE = re.compile(
    r"^(?P<head>.*),\s*(?P<mode>paste|type|key)"
    r"(?:\s*,\s*each\s*=\s*(?P<each>[^,]*?))?\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _peel_text_qualifiers(
    inner: str,
) -> tuple[str, str | None, str | None, bool, tuple[str, ...]] | None:
    """末尾の ,paste / ,each=Tab / ,half などを剥がす。何も剥がせなければ None。

    (先頭, 送信方法, each のキー名, 正しいか, 整形オプション)。
    """
    head = inner.strip()
    mode: str | None = None
    each_raw: str | None = None
    fx: list[str] = []
    ok = True
    peeled = False
    while True:
        cut = head.rfind(",")
        if cut < 0:
            break
        tail = head[cut + 1 :].strip()
        folded = tail.casefold()
        word = parse_fx_word(tail)
        if folded in SEND_MODES:
            ok = ok and mode is None
            mode = mode or folded
        elif _EACH_PART_RE.match(tail):
            ok = ok and each_raw is None
            each_raw = tail.split("=", 1)[1].strip()
        elif word is not None:
            fx.insert(0, word)
        elif looks_like_fx_word(tail):
            ok = False
        else:
            break
        peeled = True
        head = head[:cut].rstrip()
    if not peeled:
        return None
    each = None
    if each_raw is not None:
        each = _each_key_name(each_raw)
        ok = ok and each is not None and mode in EACH_MODES
    result = tuple(fx)
    ok = ok and fx_conflict(result) is None
    return head, mode, each, ok, result


def _parse_join_inner(inner: str) -> str | None:
    """[Join:"{1} {2}"] → join:テンプレート（送信方法なしの形）。"""
    from src.domain.nav_parse.actions import split_action_args
    from src.domain.nav_parse.tokens import JOIN_PREFIX, join_columns

    match = re.fullmatch(r"Join:(.*)", inner.strip(), re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    args = split_action_args(match.group(1))
    if args is None or len(args) != 1 or not match.group(1).strip().startswith('"'):
        return None
    template = args[0]
    columns = join_columns(template)
    if not columns or any(not 1 <= number <= 16384 for number in columns) or len(template) > 500:
        return None
    return f"{JOIN_PREFIX}{template}"


def _parse_generated_text_with_mode(inner: str) -> str | None:
    """["文字列",key] / [Now:書式,paste] / [CurrentSheet,key] を解析する。

    送信モードはトップレベルの値コマンドにだけ付けられる（入れ子のシート欄には付けない）。
    """
    peeled = _peel_text_qualifiers(inner)
    if peeled is None:
        return None
    head, mode, each, ok, fx = peeled
    if not ok:
        return None
    now_base = _parse_now_bracket_inner(head)
    join_base = _parse_join_inner(head)
    base = (
        _parse_quoted_string_inner(head)
        or now_base
        or _parse_current_sheet_bracket_inner(head)
        or join_base
    )
    if base is None:
        return None
    if join_base is not None and mode is None:
        mode = "paste"  # 表の値と同じく、つなげた値も既定は貼り付け
    if has_date_ops(fx):
        # 日付の前後は [Now] だけ。[Now] の書式は [Now:書式] に書くので date= は使わない。
        if now_base is None or any(item.startswith("date=") for item in fx):
            return None
    return wrap_send_mode(base, mode or SEND_MODE_TYPE, each=each, fx=fx)


def _parse_bracket_inner(inner: str) -> str | None:
    delay = _parse_delay_token(inner)
    if delay is not None:
        return delay
    quoted = _parse_quoted_string_inner(inner)
    if quoted is not None:
        return quoted
    with_mode = _parse_generated_text_with_mode(inner)
    if with_mode is not None:
        return with_mode
    join = _parse_join_inner(inner)
    if join is not None:
        return wrap_send_mode(join, "paste")
    now_token = _parse_now_bracket_inner(inner)
    if now_token is not None:
        return now_token
    current_sheet = _parse_current_sheet_bracket_inner(inner)
    if current_sheet is not None:
        return current_sheet
    current_row = _parse_current_row_bracket_inner(inner)
    if current_row is not None:
        return current_row
    action = parse_action_inner(inner)
    if action is not None:
        return action
    stripped = inner.strip()
    if stripped.casefold() == "stop":
        return STOP_TOKEN
    loop_rows = re.fullmatch(r"LoopRows(?::\s*empty\s*=\s*(\d{1,5}))?", stripped, re.IGNORECASE)
    if loop_rows:
        if loop_rows.group(1) is None:
            return LOOP_ROWS_TOKEN
        column = int(loop_rows.group(1))
        if not 1 <= column <= 16384:
            return None
        return f"{LOOP_ROWS_TOKEN}:empty={column}"
    if stripped.casefold() == "loop":
        return LOOP_UNLIMITED_TOKEN
    loop_match = re.fullmatch(
        r"(?:Loop|Repeat):(\d+)",
        stripped,
        re.IGNORECASE,
    )
    if loop_match:
        count = int(loop_match.group(1))
        if count > MAX_COMMAND_REPEAT:
            return None
        return f"{LOOP_COUNT_PREFIX}{count}"
    if stripped.casefold() in (
        "endloop",
        "/endloop",
        "endrepeat",
        "/endrepeat",
    ):
        return LOOP_END_TOKEN
    skip_match = re.fullmatch(r"Skip:(\d+)", stripped, re.IGNORECASE)
    if skip_match:
        flow = int(skip_match.group(1))
        if flow < 1:
            return None
        return f"{SKIP_PREFIX}{flow}"
    wait_image = _parse_wait_image_bracket_inner(inner)
    if wait_image is not None:
        return wait_image
    image = _parse_image_bracket_inner(inner)
    if image is not None:
        return image
    data = _parse_data_bracket_inner(inner)
    if data is not None:
        return data
    if not stripped:
        return None
    hold = _parse_paren_hold_bracket(stripped)
    if hold is None:
        hold = _parse_legacy_arrow_hold_bracket(stripped)
    if hold is not None:
        return hold
    standalone = _parse_standalone_modifier(stripped)
    if standalone is not None:
        return standalone
    explicit_key = _parse_explicit_key_bracket(stripped)
    if explicit_key is not None:
        return explicit_key
    if "+" in stripped:
        plus_hold = _parse_plus_hold_bracket(stripped)
        if plus_hold is not None:
            return plus_hold
    modifiers, consumed = _parse_caret_modifiers(stripped, 0)
    key_start = consumed
    if key_start < len(stripped):
        key_repeat = _parse_key_with_repeat(
            stripped,
            key_start,
            allow_letter=True,
        )
        if key_repeat is None:
            return None
        key, repeat, _ = key_repeat
        if modifiers:
            return repeated_chord_token(modifiers, key, repeat=repeat)
        return _build_key_token(key, repeat=repeat)
    return None


def _gap_has_significant_content(gap: str) -> bool:
    """括弧間の隙間にキャレット記法以外の意味ある文字があるか。"""
    return any(char not in ", \t" for char in gap)


def _parse_caret_gap(gap: str) -> list[str] | None:
    """括弧間・末尾のキャレット記法をトークン列へ変換する。"""
    if not _gap_has_significant_content(gap):
        return []
    tokens = _parse_caret_stream(gap)
    if not tokens:
        return None
    return tokens


def _parse_bracketed_line(text: str) -> list[str]:
    spans = _iter_top_level_brackets(text)
    if spans is None:
        return []
    tokens: list[str] = []
    last_end = 0
    for start, end, inner in spans:
        gap = text[last_end:start]
        if "[" in gap or "]" in gap:
            return []
        gap_tokens = _parse_caret_gap(gap)
        if gap_tokens is None:
            return []
        tokens.extend(gap_tokens)
        last_end = end
        table_tokens = _parse_table_bracket_tokens(inner)
        if table_tokens is not None:
            tokens.extend(table_tokens)
        else:
            token = _parse_bracket_inner(inner)
            if token is None:
                return []
            tokens.append(token)
    tail = text[last_end:]
    if "[" in tail or "]" in tail:
        return []
    tail_tokens = _parse_caret_gap(tail)
    if tail_tokens is None:
        return []
    tokens.extend(tail_tokens)
    return tokens


def _parse_caret_hold_modifiers(hold_inner: str) -> list[str] | None:
    """キャレット記法の ( ^# ) 内修飾キーを返す。"""
    stripped = hold_inner.strip()
    modifiers, consumed = _parse_caret_modifiers(stripped, 0)
    if consumed != len(stripped) or not modifiers:
        return None
    return modifiers


def _try_parse_caret_plus_hold(
    text: str,
    start: int,
) -> tuple[str | None, int]:
    """#+Up / ^#+Right*2 形式を読み取る。"""
    modifiers, mod_len = _parse_caret_modifiers(
        text,
        start,
        for_hold_separator=True,
    )
    if not modifiers:
        return None, 0
    plus_pos = start + mod_len
    if plus_pos >= len(text) or text[plus_pos] != "+":
        return None, 0
    action_keys, action_len = _parse_hold_action_segment_at(text, plus_pos + 1)
    if not action_keys:
        return None, 0
    try:
        token = chord_token(modifiers, action_keys)
    except ValueError:
        return None, 0
    return token, mod_len + 1 + action_len


def _try_parse_caret_paren_hold(
    text: str,
    start: int,
) -> tuple[str | None, int]:
    """(#)+Up 旧形式を読み取る（読込互換）。"""
    if start >= len(text) or text[start] != "(":
        return None, 0
    depth = 0
    close = -1
    for index in range(start, len(text)):
        char = text[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                close = index
                break
    if close < start + 1 or close + 1 >= len(text) or text[close + 1] != "+":
        return None, 0
    hold_keys = _parse_caret_hold_modifiers(text[start + 1 : close])
    if hold_keys is None:
        return None, 0
    action_start = close + 2
    action_keys, action_len = _parse_hold_action_segment_at(text, action_start)
    if not action_keys:
        return None, 0
    try:
        token = chord_token(hold_keys, action_keys)
    except ValueError:
        return None, 0
    return token, (close - start + 1) + 1 + action_len


def _parse_caret_stream(text: str) -> list[str]:
    cleaned = "".join(char for char in text if char not in ", \t")
    if not cleaned:
        return []
    tokens: list[str] = []
    index = 0
    while index < len(cleaned):
        hold_token, consumed = _try_parse_caret_plus_hold(cleaned, index)
        if hold_token is not None and consumed:
            tokens.append(hold_token)
            index += consumed
            continue
        hold_token, consumed = _try_parse_caret_paren_hold(cleaned, index)
        if hold_token is not None and consumed:
            tokens.append(hold_token)
            index += consumed
            continue
        modifiers, consumed = _parse_caret_modifiers(cleaned, index)
        if consumed:
            parsed = _parse_key_repeat_at(
                cleaned,
                index + consumed,
                allow_letter=True,
            )
            if parsed is None:
                return []
            key, repeat, key_len = parsed
            tokens.append(
                repeated_chord_token(modifiers, key, repeat=repeat),
            )
            index += consumed + key_len
            continue
        parsed = _parse_key_repeat_at(
            cleaned,
            index,
            allow_abbrev=True,
        )
        if parsed is not None:
            key, repeat, consumed = parsed
            tokens.append(_build_key_token(key, repeat=repeat))
            index += consumed
            continue
        return []
    return tokens


def parse_nav_commands(line: str) -> list["Command"]:
    """1 行分を型付きCommandへ解析する。文字列token APIの内部正規形。"""
    text = line.strip()
    if not text:
        return []
    if "image" in text.casefold():
        # 画像コマンドは登録済みの画像のラベルで解釈が変わるので、ラベルの世代番号も鍵にする。
        from src.domain.nav_parse.providers import image_label_generation

        return list(_parse_image_commands_cached(text, image_label_generation()))
    return list(_parse_commands_cached(text))


@lru_cache(maxsize=1024)
def _parse_image_commands_cached(text: str, _label_generation: int) -> tuple["Command", ...]:
    from src.domain.nav_parse.command import to_commands

    return tuple(to_commands(_parse_text(text)))


@lru_cache(maxsize=4096)
def _parse_commands_cached(text: str) -> tuple["Command", ...]:
    from src.domain.nav_parse.command import to_commands

    return tuple(to_commands(_parse_text(text)))


def parse_nav_line(line: str) -> list[str]:
    """互換adapter: 型付きCommandを従来の内部token listへ戻す。

    呼び出し元が書き換えてもよいよう、毎回新しいリストを返す。
    新しい内部コードは parse_nav_commands を使用する。
    """
    return [command.token for command in parse_nav_commands(line)]


def _parse_text(text: str) -> list[str]:
    if "[" in text:
        return _parse_bracketed_line(text)
    return _parse_caret_stream(text)
