"""Win キー単押し（スタートメニュー等）。"""

from __future__ import annotations

import ctypes
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

from src.infra.debug_log import debug_log

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

VK_LWIN = 0x5B
VK_RWIN = 0x5C
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
WIN_TAP_HOLD_SEC = 0.05
WM_COMMAND = 0x0111
START_MENU_COMMAND_IDS = (0x1AF, 0x133, 419)
START_MENU_WINDOW_CLASSES = (
    "Windows.UI.Core.CoreWindow",
    "XamlExplorerHostIslandWindow",
    "ImmersiveLauncher",
)
UNIQUE_START_WINDOW_CLASSES = frozenset({
    "XamlExplorerHostIslandWindow",
    "ImmersiveLauncher",
})
START_HOST_PROCESSES = frozenset({
    "searchui.exe",
    "searchapp.exe",
    "searchhost.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "explorer.exe",
})
DESKTOP_WINDOW_CLASSES = frozenset({
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
})
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WIN_KEY_FOCUS_DELAY_SEC = 0.15
WIN_KEY_VERIFY_TIMEOUT_SEC = 0.8
WIN_KEY_VERIFY_POLL_SEC = 0.04
# スタート検索 → Enter 後に起動アプリを前面化する待ち。
START_LAUNCH_ACTIVATE_TIMEOUT_SEC = 5.0
START_LAUNCH_ACTIVATE_POLL_SEC = 0.05

# [Win] のあと検索語 → Enter でアプリを起動する一連の操作中か。
_win_search_armed = False

ULONG_PTR = (
    ctypes.c_ulonglong
    if ctypes.sizeof(ctypes.c_void_p) == 8
    else ctypes.c_ulong
)


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class INPUT(ctypes.Structure):
    """Win32 INPUT（64bit では 40 バイト必須）。"""

    _pack_ = 8

    class _INPUT(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT),
    ]


INPUT_KEYBOARD = 1
KEYEVENTF_SCANCODE = 0x0008
MAPVK_VK_TO_VSC = 0

user32.SendInput.argtypes = [
    wintypes.UINT,
    ctypes.POINTER(INPUT),
    ctypes.c_int,
]
user32.SendInput.restype = wintypes.UINT
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND,
    ctypes.POINTER(wintypes.DWORD),
]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL


def _win_scan_code() -> int:
    return int(user32.MapVirtualKeyW(VK_LWIN, MAPVK_VK_TO_VSC)) & 0xFF


def _window_class_name(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    if user32.GetClassNameW(hwnd, buffer, 256) <= 0:
        return ""
    return buffer.value


def window_process_name(hwnd: int) -> str:
    """ウィンドウの実行ファイル名（小文字）。"""
    if not hwnd:
        return ""
    process_id = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
    if not process_id.value:
        return ""
    handle = kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION,
        False,
        process_id.value,
    )
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(260)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(
            handle,
            0,
            buffer,
            ctypes.byref(size),
        ):
            return ""
        return Path(buffer.value).name.casefold()
    finally:
        kernel32.CloseHandle(handle)


def _is_start_menu_open() -> bool:
    """スタート／検索が前面にあるか。

    UWP のスタートは cloaked で IsWindowVisible が false になりやすい。
    Windows.UI.Core.CoreWindow は設定アプリ等でも使うため、
    クラス名だけでは開閉を判定しない。
    """
    fg = int(user32.GetForegroundWindow() or 0)
    if not fg:
        return False
    class_name = _window_class_name(fg)
    if class_name in UNIQUE_START_WINDOW_CLASSES:
        return True
    if class_name not in START_MENU_WINDOW_CLASSES:
        return False
    process_name = window_process_name(fg)
    return process_name in START_HOST_PROCESSES


def _focus_desktop_for_win_key() -> int | None:
    """Win キー送信前に、自アプリ等からデスクトップへフォーカスを移す。"""
    previous = int(user32.GetForegroundWindow() or 0)
    prev_class = _window_class_name(previous) if previous else ""
    debug_log(
        "win_key.focus_desktop",
        previous_hwnd=previous,
        previous_class=prev_class,
        previous_exe=window_process_name(previous) if previous else "",
    )
    if prev_class in DESKTOP_WINDOW_CLASSES:
        return previous or None
    if _is_start_menu_open():
        return previous or None
    desktop = user32.FindWindowW("Progman", None)
    if desktop:
        user32.SetForegroundWindow(desktop)
        time.sleep(WIN_KEY_FOCUS_DELAY_SEC)
    return previous or None


def release_win_key() -> None:
    """押しっぱなしの Win を離す。

    押下と解放を同じ SendInput にまとめると、スタートメニューの処理が
    フロー完了後まで残り、そのタイミングで別アプリが開く。
    """
    scan = _win_scan_code()
    for vk in (VK_LWIN, VK_RWIN):
        user32.keybd_event(
            vk,
            scan,
            KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP,
            0,
        )


def _send_win_event(*, key_up: bool, use_scancode: bool) -> bool:
    """Win を 1 イベントだけ送る。"""
    scan = _win_scan_code() if use_scancode else 0
    flags = KEYEVENTF_EXTENDEDKEY
    if use_scancode:
        flags |= KEYEVENTF_SCANCODE
    if key_up:
        flags |= KEYEVENTF_KEYUP
    event = INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(
            wVk=0 if use_scancode else VK_LWIN,
            wScan=scan,
            dwFlags=flags,
            time=0,
            dwExtraInfo=ULONG_PTR(0),
        ),
    )
    events = (INPUT * 1)(event)
    sent = user32.SendInput(1, events, ctypes.sizeof(INPUT))
    if sent != 1:
        debug_log(
            "win_key.sendinput.failed",
            sent=sent,
            key_up=key_up,
            scancode=use_scancode,
            error=int(ctypes.get_last_error()),
        )
        return False
    return True


def _tap_win_sendinput(*, use_scancode: bool) -> bool:
    """押下と解放を分けて Win を 1 回叩く。"""
    if not _send_win_event(key_up=False, use_scancode=use_scancode):
        release_win_key()
        return False
    time.sleep(WIN_TAP_HOLD_SEC)
    if not _send_win_event(key_up=True, use_scancode=use_scancode):
        release_win_key()
        return False
    return True


def _try_keybd_event_win() -> bool:
    """keybd_event で Win キーを送る。"""
    scan = _win_scan_code()
    user32.keybd_event(
        VK_LWIN,
        scan,
        KEYEVENTF_EXTENDEDKEY,
        0,
    )
    time.sleep(WIN_TAP_HOLD_SEC)
    user32.keybd_event(
        VK_LWIN,
        scan,
        KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP,
        0,
    )
    return True


def _try_sendinput_win_vk() -> bool:
    """SendInput（VK_LWIN）で Win キーを送る。"""
    return _tap_win_sendinput(use_scancode=False)


def _try_sendinput_win() -> bool:
    """SendInput（拡張スキャンコード）で Win キーを送る。"""
    return _tap_win_sendinput(use_scancode=True)


def _try_shell_start_menu() -> bool:
    """タスクバー経由でスタートメニューを開く。"""
    tray = user32.FindWindowW("Shell_TrayWnd", None)
    debug_log("win_key.shell_probe", tray=int(tray or 0))
    if not tray:
        return False
    for command_id in START_MENU_COMMAND_IDS:
        posted = bool(user32.PostMessageW(tray, WM_COMMAND, command_id, 0))
        debug_log(
            "win_key.shell_post",
            command_id=command_id,
            posted=posted,
            last_error=int(ctypes.get_last_error()),
        )
        if posted:
            return True
    return False


def _attempt_win_key(name: str, fn: Callable[[], bool]) -> bool:
    """1 手段を試し、スタートメニュー表示を確認する。"""
    try:
        sent_ok = bool(fn())
    except OSError as exc:
        debug_log("win_key.error", method=name, error=str(exc))
        release_win_key()
        return False
    if not sent_ok:
        debug_log("win_key.attempt.failed", method=name)
        release_win_key()
        return False
    deadline = time.monotonic() + WIN_KEY_VERIFY_TIMEOUT_SEC
    while time.monotonic() < deadline:
        if _is_start_menu_open():
            debug_log("win_key.attempt", method=name, verified=True)
            return True
        time.sleep(WIN_KEY_VERIFY_POLL_SEC)
    release_win_key()
    if _is_start_menu_open():
        debug_log("win_key.attempt", method=name, verified=True)
        return True
    debug_log("win_key.attempt", method=name, verified=False)
    return False


def _restore_focus_after_failed_win(hwnd: int | None) -> None:
    """スタートメニューが開かなかったときだけ、移す前のウィンドウへ戻す。"""
    if not hwnd:
        return
    from src.infra import win_window

    try:
        win_window.activate(int(hwnd))
    except win_window.WindowError:
        debug_log("win_key.restore_failed", hwnd=int(hwnd))


def arm_win_search_session() -> None:
    """このあとの検索語 → Enter で起動した窓を前面化する印を付ける。"""
    global _win_search_armed
    _win_search_armed = True


def clear_win_search_session() -> None:
    """スタート検索セッションを終了する。"""
    global _win_search_armed
    _win_search_armed = False


def win_search_session_armed() -> bool:
    """スタート検索からの起動待ち中か。"""
    return bool(_win_search_armed)


def _is_shell_noise_window(hwnd: int) -> bool:
    """デスクトップ・タスクバー・検索 UI など、起動アプリではない窓か。"""
    if not hwnd:
        return True
    class_name = _window_class_name(hwnd)
    if class_name in DESKTOP_WINDOW_CLASSES:
        return True
    if class_name in UNIQUE_START_WINDOW_CLASSES:
        return True
    if class_name in START_MENU_WINDOW_CLASSES:
        return window_process_name(hwnd) in START_HOST_PROCESSES
    return False


def activate_launched_app_after_start_search(
    *,
    timeout_sec: float = START_LAUNCH_ACTIVATE_TIMEOUT_SEC,
) -> bool:
    """スタート検索で Enter したあと、起動したアプリを前面にする。

    Windows は検索結果の起動直後にフォーカスを返さないことがある。
    スタート／検索が閉じ、通常のアプリ窓が前面（または新出）になったら activate する。
    """
    if not _win_search_armed:
        return False
    clear_win_search_session()
    from src.infra import win_window
    from src.infra.win_keyboard import _grant_foreground_permission

    _grant_foreground_permission()
    deadline = time.monotonic() + max(0.2, timeout_sec)
    # まず検索 UI が閉じるのを待つ。
    while time.monotonic() < deadline and _is_start_menu_open():
        time.sleep(START_LAUNCH_ACTIVATE_POLL_SEC)

    last_hwnd = 0
    while time.monotonic() < deadline:
        hwnd = int(user32.GetForegroundWindow() or 0)
        if (
            hwnd
            and hwnd != last_hwnd
            and not win_window.is_own_process_window(hwnd)
            and not _is_shell_noise_window(hwnd)
        ):
            try:
                win_window.activate(hwnd)
                debug_log("win_key.launch_activate", hwnd=hwnd)
                return True
            except win_window.WindowError as exc:
                debug_log(
                    "win_key.launch_activate_failed",
                    hwnd=hwnd,
                    error=str(exc),
                )
                last_hwnd = hwnd
        time.sleep(START_LAUNCH_ACTIVATE_POLL_SEC)
    debug_log("win_key.launch_activate_timeout")
    return False


def press_win_key() -> None:
    """Win キー単押し（スタートメニュー）。

    対象アプリが前面だと合成 Win キーが OS に無視されやすい。
    デスクトップへフォーカスを移してから複数手段を試し、
    スタートメニュー表示を確認する。成功時は前面を戻さない。
    """
    from src.infra.win_keyboard import (
        KeyboardError,
        _grant_foreground_permission,
        wait_for_physical_release,
    )

    debug_log(
        "win_key.press.begin",
        thread=threading.current_thread().name,
    )
    _grant_foreground_permission()
    wait_for_physical_release()
    previous = _focus_desktop_for_win_key()
    opened = False
    try:
        attempts: tuple[tuple[str, Callable[[], bool]], ...] = (
            ("sendinput_vk", _try_sendinput_win_vk),
            ("sendinput_scancode", _try_sendinput_win),
            ("keybd_event", _try_keybd_event_win),
            ("shell_start", _try_shell_start_menu),
        )
        errors: list[str] = []
        for name, fn in attempts:
            if _attempt_win_key(name, fn):
                opened = True
                arm_win_search_session()
                debug_log("win_key.success", method=name, verified=True)
                return
            errors.append(name)
        detail = f" ({', '.join(errors)})" if errors else ""
        raise KeyboardError(
            "Win キーを送信できませんでした"
            "（スタートメニューが開きませんでした）"
            + detail,
        )
    finally:
        if not opened:
            clear_win_search_session()
            _restore_focus_after_failed_win(previous)
