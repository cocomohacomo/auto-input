"""裏スレッドの重い処理が、画面スレッドを待たせないようにする。

Python では同時に 1 つのスレッドしか Python のコードを動かせない（GIL）。裏で大きなファイルを
読んでいると、XML の解析などの長い処理の間、画面スレッドが 0.1〜0.2 秒ほど待たされ、画面が
カクつく。また、たくさんのオブジェクトを作る間に走るごみ集め（gc）も、その間すべてのスレッドを止める。

- yield_to_other_threads(): 1 行読むごとなどに呼び、画面スレッドに順番を譲る（time.sleep(0)）。
- gc_paused(): 読み込みの間だけごみ集めを止め、終わったら元に戻す。読み込みが重なっても、
  最後の 1 つが終わるまで止めておく。読み込みで作るオブジェクトは循環参照をほとんど作らない
  （終わった後の 1 回のごみ集めで片付く）ので、止めてもメモリはほぼ増えない。
"""

from __future__ import annotations

import gc
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

_lock = threading.Lock()
_depth = 0
_was_enabled = False


def yield_to_other_threads() -> None:
    """GIL を手放し、待っているスレッド（画面）に先に動いてもらう。"""
    time.sleep(0)


@contextmanager
def gc_paused() -> Iterator[None]:
    """この間だけごみ集めを止める（入れ子・別スレッドからの重なりも可）。"""
    global _depth, _was_enabled
    with _lock:
        if _depth == 0:
            _was_enabled = gc.isenabled()
            gc.disable()
        _depth += 1
    try:
        yield
    finally:
        with _lock:
            _depth -= 1
            if _depth == 0 and _was_enabled:
                gc.enable()
