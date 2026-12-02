"""アプリ本体フォルダの解決。"""

from __future__ import annotations

import sys
from pathlib import Path

# 製品／リリース版。config.json のスキーマ version（3）とは別。
APP_VERSION = "2.8.6"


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


def config_path() -> Path:
    """config.json のフルパス。"""
    return app_dir() / "config.json"


