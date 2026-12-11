"""画像の zlib+base64 エンコード。"""

from __future__ import annotations

import base64
import binascii
import zlib
from functools import lru_cache
from io import BytesIO

from PIL import Image

MAX_IMAGE_SIDE = 900
# 読み込む側の上限。保存時は 1 辺 900px に縮めるので、通常の画像はこれより十分小さい。
# 他人から受け取ったシナリオに細工したデータが入っていても、展開し過ぎないようにする。
MAX_ENCODED_CHARS = 8 * 1024 * 1024
MAX_PNG_BYTES = 32 * 1024 * 1024
MAX_DECODE_SIDE = 4096


class ImageDataError(OSError):
    """画像テンプレートのデータを読めない（壊れている・PNG ではない・大き過ぎる）。"""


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


def _inflate_limited(compressed: bytes) -> bytes:
    """zlib を展開する。サイズ上限・ストリーム終端・末尾データを検証する。"""
    inflater = zlib.decompressobj()
    # 上限 + 1 バイトまでに制限して展開し、超過を確実に検出する。
    raw = inflater.decompress(compressed, MAX_PNG_BYTES + 1)
    if len(raw) > MAX_PNG_BYTES or inflater.unconsumed_tail:
        raise ImageDataError("画像データが大き過ぎます")
    # PNG 本体が読めても、外側の zlib チェックサムが欠けたデータは破損として拒否する。
    if not inflater.eof:
        raise ImageDataError("画像データが途中で終わっています")
    # 正規のエンコードは zlib ストリーム 1 個だけ。連結・余分な末尾データは拒否する。
    if inflater.unused_data:
        raise ImageDataError("画像データの末尾に不要なデータがあります")
    return raw


@lru_cache(maxsize=32)
def _decode_png_cached(data: str) -> Image.Image:
    """同じテンプレート文字列の展開結果を再利用する。"""
    if len(data) > MAX_ENCODED_CHARS:
        raise ImageDataError("画像データが大き過ぎます")
    try:
        compressed = base64.b64decode(data.encode("ascii"), validate=True)
        raw = _inflate_limited(compressed)
        # PNG 以外の形式（細工しやすい TIFF・PDF など）は開かない。
        with Image.open(BytesIO(raw), formats=["PNG"]) as image:
            width, height = image.size
            if width <= 0 or height <= 0 or width > MAX_DECODE_SIDE or height > MAX_DECODE_SIDE:
                raise ImageDataError(f"画像の大きさが範囲外です（{width}×{height}）")
            return image.convert("RGB")
    except ImageDataError:
        raise
    except (UnicodeEncodeError, binascii.Error, zlib.error, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ImageDataError(f"画像データを読めません（{exc}）") from exc


def decode_png(data: str) -> Image.Image:
    """zlib+base64 文字列を PIL Image へ復元する。読めなければ ImageDataError。"""
    return _decode_png_cached(data).copy()
