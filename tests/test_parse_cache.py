"""解析・検査の結果を覚えておく（画面更新の速度）ときの決まり。"""

from __future__ import annotations

import unittest

from src.domain.nav_parse import nav_line_error, parse_nav_line, set_nav_label_providers, validate_nav_line
from src.domain.nav_parse.parser import _parse_text
from src.domain.nav_parse.providers import reset_nav_label_providers
from src.domain.scope import find_invalid_command

LINES = [
    "[Tab],[Enter]",
    '[Table:1],["文字"],[Ctrl+C]',
    "[Loop:3],[Tab],[EndLoop]",
    "[Loop],[Tab]",
    "[Tabb]",
    "^c^v",
    "[Data:sheet1,A1,text]",
    "[CurrentRowDown:1],[Table:2,key,each=Tab]",
]


class TestParseCache(unittest.TestCase):
    def tearDown(self) -> None:
        reset_nav_label_providers()

    def test_same_result_as_without_cache(self) -> None:
        for line in LINES:
            with self.subTest(line=line):
                self.assertEqual(parse_nav_line(line), _parse_text(line.strip()))
                self.assertEqual(parse_nav_line(line), parse_nav_line(line))

    def test_returns_a_new_list_each_time(self) -> None:
        first = parse_nav_line("[Tab],[Enter]")
        first.append("broken")
        self.assertEqual(parse_nav_line("[Tab],[Enter]"), ["tab", "enter"])

    def test_error_check_matches_full_validation(self) -> None:
        for line in LINES:
            with self.subTest(line=line):
                full = validate_nav_line(line)
                error = nav_line_error(line)
                self.assertEqual(full.ok, error is None)
                if error is not None:
                    self.assertEqual(error, full)

    def test_image_lines_follow_registered_labels(self) -> None:
        # 登録済みのラベルと同じ語は書き間違いではない。ラベルが変われば判定も変わる（覚えておかない）。
        line = "[Image:1,rigth]"
        set_nav_label_providers(image_label=lambda _tid: None)
        self.assertIsNotNone(nav_line_error(line))
        set_nav_label_providers(image_label=lambda _tid: "rigth")
        self.assertIsNone(nav_line_error(line))
        self.assertIsNone(find_invalid_command([line]))


if __name__ == "__main__":
    unittest.main()
