"""解析済みトークンの型付きの表現（R-35 / P2-15 の段階 1）。"""

from __future__ import annotations

import unittest

from src.domain.nav_catalog import NAV_COMMAND_CATALOG
from src.domain.nav_parse import format_commands, format_nav_line, parse_nav_commands, parse_nav_line
from src.domain.nav_parse.command import CommandKind, to_command, to_commands


class TestTypedCommand(unittest.TestCase):
    def kinds(self, line: str) -> list[CommandKind]:
        return [command.kind for command in to_commands(parse_nav_line(line))]

    def test_each_kind(self) -> None:
        K = CommandKind
        self.assertEqual(self.kinds("[Tab][Win+Up]"), [K.KEY, K.CHORD])
        self.assertEqual(self.kinds("[Table:1][Data:sheet1,A1]"), [K.DATA, K.DATA])
        self.assertEqual(self.kinds("[50][Stop][Skip:2]"), [K.DELAY, K.STOP, K.SKIP])
        self.assertEqual(self.kinds("[Image:1,skip][WaitImage:1,skip]"), [K.IMAGE, K.WAIT_IMAGE])
        self.assertEqual(self.kinds("[Now][CurrentSheet][CurrentRowUp:1]"), [K.NOW, K.CURRENT_SHEET, K.CURRENT_ROW])
        self.assertEqual(self.kinds("[Loop:2],[Tab],[EndLoop]"), [K.LOOP_START, K.KEY, K.LOOP_END])
        self.assertEqual(self.kinds('[Run:"a.exe"],[Click:1,2]'), [K.ACTION, K.ACTION])

    def test_details(self) -> None:
        delay = to_commands(parse_nav_line("[250]"))[0]
        self.assertEqual(delay.ms, 250)
        run = to_commands(parse_nav_line('[Run:"a.exe","-x"]'))[0]
        self.assertEqual((run.action, run.args), ("run", ("a.exe", "-x")))
        text = to_command("text:こんにちは")
        self.assertEqual((text.kind, text.text, text.is_value), (CommandKind.TEXT, "こんにちは", True))
        table = to_commands(parse_nav_line("[Table:1,type]"))[0]
        self.assertEqual((table.kind, table.send_mode), (CommandKind.DATA, "type"))

    def test_every_catalog_example_has_a_kind_and_keeps_its_token(self) -> None:
        for suggestion in NAV_COMMAND_CATALOG:
            commands = parse_nav_commands(suggestion.token)
            self.assertEqual([item.token for item in commands], parse_nav_line(suggestion.token))
            for command in commands:
                self.assertIs(type(command.kind), CommandKind)
                if ":" in command.token and command.kind is CommandKind.KEY:
                    self.fail(f"{suggestion.token} の {command.token} が単独キーに分類された")

    def test_typed_parser_and_formatter_match_legacy_adapter(self) -> None:
        examples = (
            "[Tab][Win+Up]",
            '[Run:"a.exe","-x"],[Click:1,2]',
            '["日本語, カンマ"]',
            "[Table:1,type,each=Tab]",
            "[Image:1,skip],[WaitImage:2,rest]",
            "[Loop:2],[Tab],[EndLoop]",
            "^c",
            "[Now:yyyyMMdd],[CurrentSheet]",
        )
        for line in examples:
            commands = parse_nav_commands(line)
            self.assertEqual(format_commands(commands), format_nav_line(parse_nav_line(line)))

    def test_key_chord_and_image_payloads_are_parsed_once(self) -> None:
        commands = parse_nav_commands("[Tab*3][Ctrl+C][Image:1,rest][WaitImage:2]")
        self.assertEqual([item.kind for item in commands], [
            CommandKind.KEY, CommandKind.CHORD, CommandKind.IMAGE, CommandKind.WAIT_IMAGE,
        ])
        key, chord, image, wait_image = commands
        self.assertEqual((key.key, key.repeat), ("tab", 3))
        self.assertEqual((chord.chord_hold, chord.chord_actions), (("ctrl",), ("c",)))
        self.assertTrue(chord.clipboard_update)
        self.assertEqual((image.image_template_id, image.image_miss_mode), ("1", "rest"))
        self.assertEqual((wait_image.image_template_id, wait_image.image_miss_mode), ("2", ""))

    def test_loop_validation_uses_typed_command_kind(self) -> None:
        from src.domain.nav_parse.validation import (
            _loop_balance_error,
            _loop_balance_error_commands,
        )

        examples = (
            "[Loop:2],[Tab],[EndLoop]",
            "[EndLoop]",
            "[LoopRows]",
            "[Loop:2],[Loop:3],[EndLoop]",
        )
        for line in examples:
            commands = parse_nav_commands(line)
            self.assertEqual(
                _loop_balance_error_commands(commands),
                _loop_balance_error([command.token for command in commands]),
            )

    def test_loop_command_fields_and_typed_end_lookup(self) -> None:
        from src.domain.loop_control import find_command_loop_end

        unlimited, zero, rows = parse_nav_commands("[Loop],[Loop:0],[LoopRows]")
        self.assertEqual(unlimited.loop_count, -1)
        self.assertEqual(zero.loop_count, 0)
        self.assertTrue(rows.loop_rows)
        nested = parse_nav_commands("[Loop:2],[Tab],[Loop:3],[Enter],[EndLoop],[EndLoop]")
        self.assertEqual(find_command_loop_end(nested, 0), 5)
        self.assertEqual(find_command_loop_end(nested, 2), 4)

    def test_typed_loop_validation_matches_string_adapters(self) -> None:
        from src.domain.loop_control import (
            count_loop_wraps_rows_error,
            count_loop_wraps_rows_error_commands,
            unlimited_loop_without_action_error,
            unlimited_loop_without_action_error_commands,
        )

        count_lines = ["[Loop:2]", "[LoopRows]", "[EndLoop]", "[EndLoop]"]
        typed_count = [parse_nav_commands(line) for line in count_lines]
        legacy_count = [parse_nav_line(line) for line in count_lines]
        self.assertEqual(
            count_loop_wraps_rows_error_commands(typed_count),
            count_loop_wraps_rows_error(legacy_count),
        )

        unlimited_lines = ["[Loop]", "[50]", "[EndLoop]"]
        typed_unlimited = [parse_nav_commands(line) for line in unlimited_lines]
        legacy_unlimited = [parse_nav_line(line) for line in unlimited_lines]
        self.assertEqual(
            unlimited_loop_without_action_error_commands(typed_unlimited),
            unlimited_loop_without_action_error(legacy_unlimited),
        )

    def test_recording_helpers_keep_string_token_compatibility(self) -> None:
        from src.domain.recording import _merge_repeats, _parse_one

        self.assertEqual(_parse_one("[Tab][Enter]"), ["tab", "enter"])
        merged = _merge_repeats(["tab", "tab"])
        self.assertEqual(len(merged), 1)
        self.assertEqual(format_nav_line(merged), "[Tab*2]")

    def test_legacy_token_list_is_a_fresh_mutable_adapter(self) -> None:
        first = parse_nav_line("[Tab][Enter]")
        first.clear()
        self.assertEqual(parse_nav_line("[Tab][Enter]"), ["tab", "enter"])


if __name__ == "__main__":
    unittest.main()
