"""numpy による画像マッチ（正規化相互相関、R-01）。

OpenCV の matchTemplate(TM_CCOEFF_NORMED) と同じ式を numpy の FFT で計算する。

    R(x, y) = Σ T'(i, j)·I'(x+i, y+j) / sqrt(Σ T'(i, j)² · Σ I'(x+i, y+j)²)
    T' = T − mean(T)、I' = 窓内の I − 窓内の平均

- 分子: Σ T'·I'＝Σ T'·I（T' の合計は 0）。画面とテンプレートの相互相関を FFT で求める。
  画面の FFT は 1 回だけ計算し、全スケールで使い回す（循環相関でも、画面の大きさ以上の
  FFT サイズなら有効範囲は折り返しの影響を受けない）。
- 分母: 窓内の Σ I² − (Σ I)²/n を積分画像で求める。
- 平らな窓（分母がほぼ 0）の扱いも OpenCV に合わせる。

グレースケール化と拡大縮小は Pillow で行う（OpenCV と同じ ITU-R 601 の係数、
縮小は面積平均・拡大は双線形）。
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np
from PIL import Image

from src.infra.image_match.result import (
    ImageMatchError,
    ImageMatchNotFound,
    MatchResult,
)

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
_EPSILON = np.finfo(np.float64).eps
# 並列に調べる倍率の数の上限。
_MAX_WORKERS = 3
# 画面FFT・積分画像・倍率ごとの一時配列を含む推定作業メモリの予算。
# worker 数を絞るためのソフト上限で、プロセス全体のRSS上限ではない。
_MATCH_MEMORY_BUDGET_BYTES = 768 * 1024 * 1024


def _fast_len(n: int) -> int:
    """n 以上で、素因数が 2・3・5 だけの最小の長さ（FFT が速い）。"""
    best = 1
    while best < n:
        best *= 2
    p5 = 1
    while p5 < best:
        p35 = p5
        while p35 < best:
            p = p35
            while p < n:
                p *= 2
            best = min(best, p)
            p35 *= 3
        p5 *= 5
    return best


def _to_gray(image: Image.Image) -> np.ndarray:
    gray = image if image.mode == "L" else image.convert("RGB").convert("L")
    return np.asarray(gray, dtype=np.float64)


def _resize_gray(gray: Image.Image, scale: float) -> Image.Image | None:
    """スケールに応じてテンプレートをリサイズする。不可なら None。"""
    if abs(scale - 1.0) < 1e-6:
        return gray
    new_w = max(1, int(round(gray.width * scale)))
    new_h = max(1, int(round(gray.height * scale)))
    if new_w < _MIN_TEMPLATE_SIDE or new_h < _MIN_TEMPLATE_SIDE:
        return None
    resample = Image.Resampling.BOX if scale < 1.0 else Image.Resampling.BILINEAR
    return gray.resize((new_w, new_h), resample)


class _Screen:
    """1 枚の画面について、全スケールで使い回す計算結果。"""

    def __init__(self, pixels: np.ndarray) -> None:
        self.height, self.width = pixels.shape
        self.fft_shape = (_fast_len(self.height), _fast_len(self.width))
        self.spectrum = np.fft.rfft2(pixels, s=self.fft_shape)
        # 積分画像（先頭に 0 の行・列を足す）。
        self.sum1 = _integral(pixels)
        squared = pixels * pixels
        self.sum2 = _integral(squared)
        del squared

    def window_sums(self, sat: np.ndarray, th: int, tw: int) -> np.ndarray:
        """各位置の th×tw 窓の合計（積分画像から、縦・横の差を 1 回ずつ）。"""
        rows = self.height - th + 1
        cols = self.width - tw + 1
        band = sat[th : th + rows, :] - sat[0:rows, :]
        return band[:, tw : tw + cols] - band[:, 0:cols]


def _integral(values: np.ndarray) -> np.ndarray:
    # 行方向（連続したメモリ）を先に足すと、列方向を先に足すより約 2 倍速い。
    # 画素とその 2 乗は整数なので、足す順番を変えても結果は同じ（2^53 未満で丸めが無い）。
    sat = np.zeros((values.shape[0] + 1, values.shape[1] + 1), dtype=np.float64)
    np.cumsum(values, axis=1, out=sat[1:, 1:])
    np.cumsum(sat[1:, 1:], axis=0, out=sat[1:, 1:])
    return sat


def match_template_ccoeff_normed(
    screen: _Screen,
    template: np.ndarray,
    abort_check: Callable[[], None] | None = None,
) -> np.ndarray:
    """OpenCV の TM_CCOEFF_NORMED と同じ結果（大きさ (H−h+1, W−w+1)）。"""
    th, tw = template.shape
    rows = screen.height - th + 1
    cols = screen.width - tw + 1
    area = float(th * tw)
    centered = template - template.mean()
    templ_norm = float(np.sqrt(np.sum(centered * centered)))
    if templ_norm < _EPSILON:
        # 平らなテンプレートは全位置 1（OpenCV の小さいテンプレートと同じ。大きいと 0 になる版もある）。
        # どちらでも位置を決められないので、locate は「曖昧」で失敗する。
        return np.ones((rows, cols), dtype=np.float64)
    # rfft2(centered, s=fft_shape) と同じ。テンプレートは先頭 th 行以外 0 なので、
    # 横方向の変換はその th 行だけで済ませる。
    fft_h, fft_w = screen.fft_shape
    spectrum = np.fft.fft(np.fft.rfft(centered, n=fft_w, axis=1), n=fft_h, axis=0)
    del centered
    if abort_check is not None:
        abort_check()
    # 画面と同じ大きさの複素配列を増やさないよう、共役と掛け算はその場で行う。
    np.conjugate(spectrum, out=spectrum)
    spectrum *= screen.spectrum
    numerator = np.fft.irfft2(spectrum, s=screen.fft_shape)
    del spectrum
    numerator = numerator[:rows, :cols]
    if abort_check is not None:
        abort_check()
    # 窓内の Σ I'² = Σ I² − (Σ I)²/n（一時配列を増やさないよう、その場で計算する）。
    s1 = screen.window_sums(screen.sum1, th, tw)
    window_var = screen.window_sums(screen.sum2, th, tw)
    s1 *= s1
    s1 /= area
    window_var -= s1
    del s1
    np.maximum(window_var, 0.0, out=window_var)
    denom = np.sqrt(window_var, out=window_var)
    denom *= templ_norm
    # |分子| ≥ 分母（平らな窓・丸め誤差）の位置は、割る前の値で OpenCV と同じ扱いにする。
    # まれなので、その位置の値だけ取り出しておく（割り算は分子の配列の上でその場で行う）。
    # 割った値の絶対値が 1 以上 ⇔ |分子| ≥ max(分母, ε)。
    magnitude_all = np.abs(numerator)
    suspect = magnitude_all >= denom
    suspect &= magnitude_all >= _EPSILON
    del magnitude_all
    fixed: np.ndarray | None = None
    if suspect.any():
        num = numerator[suspect]
        den = denom[suspect]
        magnitude = np.abs(num)
        with np.errstate(divide="ignore", invalid="ignore"):
            fixed = np.where(
                magnitude < den,
                num / np.where(den > 0, den, 1.0),
                np.where(magnitude < den * 1.125, np.sign(num), 0.0),
            )
    np.maximum(denom, _EPSILON, out=denom)
    result = np.divide(numerator, denom, out=numerator)
    del denom
    if fixed is not None:
        result[suspect] = fixed
    return result


class ImageMatchEngine:
    """グレースケール・マルチスケールのテンプレートマッチ。"""

    _SCALES = MATCH_SCALES

    # 拡大縮小済みテンプレートを覚えておく画像の数。シナリオは数枚の画像を交互に探すことが多い。
    # 1 枚あたり 16 倍率で、元画像の数十倍程度（小さなボタン画像なら数 MB 未満）。
    _PREPARED_CACHE_SIZE = 8

    def __init__(self) -> None:
        self._prepared_image: Image.Image | None = None
        self._prepared_cache: OrderedDict[
            tuple[tuple[int, int], bytes],
            list[tuple[float, np.ndarray]],
        ] = OrderedDict()

    def _template_variants(
        self,
        template: Image.Image,
        abort_check: Callable[[], None] | None = None,
    ) -> list[tuple[float, np.ndarray]]:
        """同じテンプレート画像の拡大縮小結果を再利用する。"""
        # run_locate はタイムアウト後の画像寿命を分離するため、毎回テンプレートをコピーする。
        # オブジェクト同一性だけでキャッシュするとコピーごとに全倍率を再生成してしまうため、
        # 画像内容の fingerprint で同一テンプレートを識別する。
        if abort_check is not None:
            abort_check()
        gray = template.convert("RGB").convert("L")
        # RGB 変換後の画素で識別し、P モード等のパレット差も正しく反映する。
        fingerprint = hashlib.blake2b(gray.tobytes(), digest_size=16).digest()
        cache_key = (gray.size, fingerprint)
        cached = self._prepared_cache.get(cache_key)
        if cached:
            self._prepared_cache.move_to_end(cache_key)
            gray.close()
            self._prepared_image = template
            return cached
        prepared: list[tuple[float, np.ndarray]] = []
        for scale in self._SCALES:
            if abort_check is not None:
                abort_check()
            resized = _resize_gray(gray, scale)
            if resized is not None:
                prepared.append((scale, np.asarray(resized, dtype=np.float64)))
        if abort_check is not None:
            abort_check()
        self._prepared_image = template
        self._prepared_cache[cache_key] = prepared
        while len(self._prepared_cache) > self._PREPARED_CACHE_SIZE:
            self._prepared_cache.popitem(last=False)
        return prepared

    def locate(
        self,
        template: Image.Image,
        screen: Image.Image,
        *,
        confidence: float,
        abort_check: Callable[[], None] | None = None,
    ) -> MatchResult:
        """テンプレート位置を返す（グレースケール・マルチスケール）。

        まず 100% だけを調べ、ほぼ完全に一致すればそこで終える。見つからなければ残りの
        倍率を並列に調べる（FFT・配列計算は GIL を離すので、コア数に応じて速くなる）。
        どの倍率を採るかは倍率の並び順で決めるので、並列でも結果は逐次と同じ。
        """
        if abort_check is not None:
            abort_check()
        variants = self._template_variants(template, abort_check)
        screen_pixels = _to_gray(screen)
        sh, sw = screen_pixels.shape
        fitting = [(scale, tpl) for scale, tpl in variants if tpl.shape[0] <= sh and tpl.shape[1] <= sw]
        if not fitting:
            raise ImageMatchNotFound("画像が見つかりません（最高一致度 -1.00）")
        prepared_screen = _Screen(screen_pixels)
        if abort_check is not None:
            abort_check()

        def evaluate(tpl: np.ndarray) -> _ScaleMatch:
            if abort_check is not None:
                abort_check()
            result = match_template_ccoeff_normed(prepared_screen, tpl, abort_check)
            if abort_check is not None:
                abort_check()
            return _ScaleMatch.from_result(result, tpl.shape, confidence)

        matches: list[_ScaleMatch] = []
        first_scale, first_tpl = fitting[0]
        first = evaluate(first_tpl)
        matches.append(first)
        rest = fitting[1:]
        exact = first_scale == 1.0 and first.score >= max(confidence, _EXACT_MATCH_SCORE)
        if rest and not exact:
            matches.extend(
                _map_in_order(
                    evaluate,
                    [tpl for _, tpl in rest],
                    workers=_worker_count(len(rest), sh, sw),
                )
            )

        best = matches[0]
        for match in matches[1:]:
            if match.score > best.score:
                best = match
        if abort_check is not None:
            abort_check()
        if best.score < confidence:
            raise ImageMatchNotFound(f"画像が見つかりません（最高一致度 {best.score:.2f}）")
        if best.second >= confidence and (best.score - best.second) < _AMBIGUITY_MARGIN:
            raise ImageMatchError(
                "画像の一致位置が曖昧です"
                f"（最高 {best.score:.2f}、次点 {best.second:.2f}）"
            )
        return MatchResult(
            best.x,
            best.y,
            best.score,
            template_width=best.width,
            template_height=best.height,
        )


@dataclass(frozen=True)
class _ScaleMatch:
    """1 つの倍率での最高点（結果の配列は持たない。並列時のメモリを抑える）。"""

    score: float
    x: int
    y: int
    width: int
    height: int
    second: float

    @classmethod
    def from_result(
        cls,
        result: np.ndarray,
        shape: tuple[int, int],
        confidence: float,
    ) -> _ScaleMatch:
        index = int(np.argmax(result))
        y, x = divmod(index, result.shape[1])
        score = float(result[y, x])
        th, tw = shape
        # 次点は、この倍率が採用されうるときだけ計算する。
        second = _second_peak_score(result, (x, y), tw, th) if score >= confidence else -1.0
        return cls(score=score, x=x, y=y, width=tw, height=th, second=second)


def _estimate_screen_memory_bytes(height: int, width: int) -> int:
    """_Screen が保持する FFT スペクトルと2枚の積分画像の概算バイト数。"""
    fft_h, fft_w = _fast_len(height), _fast_len(width)
    spectrum = fft_h * (fft_w // 2 + 1) * np.dtype(np.complex128).itemsize
    integral = (height + 1) * (width + 1) * np.dtype(np.float64).itemsize * 2
    # NumPy FFT workspaces and allocator fragmentation are not represented by
    # ndarray.nbytes. Reserve a 25% headroom for the shared screen allocation.
    return int((spectrum + integral) * 1.25)


def _estimate_worker_memory_bytes(height: int, width: int) -> int:
    """1倍率のFFT・相関・窓統計で同時に必要となる配列の保守的概算。"""
    fft_h, fft_w = _fast_len(height), _fast_len(width)
    fft_spectrum = fft_h * (fft_w // 2 + 1) * np.dtype(np.complex128).itemsize
    fft_result = fft_h * fft_w * np.dtype(np.float64).itemsize
    # 相関（分子）の上で割り算までその場で行うので、同時に要る窓統計の配列は 2 枚
    # （窓の合計・分散）と、絶対値の一時配列が入れ替わりで 1 枚。4K の実測は約 250 MB。
    window_arrays = height * width * np.dtype(np.float64).itemsize * 2
    # FFT の作業領域・アロケータの断片化の分として 25% 上乗せする（RSS の上限ではない）。
    return int((fft_spectrum + fft_result + window_arrays) * 1.25)


def _worker_count(
    tasks: int,
    height: int | None = None,
    width: int | None = None,
    *,
    budget_bytes: int | None = None,
) -> int:
    """画面サイズに応じ、推定作業メモリ予算内で倍率の並列数を決める。"""
    workers = max(1, min(tasks, _MAX_WORKERS, os.cpu_count() or 1))
    if height is None or width is None or tasks <= 1:
        return workers
    budget = _MATCH_MEMORY_BUDGET_BYTES if budget_bytes is None else budget_bytes
    base = _estimate_screen_memory_bytes(height, width)
    per_worker = max(1, _estimate_worker_memory_bytes(height, width))
    available = max(0, budget - base)
    budget_workers = max(1, available // per_worker)
    return min(workers, int(budget_workers))


def _map_in_order(
    fn: Callable[[np.ndarray], _ScaleMatch],
    items: list[np.ndarray],
    *,
    workers: int | None = None,
) -> list[_ScaleMatch]:
    """fn を並列に適用し、items の順に結果を返す。1 つでも例外なら残りを取り消して送出。"""
    worker_count = _worker_count(len(items)) if workers is None else max(1, min(len(items), workers))
    if worker_count == 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="image-match") as pool:
        futures = [pool.submit(fn, item) for item in items]
        try:
            return [future.result() for future in futures]
        except BaseException:
            for future in futures:
                future.cancel()
            raise


def _second_peak_score(
    result: np.ndarray,
    max_loc: tuple[int, int],
    template_w: int,
    template_h: int,
) -> float:
    """勝ちピークの近傍を除いた次点を、結果配列のコピーを作らず返す。"""
    x, y = max_loc
    y0 = max(0, y - template_h)
    y1 = min(result.shape[0], y + template_h + 1)
    x0 = max(0, x - template_w)
    x1 = min(result.shape[1], x + template_w + 1)
    # 近傍以外は 4 つのスライスに分けて最大値を取る。
    # 4K 画面では相関結果だけで数十 MB になるため、配列全体の copy を避ける。
    regions = (
        result[:y0, :],
        result[y1:, :],
        result[y0:y1, :x0],
        result[y0:y1, x1:],
    )
    best = -1.0
    for region in regions:
        if region.size:
            best = max(best, float(region.max()))
    return best


_ENGINE: ImageMatchEngine | None = None


def get_image_match_engine() -> ImageMatchEngine:
    """共有の画像マッチエンジン（テンプレートの拡大縮小結果を使い回す）。"""
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = ImageMatchEngine()
    return _ENGINE
