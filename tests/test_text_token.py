"""文字列トークン送信のテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from src.infra import win_keyboard


class TestTextTokenKeyboard(unittest.TestCase):
    """文字列トークン。"""

    @patch("src.infra.win_keyboard.type_text")
    def test_press_text_token(self, mock_type_text: MagicMock) -> None:
        from src.services.input_router import execute_token

        execute_token("text:こんにちは")
        mock_type_text.assert_called_once_with("こんにちは")

    @patch("src.infra.win_keyboard._send_unicode_units")
    @patch("src.infra.win_keyboard._check_failsafe")
    def test_type_text_sends_utf16_units(
        self,
        _failsafe: MagicMock,
        mock_send: MagicMock,
    ) -> None:
        win_keyboard.type_text("A")
        mock_send.assert_called_once_with([65])

    @patch("src.infra.win_keyboard._send_unicode_units")
    @patch("src.infra.win_keyboard._check_failsafe")
    def test_type_text_sends_each_character(
        self,
        _failsafe: MagicMock,
        mock_send: MagicMock,
    ) -> None:
        win_keyboard.type_text("AB")
        self.assertEqual(
            [call.args[0] for call in mock_send.call_args_list],
            [[65], [66]],
        )

    def test_chunk_keeps_surrogate_pair(self) -> None:
        units = win_keyboard._utf16_units("😀")
        self.assertEqual(len(units), 2)
        chunks = win_keyboard._chunk_utf16_units(units, 1)
        self.assertEqual(chunks, [units])


if __name__ == "__main__":
    unittest.main()
