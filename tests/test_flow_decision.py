"""フロー制御・[Skip] の行き先決定（純粋な関数）と、データ値の取り出し。"""

from __future__ import annotations

import unittest

from src.domain.flow_control import ON_MATCH_ABORT, ON_MATCH_SKIP_TO, FlowControl
from src.domain.models import InputStep
from src.services.flow_decision import CONTINUE, decide_flow_control, decide_skip


def _steps(*orders: int) -> list[InputStep]:
    return [InputStep(order=order, tokens=[]) for order in orders]


class TestDecideSkip(unittest.TestCase):
    def test_skip_to_existing_flow(self) -> None:
        decision = decide_skip(_steps(1, 2, 5), 0, 5)
        self.assertEqual((decision.action, decision.skip_index), ("skip", 2))
        self.assertIsNone(decision.notice)

    def test_skip_to_self_continues_with_notice(self) -> None:
        decision = decide_skip(_steps(1, 2), 1, 2)
        self.assertEqual(decision.action, "continue")
        self.assertIn("自フロー", decision.notice or "")

    def test_skip_to_missing_flow_continues_with_notice(self) -> None:
        decision = decide_skip(_steps(1, 2), 0, 9)
        self.assertEqual(decision.action, "continue")
        self.assertIn("存在しません", decision.notice or "")


class TestDecideFlowControl(unittest.TestCase):
    def test_no_match_continues(self) -> None:
        control = FlowControl(enabled=True, value="OK", on_match=ON_MATCH_ABORT)
        self.assertEqual(decide_flow_control(control, actual="NG", steps=_steps(1), pc=0), CONTINUE)

    def test_match_ends(self) -> None:
        control = FlowControl(enabled=True, value="OK", on_match=ON_MATCH_ABORT)
        decision = decide_flow_control(control, actual="OK", steps=_steps(1), pc=0)
        self.assertEqual(decision.action, "end")
        self.assertTrue(decision.message)

    def test_match_skips(self) -> None:
        control = FlowControl(enabled=True, value="OK", on_match=ON_MATCH_SKIP_TO, target_flow=3)
        decision = decide_flow_control(control, actual="OK", steps=_steps(1, 2, 3), pc=0)
        self.assertEqual((decision.action, decision.skip_index), ("skip", 2))


if __name__ == "__main__":
    unittest.main()
