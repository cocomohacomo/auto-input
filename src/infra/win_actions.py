"""操作コマンドの Windows 側（マウス・IME・ウィンドウの検索/待機・アプリ起動・画面の保存）。"""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from src.infra import win_keyboard, win_window
from src.infra.app_log import write_exception
from src.infra.debug_log import debug_log
from src.infra.win32_api import WNDENUMPROC as EnumWindowsProc, imm32, user32


MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
WHEEL_DELTA = 120
WM_IME_CONTROL = 0x0283
IMC_GETOPENSTATUS = 0x0005
IMC_SETOPENSTATUS = 0x0006
POLL_SEC = 0.1
DRAG_STEPS = 12


# ctypes.WinDLL は呼ぶたびに別の関数オブジェクトになるので、このモジュールでも型を宣言する。


class ActionError(Exception):
    """操作コマンドを実行できない（利用者向けの説明つき）。"""


# --- マウス ---


def _send(events: list) -> None:
    array = (win_keyboard.INPUT * len(events))(*events)
    sent = user32.SendInput(len(events), array, ctypes.sizeof(win_keyboard.INPUT))
    if sent != len(events):
        raise ActionError("マウス操作を送れませんでした")


def _move_event(x: int, y: int, extra: int = 0):
    nx, ny = win_keyboard._absolute_mouse_point(x, y)
    flags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK | extra
    return win_keyboard._mouse_input(flags, dx=nx, dy=ny)


def window_point(hwnd: int, x: int, y: int) -> tuple[int, int]:
    """入力先ウィンドウの左上からの位置 → 画面の位置。"""
    left, top, _right, _bottom = win_window.get_window_rect(hwnd)
    return left + int(x), top + int(y)


def move_to(x: int, y: int) -> None:
    win_keyboard.check_failsafe()
    _send([_move_event(x, y)])


def click(x: int, y: int, mode: str = "left") -> None:
    if mode == "double":
        win_keyboard.click_at(x, y, button="left", double=True)
    else:
        win_keyboard.click_at(x, y, button="right" if mode == "right" else "left")


def drag(x1: int, y1: int, x2: int, y2: int, *, step_sec: float = 0.02) -> None:
    """押したまま少しずつ動かす（一度に飛ばすとドラッグと認識しないアプリがある）。"""
    win_keyboard.check_failsafe()
    _send([_move_event(x1, y1), _move_event(x1, y1, MOUSEEVENTF_LEFTDOWN)])
    try:
        for index in range(1, DRAG_STEPS + 1):
            time.sleep(step_sec)
            x = x1 + (x2 - x1) * index // DRAG_STEPS
            y = y1 + (y2 - y1) * index // DRAG_STEPS
            _send([_move_event(x, y)])
    finally:
        _send([_move_event(x2, y2, MOUSEEVENTF_LEFTUP)])


def scroll(notches: int) -> None:
    """マウスホイール。正で上、負で下。マウスの下にあるウィンドウが受け取る。"""
    win_keyboard.check_failsafe()
    event = win_keyboard._mouse_input(MOUSEEVENTF_WHEEL)
    event.mi.mouseData = (int(notches) * WHEEL_DELTA) & 0xFFFFFFFF
    _send([event])


# --- IME ---


def set_ime_open(hwnd: int, opened: bool) -> bool:
    """入力先ウィンドウの日本語入力をオン/オフにする。できなければ False。"""
    ime_window = imm32.ImmGetDefaultIMEWnd(hwnd) if hwnd else None
    if not ime_window:
        debug_log("actions.ime.no_window", hwnd=hwnd)
        return False
    user32.SendMessageW(ime_window, WM_IME_CONTROL, IMC_SETOPENSTATUS, 1 if opened else 0)
    state = user32.SendMessageW(ime_window, WM_IME_CONTROL, IMC_GETOPENSTATUS, 0)
    return bool(state) == opened


# --- ウィンドウ ---


def find_window(title_part: str) -> int:
    """タイトルに title_part を含む、見えているトップレベルウィンドウ（自分以外）。無ければ 0。"""
    needle = title_part.casefold()
    found: list[int] = []

    def callback(hwnd, _lparam):
        handle = int(hwnd or 0)
        if not user32.IsWindowVisible(hwnd) or win_window.is_own_process_window(handle):
            return True
        if needle in win_window.window_title(handle).casefold():
            found.append(handle)
            return False
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return found[0] if found else 0


def foreground_title_contains(title_part: str) -> bool:
    hwnd = win_window.get_foreground_hwnd()
    return bool(hwnd) and title_part.casefold() in win_window.window_title(hwnd).casefold()


def activate_window(title_part: str) -> int:
    hwnd = find_window(title_part)
    if not hwnd:
        raise ActionError(f"「{title_part}」を含むウィンドウが見つかりません")
    win_window.activate(hwnd)
    return hwnd


def wait_until(
    condition: Callable[[], bool],
    *,
    timeout_ms: int,
    abort_check: Callable[[], None],
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """条件が成り立つまで待つ。時間内に成り立てば True。"""
    deadline = time.monotonic() + max(0, timeout_ms) / 1000.0
    while True:
        abort_check()
        if condition():
            return True
        if time.monotonic() >= deadline:
            return False
        sleep(POLL_SEC)


# --- 起動・画面の保存 ---


def run_program(path: str, args: str = "") -> None:
    """アプリ・文書を起動する。起動を待たない。"""
    try:
        if args:
            # 引数は書いたとおりにコマンドラインへ渡す（空白や引用符を分割しない）。
            subprocess.Popen(f'"{path}" {args}', close_fds=True)
        else:
            os.startfile(path)
    except (OSError, AttributeError, ValueError) as exc:
        raise ActionError(f"「{path}」を起動できません（{exc}）") from exc


def save_screenshot(folder: Path, stem: str) -> Path | None:
    """画面全体を PNG で保存する。同名があれば連番を付け、既存ファイルを上書きしない。"""
    try:
        from src.infra.image_match.win32_capture import grab_virtual_screen

        image, _scale = grab_virtual_screen()
        folder.mkdir(parents=True, exist_ok=True)
        number = 1
        while True:
            candidate_stem = stem if number == 1 else f"{stem}_{number}"
            path = folder / f"{candidate_stem}.png"
            try:
                # 名前の確認と作成を排他的に行う。exists() 後の save() による競合上書きを防ぐ。
                with path.open("xb") as handle:
                    try:
                        image.save(handle, format="PNG")
                    except Exception:
                        # 保存途中で失敗した不完全なファイルを証跡として残さない。
                        try:
                            path.unlink()
                        except OSError:
                            pass
                        raise
                return path
            except FileExistsError:
                number += 1
    except Exception as exc:  # noqa: BLE001 - 失敗しても本来のエラー表示を優先する
        write_exception("warning", "actions.screenshot_failed", exc)
        return None
