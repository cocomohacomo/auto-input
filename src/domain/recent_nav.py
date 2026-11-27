"""最近使用した遷移コマンドトークン。"""

from __future__ import annotations

from src.infra import setting_store


def load_recent_tokens() -> list[str]:
    """最近使用した正規化トークンを読込む。"""
    return setting_store.get_recent_nav_tokens()


def record_recent_tokens(normalized_line: str) -> None:
    """正規化済み行からトークンを記録する。"""
    setting_store.record_recent_nav_tokens(normalized_line)
