"""ほかのスレッドから画面スレッドへ処理を渡す（R-12）。

Tk はスレッド安全ではないので、ワーカーやホットキー監視のスレッドから
root.after や winfo_exists を呼ばない。ほかのスレッドはスレッド安全なキューに
入れるだけにし、画面スレッドが短い間隔で取り出して実行する。
"""

from __future__ import annotations

import queue
from collections.abc import Callable

from src.infra.app_log import write_exception

POLL_INTERVAL_MS = 20
MAX_TASKS_PER_TICK = 200


class MainThreadDispatcher:
    """キューに入った処理を、画面スレッドで順に実行する。

    schedule は「ms 後に fn を画面スレッドで呼ぶ」関数（root.after）。
    schedule を呼ぶのは start と、画面スレッドで動く _drain の中だけ。
    """

    def __init__(
        self,
        schedule: Callable[[int, Callable[[], None]], object],
        *,
        interval_ms: int = POLL_INTERVAL_MS,
    ) -> None:
        self._schedule = schedule
        self._interval_ms = max(1, int(interval_ms))
        self._queue: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._closed = False
        self._started = False

    @property
    def closed(self) -> bool:
        return self._closed

    def post(self, fn: Callable[[], None]) -> None:
        """どのスレッドからでも呼べる。閉じたあとは捨てる。"""
        if self._closed:
            return
        self._queue.put(fn)

    def start(self) -> None:
        """画面スレッドから 1 回だけ呼ぶ。"""
        if self._started or self._closed:
            return
        self._started = True
        self._schedule(self._interval_ms, self._drain)

    def close(self) -> None:
        """以後の処理を受け付けず、残りも実行しない。"""
        self._closed = True
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def run_pending(self, limit: int = MAX_TASKS_PER_TICK) -> int:
        """キューの処理を最大 limit 件、いまのスレッドで実行する。実行した件数を返す。"""
        done = 0
        while done < limit and not self._closed:
            try:
                fn = self._queue.get_nowait()
            except queue.Empty:
                break
            done += 1
            try:
                fn()
            except Exception as exc:  # 1 件の失敗で画面の更新を止めない
                write_exception("error", "gui.main_thread.task_failed", exc, with_traceback=True)
        return done

    def _drain(self) -> None:
        self.run_pending()
        if self._closed:
            return
        try:
            self._schedule(self._interval_ms, self._drain)
        except Exception as exc:  # ウィンドウ破棄後など
            write_exception("warning", "gui.main_thread.reschedule_failed", exc)
            self._closed = True
