"""タイムアウト後も画像照合ワーカーが安全に画像を使用できる。"""

from __future__ import annotations

import threading
import unittest
from collections.abc import Callable

from PIL import Image

from src.infra.image_match.result import ImageMatchTimeout, MatchResult
from src.infra.image_match.runner import _LOCATE_LOCK, run_locate


class TestRunLocateImageLifetime(unittest.TestCase):
    def test_timeout_keeps_worker_images_alive_after_caller_closes_sources(self) -> None:
        started = threading.Event()
        release = threading.Event()
        worker_images: list[Image.Image] = []
        worker_errors: list[BaseException] = []

        class _Slow:
            def locate(self, template, screen, **_kwargs):
                worker_images.extend((template, screen))
                started.set()
                if not release.wait(timeout=2):
                    raise AssertionError("test did not release the worker")
                # The caller has already closed its source images at this point.
                self.assert_pixels(template, screen)
                return MatchResult(0, 0, 1.0)
            except BaseException as exc:
                worker_errors.append(exc)
                raise

            @staticmethod
            def assert_pixels(template, screen) -> None:
                if template.getpixel((0, 0)) != (1, 2, 3):
                    raise AssertionError("worker template was closed or changed")
                if screen.getpixel((0, 0)) != (4, 5, 6):
                    raise AssertionError("worker screen was closed or changed")

        template = Image.new("RGB", (2, 2), color=(1, 2, 3))
        screen = Image.new("RGB", (4, 4), color=(4, 5, 6))
        try:
            with self.assertRaises(ImageMatchTimeout):
                run_locate(
                    _Slow(),
                    template,
                    screen,
                    confidence=0.5,
                    timeout_sec=0.02,
                )
            self.assertTrue(started.is_set())
            self.assertEqual(len(worker_images), 2)
            self.assertIsNot(worker_images[0], template)
            self.assertIsNot(worker_images[1], screen)

            template.close()
            screen.close()
            release.set()

            self.assertTrue(_LOCATE_LOCK.acquire(timeout=2))
            _LOCATE_LOCK.release()
            self.assertEqual(worker_errors, [])
            for image in worker_images:
                with self.assertRaises(ValueError):
                    image.getpixel((0, 0))
        finally:
            release.set()
            template.close()
            screen.close()
            if _LOCATE_LOCK.acquire(timeout=2):
                _LOCATE_LOCK.release()


if __name__ == "__main__":
    unittest.main()
