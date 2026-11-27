"""配布・起動パスの薄い煙テスト（実 SendInput は行わない）。"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestE2ESmoke(unittest.TestCase):
    """エントリと主要モジュールの import / 構文チェック。"""

    def test_main_compiles(self) -> None:
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        ast.parse(source)

    def test_package_imports(self) -> None:
        from src.app_controller import AppController
        from src.domain.nav_parse import validate_nav_line
        from src.gui.app import run_app
        from src.infra.setting_store import CONFIG_VERSION, load_settings
        from src.paths import APP_VERSION
        from src.services.input_engine import InputEngine

        self.assertTrue(APP_VERSION)
        self.assertEqual(CONFIG_VERSION, 3)
        self.assertTrue(callable(run_app))
        self.assertTrue(callable(validate_nav_line))
        self.assertTrue(callable(AppController))
        self.assertTrue(callable(InputEngine))
        self.assertTrue(callable(load_settings))

    def test_nav_parse_package_layout(self) -> None:
        package = ROOT / "src" / "domain" / "nav_parse"
        self.assertTrue((package / "__init__.py").is_file())
        self.assertTrue((package / "constants.py").is_file())
        self.assertTrue((package / "providers.py").is_file())
        self.assertTrue((package / "cell_ref.py").is_file())

    def test_requirements_lock_exists(self) -> None:
        lock = ROOT / "requirements.lock"
        self.assertTrue(lock.is_file())
        text = lock.read_text(encoding="utf-8")
        self.assertIn("openpyxl==", text)
        self.assertIn("numpy==", text)
        # 画像マッチは numpy で行う（R-01）。OpenCV は配布物に入れない。
        self.assertNotIn("opencv", text)


if __name__ == "__main__":
    unittest.main()
