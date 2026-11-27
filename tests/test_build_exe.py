"""build_exe の不要パッケージ検出。"""

from __future__ import annotations

import subprocess
import unittest
from unittest.mock import patch

import build_exe


class TestInstalledUnwanted(unittest.TestCase):
    def test_reports_only_unwanted_case_insensitive(self) -> None:
        out = "numpy==2.1.0\nlxml==5.3.0\npyyaml==6.0\nPillow==11.0\n"
        completed = subprocess.CompletedProcess([], 0, stdout=out, stderr="")
        with patch("build_exe.subprocess.run", return_value=completed):
            self.assertEqual(build_exe.installed_unwanted("python"), ["lxml", "PyYAML"])

    def test_clean_env_reports_nothing(self) -> None:
        completed = subprocess.CompletedProcess([], 0, stdout="numpy==2.1.0\n", stderr="")
        with patch("build_exe.subprocess.run", return_value=completed):
            self.assertEqual(build_exe.installed_unwanted("python"), [])


if __name__ == "__main__":
    unittest.main()
