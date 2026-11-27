"""実行中フロー行のハイライト（Treeview タグ）。"""

from __future__ import annotations

from tkinter import ttk

PROCESSING_TAG = "processing"
PROCESSING_BG = "#ffe08a"
PROCESSING_FG = "#1a1a1a"


def processing_row_index(
    *,
    is_inputting: bool,
    processing_flow_order: int,
) -> int | None:
    """ハイライト対象の 0 始まり行インデックス。対象なしは None。"""
    if not is_inputting or processing_flow_order < 1:
        return None
    return processing_flow_order - 1


def enable_treeview_item_tags(style: ttk.Style) -> None:
    """Windows テーマでも Treeview タグ背景色を有効にする。"""

    def _fixed_map(option: str) -> list:
        return [
            elm
            for elm in style.map("Treeview", query_opt=option)
            if elm[:2] != ("!disabled", "!selected")
        ]

    style.map(
        "Treeview",
        foreground=_fixed_map("foreground"),
        background=_fixed_map("background"),
    )


def configure_processing_tag(tree: ttk.Treeview) -> None:
    """処理中行タグの色を設定する。"""
    tree.tag_configure(
        PROCESSING_TAG,
        background=PROCESSING_BG,
        foreground=PROCESSING_FG,
    )


def row_tags_for_index(
    row_index: int,
    processing_index: int | None,
) -> tuple[str, ...]:
    """行挿入時に付けるタグを返す。"""
    if processing_index is not None and row_index == processing_index:
        return (PROCESSING_TAG,)
    return ()


def yview_for_highlight_row(
    row_index: int,
    row_count: int,
    first: float,
    last: float,
) -> float | None:
    """ハイライト行を可視にする yview_moveto。不要なら None。"""
    if row_count <= 1 or not (0 <= row_index < row_count):
        return None
    visible = last - first
    if visible <= 0 or visible >= 1.0 - 1e-12:
        return None
    first_index = int(round(first * row_count))
    visible_count = max(1, int(round(visible * row_count)))
    last_index = min(
        row_count - 1,
        first_index + visible_count - 1,
    )
    max_first = max(0.0, 1.0 - visible)
    if row_index < first_index:
        target = row_index / row_count
        return max(0.0, min(max_first, target))
    if row_index > last_index:
        new_first = row_index + 1 - visible_count
        return max(0.0, min(max_first, new_first / row_count))
    if row_index == last_index and row_index < row_count - 1:
        target = (first_index + 1) / row_count
        return max(0.0, min(max_first, target))
    return None


def scroll_highlight_into_view(
    tree: ttk.Treeview,
    row_index: int,
) -> None:
    """処理中行が表示外または表示末端なら縦スクロールする。"""
    items = tree.get_children()
    row_count = len(items)
    if not (0 <= row_index < row_count):
        return
    first, last = (float(part) for part in tree.yview())
    target = yview_for_highlight_row(
        row_index,
        row_count,
        first,
        last,
    )
    if target is not None:
        tree.yview_moveto(target)
        return
    item = items[row_index]
    bbox = tree.bbox(item)
    if not bbox:
        tree.see(item)
        return
    _x, top, _w, height = bbox
    if top + height > tree.winfo_height():
        tree.yview_scroll(1, "units")
    elif top < 0:
        tree.yview_scroll(-1, "units")
