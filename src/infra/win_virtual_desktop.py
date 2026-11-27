"""Windows 仮想デスクトップ操作。"""

from __future__ import annotations

from typing import Literal

from src.infra.debug_log import debug_log

Direction = Literal["left", "right"]


class VirtualDesktopError(Exception):
    """仮想デスクトップ操作失敗。"""


def move_virtual_desktop(direction: Direction, steps: int = 1) -> int:
    """隣接デスクトップへ steps 回移動する。

    Returns:
        実際に移動した回数。
    """
    if steps < 1:
        return 0
    try:
        from pyvda import VirtualDesktop, get_virtual_desktops
    except ImportError as exc:
        raise VirtualDesktopError(
            "仮想デスクトップの移動機能を読み込めません。"
        ) from exc

    desktops = get_virtual_desktops()
    if len(desktops) < 2:
        debug_log("virtual_desktop.skip", reason="single_desktop", steps=steps)
        return 0

    current = VirtualDesktop.current()
    try:
        index = next(
            position
            for position, desktop in enumerate(desktops)
            if desktop.id == current.id
        )
    except StopIteration:
        index = max(0, current.number - 1)

    from src.infra.ui_invoke_cancel import cancel_is_set

    moved = 0
    for _ in range(steps):
        if cancel_is_set():
            debug_log(
                "virtual_desktop.cancel",
                direction=direction,
                moved=moved,
            )
            break
        if direction == "right":
            next_index = index + 1
            if next_index >= len(desktops):
                break
        elif direction == "left":
            next_index = index - 1
            if next_index < 0:
                break
        else:
            raise VirtualDesktopError(f"未対応の方向: {direction}")

        debug_log(
            "virtual_desktop.move",
            direction=direction,
            from_index=index,
            to_index=next_index,
            from_number=desktops[index].number,
            to_number=desktops[next_index].number,
        )
        desktops[next_index].go()
        index = next_index
        moved += 1

    debug_log("virtual_desktop.done", direction=direction, requested=steps, moved=moved)
    return moved
