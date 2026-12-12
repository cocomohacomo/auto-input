"""内部トークンの判定・取り出し・組み立て（キー・値・制御・画像）。"""

from __future__ import annotations

import re

from src.domain import key_names
from src.domain.key_chord import KeyChord, parse_chord_token
from src.domain.now_format import STANDALONE_NOW_FORMAT, format_now, is_valid_now_format
from src.messages import invalid_now_format_message
from src.domain.value_fx import FX_PART_PREFIX, decode_fx, encode_fx
from src.domain.nav_parse.constants import (
    CURRENT_ROW_DOWN_PREFIX,
    CURRENT_ROW_SET_PREFIX,
    CURRENT_ROW_UP_PREFIX,
    CURRENT_SHEET_TOKEN,
    DATA_CELL_PREFIX,
    DATA_MODES,
    DATA_PREFIX,
    DATA_VALUE_KINDS,
    DATA_VALUE_KIND_DISPLAY,
    DELAY_PREFIX,
    HOTKEY_REPEAT_SUFFIX_RE,
    IMAGE_CLICK_MODES,
    IMAGE_MISS_MODES,
    IMAGE_MISS_SKIP,
    IMAGE_PREFIX,
    LEGACY_HOLD_SEP,
    MAX_COMMAND_REPEAT,
    NOW_PREFIX,
    LOOP_COUNT_PREFIX,
    LOOP_END_TOKEN,
    LOOP_ROWS_TOKEN,
    LOOP_UNLIMITED,
    LOOP_UNLIMITED_TOKEN,
    REPEAT_END_TOKEN,
    REPEAT_START_PREFIX,
    SEND_MODES,
    SEND_MODE_KEY,
    SEND_MODE_TYPE,
    SEND_PREFIX,
    SKIP_PREFIX,
    STOP_TOKEN,
    TABLE_PREFIX,
    TEXT_PREFIX,
    WAIT_IMAGE_PREFIX,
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


def format_now_token_value(token: str, *, fx: tuple[str, ...] = ()) -> str:
    """現在日時トークンを書式どおり展開する（fx: 日付の前後・文字の整形）。"""
    fmt = now_token_format(token).strip()
    if not fmt:
        fmt = STANDALONE_NOW_FORMAT
    elif not is_valid_now_format(fmt):
        raise ValueError(invalid_now_format_message(fmt))
    if fx:
        from src.domain.now_format import local_now
        from src.domain.value_fx import apply_fx_to_moment

        return apply_fx_to_moment(local_now(), fmt, fx).strip()
    return format_now(fmt).strip()


JOIN_PREFIX = "join:"
JOIN_FIELD_RE = re.compile(r"\{(\d{1,5})\}")


def is_join_token(token: str) -> bool:
    """[Join:"{1} {2}"]（いまの行の列をつなげた値）の内部トークンか。"""
    return token.startswith(JOIN_PREFIX)


def join_template(token: str) -> str:
    inner, _mode = split_send_mode(token)
    return inner[len(JOIN_PREFIX) :] if is_join_token(inner) else ""


def join_columns(template: str) -> list[int]:
    """テンプレートが参照する列 ID（出てきた順）。"""
    return [int(number) for number in JOIN_FIELD_RE.findall(template)]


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


def wrap_send_mode(
    token: str,
    mode: str,
    *,
    each: str | None = None,
    fx: tuple[str, ...] = (),
) -> str:
    """文字列・日時・シート名の値トークンに送信モード（と each）を付ける。

    既定（type）で each も無ければ付けずにそのまま返す。
    形式: send:<mode>[;each=<キー>]:<元のトークン>
    """
    normalized = mode.casefold()
    if normalized not in SEND_MODES:
        raise ValueError(f"invalid send mode: {mode}")
    if each is not None and normalized not in EACH_MODES:
        raise ValueError("each は type / key と一緒に使います")
    if normalized == SEND_MODE_TYPE and each is None and not fx:
        return token
    options = f";each={each}" if each is not None else ""
    if fx:
        options += ";" + encode_fx(fx)
    return f"{SEND_PREFIX}{normalized}{options}:{token}"


def _split_send_prefix(token: str) -> tuple[str, str | None, str | None]:
    """send:… を (元のトークン, mode, each) に分ける。"""
    if not token.startswith(SEND_PREFIX):
        return token, None, None
    body = token[len(SEND_PREFIX) :]
    head, sep, inner = body.partition(":")
    mode, *options = head.split(";")
    if not sep or mode not in SEND_MODES:
        return token, None, None
    each = None
    for option in options:
        if option.startswith("each="):
            each = option[len("each=") :] or None
    return inner, mode, each


def send_wrapper_fx(token: str) -> tuple[str, ...]:
    """send:…;fx=…: の整形オプション。"""
    if not token.startswith(SEND_PREFIX):
        return ()
    head = token[len(SEND_PREFIX) :].partition(":")[0]
    for option in head.split(";")[1:]:
        if option.startswith(FX_PART_PREFIX):
            return decode_fx(option)
    return ()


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
        or is_join_token(inner)
    )


def value_send_mode(token: str) -> str | None:
    """値トークンの送信モード（paste / type / key）。値トークンでなければ None。

    表・セルの既定は paste、文字列・日時・シート名の既定は type。旧 append は type。
    """
    if is_data_token(token):
        data_mode = data_token_mode(token)
        return SEND_MODE_TYPE if data_mode == "append" else data_mode
    if is_generated_text_token(token):
        _inner, text_mode = split_send_mode(token)
        return text_mode or SEND_MODE_TYPE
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
    """末尾の送信モード・値型を剥がす（どちらが先でもよい。それぞれ 1 つまで）。

    以前は「値型, 送信モード」の順しか見ず、[Table:1,type,date] の type が
    表示用の項目名として黙って捨てられ、キー入力のつもりが貼り付けになっていた。
    同じ種類が 2 つあるとき（type と key など）は剥がさずに残す（呼び出し側で誤りにする）。
    """
    remaining = list(parts)
    mode: str | None = None
    kind: str | None = None
    while remaining:
        word = remaining[-1].casefold()
        if mode is None and word in DATA_MODES:
            mode = word
        elif kind is None and word in DATA_VALUE_KINDS:
            kind = word
        else:
            break
        remaining.pop()
    return remaining, mode or "paste", kind or DATA_VALUE_KIND_DISPLAY


def pick_column_qualifiers(parts: list[str]) -> tuple[list[str], str, str, bool]:
    """列参照（[Table:N,…] / [Data:N,…]）の欄から、送信方法と値の型をどの位置からでも拾う。

    項目名は表示用で読み捨てるので、[Table:1,date,氏名] の date も拾う（以前は黙って捨てていた）。
    （残りの欄, 送信方法, 値の型, 同じ種類が 2 つあったか）を返す。
    """
    remaining: list[str] = []
    mode: str | None = None
    kind: str | None = None
    conflict = False
    for part in parts:
        word = part.casefold()
        if word in DATA_MODES:
            conflict = conflict or mode is not None
            mode = mode or word
        elif word in DATA_VALUE_KINDS:
            conflict = conflict or kind is not None
            kind = kind or word
        else:
            remaining.append(part)
    return remaining, mode or "paste", kind or DATA_VALUE_KIND_DISPLAY, conflict


def data_cell_parts(token: str) -> tuple[str, str, str]:
    """セル参照トークンから (シート, 番地, モード) を返す。"""
    sheet, address, mode, _kind = data_cell_parts_ex(token)
    return sheet, address, mode


def _take_fx(parts: list[str]) -> tuple[list[str], tuple[str, ...]]:
    """内部トークンの部品から fx=… を取り出す。"""
    rest: list[str] = []
    fx: tuple[str, ...] = ()
    for part in parts:
        if part.startswith(FX_PART_PREFIX) and not fx:
            fx = decode_fx(part)
        else:
            rest.append(part)
    return rest, fx


def data_token_fx(token: str) -> tuple[str, ...]:
    """表・セルの内部トークンの整形オプション。"""
    if not is_data_token(token):
        return ()
    return _take_fx(token.split(":"))[1]


def value_fx(token: str) -> tuple[str, ...]:
    """値トークンの整形オプション（無ければ空）。"""
    if is_data_token(token):
        return data_token_fx(token)
    return send_wrapper_fx(token)


def data_cell_parts_ex(token: str) -> tuple[str, str, str, str]:
    """セル参照トークンから (シート, 番地, モード, 値型) を返す。"""
    if not is_data_cell_token(token):
        raise ValueError(f"invalid cell data token: {token}")
    body = token[len(DATA_CELL_PREFIX) :]
    parts, _each, _ok = _take_each(body.split(":"))
    parts, _fx = _take_fx(parts)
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
    parts, _fx = _take_fx(parts)
    if not parts or not parts[0].isdigit():
        raise ValueError(f"invalid data token: {token}")
    remaining, mode, kind = _split_mode_and_kind(parts[1:])
    if remaining:
        raise ValueError(f"invalid data token: {token}")
    return int(parts[0]), mode, kind


def _data_token_suffix(
    kind: str,
    mode: str,
    each: str | None = None,
    fx: tuple[str, ...] = (),
) -> list[str]:
    """内部トークン用の値型・モード・整形・each 接尾辞（each は必ず最後）。"""
    parts: list[str] = []
    if kind in DATA_VALUE_KINDS:
        parts.append(kind)
    if mode != "paste":
        parts.append(mode)
    if fx:
        parts.append(encode_fx(fx))
    if each is not None:
        parts.append(f"each={each}")
    return parts


def _build_table_token(
    data_id: int,
    *,
    mode: str = "paste",
    kind: str = DATA_VALUE_KIND_DISPLAY,
    each: str | None = None,
    fx: tuple[str, ...] = (),
) -> str:
    suffix = _data_token_suffix(kind, mode, each, fx)
    if not suffix:
        return f"{TABLE_PREFIX}{data_id}"
    return f"{TABLE_PREFIX}{data_id}:" + ":".join(suffix)


def _build_data_token(
    data_id: int,
    *,
    mode: str = "paste",
    kind: str = DATA_VALUE_KIND_DISPLAY,
    each: str | None = None,
    fx: tuple[str, ...] = (),
) -> str:
    """旧 [Data:N] 列形式の内部トークン。正規化先は table:。"""
    return _build_table_token(data_id, mode=mode, kind=kind, each=each, fx=fx)


def _build_data_cell_token(
    sheet: str,
    address: str,
    *,
    mode: str = "paste",
    kind: str = DATA_VALUE_KIND_DISPLAY,
    each: str | None = None,
    fx: tuple[str, ...] = (),
) -> str:
    suffix = _data_token_suffix(kind, mode, each, fx)
    base = f"{DATA_CELL_PREFIX}{sheet}:{address}"
    if not suffix:
        return base
    return base + ":" + ":".join(suffix)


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


def is_wait_image_token(token: str) -> bool:
    """画像出現待ちトークンか。"""
    return token.startswith(WAIT_IMAGE_PREFIX)


def is_skip_token(token: str) -> bool:
    """フロースキップトークンか。"""
    return token.startswith(SKIP_PREFIX)


def is_stop_token(token: str) -> bool:
    """実行中止トークンか。"""
    return token == STOP_TOKEN


def is_loop_count_token(token: str) -> bool:
    """回数ループ開始トークンか（[Loop:N] / 旧 [Repeat:N]）。"""
    return token.startswith(LOOP_COUNT_PREFIX) or token.startswith(
        REPEAT_START_PREFIX,
    )


LOOP_ROWS_EMPTY_PREFIX = LOOP_ROWS_TOKEN + ":empty="


def is_loop_rows_token(token: str) -> bool:
    """データ行ループ開始トークンか（[LoopRows] / [LoopRows:empty=N]）。"""
    return token == LOOP_ROWS_TOKEN or token.startswith(LOOP_ROWS_EMPTY_PREFIX)


def loop_rows_empty_column(token: str) -> int:
    """[LoopRows:empty=N] の N（列 N が空の行だけ回す）。絞り込みなしは 0。"""
    if token.startswith(LOOP_ROWS_EMPTY_PREFIX):
        body = token[len(LOOP_ROWS_EMPTY_PREFIX) :]
        return int(body) if body.isdigit() else 0
    return 0


def is_loop_start_token(token: str) -> bool:
    """ループ開始（回数または行）か。"""
    return is_loop_count_token(token) or is_loop_rows_token(token)


def is_loop_end_token(token: str) -> bool:
    """ループ終了トークンか（[EndLoop] / 旧 [EndRepeat]）。"""
    return token in (LOOP_END_TOKEN, REPEAT_END_TOKEN)


def is_repeat_start_token(token: str) -> bool:
    """回数ループ開始トークンか（互換エイリアス）。"""
    return is_loop_count_token(token)


def is_repeat_end_token(token: str) -> bool:
    """ループ終了トークンか（互換エイリアス）。"""
    return is_loop_end_token(token)


def skip_token_flow(token: str) -> int:
    """skip:N から遷移先フロー番号を返す。"""
    return int(token[len(SKIP_PREFIX) :])


def is_unlimited_loop_token(token: str) -> bool:
    """回数を書かない [Loop]（止めるまで回る）か。"""
    return token == LOOP_UNLIMITED_TOKEN


def loop_token_label(token: str) -> str:
    """回数ループの表示（[Loop] / [Loop:N]）。"""
    if is_unlimited_loop_token(token):
        return "[Loop]"
    return f"[Loop:{loop_token_count(token)}]"


def loop_token_count(token: str) -> int:
    """loop:N / repeat:N から繰り返し回数を返す。0 は本体を実行しない。

    回数を書かない [Loop] は LOOP_UNLIMITED（-1）。
    """
    if is_unlimited_loop_token(token):
        return LOOP_UNLIMITED
    if token.startswith(LOOP_COUNT_PREFIX):
        count = int(token[len(LOOP_COUNT_PREFIX) :])
    elif token.startswith(REPEAT_START_PREFIX):
        count = int(token[len(REPEAT_START_PREFIX) :])
    else:
        raise ValueError(f"invalid loop token: {token}")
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
    miss_mode: str = "",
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
    if not miss_mode and skip_on_miss:
        miss_mode = IMAGE_MISS_SKIP
    if miss_mode:
        parts.append(miss_mode)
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
    """不一致時にエラーにせず続ける画像トークンか（skip / rest）。"""
    return image_token_parts(token)[6]


def image_token_miss_mode(token: str) -> str:
    """見つからないときの指定（skip / rest。無ければ ""）。"""
    for part in token.split(":")[1:]:
        if part in IMAGE_MISS_MODES:
            return part
    return ""
