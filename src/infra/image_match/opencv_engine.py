"""OpenCV ベースの画像マッチ（精度重視）。"""

from __future__ import annotations

from collections.abc import Callable

from PIL import Image

from src.infra.image_match.pillow_engine import ImageMatchError, MatchResult

try:
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - optional dependency
    cv2 = None
    np = None

# 100% を中心に縮小・拡大（DPI / ウィンドウ倍率の差を吸収）。
MATCH_SCALES: tuple[float, ...] = (
    1.0,
    1.05,
    0.95,
    1.1,
    0.9,
    1.25,
    0.8,
    1.5,
    0.7,
    1.75,
    2.0,
    0.6,
    0.5,
    1.2,
    1.33,
    0.85,
)
_MIN_TEMPLATE_SIDE = 4
_EXACT_MATCH_SCORE = 0.98
_AMBIGUITY_MARGIN = 0.03


class OpenCVImageMatchEngine:
    """opencv-python-headless による高精度テンプレートマッチ。"""

    _SCALES = MATCH_SCALES

    def __init__(self) -> None:
        if cv2 is None or np is None:
            raise ImportError("opencv-python-headless is not installed")
        self._prepared_image: Image.Image | None = None
        self._prepared: list[tuple[float, object]] = []

    def _template_variants(
        self,
        template: Image.Image,
        abort_check: Callable[[], None] | None = None,
    ) -> list[tuple[float, object]]:
        """同じテンプレート画像の拡大縮小結果を再利用する。"""
        if self._prepared_image is template and self._prepared:
            return self._prepared
        if abort_check is not None:
            abort_check()
        template_gray = cv2.cvtColor(
            np.array(template.convert("RGB")),
            cv2.COLOR_RGB2GRAY,
        )
        prepared: list[tuple[float, object]] = []
        for scale in self._SCALES:
            if abort_check is not None:
                abort_check()
            resized = _resize_template(template_gray, scale)
            if resized is not None:
                prepared.append((scale, resized))
        if abort_check is not None:
            abort_check()
        self._prepared_image = template
        self._prepared = prepared
        return prepared

    def locate(
        self,
        template: Image.Image,
        screen: Image.Image,
        *,
        confidence: float,
        abort_check: Callable[[], None] | None = None,
    ) -> MatchResult:
        """テンプレート位置を返す（グレースケール・マルチスケール）。"""
        if abort_check is not None:
            abort_check()
        screen_gray = cv2.cvtColor(
            np.array(screen.convert("RGB")),
            cv2.COLOR_RGB2GRAY,
        )
        if abort_check is not None:
            abort_check()
        variants = self._template_variants(template, abort_check)
        best_val = -1.0
        best_loc = (0, 0)
        best_size = (template.width, template.height)
        best_result = None
        sh, sw = screen_gray.shape[:2]

        for scale, tpl in variants:
            if abort_check is not None:
                abort_check()
            th, tw = tpl.shape[:2]
            if tw > sw or th > sh:
                continue
            result = cv2.matchTemplate(
                screen_gray,
                tpl,
                cv2.TM_CCOEFF_NORMED,
            )
            if abort_check is not None:
                abort_check()
            _, max_val, _, max_loc = cv2.minMaxLoc(result)
            if abort_check is not None:
                abort_check()
            if float(max_val) > best_val:
                best_val = float(max_val)
                best_loc = (int(max_loc[0]), int(max_loc[1]))
                best_size = (tw, th)
                best_result = result
            if (
                scale == 1.0
                and best_val >= max(confidence, _EXACT_MATCH_SCORE)
            ):
                break

        if abort_check is not None:
            abort_check()
        if best_val < confidence:
            raise ImageMatchError(
                f"画像が見つかりません（最高一致度 {best_val:.2f}）"
            )
        if best_result is not None:
            if abort_check is not None:
                abort_check()
            second = _second_peak_score(
                best_result,
                best_loc,
                best_size[0],
                best_size[1],
            )
            if abort_check is not None:
                abort_check()
            if (
                second >= confidence
                and (best_val - second) < _AMBIGUITY_MARGIN
            ):
                raise ImageMatchError(
                    "画像の一致位置が曖昧です"
                    f"（最高 {best_val:.2f}、次点 {second:.2f}）"
                )
        return MatchResult(
            best_loc[0],
            best_loc[1],
            best_val,
            template_width=best_size[0],
            template_height=best_size[1],
        )


def _second_peak_score(
    result: object,
    max_loc: tuple[int, int],
    template_w: int,
    template_h: int,
) -> float:
    """勝ちピークの近傍を潰し、別位置の次点スコアを返す。"""
    masked = result.copy()
    x = int(max_loc[0])
    y = int(max_loc[1])
    y0 = max(0, y - template_h)
    y1 = min(masked.shape[0], y + template_h + 1)
    x0 = max(0, x - template_w)
    x1 = min(masked.shape[1], x + template_w + 1)
    masked[y0:y1, x0:x1] = -1.0
    _, second, _, _ = cv2.minMaxLoc(masked)
    return float(second)


def _resize_template(template_gray: object, scale: float) -> object | None:
    """スケールに応じてテンプレートをリサイズする。不可なら None。"""
    if abs(scale - 1.0) < 1e-6:
        return template_gray
    height, width = template_gray.shape[:2]
    new_w = max(1, int(round(width * scale)))
    new_h = max(1, int(round(height * scale)))
    if new_w < _MIN_TEMPLATE_SIDE or new_h < _MIN_TEMPLATE_SIDE:
        return None
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    return cv2.resize(
        template_gray,
        (new_w, new_h),
        interpolation=interpolation,
    )
