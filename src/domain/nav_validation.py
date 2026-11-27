"""遷移コマンドの検証結果。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NavValidationResult:
    """遷移コマンド行の検証結果。"""

    ok: bool
    normalized: str = ""
    error_index: int | None = None
    error_message: str = ""
