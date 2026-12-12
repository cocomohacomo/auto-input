"""マウス・ウィンドウ・IME・値の保存などの操作コマンド（v2.7 で追加）。

書き方（正式表記）:
    [IME:off] / [IME:on]                 日本語入力のオフ / オン
    [WaitImageGone:ID] [WaitImageGone:ID,5000]   画像が消えるまで待つ（ms は省略可）
    [WaitWindow:"タイトル"] [WaitWindow:"タイトル",5000]   タイトルを含むウィンドウが前面に来るまで待つ
    [Window:"タイトル"]                  タイトルを含むウィンドウを前面にする
    [Run:"C:\\path\\app.exe"] [Run:"app.exe","引数"]     アプリを起動する
    [Click:x,y] [Click:x,y,right] [Click:x,y,double]   入力先ウィンドウ左上からの位置をクリック
    [Move:x,y]                           入力先ウィンドウ左上からの位置へマウスを移す
    [Drag:x1,y1,x2,y2]                   ドラッグ（入力先ウィンドウ左上からの位置）
    [Scroll:-3]                          マウスホイール（正で上、負で下。1 = 1 ノッチ）
    [Save:名前] / [Load:名前]            クリップボードの内容を名前を付けて保存 / 貼り付け

内部トークンは "act:" + JSON 配列（[名前, 引数…]）。引数はすべて文字列。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

ACTION_PREFIX = "act:"

ACTION_IME = "ime"
ACTION_WAIT_IMAGE_GONE = "waitimagegone"
ACTION_WAIT_WINDOW = "waitwindow"
ACTION_WINDOW = "window"
ACTION_RUN = "run"
ACTION_CLICK = "click"
ACTION_MOVE = "move"
ACTION_DRAG = "drag"
ACTION_SCROLL = "scroll"
ACTION_SAVE = "save"
ACTION_LOAD = "load"
ACTION_CONFIRM = "confirm"
ACTION_SCREENSHOT = "screenshot"
ACTION_WRITE_BACK = "writeback"
ACTION_WAIT_WINDOW_GONE = "waitwindowgone"
# [Confirm] / [Screenshot] は引数なしでも書ける。
NO_ARG_ACTIONS = frozenset({ACTION_CONFIRM, ACTION_SCREENSHOT})
MAX_CONFIRM_LEN = 200
MAX_SCREENSHOT_NAME_LEN = 80
MAX_WRITE_BACK_LEN = 1000
_BAD_FILE_CHARS = set('\\/:*?"<>|')

CLICK_MODES = ("left", "right", "double")
MAX_WAIT_MS = 600_000
MAX_SCROLL = 100
MAX_COORD = 20_000
_NAME_RE = re.compile(r"^[^\s\[\]\",:]{1,32}$")
_INT_RE = re.compile(r"^[+-]?\d+$")


def action_token(name: str, *args: str) -> str:
    return ACTION_PREFIX + json.dumps([name, *args], ensure_ascii=False)


def is_action_token(token: str) -> bool:
    return token.startswith(ACTION_PREFIX)


def action_parts(token: str) -> tuple[str, list[str]]:
    """内部トークン → (名前, 引数)。"""
    values = json.loads(token[len(ACTION_PREFIX) :])
    return str(values[0]), [str(value) for value in values[1:]]


def split_action_args(text: str) -> list[str] | None:
    """カンマ区切りの引数。"…" の中のカンマでは切らない（"" は " 1 文字）。不正なら None。"""
    args: list[str] = []
    current: list[str] = []
    quoted = False
    was_quoted = False
    index = 0
    while index < len(text):
        ch = text[index]
        if quoted:
            if ch == '"':
                if text[index + 1 : index + 2] == '"':
                    current.append('"')
                    index += 2
                    continue
                quoted = False
            else:
                current.append(ch)
        elif ch == '"':
            if "".join(current).strip():
                return None
            current = []
            quoted = True
            was_quoted = True
        elif ch == ",":
            args.append("".join(current) if was_quoted else "".join(current).strip())
            current, was_quoted = [], False
        elif was_quoted and not ch.isspace():
            return None
        else:
            current.append(ch)
        index += 1
    if quoted:
        return None
    args.append("".join(current) if was_quoted else "".join(current).strip())
    return args


def _quote(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


def _int_in(text: str, low: int, high: int) -> bool:
    return bool(_INT_RE.match(text)) and low <= int(text) <= high


@dataclass(frozen=True)
class ActionSpec:
    """操作コマンド 1 種類の書き方。"""

    name: str
    label: str
    check: Callable[[list[str]], str | None]
    normalize: Callable[[list[str]], list[str]]
    format: Callable[[list[str]], str]


def _check_ime(args: list[str]) -> str | None:
    if len(args) != 1 or args[0].casefold() not in ("on", "off"):
        return "[IME:on] か [IME:off] と書いてください"
    return None


def _check_wait(kind: str, *, title: bool) -> Callable[[list[str]], str | None]:
    def check(args: list[str]) -> str | None:
        if not 1 <= len(args) <= 2 or not args[0].strip():
            what = '"タイトル"' if title else "画像ID"
            return f"[{kind}:{what}] または [{kind}:{what},待つ時間(ms)] と書いてください"
        if len(args) == 2 and args[1] and not _int_in(args[1], 0, MAX_WAIT_MS):
            return f"待つ時間は 0〜{MAX_WAIT_MS} の整数(ms)で書いてください"
        return None

    return check


def _check_window(args: list[str]) -> str | None:
    if len(args) != 1 or not args[0].strip():
        return '[Window:"タイトルの一部"] と書いてください'
    return None


def _check_run(args: list[str]) -> str | None:
    if not 1 <= len(args) <= 2 or not args[0].strip():
        return '[Run:"実行ファイルのパス"] または [Run:"パス","引数"] と書いてください'
    return None


def _check_point(name: str, count: int, *, modes: bool = False) -> Callable[[list[str]], str | None]:
    def check(args: list[str]) -> str | None:
        coords = args[:count]
        extra = args[count:]
        ok = len(coords) == count and all(_int_in(value, -MAX_COORD, MAX_COORD) for value in coords)
        if modes:
            ok = ok and len(extra) <= 1 and (not extra or extra[0].casefold() in CLICK_MODES)
        else:
            ok = ok and not extra
        if ok:
            return None
        if name == "Click":
            return "[Click:x,y] / [Click:x,y,right] / [Click:x,y,double] と書いてください（入力先の左上からの位置）"
        if name == "Drag":
            return "[Drag:x1,y1,x2,y2] と書いてください（入力先の左上からの位置）"
        return f"[{name}:x,y] と書いてください（入力先の左上からの位置）"

    return check


def _check_scroll(args: list[str]) -> str | None:
    if len(args) != 1 or not _int_in(args[0], -MAX_SCROLL, MAX_SCROLL) or int(args[0]) == 0:
        return f"[Scroll:3]（上へ）/ [Scroll:-3]（下へ）と書いてください（±{MAX_SCROLL} まで、0 は不可）"
    return None


def _check_name(kind: str) -> Callable[[list[str]], str | None]:
    def check(args: list[str]) -> str | None:
        if len(args) != 1 or not _NAME_RE.match(args[0]):
            return f"[{kind}:名前] と書いてください（空白・カンマ・括弧・引用符を含まない 32 文字まで）"
        return None

    return check


def _check_confirm(args: list[str]) -> str | None:
    if len(args) > 1 or (args and len(args[0]) > MAX_CONFIRM_LEN):
        return f'[Confirm] または [Confirm:"確認の文"] と書いてください（{MAX_CONFIRM_LEN} 文字まで）'
    return None


def _check_screenshot(args: list[str]) -> str | None:
    if len(args) > 1:
        return '[Screenshot] または [Screenshot:"ファイル名"] と書いてください'
    if args:
        name = args[0].strip()
        if not name or len(name) > MAX_SCREENSHOT_NAME_LEN or any(ch in _BAD_FILE_CHARS for ch in name):
            return (
                "ファイル名に \\ / : * ? \" < > | は使えません"
                f"（{MAX_SCREENSHOT_NAME_LEN} 文字まで。{{行}} {{日付}} {{時刻}} {{フロー}} を置き換えます）"
            )
    return None


def _check_write_back(args: list[str]) -> str | None:
    if not 1 <= len(args) <= 2 or not _NAME_RE.match(args[0]):
        return (
            '[WriteBack:項目名] または [WriteBack:項目名,"書く文字"] と書いてください'
            "（項目名は空白・カンマ・括弧・引用符を含まない 32 文字まで）"
        )
    if len(args) == 2 and len(args[1]) > MAX_WRITE_BACK_LEN:
        return f"書く文字は {MAX_WRITE_BACK_LEN} 文字までです"
    return None


def _ints(args: list[str]) -> list[str]:
    return [str(int(value)) if _INT_RE.match(value) else value for value in args]


def _wait_normalize(args: list[str]) -> list[str]:
    if len(args) == 2 and args[1]:
        return [args[0].strip() if args[0] == args[0].strip() else args[0], str(int(args[1]))]
    return [args[0]]


def _image_wait_format(args: list[str]) -> str:
    return "[WaitImageGone:" + ",".join(args) + "]"


def _window_wait_format(args: list[str]) -> str:
    rest = f",{args[1]}" if len(args) > 1 else ""
    return f"[WaitWindow:{_quote(args[0])}{rest}]"


ACTION_SPECS: dict[str, ActionSpec] = {
    spec.name: spec
    for spec in (
        ActionSpec(
            ACTION_IME,
            "IME",
            _check_ime,
            lambda a: [a[0].casefold()],
            lambda a: f"[IME:{a[0]}]",
        ),
        ActionSpec(
            ACTION_WAIT_IMAGE_GONE,
            "WaitImageGone",
            _check_wait("WaitImageGone", title=False),
            lambda a: [a[0].strip(), *([str(int(a[1]))] if len(a) == 2 and a[1] else [])],
            _image_wait_format,
        ),
        ActionSpec(
            ACTION_WAIT_WINDOW,
            "WaitWindow",
            _check_wait("WaitWindow", title=True),
            _wait_normalize,
            _window_wait_format,
        ),
        ActionSpec(ACTION_WINDOW, "Window", _check_window, lambda a: [a[0]], lambda a: f"[Window:{_quote(a[0])}]"),
        ActionSpec(
            ACTION_RUN,
            "Run",
            _check_run,
            lambda a: [a[0], *([a[1]] if len(a) == 2 and a[1] else [])],
            lambda a: "[Run:" + ",".join(_quote(value) for value in a) + "]",
        ),
        ActionSpec(
            ACTION_CLICK,
            "Click",
            _check_point("Click", 2, modes=True),
            lambda a: _ints(a[:2]) + ([a[2].casefold()] if len(a) == 3 and a[2].casefold() != "left" else []),
            lambda a: "[Click:" + ",".join(a) + "]",
        ),
        ActionSpec(
            ACTION_MOVE,
            "Move",
            _check_point("Move", 2),
            _ints,
            lambda a: "[Move:" + ",".join(a) + "]",
        ),
        ActionSpec(
            ACTION_DRAG,
            "Drag",
            _check_point("Drag", 4),
            _ints,
            lambda a: "[Drag:" + ",".join(a) + "]",
        ),
        ActionSpec(
            ACTION_SCROLL,
            "Scroll",
            _check_scroll,
            _ints,
            lambda a: f"[Scroll:{a[0]}]",
        ),
        ActionSpec(
            ACTION_WAIT_WINDOW_GONE,
            "WaitWindowGone",
            _check_wait("WaitWindowGone", title=True),
            _wait_normalize,
            lambda a: f"[WaitWindowGone:{_quote(a[0])}" + (f",{a[1]}" if len(a) > 1 else "") + "]",
        ),
        ActionSpec(
            ACTION_CONFIRM,
            "Confirm",
            _check_confirm,
            lambda a: [a[0]] if a and a[0].strip() else [],
            lambda a: f"[Confirm:{_quote(a[0])}]" if a else "[Confirm]",
        ),
        ActionSpec(
            ACTION_SCREENSHOT,
            "Screenshot",
            _check_screenshot,
            lambda a: [a[0].strip()] if a else [],
            lambda a: f"[Screenshot:{_quote(a[0])}]" if a else "[Screenshot]",
        ),
        ActionSpec(
            ACTION_WRITE_BACK,
            "WriteBack",
            _check_write_back,
            lambda a: [a[0], *([a[1]] if len(a) == 2 else [])],
            lambda a: f"[WriteBack:{a[0]}" + (f",{_quote(a[1])}" if len(a) > 1 else "") + "]",
        ),
        ActionSpec(ACTION_SAVE, "Save", _check_name("Save"), lambda a: [a[0]], lambda a: f"[Save:{a[0]}]"),
        ActionSpec(ACTION_LOAD, "Load", _check_name("Load"), lambda a: [a[0]], lambda a: f"[Load:{a[0]}]"),
    )
}
_BY_LABEL = {spec.label.casefold(): spec for spec in ACTION_SPECS.values()}


def _split_name(inner: str) -> tuple[ActionSpec, str | None] | None:
    head, sep, body = inner.strip().partition(":")
    spec = _BY_LABEL.get(head.strip().casefold())
    if spec is None:
        return None
    if not sep:
        if spec.name not in NO_ARG_ACTIONS:
            return None
        return spec, None
    return spec, body


def parse_action_inner(inner: str) -> str | None:
    """[…] の中身が操作コマンドなら内部トークン。違う・誤りなら None。"""
    found = _split_name(inner)
    if found is None:
        return None
    spec, body = found
    args = [] if body is None else split_action_args(body)
    if args is None or spec.check(args) is not None:
        return None
    return action_token(spec.name, *spec.normalize(args))


def action_bracket_error(inner: str) -> str | None:
    """操作コマンドの名前なのに書き方が誤っているときの説明。"""
    found = _split_name(inner)
    if found is None:
        return None
    spec, body = found
    args = [] if body is None else split_action_args(body)
    if args is None:
        return f"[{spec.label}:…] の引用符の対応が不正です"
    return spec.check(args)


def format_action_token(token: str) -> str:
    name, args = action_parts(token)
    return ACTION_SPECS[name].format(args)
