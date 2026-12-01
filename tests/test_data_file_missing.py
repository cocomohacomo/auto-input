"""設定に残ったデータファイルが見つからないときも、ファイル選択を開ける（v2.8.3）。"""

from __future__ import annotations

import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from src.gui.data_panel import DataPanel


class TestDataFileMissing(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.path = str(self.base / "gone" / "deeper" / "data.csv")
        self.loaded = False
        self.loads: list[str] = []
        self.panel = DataPanel(
            self.root,
            data_folder=str(self.base / "gone" / "deeper"),
            on_load=lambda p: self.loads.append(p),
            on_clear=lambda: None,
            on_prev=lambda: None,
            on_next=lambda: None,
            on_first=lambda: None,
            on_last=lambda: None,
            table_preview=lambda: [],
            row_label_text=lambda: "行: -",
            excel_path=lambda: self.path,
            is_blocked=lambda: False,
            can_navigate_rows=lambda: False,
            view_mode=lambda: "table",
            set_view_mode=lambda _v: None,
            sheet_names=lambda: [],
            current_sheet=lambda: "",
            set_current_sheet=lambda _n: None,
            sheet_grid=lambda: None,
            data_loaded=lambda: self.loaded,
        )
        self.panel.grid(row=0, column=0)
        self.panel.set_data_folder(str(self.base / "gone" / "deeper"))

    def tearDown(self) -> None:
        self.root.destroy()
        self.tmp.cleanup()

    def _browse(self, **ask_kwargs):
        with patch("src.gui.window_utils.shrink_open_file_dialog"), patch(
            "src.gui.data_panel.filedialog.askopenfilename", **ask_kwargs
        ) as ask:
            self.panel._browse()
        return ask

    def test_starts_in_nearest_existing_folder(self) -> None:
        ask = self._browse(return_value="")
        self.assertEqual(ask.call_args.kwargs["initialdir"], str(self.base))

    def test_unreachable_folder_does_not_block_dialog(self) -> None:
        # アクセス拒否・ネットワーク切断などで is_dir が例外を投げても、ダイアログは開く。
        with patch("pathlib.Path.is_dir", side_effect=PermissionError(13, "denied")):
            ask = self._browse(return_value="")
        self.assertTrue(ask.called)
        self.assertNotIn("initialdir", ask.call_args.kwargs)

    def test_retries_without_initialdir_when_dialog_rejects_it(self) -> None:
        ask = self._browse(side_effect=[tk.TclError("bad dir"), "C:/data.csv"])
        self.assertEqual(ask.call_count, 2)
        self.assertNotIn("initialdir", ask.call_args.kwargs)
        self.assertEqual(self.loads, ["C:/data.csv"])

    def test_dialog_failure_is_shown_not_swallowed(self) -> None:
        with patch("src.gui.data_panel.messagebox.showerror") as shown:
            self._browse(side_effect=RuntimeError("boom"))
        self.assertTrue(shown.called)
        self.assertIn("boom", shown.call_args.args[1])

    def test_missing_file_is_shown_with_hint(self) -> None:
        self.panel.refresh(busy=False)
        self.assertIn("読み込めません", self.panel.file_status_label.cget("text"))
        self.assertIn("見つからない", self.panel.empty_hint.cget("text"))
        self.assertTrue(self.panel.empty_hint.winfo_manager())
        self.loaded = True
        self.panel.refresh(busy=False)
        self.assertEqual(self.panel.file_status_label.cget("text"), "data.csv")
        self.assertFalse(self.panel.empty_hint.winfo_manager())


class TestAppStartsWithMissingDataFile(unittest.TestCase):
    """起動時に設定のデータファイルが無くても、ボタンからファイル選択が開く。"""

    def test_file_button_opens_dialog(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            cfg.write_text(
                json.dumps(
                    {
                        "version": 3,
                        "data_file": str(Path(tmp) / "nope" / "data.csv"),
                        "data_folder": str(Path(tmp) / "nope"),
                        "flows": [{"command": "[Table:1]"}],
                    }
                ),
                encoding="utf-8",
            )
            with patch("src.infra.setting_store.config_path", return_value=cfg):
                from src.gui.app import AutoInputApp

                root = tk.Tk()
                root.withdraw()
                app = None
                try:
                    app = AutoInputApp(root)
                    for _ in range(5):
                        root.update()
                    self.assertIn("読み込めません", app.data_panel.file_status_label.cget("text"))
                    with patch("src.gui.window_utils.shrink_open_file_dialog"), patch(
                        "src.gui.data_panel.filedialog.askopenfilename", return_value=""
                    ) as ask:
                        app.data_panel.file_btn.invoke()
                    self.assertEqual(ask.call_args.kwargs["initialdir"], tmp)
                    # 想定外のエラーは黙って消さず、ステータスバーに出す。
                    app._report_callback_exception(RuntimeError, RuntimeError("x"), None)
                    self.assertIn("エラー", app.controller.state.status_message)
                finally:
                    # 画面を閉じるだけではホットキー監視が残り、後のテストの登録が失敗する。
                    if app is not None:
                        app.controller.shutdown(skip_save=True)
                    root.destroy()


if __name__ == "__main__":
    unittest.main()
