"""不正な行の検出と、利用者向けの位置付きエラー（validate_nav_line）。"""

from __future__ import annotations

import re
from functools import lru_cache

from src.domain.nav_validation import NavValidationResult
from src.domain.now_format import is_valid_now_format
from src.messages import (
    CELL_ADDRESS_REQUIRED,
    NESTED_ADDRESS_FORBIDDEN,
    NESTED_SEND_MODE_FORBIDDEN,
    NESTED_SHEET_UNSUPPORTED,
    invalid_cell_address_message,
    invalid_now_format_message,
    invalid_sheet_name_message,
)
from src.domain.nav_parse.actions import action_bracket_error
from src.domain.nav_parse.constants import DATA_BRACKET_RE, DATA_PREFIX_BODY_RE, TABLE_BRACKET_RE
from src.domain.nav_parse.cell_ref import is_valid_sheet_name, normalize_cell_address
from src.domain.nav_parse.tokens import (
    _take_each,
    pick_column_qualifiers,
    _each_key_name,
    _split_mode_and_kind,
)
from src.domain.nav_parse.parse_keys import (
    _parse_caret_modifiers,
    _parse_hold_action_segment_at,
    _parse_key_repeat_at,
)
from src.domain.nav_parse.parse_image import _image_bracket_error
from src.domain.nav_parse.formatting import format_commands
from src.domain.nav_parse.command import Command, CommandKind
from src.domain.nav_parse.parser import (
    _SEND_MODE_SUFFIX_RE,
    _gap_has_significant_content,
    _iter_top_level_brackets,
    _parse_bracket_inner,
    _parse_caret_stream,
    _parse_data_bracket_inner,
    _parse_now_bracket_inner,
    _parse_sheet_field,
    _parse_table_bracket_tokens,
    _split_top_level_commas,
    now_sheet_format_error,
    parse_nav_commands,
)


def _locate_caret_gap_error(gap: str) -> tuple[int, str] | None:
    """括弧間・末尾のキャレット記法エラー位置を返す。"""
    if not _gap_has_significant_content(gap):
        return None
    if _parse_caret_stream(gap):
        return None
    return _locate_stream_error(gap)


def preview_normalize(line: str) -> str:
    """正規化プレビュー。失敗時は空文字。"""
    text = line.strip()
    if not text:
        return ""
    commands = parse_nav_commands(text)
    if not commands:
        return ""
    return format_commands(commands)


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


QUALIFIER_CONFLICT = (
    "送信方法（paste / type / key）と値の型（date / datetime / time / serial / text）は、"
    "それぞれ 1 つだけ書いてください"
)


def _qualifier_conflict_error(inner: str) -> str | None:
    """[Table:N,…] / [Data:N,…] に、送信方法や値の型が 2 つずつ書かれているときの説明。"""
    stripped = inner.strip()
    match = TABLE_BRACKET_RE.match(stripped) or DATA_BRACKET_RE.match(stripped)
    if not match:
        return None
    tail = (match.group(2) or "").strip()
    parts = [part.strip() for part in tail.split(",") if part.strip()]
    parts, _each, _ok = _take_each(parts)
    _remaining, _mode, _kind, conflict = pick_column_qualifiers(parts)
    return QUALIFIER_CONFLICT if conflict else None


FX_HELP = (
    "整形オプションは date=書式・+1d / -1m / +1y / +1w・monthend・monthstart・"
    "half・full・digits・trim・nospace・comma・pad=桁数 です"
)


def _fx_bracket_error(inner: str) -> str | None:
    """整形オプション（half・date=… など）の書き間違い・矛盾の説明。対象外は None。"""
    from src.domain.value_fx import fx_conflict, has_date_ops, looks_like_fx_word, parse_fx_word

    stripped = inner.strip()
    if not re.match(r"(?:Table|Data|Now|CurrentSheet)\b|\"", stripped, re.IGNORECASE):
        return None
    words = [part.strip() for part in stripped.split(",")[1:]]
    fx = tuple(word for word in (parse_fx_word(part) for part in words) if word)
    for part in words:
        if parse_fx_word(part) is None and looks_like_fx_word(part):
            if part.casefold().startswith("date="):
                return f"「{part}」の書式が読めません（例: date=yyyyMMdd、date=gggee年M月d日）"
            if part.casefold().startswith("pad="):
                return f"「{part}」は pad=1〜30 の桁数で書いてください"
            if part[:1] in "+-":
                return f"「{part}」は +1d / -2m / +1y / +1w のように書いてください"
    conflict = fx_conflict(fx)
    if conflict:
        return conflict
    if has_date_ops(fx):
        lowered = stripped.casefold()
        if lowered.startswith(("\"", "currentsheet")):
            return "日付の前後・date= は、表・セル・[Now] の値にだけ付けられます"
        if lowered.startswith("now") and any(item.startswith("date=") for item in fx):
            return "[Now] の書式は [Now:書式] に書きます（date= は表・セル用です）"
        if any(word.casefold() in ("serial", "text") for word in words):
            return "日付の前後・date= は serial / text と一緒に書けません"
    return None


def _join_bracket_error(inner: str) -> str | None:
    """[Join:…] の書き間違いの説明。"""
    if not re.match(r"\s*Join\b", inner, re.IGNORECASE):
        return None
    return (
        '[Join:"{1} {2}"] のように、つなげる列を {列ID} で書き、全体を "…" で囲んでください'
        "（送り方・整形は後ろに ,paste や ,half と書けます。日付の操作は使えません）"
    )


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
                action_bracket_error(inner)
                or _qualifier_conflict_error(inner)
                or _fx_bracket_error(inner)
                or _join_bracket_error(inner)
                or _data_bracket_error(inner)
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


def _loop_balance_error_commands(commands: list[Command]) -> str | None:
    """型付きCommand列の対応の取れないLoop / EndLoopを検出する。"""
    if not commands:
        return None
    if len(commands) == 1 and commands[0].kind in (
        CommandKind.LOOP_START,
        CommandKind.LOOP_END,
    ):
        return None
    depth = 0
    for command in commands:
        if command.kind is CommandKind.LOOP_START:
            depth += 1
            continue
        if command.kind is CommandKind.LOOP_END:
            if depth == 0:
                return "[EndLoop] に対応する [Loop] / [LoopRows] がありません"
            depth -= 1
    if depth:
        return "[Loop] / [LoopRows] に対応する [EndLoop] がありません"
    return None


def _loop_balance_error(tokens: list[str]) -> str | None:
    """公開文字列API互換adapter。"""
    from src.domain.nav_parse.command import to_commands

    return _loop_balance_error_commands(to_commands(tokens))

def validate_nav_line(line: str) -> NavValidationResult:
    """遷移コマンド行を検証し、正規化結果またはエラー位置を返す。"""
    text = line.strip()
    if not text:
        return NavValidationResult(ok=True, normalized="")
    error = nav_line_error(text)
    if error is not None:
        return error
    # 正規化した表記は列名・画像のラベル（読み込んだデータ）で変わるので、覚えておかない。
    commands = parse_nav_commands(text)
    return NavValidationResult(ok=True, normalized=format_commands(commands))


def nav_line_error(line: str) -> NavValidationResult | None:
    """書き方の誤りだけを調べる。誤りが無ければ None（正規化した表記は作らない）。

    誤りかどうかは文字列だけで決まるので、同じ文字列の結果は覚えておく
    （画面を更新するたびに全フローを調べるため）。画像コマンドは登録済みの画像のラベルで
    解釈が変わるので、ラベルの世代番号（providers.image_label_generation）も鍵に入れる。
    """
    text = line.strip()
    if not text:
        return None
    if "image" in text.casefold():
        from src.domain.nav_parse.providers import image_label_generation

        return _image_line_error_cached(text, image_label_generation())
    return _line_error_cached(text)


@lru_cache(maxsize=1024)
def _image_line_error_cached(text: str, _label_generation: int) -> NavValidationResult | None:
    """画像コマンドの行。ラベルの世代番号が変わったら調べ直す。"""
    return _line_error(text)


@lru_cache(maxsize=4096)
def _line_error_cached(text: str) -> NavValidationResult | None:
    return _line_error(text)


def _line_error(text: str) -> NavValidationResult | None:
    commands = parse_nav_commands(text)
    if commands:
        balance = _loop_balance_error_commands(commands)
        if balance:
            return NavValidationResult(
                ok=False,
                normalized="",
                error_index=0,
                error_message=balance,
            )
        from src.domain.loop_control import loop_rows_body_row_op_error_commands

        row_op = loop_rows_body_row_op_error_commands(commands)
        if row_op:
            return NavValidationResult(
                ok=False,
                normalized="",
                error_index=0,
                error_message=row_op,
            )
        return None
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
