"""遷移トークン実行の単一ルーター。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from src.infra.debug_log import debug_log
from src.infra.log_privacy import loggable_token


class TokenRoute(Enum):
    """トークン実行経路。"""

    KEY = auto()
    TEXT = auto()
    CHORD = auto()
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
        is_chord_token,
        is_generated_text_token,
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
    if is_generated_text_token(token):
        return TokenExecutionPlan(token=token, route=TokenRoute.TEXT)
    if is_chord_token(token):
        return TokenExecutionPlan(token=token, route=TokenRoute.CHORD)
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
        token=loggable_token(token),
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
            SEND_MODE_TYPE,
            format_now_token_value,
            is_current_sheet_token,
            is_now_token,
            split_send_mode,
            text_token_content,
            value_send_each,
        )
        from src.messages import CURRENT_SHEET_NOT_SELECTED

        inner, mode = split_send_mode(token)
        each = value_send_each(token)
        if is_now_token(inner):
            value = format_now_token_value(inner)
        elif is_current_sheet_token(inner):
            value = ctx.current_sheet_name.strip()
            if not value:
                raise ValueError(CURRENT_SHEET_NOT_SELECTED)
        else:
            value = text_token_content(inner)
        send_text(value, mode or SEND_MODE_TYPE, each=each)
        return
    if plan.route == TokenRoute.CHORD:
        from src.domain.nav_parse import chord_of
        from src.infra.win_keyboard import press_chord

        press_chord(chord_of(token))
        return
    from src.infra import win_keyboard

    win_keyboard.press_token(token)


def send_text(
    value: str,
    mode: str,
    *,
    each: str | None = None,
    clipboard: Any = None,
    keyboard: Any = None,
) -> None:
    """値コマンドの文字列を送信モードどおりに送る（全値コマンド共通の出口）。

    - paste: クリップボードに入れて Ctrl+V。長文・改行・IME の影響を受けない
    - type : Unicode で 1 文字ずつ直接入力。クリップボードを使わない
    - key  : 実キーで 1 文字ずつ打鍵。キー入力を監視する欄（ワンタイムコード等）向け
    type / key は 1 文字ごとにキー打鍵間隔を空け、1 文字 1 欄の自動移動に追従させる。
    each（例: tab）を指定すると、文字と文字の間でそのキーを押す（欄が自動で移らない UI 向け）。

    clipboard / keyboard は送信に使うモジュール（既定は win_clipboard / win_keyboard）。
    """
    if clipboard is None:
        from src.infra import win_clipboard as clipboard
    if keyboard is None:
        from src.infra import win_keyboard as keyboard

    if mode == "paste":
        if each is not None:
            raise ValueError("each= は貼り付け（paste）には使えません")
        clipboard.set_text(value)
        keyboard.hotkey_ctrl_v()
        return
    if mode == "key":
        if each is None:
            keyboard.type_keys(value)
        else:
            keyboard.type_keys(value, between=each)
        return
    if each is None:
        keyboard.type_text(value)
    else:
        keyboard.type_text(value, between=each)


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


def execute_chord_keys(hold: list[str], action_keys: list[str]) -> None:
    """押下キーとアクション列を、通常のトークン実行経路で送る。"""
    from src.domain.key_chord import KeyChordError, chord_token
    from src.infra import win_keyboard

    try:
        token = chord_token(hold, action_keys)
    except KeyChordError as exc:
        raise win_keyboard.KeyboardError(str(exc)) from exc
    execute_token(token)
