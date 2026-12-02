"""読み込むシナリオに含まれる、アプリの起動・ウィンドウの切り替えを洗い出す（P1-13）。

人から受け取ったシナリオに [Run:…] があると、実行したときに任意のアプリが起動する。
読み込む前に一覧を見せて確認できるようにする。
"""

from __future__ import annotations

from collections.abc import Sequence

from src.domain.nav_parse import parse_nav_line
from src.domain.nav_parse.actions import (
    ACTION_RUN,
    ACTION_WINDOW,
    action_parts,
    format_action_token,
    is_action_token,
)

REVIEWED_ACTIONS = (ACTION_RUN, ACTION_WINDOW)


def launch_commands(commands: Sequence[str]) -> list[tuple[int, str]]:
    """(フロー番号（1 から）, 正式表記) の一覧。[Run] と [Window] だけ。"""
    found: list[tuple[int, str]] = []
    for order, line in enumerate(commands, start=1):
        for token in parse_nav_line(line or ""):
            if not is_action_token(token):
                continue
            name, _args = action_parts(token)
            if name in REVIEWED_ACTIONS:
                found.append((order, format_action_token(token)))
    return found


def launch_confirmation_text(found: Sequence[tuple[int, str]], *, limit: int = 10) -> str:
    """確認ダイアログの本文。"""
    lines = [
        "このシナリオには、実行するとアプリを起動したり、ウィンドウを切り替えたりするコマンドがあります。",
        "",
    ]
    lines += [f"  フロー {order}: {text}" for order, text in found[:limit]]
    if len(found) > limit:
        lines.append(f"  ほか {len(found) - limit} 件")
    lines += ["", "信頼できるシナリオだけを読み込んでください。読み込みますか？"]
    return "\n".join(lines)
