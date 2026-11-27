"""アプリ本体フォルダの解決。"""

from __future__ import annotations

import sys
from pathlib import Path

# 製品／リリース版。config.json のスキーマ version（3）とは別。
APP_VERSION = "2.6"


def app_dir() -> Path:
    """exe または main.py と同階層のディレクトリを返す。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parents[1]


def config_path() -> Path:
    """config.json のフルパス。"""
    return app_dir() / "config.json"


def legacy_setting_path() -> Path:
    """旧 setting.txt のフルパス（移行用）。"""
    return app_dir() / "setting.txt"


def legacy_recent_nav_path() -> Path:
    """旧 recent_nav.json のフルパス（移行用）。"""
    return app_dir() / "recent_nav.json"
