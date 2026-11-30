"""アプリのアイコン（タイトルバー・タスクバー・サブウィンドウ）を設定する。

アイコンの元は assets/（tools/make_icon.py で作る）。exe では同梱したものを使う。
"""

from __future__ import annotations

import sys
import tkinter as tk

from src.infra.debug_log import debug_log
from src.paths import resource_path

ICON_ICO = "assets/app.ico"
ICON_PNGS = ("assets/app.png", "assets/app_32.png")
# タスクバーで python.exe ではなく Auto-Input としてまとめるための識別名（Windows）
APP_USER_MODEL_ID = "AutoInput.App"


def set_app_user_model_id() -> None:
    """開発時（python main.py）でもタスクバーに Auto-Input のアイコンを出す。Windows 以外は何もしない。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError) as exc:
        debug_log("gui.icon.app_id_failed", error=repr(exc))


def apply_app_icon(root: tk.Tk) -> list[tk.PhotoImage]:
    """root とこのあと開く全ウィンドウにアイコンを付ける。

    Windows は .ico（各サイズ入り）を既定アイコンにし、ほかは PNG を使う。
    戻り値の画像は呼び出し元で保持する（捨てるとアイコンが消える）。
    """
    images: list[tk.PhotoImage] = []
    ico = resource_path(ICON_ICO)
    if sys.platform == "win32" and ico.is_file():
        try:
            root.iconbitmap(default=str(ico))
            return images
        except tk.TclError as exc:
            debug_log("gui.icon.ico_failed", error=repr(exc))
    try:
        for name in ICON_PNGS:
            path = resource_path(name)
            if path.is_file():
                images.append(tk.PhotoImage(master=root, file=str(path)))
        if images:
            root.iconphoto(True, *images)
    except tk.TclError as exc:
        debug_log("gui.icon.png_failed", error=repr(exc))
        images.clear()
    return images
