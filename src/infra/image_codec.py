"""画像の zlib+base64 エンコード。"""

from __future__ import annotations

import base64
import zlib
from functools import lru_cache
from io import BytesIO

from PIL import Image

MAX_IMAGE_SIDE = 900


def encode_png(image: Image.Image, *, max_side: int = MAX_IMAGE_SIDE) -> str:
    """PIL Image を zlib+base64 文字列へ変換する。"""
    converted = image.convert("RGB")
    converted.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buffer = BytesIO()
    converted.save(buffer, format="PNG", optimize=True)
    raw = buffer.getvalue()
    if len(zlib.compress(raw, 9)) > 200 * 1024:
        buffer = BytesIO()
        smaller = converted.resize(
            (max(1, converted.width // 2), max(1, converted.height // 2)),
            Image.Resampling.LANCZOS,
        )
        smaller.save(buffer, format="PNG", optimize=True)
        raw = buffer.getvalue()
    compressed = zlib.compress(raw, 9)
    return base64.b64encode(compressed).decode("ascii")


@lru_cache(maxsize=32)
def _decode_png_cached(data: str) -> Image.Image:
    """同じテンプレート文字列の展開結果を再利用する。"""
    compressed = base64.b64decode(data.encode("ascii"))
    raw = zlib.decompress(compressed)
    return Image.open(BytesIO(raw)).convert("RGB")


def decode_png(data: str) -> Image.Image:
    """zlib+base64 文字列を PIL Image へ復元する。"""
    return _decode_png_cached(data).copy()
