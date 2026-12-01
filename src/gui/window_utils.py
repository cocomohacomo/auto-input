"""サブウィンドウ配置ユーティリティ。"""

from __future__ import annotations

import threading
import time
import tkinter as tk

# データファイル選択など、共通ダイアログの既定サイズ（大きすぎる OS 既定を抑える）。
FILE_DIALOG_WIDTH = 720
FILE_DIALOG_HEIGHT = 480


def center_toplevel(
    window: tk.Misc,
    *,
    width: int | None = None,
    height: int | None = None,
) -> None:
    """Toplevel を画面中央に配置する。"""
    window.update_idletasks()
    w = width if width is not None else window.winfo_width()
    h = height if height is not None else window.winfo_height()
    if w <= 1:
        w = window.winfo_reqwidth()
    if h <= 1:
        h = window.winfo_reqheight()
    sw = window.winfo_screenwidth()
    sh = window.winfo_screenheight()
    x = max(0, (sw - w) // 2)
    y = max(0, (sh - h) // 2)
    window.geometry(f"{w}x{h}+{x}+{y}")


def shrink_open_file_dialog(
    *,
    title: str,
    width: int = FILE_DIALOG_WIDTH,
    height: int = FILE_DIALOG_HEIGHT,
    timeout_sec: float = 4.0,
) -> None:
    """表示中の「ファイルを開く」ダイアログを適当な大きさへ縮小する（Windows）。

    askopenfilename はモーダルだが、別スレッドから枚挙して SetWindowPos する。
    """
    thread = threading.Thread(
        target=_shrink_open_file_dialog_worker,
        kwargs={
            "title": title,
            "width": width,
            "height": height,
            "timeout_sec": timeout_sec,
        },
        daemon=True,
        name="shrink-file-dialog",
    )
    thread.start()


def _shrink_open_file_dialog_worker(
    *,
    title: str,
    width: int,
    height: int,
    timeout_sec: float,
) -> None:
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    # 64bit 版でウィンドウハンドルが切り詰められないよう、この WinDLL でも型を宣言する。
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010
    found = threading.Event()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_proc(hwnd, _lparam):  # type: ignore[misc]
        if not user32.IsWindowVisible(hwnd):
            return True
        length = int(user32.GetWindowTextLengthW(hwnd) or 0)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if buf.value != title:
            return True
        class_buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, class_buf, 64)
        # 旧来の共通ダイアログ (#32770) と新 UI の両方を対象にする。
        if class_buf.value not in {"#32770", "CabinetWClass", "XamlExplorerHostIslandWindow"}:
            # タイトル一致を優先し、クラスが未知でもリサイズする。
            pass
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        left, top = int(rect.left), int(rect.top)
        user32.SetWindowPos(
            hwnd,
            0,
            left,
            top,
            int(width),
            int(height),
            SWP_NOZORDER | SWP_NOACTIVATE,
        )
        found.set()
        return False

    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline and not found.is_set():
        user32.EnumWindows(enum_proc, 0)
        if not found.is_set():
            time.sleep(0.05)
