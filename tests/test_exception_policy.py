"""広い except（Exception / BaseException）で例外を黙って捨てないこと（P1-11）。

広く受ける箇所は、次のどれかをする:
  - そのまま投げ直す（raise）
  - ログへ書く（write / write_exception / debug_log / _log_fault / log_exception）
  - 例外を呼び出し側へ渡すために持っておく（holder[...] = exc / list.append(exc)）
  - 失敗として数え、後でまとめて報告する（self_check の failed += 1 など）
"""

from __future__ import annotations

import ast
import pathlib
import unittest

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
LOGGERS = {"write", "write_exception", "debug_log", "_log_fault", "log_exception"}


def _is_broad(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    names = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(isinstance(name, ast.Name) and name.id in ("Exception", "BaseException") for name in names)


def _handles(handler: ast.ExceptHandler) -> bool:
    for node in ast.walk(ast.Module(body=handler.body, type_ignores=[])):
        if isinstance(node, ast.Raise):
            return True
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if name in LOGGERS:
                return True
            if name == "append" and handler.name and any(
                isinstance(arg, ast.Name) and arg.id == handler.name for arg in node.args
            ):
                return True
        if isinstance(node, ast.Assign) and handler.name:
            if isinstance(node.value, ast.Name) and node.value.id == handler.name:
                return True
        if isinstance(node, ast.AugAssign):
            return True
    return False


class TestNoSilentBroadExcept(unittest.TestCase):
    def test_every_broad_except_logs_reraises_or_hands_over(self) -> None:
        offenders: list[str] = []
        for path in sorted(SRC.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler) and _is_broad(node) and not _handles(node):
                    offenders.append(f"{path.relative_to(SRC)}:{node.lineno}")
        self.assertEqual(offenders, [], "広い except で例外を捨てている（ログに書くか投げ直す）")


if __name__ == "__main__":
    unittest.main()
