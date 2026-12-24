"""numpy 版画像マッチ（正規化相互相関）のテスト。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from src.infra.image_match import ncc_engine
from src.infra.image_match.ncc_engine import (
    ImageMatchEngine,
    _fast_len,
    _Screen,
    _second_peak_score,
    match_template_ccoeff_normed,
)
from src.infra.image_match.result import (
    ImageMatchError,
    ImageMatchNotFound,
    ImageMatchTimeout,
)

try:
    import cv2
except ImportError:  # 配布物には入れない。手元にあれば突き合わせる。
    cv2 = None


def _pattern(width: int, height: int) -> Image.Image:
    image = Image.new("RGB", (width, height))
    pixels = image.load()
    assert pixels is not None
    for y in range(height):
        for x in range(width):
            pixels[x, y] = (
                (x * 17 + y * 9) % 180 + 40,
                (x * 11 + y * 13) % 160 + 50,
                (x * 5 + y * 19) % 140 + 60,
            )
    return image


def _direct_ccoeff_normed(screen: np.ndarray, tpl: np.ndarray) -> np.ndarray:
    """定義どおりに計算した TM_CCOEFF_NORMED（平らな窓は 0）。"""
    th, tw = tpl.shape
    rows, cols = screen.shape[0] - th + 1, screen.shape[1] - tw + 1
    t = tpl - tpl.mean()
    out = np.zeros((rows, cols))
    for y in range(rows):
        for x in range(cols):
            w = screen[y : y + th, x : x + tw]
            w = w - w.mean()
            den = np.sqrt((w * w).sum() * (t * t).sum())
            out[y, x] = (w * t).sum() / den if den > 0 else 0.0
    return out


class TestMatchTemplate(unittest.TestCase):
    """相関の計算そのもの。"""

    def test_second_peak_uses_values_outside_winner_neighborhood(self) -> None:
        result = np.arange(35, dtype=np.float64).reshape(5, 7)
        original = result.copy()
        # Winner at (3, 2), suppressing a clipped 3x3 neighborhood.
        expected = original.copy()
        expected[1:4, 2:5] = -1.0
        self.assertEqual(_second_peak_score(result, (3, 2), 1, 1), float(expected.max()))
        np.testing.assert_array_equal(result, original)

    def test_second_peak_returns_negative_one_when_neighborhood_covers_result(self) -> None:
        result = np.ones((3, 4), dtype=np.float64)
        self.assertEqual(_second_peak_score(result, (1, 1), 10, 10), -1.0)

    def test_second_peak_matches_masked_reference_across_edges_and_sizes(self) -> None:
        rng = np.random.default_rng(20261211)
        shapes = ((1, 1), (2, 5), (5, 2), (5, 7), (12, 9))
        for height, width in shapes:
            result = rng.uniform(-1.0, 1.0, size=(height, width))
            points = {
                (0, 0),
                (width - 1, 0),
                (0, height - 1),
                (width - 1, height - 1),
                (width // 2, height // 2),
            }
            sizes = ((1, 1), (2, 3), (width, height), (width + 1, height + 1))
            for x, y in points:
                for template_w, template_h in sizes:
                    with self.subTest(
                        shape=(height, width),
                        point=(x, y),
                        template=(template_w, template_h),
                    ):
                        expected = result.copy()
                        y0 = max(0, y - template_h)
                        y1 = min(height, y + template_h + 1)
                        x0 = max(0, x - template_w)
                        x1 = min(width, x + template_w + 1)
                        expected[y0:y1, x0:x1] = -1.0
                        self.assertEqual(
                            _second_peak_score(result, (x, y), template_w, template_h),
                            float(expected.max()),
                        )

    def test_fast_len(self) -> None:
        self.assertEqual(_fast_len(1), 1)
        self.assertEqual(_fast_len(7), 8)
        self.assertEqual(_fast_len(1080), 1080)
        self.assertEqual(_fast_len(1031), 1080)
        for n in range(1, 200):
            m = _fast_len(n)
            self.assertGreaterEqual(m, n)
            r = m
            for p in (2, 3, 5):
                while r % p == 0:
                    r //= p
            self.assertEqual(r, 1)

    def test_memory_estimates_grow_with_screen_dimensions(self) -> None:
        small = ncc_engine._estimate_screen_memory_bytes(1080, 1920)
        large = ncc_engine._estimate_screen_memory_bytes(2160, 3840)
        self.assertGreater(large, small)
        self.assertGreater(
            ncc_engine._estimate_worker_memory_bytes(2160, 3840),
            ncc_engine._estimate_worker_memory_bytes(1080, 1920),
        )

    def test_worker_count_adapts_to_memory_budget(self) -> None:
        base = ncc_engine._estimate_screen_memory_bytes(100, 100)
        per_worker = ncc_engine._estimate_worker_memory_bytes(100, 100)
        with patch.object(ncc_engine.os, "cpu_count", return_value=8):
            self.assertEqual(
                ncc_engine._worker_count(8, 100, 100, budget_bytes=base + per_worker * 2),
                2,
            )
            self.assertEqual(
                ncc_engine._worker_count(8, 100, 100, budget_bytes=base),
                1,
            )
            self.assertEqual(
                ncc_engine._worker_count(2, 100, 100, budget_bytes=base + per_worker * 8),
                2,
            )

    def test_worker_count_keeps_small_task_parallel_limit(self) -> None:
        with patch.object(ncc_engine.os, "cpu_count", return_value=8):
            self.assertEqual(ncc_engine._worker_count(2), 2)
            self.assertEqual(ncc_engine._worker_count(8), ncc_engine._MAX_WORKERS)

    def test_matches_definition(self) -> None:
        rng = np.random.default_rng(3)
        screen = rng.integers(0, 256, (23, 31)).astype(np.float64)
        tpl = screen[5:12, 9:18].copy()
        got = match_template_ccoeff_normed(_Screen(screen), tpl)
        np.testing.assert_allclose(got, _direct_ccoeff_normed(screen, tpl), atol=1e-9)

    def test_flat_template_is_one_everywhere(self) -> None:
        screen = np.random.default_rng(1).integers(0, 256, (20, 20)).astype(np.float64)
        got = match_template_ccoeff_normed(_Screen(screen), np.full((5, 5), 7.0))
        self.assertTrue(np.all(got == 1.0))

    def test_flat_window_is_zero(self) -> None:
        screen = np.full((20, 20), 200.0)
        tpl = np.random.default_rng(2).integers(0, 256, (5, 5)).astype(np.float64)
        got = match_template_ccoeff_normed(_Screen(screen), tpl)
        self.assertTrue(np.all(got == 0.0))

    @unittest.skipIf(cv2 is None, "OpenCV があれば突き合わせる")
    def test_same_as_opencv(self) -> None:
        rng = np.random.default_rng(0)
        for _ in range(20):
            height, width = (int(v) for v in rng.integers(30, 200, 2))
            screen = rng.integers(0, 256, (height, width)).astype(np.uint8)
            screen[: height // 2, : width // 3] = 180
            th = int(rng.integers(4, height // 2))
            tw = int(rng.integers(4, width // 2))
            tpl = screen[3 : 3 + th, 5 : 5 + tw].copy()
            if tpl.std() == 0:
                # 単色のテンプレートは OpenCV でも大きさにより 1 / 0 と結果が揺れる。
                # こちらは常に 1（→ 一致位置が曖昧で失敗）。test_flat_template_is_one_everywhere。
                continue
            ref = cv2.matchTemplate(screen, tpl, cv2.TM_CCOEFF_NORMED)
            got = match_template_ccoeff_normed(
                _Screen(screen.astype(np.float64)),
                tpl.astype(np.float64),
            )
            np.testing.assert_allclose(got, ref, atol=1e-4)
            self.assertEqual(int(np.argmax(got)), int(np.argmax(ref)))


class TestImageMatchEngine(unittest.TestCase):
    """マルチスケール検出。"""

    def test_locate_exact_match(self) -> None:
        engine = ImageMatchEngine()
        template = _pattern(32, 24)
        screen = Image.new("RGB", (200, 120), color=(240, 240, 240))
        screen.paste(template, (50, 30))
        result = engine.locate(template, screen, confidence=0.8)
        self.assertGreaterEqual(result.score, 0.98)
        self.assertEqual((result.x, result.y), (50, 30))
        self.assertEqual((result.template_width, result.template_height), (32, 24))

    def test_locate_upscaled_on_screen(self) -> None:
        engine = ImageMatchEngine()
        template = _pattern(32, 24)
        scaled = template.resize((40, 30), Image.Resampling.BILINEAR)
        screen = Image.new("RGB", (220, 140), color=(240, 240, 240))
        screen.paste(scaled, (36, 28))
        result = engine.locate(template, screen, confidence=0.7)
        self.assertGreaterEqual(result.score, 0.7)
        self.assertLessEqual(abs(result.x - 36), 4)
        self.assertLessEqual(abs(result.y - 28), 4)
        self.assertGreater(result.template_width or 0, 32)

    def test_locate_downscaled_on_screen(self) -> None:
        engine = ImageMatchEngine()
        template = _pattern(40, 30)
        scaled = template.resize((32, 24), Image.Resampling.BILINEAR)
        screen = Image.new("RGB", (220, 140), color=(240, 240, 240))
        screen.paste(scaled, (60, 40))
        result = engine.locate(template, screen, confidence=0.7)
        self.assertGreaterEqual(result.score, 0.7)
        self.assertLessEqual(abs(result.x - 60), 4)
        self.assertLessEqual(abs(result.y - 40), 4)

    def test_locate_same_template_twice(self) -> None:
        engine = ImageMatchEngine()
        template = _pattern(32, 24)
        screen = Image.new("RGB", (200, 120), color=(240, 240, 240))
        screen.paste(template, (50, 30))
        first = engine.locate(template, screen, confidence=0.8)
        second = engine.locate(template, screen, confidence=0.8)
        self.assertEqual((first.x, first.y), (second.x, second.y))
        self.assertIs(engine._prepared_image, template)

    def test_identical_template_copy_reuses_prepared_variants(self) -> None:
        engine = ImageMatchEngine()
        template = _pattern(32, 24)
        screen = Image.new("RGB", (200, 120), color=(240, 240, 240))
        screen.paste(template, (50, 30))
        first = engine.locate(template.copy(), screen, confidence=0.8)
        prepared = list(engine._prepared_cache.values())
        with patch.object(ncc_engine, "_resize_gray", wraps=ncc_engine._resize_gray) as resize:
            second = engine.locate(template.copy(), screen, confidence=0.8)
        self.assertEqual((first.x, first.y), (second.x, second.y))
        self.assertEqual(len(engine._prepared_cache), 1)
        self.assertIs(next(iter(engine._prepared_cache.values())), prepared[0])
        resize.assert_not_called()

    def test_alternating_templates_reuse_prepared_variants(self) -> None:
        """シナリオは数枚の画像を交互に探す。直前の 1 枚だけでなく、何枚か覚えておく。"""
        engine = ImageMatchEngine()
        first_template = _pattern(32, 24)
        second_template = _pattern(40, 20).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        screen = Image.new("RGB", (240, 140), color=(240, 240, 240))
        screen.paste(first_template, (20, 20))
        screen.paste(second_template, (150, 80))
        engine.locate(first_template, screen, confidence=0.8)
        engine.locate(second_template, screen, confidence=0.8)
        with patch.object(ncc_engine, "_resize_gray", wraps=ncc_engine._resize_gray) as resize:
            engine.locate(first_template, screen, confidence=0.8)
            engine.locate(second_template, screen, confidence=0.8)
        resize.assert_not_called()

    def test_prepared_variant_cache_is_bounded(self) -> None:
        engine = ImageMatchEngine()
        screen = Image.new("RGB", (120, 80), color=(240, 240, 240))
        for index in range(ImageMatchEngine._PREPARED_CACHE_SIZE + 3):
            template = Image.new("RGB", (12, 10), color=(index * 9 % 256, 30, 60))
            template.putpixel((3, 3), (255 - index, 255, 0))
            try:
                engine.locate(template, screen, confidence=0.9)
            except Exception:
                pass
        self.assertLessEqual(len(engine._prepared_cache), ImageMatchEngine._PREPARED_CACHE_SIZE)

    def test_two_copies_are_ambiguous(self) -> None:
        engine = ImageMatchEngine()
        template = _pattern(32, 24)
        screen = Image.new("RGB", (320, 160), color=(240, 240, 240))
        screen.paste(template, (10, 10))
        screen.paste(template, (180, 40))
        with self.assertRaises(ImageMatchError) as caught:
            engine.locate(template, screen, confidence=0.8)
        self.assertIn("曖昧", str(caught.exception))

    def test_not_found_reports_best_score(self) -> None:
        engine = ImageMatchEngine()
        screen = Image.new("RGB", (200, 120), color=(240, 240, 240))
        with self.assertRaises(ImageMatchNotFound) as caught:
            engine.locate(_pattern(32, 24), screen, confidence=0.8)
        self.assertIn("見つかりません", str(caught.exception))

    def test_template_larger_than_screen(self) -> None:
        engine = ImageMatchEngine()
        engine._SCALES = (1.0,)
        with self.assertRaises(ImageMatchNotFound):
            engine.locate(_pattern(40, 40), Image.new("RGB", (20, 20)), confidence=0.8)

    def test_parallel_same_as_sequential(self) -> None:
        template = _pattern(30, 20)
        screen = Image.new("RGB", (300, 200), color=(230, 230, 230))
        screen.paste(template.resize((38, 25), Image.Resampling.BILINEAR), (70, 90))
        results = []
        for workers in (1, 3):
            with patch.object(ncc_engine, "_MAX_WORKERS", workers):
                results.append(ImageMatchEngine().locate(template, screen, confidence=0.6))
        self.assertEqual(results[0], results[1])

    def test_abort_checked_immediately_after_correlation(self) -> None:
        engine = ImageMatchEngine()
        engine._SCALES = (1.0,)
        template = _pattern(16, 12)
        screen = Image.new("RGB", (40, 30), color=(240, 240, 240))
        matching = False

        def abort_check() -> None:
            if matching:
                raise ImageMatchTimeout("timeout")

        original = np.fft.irfft2

        def irfft2(*args: object, **kwargs: object) -> object:
            nonlocal matching
            matching = True
            return original(*args, **kwargs)

        with (
            patch.object(ncc_engine.np.fft, "irfft2", side_effect=irfft2),
            patch.object(ncc_engine._ScaleMatch, "from_result") as from_result,
        ):
            with self.assertRaises(ImageMatchTimeout):
                engine.locate(template, screen, confidence=0.8, abort_check=abort_check)
        from_result.assert_not_called()

    def test_abort_in_parallel_scales_propagates(self) -> None:
        engine = ImageMatchEngine()
        template = _pattern(16, 12)
        screen = Image.new("RGB", (120, 90), color=(240, 240, 240))
        calls = 0

        def abort_check() -> None:
            nonlocal calls
            calls += 1
            if calls > 12:
                raise ImageMatchTimeout("timeout")

        with self.assertRaises(ImageMatchTimeout):
            engine.locate(template, screen, confidence=0.8, abort_check=abort_check)


if __name__ == "__main__":
    unittest.main()
