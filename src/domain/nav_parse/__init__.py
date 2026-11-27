"""遷移コマンド文字列のパース。"""

from __future__ import annotations

import re
from collections.abc import Callable

from src.domain import key_names
from src.domain.key_chord import (  # noqa: F401
    CHORD_PREFIX,
    KeyChord,
    KeyChordError,
    chord_token,
    is_chord_token,
    parse_chord_token,
    repeated_chord_token,
)
from src.domain.nav_validation import NavValidationResult
from src.domain.now_format import (
    LEGACY_SHEET_NOW_FORMAT,
    STANDALONE_NOW_FORMAT,
    format_now,
    is_valid_now_format,
)
from src.messages import (
    CELL_ADDRESS_REQUIRED,
    NESTED_ADDRESS_FORBIDDEN,
    NESTED_SEND_MODE_FORBIDDEN,
    NESTED_SHEET_UNSUPPORTED,
    invalid_cell_address_message,
    invalid_now_format_message,
    invalid_sheet_name_message,
)

from src.domain.nav_parse.constants import *  # noqa: F403
from src.domain.nav_parse.providers import (  # noqa: F401
    _sanitize_display_label,
    lookup_data_name,
    lookup_image_label,
    set_nav_label_providers,
)

from src.domain.nav_parse.cell_ref import (
    _excel_column_index,
    is_valid_sheet_name,
    normalize_cell_address,
)

def is_delay_token(token: str) -> bool:
    """送信間隔上書きトークンか。"""
    return token.startswith(DELAY_PREFIX)


def chord_of(token: str) -> KeyChord:
    """キー組み合わせトークンを KeyChord にする。"""
    chord = parse_chord_token(token)
    if len(chord.actions) > MAX_COMMAND_REPEAT:
        raise ValueError(
            f"繰り返し回数は 1 から {MAX_COMMAND_REPEAT} にしてください。",
        )
    return chord


def _normalize_legacy_hold_separators(text: str) -> str:
    """旧 -> / → 長押し区切りを統一する（読込互換）。"""
    return text.replace("->", LEGACY_HOLD_SEP)


def delay_token_ms(token: str) -> int:
    """delay:N からミリ秒を返す。"""
    return int(token[len(DELAY_PREFIX) :])


def split_repeat_suffix(spec: str) -> tuple[str, int]:
    """tab*3 / alt+tab*3 形式を本体と繰り返し回数に分解する。"""
    star = spec.rfind("*")
    if star <= 0:
        return spec, 1
    suffix = spec[star:]
    match = HOTKEY_REPEAT_SUFFIX_RE.match(suffix)
    if not match:
        return spec, 1
    repeat = int(match.group("repeat"))
    if repeat < 1:
        return spec, 1
    return spec[:star], repeat


def is_text_token(token: str) -> bool:
    """引用符文字列トークンか。"""
    return token.startswith(TEXT_PREFIX)


def text_token_content(token: str) -> str:
    """text:... から文字列本体を返す。"""
    return token[len(TEXT_PREFIX) :]


def _build_text_token(content: str) -> str:
    return f"{TEXT_PREFIX}{content}"


def is_image_token(token: str) -> bool:
    """画像マッチトークンか。"""
    return token.startswith(IMAGE_PREFIX)


def is_now_token(token: str) -> bool:
    """現在日時トークンか。"""
    return token.startswith(NOW_PREFIX)


def is_bare_now_token(token: str) -> bool:
    """書式なしの単独 [Now] か。"""
    return is_now_token(token) and now_token_format(token) == ""


def now_token_format(token: str) -> str:
    """now:書式 から書式文字列を返す。"""
    if not is_now_token(token):
        raise ValueError(f"invalid now token: {token}")
    return token[len(NOW_PREFIX) :]


def format_now_token_value(token: str) -> str:
    """現在日時トークンを書式どおり展開する。"""
    fmt = now_token_format(token).strip()
    if not fmt:
        fmt = STANDALONE_NOW_FORMAT
    elif not is_valid_now_format(fmt):
        raise ValueError(invalid_now_format_message(fmt))
    return format_now(fmt).strip()


def is_current_sheet_token(token: str) -> bool:
    """カレントシートトークンか。"""
    return token.casefold() == CURRENT_SHEET_TOKEN


# 1 文字ごとに押すキー（Q-22）。送信モード type / key のあとに each=キー名 と書く。
_EACH_RE = re.compile(r"each\s*=\s*(.*)", re.IGNORECASE | re.DOTALL)
EACH_MODES = frozenset({SEND_MODE_TYPE, SEND_MODE_KEY, "append"})


def _each_key_name(text: str) -> str | None:
    """each= に書いたキー名を内部名にする。キーでなければ None（修飾キーも不可）。"""
    key = key_names.lookup_key(text)
    return key.name if key is not None else None


def _take_each(parts: list[str]) -> tuple[list[str], str | None, bool]:
    """末尾の each=キー を剥がす。(残り, キー内部名, 正しく読めたか)。"""
    if not parts:
        return parts, None, True
    match = _EACH_RE.fullmatch(parts[-1].strip())
    if not match:
        return parts, None, True
    name = _each_key_name(match.group(1).strip())
    return parts[:-1], name, name is not None


def _each_label(name: str) -> str:
    key = key_names.lookup_key(name)
    return key.label if key is not None else name


def wrap_send_mode(token: str, mode: str, *, each: str | None = None) -> str:
    """文字列・日時・シート名の値トークンに送信モード（と each）を付ける。

    既定（type）で each も無ければ付けずにそのまま返す。
    形式: send:<mode>[;each=<キー>]:<元のトークン>
    """
    normalized = mode.casefold()
    if normalized not in SEND_MODES:
        raise ValueError(f"invalid send mode: {mode}")
    if each is not None and normalized not in EACH_MODES:
        raise ValueError("each は type / key と一緒に使います")
    if normalized == SEND_MODE_TYPE and each is None:
        return token
    options = f";each={each}" if each is not None else ""
    return f"{SEND_PREFIX}{normalized}{options}:{token}"


def _split_send_prefix(token: str) -> tuple[str, str | None, str | None]:
    """send:… を (元のトークン, mode, each) に分ける。"""
    if not token.startswith(SEND_PREFIX):
        return token, None, None
    body = token[len(SEND_PREFIX) :]
    head, sep, inner = body.partition(":")
    mode, _semi, option = head.partition(";")
    if not sep or mode not in SEND_MODES:
        return token, None, None
    each = None
    if option.startswith("each="):
        each = option[len("each=") :] or None
    return inner, mode, each


def split_send_mode(token: str) -> tuple[str, str | None]:
    """send:<mode>:<token> を (元のトークン, mode) に分ける。無指定は (token, None)。"""
    inner, mode, _each = _split_send_prefix(token)
    return inner, mode


def is_generated_text_token(token: str) -> bool:
    """文字列・日時・シート名など、アプリ内で文字列を作って送る値トークンか。"""
    inner, _mode = split_send_mode(token)
    return (
        is_text_token(inner)
        or is_now_token(inner)
        or is_current_sheet_token(inner)
    )


def value_send_mode(token: str) -> str | None:
    """値トークンの送信モード（paste / type / key）。値トークンでなければ None。

    表・セルの既定は paste、文字列・日時・シート名の既定は type。旧 append は type。
    """
    if is_data_token(token):
        mode = data_token_mode(token)
        return SEND_MODE_TYPE if mode == "append" else mode
    if is_generated_text_token(token):
        _inner, mode = split_send_mode(token)
        return mode or SEND_MODE_TYPE
    return None


def value_send_each(token: str) -> str | None:
    """値トークンの「1 文字ごとに押すキー」（each=）の内部名。無ければ None。"""
    if is_data_token(token):
        return data_token_each(token)
    if is_generated_text_token(token):
        return _split_send_prefix(token)[2]
    return None


def resolve_dynamic_sheet_name(
    sheet: str,
    current_sheet: str = "",
) -> str:
    """動的シート名（[Now:…] / [CurrentSheet]）を実行時点へ展開する。"""
    if is_now_token(sheet):
        return format_now_token_value(sheet).strip()
    if is_current_sheet_token(sheet):
        return current_sheet.strip()
    return sheet


def is_table_token(token: str) -> bool:
    """表（カレント行の列）送信トークンか。"""
    return token.startswith(TABLE_PREFIX)


def is_data_token(token: str) -> bool:
    """表またはセルのデータ送信トークンか。"""
    return is_table_token(token) or token.startswith(DATA_PREFIX)


def is_data_cell_token(token: str) -> bool:
    """シート・セル番地形式の Data トークンか。"""
    return token.startswith(DATA_CELL_PREFIX)


def is_data_column_token(token: str) -> bool:
    """列 ID 形式（[Table:N] / 旧 [Data:N]）か。"""
    if is_table_token(token):
        return True
    if not token.startswith(DATA_PREFIX) or is_data_cell_token(token):
        return False
    body = token[len(DATA_PREFIX) :]
    return bool(re.match(r"\d+", body))


def data_token_index(token: str) -> int:
    """table:N / 旧 data:N から 1 始まり列 ID を返す。"""
    if is_data_cell_token(token):
        raise ValueError(f"invalid column data token: {token}")
    if is_table_token(token):
        body = token[len(TABLE_PREFIX) :]
    else:
        body = token[len(DATA_PREFIX) :]
    match = re.match(r"(\d+)", body)
    if not match:
        raise ValueError(f"invalid data token: {token}")
    return int(match.group(1))


def _split_mode_and_kind(
    parts: list[str],
) -> tuple[list[str], str, str]:
    """末尾の送信モード・値型を剥がす。"""
    remaining = list(parts)
    mode = "paste"
    kind = DATA_VALUE_KIND_DISPLAY
    if remaining and remaining[-1].casefold() in DATA_MODES:
        mode = remaining[-1].casefold()
        remaining = remaining[:-1]
    if remaining and remaining[-1].casefold() in DATA_VALUE_KINDS:
        kind = remaining[-1].casefold()
        remaining = remaining[:-1]
    return remaining, mode, kind


def data_cell_parts(token: str) -> tuple[str, str, str]:
    """セル参照トークンから (シート, 番地, モード) を返す。"""
    sheet, address, mode, _kind = data_cell_parts_ex(token)
    return sheet, address, mode


def data_cell_parts_ex(token: str) -> tuple[str, str, str, str]:
    """セル参照トークンから (シート, 番地, モード, 値型) を返す。"""
    if not is_data_cell_token(token):
        raise ValueError(f"invalid cell data token: {token}")
    body = token[len(DATA_CELL_PREFIX) :]
    parts, _each, _ok = _take_each(body.split(":"))
    remaining, mode, kind = _split_mode_and_kind(parts)
    if len(remaining) < 2:
        raise ValueError(f"invalid cell data token: {token}")
    address = remaining[-1]
    sheet = ":".join(remaining[:-1])
    return sheet, address, mode, kind


def data_token_sheet(token: str) -> str:
    """セル参照トークンのシート名を返す。"""
    sheet, _address, _mode = data_cell_parts(token)
    return sheet


def data_token_address(token: str) -> str:
    """セル参照トークンの番地を返す。"""
    _sheet, address, _mode = data_cell_parts(token)
    return address


def data_token_mode(token: str) -> str:
    """data トークンの送信モード (paste / type / append)。"""
    if is_data_cell_token(token):
        _sheet, _address, mode, _kind = data_cell_parts_ex(token)
        return mode
    _data_id, mode, _kind = _column_token_parts(token)
    return mode


def data_token_each(token: str) -> str | None:
    """表・セルの内部トークンの each（1 文字ごとに押すキー）。"""
    if not is_data_token(token):
        return None
    _parts, each, _ok = _take_each(token.split(":"))
    return each


def data_token_value_kind(token: str) -> str:
    """data トークンの値型を返す。"""
    if is_data_cell_token(token):
        _sheet, _address, _mode, kind = data_cell_parts_ex(token)
        return kind
    _data_id, _mode, kind = _column_token_parts(token)
    return kind


def _column_token_parts(token: str) -> tuple[int, str, str]:
    """列トークンから (列 ID, モード, 値型) を返す。"""
    if is_data_cell_token(token):
        raise ValueError(f"invalid column data token: {token}")
    if is_table_token(token):
        body = token[len(TABLE_PREFIX) :]
    elif token.startswith(DATA_PREFIX):
        body = token[len(DATA_PREFIX) :]
    else:
        raise ValueError(f"invalid data token: {token}")
    parts, _each, _ok = _take_each(body.split(":"))
    if not parts or not parts[0].isdigit():
        raise ValueError(f"invalid data token: {token}")
    remaining, mode, kind = _split_mode_and_kind(parts[1:])
    if remaining:
        raise ValueError(f"invalid data token: {token}")
    return int(parts[0]), mode, kind


def _data_token_suffix(kind: str, mode: str, each: str | None = None) -> list[str]:
    """内部トークン用の値型・モード・each 接尾辞。"""
    parts: list[str] = []
    if kind in DATA_VALUE_KINDS:
        parts.append(kind)
    if mode != "paste":
        parts.append(mode)
    if each is not None:
        parts.append(f"each={each}")
    return parts


def _build_table_token(
    data_id: int,
    *,
    mode: str = "paste",
    kind: str = DATA_VALUE_KIND_DISPLAY,
    each: str | None = None,
) -> str:
    suffix = _data_token_suffix(kind, mode, each)
    if not suffix:
        return f"{TABLE_PREFIX}{data_id}"
    return f"{TABLE_PREFIX}{data_id}:" + ":".join(suffix)


def _build_data_token(
    data_id: int,
    *,
    mode: str = "paste",
    kind: str = DATA_VALUE_KIND_DISPLAY,
    each: str | None = None,
) -> str:
    """旧 [Data:N] 列形式の内部トークン。正規化先は table:。"""
    return _build_table_token(data_id, mode=mode, kind=kind, each=each)


def _build_data_cell_token(
    sheet: str,
    address: str,
    *,
    mode: str = "paste",
    kind: str = DATA_VALUE_KIND_DISPLAY,
    each: str | None = None,
) -> str:
    suffix = _data_token_suffix(kind, mode, each)
    base = f"{DATA_CELL_PREFIX}{sheet}:{address}"
    if not suffix:
        return base
    return base + ":" + ":".join(suffix)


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
    parts, each, each_ok = _take_each(parts)
    _remaining, mode, kind = _split_mode_and_kind(parts)
    if not each_ok or (each is not None and mode not in EACH_MODES):
        return None
    return _build_table_token(data_id, mode=mode, kind=kind, each=each)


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
    parts, each, each_ok = _take_each(parts)
    remaining, mode, kind = _split_mode_and_kind(parts)
    if not each_ok or (each is not None and mode not in EACH_MODES):
        return None
    if not remaining:
        return _build_data_token(data_id, mode=mode, kind=kind, each=each)
    if normalize_cell_address(remaining[-1]) is not None:
        return None
    return _build_data_token(data_id, mode=mode, kind=kind, each=each)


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
    parts, each, each_ok = _take_each(parts)
    remaining, mode, kind = _split_mode_and_kind(parts)
    if not each_ok or (each is not None and mode not in EACH_MODES):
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
    return f"{NOW_PREFIX}{fmt}"


def _parse_current_sheet_bracket_inner(inner: str) -> str | None:
    """[CurrentSheet] を currentsheet にする。"""
    stripped = inner.strip()
    if stripped.casefold() != "currentsheet":
        return None
    return CURRENT_SHEET_TOKEN


def is_current_row_token(token: str) -> bool:
    """カレント行制御トークンか。"""
    return (
        token.startswith(CURRENT_ROW_UP_PREFIX)
        or token.startswith(CURRENT_ROW_DOWN_PREFIX)
        or token.startswith(CURRENT_ROW_SET_PREFIX)
    )


def current_row_token_amount(token: str) -> int:
    """currentrow*:N の N を返す。"""
    if token.startswith(CURRENT_ROW_UP_PREFIX):
        return int(token[len(CURRENT_ROW_UP_PREFIX) :])
    if token.startswith(CURRENT_ROW_DOWN_PREFIX):
        return int(token[len(CURRENT_ROW_DOWN_PREFIX) :])
    if token.startswith(CURRENT_ROW_SET_PREFIX):
        return int(token[len(CURRENT_ROW_SET_PREFIX) :])
    raise ValueError(f"invalid current row token: {token}")


def current_row_token_action(token: str) -> str:
    """up / down / set を返す。"""
    if token.startswith(CURRENT_ROW_UP_PREFIX):
        return "up"
    if token.startswith(CURRENT_ROW_DOWN_PREFIX):
        return "down"
    if token.startswith(CURRENT_ROW_SET_PREFIX):
        return "set"
    raise ValueError(f"invalid current row token: {token}")


def _build_current_row_token(action: str, amount: int) -> str:
    """カレント行制御の内部トークンを作る。"""
    if amount < 1:
        raise ValueError("current row amount must be >= 1")
    key = action.casefold()
    if key == "up":
        return f"{CURRENT_ROW_UP_PREFIX}{amount}"
    if key == "down":
        return f"{CURRENT_ROW_DOWN_PREFIX}{amount}"
    if key == "set":
        return f"{CURRENT_ROW_SET_PREFIX}{amount}"
    raise ValueError(f"invalid current row action: {action}")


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


def _format_current_row_token(token: str) -> str:
    """カレント行制御トークンの表示。"""
    action = current_row_token_action(token)
    amount = current_row_token_amount(token)
    if action == "up":
        return f"[CurrentRowUp:{amount}]"
    if action == "down":
        return f"[CurrentRowDown:{amount}]"
    return f"[CurrentRowSet:{amount}]"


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


def is_wait_image_token(token: str) -> bool:
    """画像出現待ちトークンか。"""
    return token.startswith(WAIT_IMAGE_PREFIX)


def is_skip_token(token: str) -> bool:
    """フロースキップトークンか。"""
    return token.startswith(SKIP_PREFIX)


def is_stop_token(token: str) -> bool:
    """実行中止トークンか。"""
    return token == STOP_TOKEN


def is_repeat_start_token(token: str) -> bool:
    """繰り返し開始トークンか。"""
    return token.startswith(REPEAT_START_PREFIX)


def is_repeat_end_token(token: str) -> bool:
    """繰り返し終了トークンか。"""
    return token == REPEAT_END_TOKEN


def skip_token_flow(token: str) -> int:
    """skip:N から遷移先フロー番号を返す。"""
    return int(token[len(SKIP_PREFIX) :])


def repeat_token_count(token: str) -> int:
    """repeat:N から繰り返し回数を返す。0 は本体を実行しない。"""
    count = int(token[len(REPEAT_START_PREFIX) :])
    if count < 0 or count > MAX_COMMAND_REPEAT:
        raise ValueError(
            f"繰り返し回数は 0 から {MAX_COMMAND_REPEAT} にしてください。",
        )
    return count


def _build_image_token(
    template_id: str,
    confidence: str = "",
    timeout_ms: str = "",
    *,
    click: str = "left",
    offset_x: int = 0,
    offset_y: int = 0,
    skip_on_miss: bool = False,
    wait_only: bool = False,
) -> str:
    prefix = WAIT_IMAGE_PREFIX if wait_only else IMAGE_PREFIX
    parts = [template_id]
    if confidence:
        parts.append(confidence)
        if timeout_ms:
            parts.append(timeout_ms)
    if click != "left":
        parts.append(click)
    if offset_x or offset_y:
        parts.append("offset")
        parts.append(str(offset_x))
        parts.append(str(offset_y))
    if skip_on_miss:
        parts.append(IMAGE_MISS_SKIP)
    return f"{prefix}{':'.join(parts)}"


_IMAGE_NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)")
_IMAGE_INT_RE = re.compile(r"[+-]?\d+")


def image_token_parts(
    token: str,
) -> tuple[str, float | None, int | None, str, int, int, bool]:
    """image:/waitimage: の内部トークンを分解する。

    内部トークンは _build_image_token だけが作る正規形なので、推測はしない:
    数値は「一致度, タイムアウト」の順、位置ずらしは必ず offset:x:y。
    戻り値: (ID, 一致度, タイムアウトms, クリック, ox, oy, 不一致スキップ)
    """
    if token.startswith(WAIT_IMAGE_PREFIX):
        body = token[len(WAIT_IMAGE_PREFIX) :]
    else:
        body = token[len(IMAGE_PREFIX) :]
    parts = body.split(":")
    template_id = parts[0] if parts else ""
    click = "left"
    offset_x = 0
    offset_y = 0
    skip_on_miss = False
    numbers: list[str] = []
    index = 1
    while index < len(parts):
        part = parts[index]
        if part in IMAGE_MISS_MODES:
            skip_on_miss = True
        elif part in IMAGE_CLICK_MODES:
            click = part
        elif part == "offset" and index + 2 < len(parts):
            offset_x = int(parts[index + 1])
            offset_y = int(parts[index + 2])
            index += 2
        elif _IMAGE_NUMBER_RE.fullmatch(part):
            numbers.append(part)
        index += 1
    confidence = float(numbers[0]) if numbers else None
    timeout_ms = int(float(numbers[1])) if len(numbers) >= 2 else None
    return (
        template_id,
        confidence,
        timeout_ms,
        click,
        offset_x,
        offset_y,
        skip_on_miss,
    )


def image_token_skip_on_miss(token: str) -> bool:
    """不一致時にスキップする画像トークンか。"""
    return image_token_parts(token)[6]


_IMAGE_WORDS = frozenset(IMAGE_CLICK_MODES | IMAGE_MISS_MODES | {"offset"})
IMAGE_SYNTAX_HINT = (
    "書き方: [Image:ID,ラベル,一致度,タイムアウト(ms),クリック,offset,x,y,skip]"
    "（ID 以外は省略可。クリックは left / right / double）"
)


def _looks_like_image_param(text: str) -> bool:
    """画像コマンドの指定（数値・予約語）として読まれる文字列か。"""
    stripped = text.strip()
    return bool(_IMAGE_NUMBER_RE.fullmatch(stripped)) or (
        stripped.casefold() in _IMAGE_WORDS
    )


def _image_label_field(label: str) -> str:
    """正規化で書き出すラベル欄。指定と区別できないラベルは引用符で囲む。"""
    text = _sanitize_display_label(label).replace('"', "").strip()
    if not text:
        return ""
    if _looks_like_image_param(text) or _is_near_image_word(text):
        return f'"{text}"'
    return text


def _is_near_image_word(text: str) -> bool:
    """予約語（right / skip …）に近い語か（書き間違いと区別できない）。"""
    import difflib

    return bool(
        difflib.get_close_matches(
            text.casefold(),
            sorted(_IMAGE_WORDS),
            n=1,
            cutoff=0.75,
        ),
    )


def _image_word_typo(template_id: str, field: str) -> str | None:
    """ラベル欄の語が、予約語（right / skip …）の書き間違いらしいときの説明。

    ラベルは表示用で読み捨てるため、"rigth" を黙ってラベル扱いすると
    右クリックのつもりが左クリックになる。登録済みのラベルと同じなら問題ない。
    """
    import difflib

    registered = lookup_image_label(template_id)
    if registered and _sanitize_display_label(registered).replace('"', "") == field:
        return None
    if not _is_near_image_word(field):
        return None
    close = difflib.get_close_matches(
        field.casefold(),
        sorted(_IMAGE_WORDS),
        n=1,
        cutoff=0.75,
    )
    return (
        f"「{field}」は {close[0]} の書き間違いではありませんか。"
        f'ラベルとして書くなら "{field}" と引用符で囲んでください。'
    )


def _is_valid_confidence(text: str) -> bool:
    try:
        value = float(text)
    except ValueError:
        return False
    return 0.0 < value <= 1.0


def _analyze_image_bracket(
    inner: str,
    *,
    wait_only: bool,
) -> tuple[str | None, str | None]:
    """[Image:…] / [WaitImage:…] を解析する。(内部トークン, エラー説明)。

    Image でなければ (None, None)。推測で読み替えない（Q-13）:
    - 一致度は 0 より大きく 1 以下、タイムアウトは 0 以上の整数（ms）
    - 位置ずらしは offset,x,y。知らない語・重複したクリック種別はエラー
    - ラベルは ID の直後に 1 つだけ（指定と同じ字面なら "…" で囲む）
    旧形式は、意味が一通りに決まる 2 つだけ受け付ける:
    - [Image:ID,right,10,5]（クリック種別のあとに整数 2 つ）→ offset,10,5
    - [Image:ID,0.9,3000,10,5]（数値 4 つ）→ 0.9,3000,offset,10,5
    """
    prefix = "WaitImage:" if wait_only else "Image:"
    match = re.match(
        rf"^{re.escape(prefix)}(.*)$",
        inner.strip(),
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return None, None
    fields = [field.strip() for field in match.group(1).split(",")]
    if not fields or not fields[0]:
        return None, f"画像 ID がありません。{IMAGE_SYNTAX_HINT}"
    if any(not field for field in fields):
        return None, f"空の欄があります。{IMAGE_SYNTAX_HINT}"
    template_id = fields[0]
    if ":" in template_id or _looks_like_image_param(template_id) and not template_id.isdigit():
        return None, f"画像 ID が不正です: {template_id}"
    rest = fields[1:]
    if rest and rest[0].startswith('"') and rest[0].endswith('"') and len(rest[0]) >= 2:
        rest = rest[1:]  # 引用符付きのラベル（表示用。読み捨てる）
    elif rest and not _looks_like_image_param(rest[0]):
        typo = _image_word_typo(template_id, rest[0])
        if typo:
            return None, typo
        rest = rest[1:]  # ラベル（表示用。読み捨てる）
    numbers: list[str] = []
    click: str | None = None
    offset: tuple[int, int] | None = None
    skip_on_miss = False
    index = 0
    while index < len(rest):
        field = rest[index]
        lowered = field.casefold()
        if lowered in IMAGE_CLICK_MODES:
            if click is not None and click != lowered:
                return None, f"クリックの種類が 2 つあります（{click} と {lowered}）。"
            click = lowered
        elif lowered in IMAGE_MISS_MODES:
            skip_on_miss = True
        elif lowered == "offset":
            pair = rest[index + 1 : index + 3]
            if (
                offset is not None
                or len(pair) != 2
                or not all(_IMAGE_INT_RE.fullmatch(item) for item in pair)
            ):
                return None, "offset のあとには x,y を整数で書いてください（例: offset,10,-5）。"
            offset = (int(pair[0]), int(pair[1]))
            index += 2
        elif _IMAGE_NUMBER_RE.fullmatch(field):
            numbers.append(field)
        else:
            return None, f"画像コマンドの指定として読めません: {field}。{IMAGE_SYNTAX_HINT}"
        index += 1
    if offset is None:
        if len(numbers) == 4 and all(_IMAGE_INT_RE.fullmatch(n) for n in numbers[2:]):
            offset = (int(numbers[2]), int(numbers[3]))
            numbers = numbers[:2]
        elif (
            len(numbers) == 2
            and click in ("right", "double")
            and all(_IMAGE_INT_RE.fullmatch(n) for n in numbers)
            and not _is_valid_confidence(numbers[0])
        ):
            offset = (int(numbers[0]), int(numbers[1]))
            numbers = []
    if len(numbers) > 2:
        return None, (
            "数値が多すぎます。数値は「一致度, タイムアウト(ms)」の順に 2 つまでです。"
            "位置をずらすときは offset,x,y と書いてください。"
        )
    confidence = ""
    timeout_ms = ""
    if numbers:
        if not _is_valid_confidence(numbers[0]):
            return None, (
                f"一致度は 0 より大きく 1 以下で書いてください: {numbers[0]}"
                "（位置をずらすときは offset,x,y）。"
            )
        confidence = str(float(numbers[0]))
    if len(numbers) == 2:
        if not re.fullmatch(r"\d+", numbers[1]):
            return None, f"タイムアウトは 0 以上の整数（ミリ秒）で書いてください: {numbers[1]}"
        timeout_ms = str(int(numbers[1]))
    if wait_only:
        # WaitImage はクリックしないので、クリック種別・位置ずらしは意味を持たない。
        click = None
        offset = None
    return (
        _build_image_token(
            template_id,
            confidence,
            timeout_ms,
            click=click or "left",
            offset_x=offset[0] if offset else 0,
            offset_y=offset[1] if offset else 0,
            skip_on_miss=skip_on_miss,
            wait_only=wait_only,
        ),
        None,
    )


def _parse_image_like_bracket(
    inner: str,
    *,
    wait_only: bool,
) -> str | None:
    token, _error = _analyze_image_bracket(inner, wait_only=wait_only)
    return token


def _image_bracket_error(inner: str) -> str | None:
    """画像コマンドとして読めないときの説明。画像コマンドでなければ None。"""
    for wait_only in (True, False):
        token, error = _analyze_image_bracket(inner, wait_only=wait_only)
        if token is not None:
            return None
        if error is not None:
            return error
    return None


def _parse_wait_image_bracket_inner(inner: str) -> str | None:
    return _parse_image_like_bracket(inner, wait_only=True)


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
            key = _parse_key_label(part)
            if key is None:
                return None
            keys.append(key)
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


def _parse_generated_text_with_mode(inner: str) -> str | None:
    """["文字列",key] / [Now:書式,paste] / [CurrentSheet,key] を解析する。

    送信モードはトップレベルの値コマンドにだけ付けられる（入れ子のシート欄には付けない）。
    """
    match = _SEND_MODE_SUFFIX_RE.match(inner.strip())
    if not match:
        return None
    head = match.group("head").strip()
    base = (
        _parse_quoted_string_inner(head)
        or _parse_now_bracket_inner(head)
        or _parse_current_sheet_bracket_inner(head)
    )
    if base is None:
        return None
    mode = match.group("mode").casefold()
    each = None
    if match.group("each") is not None:
        each = _each_key_name(match.group("each").strip())
        if each is None or mode not in EACH_MODES:
            return None
    return wrap_send_mode(base, mode, each=each)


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
    now_token = _parse_now_bracket_inner(inner)
    if now_token is not None:
        return now_token
    current_sheet = _parse_current_sheet_bracket_inner(inner)
    if current_sheet is not None:
        return current_sheet
    current_row = _parse_current_row_bracket_inner(inner)
    if current_row is not None:
        return current_row
    stripped = inner.strip()
    if stripped.casefold() == "stop":
        return STOP_TOKEN
    repeat_match = re.fullmatch(r"Repeat:(\d+)", stripped, re.IGNORECASE)
    if repeat_match:
        count = int(repeat_match.group(1))
        if count > MAX_COMMAND_REPEAT:
            return None
        return f"{REPEAT_START_PREFIX}{count}"
    if stripped.casefold() in ("endrepeat", "/endrepeat"):
        return REPEAT_END_TOKEN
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


def _locate_caret_gap_error(gap: str) -> tuple[int, str] | None:
    """括弧間・末尾のキャレット記法エラー位置を返す。"""
    if not _gap_has_significant_content(gap):
        return None
    if _parse_caret_stream(gap):
        return None
    return _locate_stream_error(gap)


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


def _key_display_label(key: str) -> str:
    if key in MODIFIER_LABELS:
        return MODIFIER_LABELS[key]
    if key in DISPLAY_LABELS:
        return DISPLAY_LABELS[key]
    if re.fullmatch(r"f\d{1,2}", key, re.IGNORECASE):
        return key.upper()
    if len(key) == 1:
        return key.upper()
    return key


def _format_chord_token(token: str) -> str:
    """キー組み合わせの正式表記。

    同じキーの繰り返しは [Alt+Tab*3]。異なるキーを順に押すときは、
    押下キーとアクションの境目が読めるよう [(Alt)+Tab+Left] と書く。
    """
    chord = parse_chord_token(token)
    hold_labels = [_key_display_label(key) for key in chord.hold]
    if chord.is_uniform:
        action_label = _key_display_label(chord.actions[0])
        if chord.repeat > 1:
            action_label = f"{action_label}*{chord.repeat}"
        return f"[{'+'.join(hold_labels + [action_label])}]"
    action_labels = [_key_display_label(key) for key in chord.actions]
    return f"[({'+'.join(hold_labels)})+{'+'.join(action_labels)}]"


def _format_text_token(token: str) -> str:
    content = _escape_quoted_content(text_token_content(token))
    return f'["{content}"]'


def _parse_image_bracket_inner(inner: str) -> str | None:
    return _parse_image_like_bracket(inner, wait_only=False)


def _format_now_token(token: str) -> str:
    fmt = now_token_format(token)
    if not fmt:
        return "[Now]"
    return f"[Now:{fmt}]"


def _format_current_sheet_token() -> str:
    return "[CurrentSheet]"


def _format_sheet_field(sheet: str) -> str:
    """セル Data のシート欄を表示用にする。"""
    if is_now_token(sheet):
        return _format_now_token(sheet)
    if is_current_sheet_token(sheet):
        return _format_current_sheet_token()
    return sheet


def _format_data_qualifiers(kind: str, mode: str, each: str | None = None) -> str:
    """値型・送信モード・each の表示接尾辞。"""
    parts: list[str] = []
    if kind in DATA_VALUE_KINDS:
        parts.append(kind)
    if mode in ("type", "append", SEND_MODE_KEY):
        parts.append(mode)
    if each is not None:
        parts.append(f"each={_each_label(each)}")
    if not parts:
        return ""
    return "," + ",".join(parts)


def _format_data_token(token: str) -> str:
    if is_data_cell_token(token):
        sheet, address, mode, kind = data_cell_parts_ex(token)
        suffix = _format_data_qualifiers(kind, mode, data_token_each(token))
        sheet_disp = _format_sheet_field(sheet)
        return f"[Data:{sheet_disp},{address}{suffix}]"
    data_id = data_token_index(token)
    mode = data_token_mode(token)
    kind = data_token_value_kind(token)
    suffix = _format_data_qualifiers(kind, mode, data_token_each(token))
    name = lookup_data_name(data_id)
    if name:
        return (
            f"[Table:{data_id},"
            f"{_sanitize_display_label(name)}{suffix}]"
        )
    if suffix:
        return f"[Table:{data_id}{suffix}]"
    return f"[Table:{data_id}]"


def format_data_cell_token(
    sheet: str,
    address: str,
    *,
    mode: str = "paste",
) -> str:
    """シート・番地から [Data:シート,A1] を返す。不正なら空文字。"""
    sheet_name = sheet.strip()
    addr = normalize_cell_address(address)
    if not sheet_name or addr is None:
        return ""
    if not is_valid_sheet_name(sheet_name):
        return ""
    return _format_data_token(
        _build_data_cell_token(sheet_name, addr, mode=mode),
    )


def _format_wait_image_token(token: str) -> str:
    body = _format_image_token(
        IMAGE_PREFIX + token[len(WAIT_IMAGE_PREFIX) :],
    )
    return body.replace("[Image:", "[WaitImage:", 1)


def _format_image_token(token: str) -> str:
    (
        template_id,
        confidence,
        timeout_ms,
        click,
        ox,
        oy,
        skip_on_miss,
    ) = image_token_parts(token)
    parts: list[str] = [template_id]
    label = lookup_image_label(template_id)
    label_field = _image_label_field(label) if label else ""
    if label_field:
        parts.append(label_field)
    if confidence is not None:
        parts.append(str(confidence))
    if timeout_ms is not None:
        parts.append(str(int(timeout_ms)))
    if click != "left":
        parts.append(click)
    if ox or oy:
        parts.extend(("offset", str(ox), str(oy)))
    if skip_on_miss:
        parts.append(IMAGE_MISS_SKIP)
    return f"[Image:{','.join(parts)}]"


def _format_token(token: str) -> str:
    inner, mode, each = _split_send_prefix(token)
    if mode is not None:
        body = _format_token(inner)
        each_part = f",each={_each_label(each)}" if each is not None else ""
        return f"{body[:-1]},{mode}{each_part}]"
    if is_delay_token(token):
        return f"[{delay_token_ms(token)}]"
    if is_text_token(token):
        return _format_text_token(token)
    if is_now_token(token):
        return _format_now_token(token)
    if is_current_sheet_token(token):
        return _format_current_sheet_token()
    if is_current_row_token(token):
        return _format_current_row_token(token)
    if is_wait_image_token(token):
        return _format_wait_image_token(token)
    if is_image_token(token):
        return _format_image_token(token)
    if is_data_token(token):
        return _format_data_token(token)
    if is_stop_token(token):
        return "[Stop]"
    if is_skip_token(token):
        return f"[Skip:{skip_token_flow(token)}]"
    if is_repeat_start_token(token):
        return f"[Repeat:{repeat_token_count(token)}]"
    if is_repeat_end_token(token):
        return "[EndRepeat]"
    if is_chord_token(token):
        return _format_chord_token(token)
    base, repeat = _split_plain_key_token(token)
    label = _key_display_label(base)
    if base.isdigit():
        # [1] は待機と読まれるので、数字キーは [Key:1] と書き出す。
        label = f"Key:{label}"
    if repeat > 1:
        return f"[{label}*{repeat}]"
    return f"[{label}]"


def parse_nav_line(line: str) -> list[str]:
    """1 行分の遷移コマンドをトークン名リストで返す。"""
    text = line.strip()
    if not text:
        return []
    if "[" in text:
        return _parse_bracketed_line(text)
    return _parse_caret_stream(text)


def format_nav_line(tokens: list[str]) -> str:
    """トークンリストをカンマ区切り表示形式にする。"""
    return ",".join(_format_token(token) for token in tokens)


def normalize_nav_line(line: str) -> str:
    """入力を [Ctrl+C] 形式のカンマ区切りへ正規化する。"""
    tokens = parse_nav_line(line)
    if not tokens:
        return ""
    return format_nav_line(tokens)


def has_data_tokens(line: str) -> bool:
    """[Table:…] / [Data:…] を含むか。"""
    return any(is_data_token(token) for token in parse_nav_line(line))


def has_nav_tokens(line: str) -> bool:
    """実行可能な遷移コマンドか。"""
    return bool(parse_nav_line(line))


def preview_normalize(line: str) -> str:
    """正規化プレビュー。失敗時は空文字。"""
    text = line.strip()
    if not text:
        return ""
    tokens = parse_nav_line(text)
    if not tokens:
        return ""
    return format_nav_line(tokens)


def _clean_with_index_map(text: str) -> tuple[str, list[int]]:
    cleaned: list[str] = []
    mapping: list[int] = []
    for index, char in enumerate(text):
        if char in ", \t":
            continue
        cleaned.append(char)
        mapping.append(index)
    return "".join(cleaned), mapping


def _locate_stream_error(text: str) -> tuple[int, str]:
    cleaned, mapping = _clean_with_index_map(text)
    if not cleaned:
        return 0, "コマンドが空です"
    index = 0
    while index < len(cleaned):
        modifiers, consumed = _parse_caret_modifiers(cleaned, index)
        if consumed:
            hold_mods, hold_len = _parse_caret_modifiers(
                cleaned,
                index,
                for_hold_separator=True,
            )
            plus_pos = index + hold_len
            if (
                hold_mods
                and plus_pos < len(cleaned)
                and cleaned[plus_pos] == "+"
            ):
                action_keys, action_len = _parse_hold_action_segment_at(
                    cleaned,
                    plus_pos + 1,
                )
                if not action_keys:
                    pos = (
                        mapping[plus_pos + 1]
                        if plus_pos + 1 < len(mapping)
                        else mapping[-1]
                    )
                    return pos, "ホールド後に有効なキーを指定してください"
                index = plus_pos + 1 + action_len
                continue
            parsed = _parse_key_repeat_at(
                cleaned,
                index + consumed,
                allow_letter=True,
            )
            if parsed is None:
                pos = (
                    mapping[index + consumed]
                    if index + consumed < len(mapping)
                    else mapping[-1]
                )
                return pos, "修飾キーの後に有効なキーを指定してください"
            _key, _repeat, key_len = parsed
            index += consumed + key_len
            continue
        parsed = _parse_key_repeat_at(
            cleaned,
            index,
            allow_abbrev=True,
        )
        if parsed is not None:
            _key, _repeat, consumed = parsed
            index += consumed
            continue
        pos = mapping[index] if index < len(mapping) else mapping[-1]
        return pos, f"不明な文字: {cleaned[index]!r}"
    return 0, "形式が不正です"


def _field_is_nested_command(field: str) -> bool:
    """番地欄が入れ子コマンドか。"""
    text = field.strip()
    if text.startswith("[") and text.endswith("]"):
        return True
    folded = text.casefold()
    if folded == "currentsheet" or folded.startswith("now"):
        return True
    if folded.startswith("currentrow"):
        return True
    return False


def _sheet_field_error(sheet_raw: str) -> str | None:
    """シート欄が解釈できないときの説明。解釈できるときは None。"""
    if _parse_sheet_field(sheet_raw) is not None:
        return None
    text = sheet_raw.strip()
    inner = text
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
    mode_match = _SEND_MODE_SUFFIX_RE.match(inner)
    if mode_match and (
        re.fullmatch(r"Now(?::.*)?", mode_match.group("head").strip(), re.I)
        or mode_match.group("head").strip().casefold() == "currentsheet"
    ):
        return NESTED_SEND_MODE_FORBIDDEN
    match = re.fullmatch(r"Now(?::(.*))?", inner, re.IGNORECASE)
    if match:
        fmt = match.group(1)
        if fmt is None:
            return (
                "シート欄の [Now] には書式を付けてください"
                "（例: [Now:00] は日の 2 桁、[Now:MMdd]）。"
                "書式なしの [Now] は yyyy/MM/dd HH:mm で、シート名に使えない文字を含むためです。"
            )
        shown = fmt.strip()
        if is_valid_now_format(shown):
            sheet_error = now_sheet_format_error(shown)
            if sheet_error:
                return sheet_error
        return invalid_now_format_message(shown)
    if "[" in text or "]" in text:
        return NESTED_SHEET_UNSUPPORTED
    if not is_valid_sheet_name(text):
        return invalid_sheet_name_message(text)
    return None


def _data_bracket_error(inner: str) -> str | None:
    """セル参照の入れ子が不正なときの説明。対象外は None。"""
    stripped = inner.strip()
    if _parse_data_bracket_inner(stripped) is not None:
        return None
    match = DATA_PREFIX_BODY_RE.match(stripped)
    if not match:
        return None
    body = match.group(1).strip()
    if not body:
        return CELL_ADDRESS_REQUIRED
    parts = _split_top_level_commas(body)
    if parts is None:
        return "括弧の対応が不正です"
    if any(not part for part in parts):
        return CELL_ADDRESS_REQUIRED
    remaining, _mode, _kind = _split_mode_and_kind(parts)
    looks_like_cell = len(remaining) >= 2 or any(
        _field_is_nested_command(part) or "[" in part or "]" in part
        for part in parts
    )
    if not looks_like_cell:
        return None
    if len(remaining) < 2:
        sheet_err = _sheet_field_error(remaining[0] if remaining else "")
        if sheet_err:
            return sheet_err
        return CELL_ADDRESS_REQUIRED
    address = remaining[-1]
    if _field_is_nested_command(address):
        return NESTED_ADDRESS_FORBIDDEN
    sheet_raw = ",".join(remaining[:-1]).strip()
    sheet_err = _sheet_field_error(sheet_raw)
    if sheet_err:
        return sheet_err
    if normalize_cell_address(address) is None:
        return invalid_cell_address_message(address)
    return None


def _now_bracket_error(inner: str) -> str | None:
    """単独 [Now:書式] が不正なときの説明。対象外は None。"""
    stripped = inner.strip()
    if _parse_now_bracket_inner(stripped) is not None:
        return None
    match = re.fullmatch(r"Now(?::(.*))?", stripped, re.IGNORECASE)
    if not match or match.group(1) is None:
        return None
    return invalid_now_format_message(match.group(1).strip())


def _each_bracket_error(inner: str) -> str | None:
    """each= の書き方が正しくないときの説明。each を含まなければ None。"""
    match = re.search(r",\s*each\s*=\s*([^,\]]*)\s*$", inner, re.IGNORECASE)
    if not match:
        return None
    name = match.group(1).strip()
    if _each_key_name(name) is None:
        return (
            f"each= のあとにはキー名を 1 つ書いてください: {name or '（空）'}"
            "（例: each=Tab、each=Right）。"
        )
    return (
        "each= は送信モード type / key のすぐあとに書きます"
        "（例: [Table:1,key,each=Tab]、[\"123456\",type,each=Right]）。"
        "貼り付け（paste）には使えません。"
    )


def _key_bracket_error(inner: str) -> str | None:
    """キーとして押せない文字を含むときの説明。対象外は None。"""
    stripped = inner.strip()
    if stripped.startswith('"') or all(char.isascii() for char in stripped):
        return None
    if "+" in stripped or "*" in stripped:
        return (
            f"[{stripped}] はキーとして押せません。"
            "キーにできるのは半角英数とキー名（Tab, Enter など）です。"
        )
    text = re.sub(r"^Key:\s*", "", stripped, flags=re.IGNORECASE)
    return (
        f"[{stripped}] はキーとして押せません（キーにできるのは半角英数とキー名）。"
        f'文字を入力するなら ["{text}"] と書いてください。'
    )


def _locate_bracket_error(text: str) -> tuple[int, str]:
    spans = _iter_top_level_brackets(text)
    if spans is None:
        return 0, "括弧の対応が不正です"
    last_end = 0
    for start, end, inner in spans:
        gap = text[last_end:start]
        if "[" in gap or "]" in gap:
            return last_end, "括弧の対応が不正です"
        gap_error = _locate_caret_gap_error(gap)
        if gap_error is not None:
            index, message = gap_error
            return last_end + index, message
        if (
            _parse_table_bracket_tokens(inner) is None
            and _parse_bracket_inner(inner) is None
        ):
            detail = (
                _data_bracket_error(inner)
                or _now_bracket_error(inner)
                or _image_bracket_error(inner)
                or _each_bracket_error(inner)
                or _key_bracket_error(inner)
            )
            if detail:
                return start, detail
            return start, f"不明なコマンド: [{inner}]"
        last_end = end
    tail = text[last_end:]
    if "[" in tail or "]" in tail:
        return last_end, "括弧の対応が不正です"
    tail_error = _locate_caret_gap_error(tail)
    if tail_error is not None:
        index, message = tail_error
        return last_end + index, message
    return 0, "形式が不正です"


def _repeat_balance_error(tokens: list[str]) -> str | None:
    """対応の取れない Repeat / EndRepeat の説明。"""
    depth = 0
    for token in tokens:
        if is_repeat_start_token(token):
            depth += 1
            continue
        if is_repeat_end_token(token):
            if depth == 0:
                return "[EndRepeat] に対応する [Repeat] がありません"
            depth -= 1
    if depth:
        return "[Repeat] に対応する [EndRepeat] がありません"
    return None


def validate_nav_line(line: str) -> NavValidationResult:
    """遷移コマンド行を検証し、正規化結果またはエラー位置を返す。"""
    text = line.strip()
    if not text:
        return NavValidationResult(ok=True, normalized="")
    tokens = parse_nav_line(text)
    if tokens:
        balance = _repeat_balance_error(tokens)
        if balance:
            return NavValidationResult(
                ok=False,
                normalized="",
                error_index=0,
                error_message=balance,
            )
        return NavValidationResult(ok=True, normalized=format_nav_line(tokens))
    if "[" in text:
        error_index, error_message = _locate_bracket_error(text)
    else:
        error_index, error_message = _locate_stream_error(text)
    return NavValidationResult(
        ok=False,
        normalized="",
        error_index=error_index,
        error_message=error_message,
    )

