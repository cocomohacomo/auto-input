"""画像の zlib+base64 エンコード。"""

from __future__ import annotations

import base64
import binascii
import threading
import zlib
from collections import OrderedDict, namedtuple
from io import BytesIO

from PIL import Image

MAX_IMAGE_SIDE = 900
# 読み込む側の上限。保存時は 1 辺 900px に縮めるので、通常の画像はこれより十分小さい。
# 他人から受け取ったシナリオに細工したデータが入っていても、展開し過ぎないようにする。
MAX_ENCODED_CHARS = 8 * 1024 * 1024
MAX_PNG_BYTES = 32 * 1024 * 1024
MAX_DECODE_SIDE = 4096
# RGB/RGBA の展開済み画素バッファを合計 64 MiB まで保持する。
# 予算を超える単一画像は decode_png の呼出し元へ返すが、キャッシュには残さない。
DECODE_CACHE_MAX_BYTES = 64 * 1024 * 1024

_CacheInfo = namedtuple("_CacheInfo", "hits misses maxsize currsize")
_decode_cache: OrderedDict[str, tuple[Image.Image, int]] = OrderedDict()
_decode_cache_lock = threading.RLock()
_decode_inflight: dict[str, threading.Event] = {}
_decode_cache_bytes = 0
_decode_cache_hits = 0
_decode_cache_misses = 0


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


def _decode_png_uncached(data: str) -> Image.Image:
    """キャッシュを介さず、検証済み PNG を RGB 画像へ復元する。"""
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


def _image_nbytes(image: Image.Image) -> int:
    """キャッシュが保持する画素バッファの概算バイト数。"""
    return image.width * image.height * len(image.getbands())


def _decode_png_cached(data: str) -> Image.Image:
    """バイト予算付き LRU。同一キーの同時 decode は single-flight に集約する。"""
    global _decode_cache_bytes, _decode_cache_hits, _decode_cache_misses

    while True:
        with _decode_cache_lock:
            cached = _decode_cache.get(data)
            if cached is not None:
                _decode_cache.move_to_end(data)
                _decode_cache_hits += 1
                return cached[0]
            event = _decode_inflight.get(data)
            if event is None:
                event = threading.Event()
                _decode_inflight[data] = event
                _decode_cache_misses += 1
                owner = True
            else:
                owner = False

        if not owner:
            event.wait()
            continue

        try:
            decoded = _decode_png_uncached(data)
            size = _image_nbytes(decoded)
            if size > DECODE_CACHE_MAX_BYTES:
                return decoded
            with _decode_cache_lock:
                while _decode_cache and _decode_cache_bytes + size > DECODE_CACHE_MAX_BYTES:
                    _old_key, (_old_image, old_size) = _decode_cache.popitem(last=False)
                    _decode_cache_bytes -= old_size
                _decode_cache[data] = (decoded, size)
                _decode_cache_bytes += size
            return decoded
        finally:
            with _decode_cache_lock:
                waiter = _decode_inflight.pop(data, None)
                if waiter is not None:
                    waiter.set()

def _decode_cache_clear() -> None:
    """画像キャッシュと統計を初期化する。"""
    global _decode_cache_bytes, _decode_cache_hits, _decode_cache_misses
    with _decode_cache_lock:
        _decode_cache.clear()
        _decode_cache_bytes = 0
        _decode_cache_hits = 0
        _decode_cache_misses = 0


def _decode_cache_info() -> tuple[int, int, int, int]:
    """functools.lru_cache と互換の統計形式（maxsize はバイト予算）。"""
    with _decode_cache_lock:
        return _CacheInfo(
            _decode_cache_hits,
            _decode_cache_misses,
            DECODE_CACHE_MAX_BYTES,
            len(_decode_cache),
        )


def _decode_cache_bytes_used() -> int:
    """テスト・診断用の現在保持バイト数。"""
    with _decode_cache_lock:
        return _decode_cache_bytes


# 既存のセキュリティテスト／内部診断が使う lru_cache 互換フックを維持する。
setattr(_decode_png_cached, "__wrapped__", _decode_png_uncached)
setattr(_decode_png_cached, "cache_clear", _decode_cache_clear)
setattr(_decode_png_cached, "cache_info", _decode_cache_info)


def decode_png(data: str) -> Image.Image:
    """zlib+base64 文字列を PIL Image へ復元する。読めなければ ImageDataError。"""
    return _decode_png_cached(data).copy()
