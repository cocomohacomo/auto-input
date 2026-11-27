"""テスト中の実行ログを一時フォルダへ出す。"""

import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

_LOG_DIR = Path(tempfile.mkdtemp(prefix="auto-input-log-"))
os.environ.setdefault("AUTO_INPUT_LOG", str(_LOG_DIR / "Auto-Input.log"))

_TK_CONSTRUCTOR = tk.Tk


def _test_tk(*args: object, **kwargs: object) -> tk.Tk:
    """Tk が使えない環境では実ウィジェットのテストをスキップする。"""
    try:
        return _TK_CONSTRUCTOR(*args, **kwargs)
    except tk.TclError as exc:
        raise unittest.SkipTest(
            f"Tk ランタイムを初期化できません: {exc}",
        ) from exc


tk.Tk = _test_tk  # type: ignore[misc]
