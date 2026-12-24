"""遷移コマンド文字列のパース（公開 API）。

実装は種類ごとのモジュールに分けている（docs/CODE_REVIEW.md R-32）。ほかのモジュールが
ここから import する名前は末尾の __all__ に並べる。それ以外の名前は各モジュールから import する。

- tokens: 内部トークンの判定・取り出し・組み立て
- parse_keys / parse_image: キー・画像コマンドの解析
- parser: 行の解析（値コマンドと [...] の振り分け）
- formatting: 正式表記への書き出し
- validation: 不正な行の検出（validate_nav_line）
"""

from __future__ import annotations

from src.domain.key_chord import (
    chord_token,
    is_chord_token,
    repeated_chord_token,
)

from src.domain.nav_parse.constants import (
    ABBREV_TO_TOKEN,
    CURRENT_ROW_DOWN_PREFIX,
    CURRENT_ROW_SET_PREFIX,
    CURRENT_ROW_UP_PREFIX,
    CURRENT_SHEET_TOKEN,
    DISPLAY_LABELS,
    LOOP_UNLIMITED,
    SEND_MODE_TYPE,
)
from src.domain.nav_parse.providers import (
    lookup_data_name,
    image_label_generation,
    lookup_image_label,
    notify_image_labels_changed,
    set_nav_label_providers,
)

from src.domain.nav_parse.cell_ref import (
    is_valid_sheet_name,
    normalize_cell_address,
)

from src.domain.nav_parse.actions import (
    action_parts,
    is_action_token,
)
from src.domain.nav_parse.tokens import (
    chord_of,
    current_row_token_action,
    current_row_token_amount,
    data_cell_parts,
    data_token_address,
    data_token_index,
    data_token_mode,
    data_token_sheet,
    data_token_value_kind,
    delay_token_ms,
    format_now_token_value,
    image_token_parts,
    image_token_miss_mode,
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
    is_wait_image_token,
    loop_token_count,
    loop_token_label,
    now_token_format,
    resolve_dynamic_sheet_name,
    skip_token_flow,
    split_repeat_suffix,
    split_send_mode,
    text_token_content,
    value_send_each,
    value_fx,
    data_token_fx,
    send_wrapper_fx,
    value_send_mode,
)
from src.domain.nav_parse.parse_keys import (
    is_clipboard_update_hotkey,
    key_token_base,
    key_token_repeat,
)
from src.domain.nav_parse.parse_image import _image_label_field
from src.domain.nav_parse.formatting import (
    _format_token,
    format_commands,
    format_data_cell_token,
    format_nav_line,
)
from src.domain.nav_parse.parser import (
    now_sheet_format_error,
    parse_nav_commands,
    parse_nav_line,
    upgrade_legacy_notation,
)
from src.domain.nav_parse.validation import (
    preview_normalize,
    nav_line_error,
    validate_nav_line,
)

from src.domain.nav_parse.command import CommandKind


def normalize_nav_line(line: str) -> str:
    """入力を [Ctrl+C] 形式のカンマ区切りへ正規化する。"""
    commands = parse_nav_commands(line)
    if not commands:
        return ""
    return format_commands(commands)


def has_data_tokens(line: str) -> bool:
    """[Table:…] / [Data:…] を含むか。"""
    return any(command.kind is CommandKind.DATA for command in parse_nav_commands(line))


def has_nav_tokens(line: str) -> bool:
    """実行可能な遷移コマンドか。"""
    return bool(parse_nav_commands(line))


# 公開する名前（ほかのモジュール・テストが nav_parse から import しているもの）。
__all__ = [
    "ABBREV_TO_TOKEN",
    "CURRENT_ROW_DOWN_PREFIX",
    "CURRENT_ROW_SET_PREFIX",
    "CURRENT_ROW_UP_PREFIX",
    "CURRENT_SHEET_TOKEN",
    "DISPLAY_LABELS",
    "LOOP_UNLIMITED",
    "SEND_MODE_TYPE",
    "_format_token",
    "_image_label_field",
    "action_parts",
    "chord_of",
    "chord_token",
    "current_row_token_action",
    "current_row_token_amount",
    "data_cell_parts",
    "data_token_address",
    "data_token_index",
    "data_token_mode",
    "data_token_sheet",
    "data_token_value_kind",
    "delay_token_ms",
    "format_commands",
    "format_data_cell_token",
    "format_nav_line",
    "format_now_token_value",
    "has_data_tokens",
    "has_nav_tokens",
    "image_token_parts",
    "image_token_miss_mode",
    "image_token_skip_on_miss",
    "is_action_token",
    "is_bare_now_token",
    "is_chord_token",
    "is_clipboard_update_hotkey",
    "is_current_row_token",
    "is_current_sheet_token",
    "is_data_cell_token",
    "is_data_column_token",
    "is_data_token",
    "is_delay_token",
    "is_generated_text_token",
    "is_image_token",
    "is_loop_count_token",
    "is_loop_end_token",
    "is_loop_rows_token",
    "is_loop_start_token",
    "is_now_token",
    "is_repeat_end_token",
    "is_repeat_start_token",
    "is_skip_token",
    "is_stop_token",
    "is_table_token",
    "is_unlimited_loop_token",
    "is_valid_sheet_name",
    "is_wait_image_token",
    "key_token_base",
    "key_token_repeat",
    "lookup_data_name",
    "image_label_generation",
    "lookup_image_label",
    "notify_image_labels_changed",
    "loop_token_count",
    "loop_token_label",
    "normalize_cell_address",
    "normalize_nav_line",
    "now_sheet_format_error",
    "now_token_format",
    "parse_nav_commands",
    "parse_nav_line",
    "preview_normalize",
    "repeated_chord_token",
    "resolve_dynamic_sheet_name",
    "set_nav_label_providers",
    "skip_token_flow",
    "split_repeat_suffix",
    "split_send_mode",
    "text_token_content",
    "upgrade_legacy_notation",
    "validate_nav_line",
    "nav_line_error",
    "value_send_each",
    "value_fx",
    "data_token_fx",
    "send_wrapper_fx",
    "value_send_mode",
]
