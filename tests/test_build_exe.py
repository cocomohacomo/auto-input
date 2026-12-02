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


class TestSelfCheckAfterBuild(unittest.TestCase):
    """Windows ではビルドの後に exe --self-check を走らせ、失敗ならビルドも失敗にする。"""

    def test_failure_is_reported(self) -> None:
        from pathlib import Path

        failed = subprocess.CompletedProcess(args=[], returncode=1)
        with patch.object(build_exe.sys, "platform", "win32"), patch(
            "build_exe.subprocess.run", return_value=failed
        ) as run:
            self.assertEqual(build_exe.self_check(Path("Auto-Input.exe")), 1)
        self.assertIn("--self-check", run.call_args.args[0])

    def test_success_and_non_windows(self) -> None:
        from pathlib import Path

        ok = subprocess.CompletedProcess(args=[], returncode=0)
        with patch.object(build_exe.sys, "platform", "win32"), patch("build_exe.subprocess.run", return_value=ok):
            self.assertEqual(build_exe.self_check(Path("Auto-Input.exe")), 0)
        with patch.object(build_exe.sys, "platform", "linux"), patch("build_exe.subprocess.run") as run:
            self.assertEqual(build_exe.self_check(Path("Auto-Input.exe")), 0)
        run.assert_not_called()
