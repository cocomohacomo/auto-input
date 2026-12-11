"""[Image:ID,skip] 不一致スキップのテスト。"""

from __future__ import annotations

from unittest.mock import MagicMock, patch
import unittest

from src.domain.nav_parse import (
    image_token_parts,
    image_token_skip_on_miss,
    normalize_nav_line,
    parse_nav_line,
)
from src.infra.image_match.result import ImageMatchError, ImageMatchNotFound
from src.messages import IMAGE_MISS_SKIPPED


class TestImageSkipParse(unittest.TestCase):
    """パースと正規化。"""

    def test_parse_and_normalize_skip(self) -> None:
        tokens = parse_nav_line("[Image:1,skip]")
        self.assertEqual(tokens, ["image:1:skip"])
        self.assertTrue(image_token_skip_on_miss(tokens[0]))
        self.assertEqual(
            image_token_parts(tokens[0])[6],
            True,
        )
        self.assertEqual(
            normalize_nav_line("[Image:1,skip]"),
            "[Image:1,skip]",
        )

    def test_skip_with_click_and_timeout(self) -> None:
        token = parse_nav_line(
            "[Image:btn,0.9,2000,right,skip]",
        )[0]
        parts = image_token_parts(token)
        self.assertEqual(parts[0], "btn")
        self.assertEqual(parts[1], 0.9)
        self.assertEqual(parts[2], 2000)
        self.assertEqual(parts[3], "right")
        self.assertTrue(parts[6])
        self.assertEqual(
            normalize_nav_line("[Image:btn,0.9,2000,right,skip]"),
            "[Image:btn,0.9,2000,right,skip]",
        )

    def test_wait_image_skip(self) -> None:
        token = parse_nav_line("[WaitImage:1,skip]")[0]
        self.assertEqual(token, "waitimage:1:skip")
        self.assertTrue(image_token_skip_on_miss(token))
        self.assertEqual(
            normalize_nav_line("[WaitImage:1,skip]"),
            "[WaitImage:1,skip]",
        )


class TestImageSkipExecution(unittest.TestCase):
    """不一致時の続行。"""

    @patch("src.infra.image_click.win_keyboard.click_at")
    @patch("src.infra.image_click._locate_image_token")
    def test_press_skip_returns_none(
        self,
        locate: MagicMock,
        click_at: MagicMock,
    ) -> None:
        from src.infra.image_click import press_image_token

        locate.side_effect = ImageMatchNotFound("画像が見つかりません")
        result = press_image_token(
            "image:1:skip",
            templates={},
            window_rect=(0, 0, 100, 100),
        )
        self.assertIsNone(result)
        click_at.assert_not_called()

    @patch("src.infra.image_click.win_keyboard.click_at")
    @patch("src.infra.image_click._locate_image_token")
    def test_press_without_skip_raises(
        self,
        locate: MagicMock,
        click_at: MagicMock,
    ) -> None:
        from src.infra.image_click import press_image_token

        locate.side_effect = ImageMatchNotFound("画像が見つかりません")
        with self.assertRaises(ImageMatchNotFound):
            press_image_token(
                "image:1",
                templates={},
                window_rect=(0, 0, 100, 100),
            )
        click_at.assert_not_called()

    @patch("src.infra.image_click.win_keyboard.click_at")
    @patch("src.infra.image_click._locate_image_token")
    def test_skip_does_not_hide_ambiguous_match(
        self,
        locate: MagicMock,
        click_at: MagicMock,
    ) -> None:
        from src.infra.image_click import press_image_token

        locate.side_effect = ImageMatchError("画像の一致位置が曖昧です")
        with self.assertRaisesRegex(ImageMatchError, "曖昧"):
            press_image_token(
                "image:1:skip",
                templates={},
                window_rect=(0, 0, 100, 100),
            )
        click_at.assert_not_called()

    def test_engine_notices_on_skip(self) -> None:
        from src.domain.models import ExecutionContext, WindowTarget
        from src.services.input_engine import InputEngine

        notices: list[str] = []
        engine = InputEngine(on_notice=notices.append)
        with patch(
            "src.services.input_engine.press_image_token",
            return_value=None,
        ):
            result = engine._run_image_token(
                "image:ok:skip",
                target=WindowTarget(1, "t", width=10, height=10),
                context=ExecutionContext(image_templates={}),
            )
        self.assertIsNone(result)
        self.assertEqual(
            notices,
            [f"{IMAGE_MISS_SKIPPED}: ok"],
        )


if __name__ == "__main__":
    unittest.main()
