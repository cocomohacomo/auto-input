"""画像一致からクリック座標までの対応。"""

import unittest
from contextlib import nullcontext
from unittest.mock import MagicMock, patch

from src.domain.image_template import ImageTemplate
from src.infra.image_match.pillow_engine import MatchResult
from src.infra.image_match.win32_capture import ScreenScale


class TestImageClickCoordinates(unittest.TestCase):
    """対象ウィンドウの今の矩形の中心をクリックする。"""

    def _template(self) -> dict[str, ImageTemplate]:
        return {
            "1": ImageTemplate(template_id="1", label="a", data="x"),
        }

    def test_stale_rect_is_replaced_by_current_window(self) -> None:
        from src.infra.image_click import press_image_token

        grab = ImageStub((800, 600))
        scale = ScreenScale.from_sizes(
            origin=(0, 0),
            logical_size=(800, 600),
            image_size=(800, 600),
        )
        match = MatchResult(10, 20, 0.99, template_width=20, template_height=10)
        with (
            patch("src.infra.image_click.physical_screen", nullcontext),
            patch("src.infra.image_click.decode_png", return_value=MagicMock()),
            patch(
                "src.infra.image_click.grab_virtual_screen",
                return_value=(grab, scale),
            ),
            patch(
                "src.infra.image_click.get_image_match_engine",
                return_value=MagicMock(),
            ),
            patch("src.infra.image_click.run_locate", return_value=match),
            patch(
                "src.infra.win_window.get_window_rect",
                return_value=(100, 40, 300, 200),
            ),
            patch("src.infra.image_click.win_keyboard.click_at") as click,
        ):
            template_id = press_image_token(
                "image:1",
                templates=self._template(),
                engine_name="opencv",
                window_rect=(0, 0, 10, 10),
                target_hwnd=42,
            )
        self.assertEqual(template_id, "1")
        click.assert_called_once_with(120, 65, button="left", double=False)
        self.assertEqual(grab.crop.call_args[0][0], (100, 40, 300, 200))

    def test_full_desktop_ignores_other_windows(self) -> None:
        from src.infra.image_click import press_image_token

        grab = ImageStub((3840, 1080))
        scale = ScreenScale.from_sizes(
            origin=(-1920, 0),
            logical_size=(3840, 1080),
            image_size=(3840, 1080),
        )
        match = MatchResult(40, 30, 0.99, template_width=20, template_height=10)
        with (
            patch("src.infra.image_click.physical_screen", nullcontext),
            patch("src.infra.image_click.decode_png", return_value=MagicMock()),
            patch(
                "src.infra.image_click.grab_virtual_screen",
                return_value=(grab, scale),
            ),
            patch(
                "src.infra.image_click.virtual_screen_rect",
                return_value=(-1920, 0, 1920, 1080),
            ),
            patch(
                "src.infra.image_click.get_image_match_engine",
                return_value=MagicMock(),
            ),
            patch("src.infra.image_click.run_locate", return_value=match),
            patch("src.infra.win_window.get_window_rect") as window_rect,
            patch("src.infra.image_click.win_keyboard.click_at") as click,
        ):
            press_image_token(
                "image:1:right",
                templates=self._template(),
                engine_name="opencv",
                window_rect=(0, 0, 10, 10),
                target_hwnd=42,
                full_desktop=True,
            )
        window_rect.assert_not_called()
        click.assert_called_once_with(
            -1870,
            35,
            button="right",
            double=False,
        )


class ImageStub:
    """crop だけを記録する画面画像。"""

    def __init__(self, size: tuple[int, int]) -> None:
        self.size = size
        self.crop = MagicMock(return_value=MagicMock())

    def close(self) -> None:
        return None


class TestPhysicalScreen(unittest.TestCase):
    """DPI 切替はスレッドだけ、終わったら戻す。"""

    def test_restores_previous_context(self) -> None:
        from src.infra.dpi_context import physical_screen

        user32 = MagicMock()
        user32.SetThreadDpiAwarenessContext.return_value = 7
        with patch("src.infra.dpi_context.ctypes.WinDLL", return_value=user32):
            with physical_screen():
                user32.SetThreadDpiAwarenessContext.assert_called_once()
        self.assertEqual(user32.SetThreadDpiAwarenessContext.call_count, 2)
        self.assertEqual(
            user32.SetThreadDpiAwarenessContext.call_args_list[1].args[0],
            7,
        )

    def test_missing_api_is_a_no_op(self) -> None:
        from src.infra.dpi_context import physical_screen

        with patch("src.infra.dpi_context.ctypes.WinDLL", return_value=object()):
            with physical_screen():
                return
