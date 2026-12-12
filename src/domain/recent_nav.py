"""最近使ったコマンドの一覧を更新する（純粋な関数。保存は setting_store、R-30）。"""

from __future__ import annotations

from src.domain.nav_parse import format_commands, parse_nav_commands


def split_recent_tokens(normalized_line: str) -> list[str]:
    """確定した 1 行を、最近使ったコマンドとして記録する単位（1 コマンドずつの正式表記）に分ける。

    コマンド自体にカンマが入る（[Table:1,氏名,key] 等）ので、文字のカンマでは切らない（R-10）。
    """
    if not normalized_line.strip():
        return []
    return [format_commands([command]) for command in parse_nav_commands(normalized_line)]


def merge_recent_tokens(
    recent: list[str],
    normalized_line: str,
    *,
    limit: int,
) -> list[str]:
    """行のコマンドを先頭へ足した新しい一覧（重複は前へ移す。最大 limit 件）。"""
    merged = list(recent)
    for token in reversed(split_recent_tokens(normalized_line)):
        if token in merged:
            merged.remove(token)
        merged.insert(0, token)
    return merged[:limit]
