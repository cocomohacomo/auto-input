"""nav_parse 定数・正規表現。"""

from __future__ import annotations

import re

from src.domain.cell_value import (
    VALUE_KIND_DISPLAY,
    VALUE_KINDS,
)
from src.domain.key_chord import MODIFIER_KEYS

# キャレット記法では略記（d=Down, e=Enter, l=Left …）の並びとぶつかる別名。
# ブラケット内（[Del]）でだけ受け付ける。例: キャレットの del は Down,Enter,Left のまま。
BRACKET_ONLY_KEY_ALIASES = frozenset({"del"})
# 数字キーを単独で押すための記法 [Key:1]（[1] は 1ms 待機になるため）。
KEY_BRACKET_PREFIX = "key:"

HOTKEY_REPEAT_SUFFIX_RE = re.compile(r"^\*(?P<repeat>\d+)$")

CARET_MODIFIER_CHARS = "^+!#"
CARET_TO_MOD: dict[str, str] = {
    "^": "ctrl",
    "+": "shift",
    "!": "alt",
    "#": "win",
}
MODIFIER_ORDER = MODIFIER_KEYS  # 表示・正規化の並び（key_chord と共通）
MODIFIER_LABELS: dict[str, str] = {
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
}

ABBREV_TO_TOKEN: dict[str, str] = {
    "t": "tab",
    "s": "space",
    "e": "enter",
    "u": "up",
    "d": "down",
    "l": "left",
    "r": "right",
}

KEY_ALIASES: tuple[tuple[str, str], ...] = tuple(
    sorted(
        (
            ("printscreen", "prtsc"),
            ("prtsc", "prtsc"),
            ("space", "space"),
            ("enter", "enter"),
            ("escape", "esc"),
            ("tab", "tab"),
            ("home", "home"),
            ("right", "right"),
            ("left", "left"),
            ("down", "down"),
            ("up", "up"),
            ("end", "end"),
            ("esc", "esc"),
            ("backspace", "backspace"),
            ("delete", "delete"),
            ("pageup", "pageup"),
            ("pagedown", "pagedown"),
            ("insert", "insert"),
            # 別名（Q-10）。正規化すると正式名になる。
            ("del", "delete"),
            ("ins", "insert"),
            ("pgup", "pageup"),
            ("pgdn", "pagedown"),
            ("return", "enter"),
            ("bksp", "backspace"),
        ),
        key=lambda item: len(item[0]),
        reverse=True,
    )
)

DISPLAY_LABELS: dict[str, str] = {
    "tab": "Tab",
    "space": "Space",
    "enter": "Enter",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "esc": "Esc",
    "home": "Home",
    "end": "End",
    "prtsc": "PrtSc",
    "backspace": "Backspace",
    "delete": "Delete",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "insert": "Insert",
    "shift": "Shift",
    "ctrl": "Ctrl",
    "alt": "Alt",
    "win": "Win",
}

MODIFIER_ALIASES: dict[str, str] = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "shift": "shift",
    "win": "win",
    "windows": "win",
}
STANDALONE_MODIFIER_TOKENS = frozenset(MODIFIER_ALIASES.values())
MODIFIER_NAME_ALIASES: tuple[tuple[str, str], ...] = tuple(
    sorted(
        MODIFIER_ALIASES.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    )
)

DELAY_PREFIX = "delay:"
LEGACY_HOLD_SEP = "→"
TEXT_PREFIX = "text:"
IMAGE_PREFIX = "image:"
WAIT_IMAGE_PREFIX = "waitimage:"
DATA_PREFIX = "data:"
TABLE_PREFIX = "table:"
NOW_PREFIX = "now:"
CURRENT_SHEET_TOKEN = "currentsheet"
CURRENT_ROW_UP_PREFIX = "currentrowup:"
CURRENT_ROW_DOWN_PREFIX = "currentrowdown:"
CURRENT_ROW_SET_PREFIX = "currentrowset:"
SKIP_PREFIX = "skip:"
STOP_TOKEN = "stop"
REPEAT_START_PREFIX = "repeat:"
REPEAT_END_TOKEN = "endrepeat"
MAX_COMMAND_REPEAT = 999
# 値を送る方法（送信モード）。値コマンド（文字列・日時・シート名・表・セル）で共通。
#   paste: クリップボード経由で貼り付け（Ctrl+V）
#   type : Unicode で 1 文字ずつ直接入力（VK_PACKET）
#   key  : 現在のキー配列の実キーで 1 文字ずつ打鍵（VkKeyScan）
SEND_MODE_PASTE = "paste"
SEND_MODE_TYPE = "type"
SEND_MODE_KEY = "key"
SEND_MODES = frozenset({SEND_MODE_PASTE, SEND_MODE_TYPE, SEND_MODE_KEY})
# 表・セルは旧 append（= type）も受け付ける。
DATA_MODES = frozenset(SEND_MODES | {"append"})
# 文字列・日時・シート名に既定以外の送信モードを付けた内部トークン:
#   send:<mode>:<元の値トークン>   例: send:key:text:123456 / send:paste:now:
SEND_PREFIX = "send:"
DATA_VALUE_KINDS = VALUE_KINDS
DATA_VALUE_KIND_DISPLAY = VALUE_KIND_DISPLAY
IMAGE_CLICK_MODES = frozenset({"left", "right", "double"})
IMAGE_MISS_SKIP = "skip"
IMAGE_MISS_MODES = frozenset({IMAGE_MISS_SKIP})
DATA_BRACKET_RE = re.compile(
    r"^Data:\s*(\d+)\s*(?:,(.*))?$",
    re.IGNORECASE,
)
TABLE_BRACKET_RE = re.compile(
    r"^Table:\s*(\d+)\s*(?:,(.*))?$",
    re.IGNORECASE,
)
TABLE_PREFIX_BODY_RE = re.compile(r"^Table:(.*)$", re.IGNORECASE)
CURRENT_ROW_BRACKET_RE = re.compile(
    r"^CurrentRow(Up|Down|Set):(\d+)$",
    re.IGNORECASE,
)
DATA_PREFIX_BODY_RE = re.compile(r"^Data:(.*)$", re.IGNORECASE)
DATA_CELL_PREFIX = "data:cell:"
CELL_ADDRESS_RE = re.compile(
    r"^\$?([A-Za-z]{1,3})\$?([1-9]\d{0,6})$",
)
EXCEL_MAX_COL = 16384
EXCEL_MAX_ROW = 1_048_576
EXCEL_MAX_SHEET_NAME = 31
EXCEL_INVALID_SHEET_CHARS = frozenset(r"\/?*[]:")
IMAGE_BRACKET_PREFIX_RE = re.compile(r"^Image:(.+)$", re.IGNORECASE)
F_KEY_PATTERN = re.compile(r"f(1[0-2]|[1-9])", re.IGNORECASE)
