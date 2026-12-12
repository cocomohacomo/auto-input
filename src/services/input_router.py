"""遷移トークン実行の単一ルーター。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from src.infra.debug_log import debug_log
from src.infra.log_privacy import loggable_token
from src.domain.key_chord import KeyChord
from src.domain.nav_parse.command import Command, CommandKind, to_command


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
    command: Command | None = None


@dataclass
class RouterContext:
    """実行時コンテキスト。"""

    target_hwnd: int | None = None
    restore_hwnd: int | None = None
    current_sheet_name: str = ""


def plan_token(token: str | Command) -> TokenExecutionPlan:
    """Commandを正規入力とし、文字列は公開互換adapterとして受け取る。"""
    command = token if isinstance(token, Command) else to_command(token)
    original = command.token
    from src.infra.win_command import WinCommandKind, requires_ui_thread, token_plan

    win_plan = token_plan(command)
    if win_plan is not None:
        if win_plan.kind == WinCommandKind.WIN_TAP:
            return TokenExecutionPlan(original, TokenRoute.KEY, command=command)
        return TokenExecutionPlan(
            original,
            TokenRoute.WIN,
            run_on_ui_thread=requires_ui_thread(win_plan),
            command=command,
        )
    if command.kind in (CommandKind.TEXT, CommandKind.NOW, CommandKind.CURRENT_SHEET):
        return TokenExecutionPlan(original, TokenRoute.TEXT, command=command)
    if command.kind is CommandKind.CHORD:
        return TokenExecutionPlan(original, TokenRoute.CHORD, command=command)
    return TokenExecutionPlan(original, TokenRoute.KEY, command=command)


def requires_ui_thread_for_token(token: str) -> bool:
    """UI スレッド実行が必要なトークンか。"""
    return plan_token(token).run_on_ui_thread


def execute_token(
    token: str | Command,
    ctx: RouterContext | None = None,
    *,
    command: Command | None = None,
    ui_invoke: Callable[[Callable[[], None]], None] | None = None,
) -> None:
    """トークンを実行する（本番・テスト共通の唯一の入口）。"""
    exec_ctx = ctx or RouterContext()
    plan = plan_token(token if command is None else command)
    debug_log(
        "router.execute",
        token=loggable_token(plan.token),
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
    """Commandに基づいて副作用のない分類結果を各backendへ委譲する。"""
    command = plan.command or to_command(plan.token)
    token = command.token
    if plan.route == TokenRoute.WIN:
        _execute_win_token(command, ctx)
        return
    if plan.route == TokenRoute.TEXT:
        from src.domain.nav_parse import SEND_MODE_TYPE, format_now_token_value
        from src.messages import CURRENT_SHEET_NOT_SELECTED

        from src.domain.nav_parse import value_fx
        from src.domain.value_fx import apply_text_filters

        fx = value_fx(token)
        if command.kind is CommandKind.NOW:
            value = format_now_token_value(command.text or token, fx=fx)
        elif command.kind is CommandKind.CURRENT_SHEET:
            value = ctx.current_sheet_name.strip()
            if not value:
                raise ValueError(CURRENT_SHEET_NOT_SELECTED)
            value = apply_text_filters(value, fx)
        else:
            value = apply_text_filters(command.text, fx)
        send_text(value, command.send_mode or SEND_MODE_TYPE, each=command.send_each)
        return
    if plan.route == TokenRoute.CHORD:
        from src.infra.win_keyboard import press_chord

        press_chord(KeyChord.of(command.chord_hold, command.chord_actions))
        return
    from src.infra import win_keyboard

    win_keyboard.press_token(command.key or token)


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


def _execute_win_token(token: str | Command, ctx: RouterContext) -> None:
    """Commandを正規入力とし、文字列呼び出しも互換維持する。"""
    from src.infra.win_command import WinCommandContext, execute_plan, token_plan

    command = token if isinstance(token, Command) else to_command(token)
    plan = token_plan(command)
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
