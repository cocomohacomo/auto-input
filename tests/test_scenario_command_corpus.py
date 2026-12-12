"""保存済みscenario corpusのCommand移行互換性テスト。"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from src.domain.nav_parse import format_commands, format_nav_line, parse_nav_commands, parse_nav_line


class TestScenarioCommandCorpus(unittest.TestCase):
    def test_all_saved_scenario_flows_keep_tokens_and_normalized_text(self) -> None:
        root = Path(__file__).resolve().parents[1] / "scenarios"
        scenario_files = sorted(root.rglob("scenario.json"))
        self.assertTrue(scenario_files, "保存済みシナリオcorpusが見つかりません")
        checked_flows = 0
        for path in scenario_files:
            scenario = json.loads(path.read_text(encoding="utf-8"))
            for flow in scenario.get("flows", []):
                source = str(flow.get("command", ""))
                legacy_tokens = parse_nav_line(source)
                commands = parse_nav_commands(source)
                self.assertEqual(
                    [command.token for command in commands],
                    legacy_tokens,
                    f"{path}: {flow.get('label', checked_flows)}",
                )
                self.assertEqual(
                    format_commands(commands),
                    format_nav_line(legacy_tokens),
                    f"{path}: {flow.get('label', checked_flows)}",
                )
                checked_flows += 1
        self.assertGreater(checked_flows, 0)


if __name__ == "__main__":
    unittest.main()
