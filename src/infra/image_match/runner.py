"""画像マッチ実行（タイムアウト付き）。"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Protocol

from PIL import Image

from src.infra.image_match.result import (
    ImageMatchError,
    ImageMatchTimeout,
    MatchResult,
)

# 1 回の照合の上限（照合が止まらなくなったときの安全弁。見つからないときの待ち時間ではない）。
# 全倍率を調べる時間は画面の画素数にほぼ比例する（Full HD で 1 秒前後、4K で 3〜4 秒）ため、
# Full HD を基準に画素数に合わせて広げる。
LOCATE_TIMEOUT_SEC = 3.0
LOCATE_TIMEOUT_MAX_SEC = 30.0
_BASE_PIXELS = 1920 * 1080
_LOCATE_LOCK = threading.Lock()
_ABORT_JOIN_SEC = 0.2


def locate_timeout_for(size: tuple[int, int]) -> float:
    """検索範囲の大きさ (幅, 高さ) に応じた、1 回の照合の上限（秒）。"""
    pixels = max(1, int(size[0])) * max(1, int(size[1]))
    return min(LOCATE_TIMEOUT_MAX_SEC, LOCATE_TIMEOUT_SEC * max(1.0, pixels / _BASE_PIXELS))


class ImageMatchBusy(ImageMatchError):
    """先行するマッチが終わるまで、次のマッチを始めない。"""


class _Locator(Protocol):
    def locate(
        self,
        template: Image.Image,
        screen: Image.Image,
        *,
        confidence: float,
        abort_check: Callable[[], None] | None = None,
    ) -> MatchResult: ...


def run_locate(
    engine: _Locator,
    template: Image.Image,
    screen: Image.Image,
    *,
    confidence: float,
    abort_check: Callable[[], None] | None = None,
    timeout_sec: float = LOCATE_TIMEOUT_SEC,
) -> MatchResult:
    """locate を別スレッドで実行し、タイムアウト時は中断する。

    ワーカーへ画像のコピーを渡す。タイムアウト後に呼び出し元が元画像を閉じても、
    まだ動いている照合スレッドの画像が無効にならないよう、コピーの寿命はワーカーが管理する。

    タイムアウト後は abort を立て、短い追加待機でロック解放を待つ。
    先行マッチが残っている間は、新しいマッチを足さない。
    """
    if not _LOCATE_LOCK.acquire(blocking=False):
        raise ImageMatchBusy(
            "前回の画像マッチ終了を待っています。少し待って再試行します"
        )

    worker_template: Image.Image | None = None
    worker_screen: Image.Image | None = None
    try:
        worker_template = template.copy()
        worker_screen = screen.copy()
    except BaseException:
        try:
            if worker_template is not None:
                worker_template.close()
        finally:
            _LOCATE_LOCK.release()
        raise
    assert worker_template is not None and worker_screen is not None

    holder: dict[str, object] = {"result": None, "error": None}
    caller_owns_lock = True
    timed_out = threading.Event()

    def target() -> None:
        try:
            holder["result"] = engine.locate(
                worker_template,
                worker_screen,
                confidence=confidence,
                abort_check=wrapped_abort,
            )
        except Exception as exc:
            holder["error"] = exc
        finally:
            try:
                try:
                    worker_template.close()
                finally:
                    worker_screen.close()
            finally:
                _LOCATE_LOCK.release()

    def wrapped_abort() -> None:
        if timed_out.is_set():
            raise ImageMatchTimeout("画像マッチがタイムアウトしました")
        if abort_check is not None:
            abort_check()

    try:
        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        caller_owns_lock = False
        thread.join(timeout_sec)
    finally:
        if caller_owns_lock:
            try:
                try:
                    worker_template.close()
                finally:
                    worker_screen.close()
            finally:
                _LOCATE_LOCK.release()

    if thread.is_alive():
        timed_out.set()
        thread.join(_ABORT_JOIN_SEC)
        raise ImageMatchTimeout(
            "画像マッチがタイムアウトしました"
            "（実行中の照合が終わるまで次の検索を待つ場合があります）"
        )
    error = holder["error"]
    if error is not None:
        if isinstance(error, Exception):
            raise error
        raise ImageMatchError(str(error))
    result = holder["result"]
    if not isinstance(result, MatchResult):
        raise ImageMatchError("画像マッチ結果を取得できませんでした")
    return result
