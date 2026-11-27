"""フローコマンドリストの操作。"""

from __future__ import annotations

from src.domain.flow_control import FlowControl


def ensure_length(items: list[str], length: int, fill: str) -> None:
    """リストを length 件まで fill でパディングする。"""
    while len(items) < length:
        items.append(fill)


def set_at(items: list[str], index: int, value: str, *, fill: str) -> None:
    """index 番目を value に設定する（不足分は fill で拡張）。"""
    ensure_length(items, index + 1, fill)
    items[index] = value


def trim_to_length(items: list[str], length: int) -> None:
    """リストを length 件に切り詰める。"""
    if length < len(items):
        del items[length:]


def ensure_flow_controls(
    flow_controls: list[FlowControl],
    length: int,
) -> None:
    """flow_controls を length 件まで拡張する。"""
    while len(flow_controls) < length:
        flow_controls.append(FlowControl())


def trim_flow_controls(flow_controls: list[FlowControl], length: int) -> None:
    """flow_controls を length 件に切り詰める。"""
    if length < len(flow_controls):
        del flow_controls[length:]


def insert_at(
    commands: list[str],
    index: int,
    *,
    flow_labels: list[str] | None = None,
    flow_controls: list[FlowControl] | None = None,
    flow_sent_data: list[str] | None = None,
) -> None:
    """index に空フローを挿入する。"""
    commands.insert(index, "")
    if flow_labels is not None:
        flow_labels.insert(index, "")
    if flow_controls is not None:
        flow_controls.insert(index, FlowControl())
    if flow_sent_data is not None:
        flow_sent_data.insert(index, "")


def remove_at(
    commands: list[str],
    index: int,
    *,
    flow_labels: list[str] | None = None,
    flow_controls: list[FlowControl] | None = None,
    flow_sent_data: list[str] | None = None,
) -> None:
    """index のフローを削除する。"""
    del commands[index]
    if flow_labels is not None:
        del flow_labels[index]
    if flow_controls is not None:
        del flow_controls[index]
    if flow_sent_data is not None and index < len(flow_sent_data):
        del flow_sent_data[index]


def swap_at(
    commands: list[str],
    index_a: int,
    index_b: int,
    *,
    flow_labels: list[str] | None = None,
    flow_controls: list[FlowControl] | None = None,
    flow_sent_data: list[str] | None = None,
) -> None:
    """index_a と index_b のフローを入れ替える。"""
    commands[index_a], commands[index_b] = (
        commands[index_b],
        commands[index_a],
    )
    if flow_labels is not None:
        flow_labels[index_a], flow_labels[index_b] = (
            flow_labels[index_b],
            flow_labels[index_a],
        )
    if flow_controls is not None:
        flow_controls[index_a], flow_controls[index_b] = (
            flow_controls[index_b],
            flow_controls[index_a],
        )
    if flow_sent_data is not None:
        ensure_length(flow_sent_data, max(index_a, index_b) + 1, "")
        flow_sent_data[index_a], flow_sent_data[index_b] = (
            flow_sent_data[index_b],
            flow_sent_data[index_a],
        )
