"""Win キー関連コマンドの分類と実行（単一エントリポイント）。"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from enum import Enum, auto

from src.infra.debug_log import debug_log

WIN_ARROW_KEYS = frozenset({"up", "down", "left", "right"})
ACTION_GAP_SEC = 0.03


class WinCommandKind(Enum):
    """Win コマンドの種別。"""

    WIN_TAP = auto()
    VIRTUAL_DESKTOP = auto()
    WINDOW_SNAP = auto()
    KEYBOARD = auto()


@dataclass(frozen=True)
class WinCommandPlan:
    """分類済み Win コマンド。"""

    kind: WinCommandKind
    hold_names: list[str]
    action_keys: list[str]
    pre_win_modifiers: list[str]
    vd_direction: str | None = None
    vd_count: int = 0


@dataclass
class WinCommandContext:
    """Win コマンド実行コンテキスト。"""

    target_hwnd: int | None = None
    restore_hwnd: int | None = None


def parse_hold_parts(hold_spec: str) -> list[str]:
    """hold 修飾キー列を正規化する。"""
    return [
        part.strip().casefold()
        for part in hold_spec.split("+")
        if part.strip()
    ]


def split_hold_before_win(hold_names: list[str]) -> tuple[list[str], bool]:
    """Win 以前の修飾キーと Win の有無に分割する。"""
    pre_win: list[str] = []
    has_win = False
    for name in hold_names:
        if name == "win":
            has_win = True
            break
        pre_win.append(name)
    return pre_win, has_win


def classify_win_command(
    hold_names: list[str],
    action_keys: list[str],
) -> WinCommandPlan | None:
    """hold + action から実行計画を返す。Win 非含有なら None。"""
    if "win" not in hold_names:
        return None
    pre_win, _has_win = split_hold_before_win(hold_names)

    if not action_keys:
        return WinCommandPlan(
            kind=WinCommandKind.WIN_TAP,
            hold_names=hold_names,
            action_keys=[],
            pre_win_modifiers=pre_win,
        )

    hold_set = set(hold_names)
    if {"ctrl", "win"}.issubset(hold_set):
        direction = action_keys[0].casefold()
        if direction in ("left", "right"):
            normalized = [key.casefold() for key in action_keys]
            if all(key == direction for key in normalized):
                return WinCommandPlan(
                    kind=WinCommandKind.VIRTUAL_DESKTOP,
                    hold_names=hold_names,
                    action_keys=action_keys,
                    pre_win_modifiers=pre_win,
                    vd_direction=direction,
                    vd_count=len(action_keys),
                )

    if hold_names == ["win"] and all(
        key.casefold() in WIN_ARROW_KEYS for key in action_keys
    ):
        return WinCommandPlan(
            kind=WinCommandKind.WINDOW_SNAP,
            hold_names=hold_names,
            action_keys=action_keys,
            pre_win_modifiers=pre_win,
        )

    return WinCommandPlan(
        kind=WinCommandKind.KEYBOARD,
        hold_names=hold_names,
        action_keys=action_keys,
        pre_win_modifiers=pre_win,
    )


def plan_from_hold_token(token: str) -> WinCommandPlan | None:
    """hold: トークンから実行計画を構築する。"""
    from src.domain.nav_parse import hold_token_action_keys, hold_token_hold_spec

    if not token.startswith("hold:"):
        return None
    hold_names = parse_hold_parts(hold_token_hold_spec(token))
    return classify_win_command(hold_names, hold_token_action_keys(token))


def plan_from_hotkey_spec(spec: str, *, repeat: int = 1) -> WinCommandPlan | None:
    """hotkey spec (ctrl+win+right 等) から実行計画を構築する。"""
    parts = parse_hold_parts(spec.replace("|", "+"))
    if len(parts) < 2 or "win" not in parts[:-1]:
        if parts == ["win"]:
            return classify_win_command(["win"], [])
        return None
    hold_names = parts[:-1]
    key = parts[-1]
    return classify_win_command(hold_names, [key] * max(1, repeat))


def requires_ui_thread(plan: WinCommandPlan) -> bool:
    """UI スレッド実行が必要か（仮想デスクトップ API のみ）。"""
    return plan.kind == WinCommandKind.VIRTUAL_DESKTOP


def is_win_command_token(token: str) -> bool:
    """Win 関連コマンドトークンか。"""
    from src.domain.nav_parse import (
        hold_token_hold_spec,
        hotkey_token_spec,
        is_hold_token,
        is_hotkey_token,
    )

    if token == "win":
        return True
    if is_hold_token(token):
        return plan_from_hold_token(token) is not None
    if is_hotkey_token(token):
        return plan_from_hotkey_spec(hotkey_token_spec(token)) is not None
    return False


def token_plan(token: str) -> WinCommandPlan | None:
    """任意トークンから Win 実行計画を返す。"""
    from src.domain.nav_parse import (
        hotkey_token_repeat,
        hotkey_token_spec,
        is_hold_token,
        is_hotkey_token,
    )

    if token == "win":
        return classify_win_command(["win"], [])
    if is_hold_token(token):
        return plan_from_hold_token(token)
    if is_hotkey_token(token):
        return plan_from_hotkey_spec(
            hotkey_token_spec(token),
            repeat=hotkey_token_repeat(token),
        )
    return None


def _execute_virtual_desktop(plan: WinCommandPlan) -> None:
    from src.infra.win_keyboard import KeyboardError
    from src.infra.win_virtual_desktop import (
        VirtualDesktopError,
        move_virtual_desktop,
    )

    if not plan.vd_direction or plan.vd_count < 1:
        raise KeyboardError("仮想デスクトップ移動の指定が不正です")
    debug_log(
        "win_command.vd",
        direction=plan.vd_direction,
        count=plan.vd_count,
        thread=threading.current_thread().name,
    )
    try:
        moved = move_virtual_desktop(
            plan.vd_direction,  # type: ignore[arg-type]
            plan.vd_count,
        )
    except VirtualDesktopError as exc:
        raise KeyboardError(str(exc)) from exc
    debug_log(
        "win_command.vd.done",
        direction=plan.vd_direction,
        requested=plan.vd_count,
        moved=moved,
    )
    if moved < plan.vd_count:
        raise KeyboardError(
            "仮想デスクトップを "
            f"{plan.vd_count} 回移動できませんでした"
            f"（{moved} 回で止まりました）。"
        )


def _execute_window_snap(plan: WinCommandPlan, ctx: WinCommandContext) -> None:
    from src.infra.win_keyboard import KeyboardError
    from src.infra.win_window_snap import (
        apply_win_arrow_actions,
        set_snap_target_hwnd,
    )

    previous = None
    if ctx.target_hwnd:
        from src.infra.win_window_snap import get_snap_target_hwnd

        previous = get_snap_target_hwnd()
        set_snap_target_hwnd(ctx.target_hwnd)
    try:
        if not apply_win_arrow_actions(plan.action_keys):
            raise KeyboardError(
                "Win+矢印操作に失敗しました"
                "（配置が変わらないか、対象ウィンドウが前面にありません）",
            )
    finally:
        if ctx.target_hwnd is not None:
            set_snap_target_hwnd(previous)


def _execute_keyboard_chord(plan: WinCommandPlan, ctx: WinCommandContext) -> None:
    """Win 修飾キー付きキーボードコマンドをハードウェアレベルで送信する。"""
    import time

    from src.infra.hardware_keyboard import send_chord_from_names
    from src.infra.shell_shortcut_fallback import try_shell_shortcut_fallback
    from src.infra.win_keyboard import KeyboardError

    keyboard_actions: list[str] = []
    for action_key in plan.action_keys:
        if _try_api_action(plan, action_key, ctx):
            time.sleep(ACTION_GAP_SEC)
            continue
        keyboard_actions.append(action_key)

    if not keyboard_actions:
        return

    from src.infra.shell_shortcut_fallback import confirm_verifiable_shortcut

    already_fell_back = False
    try:
        send_chord_from_names(plan.hold_names, keyboard_actions)
    except KeyboardError:
        if not try_shell_shortcut_fallback(plan.hold_names, keyboard_actions):
            raise
        already_fell_back = True
        debug_log(
            "win_command.keyboard.shell_fallback",
            hold=plan.hold_names,
            actions=keyboard_actions,
        )
    if not confirm_verifiable_shortcut(
        plan.hold_names,
        keyboard_actions,
        already_fell_back=already_fell_back,
    ):
        raise KeyboardError("ショートカットの効果を確認できませんでした")


def _try_api_action(
    plan: WinCommandPlan,
    action_key: str,
    ctx: WinCommandContext,
) -> bool:
    action = action_key.casefold()
    hold_set = set(plan.hold_names)

    if {"ctrl", "win"}.issubset(hold_set) and action in ("left", "right"):
        _execute_virtual_desktop(
            WinCommandPlan(
                kind=WinCommandKind.VIRTUAL_DESKTOP,
                hold_names=plan.hold_names,
                action_keys=[action_key],
                pre_win_modifiers=plan.pre_win_modifiers,
                vd_direction=action,
                vd_count=1,
            )
        )
        return True

    if plan.hold_names == ["win"] and action in WIN_ARROW_KEYS:
        _execute_window_snap(
            WinCommandPlan(
                kind=WinCommandKind.WINDOW_SNAP,
                hold_names=plan.hold_names,
                action_keys=[action_key],
                pre_win_modifiers=[],
            ),
            ctx,
        )
        return True
    return False


def _execute_win_tap() -> None:
    from src.infra.win_key import press_win_key

    press_win_key()


def execute_plan(plan: WinCommandPlan, ctx: WinCommandContext | None = None) -> None:
    """分類済み計画を実行する。"""
    from src.infra.win_keyboard import check_failsafe

    exec_ctx = ctx or WinCommandContext()
    check_failsafe()
    debug_log(
        "win_command.execute",
        kind=plan.kind.name,
        hold=plan.hold_names,
        actions=plan.action_keys,
        thread=threading.current_thread().name,
        restore_hwnd=int(exec_ctx.restore_hwnd or 0),
    )

    if plan.kind == WinCommandKind.WIN_TAP:
        _execute_win_tap()
        return
    if plan.kind == WinCommandKind.VIRTUAL_DESKTOP:
        _execute_virtual_desktop(plan)
        return
    if plan.kind == WinCommandKind.WINDOW_SNAP:
        _execute_window_snap(plan, exec_ctx)
        return
    _execute_keyboard_chord(plan, exec_ctx)


def execute_win_command(
    hold_names: list[str],
    action_keys: list[str],
    ctx: WinCommandContext | None = None,
) -> bool:
    """hold + action を実行。Win 非含有なら False。"""
    plan = classify_win_command(hold_names, action_keys)
    if plan is None:
        return False
    execute_plan(plan, ctx)
    return True


def execute_token(
    token: str,
    ctx: WinCommandContext | None = None,
    *,
    prepare_shell_focus: bool = False,
) -> bool:
    """トークンを Win コマンドとして実行。該当しなければ False。"""
    del prepare_shell_focus
    plan = token_plan(token)
    if plan is None:
        return False
    execute_plan(plan, ctx or WinCommandContext())
    return True


def execute_token_with_focus_restore(
    token: str,
    *,
    restore_hwnd: int | None,
    target_hwnd: int | None = None,
    prepare_shell_focus: bool = True,
) -> bool:
    """Win コマンドを実行する（後方互換ラッパー）。"""
    del prepare_shell_focus
    return execute_token(
        token,
        WinCommandContext(
            target_hwnd=target_hwnd,
            restore_hwnd=restore_hwnd,
        ),
    )
