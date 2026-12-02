"""解析済みトークンの型付きの表現（R-35 / P2-15 の段階 1）。"""

from __future__ import annotations

import unittest

from src.domain.nav_catalog import NAV_COMMAND_CATALOG
from src.domain.nav_parse import parse_nav_line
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
            for token in parse_nav_line(suggestion.token):
                command = to_command(token)
                self.assertIs(type(command.kind), CommandKind)
                self.assertEqual(command.token, token)
                if ":" in token and command.kind is CommandKind.KEY:
                    self.fail(f"{suggestion.token} の {token} が単独キーに分類された")


if __name__ == "__main__":
    unittest.main()
