"""Win32 API の型宣言を 1 か所にまとめている（64bit でハンドルが切り詰められないように）。"""

from __future__ import annotations

import ast
import ctypes
import pathlib
import unittest

from src.infra import win32_api

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"


class TestWin32ApiIsTheOnlyLoader(unittest.TestCase):
    def test_no_other_module_loads_dlls_or_declares_types(self) -> None:
        offenders: list[str] = []
        for path in SRC.rglob("*.py"):
            if path.name == "win32_api.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "WinDLL"
                ):
                    offenders.append(f"{path.relative_to(SRC)}:{node.lineno} WinDLL")
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Attribute) and target.attr in ("argtypes", "restype"):
                            offenders.append(f"{path.relative_to(SRC)}:{node.lineno} {target.attr}")
        self.assertEqual(offenders, [], "DLL の読み込みと型宣言は src/infra/win32_api.py に置く")

    def test_modules_share_one_dll_and_one_input_type(self) -> None:
        from src.infra import win_actions, win_clipboard, win_key, win_keyboard, win_window, win_window_snap

        for module in (win_actions, win_clipboard, win_key, win_keyboard, win_window, win_window_snap):
            self.assertIs(module.user32, win32_api.user32, module.__name__)
        self.assertIs(win_keyboard.INPUT, win32_api.INPUT)
        self.assertIs(win_key.INPUT, win32_api.INPUT)
        self.assertIs(win_window.EnumWindowsProc, win32_api.WNDENUMPROC)
        self.assertIs(win_actions.EnumWindowsProc, win32_api.WNDENUMPROC)

    def test_handle_functions_are_declared(self) -> None:
        declared = win32_api.declared_functions()
        for name in ("GetForegroundWindow", "GetAncestor", "WindowFromPoint", "FindWindowW", "SetWindowsHookExW"):
            self.assertIn(name, declared["user32"])
        self.assertIn("ImmGetDefaultIMEWnd", declared["imm32"])

    @unittest.skipUnless(ctypes.sizeof(ctypes.c_void_p) == 8 and hasattr(ctypes, "windll"), "64bit で確かめる")
    def test_input_size_on_64bit_windows(self) -> None:
        import sys

        if sys.platform != "win32":
            self.skipTest("Windows の型の大きさでだけ確かめられる")
        self.assertEqual(ctypes.sizeof(win32_api.INPUT), 40)


if __name__ == "__main__":
    unittest.main()
