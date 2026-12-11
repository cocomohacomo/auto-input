"""画像マッチの結果と例外。"""

from __future__ import annotations

from dataclasses import dataclass


class ImageMatchError(Exception):
    """画像マッチ失敗。"""


class ImageMatchNotFound(ImageMatchError):
    """指定した一致度を満たす画像が検索範囲内に無い。"""



class ImageMatchTimeout(ImageMatchError):
    """1 回の照合が上限時間を超えた。待ち時間が残っていれば、照合が終わるのを待って再検索する。"""


@dataclass(frozen=True)
class MatchResult:
    """マッチ結果。"""

    x: int
    y: int
    score: float
    template_width: int | None = None
    template_height: int | None = None
