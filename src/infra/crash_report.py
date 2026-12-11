"""想定外のエラーを必ずログへ残し、利用者にはログの場所を知らせる。

exe（--noconsole）には標準エラーが無いので、起動時や別スレッドでの例外は何も出ずに消える
（画面が出ないまま終わる・処理が黙って止まる）。sys.excepthook と threading.excepthook で拾い、
Auto-Input.log へ書く。画面スレッドの例外は AutoInputApp._report_callback_exception が受け持つ。

ログに書くのはエラーの種類と呼び出し位置（traceback）だけで、入力した値は書かない
（docs/LOGGING_POLICY.md）。
"""

from __future__ import annotations

import sys
import threading
import traceback
from collections.abc import Callable
from types import TracebackType

from src.infra import app_log
from src.infra.log_privacy import safe_exception_fields

TITLE = "Auto-Input"
MB_ICONERROR = 0x10

_installed = False


def _detail(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> str:
    return "".join(traceback.format_exception(exc_type, exc, tb))


def failure_message(exc: BaseException, *, starting: bool) -> str:
    """想定外のエラーで止まったときに出す文言。"""
    head = "Auto-Input を起動できませんでした。" if starting else "Auto-Input で想定外のエラーが起きました。"
    return (
        f"{head}\n\n"
        f"エラー種別: {type(exc).__name__}\n\n"
        f"詳しい内容はログに記録しました:\n{app_log.log_path()}\n\n"
        "解決しないときは、このログを添えてお問い合わせください。"
    )


def show_error_box(message: str) -> None:
    """画面（Tk）が無くても出せるエラー表示。出せなければ何もしない。"""
    try:
        from src.infra.win32_api import user32

        user32.MessageBoxW(None, message, TITLE, MB_ICONERROR)
    except Exception as exc:  # noqa: BLE001 - 表示に失敗しても、記録は済んでいる
        app_log.write("warning", "crash.message_box_failed", error=repr(exc))


def log_exception(event: str, exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
    # ログの段階が「出力しない」でも、異常終了の記録だけは残す（原因が分からなくなるため）。
    previous = app_log.log_level()
    if previous == "off":
        app_log.configure("error")
    try:
        fields = safe_exception_fields(exc, tb)
        app_log.write("error", event, **fields)
    finally:
        if previous == "off":
            app_log.configure(previous)


def _sys_hook(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    log_exception("crash.unhandled", exc_type, exc, tb)
    show_error_box(failure_message(exc, starting=False))


def _thread_hook(args: threading.ExceptHookArgs) -> None:
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread is not None else "?"
    exc = args.exc_value if args.exc_value is not None else args.exc_type()
    log_exception(f"crash.thread_unhandled[{name}]", args.exc_type, exc, args.exc_traceback)


def install() -> None:
    """プロセス全体の例外フックを入れる（何度呼んでも 1 回だけ）。"""
    global _installed
    if _installed:
        return
    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
    _installed = True


def run_guarded(start: Callable[[], None]) -> int:
    """start() を実行し、例外ならログと表示をして 1 を返す。"""
    try:
        start()
    except Exception as exc:  # noqa: BLE001 - 起動の失敗はすべて利用者に知らせる
        log_exception("crash.startup", type(exc), exc, exc.__traceback__)
        show_error_box(failure_message(exc, starting=True))
        return 1
    return 0
