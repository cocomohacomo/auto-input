"""Treeview 列幅を表示領域へ比率配分する。"""

from __future__ import annotations

from tkinter import ttk
from typing import Literal

# 列の文字の寄せ方（Treeview の anchor）。
Anchor = Literal["n", "ne", "e", "se", "s", "sw", "w", "nw", "center"]
ColumnSpec = tuple[str, float, Anchor]


def compute_column_widths(
    column_specs: tuple[ColumnSpec, ...],
    visible_width: int,
    *,
    min_width: int = 24,
) -> list[int] | None:
    """表示幅へ比率配分した列幅リストを返す。計算不可なら None。"""
    usable = max(int(visible_width), 0)
    if usable <= 2 or not column_specs:
        return None

    count = len(column_specs)
    if usable < min_width * count:
        return [min_width] * count

    widths: list[int] = []
    remaining = usable
    for index, (_, ratio, _) in enumerate(column_specs):
        if index == count - 1:
            widths.append(max(min_width, remaining))
        else:
            width = max(min_width, int(usable * ratio))
            widths.append(width)
            remaining -= width
    return widths


def layout_widths(
    preferred: dict[str, int],
    fill: str,
    visible_width: int,
    *,
    min_fill: int = 160,
    floor: int = 48,
) -> dict[str, int]:
    """表示する列幅。fill 列に残りの幅をあて、ほかの列は利用者が決めた幅（preferred）。

    入りきらないときは、ほかの列を比率を保って floor まで縮める（preferred は変えない。
    窓を広げれば元の幅に戻る）。それでも入らなければ横スクロールに任せる。
    """
    others = {name: max(floor, int(width)) for name, width in preferred.items() if name != fill}
    room = int(visible_width) - min_fill
    total = sum(others.values())
    if total > room and total > 0:
        shrinkable = sum(width - floor for width in others.values())
        excess = total - max(room, floor * len(others))
        if shrinkable > 0:
            ratio = min(1.0, excess / shrinkable)
            others = {
                name: max(floor, round(width - (width - floor) * ratio))
                for name, width in others.items()
            }
    widths = dict(others)
    widths[fill] = max(min_fill, int(visible_width) - sum(others.values()))
    return {name: widths[name] for name in preferred}


def needs_horizontal_scroll(
    total_width: int,
    visible_width: int,
) -> bool:
    """合計列幅が表示幅を超えるか。"""
    return int(total_width) > max(int(visible_width), 0)


# ttk.Treeview の横スクロール 1 unit は 1px のため、矢印ではほぼ動かない。
HSCROLL_UNIT_PIXELS = 80


def scale_xview_scroll_args(
    args: tuple[str, ...],
    *,
    unit_pixels: int = HSCROLL_UNIT_PIXELS,
) -> tuple[str, ...]:
    """横スクロールの units を実ピクセル量へ変換する。"""
    if len(args) < 3:
        return args
    if args[0] != "scroll" or args[2] != "units":
        return args
    try:
        amount = int(args[1])
    except (TypeError, ValueError):
        return args
    step = max(1, int(unit_pixels))
    return ("scroll", str(amount * step), "units")


def fit_treeview_columns(
    tree: ttk.Treeview,
    column_specs: tuple[ColumnSpec, ...],
    visible_width: int,
    *,
    min_width: int = 24,
) -> bool:
    """列幅を visible_width に比率配分する。

    Returns:
        横スクロールが必要なら True。
    """
    widths = compute_column_widths(
        column_specs,
        visible_width,
        min_width=min_width,
    )
    if widths is None:
        return False

    changed = False
    for (name, _, anchor), width in zip(column_specs, widths):
        current = int(tree.column(name, "width"))
        if current == width:
            continue
        tree.column(
            name,
            width=width,
            minwidth=min_width,
            stretch=False,
            anchor=anchor,
        )
        changed = True
    if changed:
        tree.xview_moveto(0)
    return needs_horizontal_scroll(sum(widths), visible_width)
