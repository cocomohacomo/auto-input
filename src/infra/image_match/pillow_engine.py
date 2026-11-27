"""Pillow ベースの画像マッチエンジン。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image


class ImageMatchError(Exception):
    """画像マッチ失敗。"""


class ImageMatchTimeout(ImageMatchError):
    """一致処理が制限時間を超えた。ミスとして再検索しない。"""


@dataclass(frozen=True)
class MatchResult:
    """マッチ結果。"""

    x: int
    y: int
    score: float
    template_width: int | None = None
    template_height: int | None = None


class PillowImageMatchEngine:
    """グレースケール縮小 + 粗探索 + 精密探索。"""

    _SCALES = (1.0, 0.92, 0.85, 0.78, 0.7)
    _COARSE_STRIDE = 2
    _REFINE_MARGIN = 12
    _ABORT_EVERY_ROWS = 8
    _MAX_SEARCH_SIDE = 720
    _AMBIGUITY_MARGIN = 0.03

    def locate(
        self,
        template: Image.Image,
        screen: Image.Image,
        *,
        confidence: float,
        abort_check: Callable[[], None] | None = None,
    ) -> MatchResult:
        """テンプレート位置を返す。"""
        screen_gray = screen.convert("L")
        screen_scale = 1.0
        if max(screen_gray.size) > self._MAX_SEARCH_SIDE:
            screen_scale = self._MAX_SEARCH_SIDE / max(screen_gray.size)
            screen_gray = screen_gray.resize(
                (
                    max(1, int(screen_gray.width * screen_scale)),
                    max(1, int(screen_gray.height * screen_scale)),
                ),
                Image.Resampling.BILINEAR,
            )

        screen_pixels = list(screen_gray.getdata())
        sw, sh = screen_gray.size
        base_template_gray = template.convert("L")
        if screen_scale != 1.0:
            base_template_gray = base_template_gray.resize(
                (
                    max(1, int(round(template.width * screen_scale))),
                    max(1, int(round(template.height * screen_scale))),
                ),
                Image.Resampling.BILINEAR,
            )

        best_score = -1.0
        best_xy = (0, 0)
        best_tw = 0
        best_th = 0
        best_second = -1.0

        for t_scale in self._SCALES:
            template_gray = base_template_gray
            if t_scale != 1.0:
                template_gray = template_gray.resize(
                    (
                        max(1, int(template_gray.width * t_scale)),
                        max(1, int(template_gray.height * t_scale)),
                    ),
                    Image.Resampling.BILINEAR,
                )
            tw, th = template_gray.size
            if tw > sw or th > sh:
                continue
            template_pixels = list(template_gray.getdata())
            template_avg, template_norm = self._template_stats(template_pixels)
            coarse = self._search(
                screen_pixels,
                template_pixels,
                sw,
                sh,
                tw,
                th,
                template_avg,
                template_norm,
                stride=self._COARSE_STRIDE,
                abort_check=abort_check,
            )
            if coarse is None:
                continue
            _score, xy, scale_second = coarse
            refined = self._refine(
                screen_pixels,
                template_pixels,
                sw,
                sh,
                tw,
                th,
                template_avg,
                template_norm,
                xy[0],
                xy[1],
                abort_check=abort_check,
            )
            if refined[0] > best_score:
                best_score = refined[0]
                best_xy = refined[1]
                best_tw = tw
                best_th = th
                best_second = scale_second

        if best_score < confidence:
            raise ImageMatchError(
                f"画像が見つかりません（最高一致度 {best_score:.2f}）"
            )
        if (
            best_second >= confidence
            and (best_score - best_second) < self._AMBIGUITY_MARGIN
        ):
            raise ImageMatchError(
                "画像の一致位置が曖昧です"
                f"（最高 {best_score:.2f}、次点 {best_second:.2f}）"
            )

        real_x = int(round(best_xy[0] / screen_scale))
        real_y = int(round(best_xy[1] / screen_scale))
        real_tw = max(1, int(round(best_tw / screen_scale)))
        real_th = max(1, int(round(best_th / screen_scale)))
        return MatchResult(
            real_x,
            real_y,
            best_score,
            template_width=real_tw,
            template_height=real_th,
        )

    @staticmethod
    def _is_other_peak(
        origin: tuple[int, int],
        candidate: tuple[int, int],
        template_w: int,
        template_h: int,
    ) -> bool:
        """同じ山の近傍でなければ別の一致候補とみなす。"""
        if template_w <= 0 or template_h <= 0:
            return False
        return (
            abs(origin[0] - candidate[0]) > template_w
            or abs(origin[1] - candidate[1]) > template_h
        )

    def _search(
        self,
        screen_pixels: list[int],
        template_pixels: list[int],
        sw: int,
        sh: int,
        tw: int,
        th: int,
        template_avg: float,
        template_norm: float,
        *,
        stride: int,
        abort_check: Callable[[], None] | None,
    ) -> tuple[float, tuple[int, int], float] | None:
        best_score = -1.0
        best_xy = (0, 0)
        second_score = -1.0
        row_count = 0
        for y in range(0, sh - th + 1, stride):
            row_count += 1
            if abort_check and row_count % self._ABORT_EVERY_ROWS == 0:
                abort_check()
            for x in range(0, sw - tw + 1, stride):
                score = self._score_at(
                    screen_pixels,
                    template_pixels,
                    sw,
                    x,
                    y,
                    tw,
                    th,
                    template_avg,
                    template_norm,
                )
                if score > best_score:
                    if self._is_other_peak(best_xy, (x, y), tw, th):
                        second_score = best_score
                    best_score = score
                    best_xy = (x, y)
                elif (
                    score > second_score
                    and self._is_other_peak(best_xy, (x, y), tw, th)
                ):
                    second_score = score
        if best_score < 0:
            return None
        return best_score, best_xy, second_score

    def _refine(
        self,
        screen_pixels: list[int],
        template_pixels: list[int],
        sw: int,
        sh: int,
        tw: int,
        th: int,
        template_avg: float,
        template_norm: float,
        center_x: int,
        center_y: int,
        *,
        abort_check: Callable[[], None] | None,
    ) -> tuple[float, tuple[int, int]]:
        x0 = max(0, center_x - self._REFINE_MARGIN)
        y0 = max(0, center_y - self._REFINE_MARGIN)
        x1 = min(sw - tw, center_x + self._REFINE_MARGIN)
        y1 = min(sh - th, center_y + self._REFINE_MARGIN)
        best_score = -1.0
        best_xy = (center_x, center_y)
        row_count = 0
        for y in range(y0, y1 + 1):
            row_count += 1
            if abort_check and row_count % self._ABORT_EVERY_ROWS == 0:
                abort_check()
            for x in range(x0, x1 + 1):
                score = self._score_at(
                    screen_pixels,
                    template_pixels,
                    sw,
                    x,
                    y,
                    tw,
                    th,
                    template_avg,
                    template_norm,
                )
                if score > best_score:
                    best_score = score
                    best_xy = (x, y)
        return best_score, best_xy

    @staticmethod
    def _template_stats(template_pixels: list[int]) -> tuple[float, float]:
        template_avg = sum(template_pixels) / max(1, len(template_pixels))
        template_norm = sum(
            (value - template_avg) ** 2 for value in template_pixels
        )
        if template_norm == 0:
            template_norm = 1.0
        return template_avg, template_norm

    def _score_at(
        self,
        screen_pixels: list[int],
        template_pixels: list[int],
        screen_width: int,
        x: int,
        y: int,
        tw: int,
        th: int,
        template_avg: float,
        template_norm: float,
    ) -> float:
        patch_sum = 0.0
        for row in range(th):
            row_start = (y + row) * screen_width + x
            for col in range(tw):
                patch_sum += screen_pixels[row_start + col]
        count = max(1, tw * th)
        patch_avg = patch_sum / count
        covariance = 0.0
        patch_norm = 0.0
        index = 0
        for row in range(th):
            row_start = (y + row) * screen_width + x
            for col in range(tw):
                patch_value = screen_pixels[row_start + col]
                template_value = template_pixels[index]
                index += 1
                patch_delta = patch_value - patch_avg
                template_delta = template_value - template_avg
                covariance += patch_delta * template_delta
                patch_norm += patch_delta * patch_delta
        if patch_norm <= 0:
            return 0.0
        return covariance / ((patch_norm * template_norm) ** 0.5)
