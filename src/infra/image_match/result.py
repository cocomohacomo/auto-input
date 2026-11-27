"""画像マッチの結果と例外。"""

from __future__ import annotations

from dataclasses import dataclass


class ImageMatchError(Exception):
    """画像マッチ失敗。"""


class ImageMatchTimeout(ImageMatchError):
    """一致処理が制限時間を超えた。ミスとして再検索しない。"""


@dataclass(frozen=True)
class MatchResult:
    """マッチ結果。"""

    x: int
    y: int
    score: float
    template_width: int | None = None
    template_height: int | None = None
