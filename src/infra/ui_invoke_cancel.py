"""UI スレッド委譲のタイムアウトを、実行中の処理から見る。"""

from __future__ import annotations

import threading

_guard = threading.Lock()
_events: list[threading.Event] = []


def push_cancel(event: threading.Event) -> None:
    """タイムアウト監視中のイベントを積む。"""
    with _guard:
        _events.append(event)


def pop_cancel(event: threading.Event) -> None:
    """監視を終える。"""
    with _guard:
        try:
            _events.remove(event)
        except ValueError:
            return


def cancel_is_set() -> bool:
    """いずれかの委譲が制限時間を超えたか。"""
    with _guard:
        events = list(_events)
    return any(event.is_set() for event in events)
