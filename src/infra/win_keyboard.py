"""Win32 SendInput によるキーボード操作。"""

from __future__ import annotations

import ctypes
import re
import time
from collections.abc import Callable
from ctypes import wintypes

from src.domain import key_names
from src.domain.key_chord import KeyChord
from src.infra.debug_log import debug_log

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008
MAPVK_VK_TO_VSC = 0
HOTKEY_PACED_INTERVAL_SEC = 0.015
WIN_HOLD_DOWN_DELAY_SEC = 0.05
WIN_ACTION_GAP_SEC = 0.03
SYSTEM_HOTKEY_POST_DELAY_SEC = 0.12

VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_SPACE = 0x20
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_ESCAPE = 0x1B
VK_HOME = 0x24
VK_END = 0x23
VK_BACK = 0x08
VK_DELETE = 0x2E
VK_INSERT = 0x2D
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_SNAPSHOT = 0x2C
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_F1 = 0x70
VK_F12 = 0x7B
HOTKEY_RELEASE_TIMEOUT_SEC = 2.0
HOTKEY_RELEASE_POLL_SEC = 0.02
HOTKEY_RELEASE_SETTLE_SEC = 0.03
STUCK_MODIFIER_VKS: tuple[int, ...] = (
    VK_LCONTROL,
    VK_RCONTROL,
    VK_CONTROL,
    VK_LSHIFT,
    VK_RSHIFT,
    VK_SHIFT,
    VK_LMENU,
    VK_RMENU,
    VK_MENU,
    VK_LWIN,
    VK_RWIN,
)

# 名前で書くキー → 仮想キーコード。キー名の表（domain/key_names.py）から作る。
TOKEN_TO_VK: dict[str, int] = {key.name: key.vk for key in key_names.NAMED_KEYS}
# 修飾キーを単独で押すとき（[Shift] 等）。Shift は左右を区別しない VK_SHIFT。
TOKEN_TO_VK.update(
    {
        "shift": VK_SHIFT,
        "ctrl": VK_LCONTROL,
        "alt": VK_LMENU,
        "win": VK_LWIN,
    }
)

EXTENDED_KEYS = frozenset(key.name for key in key_names.NAMED_KEYS if key.extended)

HOTKEY_MOD_MAP: dict[str, int] = {
    "ctrl": VK_LCONTROL,
    "control": VK_LCONTROL,
    "alt": VK_LMENU,
    "shift": VK_LSHIFT,
    "win": VK_LWIN,
}
HOTKEY_MOD_PRESS_ORDER = ("win", "ctrl", "alt", "shift")
WIN_EXTENDED_VKS = frozenset({VK_LWIN, VK_RWIN})


class FailSafeError(Exception):
    """FAILSAFE 発動。"""


class KeyboardError(Exception):
    """キー送信失敗。"""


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


user32.SendInput.argtypes = [
    wintypes.UINT,
    ctypes.POINTER(INPUT),
    ctypes.c_int,
]
user32.SendInput.restype = wintypes.UINT
user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
user32.VkKeyScanW.restype = ctypes.c_short
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL


def _check_failsafe() -> None:
    point = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(point)):
        return
    if point.x <= 1 and point.y <= 1:
        raise FailSafeError("FAILSAFE")


VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
VK_MBUTTON = 0x04


def mouse_button_down() -> bool:
    """マウスのボタンが押されているか（実行中の利用者操作の検知用）。"""
    return any(
        user32.GetAsyncKeyState(vk) & 0x8000
        for vk in (VK_LBUTTON, VK_RBUTTON, VK_MBUTTON)
    )


def check_failsafe() -> None:
    """FAILSAFE 判定（公開 API）。"""
    _check_failsafe()


def _mouse_input(flags: int, *, dx: int = 0, dy: int = 0) -> INPUT:
    return INPUT(
        type=INPUT_MOUSE,
        mi=MOUSEINPUT(
            dx=dx,
            dy=dy,
            mouseData=0,
            dwFlags=flags,
            time=0,
            dwExtraInfo=ULONG_PTR(0),
        ),
    )


def _absolute_mouse_point(x: int, y: int) -> tuple[int, int]:
    """仮想画面上の座標を SendInput の 0〜65535 に換算する。"""
    from src.infra.image_match.win32_capture import virtual_screen_rect

    left, top, right, bottom = virtual_screen_rect()
    width = right - left
    height = bottom - top
    if width <= 1 or height <= 1:
        raise KeyboardError("画面サイズを取得できません")
    nx = round((int(x) - left) * 65535 / (width - 1))
    ny = round((int(y) - top) * 65535 / (height - 1))
    return max(0, min(65535, nx)), max(0, min(65535, ny))


def click_at(
    x: int,
    y: int,
    *,
    button: str = "left",
    double: bool = False,
) -> None:
    """指定座標をクリックする。button: left / right。"""
    _check_failsafe()
    nx, ny = _absolute_mouse_point(x, y)
    move = (
        MOUSEEVENTF_MOVE
        | MOUSEEVENTF_ABSOLUTE
        | MOUSEEVENTF_VIRTUALDESK
    )
    down = MOUSEEVENTF_LEFTDOWN if button == "left" else MOUSEEVENTF_RIGHTDOWN
    up = MOUSEEVENTF_LEFTUP if button == "left" else MOUSEEVENTF_RIGHTUP
    clicks = 2 if double else 1
    count = clicks * 2
    events = (INPUT * count)()
    for index in range(clicks):
        events[index * 2] = _mouse_input(move | down, dx=nx, dy=ny)
        events[index * 2 + 1] = _mouse_input(move | up, dx=nx, dy=ny)
    sent = user32.SendInput(count, events, ctypes.sizeof(INPUT))
    _finish_paired_send(sent, count, events, what="SendInput click failed")


def _keyboard_input(vk: int, *, key_up: bool = False, extended: bool = False) -> INPUT:
    flags = KEYEVENTF_EXTENDEDKEY if extended else 0
    if key_up:
        flags |= KEYEVENTF_KEYUP
    return INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(
            wVk=vk,
            wScan=0,
            dwFlags=flags,
            time=0,
            dwExtraInfo=ULONG_PTR(0),
        ),
    )


def _keyboard_input_hotkey(
    vk: int,
    *,
    key_up: bool = False,
    extended: bool = False,
    use_scancode: bool = False,
) -> INPUT:
    """OS ショートカット向けにスキャンコード付き INPUT を組み立てる。"""
    scan = int(user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)) & 0xFF
    flags = 0
    if use_scancode:
        flags |= KEYEVENTF_SCANCODE
    is_win = vk in WIN_EXTENDED_VKS
    if extended or is_win:
        flags |= KEYEVENTF_EXTENDEDKEY
    if key_up:
        flags |= KEYEVENTF_KEYUP
    return INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(
            wVk=0 if use_scancode else vk,
            wScan=scan if use_scancode else 0,
            dwFlags=flags,
            time=0,
            dwExtraInfo=ULONG_PTR(0),
        ),
    )


def _send_single_keyboard_event(event: INPUT) -> None:
    """INPUT 1 件を SendInput する。"""
    array = (INPUT * 1)(event)
    sent = user32.SendInput(1, array, ctypes.sizeof(INPUT))
    if sent != 1:
        err = ctypes.get_last_error()
        raise KeyboardError(f"SendInput failed (error={err})")


def _grant_foreground_permission() -> None:
    """同一プロセスから SetForegroundWindow できるよう許可を取る。"""
    pid = kernel32.GetCurrentProcessId()
    debug_log("keyboard.foreground.grant", pid=int(pid))
    user32.AllowSetForegroundWindow(pid)


def _is_vk_down(vk: int) -> bool:
    """物理キーが押されているか。

    RegisterHotKey がキーを消費すると GetAsyncKeyState は離れたと返す。
    その間も低レベルフックの記録が押下中なら、押されているものとして扱う。
    """
    if user32.GetAsyncKeyState(vk) & 0x8000:
        return True
    from src.infra.physical_keys import is_down

    return is_down(vk)


def physical_vks_for_trigger(modifiers: int, vk: int) -> list[int]:
    """開始ホットキーに対応する物理 VK 一覧。"""
    vks = list(STUCK_MODIFIER_VKS)
    if vk and vk not in vks:
        vks.append(vk)
    del modifiers
    seen: set[int] = set()
    ordered: list[int] = []
    for item in vks:
        if item in seen:
            continue
        seen.add(item)
        ordered.append(item)
    return ordered


def wait_for_physical_release(
    vks: list[int] | None = None,
    *,
    timeout_sec: float = HOTKEY_RELEASE_TIMEOUT_SEC,
) -> None:
    """開始ホットキー等が離されるまで待つ。

    Ctrl+Shift+I のまま [Win] を送ると Win+I（設定）になる。
    """
    keys = list(vks) if vks else list(STUCK_MODIFIER_VKS)
    if not keys:
        return
    deadline = time.monotonic() + max(0.0, timeout_sec)
    while time.monotonic() < deadline:
        if not any(_is_vk_down(vk) for vk in keys):
            time.sleep(HOTKEY_RELEASE_SETTLE_SEC)
            if not any(_is_vk_down(vk) for vk in keys):
                return
        time.sleep(HOTKEY_RELEASE_POLL_SEC)
    if any(_is_vk_down(vk) for vk in keys):
        debug_log(
            "keyboard.release.timeout",
            vks=keys,
            timeout_sec=timeout_sec,
        )
        from src.messages import KEY_STILL_HELD

        raise KeyboardError(KEY_STILL_HELD)


def _prepare_system_hotkey_focus() -> int | None:
    """Win 系 OS ショートカット向けにデスクトップへフォーカスを移す。"""
    from src.infra import win_window

    _grant_foreground_permission()
    previous = user32.GetForegroundWindow()
    debug_log("keyboard.system_hotkey.prepare", previous_hwnd=int(previous or 0))
    desktop = user32.FindWindowW("Progman", None)
    debug_log("keyboard.system_hotkey.desktop", desktop_hwnd=int(desktop or 0))
    if desktop:
        try:
            win_window.activate(desktop)
        except win_window.WindowError:
            user32.SetForegroundWindow(desktop)
        time.sleep(HOTKEY_PACED_INTERVAL_SEC)
    return previous


def _restore_foreground(hwnd: int | None) -> None:
    """以前の前面ウィンドウを復元する。"""
    from src.infra import win_window

    if not hwnd:
        return
    debug_log("keyboard.system_hotkey.restore.wait", seconds=SYSTEM_HOTKEY_POST_DELAY_SEC)
    time.sleep(SYSTEM_HOTKEY_POST_DELAY_SEC)
    _grant_foreground_permission()
    try:
        debug_log("keyboard.system_hotkey.restore.activate", hwnd=int(hwnd))
        win_window.activate(hwnd)
    except win_window.WindowError:
        debug_log("keyboard.system_hotkey.restore.setforeground", hwnd=int(hwnd))
        user32.SetForegroundWindow(hwnd)
    time.sleep(HOTKEY_PACED_INTERVAL_SEC)


def virtual_desktop_nav_direction(spec: str) -> str | None:
    """仮想デスクトップ移動の方向 (left/right)。該当しなければ None。"""
    parts = [part.strip().casefold() for part in spec.split("+") if part.strip()]
    if len(parts) < 3:
        return None
    key = parts[-1]
    mods = set(parts[:-1])
    if key not in ("left", "right"):
        return None
    if not {"win", "ctrl"}.issubset(mods):
        return None
    return key


def virtual_desktop_from_chord_token(token: str) -> tuple[str, int] | None:
    """chord:ctrl+win|right|right から VD 移動 (方向, 回数)。"""
    from src.infra.win_command import (
        WinCommandKind,
        plan_from_chord_token,
    )

    plan = plan_from_chord_token(token)
    if plan is None or plan.kind != WinCommandKind.VIRTUAL_DESKTOP:
        return None
    assert plan.vd_direction is not None
    return plan.vd_direction, plan.vd_count


def is_system_hotkey_chord_token(token: str) -> bool:
    """UI スレッド経由の特殊処理が必要なキー組み合わせトークンか。"""
    from src.services.input_router import requires_ui_thread_for_token

    return requires_ui_thread_for_token(token)


def is_virtual_desktop_nav_spec(spec: str) -> bool:
    """仮想デスクトップ移動 (Ctrl+Win+Left/Right) か。"""
    return virtual_desktop_nav_direction(spec) is not None


def is_system_hotkey_spec(spec: str) -> bool:
    """Win 修飾キーを含む OS ショートカットか。"""
    parts = [part.strip().casefold() for part in spec.split("+") if part.strip()]
    if len(parts) < 2:
        return False
    return "win" in parts[:-1]


def _finish_paired_send(
    sent: int,
    count: int,
    events: ctypes.Array[INPUT],
    *,
    what: str,
) -> None:
    """down/up の組が途中までしか入らなかったとき、押した側を離す。"""
    if sent == count:
        return
    err = ctypes.get_last_error()
    if sent % 2 == 1 and 0 <= sent < count:
        release = (INPUT * 1)(events[sent])
        user32.SendInput(1, release, ctypes.sizeof(INPUT))
    raise KeyboardError(f"{what} (error={err})")


def _send_vk(vk: int, *, extended: bool = False) -> None:
    _check_failsafe()
    events = (INPUT * 2)(
        _keyboard_input(vk, extended=extended),
        _keyboard_input(vk, key_up=True, extended=extended),
    )
    sent = user32.SendInput(2, events, ctypes.sizeof(INPUT))
    _finish_paired_send(
        sent,
        2,
        events,
        what=f"SendInput failed: vk={vk}",
    )


def _keyboard_input_unicode(code_unit: int, *, key_up: bool = False) -> INPUT:
    flags = KEYEVENTF_UNICODE
    if key_up:
        flags |= KEYEVENTF_KEYUP
    return INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(
            wVk=0,
            wScan=code_unit,
            dwFlags=flags,
            time=0,
            dwExtraInfo=ULONG_PTR(0),
        ),
    )


_UNICODE_CHUNK = 1


def _utf16_units(text: str) -> list[int]:
    """文字列を UTF-16 コードユニット列にする。"""
    encoded = text.encode("utf-16-le")
    return [
        encoded[index] | (encoded[index + 1] << 8)
        for index in range(0, len(encoded), 2)
    ]


def _chunk_utf16_units(units: list[int], size: int) -> list[list[int]]:
    """サロゲートペアの途中で切らない塊に分ける。"""
    chunks: list[list[int]] = []
    current: list[int] = []
    limit = max(1, size)
    for unit in units:
        current.append(unit)
        high_surrogate = 0xD800 <= unit <= 0xDBFF
        if len(current) >= limit and not high_surrogate:
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)
    return chunks


def _send_unicode_units(code_units: list[int]) -> None:
    """UTF-16 コードユニット列を 1 回の SendInput で送る。"""
    if not code_units:
        return
    count = len(code_units) * 2
    events = (INPUT * count)()
    for index, unit in enumerate(code_units):
        events[index * 2] = _keyboard_input_unicode(unit)
        events[index * 2 + 1] = _keyboard_input_unicode(unit, key_up=True)
    sent = user32.SendInput(count, events, ctypes.sizeof(INPUT))
    _finish_paired_send(
        sent,
        count,
        events,
        what="SendInput unicode failed",
    )


def _send_unicode_unit(code_unit: int) -> None:
    _send_unicode_units([code_unit])


def _char_step_delay_sec() -> float:
    """1 文字ごとの間隔（キー打鍵間隔）。"""
    from src.infra.hardware_keyboard import configured_step_delay_sec

    return configured_step_delay_sec()


def _press_between(between: str | None, delay: float) -> None:
    """1 文字ごとのキー（each=）を押し、キー打鍵間隔を空ける。"""
    if between is None:
        return
    _check_failsafe()
    press_token(between)
    if delay > 0:
        time.sleep(delay)


def _check_between_key(between: str | None) -> None:
    """each= のキーが押せるか、送り始める前に確かめる。"""
    if between is None:
        return
    if _resolve_key_vk(between) is None:
        raise KeyboardError(f"each= のキーを押せません: {between}")


def type_text(text: str, *, between: str | None = None) -> None:
    """Unicode 文字列を 1 文字ずつ送信する（送信モード type）。

    サロゲートペアは分割しない。文字と文字の間にキー打鍵間隔を空ける。
    1 文字 1 欄で入力のたびに次の欄へ移る UI（ワンタイムコード等）が、
    移動を終える前に次の文字を受け取って取りこぼさないようにするため。

    between: 1 文字ごとに押すキー（each=。例: tab）。最後の文字のあとには押さない。
    """
    if not text:
        return
    _check_between_key(between)
    chunks = _chunk_utf16_units(_utf16_units(text), _UNICODE_CHUNK)
    delay = _char_step_delay_sec()
    for index, chunk in enumerate(chunks):
        _check_failsafe()
        _send_unicode_units(chunk)
        if index < len(chunks) - 1:
            if delay > 0:
                time.sleep(delay)
            _press_between(between, delay)


# VkKeyScanW の上位バイト（必要な修飾キー）
_VKSCAN_SHIFT = 0x01
_VKSCAN_CTRL = 0x02
_VKSCAN_ALT = 0x04
_VKSCAN_UNSUPPORTED = 0x38  # Hankaku 等の特殊シフト状態


def _key_stroke_for_char(char: str) -> tuple[list[int], int] | None:
    """1 文字を (押したままにする修飾 VK, 文字キー VK) にする。打てなければ None。"""
    if char == "\n":
        return [], VK_RETURN
    if char == "\t":
        return [], VK_TAB
    if len(char) != 1 or ord(char) > 0xFFFF:
        return None
    result = int(user32.VkKeyScanW(char))
    if result == -1:
        return None
    vk = result & 0xFF
    shift_state = (result >> 8) & 0xFF
    if vk in (0, 0xFF) or shift_state & _VKSCAN_UNSUPPORTED:
        return None
    modifiers: list[int] = []
    if shift_state & _VKSCAN_CTRL:
        modifiers.append(VK_LCONTROL)
    if shift_state & _VKSCAN_ALT:
        modifiers.append(VK_LMENU)
    if shift_state & _VKSCAN_SHIFT:
        modifiers.append(VK_LSHIFT)
    return modifiers, vk


def plan_key_strokes(text: str) -> list[tuple[list[int], int]]:
    """文字列全体を打鍵列にする。打てない文字があれば 1 キーも送らずに失敗する。"""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    strokes: list[tuple[list[int], int]] = []
    for char in normalized:
        stroke = _key_stroke_for_char(char)
        if stroke is None:
            raise KeyboardError(
                f"キー入力（key）で打てない文字があります: {char!r}。"
                "type または paste を使ってください。",
            )
        strokes.append(stroke)
    return strokes


def type_keys(text: str, *, between: str | None = None) -> None:
    """文字列を、現在のキー配列の実キーで 1 文字ずつ打鍵する（送信モード key）。

    キーダウン／キーアップで入力を判定する欄（1 文字 1 欄のワンタイムコード、
    リモートデスクトップ、一部の Java / ゲーム等、Unicode 直接入力を受け付けない入力先）向け。
    IME がオンだと変換対象になるため、英数入力の状態で使う。
    """
    if not text:
        return
    from src.infra.hardware_keyboard import send_chord_hold

    strokes = plan_key_strokes(text)
    _check_between_key(between)
    delay = _char_step_delay_sec()
    for index, (modifiers, vk) in enumerate(strokes):
        _check_failsafe()
        # キーダウン・キーアップそれぞれの後にキー打鍵間隔を空ける。
        send_chord_hold(modifiers, [vk], step_delay_sec=delay)
        if index < len(strokes) - 1:
            # 欄が自動で次へ移らない 1 文字 1 欄の UI 向けに、文字の間でキーを押す。
            _press_between(between, delay)


def press_token(token: str) -> None:
    """トークン名に対応するキーを 1 回押す。"""
    from src.domain.nav_parse import key_token_base

    token = key_token_base(token)
    lowered = token.lower()
    if lowered == "win":
        from src.infra.win_key import press_win_key

        debug_log("keyboard.press_token.win")
        _check_failsafe()
        press_win_key()
        return
    vk = TOKEN_TO_VK.get(lowered)
    if vk is None:
        if len(token) == 1 and token.isascii() and token.isalnum():
            vk = ord(token.upper())
        elif re.fullmatch(r"f\d{1,2}", token, re.IGNORECASE):
            number = int(token[1:])
            if 1 <= number <= 12:
                vk = VK_F1 + number - 1
    if vk is None:
        raise KeyboardError(f"キーが解決できません: {token}")
    extended = token.lower() in EXTENDED_KEYS
    _send_vk(vk, extended=extended)


def _resolve_key_vk(key: str) -> int | None:
    lowered = key.casefold()
    vk = TOKEN_TO_VK.get(lowered)
    if vk is not None:
        return vk
    if len(key) == 1 and key.isascii() and key.isalnum():
        return ord(key.upper())
    match = re.fullmatch(r"f(\d{1,2})", lowered)
    if match:
        number = int(match.group(1))
        if 1 <= number <= 12:
            return VK_F1 + number - 1
    return None


def _ordered_hotkey_modifiers(mod_names: list[str]) -> list[int]:
    """修飾キー VK を OS 向けの押下順で返す。"""
    mod_vks: list[int] = []
    for name in HOTKEY_MOD_PRESS_ORDER:
        if name not in mod_names:
            continue
        vk = HOTKEY_MOD_MAP.get(name)
        if vk is None or vk in mod_vks:
            continue
        mod_vks.append(vk)
    return mod_vks


def _resolve_hold_vks(hold_names: list[str]) -> list[int] | None:
    """長押しキー名から VK 列を返す。"""
    hold_vks: list[int] = []
    for name in hold_names:
        if name in HOTKEY_MOD_MAP:
            vk = HOTKEY_MOD_MAP[name]
        else:
            vk = _resolve_key_vk(name)
        if vk is None:
            return None
        if vk not in hold_vks:
            hold_vks.append(vk)
    return hold_vks


def _send_vk_hardware(
    vk: int,
    *,
    key_up: bool = False,
    extended: bool | None = None,
    on_event: Callable[[int, bool], None] | None = None,
) -> None:
    """ハードウェアレベル向けに VK 1 イベントを SendInput する。"""
    if extended is None:
        extended = vk in WIN_EXTENDED_VKS
    event = _keyboard_input_hotkey(vk, key_up=key_up, extended=extended)
    _send_single_keyboard_event(event)
    if on_event is not None:
        on_event(vk, key_up)


def press_chord(chord: KeyChord) -> None:
    """キー組み合わせをハードウェアレベル SendInput で送る。

    Win の特別扱い（スタート・配置 API・仮想デスクトップ）はしない。
    それは input_router / win_command が振り分ける。
    """
    from src.infra.hardware_keyboard import send_chord_from_names

    send_chord_from_names(list(chord.hold), list(chord.actions))


def press_chord_keys(hold: list[str], action_keys: list[str]) -> None:
    """押下キーとアクション列を、通常のトークン実行経路で送る。"""
    from src.domain.key_chord import KeyChordError, chord_token
    from src.services.input_router import execute_token

    try:
        token = chord_token(hold, action_keys)
    except KeyChordError as exc:
        raise KeyboardError(str(exc)) from exc
    execute_token(token)


def press_system_hotkey_token(
    token: str,
    *,
    restore_hwnd: int | None = None,
) -> None:
    """Win 系 OS ショートカットを入力先ウィンドウ付きで送信する。"""
    from src.services.input_router import RouterContext, execute_token

    execute_token(
        token,
        RouterContext(restore_hwnd=restore_hwnd, target_hwnd=restore_hwnd),
    )


def press_nav_token(token: str) -> None:
    """遷移トークン（キー / ホットキー / 文字列）を送信する。"""
    from src.services.input_router import execute_token

    execute_token(token)


def press_tokens(tokens: list[str]) -> None:
    """トークン列を連続送信する。"""
    for token in tokens:
        press_token(token)


def hotkey_ctrl_v() -> None:
    """Ctrl+V を送信する。"""
    from src.infra.hardware_keyboard import send_chord_from_names

    send_chord_from_names(["ctrl"], ["v"])
