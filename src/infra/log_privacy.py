"""ログに個人の情報を残さないための加工（docs/LOGGING_POLICY.md）。

- 送る文字列（"…" のトークン）は中身を書かず、文字数だけ書く
- ファイルの場所はフォルダを伏せ、ファイル名だけ残す（ユーザー名・社内のフォルダ名が入るため）
"""

from __future__ import annotations

import re

# C:\…  \\server\…  /home/…  /Users/… （区切りまで）。最後の要素（ファイル名）は残す。
_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/]|\\\\[^\\/\s'\"]+[\\/]|/(?:home|Users|mnt|media|tmp)/)"
    r"(?:[^\\/\s'\"]+[\\/])*"
)


def mask_paths(text: str) -> str:
    """文中のファイルの場所を「<path>\\ファイル名」にする。"""
    return _PATH.sub(lambda _m: "<path>\\", text)


def loggable_token(token: str) -> str:
    """ログに書くトークン。送る文字列は中身の代わりに文字数を書く。"""
    from src.domain.nav_parse.command import CommandKind, to_command

    command = to_command(token)
    if command.kind is CommandKind.TEXT:
        return f"text:<{len(command.text)} chars>"
    return token
