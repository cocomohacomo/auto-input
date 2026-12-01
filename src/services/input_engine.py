"""入力シーケンス実行エンジン。"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

from src.domain.flow_control import (
    SOURCE_DATA_COLUMN,
    DEFAULT_MAX_SKIP_COUNT,
    SOURCE_IMAGE,
    FlowControl,
)
from src.domain.image_template import ImageTemplate
from src.domain.empty_data_policy import (
    ON_EMPTY_ERROR,
    ON_EMPTY_WARN,
    empty_data_error,
    empty_data_notice,
    empty_data_warn,
    normalize_on_empty_data,
)
from src.domain.models import ExecutionContext, InputStep, WindowTarget
from src.domain.nav_parse import format_nav_line, image_token_parts, is_action_token
from src.domain.nav_parse.actions import (
    ACTION_CLICK,
    ACTION_DRAG,
    ACTION_IME,
    ACTION_LOAD,
    ACTION_MOVE,
    ACTION_RUN,
    ACTION_SAVE,
    ACTION_SCROLL,
    ACTION_WAIT_IMAGE_GONE,
    ACTION_WAIT_WINDOW,
    ACTION_WINDOW,
)
from src.domain.scope import resolve_data_value
from src.domain.loop_control import (
    LoopFrame,
    find_token_loop_end,
    keep_loops_containing,
    loop_rows_forbidden_row_token_error,
    marker_kind,
    tokens_contain_loop_rows,
)
from src.domain.nav_parse import (
    current_row_token_action,
    current_row_token_amount,
    is_current_row_token,
    delay_token_ms,
    is_clipboard_update_hotkey,
    is_data_token,
    is_delay_token,
    is_image_token,
    is_loop_count_token,
    is_loop_end_token,
    is_loop_rows_token,
    is_loop_start_token,
    is_skip_token,
    is_stop_token,
    is_wait_image_token,
    key_token_base,
    key_token_repeat,
    loop_token_count,
    skip_token_flow,
)
from src.infra import win_clipboard, win_keyboard, win_window
from src.infra.image_click import (
    ImageClickBlocked,
    ImageMatchInterrupted,
    press_image_token,
    wait_image_token,
)
from src.infra.image_match.win32_capture import virtual_screen_rect
from src.infra.image_match.result import ImageMatchError
from src.infra.win_clipboard import ClipboardError
from src.infra.win_keyboard import FailSafeError, KeyboardError
from src.infra.win_window import WindowError
from src.messages import (
    CLIPBOARD_UNCHANGED,
    CURRENT_ROW_NO_DATA,
    CURRENT_ROW_SET_OUT_OF_RANGE,
    FAILSAFE_STOPPED,
    IMAGE_MISS_SKIPPED,
    INPUT_ABORTED,
    MODIFIER_RELEASE_FAILED,
    NO_FOREGROUND_WINDOW,
    TARGET_IS_SELF,
    USER_INPUT_STOPPED,
    target_switched_message,
    current_row_end_message,
    ended_by_stop_message,
)
from src.infra.debug_log import debug_log
from src.services.data_values import resolve_data_token_value
from src.services.flow_decision import (
    FlowAction,
    FlowDecision,
    decide_flow_control,
    decide_skip,
)
from src.infra.hardware_keyboard import configure_step_delay_ms, step_delay_reset
from src.infra.ui_invoke import (
    DEFAULT_UI_INVOKE_TIMEOUT_SEC,
    invoke_sync,
)

CLIPBOARD_SYNC_POLL_MS = 40
CLIPBOARD_SYNC_TIMEOUT_MS = 400
UI_INVOKE_TIMEOUT_SEC = DEFAULT_UI_INVOKE_TIMEOUT_SEC


def _exception_text(exc: BaseException) -> str:
    """例外を、空にならない表示文にする。"""
    detail = str(exc).strip()
    if detail:
        return detail
    return type(exc).__name__


# 前面ウィンドウが一時的に無い（ウィンドウの切り替え途中など）ときに待つ上限。
FOREGROUND_SETTLE_TIMEOUT_MS = 1000
FOREGROUND_POLL_MS = 50


class SafetyStop(Exception):
    """誤入力を防ぐための停止（中断として扱う）。"""


def _log_fault(
    event: str,
    exc: BaseException,
    *,
    level: str = "error",
) -> None:
    """通知に失敗しても実行側が落ちないよう、ログだけ残す。"""
    from src.infra.app_log import write

    write(
        level,
        event,
        error_type=type(exc).__name__,
        error=_exception_text(exc),
    )


@dataclass
class _TokenGap:
    """1 フロー内の、操作と操作の間の待機（全トークン共通の規則）。

    - 操作の後には既定の間隔（フロー間隔 command_interval_ms）を置く
    - [N] は次の操作までの間隔を N ms に置き換える（続けて書いた [N] は足し合わせる）
    - 先頭の操作の前には置かない（[N] で始まる行は N ms 待ってから始める）
    - 最後が [N] で終わる行は、その N ms を待ってからフローを終える
    - [Loop] / [EndLoop] / [LoopRows] は操作ではないので、間隔に影響しない
    """

    default_ms: int
    pending_ms: int = 0
    from_delay: bool = False

    def add_delay(self, ms: int) -> None:
        if self.from_delay:
            self.pending_ms += max(0, ms)
        else:
            self.pending_ms = max(0, ms)
        self.from_delay = True

    def before_action(self, sleep_ms: Callable[[int], None]) -> None:
        if self.pending_ms > 0:
            sleep_ms(self.pending_ms)
        self.pending_ms = 0
        self.from_delay = False

    def after_action(self) -> None:
        self.pending_ms = self.default_ms
        self.from_delay = False

    def flush_trailing_delay(self, sleep_ms: Callable[[int], None]) -> None:
        if self.from_delay and self.pending_ms > 0:
            sleep_ms(self.pending_ms)
        self.pending_ms = 0
        self.from_delay = False


DEFAULT_WAIT_WINDOW_MS = 10_000


def _clear_start_search_session() -> None:
    try:
        from src.infra.win_key import clear_win_search_session

        clear_win_search_session()
    except Exception as exc:  # noqa: BLE001 - 後始末の失敗で実行を止めない
        debug_log("engine.clear_start_search_failed", error=repr(exc))
DRY_RUN_SUMMARY_LINES = 12
# 送らずに試すとき、回数を書かない [Loop] を何周で打ち切るか。
DRY_RUN_UNLIMITED_LAPS = 3


def dry_run_summary(lines: list[str]) -> str:
    """送らずに試した結果のまとめ（先頭の数行と件数）。"""
    head = "\n".join(f"・{line}" for line in lines[:DRY_RUN_SUMMARY_LINES])
    more = f"\n…ほか {len(lines) - DRY_RUN_SUMMARY_LINES} 件" if len(lines) > DRY_RUN_SUMMARY_LINES else ""
    return f"送らずに試しました（{len(lines)} 操作。入力・クリックはしていません）\n{head}{more}"


class InputEngine:
    """カレント行を Win32 API で順次入力する。"""

    def __init__(
        self,
        on_complete: Callable[[str | None], None] | None = None,
        on_ended: Callable[[str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_stopped: Callable[[str | None], None] | None = None,
        on_progress: Callable[[int], None] | None = None,
        on_sent_data: Callable[[int, str], None] | None = None,
        on_notice: Callable[[str], None] | None = None,
        on_warning: Callable[[str], None] | None = None,
        on_current_row: Callable[[int], None] | None = None,
    ) -> None:
        self._on_complete = on_complete
        # 終了（シナリオの指示で途中で終えた）。未指定なら on_complete(理由) へ渡す。
        self._on_ended = on_ended
        self._on_error = on_error
        self._on_stopped = on_stopped
        self._on_progress = on_progress
        self._on_sent_data = on_sent_data
        self._on_notice = on_notice
        self._on_warning = on_warning
        self._on_current_row = on_current_row
        self._thread: threading.Thread | None = None
        self._start_lock = threading.Lock()
        self._stop = threading.Event()
        self._ui_thread_invoke: Callable[[Callable[[], None]], None] | None = None
        self._release_vks: list[int] = []
        # 入力先 = いま前面にあるウィンドウ。実行中に切り替わったら追従する。
        self._current_hwnd = 0
        self._stop_on_user_input = False
        self._user_key_baseline = 0
        # 一時停止（A1）・ステップ実行（C2）。セットされている間は次の操作の前で待つ。
        self._pause = threading.Event()
        self._resume_release_vks: list[int] = []
        self._dry_run = False
        self._dry_log: list[str] = []
        # [Save:名前] で保存した値（1 回の実行の間だけ）。
        self._variables: dict[str, str] = {}
        self._context: ExecutionContext | None = None
        self.last_dry_run_summary = ""

    def set_ui_thread_invoke(
        self,
        invoke: Callable[[Callable[[], None]], None] | None,
    ) -> None:
        """システムホットキー送信を UI スレッドへ委譲する。"""
        self._ui_thread_invoke = invoke

    def _invoke_ui(self, fn: Callable[[], None]) -> None:
        """UI スレッドで fn を同期的に実行する。"""
        if self._ui_thread_invoke is None:
            fn()
            return
        invoke_sync(
            self._ui_thread_invoke,
            fn,
            timeout_sec=UI_INVOKE_TIMEOUT_SEC,
        )

    @property
    def is_running(self) -> bool:
        """ワーカー実行中か。"""
        return self._thread is not None and self._thread.is_alive()

    def start(
        self,
        steps: list[InputStep],
        target: WindowTarget,
        command_interval_ms: int,
        context: ExecutionContext | None = None,
        release_vks: list[int] | None = None,
        *,
        max_skip_count: int | None = DEFAULT_MAX_SKIP_COUNT,
    ) -> bool:
        """入力処理を開始する。既に実行中なら False。"""
        with self._start_lock:
            if self.is_running:
                return False
            self._stop.clear()
            self._release_vks = list(release_vks or [])
            debug_log(
                "engine.start",
                steps=len(steps),
                target_hwnd=getattr(target, "hwnd", None),
                interval_ms=command_interval_ms,
                max_skip_count=max_skip_count,
                thread=threading.current_thread().name,
            )
            thread = threading.Thread(
                target=self._run,
                args=(
                    steps,
                    target,
                    command_interval_ms,
                    context,
                    max_skip_count,
                ),
                daemon=True,
            )
            self._thread = thread
            try:
                thread.start()
            except Exception:
                self._thread = None
                raise
        return True

    def stop(self) -> None:
        """入力処理の中止を要求する。"""
        self._stop.set()
        self._pause.clear()

    @property
    def is_paused(self) -> bool:
        return self._pause.is_set() and self.is_running

    def toggle_pause(self, *, release_vks: list[int] | None = None) -> bool:
        """一時停止 ⇔ 再開。一時停止になったら True。

        release_vks: 再開に使ったキー（一時停止キー）。再開前にこれらが離されるのを待つ。
        """
        if self._pause.is_set():
            self._resume_release_vks = list(release_vks or [])
            self._pause.clear()
            return False
        if not self.is_running:
            return False
        self._pause.set()
        return True

    def _wait_if_paused(self) -> None:
        """一時停止中は、再開か停止まで待つ（その間も FAILSAFE と停止要求は見る）。

        実行スレッドでだけ待つ（画像検索の別スレッドで待つと検索がタイムアウトする）。
        再開するときは、再開キーが離されるのを待ち、人の操作の検知の基準を今に合わせ、
        入力先を前面へ戻す（メニューから再開すると Auto-Input が前面になっているため）。
        """
        if not self._pause.is_set() or threading.current_thread() is not self._thread:
            return
        while self._pause.is_set():
            if self._stop.is_set():
                raise ImageMatchInterrupted()
            win_keyboard.check_failsafe()
            time.sleep(0.05)
        if self._stop.is_set():
            raise ImageMatchInterrupted()
        if self._dry_run:
            return
        win_keyboard.wait_for_physical_release(self._resume_release_vks or None)
        from src.infra.physical_keys import user_key_down_count

        self._user_key_baseline = user_key_down_count()
        hwnd = self._current_hwnd
        if hwnd and not win_window.is_foreground(hwnd):
            try:
                win_window.activate(hwnd)
            except WindowError as exc:
                _log_fault("engine.resume_activate", exc, level="warning")

    def join(self, timeout: float | None = None) -> None:
        """ワーカーの終了を待つ。呼び出し元がワーカーなら待たない。"""
        thread = self._thread
        if thread is None or not thread.is_alive():
            return
        if thread is threading.current_thread():
            return
        thread.join(timeout)

    def _sleep_ms(self, ms: int) -> None:
        if ms <= 0 or self._dry_run:
            return
        remaining = ms / 1000.0
        while remaining > 0:
            if self._stop.is_set():
                raise ImageMatchInterrupted()
            win_keyboard.check_failsafe()
            step = min(0.05, remaining)
            time.sleep(step)
            remaining -= step

    def _abort_check(self) -> None:
        """FAILSAFE・停止要求・利用者の操作を確認する。

        入力先ウィンドウの切り替え・終了はシナリオの想定内として止めない
        （_follow_foreground で追従する）。
        """
        win_keyboard.check_failsafe()
        if self._stop.is_set():
            raise ImageMatchInterrupted()
        self._wait_if_paused()
        if self._stop_on_user_input and self._user_input_detected():
            raise SafetyStop(USER_INPUT_STOPPED)

    def _user_input_detected(self) -> bool:
        """実行開始後に、人がキーを押したかマウスのボタンを押しているか。

        Auto-Input が SendInput で送ったキーは数えない（注入フラグで区別）。
        """
        from src.infra.physical_keys import user_key_down_count

        if user_key_down_count() != self._user_key_baseline:
            return True
        return bool(win_keyboard.mouse_button_down())

    def _follow_foreground(self) -> int:
        """各操作の直前に、入力先を「いまの前面ウィンドウ」に合わせる。

        - 切り替わっていればそれを新しい入力先にする（ステータスに通知）
        - 前面が一時的に無いときは少し待つ（切り替え途中のことが多い）
        - 前面が Auto-Input 自身なら停止する（シナリオ自体を書き換えてしまうため）
        """
        hwnd = win_window.get_foreground_hwnd()
        waited = 0
        while not hwnd and waited < FOREGROUND_SETTLE_TIMEOUT_MS:
            self._sleep_ms(FOREGROUND_POLL_MS)
            waited += FOREGROUND_POLL_MS
            hwnd = win_window.get_foreground_hwnd()
        if not hwnd:
            raise SafetyStop(NO_FOREGROUND_WINDOW)
        if win_window.is_own_process_window(hwnd):
            raise SafetyStop(TARGET_IS_SELF)
        if hwnd != self._current_hwnd:
            previous = self._current_hwnd
            self._current_hwnd = hwnd
            from src.infra.win_window_snap import set_snap_target_hwnd

            set_snap_target_hwnd(hwnd)
            debug_log("engine.target_switched", previous=previous, hwnd=hwnd)
            if previous:
                self._notice(target_switched_message(win_window.window_title(hwnd)))
        return hwnd

    def _notify_sent_data(self, flow_order: int, text: str) -> None:
        if self._on_sent_data is None:
            return
        try:
            self._on_sent_data(flow_order, text)
        except Exception as exc:
            _log_fault(
                "engine.sent_data_callback_failed",
                exc,
                level="warning",
            )

    def _count_loop_again(self, frame: LoopFrame) -> bool:
        """回数ループの [EndLoop] で、もう 1 周するか。

        回数を書かない [Loop]（remaining が負）は止めるまで回る。周ごとに停止キーなどを確かめ、
        送らずに試すときは DRY_RUN_UNLIMITED_LAPS 周で打ち切る（試行は待たないので、すぐ終わらせる）。
        """
        frame.laps += 1
        if frame.remaining < 0:
            if self._dry_run and frame.laps >= DRY_RUN_UNLIMITED_LAPS:
                self._notice(
                    f"[Loop]（上限なし）は、送らずに試すときは {DRY_RUN_UNLIMITED_LAPS} 周で打ち切ります",
                )
                return False
            self._abort_check()
            return True
        frame.remaining -= 1
        return frame.remaining > 0

    def _notice(self, message: str) -> None:
        debug_log("engine.notice", message=message)
        if self._on_notice is None:
            return
        try:
            self._on_notice(message)
        except Exception as exc:
            _log_fault(
                "engine.notice_callback_failed",
                exc,
                level="warning",
            )

    def _warn(self, message: str) -> None:
        """実行継続のまま、完了後確認用の警告を残す。"""
        debug_log("engine.warning", message=message)
        if self._on_warning is None:
            self._notice(message)
            return
        try:
            self._on_warning(message)
        except Exception as exc:
            _log_fault(
                "engine.warning_callback_failed",
                exc,
                level="warning",
            )

    def _resolve_flow_action(
        self,
        control: FlowControl | None,
        *,
        actual: str = "",
        image_template_id: str | None = None,
        steps: list[InputStep],
        pc: int,
    ) -> tuple[FlowAction, int | None, str | None]:
        """フロー制御を評価し (action, skip_index, message) を返す。"""
        return self._apply_decision(
            decide_flow_control(
                control,
                actual=actual,
                image_template_id=image_template_id,
                steps=steps,
                pc=pc,
            ),
        )

    def _apply_decision(
        self,
        decision: FlowDecision,
    ) -> tuple[FlowAction, int | None, str | None]:
        if decision.notice:
            self._notice(decision.notice)
        return decision.as_tuple()

    def _evaluate_flow_control(
        self,
        control: FlowControl | None,
        *,
        clipboard_updated: bool,
        image_template_id: str | None,
        steps: list[InputStep],
        pc: int,
        clipboard_text: str | None = None,
    ) -> tuple[FlowAction, int | None, str | None]:
        if control is None or not control.enabled:
            return "continue", None, None
        item = control.normalized()
        if item.source == SOURCE_DATA_COLUMN:
            # データ列の条件はフローの最初に 1 回だけ見る（_check_data_column_control）。
            return "continue", None, None
        if item.source == SOURCE_IMAGE:
            if image_template_id is None:
                return "continue", None, None
            return self._resolve_flow_action(
                control,
                image_template_id=image_template_id,
                steps=steps,
                pc=pc,
            )
        if not clipboard_updated:
            return "continue", None, None
        actual = (
            clipboard_text
            if clipboard_text is not None
            else win_clipboard.get_text()
        )
        return self._resolve_flow_action(
            control,
            actual=actual,
            steps=steps,
            pc=pc,
        )

    def _check_flow_control_after_clipboard(
        self,
        control: FlowControl | None,
        *,
        steps: list[InputStep],
        pc: int,
        flow_order: int,
        previous: str,
        timeout_ms: int = CLIPBOARD_SYNC_TIMEOUT_MS,
        expected: str | None = None,
        previous_sequence: int | None = None,
    ) -> tuple[FlowAction, int | None, str | None]:
        """クリップボードが変わるまで待ってからフロー制御を行う。"""
        before_seq = (
            previous_sequence
            if previous_sequence is not None
            else win_clipboard.get_sequence_number()
        )
        actual = self._wait_clipboard_text(
            previous,
            timeout_ms=timeout_ms,
            expected=expected,
            previous_sequence=before_seq,
        )
        after_seq = win_clipboard.get_sequence_number()
        updated = (
            actual != previous
            or after_seq != before_seq
            or (expected is not None and actual == expected)
        )
        if not updated:
            self._notice(CLIPBOARD_UNCHANGED)
            self._notify_sent_data(flow_order, actual)
            return self._evaluate_flow_control(
                control,
                clipboard_updated=False,
                image_template_id=None,
                steps=steps,
                pc=pc,
                clipboard_text=actual,
            )
        self._notify_sent_data(flow_order, actual)
        return self._evaluate_flow_control(
            control,
            clipboard_updated=True,
            image_template_id=None,
            steps=steps,
            pc=pc,
            clipboard_text=actual,
        )

    def _wait_clipboard_text(
        self,
        previous: str,
        *,
        timeout_ms: int = CLIPBOARD_SYNC_TIMEOUT_MS,
        expected: str | None = None,
        previous_sequence: int | None = None,
    ) -> str:
        """コピー結果が previous と違うか、expected と一致するまで待つ。

        シーケンス番号が増えていれば同値の再コピーも更新とみなす。
        """
        deadline = time.monotonic() + (max(0, timeout_ms) / 1000.0)
        actual = previous
        while True:
            self._abort_check()
            actual = win_clipboard.get_text()
            sequence = win_clipboard.get_sequence_number()
            sequence_changed = (
                previous_sequence is not None
                and sequence != previous_sequence
            )
            if expected is not None and actual == expected:
                return actual
            if actual != previous or sequence_changed:
                return actual
            if time.monotonic() >= deadline:
                return actual
            self._sleep_ms(CLIPBOARD_SYNC_POLL_MS)

    def _target_hwnd(self, target: WindowTarget) -> int:
        """いまの入力先。実行前（直接呼び出し）なら開始時のウィンドウ。"""
        return self._current_hwnd or target.hwnd

    def _match_rect(
        self,
        target: WindowTarget,
        context: ExecutionContext,
    ) -> tuple[int, int, int, int]:
        if context.image_match_full_desktop:
            return virtual_screen_rect()
        if self._current_hwnd and self._current_hwnd != target.hwnd:
            return win_window.get_window_rect(self._current_hwnd)
        return target.rect

    # --- 操作コマンド（v2.7: IME・ウィンドウ・起動・マウス・値の保存） ---

    def _run_command_action(
        self,
        token: str,
        *,
        target: WindowTarget,
        context: ExecutionContext,
    ) -> None:
        from src.domain.nav_parse import action_parts
        from src.infra import win_actions

        name, args = action_parts(token)
        if self._dry_run:
            line = format_nav_line([token])
            if name == ACTION_SAVE:
                self._variables[args[0]] = "（試行中は保存しません）"
            self._dry_log.append(line)
            return
        hwnd = self._target_hwnd(target)
        try:
            if name == ACTION_IME:
                if not win_actions.set_ime_open(hwnd, args[0] == "on"):
                    self._notice("日本語入力を切り替えられませんでした（入力先が IME に対応していない可能性）")
            elif name == ACTION_WAIT_IMAGE_GONE:
                self._wait_image_gone(args, target=target, context=context)
            elif name == ACTION_WAIT_WINDOW:
                title = args[0]
                timeout = int(args[1]) if len(args) > 1 else DEFAULT_WAIT_WINDOW_MS
                found = win_actions.wait_until(
                    lambda: win_actions.foreground_title_contains(title),
                    timeout_ms=timeout,
                    abort_check=self._abort_check,
                )
                if not found:
                    raise ValueError(f"「{title}」を含むウィンドウが {timeout / 1000:g} 秒以内に前面に来ませんでした")
                self._follow_foreground()
            elif name == ACTION_WINDOW:
                self._current_hwnd = win_actions.activate_window(args[0])
            elif name == ACTION_RUN:
                win_actions.run_program(args[0], args[1] if len(args) > 1 else "")
            elif name in (ACTION_CLICK, ACTION_MOVE):
                x, y = win_actions.window_point(hwnd, int(args[0]), int(args[1]))
                if name == ACTION_MOVE:
                    win_actions.move_to(x, y)
                else:
                    win_actions.click(x, y, args[2] if len(args) > 2 else "left")
            elif name == ACTION_DRAG:
                x1, y1 = win_actions.window_point(hwnd, int(args[0]), int(args[1]))
                x2, y2 = win_actions.window_point(hwnd, int(args[2]), int(args[3]))
                win_actions.drag(x1, y1, x2, y2)
            elif name == ACTION_SCROLL:
                win_actions.scroll(int(args[0]))
            elif name == ACTION_SAVE:
                self._variables[args[0]] = win_clipboard.get_text()
            elif name == ACTION_LOAD:
                if args[0] not in self._variables:
                    raise ValueError(f"[Load:{args[0]}] の前に [Save:{args[0]}] がありません")
                from src.services.input_router import send_text

                send_text(self._variables[args[0]], "paste", clipboard=win_clipboard, keyboard=win_keyboard)
        except win_actions.ActionError as exc:
            raise ValueError(str(exc)) from exc

    def _wait_image_gone(
        self,
        args: list[str],
        *,
        target: WindowTarget,
        context: ExecutionContext,
    ) -> None:
        """画像が見えなくなるまで待つ（読込中の表示が消えるのを待つ用途）。"""
        from src.domain.nav_parse import parse_nav_line
        from src.infra import win_actions
        from src.infra.image_click import locate_image_token

        template_id = args[0]
        if template_id not in context.image_templates:
            raise ValueError(f"未登録の画像 ID: {template_id}")
        timeout = int(args[1]) if len(args) > 1 else max(context.image_timeout_ms, DEFAULT_WAIT_WINDOW_MS)
        probe = parse_nav_line(f"[WaitImage:{template_id},0]")[0]
        full_desktop = context.image_match_full_desktop

        def gone() -> bool:
            try:
                locate_image_token(
                    probe,
                    templates=context.image_templates,
                    window_rect=self._match_rect(target, context),
                    default_timeout_ms=0,
                    abort_check=self._abort_check,
                    target_hwnd=None if full_desktop else self._target_hwnd(target),
                    full_desktop=full_desktop,
                )
            except ImageMatchError:
                return True
            return False

        if not win_actions.wait_until(gone, timeout_ms=timeout, abort_check=self._abort_check):
            raise ValueError(f"画像 {template_id} が {timeout / 1000:g} 秒以内に消えませんでした")

    def _check_data_column_control(
        self,
        step: InputStep,
        context: ExecutionContext,
        steps: list[InputStep],
        pc: int,
    ) -> tuple[FlowAction, int | None, str | None]:
        """フロー制御「データ列の値」をフローの最初に評価する（B4）。"""
        control = step.flow_control
        if control is None or not control.enabled:
            return "continue", None, None
        item = control.normalized()
        if item.source != SOURCE_DATA_COLUMN or context.excel is None:
            return "continue", None, None
        excel = context.excel
        value = ""
        if 0 <= context.current_row_index < len(excel.rows):
            value = resolve_data_value(excel, context.current_row_index, item.data_column) or ""
        probe = FlowControl(
            enabled=True,
            source="clipboard",
            operator=item.operator,
            value=item.value,
            on_match=item.on_match,
            target_flow=item.target_flow,
            case_insensitive=item.case_insensitive,
        )
        return self._apply_decision(decide_flow_control(probe, actual=str(value), steps=steps, pc=pc))

    def _save_error_screenshot(self, message: str) -> str:
        """エラー時の画面を保存し、保存先を説明に添える（C4）。"""
        context = self._context
        if context is None or not context.error_screenshot_dir or self._dry_run:
            return message
        from datetime import datetime
        from pathlib import Path

        from src.infra import win_actions

        stem = datetime.now().strftime("error_%Y%m%d_%H%M%S")
        path = win_actions.save_screenshot(Path(context.error_screenshot_dir), stem)
        return f"{message}\n（エラー時の画面: {path}）" if path else message

    def _run_image_token(
        self,
        token: str,
        *,
        target: WindowTarget,
        context: ExecutionContext,
    ) -> str | None:
        from src.domain.nav_parse import image_token_parts

        templates: dict[str, ImageTemplate] = context.image_templates
        match_rect = self._match_rect(target, context)
        full_desktop = context.image_match_full_desktop
        target_hwnd = None if full_desktop else self._target_hwnd(target)
        if is_wait_image_token(token):
            template_id = wait_image_token(
                token,
                templates=templates,
                window_rect=match_rect,
                default_timeout_ms=context.image_timeout_ms,
                abort_check=self._abort_check,
                target_hwnd=target_hwnd,
                full_desktop=full_desktop,
            )
        else:
            template_id = press_image_token(
                token,
                templates=templates,
                window_rect=match_rect,
                default_timeout_ms=context.image_timeout_ms,
                abort_check=self._abort_check,
                target_hwnd=target_hwnd,
                full_desktop=full_desktop,
            )
        if template_id is None:
            template_id_hint = image_token_parts(token)[0]
            self._notice(f"{IMAGE_MISS_SKIPPED}: {template_id_hint}")
            return None
        return template_id

    def _press_token(
        self,
        token: str,
        *,
        target: WindowTarget,
        context: ExecutionContext,
    ) -> str | None:
        """トークンを実行する。画像マッチ時は template_id を返す。"""
        debug_log(
            "engine.press_token",
            token=token,
            target_hwnd=getattr(target, "hwnd", None),
            thread=threading.current_thread().name,
        )
        if self._dry_run:
            self._dry_log.append(format_nav_line([token]))
            if is_image_token(token) or is_wait_image_token(token):
                return image_token_parts(token)[0]
            return None
        if is_image_token(token) or is_wait_image_token(token):
            return self._run_image_token(token, target=target, context=context)
        from src.services.input_router import RouterContext, execute_token

        hwnd = self._target_hwnd(target)
        execute_token(
            token,
            RouterContext(
                target_hwnd=hwnd,
                restore_hwnd=hwnd,
                current_sheet_name=context.current_sheet_name,
            ),
            ui_invoke=self._invoke_ui,
        )
        return None

    def _transmit_data_value(self, token: str, value: str) -> None:
        """解決済みの値を入力先へ送る。"""
        from src.domain.nav_parse import value_send_each, value_send_mode
        from src.services.input_router import send_text

        if self._dry_run:
            self._dry_log.append(f"{format_nav_line([token])} → {value}")
            return
        send_text(
            value,
            value_send_mode(token) or "paste",
            each=value_send_each(token),
            clipboard=win_clipboard,
            keyboard=win_keyboard,
        )

    def _maybe_clear_clipboard(self, context: ExecutionContext) -> None:
        """設定に応じてクリップボードを初期化する。"""
        if context.clear_clipboard_per_flow:
            win_clipboard.clear()

    def _notify_current_row(self, row_index: int) -> None:
        """カレント行変更を UI へ伝える。

        送らずに試すときは伝えない（試行のためにエンジンの中だけで行を進め、
        画面のカレント行は動かさない）。
        """
        if self._on_current_row is None or self._dry_run:
            return
        try:
            self._on_current_row(row_index)
        except Exception as exc:
            debug_log(
                "engine.current_row_callback_failed",
                error=repr(exc),
            )

    def _try_advance_row(self, context: ExecutionContext) -> bool:
        """LoopRows 用に次の行へ進む。最終行の次は False。"""
        if context.excel is None or not context.excel.rows:
            return False
        next_index = context.current_row_index + 1
        if next_index >= len(context.excel.rows):
            return False
        context.current_row_index = next_index
        self._notify_current_row(next_index)
        return True

    def _apply_current_row_token(
        self,
        token: str,
        context: ExecutionContext,
    ) -> bool:
        """カレント行を Up / Down / Set する。

        Up / Down でデータの端を越えるときは行を動かさず False を返す
        （呼び出し側が実行を終える）。端で止めて同じ行を何度も送らないため。
        Set の範囲外とデータ行なしは設定の誤りとして ValueError。
        """
        if context.excel is None or not context.excel.rows:
            raise ValueError(CURRENT_ROW_NO_DATA)
        row_count = len(context.excel.rows)
        amount = current_row_token_amount(token)
        action = current_row_token_action(token)
        current = context.current_row_index
        if action == "up":
            next_index = current - amount
            if next_index < 0:
                return False
        elif action == "down":
            next_index = current + amount
            if next_index >= row_count:
                return False
        else:
            target = amount - 1
            if target < 0 or target >= row_count:
                raise ValueError(CURRENT_ROW_SET_OUT_OF_RANGE)
            next_index = target
        if next_index == current:
            return True
        context.current_row_index = next_index
        self._notify_current_row(next_index)
        return True

    def _find_loop_end(self, tokens: list[str], start: int) -> int | None:
        """対応する [EndLoop] の位置を返す。"""
        return find_token_loop_end(tokens, start)

    def _find_repeat_end(self, tokens: list[str], start: int) -> int | None:
        """互換エイリアス。"""
        return self._find_loop_end(tokens, start)

    @staticmethod
    def _innermost_rows_frame(frames: list[LoopFrame]) -> int | None:
        """行ループ枠のインデックス。無ければ None。"""
        for index in range(len(frames) - 1, -1, -1):
            if frames[index].is_rows:
                return index
        return None

    def _handle_token_block_control(
        self,
        action: FlowAction,
        skip_index: int | None,
        message: str | None,
        *,
        frames: list[LoopFrame],
        context: ExecutionContext,
        steps: list[InputStep],
        pc: int,
    ) -> tuple[FlowAction, int | None, str | None, int | None]:
        """トークンブロック内の next_row / 行端を LoopRows に合わせて処理する。

        戻り値の第 4 要素は、continue に変換したときの次の index。
        変換しなければ None で、呼び出し側は action をそのまま返す。
        """
        if action == "next_row":
            rows_at = self._innermost_rows_frame(frames)
            if rows_at is None:
                return action, skip_index, message, None
            del frames[rows_at + 1 :]
            frame = frames[rows_at]
            notice = message
            while True:
                if not self._try_advance_row(context):
                    end_idx = frame.end
                    frames.pop()
                    return "continue", None, notice, end_idx + 1
                nxt, nxt_skip, nxt_msg = self._check_data_column_control(
                    steps[pc],
                    context,
                    steps,
                    pc,
                )
                if nxt == "continue":
                    return "continue", None, notice, frame.body_start
                if nxt == "next_row":
                    if nxt_msg:
                        self._notice(nxt_msg)
                    continue
                if nxt == "row_edge":
                    end_idx = frame.end
                    frames.pop()
                    return "continue", None, None, end_idx + 1
                frames.pop()
                return nxt, nxt_skip, nxt_msg, None
        if action == "row_edge":
            rows_at = self._innermost_rows_frame(frames)
            if rows_at is None:
                # このフローの中に行ループが無い。フローをまたぐ行ループを抜けるか、
                # ループの外なら終了かは呼び出し元（_run）が決める。
                return action, skip_index, message, None
            end_idx = frames[rows_at].end
            del frames[rows_at:]
            return "continue", None, None, end_idx + 1
        return action, skip_index, message, None

    def _execute_token_block(
        self,
        tokens: list[str],
        start: int,
        end: int,
        default_interval_ms: int,
        *,
        target: WindowTarget,
        context: ExecutionContext,
        steps: list[InputStep],
        pc: int,
        control: FlowControl | None,
    ) -> tuple[FlowAction, int | None, str | None]:
        """tokens[start:end] を順次実行する。

        待機は「操作と操作の間」に 1 か所で決める（_TokenGap）。
        [Loop] / [EndLoop] / [LoopRows] は操作ではなく範囲の印なので、
        繰り返しの境目や直後にも通常どおりの間隔が入る。
        """
        gap = _TokenGap(default_ms=max(0, default_interval_ms))
        frames: list[LoopFrame] = []
        index = start
        while True:
            if frames and index == frames[-1].end:
                frame = frames[-1]
                if frame.is_rows:
                    if self._try_advance_row(context):
                        index = frame.body_start
                        action, skip_index, message = (
                            self._check_data_column_control(
                                steps[pc],
                                context,
                                steps,
                                pc,
                            )
                        )
                        if action != "continue":
                            action, skip_index, message, resume = (
                                self._handle_token_block_control(
                                    action,
                                    skip_index,
                                    message,
                                    frames=frames,
                                    context=context,
                                    steps=steps,
                                    pc=pc,
                                )
                            )
                            if resume is not None:
                                if message:
                                    self._notice(message)
                                index = resume
                                continue
                            return action, skip_index, message
                    else:
                        frames.pop()
                        index = frame.end + 1
                    continue
                if self._count_loop_again(frame):
                    index = frame.body_start
                else:
                    frames.pop()
                    index = frame.end + 1
                continue
            if index >= end:
                break
            token = tokens[index]
            if is_delay_token(token):
                gap.add_delay(delay_token_ms(token))
                index += 1
                continue
            if is_loop_rows_token(token):
                end_loop = self._find_loop_end(tokens, index)
                if end_loop is None or end_loop >= end:
                    raise ValueError(
                        "[LoopRows] に対応する [EndLoop] がありません",
                    )
                frames.append(
                    LoopFrame("rows", index + 1, end_loop),
                )
                index += 1
                action, skip_index, message = self._check_data_column_control(
                    steps[pc],
                    context,
                    steps,
                    pc,
                )
                if action != "continue":
                    action, skip_index, message, resume = (
                        self._handle_token_block_control(
                            action,
                            skip_index,
                            message,
                            frames=frames,
                            context=context,
                            steps=steps,
                            pc=pc,
                        )
                    )
                    if resume is not None:
                        if message:
                            self._notice(message)
                        index = resume
                        continue
                    return action, skip_index, message
                continue
            if is_loop_count_token(token):
                count = loop_token_count(token)
                end_loop = self._find_loop_end(tokens, index)
                if end_loop is None or end_loop >= end:
                    raise ValueError(
                        "[Loop] に対応する [EndLoop] がありません",
                    )
                if count == 0:
                    index = end_loop + 1
                else:
                    frames.append(
                        LoopFrame("count", index + 1, end_loop, count),
                    )
                    index += 1
                continue
            if is_loop_end_token(token):
                raise ValueError(
                    "[EndLoop] に対応する [Loop] / [LoopRows] がありません",
                )
            if is_current_row_token(token) and self._innermost_rows_frame(frames) is not None:
                forbidden = loop_rows_forbidden_row_token_error(token)
                if forbidden:
                    raise ValueError(forbidden)
            gap.before_action(self._sleep_ms)
            self._abort_check()
            if self._current_hwnd:
                self._follow_foreground()
            action, skip_index, message = self._run_action(
                token,
                gap.default_ms,
                target=target,
                context=context,
                steps=steps,
                pc=pc,
                control=control,
            )
            if action != "continue":
                action, skip_index, message, resume = (
                    self._handle_token_block_control(
                        action,
                        skip_index,
                        message,
                        frames=frames,
                        context=context,
                        steps=steps,
                        pc=pc,
                    )
                )
                if resume is not None:
                    if message:
                        self._notice(message)
                    index = resume
                    continue
                return action, skip_index, message
            gap.after_action()
            index += 1
        gap.flush_trailing_delay(self._sleep_ms)
        return "continue", None, None

    def _run_action(
        self,
        token: str,
        default_ms: int,
        *,
        target: WindowTarget,
        context: ExecutionContext,
        steps: list[InputStep],
        pc: int,
        control: FlowControl | None,
    ) -> tuple[FlowAction, int | None, str | None]:
        """操作トークン 1 つを実行する（待機・繰り返しの印は扱わない）。"""
        if is_stop_token(token):
            return (
                "end",
                None,
                ended_by_stop_message(steps[pc].order),
            )
        if is_skip_token(token):
            return self._apply_decision(decide_skip(steps, pc, skip_token_flow(token)))
        if is_action_token(token):
            self._run_command_action(token, target=target, context=context)
            return "continue", None, None
        if is_current_row_token(token):
            if self._apply_current_row_token(token, context):
                return "continue", None, None
            return (
                "row_edge",
                None,
                current_row_end_message(
                    steps[pc].order,
                    forward=current_row_token_action(token) == "down",
                ),
            )
        image_template_id: str | None = None
        flow_order = steps[pc].order
        if is_data_token(token):
            pending = resolve_data_token_value(token, context)
            if pending is None:
                policy = normalize_on_empty_data(context.on_empty_data)
                if policy == ON_EMPTY_ERROR:
                    raise ValueError(empty_data_error(flow_order))
                if policy == ON_EMPTY_WARN:
                    warn = empty_data_warn(flow_order)
                    if self._on_warning is not None:
                        self._notice(warn)
                    self._warn(warn)
                else:
                    self._notice(empty_data_notice(flow_order))
                action, skip_index, message = "continue", None, None
            else:
                self._notify_sent_data(flow_order, pending)
                action, skip_index, message = self._evaluate_flow_control(
                    control,
                    clipboard_updated=True,
                    image_template_id=None,
                    steps=steps,
                    pc=pc,
                    clipboard_text=pending,
                )
                if action == "continue":
                    self._transmit_data_value(token, pending)
        else:
            image_template_id = None
            clipboard_before = ""
            clipboard_seq = 0
            if is_clipboard_update_hotkey(token):
                clipboard_before = win_clipboard.get_text()
                clipboard_seq = win_clipboard.get_sequence_number()
            repeat = key_token_repeat(token)
            base = key_token_base(token)
            for tap_index in range(repeat):
                image_template_id = self._press_token(
                    base,
                    target=target,
                    context=context,
                )
                if tap_index < repeat - 1:
                    self._sleep_ms(default_ms)
            if is_clipboard_update_hotkey(token):
                action, skip_index, message = (
                    self._check_flow_control_after_clipboard(
                        control,
                        steps=steps,
                        pc=pc,
                        flow_order=flow_order,
                        previous=clipboard_before,
                        timeout_ms=(
                            context.clipboard_sync_timeout_ms
                        ),
                        previous_sequence=clipboard_seq,
                    )
                )
            else:
                action, skip_index, message = self._evaluate_flow_control(
                    control,
                    clipboard_updated=False,
                    image_template_id=image_template_id,
                    steps=steps,
                    pc=pc,
                )
        return action, skip_index, message

    def _execute_flow_tokens(
        self,
        step: InputStep,
        default_interval_ms: int,
        *,
        target: WindowTarget,
        context: ExecutionContext,
        steps: list[InputStep],
        pc: int,
    ) -> tuple[FlowAction, int | None, str | None]:
        """1 フロー分のトークンを実行する。"""
        return self._execute_token_block(
            step.tokens,
            0,
            len(step.tokens),
            default_interval_ms,
            target=target,
            context=context,
            steps=steps,
            pc=pc,
            control=step.flow_control,
        )

    @staticmethod
    def _scenario_marker_kind(tokens: list[str]) -> str | None:
        """単独フローのループマーカー種別。rows / count / end / None。"""
        return marker_kind(tokens)

    def _find_scenario_loop_end(
        self,
        steps: list[InputStep],
        start_pc: int,
    ) -> int | None:
        """フローまたぎループの対応 EndLoop フロー位置。"""
        depth = 1
        for pc in range(start_pc + 1, len(steps)):
            for token in steps[pc].tokens:
                if is_loop_start_token(token):
                    depth += 1
                elif is_loop_end_token(token):
                    depth -= 1
                    if depth == 0:
                        if self._scenario_marker_kind(steps[pc].tokens) == "end":
                            return pc
                        return None
        return None

    def _run(
        self,
        steps: list[InputStep],
        target: WindowTarget,
        command_interval_ms: int,
        context: ExecutionContext | None,
        max_skip_count: int | None = DEFAULT_MAX_SKIP_COUNT,
    ) -> None:
        saved_clipboard: str | None = None
        exec_context = context or ExecutionContext(image_templates={})
        self._context = exec_context
        self._dry_run = bool(exec_context.dry_run)
        self._dry_log = []
        self._variables = {}
        self._pause.clear()
        _clear_start_search_session()
        try:
            from src.infra.win_window_snap import set_snap_target_hwnd

            win_keyboard.wait_for_physical_release(self._release_vks)
            if exec_context.restore_clipboard and not self._dry_run:
                saved_clipboard = win_clipboard.get_text()
            configure_step_delay_ms(exec_context.hardware_key_step_delay_ms)
            set_snap_target_hwnd(target.hwnd)
            if not self._dry_run and not win_window.is_foreground(target.hwnd):
                win_window.activate(target.hwnd)
            self._current_hwnd = target.hwnd
            if exec_context.ime_off_on_start and not self._dry_run:
                from src.infra import win_actions

                if not win_actions.set_ime_open(target.hwnd, False):
                    self._notice("開始時に日本語入力をオフにできませんでした")
            self._stop_on_user_input = bool(
                exec_context.stop_on_user_input,
            )
            from src.infra.physical_keys import user_key_down_count

            # 開始ホットキーを離し終えた時点を基準にする（それ以降の人の操作を検知）。
            self._user_key_baseline = user_key_down_count()
            flow_interval_ms = max(0, int(exec_context.flow_interval_ms))
            pc = max(0, min(int(exec_context.start_flow_index), len(steps)))
            skip_count = 0
            first_flow = True
            scenario_loops: list[LoopFrame] = []
            jumped = False
            # Skip で捨てた EndLoop 位置。本体内着地後に枠なし EndLoop を踏んでも進める。
            abandoned_ends: set[int] = set()
            while pc < len(steps):
                if self._stop.is_set():
                    self._notify_stopped(INPUT_ABORTED)
                    return
                step = steps[pc]
                if self._scenario_marker_kind(step.tokens) is None:
                    if not first_flow:
                        # 作業するフローとフローの間（ジャンプ後も含む）。トークン間の待機とは別設定。
                        # ループの印だけのフロー（[LoopRows] / [Loop:N] / [EndLoop]）には入れない。
                        self._sleep_ms(flow_interval_ms)
                    first_flow = False
                if self._on_progress is not None:
                    try:
                        self._on_progress(step.order)
                    except Exception as exc:
                        _log_fault(
                            "engine.progress_callback_failed",
                            exc,
                            level="warning",
                        )
                self._wait_if_paused()
                marker = self._scenario_marker_kind(step.tokens)
                if marker in ("rows", "count"):
                    end_pc = self._find_scenario_loop_end(steps, pc)
                    if end_pc is None:
                        raise ValueError(
                            "[Loop] / [LoopRows] に対応する [EndLoop] がありません",
                        )
                    abandoned_ends.discard(end_pc)
                    if marker == "count":
                        count = loop_token_count(step.tokens[0])
                        if count == 0:
                            pc = end_pc + 1
                            continue
                        scenario_loops.append(
                            LoopFrame("count", pc + 1, end_pc, count),
                        )
                    else:
                        scenario_loops.append(
                            LoopFrame("rows", pc + 1, end_pc),
                        )
                    pc = pc + 1
                    continue
                if marker == "end":
                    if not scenario_loops:
                        # ジャンプでループの外から本体に入った／枠を捨てたあとの孤立 EndLoop。
                        if jumped or pc in abandoned_ends:
                            if jumped:
                                self._notice(
                                    f"フロー{step.order}: 対応するループが動いていないため"
                                    " [EndLoop] を通過しました"
                                    "（ジャンプでループに途中から入った）",
                                )
                            abandoned_ends.discard(pc)
                            pc += 1
                            continue
                        raise ValueError(
                            "[EndLoop] に対応する [Loop] / [LoopRows] がありません",
                        )
                    frame = scenario_loops[-1]
                    if not frame.is_rows:
                        if self._count_loop_again(frame):
                            pc = frame.body_start
                        else:
                            scenario_loops.pop()
                            pc = frame.end + 1
                        continue
                    if self._try_advance_row(exec_context):
                        pc = frame.body_start
                    else:
                        scenario_loops.pop()
                        pc = frame.end + 1
                    continue
                # D1: フロー先頭でデータ列条件を評価。LoopRows 周回時は
                # トークンブロック側でも再評価する。
                # 同じフローの中に [LoopRows] があるときは、行ごとの条件なので
                # 各周の始め（トークン側）だけで評価する。ここでも評価すると、
                # 1 行目が「この行を飛ばす」に当たったとき残りの行を処理せずに終わる。
                if tokens_contain_loop_rows(step.tokens):
                    token_action, skip_index, message = (
                        "continue",
                        None,
                        None,
                    )
                else:
                    token_action, skip_index, message = (
                        self._check_data_column_control(
                            step,
                            exec_context,
                            steps,
                            pc,
                        )
                    )
                if token_action == "continue":
                    token_action, skip_index, message = self._execute_flow_tokens(
                        step,
                        command_interval_ms,
                        target=target,
                        context=exec_context,
                        steps=steps,
                        pc=pc,
                    )
                self._maybe_clear_clipboard(exec_context)
                if self._stop.is_set():
                    self._notify_stopped(INPUT_ABORTED)
                    return
                if token_action == "row_edge":
                    rows_at = self._innermost_rows_frame(scenario_loops)
                    if rows_at is not None:
                        end_pc = scenario_loops[rows_at].end
                        del scenario_loops[rows_at:]
                        pc = end_pc + 1
                        continue
                    self._notify_ended(message or "")
                    return
                if token_action == "end":
                    self._notify_ended(message or "")
                    return
                if token_action == "next_row":
                    if message:
                        self._notice(message)
                    rows_at = self._innermost_rows_frame(scenario_loops)
                    if rows_at is None:
                        self._notify_complete(None)
                        return
                    del scenario_loops[rows_at + 1 :]
                    frame = scenario_loops[rows_at]
                    if self._try_advance_row(exec_context):
                        pc = frame.body_start
                    else:
                        scenario_loops.pop()
                        pc = frame.end + 1
                    continue
                if token_action == "skip" and skip_index is not None:
                    jumped = True
                    # 上限で防ぎたいのは無限ループ。前方へのジャンプだけでは繰り返しにならないので、
                    # 後方（同じフローを含む前のフロー）へのジャンプだけを数える。
                    if skip_index <= pc:
                        skip_count += 1
                    if (
                        max_skip_count is not None
                        and skip_count > max_skip_count
                    ):
                        self._notify_error("スキップ回数の上限に達しました")
                        return
                    if message:
                        self._notice(message)
                    # C-52: ループの外へのジャンプは、そのループを捨てる（残り回数は引き継がない）。
                    # 同じループの本体の中（[EndLoop] を含む）へのジャンプは、ループを保つ
                    # （行ループの中の「この行はフロー3 を飛ばす」で、残りの行が処理されなくなるのを防ぐ）。
                    kept = keep_loops_containing(scenario_loops, skip_index)
                    abandoned_ends |= {
                        frame.end
                        for frame in scenario_loops[len(kept) :]
                    }
                    del scenario_loops[len(kept) :]
                    pc = skip_index
                    while (
                        pc < len(steps)
                        and pc in abandoned_ends
                        and self._scenario_marker_kind(steps[pc].tokens)
                        == "end"
                    ):
                        abandoned_ends.discard(pc)
                        pc += 1
                    continue
                pc += 1
                if exec_context.step_mode and pc < len(steps):
                    # ステップ実行: 1 フローごとに止まり、一時停止キーで次へ。
                    self._notice(f"フロー{step.order} まで実行しました。一時停止キーで次のフローへ")
                    self._pause.set()
            if self._dry_run:
                self.last_dry_run_summary = dry_run_summary(self._dry_log)
            self._notify_complete(None)
        except ImageMatchInterrupted:
            self._notify_stopped(INPUT_ABORTED)
        except (SafetyStop, ImageClickBlocked) as exc:
            self._notify_stopped(_exception_text(exc))
        except FailSafeError:
            self._notify_stopped(FAILSAFE_STOPPED)
        except (
            KeyboardError,
            ClipboardError,
            WindowError,
            ImageMatchError,
            ValueError,
        ) as exc:
            _log_fault("engine.error", exc)
            self._notify_error(self._save_error_screenshot(_exception_text(exc)))
        except Exception as exc:
            _log_fault("engine.unhandled", exc)
            self._notify_error(self._save_error_screenshot(_exception_text(exc)))
        finally:
            self._pause.clear()
            self._dry_run = False
            # [Win] → 検索 → Enter の起動待ちの印を、次の実行へ持ち越さない。
            _clear_start_search_session()
            if saved_clipboard is not None:
                try:
                    win_clipboard.set_text(saved_clipboard)
                except Exception as exc:  # noqa: BLE001
                    _log_fault("engine.restore_clipboard", exc, level="warning")
            from src.infra.win_window_snap import set_snap_target_hwnd

            set_snap_target_hwnd(None)
            step_delay_reset()
            self._current_hwnd = 0
            self._stop_on_user_input = False
            try:
                from src.infra.hardware_keyboard import (
                    release_stuck_modifiers,
                )

                failed = release_stuck_modifiers()
                if failed:
                    self._notice(MODIFIER_RELEASE_FAILED)
            except Exception as exc:
                _log_fault(
                    "engine.release_modifiers",
                    exc,
                    level="warning",
                )
                self._notice(MODIFIER_RELEASE_FAILED)

    def _safe_callback(
        self,
        callback: Callable[..., None] | None,
        *args: object,
    ) -> None:
        """UI 通知の例外でワーカーを落とさない。"""
        if callback is None:
            return
        try:
            callback(*args)
        except Exception as exc:
            _log_fault(
                "engine.callback_failed",
                exc,
                level="warning",
            )

    def _notify_complete(self, message: str | None = None) -> None:
        self._safe_callback(self._on_complete, message)

    def _notify_ended(self, reason: str) -> None:
        """シナリオの指示で途中で終えたことを通知する（完了とは区別する）。"""
        if self._on_ended is None:
            self._safe_callback(self._on_complete, reason)
            return
        self._safe_callback(self._on_ended, reason)

    def _notify_error(self, message: str) -> None:
        self._safe_callback(self._on_error, message)

    def _notify_stopped(self, reason: str | None = None) -> None:
        self._safe_callback(self._on_stopped, reason)
