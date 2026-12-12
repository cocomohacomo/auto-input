"""ほかのスレッドから画面スレッドへ処理を渡す（R-12）。

Tk はスレッド安全ではない。ワーカーはロック付きの有限キューへ処理を渡し、
画面スレッドだけが callback を実行する。更新通知はキー単位で最新値へ集約する。
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import dataclass

from src.infra.app_log import write_exception

POLL_INTERVAL_MS = 20
MAX_TASKS_PER_TICK = 200
MAX_PENDING_TASKS = 2048
MAX_IMPORTANT_TASKS = 128
MAX_IMPORTANT_OVERFLOW_TASKS = 128


@dataclass
class _Task:
    callback: Callable[[], None]
    enqueued_at: float


class MainThreadDispatcher:
    """画面スレッドで callback を順に実行する有限 dispatcher。

    schedule は root.after 相当。呼び出すのは start と画面スレッド上の _drain のみ。
    important callback は通常通知より優先する。キー付き通知は同じキーで最新値に集約。
    """

    def __init__(
        self,
        schedule: Callable[[int, Callable[[], None]], object],
        *,
        interval_ms: int = POLL_INTERVAL_MS,
        max_pending: int = MAX_PENDING_TASKS,
        max_important: int = MAX_IMPORTANT_TASKS,
        max_important_overflow: int = MAX_IMPORTANT_OVERFLOW_TASKS,
    ) -> None:
        self._schedule = schedule
        self._interval_ms = max(1, int(interval_ms))
        self._max_pending = max(1, int(max_pending))
        self._max_important = max(1, int(max_important))
        self._max_important_overflow = max(0, int(max_important_overflow))
        self._condition = threading.Condition()
        self._owner_thread_id = threading.get_ident()
        self._queue: OrderedDict[object, _Task] = OrderedDict()
        self._important: OrderedDict[object, _Task] = OrderedDict()
        # 主キュー満杯時の有限spill領域。UI producerをblockせず、重要通知の
        # 一時的な集中を吸収する。通常通知より常に優先してdrainする。
        self._important_overflow: OrderedDict[object, _Task] = OrderedDict()
        self._sequence = 0
        self._closed = False
        self._started = False
        self._dropped_count = 0
        self._rejected_important_count = 0
        self._max_queue_age_ms = 0.0

    @property
    def closed(self) -> bool:
        with self._condition:
            return self._closed

    @property
    def pending_count(self) -> int:
        with self._condition:
            return len(self._queue) + len(self._important) + len(self._important_overflow)

    @property
    def dropped_count(self) -> int:
        with self._condition:
            return self._dropped_count

    @property
    def rejected_important_count(self) -> int:
        with self._condition:
            return self._rejected_important_count

    @property
    def max_queue_age_ms(self) -> float:
        with self._condition:
            return self._max_queue_age_ms

    def post(
        self,
        fn: Callable[[], None],
        *,
        key: Hashable | None = None,
        important: bool = False,
    ) -> bool:
        """どのスレッドからでも呼べる。受理した場合 True。close 後は False。

        通常通知は上限時に破棄数を記録して False。important も専用枠が満杯なら
        待たずに False を返し、呼び出し元がタイムアウトや代替処理を選べるようにする。
        画面スレッド自身からの投稿だけは安全に inline 実行する。
        """
        run_inline = False
        with self._condition:
            if self._closed:
                return False
            target = self._important if important else self._queue
            limit = self._max_important if important else self._max_pending
            task_key: object
            if key is None:
                self._sequence += 1
                task_key = ("sequence", self._sequence)
            else:
                task_key = ("key", key)

            while True:
                if self._closed:
                    return False
                existing = target.get(task_key)
                if existing is None and important:
                    existing = self._important_overflow.get(task_key)
                if existing is not None:
                    existing.callback = fn
                    return True
                if len(target) < limit:
                    target[task_key] = _Task(fn, time.monotonic())
                    return True
                if not important:
                    self._dropped_count += 1
                    return False
                if threading.get_ident() == self._owner_thread_id:
                    self._rejected_important_count += 1
                    run_inline = True
                    break
                if len(self._important_overflow) < self._max_important_overflow:
                    self._important_overflow[task_key] = _Task(fn, time.monotonic())
                    return True
                self._rejected_important_count += 1
                return False

        if run_inline:
            try:
                fn()
            except Exception as exc:
                write_exception("error", "gui.main_thread.task_failed", exc, with_traceback=True)
            return True
        return False

    def start(self) -> None:
        """画面スレッドから 1 回だけ呼ぶ。"""
        with self._condition:
            if self._started or self._closed:
                return
            self._started = True
        self._schedule(self._interval_ms, self._drain)

    def close(self) -> None:
        """以後の処理を受け付けず、残りも実行しない。post と原子的に同期する。"""
        with self._condition:
            self._closed = True
            self._queue.clear()
            self._important.clear()
            self._important_overflow.clear()
            self._condition.notify_all()

    def run_pending(self, limit: int = MAX_TASKS_PER_TICK) -> int:
        """最大 limit 件を実行し、実行件数を返す。"""
        done = 0
        while done < max(0, limit):
            with self._condition:
                if self._closed:
                    break
                if self._important:
                    _key, task = self._important.popitem(last=False)
                elif self._important_overflow:
                    _key, task = self._important_overflow.popitem(last=False)
                elif self._queue:
                    _key, task = self._queue.popitem(last=False)
                else:
                    break
                age_ms = max(0.0, (time.monotonic() - task.enqueued_at) * 1000.0)
                self._max_queue_age_ms = max(self._max_queue_age_ms, age_ms)
                self._condition.notify_all()
            done += 1
            try:
                task.callback()
            except Exception as exc:  # 1 件の失敗で画面の更新を止めない
                write_exception("error", "gui.main_thread.task_failed", exc, with_traceback=True)
        return done

    def _drain(self) -> None:
        self.run_pending()
        if self.closed:
            return
        try:
            self._schedule(self._interval_ms, self._drain)
        except Exception as exc:  # ウィンドウ破棄後など
            write_exception("warning", "gui.main_thread.reschedule_failed", exc)
            self.close()
