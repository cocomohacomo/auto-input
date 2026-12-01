"""Win+矢印 API と hold トークンルーティングのテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from src.domain.nav_parse import parse_nav_line
from src.services import input_router
from src.infra.win_window_snap import maximize_window
from src.services.input_router import requires_ui_thread_for_token


class TestWinHoldRouting(unittest.TestCase):
    """Win hold トークンの経路分岐。"""

    def test_win_arrow_hold_is_not_system_hotkey(self) -> None:
        token = parse_nav_line("[(Win)+Up]")[0]
        self.assertFalse(requires_ui_thread_for_token(token))

    def test_win_down_hold_is_not_system_hotkey(self) -> None:
        token = parse_nav_line("[(Win)+Down]")[0]
        self.assertFalse(requires_ui_thread_for_token(token))

    def test_ctrl_win_vd_hold_is_system_hotkey(self) -> None:
        token = parse_nav_line("[(Ctrl+Win)+Right*2]")[0]
        self.assertTrue(requires_ui_thread_for_token(token))

    def test_win_tab_hold_is_not_system_hotkey(self) -> None:
        token = parse_nav_line("[(Win)+Tab]")[0]
        self.assertFalse(requires_ui_thread_for_token(token))

    def test_shift_win_s_hold_is_not_system_hotkey(self) -> None:
        token = parse_nav_line("[(Shift+Win)+S]")[0]
        self.assertFalse(requires_ui_thread_for_token(token))


class TestWinArrowApi(unittest.TestCase):
    """Win+矢印の API 実行。"""

    # 親ウィンドウは無し（自分がルート）、配置は取れない（比較しない）。Windows の実 API と同じ戻り値に固定する。
    @patch("src.infra.win_window_snap.user32.IsIconic", return_value=0)
    @patch("src.infra.win_window_snap.user32.GetWindowRect", return_value=0)
    @patch("src.infra.win_window_snap.user32.GetAncestor", return_value=0)
    @patch("src.infra.win_window_snap.user32.ShowWindow", return_value=1)
    @patch("src.infra.win_window_snap.user32.GetForegroundWindow", return_value=12345)
    def test_win_up_uses_api(
        self,
        _hwnd: MagicMock,
        show_window: MagicMock,
        _ancestor: MagicMock,
        _rect: MagicMock,
        _iconic: MagicMock,
    ) -> None:
        input_router.execute_chord_keys(["win"], ["up"])
        show_window.assert_called_once_with(12345, 3)

    @patch("src.infra.win_window_snap.user32.GetWindowRect", return_value=0)
    @patch("src.infra.win_window_snap.user32.GetAncestor", return_value=0)
    @patch("src.infra.win_window_snap.user32.ShowWindow", return_value=1)
    @patch("src.infra.win_window_snap.user32.IsZoomed", return_value=1)
    @patch("src.infra.win_window_snap.user32.GetForegroundWindow", return_value=99)
    def test_win_down_restores_when_zoomed(
        self,
        _hwnd: MagicMock,
        _zoomed: MagicMock,
        show_window: MagicMock,
        _ancestor: MagicMock,
        _rect: MagicMock,
    ) -> None:
        input_router.execute_chord_keys(["win"], ["down"])
        show_window.assert_called_once_with(99, 9)

    @patch("src.infra.win_window_snap.user32.IsWindow", return_value=True)
    @patch("src.infra.win_window_snap.user32.IsIconic", return_value=False)
    @patch("src.infra.win_window_snap.user32.ShowWindow", return_value=0)
    def test_hidden_window_maximize_is_not_a_failure(
        self,
        show_window: MagicMock,
        _iconic: MagicMock,
        _is_window: MagicMock,
    ) -> None:
        self.assertTrue(maximize_window(5))
        show_window.assert_called_once_with(5, 3)

    @patch("src.infra.hardware_keyboard.send_chord_from_names")
    def test_win_tab_uses_hardware_chord(
        self,
        chord: MagicMock,
    ) -> None:
        input_router.execute_chord_keys(["win"], ["tab"])
        chord.assert_called_once_with(["win"], ["tab"])

    @patch(
        "src.infra.shell_shortcut_fallback.confirm_verifiable_shortcut",
        return_value=True,
    )
    @patch("src.infra.hardware_keyboard.send_chord_from_names")
    def test_shift_win_s_uses_hardware_chord(
        self,
        chord: MagicMock,
        _confirm: MagicMock,
    ) -> None:
        input_router.execute_chord_keys(["shift", "win"], ["s"])
        chord.assert_called_once_with(["shift", "win"], ["s"])


class TestInputEngineWinArrow(unittest.TestCase):
    """InputEngine が Win+矢印を通常 hold 経路で送る。"""

    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_window")
    def test_win_up_uses_router_without_ui_invoke(
        self,
        mock_window: MagicMock,
        mock_execute: MagicMock,
        _sleep: MagicMock,
        _clipboard: MagicMock,
    ) -> None:
        from src.domain.models import ExecutionContext, InputStep, WindowTarget
        from src.services.input_engine import InputEngine

        done = MagicMock()
        engine = InputEngine(on_complete=done)
        token = parse_nav_line("[(Win)+Up]")[0]
        steps = [InputStep(order=1, tokens=[token])]
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 42
        engine.start(
            steps,
            WindowTarget(42, "Target"),
            0,
            ExecutionContext(image_templates={}),
        )
        engine._thread.join(timeout=2)
        mock_execute.assert_called_once()
        self.assertEqual(mock_execute.call_args.args[0], token)
        self.assertEqual(mock_execute.call_args.args[1].target_hwnd, 42)
        done.assert_called_once()


if __name__ == "__main__":
    unittest.main()
