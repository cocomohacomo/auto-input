"""ポップアップ・小窓の位置と、ボタンの折り返し配置（画面外へはみ出さないための計算）。

Tk に依存しない純粋な関数にしておき、テストで確かめられるようにする。
"""

from __future__ import annotations

from collections.abc import Sequence


def place_below_or_above(
    *,
    anchor_x: int,
    anchor_top: int,
    anchor_bottom: int,
    width: int,
    height: int,
    screen_width: int,
    screen_height: int,
    margin: int = 4,
) -> tuple[int, int]:
    """入力欄の下に出す。下に入りきらず上の方が広ければ上に出す。左右は画面内に収める。"""
    below_room = screen_height - anchor_bottom - margin
    above_room = anchor_top - margin
    if height <= below_room or below_room >= above_room:
        y = anchor_bottom
    else:
        y = anchor_top - height
    y = max(0, min(y, screen_height - height))
    x = max(0, min(anchor_x, screen_width - width))
    return x, y


def flow_positions(
    sizes: Sequence[tuple[int, int]],
    width: int,
    *,
    gap: int = 2,
) -> tuple[list[tuple[int, int]], int]:
    """幅 width の中に、左から順に並べて折り返したときの各位置と、全体の高さ。

    1 つでも幅を超える要素は、その行に 1 つだけ置く（見切れはしても重ならない）。
    """
    positions: list[tuple[int, int]] = []
    x = y = row_height = 0
    for item_width, item_height in sizes:
        if x > 0 and x + item_width > width:
            x = 0
            y += row_height + gap
            row_height = 0
        positions.append((x, y))
        x += item_width + gap
        row_height = max(row_height, item_height)
    return positions, (y + row_height if sizes else 0)
