"""hotkey_listener のテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from src.domain.trigger_parse import HotkeySpec, parse_hotkey
from src.infra.hotkey_listener import HotkeyListener


class TestHotkeyListener(unittest.TestCase):
    """ホットキー監視。"""

    @patch("src.infra.hotkey_listener.user32.UnregisterHotKey")
    @patch("src.infra.hotkey_listener.user32.RegisterHotKey", return_value=1)
    def test_register_on_start(
        self,
        mock_register: MagicMock,
        _unregister: MagicMock,
    ) -> None:
        fired: list[bool] = []
        listener = HotkeyListener(
            parse_hotkey("Ctrl+Shift+I"),
            lambda: fired.append(True),
            is_enabled=lambda: True,
        )
        listener._register()
        mock_register.assert_called_once()
        args = mock_register.call_args[0]
        self.assertEqual(args[1], 1)
        self.assertEqual(args[3], ord("I"))

    @patch("src.infra.hotkey_listener.uninstall_hook")
    @patch("src.infra.hotkey_listener.install_hook", return_value=True)
    @patch("src.infra.hotkey_listener.user32.UnregisterHotKey")
    @patch("src.infra.hotkey_listener.user32.RegisterHotKey", return_value=0)
    def test_start_reports_register_failure(
        self,
        _register: MagicMock,
        _unregister: MagicMock,
        _install: MagicMock,
        _uninstall: MagicMock,
    ) -> None:
        listener = HotkeyListener(
            parse_hotkey("Ctrl+Shift+I"),
            lambda: None,
        )
        try:
            self.assertFalse(listener.start())
        finally:
            listener.stop()

    @patch("src.infra.hotkey_listener.uninstall_hook")
    @patch("src.infra.hotkey_listener.install_hook", return_value=True)
    @patch("src.infra.hotkey_listener.user32.PeekMessageW", return_value=1)
    @patch("src.infra.hotkey_listener.user32.UnregisterHotKey")
    @patch("src.infra.hotkey_listener.user32.RegisterHotKey", return_value=0)
    def test_message_queue_is_created_before_register(
        self,
        mock_register: MagicMock,
        _unregister: MagicMock,
        mock_peek: MagicMock,
        _install: MagicMock,
        _uninstall: MagicMock,
    ) -> None:
        order: list[str] = []

        def peek(*_args: object, **_kwargs: object) -> int:
            order.append("peek")
            return 1

        def register(*_args: object, **_kwargs: object) -> int:
            order.append("register")
            return 0

        mock_peek.side_effect = peek
        mock_register.side_effect = register
        listener = HotkeyListener(
            parse_hotkey("Ctrl+Shift+I"),
            lambda: None,
        )
        try:
            self.assertFalse(listener.start())
        finally:
            listener.stop()
        self.assertEqual(order, ["peek", "register"])

    @patch("src.infra.hotkey_listener.uninstall_hook")
    @patch("src.infra.hotkey_listener.install_hook", return_value=True)
    @patch("src.infra.hotkey_listener.user32.PeekMessageW")
    def test_start_returns_when_queue_setup_fails(
        self,
        mock_peek: MagicMock,
        _install: MagicMock,
        _uninstall: MagicMock,
    ) -> None:
        mock_peek.side_effect = OSError("queue")
        listener = HotkeyListener(
            parse_hotkey("Ctrl+Shift+I"),
            lambda: None,
        )
        self.assertFalse(listener.start())

    @patch("src.infra.hotkey_listener.uninstall_hook")
    @patch("src.infra.hotkey_listener.install_hook", return_value=True)
    @patch("src.infra.hotkey_listener.user32.PeekMessageW", return_value=1)
    @patch(
        "src.infra.hotkey_listener.user32.GetMessageW",
        side_effect=OSError("loop"),
    )
    @patch("src.infra.hotkey_listener.user32.UnregisterHotKey")
    @patch("src.infra.hotkey_listener.user32.RegisterHotKey", return_value=1)
    def test_unregisters_when_message_loop_fails(
        self,
        _register: MagicMock,
        unregister: MagicMock,
        _get_message: MagicMock,
        _peek: MagicMock,
        _install: MagicMock,
        _uninstall: MagicMock,
    ) -> None:
        listener = HotkeyListener(
            parse_hotkey("Ctrl+Shift+I"),
            lambda: None,
        )
        self.assertFalse(listener.start())
        self.assertGreaterEqual(unregister.call_count, 2)

    def test_callback_error_does_not_escape(self) -> None:
        def fail() -> None:
            raise RuntimeError("callback")

        listener = HotkeyListener(parse_hotkey("Ctrl+Shift+I"), fail)
        listener._dispatch_hotkey()


if __name__ == "__main__":
    unittest.main()
