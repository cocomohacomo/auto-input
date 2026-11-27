"""層の依存の向き（gui → controller → services → infra / domain）を守る（R-30）。"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 層ごとに import してはいけない層。
FORBIDDEN: dict[str, tuple[str, ...]] = {
    "src/domain": ("src.infra", "src.services", "src.gui", "src.controller", "src.app_controller"),
    "src/infra": ("src.services", "src.gui", "src.controller", "src.app_controller"),
    "src/services": ("src.gui", "src.controller", "src.app_controller"),
    "src/controller": ("src.gui",),
}


def _imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


class TestLayerDependencies(unittest.TestCase):
    def test_no_reverse_imports(self) -> None:
        violations: list[str] = []
        for layer, forbidden in FORBIDDEN.items():
            for path in sorted((ROOT / layer).rglob("*.py")):
                for module in _imported_modules(path):
                    if module.startswith(forbidden):
                        violations.append(f"{path.relative_to(ROOT)} → {module}")
        self.assertEqual(violations, [])


class TestRecentNav(unittest.TestCase):
    def test_merge_moves_duplicates_to_front_and_limits(self) -> None:
        from src.domain.recent_nav import merge_recent_tokens

        merged = merge_recent_tokens(["[Enter]", "[Tab]", "[Esc]"], "[Tab],[Ctrl+C]", limit=3)
        self.assertEqual(merged, ["[Tab]", "[Ctrl+C]", "[Enter]"])

    def test_split_keeps_commands_with_commas(self) -> None:
        from src.domain.recent_nav import split_recent_tokens

        parts = split_recent_tokens("[Table:1,氏名,key],[Tab]")
        self.assertEqual(len(parts), 2)
        self.assertTrue(parts[0].startswith("[Table:1"))
        self.assertEqual(split_recent_tokens("  "), [])

    def test_suggestions_use_registered_provider(self) -> None:
        from src.domain import nav_suggestions

        nav_suggestions.set_recent_tokens_provider(lambda: ["[Ctrl+Shift+Esc]"])
        try:
            tokens = [item.token for item in nav_suggestions._recent_suggestions()]
        finally:
            nav_suggestions.set_recent_tokens_provider(lambda: [])
        self.assertIn("[Ctrl+Shift+Esc]", tokens)


if __name__ == "__main__":
    unittest.main()
