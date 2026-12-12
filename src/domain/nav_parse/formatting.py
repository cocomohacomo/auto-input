"""内部トークンを正式表記（[Ctrl+C] 形式）へ書き出す。"""

from __future__ import annotations

from src.domain.value_fx import format_fx_suffix

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.domain.nav_parse.command import Command

import re

from src.domain.key_chord import is_chord_token, parse_chord_token
from src.domain.nav_parse.actions import format_action_token, is_action_token
from src.domain.nav_parse.constants import (
    DATA_VALUE_KINDS,
    DISPLAY_LABELS,
    IMAGE_MISS_SKIP,
    IMAGE_PREFIX,
    MODIFIER_LABELS,
    SEND_MODE_KEY,
    SEND_MODE_TYPE,
    WAIT_IMAGE_PREFIX,
)
from src.domain.nav_parse.providers import (
    _sanitize_display_label,
    lookup_data_name,
    lookup_image_label,
)
from src.domain.nav_parse.cell_ref import is_valid_sheet_name, normalize_cell_address
from src.domain.nav_parse.tokens import (
    _build_data_cell_token,
    _each_label,
    _split_send_prefix,
    current_row_token_action,
    current_row_token_amount,
    data_cell_parts_ex,
    data_token_each,
    data_token_fx,
    send_wrapper_fx,
    is_join_token,
    join_template,
    data_token_index,
    data_token_mode,
    data_token_value_kind,
    delay_token_ms,
    image_token_miss_mode,
    image_token_parts,
    is_current_row_token,
    is_current_sheet_token,
    is_data_cell_token,
    is_data_token,
    is_delay_token,
    is_image_token,
    is_now_token,
    is_loop_count_token,
    is_loop_end_token,
    is_loop_rows_token,
    is_skip_token,
    is_stop_token,
    is_text_token,
    is_wait_image_token,
    loop_token_label,
    now_token_format,
    skip_token_flow,
    text_token_content,
)
from src.domain.nav_parse.parse_keys import _escape_quoted_content, _split_plain_key_token
from src.domain.nav_parse.parse_image import _image_label_field, _parse_image_like_bracket


def _format_current_row_token(token: str) -> str:
    """カレント行制御トークンの表示。"""
    action = current_row_token_action(token)
    amount = current_row_token_amount(token)
    if action == "up":
        return f"[CurrentRowUp:{amount}]"
    if action == "down":
        return f"[CurrentRowDown:{amount}]"
    return f"[CurrentRowSet:{amount}]"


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


def _quote_join(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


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


def _format_data_qualifiers(
    kind: str,
    mode: str,
    each: str | None = None,
    fx: tuple[str, ...] = (),
) -> str:
    """値型・整形・送信モード・each の表示接尾辞。"""
    parts: list[str] = []
    if kind in DATA_VALUE_KINDS:
        parts.append(kind)
    parts.extend(fx)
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
        suffix = _format_data_qualifiers(kind, mode, data_token_each(token), data_token_fx(token))
        sheet_disp = _format_sheet_field(sheet)
        return f"[Data:{sheet_disp},{address}{suffix}]"
    data_id = data_token_index(token)
    mode = data_token_mode(token)
    kind = data_token_value_kind(token)
    suffix = _format_data_qualifiers(kind, mode, data_token_each(token), data_token_fx(token))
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
        parts.append(image_token_miss_mode(token) or IMAGE_MISS_SKIP)
    return f"[Image:{','.join(parts)}]"


def _format_token(token: str) -> str:
    inner, mode, each = _split_send_prefix(token)
    if mode is not None:
        body = _format_token(inner)
        fx_part = format_fx_suffix(send_wrapper_fx(token))
        default_mode = "paste" if is_join_token(inner) else SEND_MODE_TYPE
        if mode == default_mode and each is None:
            return f"{body[:-1]}{fx_part}]"
        each_part = f",each={_each_label(each)}" if each is not None else ""
        return f"{body[:-1]}{fx_part},{mode}{each_part}]"
    if is_join_token(token):
        return f"[Join:{_quote_join(join_template(token))}]"
    if is_action_token(token):
        return format_action_token(token)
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
    if is_loop_rows_token(token):
        from src.domain.nav_parse.tokens import loop_rows_empty_column

        column = loop_rows_empty_column(token)
        return f"[LoopRows:empty={column}]" if column else "[LoopRows]"
    if is_loop_count_token(token):
        return loop_token_label(token)
    if is_loop_end_token(token):
        return "[EndLoop]"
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


def format_commands(commands: list["Command"]) -> str:
    """型付きCommand列を正式表記へ書き出す。"""
    return ",".join(_format_token(command.token) for command in commands)


def format_nav_line(tokens: list[str]) -> str:
    """互換adapter: 内部token listを正式表記へ書き出す。"""
    return ",".join(_format_token(token) for token in tokens)
