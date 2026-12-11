"""画像の待ち・検索がエラーで止まる不具合の回帰テスト。

1. [WaitImageGone] の確認用トークンを書き方の解析で作っており、「0」を一致度と読んで
   解析できず、IndexError で必ず止まっていた。
2. 確認は待ち時間 0 で呼ぶが、検索の繰り返しが「期限まで」だったため 1 回も画面を調べず、
   すぐ「消えた」と判定していた。
3. 1 回の照合に 3 秒の上限があり、超えると待ち時間が残っていても止まっていた
   （4K・デスクトップ全体の検索で、見つからないときは 3 秒を超える）。
"""

from __future__ import annotations

import time
import unittest
from contextlib import nullcontext
from unittest.mock import MagicMock, patch

from PIL import Image

from src.domain.image_template import ImageTemplate
from src.domain.models import ExecutionContext, WindowTarget
from src.infra.image_match.result import (
    ImageMatchError,
    ImageMatchNotFound,
    ImageMatchTimeout,
    MatchResult,
)
from src.infra.image_match.runner import (
    LOCATE_TIMEOUT_MAX_SEC,
    LOCATE_TIMEOUT_SEC,
    ImageMatchBusy,
    locate_timeout_for,
)
from src.infra.image_match.win32_capture import ScreenScale
from src.services.input_engine import InputEngine

_TEMPLATES = {"btn": ImageTemplate(template_id="btn", label="a", data="x")}


def _search_env(locate) -> list:
    """画面の取り込みとエンジンを差し替える（照合は locate が決める）。"""
    grab = Image.new("RGB", (800, 600))
    scale = ScreenScale.from_sizes(origin=(0, 0), logical_size=(800, 600), image_size=(800, 600))
    return [
        patch("src.infra.image_click.physical_screen", nullcontext),
        patch("src.infra.image_click.decode_png", side_effect=lambda _data: Image.new("RGB", (20, 10))),
        patch("src.infra.image_click.grab_virtual_screen", side_effect=lambda: (grab.copy(), scale)),
        patch("src.infra.image_click._own_window_boxes", return_value=[]),
        patch("src.infra.image_click.get_image_match_engine", return_value=MagicMock(locate=locate)),
    ]


class _Patched:
    def __init__(self, patches: list) -> None:
        self.patches = patches

    def __enter__(self) -> None:
        for item in self.patches:
            item.start()

    def __exit__(self, *_exc: object) -> None:
        for item in reversed(self.patches):
            item.stop()


class TestWaitImageGone(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = InputEngine()
        self.target = WindowTarget(1, "target", width=100, height=100)
        self.context = ExecutionContext(image_templates=dict(_TEMPLATES))

    def _run(self, results: list, timeout_ms: int = 2000) -> list[str]:
        """locate_image_token が results を順に返す（例外は投げる）ときの確認。"""
        probes: list[str] = []
        sequence = iter(results)

        def fake_locate(token: str, **_kwargs: object):
            probes.append(token)
            result = next(sequence)
            if isinstance(result, Exception):
                raise result
            return result

        with (
            patch("src.infra.image_click.locate_image_token", side_effect=fake_locate),
            patch.object(self.engine, "_abort_check"),
            patch("src.infra.win_actions.POLL_SEC", 0.001),
            patch.object(self.engine, "_target_hwnd", return_value=1),
            patch.object(self.engine, "_match_rect", return_value=(0, 0, 100, 100)),
        ):
            self.engine._wait_image_gone(["btn", str(timeout_ms)], target=self.target, context=self.context)
        return probes

    def test_probe_is_a_plain_wait_token(self) -> None:
        probes = self._run([ImageMatchNotFound("画像が見つかりません")])
        self.assertEqual(probes, ["waitimage:btn"])

    def test_waits_while_the_image_is_visible(self) -> None:
        probes = self._run([(1, 1, "btn"), (1, 1, "btn"), ImageMatchNotFound("画像が見つかりません")])
        self.assertEqual(len(probes), 3)

    def test_busy_or_timed_out_search_is_not_taken_as_gone(self) -> None:
        probes = self._run(
            [ImageMatchBusy("busy"), ImageMatchTimeout("timeout"), ImageMatchNotFound("画像が見つかりません")],
        )
        self.assertEqual(len(probes), 3)

    def test_ambiguous_or_invalid_template_is_not_taken_as_gone(self) -> None:
        for failure in (
            ImageMatchError("画像の一致位置が曖昧です"),
            ImageMatchError("画像 ID btn のデータを読めません"),
            ImageMatchError("検索範囲が画面外です"),
        ):
            with self.subTest(failure=str(failure)), self.assertRaises(ImageMatchError):
                self._run([failure])

    def test_still_visible_at_the_end_is_an_error(self) -> None:
        with self.assertRaises(ValueError):
            self._run([(1, 1, "btn")] * 10_000, timeout_ms=30)


class TestSearchAtLeastOnce(unittest.TestCase):
    def test_zero_wait_still_searches_the_screen(self) -> None:
        from src.infra.image_click import locate_image_token

        locate = MagicMock(return_value=MatchResult(5, 5, 0.99, 20, 10))
        with _Patched(_search_env(locate)):
            x, y, template_id = locate_image_token(
                "waitimage:btn",
                templates=_TEMPLATES,
                window_rect=(0, 0, 800, 600),
                default_timeout_ms=0,
            )
        self.assertEqual(template_id, "btn")
        self.assertEqual(locate.call_count, 1)

    def test_zero_wait_miss_reports_the_score(self) -> None:
        from src.infra.image_click import locate_image_token

        locate = MagicMock(side_effect=ImageMatchNotFound("画像が見つかりません（最高一致度 0.40）"))
        with _Patched(_search_env(locate)), self.assertRaises(ImageMatchError) as caught:
            locate_image_token(
                "waitimage:btn",
                templates=_TEMPLATES,
                window_rect=(0, 0, 800, 600),
                default_timeout_ms=0,
            )
        self.assertIn("0.40", str(caught.exception))
        self.assertEqual(locate.call_count, 1)


class TestSlowSearchDoesNotEndTheWait(unittest.TestCase):
    def test_time_out_then_miss_reports_the_miss(self) -> None:
        """照合が時間切れになっても止まらず、再検索して本来の理由（最高一致度）で知らせる。"""
        from src.infra.image_click import locate_image_token

        calls: list[float] = []

        def locate(*_args: object, abort_check=None, **_kwargs: object) -> MatchResult:
            calls.append(time.monotonic())
            if len(calls) == 1:
                for _ in range(40):  # 上限（0.1 秒）より遅い照合。中断を頼まれたら止まる
                    time.sleep(0.01)
                    if abort_check is not None:
                        abort_check()
            raise ImageMatchNotFound("画像が見つかりません（最高一致度 0.40）")

        patches = _search_env(locate) + [patch("src.infra.image_click.locate_timeout_for", return_value=0.1)]
        start = time.monotonic()
        with _Patched(patches), self.assertRaises(ImageMatchError) as caught:
            locate_image_token(
                "image:btn",
                templates=_TEMPLATES,
                window_rect=(0, 0, 800, 600),
                default_timeout_ms=600,
            )
        self.assertNotIsInstance(caught.exception, ImageMatchTimeout)
        self.assertIn("最高一致度 0.40", str(caught.exception))
        self.assertGreaterEqual(len(calls), 2, "時間切れのあとも再検索する")
        self.assertGreaterEqual(time.monotonic() - start, 0.6, "指定の待ち時間までは探し続ける")

    def test_never_finishing_search_keeps_the_timeout_kind(self) -> None:
        from src.infra.image_click import locate_image_token

        def locate(*_args: object, abort_check=None, **_kwargs: object) -> MatchResult:
            while True:
                time.sleep(0.01)
                if abort_check is not None:
                    abort_check()

        patches = _search_env(locate) + [patch("src.infra.image_click.locate_timeout_for", return_value=0.05)]
        with _Patched(patches), self.assertRaises(ImageMatchTimeout):
            locate_image_token(
                "image:btn",
                templates=_TEMPLATES,
                window_rect=(0, 0, 800, 600),
                default_timeout_ms=200,
            )


class TestLocateTimeoutScale(unittest.TestCase):
    def test_full_hd_keeps_the_base(self) -> None:
        self.assertEqual(locate_timeout_for((1920, 1080)), LOCATE_TIMEOUT_SEC)
        self.assertEqual(locate_timeout_for((200, 100)), LOCATE_TIMEOUT_SEC)

    def test_grows_with_the_area(self) -> None:
        self.assertAlmostEqual(locate_timeout_for((3840, 2160)), LOCATE_TIMEOUT_SEC * 4)
        self.assertAlmostEqual(locate_timeout_for((5760, 1080)), LOCATE_TIMEOUT_SEC * 3)

    def test_has_a_ceiling(self) -> None:
        self.assertEqual(locate_timeout_for((15360, 8640)), LOCATE_TIMEOUT_MAX_SEC)


if __name__ == "__main__":
    unittest.main()
