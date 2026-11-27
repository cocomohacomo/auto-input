"""画面キャプチャの DPI スケール変換テスト。"""

import unittest

from src.infra.image_match.win32_capture import (
    ScreenScale,
    clamp_bbox,
    match_click_screen_xy,
    overlay_selection_to_image_bbox,
    tk_bbox_to_image_bbox,
)


class TestScreenScale(unittest.TestCase):
    """user32 座標とスクリーンショット画素の対応。"""

    def test_identity_mapping(self) -> None:
        scale = ScreenScale.from_sizes(
            origin=(0, 0),
            logical_size=(1920, 1080),
            image_size=(1920, 1080),
        )
        self.assertEqual(scale.scale_x, 1.0)
        self.assertEqual(
            scale.screen_to_image_bbox((100, 40, 300, 200)),
            (100, 40, 300, 200),
        )
        self.assertEqual(scale.image_to_screen(100, 40), (100, 40))

    def test_maps_150_percent_scale(self) -> None:
        scale = ScreenScale.from_sizes(
            origin=(0, 0),
            logical_size=(1280, 720),
            image_size=(1920, 1080),
        )
        self.assertAlmostEqual(scale.scale_x, 1.5)
        self.assertEqual(
            scale.screen_to_image_bbox((100, 40, 300, 200)),
            (150, 60, 450, 300),
        )
        self.assertEqual(scale.image_to_screen(150, 60), (100, 40))

    def test_virtual_origin(self) -> None:
        scale = ScreenScale.from_sizes(
            origin=(-100, 0),
            logical_size=(1000, 800),
            image_size=(1000, 800),
        )
        self.assertEqual(
            scale.screen_to_image_bbox((-50, 10, 50, 90)),
            (50, 10, 150, 90),
        )


class TestTkBboxToImageBbox(unittest.TestCase):
    """オーバーレイ選択とスクリーンショットの対応。"""

    def test_overlay_150_percent(self) -> None:
        box = tk_bbox_to_image_bbox(
            (100, 40, 300, 200),
            overlay_root=(0, 0),
            overlay_size=(1280, 720),
            image_size=(1920, 1080),
        )
        self.assertEqual(box, (150, 60, 450, 300))

    def test_overlay_identity(self) -> None:
        box = tk_bbox_to_image_bbox(
            (10, 20, 110, 80),
            overlay_root=(0, 0),
            overlay_size=(800, 600),
            image_size=(800, 600),
        )
        self.assertEqual(box, (10, 20, 110, 80))

    def test_selection_150_percent_full_overlay(self) -> None:
        scale = ScreenScale.from_sizes(
            origin=(0, 0),
            logical_size=(1280, 720),
            image_size=(1920, 1080),
        )
        box = overlay_selection_to_image_bbox(
            (100, 40, 300, 200),
            overlay_root=(0, 0),
            overlay_size=(1280, 720),
            scale=scale,
        )
        self.assertEqual(box, (150, 60, 450, 300))

    def test_selection_primary_of_virtual_screen(self) -> None:
        scale = ScreenScale.from_sizes(
            origin=(0, 0),
            logical_size=(3840, 1080),
            image_size=(3840, 1080),
        )
        box = overlay_selection_to_image_bbox(
            (100, 40, 300, 200),
            overlay_root=(0, 0),
            overlay_size=(1920, 1080),
            scale=scale,
        )
        self.assertEqual(box, (100, 40, 300, 200))

    def test_selection_second_monitor_150_percent(self) -> None:
        scale = ScreenScale.from_sizes(
            origin=(0, 0),
            logical_size=(2560, 720),
            image_size=(3840, 1080),
        )
        box = overlay_selection_to_image_bbox(
            (1380, 40, 1580, 200),
            overlay_root=(1280, 0),
            overlay_size=(1280, 720),
            scale=scale,
        )
        self.assertEqual(box, (2070, 60, 2370, 300))


class TestClampAndClick(unittest.TestCase):
    """crop 範囲とクリック座標。"""

    def test_clamp_bbox(self) -> None:
        self.assertEqual(
            clamp_bbox((-10, -5, 50, 40), (100, 80)),
            (0, 0, 50, 40),
        )
        self.assertIsNone(clamp_bbox((10, 10, 10, 20), (100, 80)))

    def test_match_click_identity(self) -> None:
        scale = ScreenScale.from_sizes(
            origin=(0, 0),
            logical_size=(800, 600),
            image_size=(800, 600),
        )
        x, y = match_click_screen_xy(
            scale=scale,
            region_box=(100, 50, 400, 300),
            match_x=20,
            match_y=10,
            template_width=40,
            template_height=20,
        )
        self.assertEqual((x, y), (140, 70))

    def test_match_click_scaled(self) -> None:
        scale = ScreenScale.from_sizes(
            origin=(0, 0),
            logical_size=(800, 600),
            image_size=(1600, 1200),
        )
        x, y = match_click_screen_xy(
            scale=scale,
            region_box=(200, 100, 800, 600),
            match_x=40,
            match_y=20,
            template_width=80,
            template_height=40,
        )
        self.assertEqual((x, y), (140, 70))

    def test_match_click_on_monitor_left_of_primary(self) -> None:
        scale = ScreenScale.from_sizes(
            origin=(-1920, 0),
            logical_size=(3840, 1080),
            image_size=(3840, 1080),
        )
        x, y = match_click_screen_xy(
            scale=scale,
            region_box=(420, 100, 820, 500),
            match_x=40,
            match_y=30,
            template_width=20,
            template_height=10,
            offset_x=2,
            offset_y=-1,
        )
        self.assertEqual((x, y), (-1448, 134))


if __name__ == "__main__":
    unittest.main()
