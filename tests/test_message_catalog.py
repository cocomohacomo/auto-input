"""利用者に見せる文（「。」で終わるもの）は、コントローラー層では src/messages.py に置く（P1-10）。

画面部品のラベルや、状態表示を組み立てる断片（status_view など）は対象外。
"""

from __future__ import annotations

import ast
import pathlib
import unittest

CONTROLLER = pathlib.Path(__file__).resolve().parents[1] / "src" / "controller"


def _docstrings(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


class TestControllerMessagesAreCentralized(unittest.TestCase):
    def test_no_sentence_literals_in_the_controller(self) -> None:
        offenders: list[str] = []
        for path in sorted(CONTROLLER.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = _docstrings(tree)
            inside_fstring = {id(n) for j in ast.walk(tree) if isinstance(j, ast.JoinedStr) for n in ast.walk(j)}
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and node.value.endswith("。")
                    and id(node) not in docs
                    and id(node) not in inside_fstring
                ):
                    offenders.append(f"{path.name}:{node.lineno} {node.value!r}")
        self.assertEqual(offenders, [], "src/messages.py に定数として置く")


if __name__ == "__main__":
    unittest.main()
