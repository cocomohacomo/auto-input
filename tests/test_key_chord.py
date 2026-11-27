"""キー組み合わせ（KeyChord）の内部表現統一のテスト。"""

import unittest
from unittest.mock import MagicMock, patch

from src.domain.key_chord import (
    KeyChord,
    KeyChordError,
    chord_token,
    is_chord_token,
    parse_chord_token,
    repeated_chord_token,
)
from src.domain.nav_parse import normalize_nav_line, parse_nav_line


class TestKeyChordModel(unittest.TestCase):
    """KeyChord の正規化。"""

    def test_hold_is_canonical_order_modifiers_first(self) -> None:
        chord = KeyChord.of(["Win", "a", "Shift", "control"], ["s"])
        self.assertEqual(chord.hold, ("ctrl", "shift", "win", "a"))
        self.assertEqual(chord.modifiers, ("ctrl", "shift", "win"))
        self.assertEqual(chord.extra_hold, ("a",))

    def test_duplicate_hold_keys_are_removed(self) -> None:
        chord = KeyChord.of(["ctrl", "Ctrl"], ["c"])
        self.assertEqual(chord.hold, ("ctrl",))

    def test_repeat_and_spec(self) -> None:
        chord = parse_chord_token(repeated_chord_token(["alt"], "tab", repeat=3))
        self.assertTrue(chord.is_uniform)
        self.assertEqual(chord.repeat, 3)
        self.assertEqual(chord.spec, "alt+tab")
        mixed = KeyChord.of(["alt"], ["tab", "left"])
        self.assertFalse(mixed.is_uniform)
        self.assertEqual(mixed.repeat, 1)

    def test_token_round_trip(self) -> None:
        token = chord_token(["Win", "Ctrl"], ["Right", "Right"])
        self.assertEqual(token, "chord:ctrl+win|right|right")
        self.assertTrue(is_chord_token(token))
        self.assertEqual(parse_chord_token(token).to_token(), token)

    def test_empty_hold_or_actions_is_error(self) -> None:
        with self.assertRaises(KeyChordError):
            KeyChord.of([], ["tab"])
        with self.assertRaises(KeyChordError):
            KeyChord.of(["ctrl"], [])

    def test_clipboard_update(self) -> None:
        self.assertTrue(KeyChord.of(["ctrl"], ["c"]).updates_clipboard)
        self.assertTrue(KeyChord.of(["ctrl"], ["x"]).updates_clipboard)
        self.assertTrue(KeyChord.of(["ctrl"], ["c", "c"]).updates_clipboard)
        self.assertFalse(KeyChord.of(["ctrl"], ["v"]).updates_clipboard)
        self.assertFalse(
            KeyChord.of(["ctrl", "shift"], ["c"]).updates_clipboard,
        )


class TestNotationsShareOneRepresentation(unittest.TestCase):
    """記法が違っても、同じ操作は同じ内部トークンになる。"""

    def assert_same(self, *notations: str) -> None:
        tokens = [parse_nav_line(text) for text in notations]
        for text, parsed in zip(notations, tokens):
            self.assertEqual(parsed, tokens[0], text)

    def test_ctrl_c(self) -> None:
        self.assert_same("[Ctrl+C]", "^c", "[^c]", "[ctrl+c]", "[Control+C]")
        self.assertEqual(parse_nav_line("^c"), ["chord:ctrl|c"])

    def test_alt_tab_repeat(self) -> None:
        self.assert_same("[Alt+Tab*3]", "!Tab*3", "[!Tab*3]")

    def test_win_up(self) -> None:
        self.assert_same("[Win+Up]", "#+Up", "(#)+Up", "[(Win)+Up]", "[Win→Up]")

    def test_modifier_order_does_not_matter(self) -> None:
        self.assert_same("[Shift+Win+S]", "[Win+Shift+S]")
        self.assertEqual(normalize_nav_line("[Win+Shift+S]"), "[Shift+Win+S]")

    def test_no_hotkey_or_hold_prefix_remains(self) -> None:
        line = "^c,[Ctrl+V],[Alt+Tab*3],#+Up,[(Alt)+Tab+Left],[a+b+c]"
        for token in parse_nav_line(line):
            self.assertTrue(is_chord_token(token), token)


class TestChordNormalizationRoundTrip(unittest.TestCase):
    """正規化した表記を読み直しても同じ操作になる。"""

    CASES = (
        "[Ctrl+C]",
        "^c*2",
        "[Alt+Tab*3]",
        "[Ctrl+Win+Right*2]",
        "[Shift+Win+S]",
        "[a+b+c]",
        "[(Alt)+Tab+Left]",
        "[Alt->Tab->Left]",
        "[(Ctrl+Shift)+Tab+Tab+Left]",
    )

    def test_round_trip(self) -> None:
        for text in self.CASES:
            tokens = parse_nav_line(text)
            self.assertTrue(tokens, text)
            normalized = normalize_nav_line(text)
            self.assertEqual(parse_nav_line(normalized), tokens, text)

    def test_mixed_actions_use_paren_notation(self) -> None:
        # [Alt+Tab+Left] だと Alt+Tab を押したまま Left になってしまう。
        self.assertEqual(
            normalize_nav_line("[(Alt)+Tab+Left]"),
            "[(Alt)+Tab+Left]",
        )
        self.assertNotEqual(
            parse_nav_line("[Alt+Tab+Left]"),
            parse_nav_line("[(Alt)+Tab+Left]"),
        )


class TestChordSending(unittest.TestCase):
    """送信層は押下キーとアクション列だけを見る。"""

    @patch("src.infra.hardware_keyboard.send_chord_hold")
    @patch("src.infra.win_keyboard._check_failsafe")
    @patch("src.infra.win_keyboard._grant_foreground_permission")
    def test_non_modifier_hold_keys_are_pressed(
        self,
        _grant: MagicMock,
        _safe: MagicMock,
        hold: MagicMock,
    ) -> None:
        from src.infra.hardware_keyboard import send_chord_from_names

        send_chord_from_names(["a", "b"], ["c"])
        hold.assert_called_once()
        held_vks, action_vks = hold.call_args.args[:2]
        self.assertEqual(held_vks, [ord("A"), ord("B")])
        self.assertEqual(action_vks, [ord("C")])

    @patch("src.infra.hardware_keyboard.send_chord_hold")
    @patch("src.infra.win_keyboard._check_failsafe")
    @patch("src.infra.win_keyboard._grant_foreground_permission")
    def test_modifiers_pressed_before_other_hold_keys(
        self,
        _grant: MagicMock,
        _safe: MagicMock,
        hold: MagicMock,
    ) -> None:
        from src.infra import win_keyboard
        from src.infra.hardware_keyboard import send_chord_from_names

        send_chord_from_names(["a", "ctrl"], ["c"])
        held_vks = hold.call_args.args[0]
        self.assertEqual(held_vks, [win_keyboard.VK_LCONTROL, ord("A")])

    @patch("src.infra.hardware_keyboard.send_chord_from_names")
    def test_router_sends_parsed_chord(self, send: MagicMock) -> None:
        from src.services.input_router import execute_token

        for text in ("^c", "[Ctrl+C]"):
            send.reset_mock()
            execute_token(parse_nav_line(text)[0])
            send.assert_called_once_with(["ctrl"], ["c"])


if __name__ == "__main__":
    unittest.main()
