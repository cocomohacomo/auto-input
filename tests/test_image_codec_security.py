"""受け取ったシナリオに細工した画像データが入っていても、安全に拒否する（v2.8.1）。"""

from __future__ import annotations

import base64
import unittest
import threading
from concurrent.futures import ThreadPoolExecutor
import zlib
from io import BytesIO
from unittest.mock import patch

from PIL import Image

from src.infra import image_codec
from src.infra.image_codec import ImageDataError, decode_png, encode_png


def _wrap(raw: bytes) -> str:
    return base64.b64encode(zlib.compress(raw, 9)).decode("ascii")


def _image_bytes(fmt: str, size: tuple[int, int] = (8, 8)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(buffer, format=fmt)
    return buffer.getvalue()


class TestDecodeAcceptsNormalTemplates(unittest.TestCase):
    def test_round_trip(self) -> None:
        image = Image.new("RGB", (40, 30), (200, 100, 50))
        restored = decode_png(encode_png(image))
        self.assertEqual(restored.size, (40, 30))
        self.assertEqual(restored.getpixel((5, 5)), (200, 100, 50))


class TestDecodeRejectsCraftedData(unittest.TestCase):
    def test_rejects_non_png_formats(self) -> None:
        for fmt in ("BMP", "GIF", "TIFF", "JPEG"):
            with self.subTest(fmt=fmt), self.assertRaises(ImageDataError):
                decode_png(_wrap(_image_bytes(fmt)))

    def test_rejects_broken_base64_and_zlib(self) -> None:
        for data in ("@@not base64@@", base64.b64encode(b"not zlib").decode("ascii"), "日本語"):
            with self.subTest(data=data), self.assertRaises(ImageDataError):
                decode_png(data)

    def test_rejects_zlib_bomb(self) -> None:
        bomb = _wrap(b"\0" * 4096)
        with patch.object(image_codec, "MAX_PNG_BYTES", 1024), self.assertRaises(ImageDataError):
            image_codec._decode_png_cached.__wrapped__(bomb)

    def test_rejects_missing_zlib_checksum_even_when_png_is_readable(self) -> None:
        raw_png = _image_bytes("PNG")
        truncated = base64.b64encode(zlib.compress(raw_png, 9)[:-4]).decode("ascii")
        with self.assertRaises(ImageDataError):
            image_codec._decode_png_cached.__wrapped__(truncated)

    def test_rejects_trailing_bytes_after_zlib_stream(self) -> None:
        raw_png = _image_bytes("PNG")
        with_trailing = base64.b64encode(zlib.compress(raw_png, 9) + b"tail").decode("ascii")
        with self.assertRaises(ImageDataError):
            image_codec._decode_png_cached.__wrapped__(with_trailing)

    def test_rejects_oversized_images(self) -> None:
        data = _wrap(_image_bytes("PNG", (64, 8)))
        with patch.object(image_codec, "MAX_DECODE_SIDE", 32), self.assertRaises(ImageDataError):
            image_codec._decode_png_cached.__wrapped__(data)

    def test_rejects_too_long_text(self) -> None:
        with patch.object(image_codec, "MAX_ENCODED_CHARS", 10), self.assertRaises(ImageDataError):
            image_codec._decode_png_cached.__wrapped__("A" * 11)

    def test_error_is_os_error_for_existing_handlers(self) -> None:
        self.assertTrue(issubclass(ImageDataError, OSError))


class TestDecodeCacheBudget(unittest.TestCase):
    def setUp(self) -> None:
        image_codec._decode_png_cached.cache_clear()

    def tearDown(self) -> None:
        image_codec._decode_png_cached.cache_clear()

    def test_cache_is_limited_by_decoded_pixel_bytes(self) -> None:
        first = encode_png(Image.new("RGB", (10, 10), (1, 2, 3)))
        second = encode_png(Image.new("RGB", (10, 10), (4, 5, 6)))
        with patch.object(image_codec, "DECODE_CACHE_MAX_BYTES", 300):
            decode_png(first)
            decode_png(second)
            self.assertLessEqual(image_codec._decode_cache_bytes_used(), 300)
            self.assertEqual(image_codec._decode_png_cached.cache_info().currsize, 1)
            self.assertEqual(image_codec._decode_png_cached.cache_info().maxsize, 300)

    def test_single_image_over_budget_is_not_cached(self) -> None:
        data = encode_png(Image.new("RGB", (20, 20), (1, 2, 3)))
        with patch.object(image_codec, "DECODE_CACHE_MAX_BYTES", 100):
            restored = decode_png(data)
            self.assertEqual(restored.size, (20, 20))
            self.assertEqual(image_codec._decode_cache_bytes_used(), 0)
            self.assertEqual(image_codec._decode_png_cached.cache_info().currsize, 0)

    def test_concurrent_same_key_decode_is_single_flight(self) -> None:
        data = encode_png(Image.new("RGB", (16, 16), (11, 22, 33)))
        entered = threading.Event()
        release = threading.Event()
        original = image_codec._decode_png_uncached
        calls = 0
        calls_lock = threading.Lock()

        def slow_decode(value: str) -> Image.Image:
            nonlocal calls
            with calls_lock:
                calls += 1
            entered.set()
            if not release.wait(2):
                raise TimeoutError("decode test gate was not released")
            return original(value)

        with patch.object(image_codec, "_decode_png_uncached", side_effect=slow_decode):
            with ThreadPoolExecutor(max_workers=8) as pool:
                futures = [pool.submit(decode_png, data) for _ in range(8)]
                self.assertTrue(entered.wait(1))
                release.set()
                images = [future.result(timeout=3) for future in futures]
        self.assertEqual(calls, 1)
        self.assertTrue(all(image.size == (16, 16) for image in images))
        self.assertEqual(len({id(image) for image in images}), 8)

    def test_public_result_is_a_copy(self) -> None:
        data = encode_png(Image.new("RGB", (8, 8), (10, 20, 30)))
        first = decode_png(data)
        first.putpixel((0, 0), (255, 0, 0))
        second = decode_png(data)
        self.assertEqual(second.getpixel((0, 0)), (10, 20, 30))
        self.assertEqual(image_codec._decode_png_cached.cache_info().hits, 1)


class TestImageCommandReportsBadTemplate(unittest.TestCase):
    def test_bad_template_becomes_image_match_error(self) -> None:
        from src.domain.image_template import ImageTemplate
        from src.domain.nav_parse.tokens import _build_image_token
        from src.infra.image_click import ImageMatchError, _resolve_image_token

        templates = {"1": ImageTemplate(template_id="1", label="x", data=_wrap(_image_bytes("BMP")))}
        with self.assertRaises(ImageMatchError) as caught:
            _resolve_image_token(_build_image_token("1"), templates=templates, default_timeout_ms=1000)
        self.assertIn("データを読めません", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
