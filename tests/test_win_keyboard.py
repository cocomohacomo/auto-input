"""win_keyboard のテスト。"""

import ctypes
import sys
import unittest
from unittest.mock import MagicMock, patch

from src.infra import win_keyboard
from src.services import input_router


class TestWinKeyboardStructure(unittest.TestCase):
    """SendInput 用 INPUT 構造体サイズ。"""

    # 構造体の大きさは Windows の型の大きさで決まる（Linux では DWORD などが 8 バイトになる）。
    @unittest.skipUnless(sys.platform == "win32", "Windows の型の大きさでだけ確かめられる")
    def test_input_structure_size(self) -> None:
        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(win_keyboard.INPUT), expected)


class TestPressHotkeySpec(unittest.TestCase):
    """ホットキー送信シーケンス。"""

    @staticmethod
    def _input_vk(inp: win_keyboard.INPUT) -> int:
        vk = int(inp.ki.wVk)
        if vk != 0:
            return vk
        scan = int(inp.ki.wScan) & 0xFF
        mapped = int(win_keyboard.user32.MapVirtualKeyW(scan, 1))
        return mapped or scan

    def _capture_send_input(self, spec: str, *, repeat: int = 1) -> list[tuple[int, bool]]:
        events: list[tuple[int, bool]] = []

        def hook(count, ptr, size):
            for index in range(count):
                inp = ptr[index]
                is_up = bool(inp.ki.dwFlags & win_keyboard.KEYEVENTF_KEYUP)
                events.append((self._input_vk(inp), is_up))
            return count

        with patch.object(win_keyboard.user32, "SendInput", side_effect=hook):
            parts = spec.split("+")
            input_router.execute_chord_keys(parts[:-1], [parts[-1]] * repeat)
        return events

    def _assert_modifiers_held_last_key_repeated(
        self,
        events: list[tuple[int, bool]],
        *,
        mod_vks: list[int],
        key_vk: int,
        repeat: int,
    ) -> None:
        """先行キーは 1 回だけ DOWN、最後のキーのみ repeat 回。"""
        expected: list[tuple[int, bool]] = []
        for vk in mod_vks:
            expected.append((vk, False))
        for _ in range(repeat):
            expected.append((key_vk, False))
            expected.append((key_vk, True))
        for vk in reversed(mod_vks):
            expected.append((vk, True))
        self.assertEqual(events, expected)
        mod_downs = {vk: 0 for vk in mod_vks}
        key_downs = 0
        for vk, is_up in events:
            if is_up:
                continue
            if vk in mod_downs:
                mod_downs[vk] += 1
            elif vk == key_vk:
                key_downs += 1
        for vk in mod_vks:
            self.assertEqual(mod_downs[vk], 1, f"modifier {vk} must be held once")
        self.assertEqual(key_downs, repeat)

    def test_alt_tab_repeat_holds_modifier(self) -> None:
        events = self._capture_send_input("alt+tab", repeat=3)
        self._assert_modifiers_held_last_key_repeated(
            events,
            mod_vks=[win_keyboard.VK_LMENU],
            key_vk=win_keyboard.VK_TAB,
            repeat=3,
        )

    def test_ctrl_win_right_repeat_holds_ctrl_only(self) -> None:
        events: list[tuple[int, bool]] = []

        def hook(count, ptr, size):
            for index in range(count):
                inp = ptr[index]
                is_up = bool(inp.ki.dwFlags & win_keyboard.KEYEVENTF_KEYUP)
                events.append((self._input_vk(inp), is_up))
            return count

        with patch.object(win_keyboard.user32, "SendInput", side_effect=hook):
            with patch(
                "src.infra.win_virtual_desktop.move_virtual_desktop",
                return_value=2,
            ):
                input_router.execute_chord_keys(["ctrl", "win"], ["right", "right"])
        win_vks = {win_keyboard.VK_LWIN, 91, 0x5B}
        ctrl_vks = {win_keyboard.VK_LCONTROL, win_keyboard.VK_CONTROL, 162, 17}
        sent_vks = {vk for vk, _ in events}
        self.assertFalse(sent_vks & win_vks)
        self.assertFalse(any(vk in ctrl_vks for vk, is_up in events if not is_up))

    def test_three_modifiers_repeat_last_key_only(self) -> None:
        events = self._capture_send_input("ctrl+alt+shift+tab", repeat=4)
        self._assert_modifiers_held_last_key_repeated(
            events,
            mod_vks=[
                win_keyboard.VK_LCONTROL,
                win_keyboard.VK_LMENU,
                win_keyboard.VK_LSHIFT,
            ],
            key_vk=win_keyboard.VK_TAB,
            repeat=4,
        )

    def test_four_key_combo_from_parsed_token(self) -> None:
        from src.domain.nav_parse import chord_of, parse_nav_line

        chord = chord_of(parse_nav_line("[Ctrl+Alt+Shift+F1*4]")[0])
        spec = chord.spec
        repeat = chord.repeat
        events = self._capture_send_input(spec, repeat=repeat)
        self._assert_modifiers_held_last_key_repeated(
            events,
            mod_vks=[
                win_keyboard.VK_LCONTROL,
                win_keyboard.VK_LMENU,
                win_keyboard.VK_LSHIFT,
            ],
            key_vk=win_keyboard.VK_F1,
            repeat=4,
        )

    def test_press_chord_keys_holds_modifiers(self) -> None:
        events: list[tuple[int, bool]] = []

        def hook(count, ptr, size):
            for index in range(count):
                inp = ptr[index]
                is_up = bool(inp.ki.dwFlags & win_keyboard.KEYEVENTF_KEYUP)
                events.append((inp.ki.wVk, is_up))
            return count

        with patch.object(win_keyboard.user32, "SendInput", side_effect=hook):
            input_router.execute_chord_keys(["alt"], ["tab", "tab", "tab"])
        self._assert_modifiers_held_last_key_repeated(
            events,
            mod_vks=[win_keyboard.VK_LMENU],
            key_vk=win_keyboard.VK_TAB,
            repeat=3,
        )

    def test_press_shift_token(self) -> None:
        events: list[tuple[int, bool]] = []

        def hook(count, ptr, size):
            for index in range(count):
                inp = ptr[index]
                is_up = bool(inp.ki.dwFlags & win_keyboard.KEYEVENTF_KEYUP)
                events.append((inp.ki.wVk, is_up))
            return count

        with patch.object(win_keyboard.user32, "SendInput", side_effect=hook):
            win_keyboard.press_token("shift")
        self.assertEqual(
            events,
            [(win_keyboard.VK_SHIFT, False), (win_keyboard.VK_SHIFT, True)],
        )


class TestPhysicalRelease(unittest.TestCase):
    """開始ホットキー離し待ち。"""

    def test_physical_vks_include_modifiers_and_trigger(self) -> None:
        vks = win_keyboard.physical_vks_for_trigger(0x0002 | 0x0004, ord("I"))
        self.assertIn(win_keyboard.VK_LCONTROL, vks)
        self.assertIn(win_keyboard.VK_LSHIFT, vks)
        self.assertIn(win_keyboard.VK_LWIN, vks)
        self.assertIn(ord("I"), vks)

    @patch("src.infra.win_keyboard.time.sleep")
    @patch("src.infra.win_keyboard._is_vk_down", side_effect=[True, True, False, False])
    def test_wait_for_physical_release_until_up(
        self,
        _down,
        _sleep,
    ) -> None:
        win_keyboard.wait_for_physical_release(
            [win_keyboard.VK_LCONTROL],
            timeout_sec=1.0,
        )
        self.assertGreaterEqual(_down.call_count, 3)

    @patch("src.infra.win_keyboard._is_vk_down", return_value=True)
    def test_wait_for_physical_release_timeout_raises(
        self,
        _down: MagicMock,
    ) -> None:
        with self.assertRaises(win_keyboard.KeyboardError) as ctx:
            win_keyboard.wait_for_physical_release(
                [win_keyboard.VK_LCONTROL],
                timeout_sec=0,
            )
        self.assertIn("押されたまま", str(ctx.exception))

    @patch("src.infra.win_keyboard.time.sleep")
    @patch("src.infra.win_keyboard.user32.GetAsyncKeyState", return_value=0)
    def test_wait_until_tracked_key_is_up(
        self,
        _async_state: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        from src.infra import physical_keys

        physical_keys.clear()
        physical_keys.note_key(ord("I"), is_up=False)

        def _release(_sec: float) -> None:
            physical_keys.note_key(ord("I"), is_up=True)

        mock_sleep.side_effect = _release
        try:
            win_keyboard.wait_for_physical_release(
                [ord("I")],
                timeout_sec=1.0,
            )
        finally:
            physical_keys.clear()
        self.assertGreaterEqual(mock_sleep.call_count, 1)

    def test_tracked_side_key_counts_as_generic_modifier(self) -> None:
        from src.infra import physical_keys

        physical_keys.clear()
        try:
            physical_keys.note_key(physical_keys.VK_LCONTROL, is_up=False)
            self.assertTrue(physical_keys.is_down(physical_keys.VK_CONTROL))
            with patch(
                "src.infra.win_keyboard.user32.GetAsyncKeyState",
                return_value=0,
            ):
                self.assertTrue(
                    win_keyboard._is_vk_down(physical_keys.VK_CONTROL),
                )
        finally:
            physical_keys.clear()


class TestCommandErrorTraps(unittest.TestCase):
    """解釈できないコマンドは送らず止める。"""

    @patch(
        "src.infra.image_match.win32_capture.virtual_screen_rect",
        return_value=(0, 0, 1920, 1080),
    )
    @patch("src.infra.win_keyboard._check_failsafe")
    @patch("src.infra.win_keyboard.user32.SendInput", return_value=0)
    def test_click_at_rejects_send_failure(
        self,
        _send: MagicMock,
        _failsafe: object,
        _rect: object,
    ) -> None:
        with self.assertRaises(win_keyboard.KeyboardError):
            win_keyboard.click_at(10, 10)

    @patch(
        "src.infra.image_match.win32_capture.virtual_screen_rect",
        return_value=(0, 0, 1920, 1080),
    )
    @patch("src.infra.win_keyboard._check_failsafe")
    def test_click_at_releases_button_if_only_down_was_injected(
        self,
        _failsafe: object,
        _rect: object,
    ) -> None:
        release_flags: list[int] = []

        def send(count: int, events: object, _size: int) -> int:
            if int(count) == 1:
                release_flags.append(int(events[0].mi.dwFlags))  # type: ignore[index]
            return 1

        with patch(
            "src.infra.win_keyboard.user32.SendInput",
            side_effect=send,
        ):
            with self.assertRaises(win_keyboard.KeyboardError):
                win_keyboard.click_at(10, 10)
        self.assertEqual(len(release_flags), 1)
        flags = release_flags[0]
        self.assertTrue(flags & win_keyboard.MOUSEEVENTF_LEFTUP)
        self.assertFalse(flags & win_keyboard.MOUSEEVENTF_LEFTDOWN)

    @patch("src.infra.win_keyboard._check_failsafe")
    def test_send_vk_releases_key_if_only_down_was_injected(
        self,
        _failsafe: object,
    ) -> None:
        release_flags: list[int] = []

        def send(count: int, events: object, _size: int) -> int:
            if int(count) == 1:
                release_flags.append(int(events[0].ki.dwFlags))  # type: ignore[index]
            return 1

        with patch(
            "src.infra.win_keyboard.user32.SendInput",
            side_effect=send,
        ):
            with self.assertRaises(win_keyboard.KeyboardError):
                win_keyboard._send_vk(ord("A"))
        self.assertEqual(release_flags, [win_keyboard.KEYEVENTF_KEYUP])

    @patch(
        "src.infra.image_match.win32_capture.virtual_screen_rect",
        return_value=(0, 0, 1920, 1080),
    )
    @patch("src.infra.win_keyboard._check_failsafe")
    def test_click_at_sends_absolute_move(
        self,
        _failsafe: object,
        _rect: object,
    ) -> None:
        captured: dict[str, int] = {}

        def _capture(count: int, events: object, _size: int) -> int:
            first = events[0].mi  # type: ignore[index]
            captured["count"] = int(count)
            captured["flags"] = int(first.dwFlags)
            captured["dx"] = int(first.dx)
            captured["dy"] = int(first.dy)
            return int(count)

        with patch(
            "src.infra.win_keyboard.user32.SendInput",
            side_effect=_capture,
        ):
            win_keyboard.click_at(0, 0)
        move = (
            win_keyboard.MOUSEEVENTF_MOVE
            | win_keyboard.MOUSEEVENTF_ABSOLUTE
            | win_keyboard.MOUSEEVENTF_VIRTUALDESK
            | win_keyboard.MOUSEEVENTF_LEFTDOWN
        )
        self.assertEqual(captured["count"], 2)
        self.assertEqual(captured["flags"], move)
        self.assertEqual(captured["dx"], 0)
        self.assertEqual(captured["dy"], 0)

    def test_unknown_key_raises(self) -> None:
        with self.assertRaises(win_keyboard.KeyboardError) as ctx:
            win_keyboard.press_token("notakey")
        self.assertIn("notakey", str(ctx.exception))

    def test_hotkey_without_modifier_raises(self) -> None:
        with self.assertRaises(win_keyboard.KeyboardError):
            input_router.execute_chord_keys([], ["tab"])

    def test_hold_without_action_raises(self) -> None:
        with self.assertRaises(win_keyboard.KeyboardError):
            input_router.execute_chord_keys(["ctrl"], [])
