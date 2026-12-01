"""アクセス権が無い・ネットワークが切れている場所でも例外にしない、ファイルの有無の確認。

`Path.exists()` / `is_file()` / `is_dir()` は「無い」ときは False を返すが、
アクセス拒否（PermissionError）やネットワークのエラーでは例外を投げる。
画面の操作の途中でこれが起きると、ボタンを押しても何も起きなくなるので、ここで False にする。
"""

from __future__ import annotations

import os
from pathlib import Path

from src.infra.debug_log import debug_log


def _check(kind: str, path: str | Path) -> bool:
    try:
        target = Path(path)
        if kind == "file":
            return target.is_file()
        if kind == "dir":
            return target.is_dir()
        return target.exists()
    except (OSError, ValueError) as exc:
        debug_log("fs_safe.unreachable", kind=kind, path=str(path), error=repr(exc))
        return False


def exists(path: str | Path) -> bool:
    """在るか。確かめられないときは False。"""
    return _check("exists", path)


def is_file(path: str | Path) -> bool:
    """ファイルが在るか。確かめられないときは False。"""
    return _check("file", path)


def is_dir(path: str | Path) -> bool:
    """フォルダが在るか。確かめられないときは False。"""
    return _check("dir", path)


def can_list_dir(path: str | Path) -> bool:
    """フォルダの中を見られるか（在っても、アクセス権が無ければ False）。

    Windows ではフォルダ自体の情報は取れても、中の一覧は拒否されることがある。
    ファイル選択の開始フォルダにすると、ダイアログが開かない・エラーになる。
    """
    try:
        with os.scandir(path) as entries:
            next(entries, None)
        return True
    except (OSError, ValueError) as exc:
        debug_log("fs_safe.cannot_list", path=str(path), error=repr(exc))
        return False


def access_error_reason(exc: BaseException) -> str | None:
    """アクセス権・ほかのアプリの使用中が原因のエラーなら、利用者向けの理由。違えば None。

    Windows では、ほかのアプリが開いているファイル（共有違反）も PermissionError になる。
    """
    if not isinstance(exc, OSError):
        return None
    winerror = getattr(exc, "winerror", None)
    if winerror in (32, 33):
        return "ほかのアプリがファイルを使用中です。閉じてからもう一度試してください"
    if isinstance(exc, PermissionError) or winerror == 5:
        return "このファイルまたはフォルダへのアクセス権がありません。権限のある場所へコピーするか、管理者に確認してください"
    return None
