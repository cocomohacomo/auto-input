"""OpenCV 画像マッチのスケール耐性テスト。"""

import unittest
from unittest.mock import patch

from PIL import Image

from src.infra.image_match.factory import is_opencv_available
from src.infra.image_match.opencv_engine import OpenCVImageMatchEngine
from src.infra.image_match.pillow_engine import (
    ImageMatchError,
    ImageMatchTimeout,
)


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


@unittest.skipUnless(is_opencv_available(), "opencv が必要")
class TestOpenCVImageMatchEngine(unittest.TestCase):
    """マルチスケール検出。"""

    def test_locate_exact_match(self) -> None:
        engine = OpenCVImageMatchEngine()
        template = _pattern(32, 24)
        screen = Image.new("RGB", (200, 120), color=(240, 240, 240))
        screen.paste(template, (50, 30))
        result = engine.locate(template, screen, confidence=0.8)
        self.assertGreaterEqual(result.score, 0.8)
        self.assertEqual((result.x, result.y), (50, 30))

    def test_locate_upscaled_on_screen(self) -> None:
        engine = OpenCVImageMatchEngine()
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
        engine = OpenCVImageMatchEngine()
        template = _pattern(40, 30)
        scaled = template.resize((32, 24), Image.Resampling.BILINEAR)
        screen = Image.new("RGB", (220, 140), color=(240, 240, 240))
        screen.paste(scaled, (60, 40))
        result = engine.locate(template, screen, confidence=0.7)
        self.assertGreaterEqual(result.score, 0.7)
        self.assertLessEqual(abs(result.x - 60), 4)
        self.assertLessEqual(abs(result.y - 40), 4)

    def test_locate_same_template_twice(self) -> None:
        engine = OpenCVImageMatchEngine()
        template = _pattern(32, 24)
        screen = Image.new("RGB", (200, 120), color=(240, 240, 240))
        screen.paste(template, (50, 30))
        first = engine.locate(template, screen, confidence=0.8)
        second = engine.locate(template, screen, confidence=0.8)
        self.assertEqual((first.x, first.y), (second.x, second.y))
        self.assertIs(engine._prepared_image, template)

    def test_two_copies_are_ambiguous(self) -> None:
        engine = OpenCVImageMatchEngine()
        template = _pattern(32, 24)
        screen = Image.new("RGB", (320, 160), color=(240, 240, 240))
        screen.paste(template, (10, 10))
        screen.paste(template, (180, 40))
        with self.assertRaises(ImageMatchError) as caught:
            engine.locate(template, screen, confidence=0.8)
        self.assertIn("曖昧", str(caught.exception))

    def test_abort_checked_immediately_after_match_template(self) -> None:
        engine = OpenCVImageMatchEngine()
        engine._SCALES = (1.0,)
        template = _pattern(16, 12)
        screen = Image.new("RGB", (40, 30), color=(240, 240, 240))
        matching = False

        def abort_check() -> None:
            if matching:
                raise ImageMatchTimeout("timeout")

        def match_template(*_args: object, **_kwargs: object) -> object:
            nonlocal matching
            matching = True
            return object()

        with (
            patch(
                "src.infra.image_match.opencv_engine.cv2.matchTemplate",
                side_effect=match_template,
            ),
            patch(
                "src.infra.image_match.opencv_engine.cv2.minMaxLoc",
            ) as min_max,
        ):
            with self.assertRaises(ImageMatchTimeout):
                engine.locate(
                    template,
                    screen,
                    confidence=0.8,
                    abort_check=abort_check,
                )
        min_max.assert_not_called()


if __name__ == "__main__":
    unittest.main()
