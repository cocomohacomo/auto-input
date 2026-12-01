"""画像検索とクリックを、モニタごとの実画素で揃える。"""

from __future__ import annotations

import ctypes
from collections.abc import Iterator
from contextlib import contextmanager

# プロセス全体は変えない。Tk の座標を崩さないため、スレッドだけ切り替える。
_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)


@contextmanager
def physical_screen() -> Iterator[None]:
    """このスレッドの間だけ、画面座標を実画素にする。

    DPI の違うモニタが並ぶと、DPI 非対応の矩形と
    SendInput の絶対座標は別の縮尺になる。
    検索範囲、スクリーンショット、クリックを同じ縮尺で扱う。
    """
    from src.infra.win32_api import user32

    # Windows 10 1607 より前には無い（型は win32_api で宣言済み）。
    set_context = getattr(user32, "SetThreadDpiAwarenessContext", None)
    if set_context is None:
        yield
        return
    previous = set_context(_PER_MONITOR_AWARE_V2)
    try:
        yield
    finally:
        if previous:
            set_context(previous)
