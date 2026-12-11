"""データフォルダ（%APPDATA%\\Auto-Input など）へ出す実行ログ。"""

from __future__ import annotations

import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from src.infra.log_privacy import mask_paths, safe_exception_fields, safe_log_fields
from src.paths import data_dir

LOG_FILE_NAME = "Auto-Input.log"
MAX_LOG_BYTES = 5 * 1024 * 1024
# 上限を超えたら、上限のこの割合まで一度に削る（R-11）。毎行 5 MB を書き直さないため。
TRIM_RATIO = 0.8
DEFAULT_LOG_LEVEL = "info"
LOG_LEVELS: tuple[str, ...] = (
    "off",
    "error",
    "warning",
    "info",
    "debug",
)
LOG_LEVEL_LABELS: dict[str, str] = {
    "off": "出力しない",
    "error": "エラー",
    "warning": "警告",
    "info": "情報",
    "debug": "デバッグ",
}
_RANK = {name: index for index, name in enumerate(LOG_LEVELS)}
_lock = threading.Lock()
_level = DEFAULT_LOG_LEVEL


def normalize_log_level(value: object) -> str:
    """未知の値は情報にする。"""
    text = str(value or "").strip().casefold()
    if text in _RANK:
        return text
    for key, label in LOG_LEVEL_LABELS.items():
        if text == label.casefold():
            return key
    return DEFAULT_LOG_LEVEL


def log_level() -> str:
    """現在の出力段階。"""
    return _level


def configure(level: object) -> None:
    """出力する段階を切り替える。"""
    global _level
    _level = normalize_log_level(level)


def log_path() -> Path:
    """ログファイルのフルパス。未指定ならデータフォルダ（src.paths.data_dir）。"""
    override = os.environ.get("AUTO_INPUT_LOG", "").strip()
    if override:
        return Path(override)
    return data_dir() / LOG_FILE_NAME


def write(level: str, event: str, **fields: Any) -> None:
    """段階に合う行を追記する。失敗しても呼び出し元は続けない。"""
    message_level = str(level or "").strip().casefold()
    if message_level not in _RANK or message_level == "off":
        return
    if _level == "off" or _RANK[message_level] > _RANK[_level]:
        return
    line = _format_line(message_level, event, fields)
    try:
        _append(log_path(), line)
    except OSError:
        return


def write_exception(
    level: str,
    event: str,
    exc: BaseException,
    *,
    with_traceback: bool = False,
) -> None:
    """例外の型と、必要な場合は値を含まないスタック位置を記録する。"""
    fields = safe_exception_fields(exc) if with_traceback else {"error_type": type(exc).__name__}
    write(level, event, **fields)


def _format_line(level: str, event: str, fields: dict[str, Any]) -> str:
    """1 行の本文を組み立てる。"""
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    parts = [f"[{stamp}] {level.upper()} {event}"]
    for key, value in safe_log_fields(fields).items():
        parts.append(f"{key}={mask_paths(repr(value))}")
    return " ".join(parts)


def _append(path: Path, line: str) -> None:
    """末尾へ足し、ファイルが 5MB を超えないように古い行を捨てる。"""
    data = (line + "\n").encode("utf-8")
    if len(data) > MAX_LOG_BYTES:
        data = data[: MAX_LOG_BYTES - 1] + b"\n"
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        size = path.stat().st_size if path.exists() else 0
        if size + len(data) <= MAX_LOG_BYTES:
            with path.open("ab") as handle:
                handle.write(data)
            return
        existing = path.read_bytes() if path.exists() else b""
        trim_to = int(MAX_LOG_BYTES * TRIM_RATIO)
        existing = _tail(existing, max(0, trim_to - len(data)))
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=".rotate.tmp",
            dir=path.parent,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                descriptor = -1
                handle.write(existing + data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                pass


def _tail(existing: bytes, keep: int) -> bytes:
    """末尾 keep バイトを、行頭から残す。"""
    if keep <= 0:
        return b""
    if len(existing) <= keep:
        return existing
    tail = existing[-keep:]
    cut = tail.find(b"\n")
    if cut >= 0:
        return tail[cut + 1 :]
    return b""
