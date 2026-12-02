"""アプリ本体フォルダと、設定・ログを置くフォルダの解決。

設定（config.json）・実行ログ（Auto-Input.log）・エラー時の画面（errors フォルダ）は
「データフォルダ」に置く:
  - exe で動くとき: %APPDATA%\\Auto-Input（Program Files など書き込めない場所に置いても動く）
  - ポータブルモード: exe と同じフォルダに portable.txt があれば、exe と同じフォルダ
  - 開発時（main.py から起動）: リポジトリ直下（従来どおり）
  - AUTO_INPUT_DATA_DIR が指定されていれば、そのフォルダ
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "Auto-Input"
# exe と同じフォルダにこのファイルがあれば、設定とログを exe の隣に置く（USB メモリなどで持ち歩く用）。
PORTABLE_MARKER = "portable.txt"
# 旧版（v2.8.x 以前）が exe の隣に置いていたもの。データフォルダへ移すときに写す。
LEGACY_DATA_FILES = ("config.json",)

# 製品／リリース版。config.json のスキーマ version（3）とは別。
APP_VERSION = "2.9.0"


def app_dir() -> Path:
    """exe または main.py と同階層のディレクトリを返す。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parents[1]


def resource_path(relative: str) -> Path:
    """同梱した資源（アイコンなど）のパス。exe では展開先（_MEIPASS）、開発時はリポジトリ直下。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parents[1] / relative


def is_portable() -> bool:
    """設定とログを exe と同じフォルダに置くか。開発時は常に True。"""
    if not getattr(sys, "frozen", False):
        return True
    return (app_dir() / PORTABLE_MARKER).is_file()


def _roaming_dir() -> Path | None:
    appdata = os.environ.get("APPDATA", "").strip()
    if not appdata:
        return None
    return Path(appdata) / APP_NAME


def data_dir() -> Path:
    """設定・ログ・エラー画面を置くフォルダ（作成はしない）。"""
    override = os.environ.get("AUTO_INPUT_DATA_DIR", "").strip()
    if override:
        return Path(override)
    if is_portable():
        return app_dir()
    return _roaming_dir() or app_dir()


def config_path() -> Path:
    """config.json のフルパス。"""
    return data_dir() / "config.json"


def migrate_legacy_data() -> list[str]:
    """旧版が exe の隣に置いた config.json を、まだ無ければデータフォルダへ写す。

    元のファイルは消さない（旧版の exe に戻しても動くように）。写したファイル名を返す。
    写せなかったときは何もしない（起動は続け、データフォルダ側で初期設定から始まる）。
    """
    target = data_dir()
    source = app_dir()
    if target == source:
        return []
    copied: list[str] = []
    for name in LEGACY_DATA_FILES:
        old = source / name
        new = target / name
        try:
            if new.exists() or not old.is_file():
                continue
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old, new)
        except OSError:
            continue
        copied.append(name)
    return copied


