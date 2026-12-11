"""[Image:…,rest] / [WaitImage:…,rest]: 見つからなければ、このフローの残りを飛ばす。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from src.domain.models import ExecutionContext, WindowTarget
from src.domain.nav_parse import (
    image_token_miss_mode,
    image_token_skip_on_miss,
    normalize_nav_line,
    parse_nav_line,
    validate_nav_line,
)
from src.messages import IMAGE_MISS_REST_SKIPPED, IMAGE_MISS_SKIPPED
from src.services.input_engine import InputEngine
from tests.test_target_follow import _Run


class TestRestParse(unittest.TestCase):
    def test_parse_and_normalize(self) -> None:
        tokens = parse_nav_line("[WaitImage:1,0.9,3000,rest],[Win+PrtSc]")
        self.assertEqual(tokens, ["waitimage:1:0.9:3000:rest", "chord:win|prtsc"])
        self.assertEqual(image_token_miss_mode(tokens[0]), "rest")
        self.assertTrue(image_token_skip_on_miss(tokens[0]), "rest も見つからなければ止めない")
        self.assertEqual(
            normalize_nav_line("[WaitImage:1,0.9,3000,REST],[Win+PrtSc]"),
            "[WaitImage:1,0.9,3000,rest],[Win+PrtSc]",
        )

    def test_with_click(self) -> None:
        token = parse_nav_line("[Image:btn,right,rest]")[0]
        self.assertEqual(token, "image:btn:right:rest")
        self.assertEqual(normalize_nav_line("[Image:btn,right,rest]"), "[Image:btn,right,rest]")

    def test_skip_keeps_its_meaning(self) -> None:
        token = parse_nav_line("[Image:1,skip]")[0]
        self.assertEqual(image_token_miss_mode(token), "skip")
        self.assertEqual(image_token_miss_mode(parse_nav_line("[Image:1]")[0]), "")

    def test_skip_and_rest_together_is_an_error(self) -> None:
        self.assertEqual(parse_nav_line("[Image:1,skip,rest]"), [])
        result = validate_nav_line("[Image:1,skip,rest]")
        self.assertFalse(result.ok)
        self.assertIn("skip と rest", result.error_message)


class TestLabelsNearRest(unittest.TestCase):
    """rest に近いラベル（test・reset など）を、書き間違いとして止めない。"""

    def test_near_words_stay_labels(self) -> None:
        for line in ("[Image:1,test]", "[Image:1,reset]", "[Image:1,best]"):
            with self.subTest(line=line):
                self.assertTrue(validate_nav_line(line).ok)
                self.assertEqual(image_token_miss_mode(parse_nav_line(line)[0]), "")

    def test_other_typos_are_still_caught(self) -> None:
        self.assertFalse(validate_nav_line("[Image:1,rigth]").ok)

    def test_label_named_rest_needs_quotes(self) -> None:
        self.assertEqual(image_token_miss_mode(parse_nav_line('[Image:1,"rest"]')[0]), "")


class TestRunImageToken(unittest.TestCase):
    def _miss(self, token: str) -> tuple[InputEngine, list[str]]:
        notices: list[str] = []
        engine = InputEngine(on_notice=notices.append)
        with (
            patch("src.services.input_engine.press_image_token", return_value=None),
            patch("src.services.input_engine.wait_image_token", return_value=None),
        ):
            result = engine._run_image_token(
                token,
                target=WindowTarget(1, "t", width=10, height=10),
                context=ExecutionContext(image_templates={}),
            )
        self.assertIsNone(result)
        return engine, notices

    def test_rest_miss_asks_to_skip_the_rest(self) -> None:
        engine, notices = self._miss("waitimage:pop:rest")
        self.assertTrue(engine._skip_rest_of_flow)
        self.assertEqual(notices, [f"{IMAGE_MISS_REST_SKIPPED}: pop"])

    def test_skip_miss_does_not(self) -> None:
        engine, notices = self._miss("image:pop:skip")
        self.assertFalse(engine._skip_rest_of_flow)
        self.assertEqual(notices, [f"{IMAGE_MISS_SKIPPED}: pop"])


def _run(commands: list[str], found: list[bool]) -> _Run:
    """画像トークンが found の順に見つかる／見つからないとして実行する。"""
    results = list(found)
    holder: dict[str, _Run] = {}

    class _Probe(_Run):
        def __init__(self) -> None:
            holder["run"] = self
            super().__init__(commands, on_press=self._on_press)

        def _on_press(self, token: str) -> None:
            if token.startswith(("image:", "waitimage:")) and not results.pop(0):
                # 実行時は _run_image_token が立てる（TestRunImageToken で確認）
                self.engine._skip_rest_of_flow = True

    return _Probe()


def _presses(run: _Run) -> list[str]:
    return [item.split("@")[0] for item in run.log if isinstance(item, str) and "@" in item]


class TestRestExecution(unittest.TestCase):
    def test_found_runs_the_rest_of_the_flow(self) -> None:
        run = _run(["[WaitImage:1,rest],[Win+PrtSc]", "[Tab]"], found=[True])
        self.assertEqual(_presses(run), ["waitimage:1:rest", "chord:win|prtsc", "tab"])
        self.assertEqual(run.end, ("complete", None))

    def test_missing_skips_the_rest_and_goes_to_the_next_flow(self) -> None:
        run = _run(["[WaitImage:1,rest],[Win+PrtSc],[Enter]", "[Tab]"], found=[False])
        self.assertEqual(_presses(run), ["waitimage:1:rest", "tab"])
        self.assertEqual(run.end, ("complete", None))

    def test_commands_before_the_image_still_run(self) -> None:
        run = _run(["[A],[Image:1,rest],[B]", "[C]"], found=[False])
        self.assertEqual(_presses(run), ["a", "image:1:rest", "c"])

    def test_inside_a_loop_skips_only_that_lap(self) -> None:
        run = _run(["[Loop:3],[WaitImage:1,rest],[A],[EndLoop],[B]"], found=[False, True, False])
        self.assertEqual(
            _presses(run),
            ["waitimage:1:rest", "waitimage:1:rest", "a", "waitimage:1:rest", "b"],
        )
        self.assertEqual(run.end, ("complete", None))

    def test_last_flow_completes(self) -> None:
        run = _run(["[WaitImage:1,rest],[Win+PrtSc]"], found=[False])
        self.assertEqual(_presses(run), ["waitimage:1:rest"])
        self.assertEqual(run.end, ("complete", None))


if __name__ == "__main__":
    unittest.main()
