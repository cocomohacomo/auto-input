"""読み込むシナリオの [Run] / [Window] の洗い出し（P1-13）。"""

from __future__ import annotations

import unittest

from src.domain.scenario_review import launch_commands, launch_confirmation_text


class TestLaunchCommands(unittest.TestCase):
    def test_lists_run_and_window_with_flow_numbers(self) -> None:
        found = launch_commands(['[Tab]', '[run:"calc.exe","/x"],[Enter]', "", '[Window:"メモ帳"]'])
        self.assertEqual(found, [(2, '[Run:"calc.exe","/x"]'), (4, '[Window:"メモ帳"]')])

    def test_other_commands_are_not_listed(self) -> None:
        self.assertEqual(launch_commands(["[Tab],[Enter]", '[WaitWindow:"保存",500]', "[Click:1,2]"]), [])

    def test_text_is_capped(self) -> None:
        found = [(n, '[Run:"a.exe"]') for n in range(1, 15)]
        text = launch_confirmation_text(found, limit=10)
        self.assertIn("フロー 10:", text)
        self.assertNotIn("フロー 11:", text)
        self.assertIn("ほか 4 件", text)


if __name__ == "__main__":
    unittest.main()
