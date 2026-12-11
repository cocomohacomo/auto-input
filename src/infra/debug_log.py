"""デバッグ時のみ標準出力へログを出す。"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any

from src.infra.log_privacy import mask_paths, safe_log_fields


def is_debug_enabled() -> bool:
    """デバッグログ有効か。"""
    return os.environ.get("AUTO_INPUT_DEBUG", "").strip() not in ("", "0", "false", "False")


def _debug_log_path() -> Path | None:
    raw = os.environ.get("AUTO_INPUT_DEBUG_LOG", "").strip()
    if not raw:
        return None
    return Path(raw)


def debug_log(event: str, **fields: Any) -> None:
    """デバッグ段階のときファイルへ出し、環境変数時は標準出力にも出す。"""
    from src.infra.app_log import write

    write("debug", event, **fields)
    if not is_debug_enabled():
        return
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    parts: list[str] = [f"[{ts}] {event}"]
    for key, value in safe_log_fields(fields).items():
        parts.append(f"{key}={mask_paths(repr(value))}")
    line = " ".join(parts)
    try:
        print(line, file=sys.stdout, flush=True)
    except Exception as exc:
        write(
            "debug",
            "debug_log.stdout_write_failed",
            error=repr(exc),
        )
    log_path = _debug_log_path()
    if log_path is None:
        return
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except Exception as exc:
        write(
            "debug",
            "debug_log.file_write_failed",
            error=repr(exc),
            path=str(log_path),
        )
