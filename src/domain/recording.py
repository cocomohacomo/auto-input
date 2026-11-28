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
from src.domain.nav_parse import format_nav_line
from src.domain.nav_parse.actions import (
    ACTION_CLICK,
    ACTION_SCROLL,
    ACTION_WINDOW,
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
    tokens: list[str] = []
    held: list[str] = []
    used_with_modifier = False
    text: list[str] = []
    window = ""
    last_time: float | None = None
    last_click: tuple[float, int, int] | None = None

    def flush_text() -> None:
        if text:
            content = "".join(text).replace('"', '""')
            tokens.extend(_parse_one(f'["{content}",key]'))
            text.clear()

    def add_gap(at: float) -> None:
        nonlocal last_time
        if last_time is not None:
            gap = int((at - last_time) * 1000)
            if gap >= GAP_MIN_MS:
                flush_text()
                tokens.append(f"delay:{min(GAP_MAX_MS, round(gap / GAP_STEP_MS) * GAP_STEP_MS)}")
        last_time = at

    def switch_window(title: str) -> None:
        nonlocal window
        title = stable_title(title)
        if title and title != window:
            flush_text()
            tokens.append(action_token(ACTION_WINDOW, title))
            window = title

    for event in events:
        if event.kind == "key":
            modifier = _modifier_of(event.vk)
            if event.up:
                if modifier and modifier in held:
                    if not used_with_modifier and held == [modifier]:
                        add_gap(event.time)
                        tokens.append(_format_key(modifier))
                    held.remove(modifier)
                    if not held:
                        used_with_modifier = False
                continue
            if modifier:
                if modifier not in held:
                    held.append(modifier)
                continue
            name = _key_name(event.vk)
            if name is None:
                continue
            switch_window(event.window_title)
            add_gap(event.time)
            char = _typable_char(name)
            if char is not None and (not held or held == ["shift"]):
                text.append(char.upper() if held == ["shift"] and char.isalpha() else char)
                used_with_modifier = bool(held)
                continue
            flush_text()
            if held:
                used_with_modifier = True
                tokens.append(chord_token(list(held), [name]))
            else:
                tokens.append(name)
        elif event.kind == "click":
            switch_window(event.window_title)
            flush_text()
            if (
                event.button == "left"
                and last_click is not None
                and event.time - last_click[0] <= DOUBLE_CLICK_SEC
                and abs(event.x - last_click[1]) <= DOUBLE_CLICK_PX
                and abs(event.y - last_click[2]) <= DOUBLE_CLICK_PX
                and tokens
                and tokens[-1] == action_token(ACTION_CLICK, str(last_click[1]), str(last_click[2]))
            ):
                tokens[-1] = action_token(ACTION_CLICK, str(last_click[1]), str(last_click[2]), "double")
                last_click = None
                last_time = event.time
                continue
            add_gap(event.time)
            args = [str(event.x), str(event.y)] + (["right"] if event.button == "right" else [])
            tokens.append(action_token(ACTION_CLICK, *args))
            last_click = (event.time, event.x, event.y) if event.button == "left" else None
        elif event.kind == "wheel" and event.delta:
            flush_text()
            previous = tokens[-1] if tokens else ""
            if previous.startswith('act:["scroll"'):
                from src.domain.nav_parse.actions import action_parts

                total = int(action_parts(previous)[1][0]) + event.delta
                tokens.pop()
                if total:
                    tokens.append(action_token(ACTION_SCROLL, str(total)))
            else:
                add_gap(event.time)
                tokens.append(action_token(ACTION_SCROLL, str(event.delta)))
            last_time = event.time
    flush_text()
    return _merge_repeats(tokens)


def _format_key(name: str) -> str:
    return name


def _parse_one(text: str) -> list[str]:
    from src.domain.nav_parse import parse_nav_line

    return parse_nav_line(text)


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
            from src.domain.nav_parse import parse_nav_line

            label = format_nav_line([token])[1:-1]
            result.extend(parse_nav_line(f"[{label}*{count}]"))
        else:
            result.append(token)
    return result


def recording_to_line(events: list[RecordedEvent]) -> str:
    """記録した操作 → コマンド行（正式表記）。何も無ければ空文字。"""
    tokens = recording_to_tokens(events)
    return format_nav_line(tokens) if tokens else ""
