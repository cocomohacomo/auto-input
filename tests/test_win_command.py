"""win_command の分類と実行経路のテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from src.domain.key_chord import chord_token
from src.domain.nav_parse import parse_nav_line
from src.domain.nav_parse.command import to_command
from src.infra.win_command import (
    WinCommandKind,
    classify_win_command,
    WinCommandContext,
    execute_token,
    plan_from_chord_token,
    requires_ui_thread,
    split_hold_before_win,
    token_plan,
)
from src.infra.win_keyboard import KeyboardError


class TestWinCommandClassify(unittest.TestCase):
    """Win コマンド分類。"""

    def test_ctrl_win_right_repeat_is_vd(self) -> None:
        plan = classify_win_command(["ctrl", "win"], ["right", "right"])
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.kind, WinCommandKind.VIRTUAL_DESKTOP)
        self.assertEqual(plan.vd_direction, "right")
        self.assertEqual(plan.vd_count, 2)

    def test_win_up_is_window_snap(self) -> None:
        plan = classify_win_command(["win"], ["up"])
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.kind, WinCommandKind.WINDOW_SNAP)

    def test_win_tab_is_keyboard(self) -> None:
        plan = classify_win_command(["win"], ["tab"])
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.kind, WinCommandKind.KEYBOARD)

    def test_hold_token_ctrl_win_right(self) -> None:
        token = parse_nav_line("[(Ctrl+Win)+Right*2]")[0]
        plan = plan_from_chord_token(token)
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.kind, WinCommandKind.VIRTUAL_DESKTOP)
        self.assertTrue(requires_ui_thread(plan))

    def test_typed_command_builds_win_plan_without_token_parser(self) -> None:
        command = to_command(parse_nav_line("[(Ctrl+Win)+Right*2]")[0])
        plan = token_plan(command)
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.kind, WinCommandKind.VIRTUAL_DESKTOP)
        self.assertEqual((plan.vd_direction, plan.vd_count), ("right", 2))
        self.assertTrue(requires_ui_thread(plan))

    def test_hold_token_shift_win_s_not_ui_thread(self) -> None:
        token = parse_nav_line("[(Shift+Win)+S]")[0]
        plan = plan_from_chord_token(token)
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.kind, WinCommandKind.KEYBOARD)
        self.assertFalse(requires_ui_thread(plan))

    def test_hold_token_win_up_not_ui_thread(self) -> None:
        token = parse_nav_line("[(Win)+Up]")[0]
        plan = plan_from_chord_token(token)
        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertFalse(requires_ui_thread(plan))

    def test_win_command_tokens_have_a_plan(self) -> None:
        vd = parse_nav_line("[Ctrl+Win+Right*2]")[0]
        snap = parse_nav_line("[(Win)+Up]")[0]
        self.assertIsNotNone(token_plan(vd))
        self.assertIsNotNone(token_plan(snap))
        self.assertIsNotNone(token_plan("win"))
        self.assertIsNone(token_plan("tab"))

    def test_split_hold_before_win(self) -> None:
        self.assertEqual(
            split_hold_before_win(["ctrl", "win"]),
            (["ctrl"], True),
        )
        self.assertEqual(split_hold_before_win(["win"]), ([], True))
        self.assertEqual(
            split_hold_before_win(["shift", "ctrl", "win"]),
            (["shift", "ctrl"], True),
        )


class TestWinCommandExecute(unittest.TestCase):
    """Win コマンド実行。"""

    def _assert_runs_without_error(self, token: str) -> None:
        with (
            patch(
                "src.infra.hardware_keyboard.send_chord_from_names",
            ),
            patch(
                "src.infra.win_virtual_desktop.move_virtual_desktop",
                return_value=1,
            ),
            patch(
                "src.infra.win_window_snap.apply_win_arrow_actions",
                return_value=True,
            ),
            patch("src.infra.win_key.press_win_key"),
            patch(
                "src.infra.shell_shortcut_fallback.confirm_verifiable_shortcut",
                return_value=True,
            ),
        ):
            execute_token(token, WinCommandContext(restore_hwnd=0xBEEF))

    @patch("src.infra.win_virtual_desktop.move_virtual_desktop", return_value=2)
    def test_ctrl_win_vd_uses_pyvda(self, move: MagicMock) -> None:
        token = parse_nav_line("[(Ctrl+Win)+Right*2]")[0]
        plan = token_plan(token)
        self.assertIsNotNone(plan)
        execute_token(token, WinCommandContext(restore_hwnd=0xBEEF))
        move.assert_called_once_with("right", 2)

    @patch(
        "src.infra.shell_shortcut_fallback.confirm_verifiable_shortcut",
        return_value=True,
    )
    @patch("src.infra.hardware_keyboard.send_chord_from_names")
    def test_shift_win_s_skips_shell_focus_dance(
        self,
        chord: MagicMock,
        _confirm: MagicMock,
    ) -> None:
        token = parse_nav_line("[Shift+Win+S]")[0]
        execute_token(token, WinCommandContext(restore_hwnd=0xBEEF))
        chord.assert_called_once_with(["shift", "win"], ["s"])

    @patch("src.infra.hardware_keyboard.send_chord_from_names")
    def test_win_tab_skips_shell_focus_dance(
        self,
        chord: MagicMock,
    ) -> None:
        token = parse_nav_line("[(Win)+Tab]")[0]
        execute_token(token, WinCommandContext(restore_hwnd=0xBEEF))
        chord.assert_called_once_with(["win"], ["tab"])

    @patch("src.infra.win_window_snap.apply_win_arrow_actions", return_value=True)
    def test_win_snap_skips_shell_focus_dance(
        self,
        snap: MagicMock,
    ) -> None:
        token = parse_nav_line("[(Win)+Up]")[0]
        execute_token(
            token,
            WinCommandContext(restore_hwnd=0xBEEF, target_hwnd=0xBEEF),
        )
        # 入力先はスレッドごとの変数ではなく、引数で渡す（P2-17）。
        snap.assert_called_once_with(["up"], 0xBEEF)

    @patch("src.infra.win_virtual_desktop.move_virtual_desktop", return_value=2)
    def test_vd_skips_foreground_restore(
        self,
        _move: MagicMock,
    ) -> None:
        token = parse_nav_line("[Ctrl+Win+Right*2]")[0]
        execute_token(token, WinCommandContext(restore_hwnd=0xBEEF))

    def test_hardware_win_composites_skip_shell_focus_dance(self) -> None:
        for line in (
            "[Shift+Win+S]",
            "[Win+Tab]",
            "[Ctrl+Win+D]",
        ):
            with self.subTest(line=line):
                token = parse_nav_line(line)[0]
                self._assert_runs_without_error(token)

    def test_win_arrow_api_failure_raises(self) -> None:
        with patch(
            "src.infra.win_window_snap.apply_win_arrow_actions",
            return_value=False,
        ):
            with self.assertRaises(KeyboardError):
                execute_token(chord_token(["win"], ["up"]))

    @patch(
        "src.infra.shell_shortcut_fallback.confirm_verifiable_shortcut",
        return_value=True,
    )
    @patch("src.infra.hardware_keyboard.send_chord_from_names")
    def test_win_e_confirms_effect_after_send(
        self,
        chord: MagicMock,
        confirm: MagicMock,
    ) -> None:
        self.assertTrue(execute_token(chord_token(["win"], ["e"])))
        chord.assert_called_once_with(["win"], ["e"])
        confirm.assert_called_once()

    @patch(
        "src.infra.shell_shortcut_fallback.confirm_verifiable_shortcut",
        return_value=False,
    )
    @patch("src.infra.hardware_keyboard.send_chord_from_names")
    def test_unconfirmed_shortcut_raises(
        self,
        _chord: MagicMock,
        _confirm: MagicMock,
    ) -> None:
        with self.assertRaises(KeyboardError) as ctx:
            execute_token(chord_token(["win"], ["e"]))
        self.assertIn("効果を確認できませんでした", str(ctx.exception))

    @patch(
        "src.infra.win_virtual_desktop.move_virtual_desktop",
        return_value=1,
    )
    def test_vd_shortfall_raises(self, _move: MagicMock) -> None:
        token = parse_nav_line("[Ctrl+Win+Right*2]")[0]
        with self.assertRaises(KeyboardError) as ctx:
            execute_token(token, WinCommandContext(restore_hwnd=0xBEEF))
        self.assertIn("1 回で止まりました", str(ctx.exception))

    @patch(
        "src.infra.shell_shortcut_fallback.confirm_verifiable_shortcut",
        return_value=True,
    )
    @patch(
        "src.infra.shell_shortcut_fallback.try_shell_shortcut_fallback",
        return_value=True,
    )
    @patch(
        "src.infra.hardware_keyboard.send_chord_from_names",
        side_effect=KeyboardError("blocked"),
    )
    def test_win_e_falls_back_to_shell(
        self,
        _chord: MagicMock,
        fallback: MagicMock,
        _confirm: MagicMock,
    ) -> None:
        self.assertTrue(execute_token(chord_token(["win"], ["e"])))
        fallback.assert_called_once_with(["win"], ["e"])


class TestConfirmVerifiableShortcut(unittest.TestCase):
    """Win+E と Shift+Win+S だけ効果を確認する。"""

    @patch("src.infra.shell_shortcut_fallback.time.sleep")
    def test_win_tab_is_not_verified(self, sleep: MagicMock) -> None:
        from src.infra.shell_shortcut_fallback import (
            confirm_verifiable_shortcut,
        )

        self.assertTrue(
            confirm_verifiable_shortcut(["win"], ["tab"], verify_sec=1),
        )
        sleep.assert_not_called()

    @patch(
        "src.infra.shell_shortcut_fallback.shortcut_effect_visible",
        side_effect=[False, True],
    )
    @patch(
        "src.infra.shell_shortcut_fallback.try_shell_shortcut_fallback",
        return_value=True,
    )
    def test_win_e_fallback_then_visible(
        self,
        fallback: MagicMock,
        _visible: MagicMock,
    ) -> None:
        from src.infra.shell_shortcut_fallback import (
            confirm_verifiable_shortcut,
        )

        self.assertTrue(
            confirm_verifiable_shortcut(["win"], ["e"], verify_sec=0),
        )
        fallback.assert_called_once_with(["win"], ["e"])

    @patch(
        "src.infra.shell_shortcut_fallback._screen_clip_visible",
        side_effect=[False, False],
    )
    @patch(
        "src.infra.shell_shortcut_fallback.try_shell_shortcut_fallback",
        return_value=True,
    )
    def test_shift_win_s_still_invisible_fails(
        self,
        _fallback: MagicMock,
        _visible: MagicMock,
    ) -> None:
        from src.infra.shell_shortcut_fallback import (
            confirm_verifiable_shortcut,
        )

        self.assertFalse(
            confirm_verifiable_shortcut(
                ["shift", "win"],
                ["s"],
                verify_sec=0,
            ),
        )


if __name__ == "__main__":
    unittest.main()
