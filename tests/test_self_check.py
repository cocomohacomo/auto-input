"""Auto-Input.exe --self-check の部品確認（ビルド後に主要な部品が動くか）。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from src import self_check


class TestSelfCheck(unittest.TestCase):
    def test_all_checks_pass_here(self) -> None:
        self.assertEqual(self_check.run_self_check(), 0)

    def test_a_failing_part_gives_exit_code_1(self) -> None:
        def broken() -> None:
            raise ImportError("No module named 'numpy._core._exceptions'")

        with patch.object(self_check, "CHECKS", (("numpy", broken),)):
            self.assertEqual(self_check.run_self_check(), 1)

    def test_main_runs_self_check_without_opening_the_window(self) -> None:
        import main

        with patch("sys.argv", ["Auto-Input.exe", "--self-check"]), patch(
            "src.self_check.run_self_check", return_value=0
        ), patch("src.gui.app.run_app") as run_app:
            with self.assertRaises(SystemExit) as caught:
                main.main()
        self.assertEqual(caught.exception.code, 0)
        run_app.assert_not_called()


if __name__ == "__main__":
    unittest.main()
