"""シナリオ・データファイルの読み込みを裏で行い、画面を止めずに進み具合を出す。"""

from __future__ import annotations

import json
import pathlib
import queue
import tempfile
import threading
import time
import tkinter as tk
import unittest
from collections.abc import Callable
from unittest.mock import patch

from src.messages import DATA_LOADING, RUN_BLOCKED_LOADING, SCENARIO_LOADING


def _write_csv(folder: pathlib.Path, name: str = "data.csv", rows: int = 3) -> pathlib.Path:
    path = folder / name
    path.write_text("名前,番号\n" + "".join(f"人{i},{i}\n" for i in range(rows)), encoding="utf-8")
    return path


class _QueueRunner:
    """画面スレッドの代わり: 渡された処理をためておき、テストが順に実行する。"""

    def __init__(self) -> None:
        self.tasks: queue.Queue[Callable[[], None]] = queue.Queue()

    def __call__(self, callback: Callable[[], None]) -> None:
        self.tasks.put(callback)

    def drain_until(self, condition: Callable[[], bool], timeout: float = 5) -> None:
        deadline = time.monotonic() + timeout
        while not condition():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError("終わらない")
            try:
                self.tasks.get(timeout=min(0.05, remaining))()
            except queue.Empty:
                continue


class TestControllerBackgroundLoad(unittest.TestCase):
    def setUp(self) -> None:
        from src.app_controller import AppController
        from src.infra import setting_store

        self.folder = pathlib.Path(tempfile.mkdtemp())
        self._config = patch.object(setting_store, "config_path", return_value=self.folder / "config.json")
        self._config.start()
        setting_store.reset_cache()
        self.controller = AppController()
        self.runner = _QueueRunner()
        self.controller.set_main_thread_runner(self.runner)
        self.controller.state.commands = ["[Table:1]"]
        self.controller._recalc_scope()

    def tearDown(self) -> None:
        from src.infra import setting_store

        self.controller.shutdown(skip_save=True)
        self._config.stop()
        setting_store.reset_cache()

    def test_load_runs_in_background_and_blocks_start_meanwhile(self) -> None:
        path = _write_csv(self.folder)
        gate = threading.Event()
        from src.controller import data_session

        real = data_session.read_data

        def slow_read(target: str):  # noqa: ANN202 - read_data と同じ
            gate.wait(5)
            return real(target)

        results: list[str | None] = []
        with patch.object(data_session, "read_data", side_effect=slow_read):
            self.controller.load_data_async(str(path), results.append)
            # 読み終わる前に戻り、読み込み中と分かる表示を出す。開始はできない。
            self.assertIn(DATA_LOADING, self.controller.state.busy_message)
            self.assertIn("data.csv", self.controller.state.busy_message)
            self.assertEqual(self.controller.input_block_reason(), RUN_BLOCKED_LOADING)
            self.assertIsNone(self.controller.state.excel)
            gate.set()
            self.runner.drain_until(lambda: bool(results))
        self.assertEqual(results, [None])
        self.assertEqual(self.controller.state.busy_message, "")
        assert self.controller.state.excel is not None
        self.assertEqual(self.controller.state.excel.rows[0], ["人0", "0"])
        self.assertNotEqual(self.controller.input_block_reason(), RUN_BLOCKED_LOADING)

    def test_newer_load_wins_and_older_result_is_closed(self) -> None:
        """起動時の読み直しの最中にシナリオを開いたときなど、読み込みが重なった場合。"""
        first = _write_csv(self.folder, "first.csv")
        second = _write_csv(self.folder, "second.csv", rows=5)
        release_first = threading.Event()
        from src.controller import data_session

        real = data_session.read_data
        opened: dict[str, object] = {}

        def read(target: str):  # noqa: ANN202 - read_data と同じ
            if target.endswith("first.csv"):
                release_first.wait(5)
            data = real(target)
            opened[pathlib.Path(target).name] = data
            return data

        results: list[tuple[str, str | None]] = []
        with patch.object(data_session, "read_data", side_effect=read):
            self.controller.load_data_async(str(first), lambda err: results.append(("first", err)))
            self.controller.load_data_async(str(second), lambda err: results.append(("second", err)))
            self.runner.drain_until(lambda: ("second", None) in results)
            release_first.set()
            self.runner.drain_until(lambda: "first.csv" in opened and self.controller.state.busy_message == "")
            # 先に始めた読み込みの結果が、後から画面を上書きしない。
            deadline = time.monotonic() + 0.3
            while time.monotonic() < deadline:
                try:
                    self.runner.tasks.get(timeout=0.05)()
                except queue.Empty:
                    pass
        # 先の読み込みを待っていた側にも、後の読み込みの結果を 1 回だけ知らせる（待ちぼうけにしない）。
        self.assertEqual(sorted(results), [("first", None), ("second", None)])
        assert self.controller.state.excel is not None
        self.assertEqual(len(self.controller.state.excel.rows), 5)
        self.assertTrue(self.controller.state.excel_path.endswith("second.csv"))
        stale = opened["first.csv"]
        with self.assertRaises(ValueError):
            len(stale.rows)  # type: ignore[attr-defined] - 閉じた CsvRowStore

    def test_unreadable_file_reports_error_and_clears_busy(self) -> None:
        results: list[str | None] = []
        self.controller.load_data_async(str(self.folder / "missing.csv"), results.append)
        self.runner.drain_until(lambda: bool(results))
        self.assertTrue(results[0])
        self.assertEqual(self.controller.state.busy_message, "")
        self.assertIsNone(self.controller.state.excel)

    def test_without_screen_load_is_done_in_place(self) -> None:
        self.controller._main_thread_runner = None
        path = _write_csv(self.folder)
        results: list[str | None] = []
        self.controller.load_data_async(str(path), results.append)
        self.assertEqual(results, [None])
        self.assertIsNotNone(self.controller.state.excel)


class TestCooperativeReading(unittest.TestCase):
    def test_gc_is_paused_while_reading_and_restored_after_overlaps(self) -> None:
        import gc

        from src.infra.cooperative import gc_paused

        self.assertTrue(gc.isenabled())
        with gc_paused():
            self.assertFalse(gc.isenabled())
            with gc_paused():
                self.assertFalse(gc.isenabled())
            self.assertFalse(gc.isenabled(), "重なった読み込みが終わるまで止めたまま")
        self.assertTrue(gc.isenabled())
        gc.disable()
        try:
            with gc_paused():
                pass
            self.assertFalse(gc.isenabled(), "もともと止めていたら、勝手に動かさない")
        finally:
            gc.enable()

    def test_read_data_pauses_gc_and_restores_it_on_error(self) -> None:
        import gc

        from src.services import data_reader

        seen: list[bool] = []
        with patch.object(data_reader, "read_csv", side_effect=lambda _p: seen.append(gc.isenabled()) or 1/0):
            with self.assertRaises(ZeroDivisionError):
                data_reader.read_data("x.csv")
        self.assertEqual(seen, [False])
        self.assertTrue(gc.isenabled())


class TestBusyOverlay(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tk.Tk()
        self.root.geometry("600x400+0+0")
        self.root.update()

    def tearDown(self) -> None:
        self.root.destroy()

    def pump_for(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)

    def test_shows_message_bar_and_elapsed_then_hides(self) -> None:
        from src.gui.busy_overlay import SHOW_DELAY_MS, BusyOverlay

        overlay = BusyOverlay(self.root)
        overlay.sync(f"{DATA_LOADING}: big.xlsx")
        self.assertEqual(str(self.root.cget("cursor")), "watch")
        self.pump_for(SHOW_DELAY_MS / 1000 + 0.2)
        self.assertTrue(overlay.is_visible)
        window = overlay._window
        assert window is not None and overlay._label is not None and overlay._elapsed is not None
        self.assertIn("big.xlsx", str(overlay._label.cget("text")))
        self.assertIn("経過", str(overlay._elapsed.cget("text")))
        self.assertEqual(str(overlay._bar.cget("mode")), "indeterminate")  # type: ignore[union-attr]
        overlay.sync(f"{SCENARIO_LOADING}: next.json")
        self.assertIn("next.json", str(overlay._label.cget("text")))
        overlay.sync("")
        self.assertFalse(overlay.is_visible)
        self.assertFalse(window.winfo_exists())
        self.assertEqual(str(self.root.cget("cursor")), "")

    def test_quick_task_does_not_flash_a_window(self) -> None:
        from src.gui.busy_overlay import BusyOverlay

        overlay = BusyOverlay(self.root)
        overlay.sync(DATA_LOADING)
        self.root.update()
        overlay.sync("")
        self.pump_for(0.3)
        self.assertFalse(overlay.is_visible)


class TestScenarioOpenDoesNotFreeze(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.root = tk.Tk()
        self.root.geometry("1000x650+0+0")
        self._config = patch(
            "src.infra.setting_store.config_path",
            return_value=self.folder / "config.json",
        )
        self._config.start()
        from src.infra import setting_store

        setting_store.reset_cache()
        from src.gui.app import AutoInputApp

        self.app = AutoInputApp(self.root)
        self.controller = self.app.controller
        for _ in range(6):
            self.root.update()

    def tearDown(self) -> None:
        self.controller.shutdown(skip_save=True)
        self.root.destroy()
        self._config.stop()

    def _scenario_with_data(self) -> pathlib.Path:
        data = _write_csv(self.folder)
        from src.infra import setting_store

        payload = json.loads(setting_store.scenario_json_text())
        payload["flows"] = [{"label": "", "command": "[Table:1],[Tab]"}]
        payload["data_file"] = str(data)
        payload["data_folder"] = str(self.folder)
        path = self.folder / "scenario.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def test_slow_data_file_keeps_screen_responsive_and_shows_progress(self) -> None:
        path = self._scenario_with_data()
        from src.controller import data_session

        real = data_session.read_data

        def slow_read(target: str):  # noqa: ANN202 - read_data と同じ
            time.sleep(0.8)
            return real(target)

        with patch.object(data_session, "read_data", side_effect=slow_read), patch(
            "src.gui.app_dialogs.messagebox.showinfo"
        ) as shown:
            started = time.monotonic()
            self.app._open_scenario_path(str(path), self.root)
            self.assertLess(time.monotonic() - started, 0.3, "読み込みの終わりを画面スレッドで待たない")
            seen_overlay = False
            seen_data_message = False
            ticks = 0
            deadline = time.monotonic() + 10
            while not shown.called and time.monotonic() < deadline:
                self.root.update()
                ticks += 1
                seen_overlay = seen_overlay or self.app._busy_overlay.is_visible
                seen_data_message = seen_data_message or DATA_LOADING in self.controller.state.busy_message
                if self.controller.state.busy_message:
                    self.assertTrue(self.app._grid_edit_blocked(), "読み込み中は編集できない")
                time.sleep(0.01)
        shown.assert_called_once()
        self.assertIn("シナリオを読み込みました", shown.call_args.args[1])
        self.assertTrue(seen_overlay, "進み具合の窓を出す")
        self.assertTrue(seen_data_message)
        self.assertGreater(ticks, 20, "読み込み中も画面が動いている")
        self.assertFalse(self.app._busy_overlay.is_visible)
        self.assertEqual(self.controller.state.commands[0], "[Table:1],[Tab]")
        assert self.controller.state.excel is not None
        self.assertEqual(self.controller.state.excel.rows[0], ["人0", "0"])

    def test_missing_data_file_is_reported_with_the_scenario_result(self) -> None:
        path = self._scenario_with_data()
        (self.folder / "data.csv").unlink()
        with patch("src.gui.app_dialogs.messagebox.showwarning") as warned:
            self.app._open_scenario_path(str(path), self.root)
            deadline = time.monotonic() + 10
            while not warned.called and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
        warned.assert_called_once()
        self.assertIn("データファイルは読み込めませんでした", warned.call_args.args[1])
        self.assertEqual(self.controller.state.commands[0], "[Table:1],[Tab]", "シナリオは読み込む")


if __name__ == "__main__":
    unittest.main()
