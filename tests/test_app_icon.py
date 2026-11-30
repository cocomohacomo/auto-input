"""アプリのアイコン（exe・ウィンドウ）。"""

from __future__ import annotations

import sys
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


class TestIconFiles(unittest.TestCase):
    def test_ico_has_all_sizes(self) -> None:
        with Image.open(ROOT / "assets" / "app.ico") as image:
            sizes = set(image.info["sizes"])
        for size in (16, 24, 32, 48, 256):
            self.assertIn((size, size), sizes)

    def test_pngs_exist_with_transparent_corners(self) -> None:
        for name, size in (("app.png", 256), ("app_32.png", 32)):
            with Image.open(ROOT / "assets" / name) as image:
                self.assertEqual(image.size, (size, size))
                self.assertEqual(image.convert("RGBA").getpixel((0, 0))[3], 0)

    def test_generator_renders_every_size(self) -> None:
        sys.path.insert(0, str(ROOT))
        from tools.make_icon import ICO_SIZES, render

        for size in ICO_SIZES:
            self.assertEqual(render(size).size, (size, size))

    def test_spec_bundles_icon(self) -> None:
        spec = (ROOT / "Auto-Input.spec").read_text(encoding="utf-8")
        self.assertIn("icon='assets/app.ico'", spec)
        for name in ("app.ico", "app.png", "app_32.png"):
            self.assertIn(f"('assets/{name}', 'assets')", spec)


class TestResourcePath(unittest.TestCase):
    def test_uses_meipass_when_frozen(self) -> None:
        from src.paths import resource_path

        with patch.object(sys, "_MEIPASS", "/tmp/bundle", create=True):
            self.assertEqual(resource_path("assets/app.ico"), Path("/tmp/bundle/assets/app.ico"))
        self.assertEqual(resource_path("assets/app.ico"), ROOT / "assets" / "app.ico")


class TestApplyIcon(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tk.Tk()

    def tearDown(self) -> None:
        self.root.destroy()

    def test_windows_uses_ico_as_default_for_all_windows(self) -> None:
        from src.gui import app_icon

        with patch.object(app_icon.sys, "platform", "win32"), patch.object(self.root, "iconbitmap") as iconbitmap:
            images = app_icon.apply_app_icon(self.root)
        iconbitmap.assert_called_once_with(default=str(ROOT / "assets" / "app.ico"))
        self.assertEqual(images, [])

    def test_other_platforms_use_png_iconphoto(self) -> None:
        from src.gui import app_icon

        with patch.object(app_icon.sys, "platform", "linux"), patch.object(self.root, "iconphoto") as iconphoto:
            images = app_icon.apply_app_icon(self.root)
        self.assertEqual(len(images), 2)
        self.assertTrue(iconphoto.call_args.args[0])  # True: 後で開くウィンドウにも

    def test_main_window_keeps_icon_images(self) -> None:
        import pathlib
        import tempfile

        with patch(
            "src.infra.setting_store.config_path",
            return_value=pathlib.Path(tempfile.mkdtemp()) / "config.json",
        ):
            from src.gui.app import AutoInputApp

            app = AutoInputApp(self.root)
            self.assertTrue(hasattr(app, "_icon_images"))
            app.controller.shutdown(skip_save=True)


if __name__ == "__main__":
    unittest.main()
