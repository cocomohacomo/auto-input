"""pillow_engine のテスト。"""

import unittest

from PIL import Image

from src.infra.image_match.pillow_engine import ImageMatchError, PillowImageMatchEngine


class TestPillowImageMatchEngine(unittest.TestCase):
    """Pillow 画像マッチ。"""

    def test_locate_exact_match(self) -> None:
        engine = PillowImageMatchEngine()
        screen = Image.new("RGB", (200, 120), color=(240, 240, 240))
        template = Image.new("RGB", (30, 20))
        for y in range(20):
            for x in range(30):
                template.putpixel((x, y), (10 + (x + y) % 7, 20, 30))
        screen.paste(template, (40, 50))
        result = engine.locate(template, screen, confidence=0.8)
        self.assertGreaterEqual(result.score, 0.8)
        self.assertLessEqual(abs(result.x - 40), 4)
        self.assertLessEqual(abs(result.y - 50), 4)

    def test_abort_check_called(self) -> None:
        engine = PillowImageMatchEngine()
        screen = Image.new("RGB", (400, 300), color=(200, 200, 200))
        template = Image.new("RGB", (20, 20), color=(0, 0, 0))
        calls = {"count": 0}

        def abort_check() -> None:
            calls["count"] += 1
            if calls["count"] > 2:
                raise RuntimeError("aborted")

        with self.assertRaises(RuntimeError):
            engine.locate(
                template,
                screen,
                confidence=0.9,
                abort_check=abort_check,
            )
        self.assertGreater(calls["count"], 2)

    def test_low_confidence_raises(self) -> None:
        engine = PillowImageMatchEngine()
        screen = Image.new("RGB", (120, 80), color=(200, 200, 200))
        template = Image.new("RGB", (20, 20), color=(0, 0, 0))
        with self.assertRaises(ImageMatchError):
            engine.locate(template, screen, confidence=0.99)

    def test_downscaled_search_keeps_screen_position(self) -> None:
        engine = PillowImageMatchEngine()
        engine._MAX_SEARCH_SIDE = 60
        template = Image.new("RGB", (24, 16))
        for y in range(16):
            for x in range(24):
                template.putpixel(
                    (x, y),
                    (20 + (x * 3 + y) % 200, 40 + x % 50, 80),
                )
        screen = Image.new("RGB", (180, 100), color=(240, 240, 240))
        screen.paste(template, (50, 30))
        result = engine.locate(template, screen, confidence=0.8)
        self.assertLessEqual(abs(result.x - 50), 8)
        self.assertLessEqual(abs(result.y - 30), 8)
        self.assertGreater(result.template_width or 0, 0)

    def test_two_copies_are_ambiguous(self) -> None:
        engine = PillowImageMatchEngine()
        template = Image.new("RGB", (24, 16))
        for y in range(16):
            for x in range(24):
                template.putpixel(
                    (x, y),
                    (20 + (x * 3 + y) % 200, 40 + x % 50, 80),
                )
        screen = Image.new("RGB", (220, 80), color=(240, 240, 240))
        screen.paste(template, (8, 10))
        screen.paste(template, (140, 20))
        with self.assertRaises(ImageMatchError) as caught:
            engine.locate(template, screen, confidence=0.8)
        self.assertIn("曖昧", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
