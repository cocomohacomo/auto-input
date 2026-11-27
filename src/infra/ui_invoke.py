"""UI スレッドへの同期委譲（単一実装）。"""

from __future__ import annotations

import threading
from collections.abc import Callable

from src.infra.ui_invoke_cancel import pop_cancel, push_cancel
from src.messages import UI_THREAD_TIMEOUT

DEFAULT_UI_INVOKE_TIMEOUT_SEC = 5.0


def invoke_sync(
    schedule: Callable[[Callable[[], None]], None],
    fn: Callable[[], None],
    *,
    timeout_sec: float = DEFAULT_UI_INVOKE_TIMEOUT_SEC,
) -> None:
    """schedule 経由で fn を同期実行する。

    タイムアウト後に delayed 実行されても副作用を起こさない。
    """
    done = threading.Event()
    cancelled = threading.Event()
    error: list[BaseException] = []

    def wrapper() -> None:
        if cancelled.is_set():
            return
        push_cancel(cancelled)
        try:
            if cancelled.is_set():
                return
            fn()
        except BaseException as exc:
            error.append(exc)
        finally:
            pop_cancel(cancelled)
            done.set()

    schedule(wrapper)
    if not done.wait(timeout_sec):
        cancelled.set()
        raise TimeoutError(UI_THREAD_TIMEOUT)
    if error:
        raise error[0]
