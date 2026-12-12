"""記録した操作（キー・クリック・ホイール）をコマンド列にする（C1）。画面に依存しない。

- 修飾キーを押したままのキーは組み合わせ（[Ctrl+C]）、修飾キーだけを押して離したら [Alt] など
- 修飾キー無しで続けて打った文字は 1 つの文字列（["abc",key]。日本語入力の状態に左右されにくい）
- 0.7 秒以上空いたところには待機（100ms 単位、最大 10 秒）
- 操作したウィンドウが変わったら [Window:"タイトル"]、クリックはそのウィンドウ左上からの位置
- 同じ位置で 0.4 秒以内に 2 回クリックしたらダブルクリック、ホイールは続けた分をまとめる
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain import key_names
from src.domain.key_chord import chord_token
from src.domain.nav_parse import format_nav_line, parse_nav_commands
from src.domain.nav_parse.actions import (
    ACTION_CLICK,
    ACTION_SCROLL,
    ACTION_WINDOW,
    action_parts,
    action_token,
)

GAP_MIN_MS = 700
GAP_STEP_MS = 100
GAP_MAX_MS = 10_000
DOUBLE_CLICK_SEC = 0.4
DOUBLE_CLICK_PX = 4
MODIFIER_NAMES = {"ctrl", "shift", "alt", "win"}


@dataclass(frozen=True)
class RecordedEvent:
    """記録した操作 1 つ。kind: key / click / wheel。"""

    time: float
    kind: str
    vk: int = 0
    up: bool = False
    button: str = "left"
    x: int = 0
    y: int = 0
    delta: int = 0
    window_title: str = ""


def stable_title(title: str) -> str:
    """「文書名 - アプリ名」は、変わりにくいアプリ名の側を使う。"""
    text = title.strip()
    if " - " in text:
        return text.rsplit(" - ", 1)[-1].strip() or text
    return text


def _key_name(vk: int) -> str | None:
    key = key_names.key_from_vk(vk)
    return key.name if key is not None else None


def _modifier_of(vk: int) -> str | None:
    name = _key_name(vk)
    if name in MODIFIER_NAMES:
        return name
    return {0x10: "shift", 0x11: "ctrl", 0x12: "alt", 0xA0: "shift", 0xA1: "shift", 0xA2: "ctrl", 0xA3: "ctrl", 0xA4: "alt", 0xA5: "alt", 0x5B: "win", 0x5C: "win"}.get(vk)


def _typable_char(name: str) -> str | None:
    if len(name) == 1 and (name.isalnum()):
        return name
    if name == "space":
        return " "
    return None


def recording_to_tokens(events: list[RecordedEvent]) -> list[str]:
    """記録した操作 → 内部トークン列。"""
    builder = _TokenBuilder()
    for event in events:
        if event.kind == "key":
            builder.key(event)
        elif event.kind == "click":
            builder.click(event)
        elif event.kind == "wheel" and event.delta:
            builder.wheel(event)
    builder.flush_text()
    return _merge_repeats(builder.tokens)


class _TokenBuilder:
    """記録した操作を 1 つずつ受け取り、トークン列を組み立てる。"""

    def __init__(self) -> None:
        self.tokens: list[str] = []
        self.held: list[str] = []  # 押している修飾キー（押した順）
        self.used_with_modifier = False  # 押している修飾キーと一緒に別のキーを押したか
        self.text: list[str] = []  # まだトークンにしていない、続けて打った文字
        self.window = ""
        self.last_time: float | None = None
        self.last_click: tuple[float, int, int] | None = None

    # --- 共通 ---

    def flush_text(self) -> None:
        if self.text:
            content = "".join(self.text).replace('"', '""')
            self.tokens.extend(_parse_one(f'["{content}",key]'))
            self.text.clear()

    def add_gap(self, at: float) -> None:
        if self.last_time is not None:
            gap = int((at - self.last_time) * 1000)
            if gap >= GAP_MIN_MS:
                self.flush_text()
                self.tokens.append(f"delay:{min(GAP_MAX_MS, round(gap / GAP_STEP_MS) * GAP_STEP_MS)}")
        self.last_time = at

    def switch_window(self, title: str) -> None:
        title = stable_title(title)
        if title and title != self.window:
            self.flush_text()
            self.tokens.append(action_token(ACTION_WINDOW, title))
            self.window = title

    # --- 操作の種類ごと ---

    def key(self, event: RecordedEvent) -> None:
        modifier = _modifier_of(event.vk)
        if event.up:
            self._release(modifier, event.time)
            return
        if modifier:
            if modifier not in self.held:
                self.held.append(modifier)
            return
        name = _key_name(event.vk)
        if name is None:
            return
        self.switch_window(event.window_title)
        self.add_gap(event.time)
        char = _typable_char(name)
        if char is not None and (not self.held or self.held == ["shift"]):
            self.text.append(char.upper() if self.held == ["shift"] and char.isalpha() else char)
            self.used_with_modifier = bool(self.held)
            return
        self.flush_text()
        if self.held:
            self.used_with_modifier = True
            self.tokens.append(chord_token(list(self.held), [name]))
        else:
            self.tokens.append(name)

    def _release(self, modifier: str | None, at: float) -> None:
        """キーを離した。修飾キーだけを押して離したら、その修飾キー単体（[Alt] など）。"""
        if not modifier or modifier not in self.held:
            return
        if not self.used_with_modifier and self.held == [modifier]:
            self.add_gap(at)
            self.tokens.append(_format_key(modifier))
        self.held.remove(modifier)
        if not self.held:
            self.used_with_modifier = False

    def click(self, event: RecordedEvent) -> None:
        self.switch_window(event.window_title)
        self.flush_text()
        last = self.last_click
        if last is not None and self._is_second_click(event, last):
            _at, x, y = last
            self.tokens[-1] = action_token(ACTION_CLICK, str(x), str(y), "double")
            self.last_click = None
            self.last_time = event.time
            return
        self.add_gap(event.time)
        args = [str(event.x), str(event.y)] + (["right"] if event.button == "right" else [])
        self.tokens.append(action_token(ACTION_CLICK, *args))
        self.last_click = (event.time, event.x, event.y) if event.button == "left" else None

    def _is_second_click(self, event: RecordedEvent, last: tuple[float, int, int]) -> bool:
        """同じ位置で続けた左クリック（直前のトークンがその 1 回目のクリック）か。"""
        return (
            event.button == "left"
            and event.time - last[0] <= DOUBLE_CLICK_SEC
            and abs(event.x - last[1]) <= DOUBLE_CLICK_PX
            and abs(event.y - last[2]) <= DOUBLE_CLICK_PX
            and bool(self.tokens)
            and self.tokens[-1] == action_token(ACTION_CLICK, str(last[1]), str(last[2]))
        )

    def wheel(self, event: RecordedEvent) -> None:
        """ホイール。続けて回した分は 1 つにまとめる（打ち消し合えば消す）。"""
        self.flush_text()
        previous = self.tokens[-1] if self.tokens else ""
        if previous.startswith('act:["scroll"'):
            total = int(action_parts(previous)[1][0]) + event.delta
            self.tokens.pop()
            if total:
                self.tokens.append(action_token(ACTION_SCROLL, str(total)))
        else:
            self.add_gap(event.time)
            self.tokens.append(action_token(ACTION_SCROLL, str(event.delta)))
        self.last_time = event.time


def _format_key(name: str) -> str:
    return name


def _parse_one(text: str) -> list[str]:
    """公開・保存形式は文字列のまま返し、正規parserだけCommandを使う。"""
    return [command.token for command in parse_nav_commands(text)]


def _merge_repeats(tokens: list[str]) -> list[str]:
    """同じキーが続いたら [Tab*3] にまとめる（単独キーだけ）。"""
    merged: list[str] = []
    counts: list[int] = []
    for token in tokens:
        if merged and token == merged[-1] and key_names.lookup_key(token) is not None:
            counts[-1] += 1
            continue
        merged.append(token)
        counts.append(1)
    result: list[str] = []
    for token, count in zip(merged, counts):
        if count > 1:
            label = format_nav_line([token])[1:-1]
            result.extend(
                command.token
                for command in parse_nav_commands(f"[{label}*{count}]")
            )
        else:
            result.append(token)
    return result


def recording_to_line(events: list[RecordedEvent]) -> str:
    """記録した操作 → コマンド行（正式表記）。何も無ければ空文字。"""
    tokens = recording_to_tokens(events)
    return format_nav_line(tokens) if tokens else ""
