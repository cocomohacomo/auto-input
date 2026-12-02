"""nav_lists のテスト。"""

import unittest

from src.controller import nav_lists
from src.domain.flow_control import FlowControl


class TestNavLists(unittest.TestCase):
    """フローリスト操作。"""

    def test_insert_and_remove(self) -> None:
        commands = ["[Tab]"]
        labels = ["a"]
        controls = [FlowControl()]
        nav_lists.insert_at(
            commands,
            1,
            flow_labels=labels,
            flow_controls=controls,
        )
        self.assertEqual(commands, ["[Tab]", ""])
        self.assertEqual(labels, ["a", ""])
        self.assertEqual(len(controls), 2)
        nav_lists.remove_at(
            commands,
            0,
            flow_labels=labels,
            flow_controls=controls,
        )
        self.assertEqual(commands, [""])

    def test_swap_at(self) -> None:
        commands = ["[Tab]", "[Space]"]
        labels = ["a", "b"]
        controls = [FlowControl(), FlowControl(enabled=True)]
        nav_lists.swap_at(
            commands,
            0,
            1,
            flow_labels=labels,
            flow_controls=controls,
        )
        self.assertEqual(commands, ["[Space]", "[Tab]"])
        self.assertEqual(labels, ["b", "a"])
        self.assertTrue(controls[0].enabled)

    def test_insert_remove_swap_sent_data(self) -> None:
        commands = ["[Tab]", "[Space]"]
        labels = ["a", "b"]
        sent = ["one", "two"]
        nav_lists.insert_at(
            commands,
            1,
            flow_labels=labels,
            flow_evaluated_values=sent,
        )
        self.assertEqual(sent, ["one", "", "two"])
        nav_lists.swap_at(
            commands,
            0,
            2,
            flow_labels=labels,
            flow_evaluated_values=sent,
        )
        self.assertEqual(sent, ["two", "", "one"])
        nav_lists.remove_at(
            commands,
            1,
            flow_labels=labels,
            flow_evaluated_values=sent,
        )
        self.assertEqual(sent, ["two", "one"])


if __name__ == "__main__":
    unittest.main()
