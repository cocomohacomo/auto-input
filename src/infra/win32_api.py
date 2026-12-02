"""Win32 API の読み込みと関数の型宣言（ここ 1 か所にまとめる）。

`ctypes.WinDLL("user32")` は呼ぶたびに別のオブジェクトになり、型宣言（argtypes / restype）も
オブジェクトごとに要る。宣言の無いモジュールでは、64bit 版のウィンドウハンドルやポインタが
int に切り詰められる不具合が繰り返し起きた。DLL はここで 1 回だけ読み、使う関数の型をすべて宣言して、
各モジュールはここから import する。

構造体・コールバック型も共有する（argtypes に書いた型と違うクラスを渡すと ctypes が拒否するため）。
ウィンドウハンドルを返す関数は、無いとき 0 ではなく None を返す。呼び出し側は `int(x or 0)` で受ける。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
imm32 = ctypes.WinDLL("imm32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

# --- 型 ---

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong
LRESULT = ctypes.c_ssize_t
RECT = wintypes.RECT
POINT = wintypes.POINT

# EnumWindows のコールバック。
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
# 低レベルキーボード・マウスフックのコールバック。
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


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


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def _declare(dll, name: str, argtypes: list | None, restype) -> None:  # noqa: ANN001 - ctypes の DLL
    function = getattr(dll, name)
    if argtypes is not None:
        function.argtypes = argtypes
    function.restype = restype


HWND = wintypes.HWND
_USER32: list[tuple[str, list | None, object]] = [
    # 入力
    ("SendInput", [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int], wintypes.UINT),
    ("MapVirtualKeyW", [wintypes.UINT, wintypes.UINT], wintypes.UINT),
    ("VkKeyScanW", [wintypes.WCHAR], ctypes.c_short),
    # ウィンドウ
    ("GetForegroundWindow", None, HWND),
    ("SetForegroundWindow", [HWND], wintypes.BOOL),
    ("GetAncestor", [HWND, wintypes.UINT], HWND),
    ("WindowFromPoint", [POINT], HWND),
    ("FindWindowW", [wintypes.LPCWSTR, wintypes.LPCWSTR], HWND),
    ("EnumWindows", [WNDENUMPROC, wintypes.LPARAM], wintypes.BOOL),
    ("IsWindow", [HWND], wintypes.BOOL),
    ("IsWindowVisible", [HWND], wintypes.BOOL),
    ("IsIconic", [HWND], wintypes.BOOL),
    ("IsZoomed", [HWND], wintypes.BOOL),
    ("ShowWindow", [HWND, ctypes.c_int], wintypes.BOOL),
    ("GetWindowRect", [HWND, ctypes.POINTER(RECT)], wintypes.BOOL),
    ("SetWindowPos", [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT], wintypes.BOOL),
    ("GetWindowTextLengthW", [HWND], ctypes.c_int),
    ("GetWindowTextW", [HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
    ("InternalGetWindowText", [HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
    ("GetClassNameW", [HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
    ("GetWindowThreadProcessId", [HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
    ("SendMessageW", [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.LPARAM),
    ("MonitorFromWindow", [HWND, wintypes.DWORD], wintypes.HMONITOR),
    ("GetMonitorInfoW", [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)], wintypes.BOOL),
    # クリップボード
    ("GetClipboardData", [wintypes.UINT], wintypes.HANDLE),
    ("SetClipboardData", [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE),
    # フック・メッセージ
    ("SetWindowsHookExW", [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD], ctypes.c_void_p),
    ("CallNextHookEx", [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM], LRESULT),
    ("UnhookWindowsHookEx", [ctypes.c_void_p], wintypes.BOOL),
    ("PostThreadMessageW", [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL),
    ("PeekMessageW", [ctypes.c_void_p, HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT], wintypes.BOOL),
    # 画面が出る前のエラー表示
    ("MessageBoxW", [HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT], ctypes.c_int),
]
_KERNEL32: list[tuple[str, list | None, object]] = [
    ("GlobalAlloc", [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL),
    ("GlobalFree", [wintypes.HGLOBAL], wintypes.HGLOBAL),
    ("GlobalLock", [wintypes.HGLOBAL], ctypes.c_void_p),
    ("GlobalUnlock", [wintypes.HGLOBAL], wintypes.BOOL),
    ("OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
    ("CloseHandle", [wintypes.HANDLE], wintypes.BOOL),
    (
        "QueryFullProcessImageNameW",
        [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)],
        wintypes.BOOL,
    ),
    # 二重起動の防止
    ("CreateMutexW", [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE),
    ("GetCurrentProcess", None, wintypes.HANDLE),
    ("GetCurrentProcessId", None, wintypes.DWORD),
]
_ADVAPI32: list[tuple[str, list | None, object]] = [
    # 入力先が管理者として動いているかを調べる
    ("OpenProcessToken", [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)], wintypes.BOOL),
    (
        "GetTokenInformation",
        [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)],
        wintypes.BOOL,
    ),
]
_IMM32: list[tuple[str, list | None, object]] = [
    ("ImmGetDefaultIMEWnd", [HWND], HWND),
]

for _dll, _table in ((user32, _USER32), (kernel32, _KERNEL32), (imm32, _IMM32), (advapi32, _ADVAPI32)):
    for _name, _args, _result in _table:
        _declare(_dll, _name, _args, _result)

# Windows 10 1607 より前には無い関数。在るときだけ宣言する。
_set_dpi_context = getattr(user32, "SetThreadDpiAwarenessContext", None)
if _set_dpi_context is not None:
    _set_dpi_context.argtypes = [ctypes.c_void_p]
    _set_dpi_context.restype = ctypes.c_void_p


def declared_functions() -> dict[str, list[str]]:
    """型を宣言した関数の一覧（テスト・点検用）。"""
    return {
        "user32": [name for name, _a, _r in _USER32],
        "kernel32": [name for name, _a, _r in _KERNEL32],
        "imm32": [name for name, _a, _r in _IMM32],
        "advapi32": [name for name, _a, _r in _ADVAPI32],
    }
