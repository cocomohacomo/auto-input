"""遷移コマンド文字列のパース（公開 API）。

実装は種類ごとのモジュールに分けている（docs/CODE_REVIEW.md R-32）。ここからは従来どおり
すべての名前を import できる。

- tokens: 内部トークンの判定・取り出し・組み立て
- parse_keys / parse_image: キー・画像コマンドの解析
- parser: 行の解析（値コマンドと [...] の振り分け）
- formatting: 正式表記への書き出し
- validation: 不正な行の検出（validate_nav_line）
"""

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

from src.domain.nav_parse.actions import (  # noqa: F401
    ACTION_SPECS,
    action_parts,
    action_token,
    format_action_token,
    is_action_token,
)
from src.domain.nav_parse.tokens import (  # noqa: F401
    EACH_MODES,
    _EACH_RE,
    _IMAGE_INT_RE,
    _IMAGE_NUMBER_RE,
    _build_current_row_token,
    _build_data_cell_token,
    _build_data_token,
    _build_image_token,
    _build_table_token,
    _build_text_token,
    _column_token_parts,
    _data_token_suffix,
    _each_key_name,
    _each_label,
    _normalize_legacy_hold_separators,
    _split_mode_and_kind,
    _split_send_prefix,
    _take_each,
    chord_of,
    current_row_token_action,
    current_row_token_amount,
    data_cell_parts,
    data_cell_parts_ex,
    data_token_address,
    data_token_each,
    data_token_index,
    data_token_mode,
    data_token_sheet,
    data_token_value_kind,
    delay_token_ms,
    format_now_token_value,
    image_token_parts,
    image_token_skip_on_miss,
    is_bare_now_token,
    is_current_row_token,
    is_current_sheet_token,
    is_data_cell_token,
    is_data_column_token,
    is_data_token,
    is_delay_token,
    is_generated_text_token,
    is_image_token,
    is_now_token,
    is_loop_count_token,
    is_loop_end_token,
    is_loop_rows_token,
    is_loop_start_token,
    is_unlimited_loop_token,
    is_repeat_end_token,
    is_repeat_start_token,
    is_skip_token,
    is_stop_token,
    is_table_token,
    is_text_token,
    is_wait_image_token,
    loop_token_count,
    loop_token_label,
    now_token_format,
    repeat_token_count,
    resolve_dynamic_sheet_name,
    skip_token_flow,
    split_repeat_suffix,
    split_send_mode,
    text_token_content,
    value_send_each,
    value_send_mode,
    wrap_send_mode,
)
from src.domain.nav_parse.parse_keys import (  # noqa: F401
    _build_key_token,
    _escape_quoted_content,
    _parse_caret_modifiers,
    _parse_delay_token,
    _parse_explicit_key_bracket,
    _parse_hold_action_segment,
    _parse_hold_action_segment_at,
    _parse_hold_segment_keys,
    _parse_key_label,
    _parse_key_repeat_at,
    _parse_key_with_repeat,
    _parse_legacy_arrow_hold_bracket,
    _parse_paren_hold_bracket,
    _parse_plus_hold_bracket,
    _parse_quoted_string_inner,
    _parse_standalone_modifier,
    _read_f_key,
    _read_key_name,
    _split_plain_key_token,
    is_clipboard_update_hotkey,
    key_token_base,
    key_token_repeat,
)
from src.domain.nav_parse.parse_image import (  # noqa: F401
    IMAGE_SYNTAX_HINT,
    _IMAGE_WORDS,
    _analyze_image_bracket,
    _image_bracket_error,
    _image_label_field,
    _image_word_typo,
    _is_near_image_word,
    _is_valid_confidence,
    _looks_like_image_param,
    _parse_image_like_bracket,
    _parse_wait_image_bracket_inner,
)
from src.domain.nav_parse.formatting import (  # noqa: F401
    _format_chord_token,
    _format_current_row_token,
    _format_current_sheet_token,
    _format_data_qualifiers,
    _format_data_token,
    _format_image_token,
    _format_now_token,
    _format_sheet_field,
    _format_text_token,
    _format_token,
    _format_wait_image_token,
    _key_display_label,
    _parse_image_bracket_inner,
    format_data_cell_token,
    format_nav_line,
)
from src.domain.nav_parse.parser import (  # noqa: F401
    _LEGACY_BARE_SHEET_NOW_RE,
    _SEND_MODE_SUFFIX_RE,
    _gap_has_significant_content,
    _iter_top_level_brackets,
    _parse_bracket_inner,
    _parse_bracketed_line,
    _parse_caret_gap,
    _parse_caret_hold_modifiers,
    _parse_caret_stream,
    _parse_current_row_bracket_inner,
    _parse_current_row_field,
    _parse_current_sheet_bracket_inner,
    _parse_current_sheet_sheet_field,
    _parse_data_bracket_inner,
    _parse_data_cell_bracket,
    _parse_data_column_bracket,
    _parse_generated_text_with_mode,
    _parse_now_bracket_inner,
    _parse_now_sheet_field,
    _parse_sheet_field,
    _parse_table_bracket_inner,
    _parse_table_bracket_tokens,
    _split_top_level_commas,
    _try_parse_caret_paren_hold,
    _try_parse_caret_plus_hold,
    now_sheet_format_error,
    parse_nav_line,
    upgrade_legacy_notation,
)
from src.domain.nav_parse.validation import (  # noqa: F401
    _clean_with_index_map,
    _data_bracket_error,
    _each_bracket_error,
    _field_is_nested_command,
    _key_bracket_error,
    _locate_bracket_error,
    _locate_caret_gap_error,
    _locate_stream_error,
    _now_bracket_error,
    _loop_balance_error,
    _repeat_balance_error,
    _sheet_field_error,
    preview_normalize,
    validate_nav_line,
)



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
