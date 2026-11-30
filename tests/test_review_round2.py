"""詳細コードレビュー（2 回目）で見つけた不具合の再発防止。"""

from __future__ import annotations

import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from src.domain.models import ExcelData, ExecutionContext
from src.services.input_engine import InputEngine


class TestWin32Declarations(unittest.TestCase):
    """A・B: 64bit 版で引数が切り詰められないよう、各モジュールで型を宣言している。"""

    def test_recorder_declares_hook_signatures(self) -> None:
        from src.infra import input_recorder

        self.assertEqual(len(input_recorder.user32.CallNextHookEx.argtypes), 4)
        self.assertEqual(len(input_recorder.user32.SetWindowsHookExW.argtypes), 4)
        self.assertIsNotNone(input_recorder.user32.PeekMessageW.argtypes)

    def test_actions_declare_ime_and_enum_signatures(self) -> None:
        from src.infra import win_actions

        self.assertEqual(len(win_actions.imm32.ImmGetDefaultIMEWnd.argtypes), 1)
        self.assertEqual(len(win_actions.user32.SendMessageW.argtypes), 4)
        self.assertEqual(len(win_actions.user32.EnumWindows.argtypes), 2)

    def test_run_program_keeps_arguments_as_written(self) -> None:
        from src.infra import win_actions

        with patch("src.infra.win_actions.subprocess.Popen") as popen:
            win_actions.run_program(r"C:\Program Files\app.exe", '/open "C:\\a b\\c.txt"')
        self.assertEqual(popen.call_args.args[0], '"C:\\Program Files\\app.exe" /open "C:\\a b\\c.txt"')


class TestRowEdgeInCrossFlowLoop(unittest.TestCase):
    """F: フローをまたぐ [LoopRows] の本体で行端に達したら、ループを抜けて続ける。"""

    def test_exits_loop_and_continues(self) -> None:
        from tests.test_v27_features import _run_engine

        context = ExecutionContext(image_templates={}, excel=ExcelData(headers=["a"], rows=[[f"r{i + 1}"] for i in range(5)]))
        outcome, keys, text, _ = _run_engine(["[LoopRows]", "[Table:1],[CurrentRowDown:2]", "[EndLoop]", "[Enter]"], context)
        self.assertEqual(text, ["r1", "r4"])
        self.assertEqual(keys, ["enter"])
        self.assertIn("complete", outcome)

    def test_row_edge_outside_loops_still_ends(self) -> None:
        from tests.test_v27_features import _run_engine

        context = ExecutionContext(image_templates={}, excel=ExcelData(headers=["a"], rows=[["r1"]]))
        outcome, keys, *_ = _run_engine(["[CurrentRowDown:1],[Tab]", "[Enter]"], context)
        self.assertEqual(keys, [])
        self.assertIn("ended", outcome)


class TestBatchWaitsForPreviousRun(unittest.TestCase):
    """C: 前の実行スレッドの後始末が終わるのを待ってから次の行を始める。"""

    def test_joins_engine_before_next_start(self) -> None:
        from tests.test_v27_features import _controller

        controller = _controller(rows=3)
        controller.state.commands = ["[Tab]"]
        controller._recalc_scope()
        controller.set_run_options(batch_mode=True)
        order: list[str] = []
        with patch.object(controller._engine, "join", side_effect=lambda timeout=None: order.append("join")), patch.object(
            controller, "start_input", side_effect=lambda: order.append("start")
        ):
            controller._continue_batch()
        self.assertEqual(order, ["join", "start"])


class TestPauseResume(unittest.TestCase):
    """D: 再開の手順（キーの解放待ち・人の操作の基準・入力先の前面化）と、画像検索スレッドで待たないこと。"""

    def _paused_engine(self) -> InputEngine:
        engine = InputEngine()
        engine._thread = threading.current_thread()
        engine._current_hwnd = 42
        engine._pause.set()
        return engine

    def test_resume_waits_for_keys_resets_baseline_and_refocuses(self) -> None:
        engine = self._paused_engine()
        engine._user_key_baseline = 0
        threading.Timer(0.05, lambda: engine.toggle_pause(release_vks=[0x7A, 0x11])).start()
        with patch("src.services.input_engine.win_keyboard") as keyboard, patch(
            "src.services.input_engine.win_window"
        ) as window, patch("src.infra.physical_keys.user_key_down_count", return_value=7):
            window.is_foreground.return_value = False
            engine._wait_if_paused()
        keyboard.wait_for_physical_release.assert_called_once_with([0x7A, 0x11])
        window.activate.assert_called_once_with(42)
        self.assertEqual(engine._user_key_baseline, 7)

    def test_other_threads_do_not_wait(self) -> None:
        engine = self._paused_engine()
        engine._thread = MagicMock()  # 実行スレッドではない（画像検索の別スレッドなど）
        started = time.monotonic()
        engine._wait_if_paused()
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertTrue(engine._pause.is_set())

    def test_controller_passes_pause_key_for_release(self) -> None:
        from tests.test_v27_features import _controller

        controller = _controller()
        controller.state.is_inputting = True
        with patch.object(controller._engine, "toggle_pause", return_value=False) as toggle:
            controller._on_pause_hotkey()
        release = toggle.call_args.kwargs["release_vks"]
        self.assertIn(0x7A, release)  # 既定の一時停止キー Ctrl+Alt+F11 の F11
        controller.state.is_inputting = False


class TestStartSearchSessionCleared(unittest.TestCase):
    """E: スタート検索の起動待ちの印を、実行をまたいで残さない。"""

    def test_cleared_after_run(self) -> None:
        from src.infra import win_key
        from tests.test_v27_features import _run_engine

        win_key.arm_win_search_session()
        _run_engine(["[Tab]"], ExecutionContext(image_templates={}))
        self.assertFalse(win_key.win_search_session_armed())


if __name__ == "__main__":
    unittest.main()
