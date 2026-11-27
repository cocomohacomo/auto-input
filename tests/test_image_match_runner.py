"""画像マッチの同時実行を重ねない。"""

import threading
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from src.infra.image_match.pillow_engine import MatchResult
from src.infra.image_match.runner import ImageMatchBusy, run_locate


class TestRunLocateSingleFlight(unittest.TestCase):
    """先行マッチ中は次のマッチを始めない。"""

    def test_second_call_is_busy_until_first_finishes(self) -> None:
        started = threading.Event()
        release = threading.Event()
        template = Image.new("RGB", (2, 2), color=(1, 2, 3))
        screen = Image.new("RGB", (4, 4), color=(0, 0, 0))

        class _Engine:
            def locate(self, *_args: object, **_kwargs: object) -> MatchResult:
                started.set()
                release.wait(timeout=2)
                return MatchResult(1, 1, 1.0)

        holder: dict[str, object] = {}

        def first() -> None:
            try:
                holder["result"] = run_locate(
                    _Engine(),
                    template,
                    screen,
                    confidence=0.5,
                    timeout_sec=2,
                )
            except Exception as exc:
                holder["error"] = exc

        worker = threading.Thread(target=first)
        worker.start()
        self.assertTrue(started.wait(timeout=2))
        with self.assertRaises(ImageMatchBusy) as caught:
            run_locate(
                _Engine(),
                template,
                screen,
                confidence=0.5,
                timeout_sec=2,
            )
        self.assertIn("前回", str(caught.exception))
        release.set()
        worker.join(timeout=2)
        self.assertNotIn("error", holder)
        result = holder["result"]
        self.assertIsInstance(result, MatchResult)


class TestLocateReleasesImages(unittest.TestCase):
    """検索が画面コピーを保持したまま終わらない。"""

    def test_failed_search_closes_bitmaps(self) -> None:
        from src.domain.image_template import ImageTemplate
        from src.infra.image_click import locate_image_token
        from src.infra.image_match.pillow_engine import ImageMatchError

        grab = MagicMock()
        cropped = MagicMock()
        template = MagicMock()
        grab.crop.return_value = cropped
        grab.size = (4, 4)
        scale = MagicMock()
        scale.screen_to_image_bbox.return_value = (0, 0, 2, 2)
        templates = {
            "1": ImageTemplate(template_id="1", label="a", data="x"),
        }
        with (
            patch(
                "src.infra.image_click.decode_png",
                return_value=template,
            ),
            patch(
                "src.infra.image_click.grab_virtual_screen",
                return_value=(grab, scale),
            ),
            patch(
                "src.infra.image_click.clamp_bbox",
                return_value=(0, 0, 2, 2),
            ),
            patch(
                "src.infra.image_click.run_locate",
                side_effect=ImageMatchError("miss"),
            ),
            patch("src.infra.image_click._sleep_interruptible"),
            patch(
                "src.infra.image_click.time.monotonic",
                side_effect=[0, 0, 999],
            ),
        ):
            with self.assertRaises(ImageMatchError):
                locate_image_token(
                    "image:1",
                    templates=templates,
                    engine_name="opencv",
                    window_rect=(0, 0, 2, 2),
                    default_timeout_ms=1000,
                )
        grab.close.assert_called()
        cropped.close.assert_called()
        template.close.assert_called()

    def test_offscreen_region_does_not_search_or_click(self) -> None:
        from src.domain.image_template import ImageTemplate
        from src.infra.image_click import locate_image_token
        from src.infra.image_match.pillow_engine import ImageMatchError

        grab = MagicMock()
        template = MagicMock()
        grab.size = (4, 4)
        scale = MagicMock()
        templates = {
            "1": ImageTemplate(template_id="1", label="a", data="x"),
        }
        with (
            patch(
                "src.infra.image_click.decode_png",
                return_value=template,
            ),
            patch(
                "src.infra.image_click.grab_virtual_screen",
                return_value=(grab, scale),
            ),
            patch(
                "src.infra.image_click.clamp_bbox",
                return_value=None,
            ),
            patch("src.infra.image_click.run_locate") as locate,
            patch("src.infra.image_click._sleep_interruptible"),
            patch(
                "src.infra.image_click.time.monotonic",
                side_effect=[0, 0, 999],
            ),
        ):
            with self.assertRaises(ImageMatchError) as caught:
                locate_image_token(
                    "image:1",
                    templates=templates,
                    engine_name="opencv",
                    window_rect=(0, 0, 2, 2),
                    default_timeout_ms=1000,
                )
        self.assertIn("画面外", str(caught.exception))
        locate.assert_not_called()
        grab.crop.assert_not_called()
        grab.close.assert_called()
        template.close.assert_called()

    def test_locate_timeout_is_not_retried(self) -> None:
        from src.domain.image_template import ImageTemplate
        from src.infra.image_click import locate_image_token
        from src.infra.image_match.pillow_engine import ImageMatchTimeout

        grab = MagicMock()
        cropped = MagicMock()
        template = MagicMock()
        grab.crop.return_value = cropped
        grab.size = (4, 4)
        scale = MagicMock()
        scale.screen_to_image_bbox.return_value = (0, 0, 2, 2)
        templates = {
            "1": ImageTemplate(template_id="1", label="a", data="x"),
        }
        with (
            patch(
                "src.infra.image_click.decode_png",
                return_value=template,
            ),
            patch(
                "src.infra.image_click.grab_virtual_screen",
                return_value=(grab, scale),
            ),
            patch(
                "src.infra.image_click.clamp_bbox",
                return_value=(0, 0, 2, 2),
            ),
            patch(
                "src.infra.image_click.run_locate",
                side_effect=ImageMatchTimeout("timeout"),
            ) as locate,
            patch("src.infra.image_click._sleep_interruptible"),
            patch(
                "src.infra.image_click.time.monotonic",
                side_effect=[0, 0, 0.1, 0.2],
            ),
        ):
            with self.assertRaises(ImageMatchTimeout):
                locate_image_token(
                    "image:1",
                    templates=templates,
                    engine_name="opencv",
                    window_rect=(0, 0, 2, 2),
                    default_timeout_ms=1000,
                )
        self.assertEqual(locate.call_count, 1)
        self.assertAlmostEqual(
            locate.call_args.kwargs["timeout_sec"],
            0.9,
        )


class TestRunLocateTimeout(unittest.TestCase):
    """制限時間を超えた一致は再検索しない種別になる。"""

    def test_timeout_is_image_match_timeout(self) -> None:
        from src.infra.image_match.pillow_engine import ImageMatchTimeout
        from src.infra.image_match.runner import _LOCATE_LOCK

        release = threading.Event()

        class _Slow:
            def locate(self, *_args: object, **_kwargs: object) -> MatchResult:
                release.wait(timeout=2)
                return MatchResult(0, 0, 1.0)

        template = Image.new("RGB", (2, 2), color=(1, 2, 3))
        screen = Image.new("RGB", (4, 4), color=(0, 0, 0))
        try:
            with self.assertRaises(ImageMatchTimeout):
                run_locate(
                    _Slow(),
                    template,
                    screen,
                    confidence=0.5,
                    timeout_sec=0.05,
                )
        finally:
            release.set()
            self.assertTrue(_LOCATE_LOCK.acquire(timeout=2))
            _LOCATE_LOCK.release()
