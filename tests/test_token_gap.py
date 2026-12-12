"""トークン間の待機規則（Q-01 / Q-16）のテスト。

規則: 操作と操作の間には既定の間隔。[N] はその間隔を置き換える。
[Repeat] / [EndRepeat] は操作ではないので、繰り返しの境目にも同じ間隔が入る。
"""

import unittest
from unittest.mock import patch

from src.domain.nav_parse.command import CommandKind, to_commands
from src.domain.models import ExcelData, ExecutionContext, InputStep, WindowTarget
from src.domain.nav_parse import parse_nav_line
from src.services.input_engine import InputEngine, _TokenGap

INTERVAL = 100


class _Recorder:
    def __init__(self) -> None:
        self.log: list[object] = []


def run_line(line: str) -> list[object]:
    """1 行を実行し、送ったキーと待機(ms) の並びを返す。"""
    recorder = _Recorder()
    engine = InputEngine(on_notice=lambda _m: recorder.log.append("notice"))
    engine._press_token = lambda token, **_k: recorder.log.append(token)  # type: ignore[method-assign]
    engine._sleep_ms = lambda ms: recorder.log.append(ms)  # type: ignore[method-assign]
    engine._abort_check = lambda: recorder.log.append("check")  # type: ignore[method-assign]
    tokens = parse_nav_line(line)
    steps = [InputStep(order=1, tokens=tokens)]
    context = ExecutionContext(
        image_templates={},
        excel=ExcelData(headers=["a"], rows=[["x"], ["y"]]),
    )
    engine._execute_token_block(
        tokens,
        0,
        len(tokens),
        INTERVAL,
        target=WindowTarget(hwnd=0, title=""),
        context=context,
        steps=steps,
        pc=0,
        control=None,
    )
    return [item for item in recorder.log if item != "check"]


class TestRepeatInterval(unittest.TestCase):
    """Q-01: [Repeat] の境目にも既定の間隔が入る。"""

    def test_repeat_matches_star_n(self) -> None:
        self.assertEqual(
            run_line("[Repeat:3],[Tab],[EndRepeat],[Enter]"),
            run_line("[Tab*3],[Enter]"),
        )
        self.assertEqual(
            run_line("[Repeat:3],[Tab],[EndRepeat],[Enter]"),
            ["tab", 100, "tab", 100, "tab", 100, "enter"],
        )

    def test_multi_token_body(self) -> None:
        self.assertEqual(
            run_line("[Repeat:2],[Tab],[Space],[EndRepeat]"),
            ["tab", 100, "space", 100, "tab", 100, "space"],
        )

    def test_delay_at_end_of_body_applies_between_iterations(self) -> None:
        self.assertEqual(
            run_line("[Repeat:2],[Tab],[500],[EndRepeat],[Enter]"),
            ["tab", 500, "tab", 500, "enter"],
        )

    def test_nested_repeat(self) -> None:
        self.assertEqual(
            run_line("[Repeat:2],[Repeat:2],[Tab],[EndRepeat],[Enter],[EndRepeat]"),
            ["tab", 100, "tab", 100, "enter", 100, "tab", 100, "tab", 100, "enter"],
        )

    def test_zero_repeat_skips_body_without_extra_wait(self) -> None:
        self.assertEqual(
            run_line("[Tab],[Repeat:0],[Space],[EndRepeat],[Enter]"),
            ["tab", 100, "enter"],
        )


class TestUniformGapRule(unittest.TestCase):
    """Q-16: どのトークンの後でも同じ規則。"""

    def test_delays_replace_and_accumulate(self) -> None:
        self.assertEqual(
            run_line("[300],[Tab],[200],[100],[Enter],[1000]"),
            [300, "tab", 300, "enter", 1000],
        )

    def test_current_row_then_delay_does_not_double_wait(self) -> None:
        # 以前は [CurrentRowDown] の後に既定間隔と [500] の両方が入っていた。
        self.assertEqual(
            run_line("[Tab],[CurrentRowDown:1],[500],[Enter]"),
            ["tab", 100, 500, "enter"],
        )

    def test_invalid_skip_keeps_interval(self) -> None:
        # 以前は無効な [Skip] の直後に待機が無かった。
        self.assertEqual(
            run_line("[Tab],[Skip:1],[Enter]"),
            ["tab", 100, "notice", 100, "enter"],
        )

    def test_no_wait_before_first_or_after_last_action(self) -> None:
        self.assertEqual(run_line("[Tab],[Enter]"), ["tab", 100, "enter"])


class TestAbortCheckAfterWait(unittest.TestCase):
    """待機のあとに停止・前面喪失を確認してから送る。"""

    def test_check_runs_between_wait_and_action(self) -> None:
        recorder = _Recorder()
        engine = InputEngine()
        engine._press_token = lambda token, **_k: recorder.log.append(token)  # type: ignore[method-assign]
        engine._sleep_ms = lambda ms: recorder.log.append(ms)  # type: ignore[method-assign]
        engine._abort_check = lambda: recorder.log.append("check")  # type: ignore[method-assign]
        tokens = parse_nav_line("[Tab],[500],[Enter]")
        steps = [InputStep(order=1, tokens=tokens)]
        engine._execute_token_block(
            tokens,
            0,
            len(tokens),
            INTERVAL,
            target=WindowTarget(hwnd=0, title=""),
            context=ExecutionContext(image_templates={}),
            steps=steps,
            pc=0,
            control=None,
        )
        self.assertEqual(recorder.log, ["check", "tab", 500, "check", "enter"])


class TestTypedExecutorBoundary(unittest.TestCase):
    """PL-19B: token blockを一度だけCommand化し、実行handlerへ渡す。"""

    def test_command_conversion_occurs_once_and_action_receives_command(self) -> None:
        engine = InputEngine()
        tokens = parse_nav_line("[Tab]")
        steps = [InputStep(order=1, tokens=tokens)]
        captured: list[object] = []

        def record(command: object, *_args: object, **_kwargs: object) -> tuple[str, None, None]:
            captured.append(command)
            return "continue", None, None

        with (
            patch("src.services.input_engine.to_commands", wraps=to_commands) as convert,
            patch.object(engine, "_run_action", side_effect=record),
        ):
            engine._execute_token_block(
                tokens,
                0,
                len(tokens),
                INTERVAL,
                target=WindowTarget(hwnd=0, title=""),
                context=ExecutionContext(image_templates={}),
                steps=steps,
                pc=0,
                control=None,
            )

        self.assertEqual(convert.call_count, 1)
        self.assertEqual(len(captured), 1)
        command = captured[0]
        self.assertEqual(getattr(command, "kind", None), CommandKind.KEY)
        self.assertEqual(getattr(command, "token", None), "tab")

    def test_image_dispatch_keeps_typed_command_at_executor_boundary(self) -> None:
        engine = InputEngine()
        command = to_commands(parse_nav_line("[Image:1,rest]"))[0]
        steps = [InputStep(order=1, tokens=[command.token])]
        with (
            patch.object(engine, "_press_token") as press,
            patch.object(engine, "_evaluate_flow_control", return_value=("continue", None, None)),
        ):
            result = engine._run_action(
                command,
                0,
                target=WindowTarget(hwnd=0, title=""),
                context=ExecutionContext(image_templates={}),
                steps=steps,
                pc=0,
                control=None,
            )
        self.assertEqual(result, ("continue", None, None))
        press.assert_called_once()
        self.assertIs(press.call_args.kwargs["command"], command)

    def test_action_dispatch_uses_typed_command(self) -> None:
        engine = InputEngine()
        command = to_commands(parse_nav_line("[Click:10,20]"))[0]
        steps = [InputStep(order=1, tokens=[command.token])]
        with patch.object(engine, "_run_command_action") as run_action:
            result = engine._run_action(
                command,
                0,
                target=WindowTarget(hwnd=0, title=""),
                context=ExecutionContext(image_templates={}),
                steps=steps,
                pc=0,
                control=None,
            )
        self.assertEqual(result, ("continue", None, None))
        run_action.assert_called_once()
        self.assertIs(run_action.call_args.args[0], command)


class TestTokenGapUnit(unittest.TestCase):
    def test_states(self) -> None:
        slept: list[int] = []
        gap = _TokenGap(default_ms=100)
        gap.before_action(slept.append)
        self.assertEqual(slept, [])
        gap.after_action()
        gap.add_delay(50)
        gap.add_delay(25)
        gap.before_action(slept.append)
        self.assertEqual(slept, [75])
        gap.after_action()
        gap.flush_trailing_delay(slept.append)
        self.assertEqual(slept, [75])


if __name__ == "__main__":
    unittest.main()
