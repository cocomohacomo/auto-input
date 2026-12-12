"""input_router のテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from src.domain.nav_parse import parse_nav_line
from src.domain.nav_parse.command import CommandKind, to_command
from src.services.input_router import (
    RouterContext,
    TokenRoute,
    execute_token,
    plan_token,
    requires_ui_thread_for_token,
)


class TestPlanToken(unittest.TestCase):
    """トークン分類。"""

    def test_tab_is_key(self) -> None:
        plan = plan_token("tab")
        self.assertEqual(plan.route, TokenRoute.KEY)

    def test_hold_alt_tab_repeat(self) -> None:
        token = parse_nav_line("[Alt+Tab*3]")[0]
        plan = plan_token(token)
        self.assertEqual(plan.route, TokenRoute.CHORD)
        self.assertFalse(plan.run_on_ui_thread)

    def test_win_snap_not_ui_thread(self) -> None:
        token = parse_nav_line("[(Win)+Up]")[0]
        plan = plan_token(token)
        self.assertEqual(plan.route, TokenRoute.WIN)
        self.assertFalse(plan.run_on_ui_thread)

    def test_ctrl_win_vd_ui_thread(self) -> None:
        token = parse_nav_line("[(Ctrl+Win)+Right*2]")[0]
        plan = plan_token(token)
        self.assertEqual(plan.route, TokenRoute.WIN)
        self.assertTrue(plan.run_on_ui_thread)
        self.assertTrue(requires_ui_thread_for_token(token))

    def test_win_tap_route(self) -> None:
        plan = plan_token("win")
        self.assertEqual(plan.route, TokenRoute.KEY)
        self.assertFalse(plan.run_on_ui_thread)

    def test_text_route(self) -> None:
        plan = plan_token("text:hello")
        self.assertEqual(plan.route, TokenRoute.TEXT)

    def test_typed_chord_route_uses_structured_fields(self) -> None:
        command = to_command(parse_nav_line("[Ctrl+C]")[0])
        plan = plan_token(command)
        self.assertEqual(plan.route, TokenRoute.CHORD)
        self.assertIs(plan.command, command)
        self.assertEqual(command.kind, CommandKind.CHORD)

    def test_typed_win_chord_keeps_ui_thread_requirement(self) -> None:
        command = to_command(parse_nav_line("[(Ctrl+Win)+Right*2]")[0])
        plan = plan_token(command)
        self.assertEqual(plan.route, TokenRoute.WIN)
        self.assertTrue(plan.run_on_ui_thread)


class TestExecuteToken(unittest.TestCase):
    """実行委譲。"""

    @patch("src.services.input_router._execute_win_token")
    def test_win_token_with_hwnd(
        self,
        win_exec: MagicMock,
    ) -> None:
        token = parse_nav_line("[(Win)+Up]")[0]
        execute_token(
            token,
            RouterContext(target_hwnd=42, restore_hwnd=42),
        )
        win_exec.assert_called_once()
        command = win_exec.call_args.args[0]
        self.assertEqual(command.token, token)
        self.assertEqual(command.kind, CommandKind.CHORD)
        self.assertEqual(
            win_exec.call_args.args[1],
            RouterContext(target_hwnd=42, restore_hwnd=42),
        )

    @patch("src.infra.win_command.execute_plan")
    def test_win_route_forwards_restore_hwnd_to_execute_plan(
        self,
        execute_plan: MagicMock,
    ) -> None:
        from src.infra.win_command import WinCommandContext

        token = parse_nav_line("[(Shift+Win)+S]")[0]
        execute_token(token, RouterContext(target_hwnd=42, restore_hwnd=99))
        execute_plan.assert_called_once()
        ctx = execute_plan.call_args[0][1]
        self.assertIsInstance(ctx, WinCommandContext)
        self.assertEqual(ctx.restore_hwnd, 99)
        self.assertEqual(ctx.target_hwnd, 42)

    @patch("src.infra.win_keyboard.press_token")
    def test_key_route(self, press: MagicMock) -> None:
        execute_token("tab")
        press.assert_called_once_with("tab")

    @patch("src.infra.win_keyboard.press_chord")
    def test_typed_chord_dispatch_uses_parsed_chord(self, press: MagicMock) -> None:
        command = to_command(parse_nav_line("[Ctrl+C]")[0])
        execute_token(command)
        press.assert_called_once()
        chord = press.call_args.args[0]
        self.assertEqual(chord.hold, ("ctrl",))
        self.assertEqual(chord.actions, ("c",))

    @patch("src.services.input_router.send_text")
    def test_typed_text_dispatch_uses_parsed_payload(self, send: MagicMock) -> None:
        command = to_command("text:hello")
        execute_token(command)
        send.assert_called_once_with("hello", "type", each=None)

    @patch("src.services.input_router._dispatch")
    def test_ui_invoke_used_for_vd(
        self,
        dispatch: MagicMock,
    ) -> None:
        token = parse_nav_line("[(Ctrl+Win)+Right*2]")[0]
        invoked: list[str] = []

        def ui_invoke(fn) -> None:
            invoked.append("ui")
            fn()

        execute_token(token, ui_invoke=ui_invoke)
        self.assertEqual(invoked, ["ui"])
        dispatch.assert_called_once()


class TestRouterWinTap(unittest.TestCase):
    """[Win] 単押しが press_token 経由で実行される。"""

    @patch("src.infra.win_keyboard.press_token")
    def test_win_tap_uses_press_token_route(
        self,
        press: MagicMock,
    ) -> None:
        from src.services.input_router import RouterContext, execute_token

        execute_token(
            "win",
            RouterContext(target_hwnd=42, restore_hwnd=42),
        )
        press.assert_called_once_with("win")

    @patch("src.infra.win_key.press_win_key")
    def test_win_tap_uses_win_key(
        self,
        press_win: MagicMock,
    ) -> None:
        from src.services.input_router import RouterContext, execute_token

        execute_token(
            "win",
            RouterContext(target_hwnd=42, restore_hwnd=42),
        )
        press_win.assert_called_once()


if __name__ == "__main__":
    unittest.main()
