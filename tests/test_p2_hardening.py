"""P2 防御的ログ追加の回帰テスト。"""

from __future__ import annotations

import tkinter as tk
import unittest
from unittest.mock import MagicMock, patch

from src.gui.app import AutoInputApp
from src.infra import physical_keys
from src.infra.debug_log import debug_log
from src.infra.image_click import _close_image


class TestGuiFailureLogging(unittest.TestCase):
    """破棄後の TclError をデバッグログへ残す。"""

    def test_ui_alive_logs_tcl_error(self) -> None:
        app = AutoInputApp.__new__(AutoInputApp)
        app._closed = False
        app.root = MagicMock()
        app.root.winfo_exists.side_effect = tk.TclError("destroyed")

        with patch("src.gui.app.debug_log") as log:
            self.assertFalse(app._ui_alive())

        log.assert_called_once()
        self.assertEqual(log.call_args.args[0], "gui.app.ui_alive_failed")


class TestResourceFailureLogging(unittest.TestCase):
    """画像解放とフック登録の失敗を記録する。"""

    def test_close_image_logs_failure(self) -> None:
        image = MagicMock()
        image.close.side_effect = OSError("close failed")

        with patch("src.infra.image_click.debug_log") as log:
            _close_image(image)

        log.assert_called_once()
        self.assertEqual(
            log.call_args.args[0],
            "image_click.image_close_failed",
        )

    def test_install_hook_logs_callback_creation_failure(self) -> None:
        physical_keys._hook = None
        with (
            patch.object(
                physical_keys,
                "HOOKPROC",
                side_effect=OSError("hook failed"),
            ),
            patch.object(physical_keys, "write_exception") as log,
        ):
            self.assertFalse(physical_keys.install_hook())

        # 既定のログ段階（情報）でも残るよう、警告として書く。
        log.assert_called_once()
        self.assertEqual(log.call_args.args[:2], ("warning", "physical_keys.install_hook_failed"))


class TestDebugLogSinkFailures(unittest.TestCase):
    """補助出力失敗も実行ログへ記録する。"""

    def test_stdout_failure_is_recorded(self) -> None:
        with (
            patch.dict(
                "os.environ",
                {"AUTO_INPUT_DEBUG": "1"},
                clear=False,
            ),
            patch("builtins.print", side_effect=OSError("stdout failed")),
            patch("src.infra.app_log.write") as write,
        ):
            debug_log("sample")

        events = [call.args[1] for call in write.call_args_list]
        self.assertIn("sample", events)
        self.assertIn("debug_log.stdout_write_failed", events)


if __name__ == "__main__":
    unittest.main()
