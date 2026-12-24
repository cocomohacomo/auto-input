"""画像マッチエンジン（numpy による正規化相互相関）。

numpy は読み込みに時間とメモリがかかるので、画像を探すときまで読み込まない。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.infra.image_match.ncc_engine import ImageMatchEngine

__all__ = ["get_image_match_engine"]


def get_image_match_engine() -> ImageMatchEngine:
    """共有の画像マッチエンジン（src.infra.image_match.ncc_engine）。"""
    from src.infra.image_match.ncc_engine import get_image_match_engine as _get

    return _get()
