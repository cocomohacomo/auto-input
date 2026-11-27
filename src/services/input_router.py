"""遷移トークン実行の単一ルーター。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto

from src.infra.debug_log import debug_log


class TokenRoute(Enum):
    """トークン実行経路。"""

    KEY = auto()
    TEXT = auto()
    HOLD = auto()
    HOTKEY = auto()
    WIN = auto()


@dataclass(frozen=True)
class TokenExecutionPlan:
    """トークン1件の実行計画。"""

    token: str
    route: TokenRoute
    run_on_ui_thread: bool = False


@dataclass
class RouterContext:
    """実行時コンテキスト。"""

    target_hwnd: int | None = None
    restore_hwnd: int | None = None
    current_sheet_name: str = ""


def plan_token(token: str) -> TokenExecutionPlan:
    """トークンから実行計画を返す（分類の唯一の入口）。"""
    from src.domain.nav_parse import (
        is_current_sheet_token,
        is_hold_token,
        is_hotkey_token,
        is_now_token,
        is_text_token,
    )
    from src.infra.win_command import WinCommandKind, requires_ui_thread, token_plan

    win_plan = token_plan(token)
    if win_plan is not None:
        if win_plan.kind == WinCommandKind.WIN_TAP:
            return TokenExecutionPlan(token=token, route=TokenRoute.KEY)
        return TokenExecutionPlan(
            token=token,
            route=TokenRoute.WIN,
            run_on_ui_thread=requires_ui_thread(win_plan),
        )
    if (
        is_text_token(token)
        or is_now_token(token)
        or is_current_sheet_token(token)
    ):
        return TokenExecutionPlan(token=token, route=TokenRoute.TEXT)
    if is_hold_token(token):
        return TokenExecutionPlan(token=token, route=TokenRoute.HOLD)
    if is_hotkey_token(token):
        return TokenExecutionPlan(token=token, route=TokenRoute.HOTKEY)
    return TokenExecutionPlan(token=token, route=TokenRoute.KEY)


def requires_ui_thread_for_token(token: str) -> bool:
    """UI スレッド実行が必要なトークンか。"""
    return plan_token(token).run_on_ui_thread


def execute_token(
    token: str,
    ctx: RouterContext | None = None,
    *,
    ui_invoke: Callable[[Callable[[], None]], None] | None = None,
) -> None:
    """トークンを実行する（本番・テスト共通の唯一の入口）。"""
    exec_ctx = ctx or RouterContext()
    plan = plan_token(token)
    debug_log(
        "router.execute",
        token=token,
        route=plan.route.name,
        ui_thread=plan.run_on_ui_thread,
        target_hwnd=int(exec_ctx.target_hwnd or 0),
        restore_hwnd=int(exec_ctx.restore_hwnd or 0),
    )

    def run() -> None:
        _dispatch(plan, exec_ctx)

    if plan.run_on_ui_thread and ui_invoke is not None:
        ui_invoke(run)
    else:
        run()


def _dispatch(plan: TokenExecutionPlan, ctx: RouterContext) -> None:
    """計画に従いバックエンドへ委譲する。"""
    token = plan.token
    if plan.route == TokenRoute.WIN:
        _execute_win_token(token, ctx)
        return
    if plan.route == TokenRoute.TEXT:
        from src.domain.nav_parse import (
            format_now_token_value,
            is_bare_now_token,
            is_current_sheet_token,
            is_now_token,
            text_token_content,
        )
        from src.infra import win_keyboard
        from src.messages import CURRENT_SHEET_NOT_SELECTED

        if is_now_token(token):
            value = format_now_token_value(token)
            if is_bare_now_token(token):
                _paste_text(value)
            else:
                win_keyboard.type_text(value)
            return
        if is_current_sheet_token(token):
            name = ctx.current_sheet_name.strip()
            if not name:
                raise ValueError(CURRENT_SHEET_NOT_SELECTED)
            _paste_text(name)
            return
        win_keyboard.type_text(text_token_content(token))
        return
    if plan.route == TokenRoute.HOLD:
        from src.domain.nav_parse import (
            hold_token_action_keys,
            hold_token_hold_spec,
        )
        from src.infra.win_keyboard import press_hold_spec_plain

        press_hold_spec_plain(
            hold_token_hold_spec(token),
            hold_token_action_keys(token),
        )
        return
    if plan.route == TokenRoute.HOTKEY:
        from src.domain.nav_parse import hotkey_token_repeat, hotkey_token_spec
        from src.infra.win_keyboard import press_hotkey_spec_plain

        press_hotkey_spec_plain(
            hotkey_token_spec(token),
            repeat=hotkey_token_repeat(token),
        )
        return
    from src.infra import win_keyboard

    win_keyboard.press_token(token)


def _paste_text(value: str) -> None:
    """[Table:N] / [Data:…] と同じ既定送信（クリップボード貼り付け）。"""
    from src.infra import win_clipboard, win_keyboard

    win_clipboard.set_text(value)
    win_keyboard.hotkey_ctrl_v()


def _execute_win_token(token: str, ctx: RouterContext) -> None:
    """Win コマンドをコンテキスト付きで実行する。"""
    from src.infra.win_command import WinCommandContext, execute_plan, token_plan

    plan = token_plan(token)
    if plan is None:
        from src.infra.win_keyboard import KeyboardError

        raise KeyboardError("Win コマンドを解釈できません")
    execute_plan(
        plan,
        WinCommandContext(
            target_hwnd=ctx.target_hwnd,
            restore_hwnd=ctx.restore_hwnd,
        ),
    )
