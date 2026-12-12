"""ログに個人の情報を残さないための加工（docs/LOGGING_POLICY.md）。

- 送る文字列（"…" のトークン）は中身を書かず、文字数だけ書く
- ファイルの場所はフォルダを伏せ、ファイル名だけ残す（ユーザー名・社内のフォルダ名が入るため）
"""

from __future__ import annotations

import re
import traceback
from types import TracebackType
from typing import Any

# C:\…  \\server\…  /home/…  /Users/… （区切りまで）。最後の要素（ファイル名）は残す。
_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/]|\\\\[^\\/\s'\"]+[\\/]|/(?:home|Users|mnt|media|tmp)/)"
    r"(?:[^\\/\s'\"]+[\\/])*"
)


def mask_paths(text: str) -> str:
    """文中のファイルの場所を「<path>\\ファイル名」にする。"""
    return _PATH.sub(lambda _m: "<path>\\", text)


def safe_exception_fields(
    exc: BaseException,
    tb: TracebackType | None = None,
) -> dict[str, Any]:
    """例外の型とユーザーデータを含まないスタック位置だけを返す。"""
    frames = traceback.extract_tb(tb if tb is not None else exc.__traceback__)
    stack = tuple(
        mask_paths(f"{frame.filename}:{frame.lineno} in {frame.name}")
        for frame in frames
    )
    return {"error_type": type(exc).__name__, "stack": stack}


def safe_log_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """既知の安全な診断メタデータだけを通し、それ以外は値を伏せる。

    denylist は未知の将来フィールドを保護できないため、原則 deny-by-default。
    ファイルパスだけは既存方針に従いディレクトリを伏せてファイル名を残す。
    """
    safe: dict[str, Any] = {}
    numeric_fields = {
        "vk", "row", "steps", "count", "bytes", "duration_ms", "elapsed_ms",
        "rows", "columns", "width", "height", "worker_count", "pending",
        "age_ms", "dropped", "rejected", "size", "attempt", "attempts",
        "timeout_sec", "queue_size", "cache_size", "return_code",
    }
    for key, value in fields.items():
        normalized = key.casefold()
        if normalized == "path" and isinstance(value, str):
            safe[key] = mask_paths(value)
        elif normalized in {"error_type", "event_id", "log_level"} and isinstance(value, str):
            safe[key] = value[:80]
        elif normalized == "stack" and isinstance(value, (tuple, list)):
            safe[key] = tuple(mask_paths(str(item))[:240] for item in value[:40])
        elif normalized in numeric_fields and isinstance(value, (int, float, bool)):
            safe[key] = value
        else:
            safe[key] = "<redacted>"
    return safe

def loggable_token(token: str) -> str:
    """ログに書くトークン。送る文字列は中身の代わりに文字数を書く。"""
    from src.domain.nav_parse.command import CommandKind, to_command

    command = to_command(token)
    if command.kind is CommandKind.TEXT:
        return f"text:<{len(command.text)} chars>"
    return token
