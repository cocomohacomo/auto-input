"""[Table] / [Data] の送信方法・値の型は、どちらを先に書いても同じ意味（旧メモ Q-05）。

以前は「値の型, 送信方法」の順しか読まず、[Table:1,type,date] の type が黙って捨てられ、
キー入力のつもりが貼り付けで送られていた。
"""

from __future__ import annotations

import unittest

from src.domain.nav_parse import parse_nav_line, validate_nav_line, value_send_mode
from src.domain.nav_parse.tokens import data_token_value_kind
from src.domain.nav_parse.validation import QUALIFIER_CONFLICT


class TestQualifierOrder(unittest.TestCase):
    def test_either_order_means_the_same(self) -> None:
        for written, normalized, mode, kind in (
            ("[Table:1,type,date]", "[Table:1,date,type]", "type", "date"),
            ("[Table:1,date,type]", "[Table:1,date,type]", "type", "date"),
            ("[Table:1,key,serial]", "[Table:1,serial,key]", "key", "serial"),
            ("[Data:sheet1,A1,type,text]", "[Data:sheet1,A1,text,type]", "type", "text"),
        ):
            with self.subTest(written=written):
                result = validate_nav_line(written)
                self.assertTrue(result.ok, result.error_message)
                self.assertEqual(result.normalized, normalized)
                token = parse_nav_line(written)[0]
                self.assertEqual(value_send_mode(token), mode)
                self.assertEqual(data_token_value_kind(token), kind)

    def test_each_still_works_in_any_order(self) -> None:
        result = validate_nav_line("[Table:1,key,date,each=Tab]")
        self.assertTrue(result.ok, result.error_message)
        self.assertEqual(result.normalized, "[Table:1,date,key,each=Tab]")

    def test_two_of_the_same_kind_is_an_error(self) -> None:
        for written in ("[Table:1,type,key]", "[Table:1,date,text]", "[Data:2,key,paste]"):
            with self.subTest(written=written):
                result = validate_nav_line(written)
                self.assertFalse(result.ok)
                self.assertEqual(result.error_message, QUALIFIER_CONFLICT)

    def test_label_is_still_display_only(self) -> None:
        self.assertEqual(value_send_mode(parse_nav_line("[Table:1,氏名,type]")[0]), "type")

    def test_qualifier_before_the_label_is_kept(self) -> None:
        # 以前は [Table:1,date,氏名] の date が黙って捨てられていた。
        for written, normalized in (
            ("[Table:1,date,氏名]", "[Table:1,date]"),
            ("[Table:1,type,氏名,date]", "[Table:1,date,type]"),
            ("[Data:3,key,氏名]", "[Table:3,key]"),
        ):
            with self.subTest(written=written):
                result = validate_nav_line(written)
                self.assertTrue(result.ok, result.error_message)
                self.assertEqual(result.normalized, normalized)

    def test_cell_reference_is_unchanged(self) -> None:
        self.assertEqual(validate_nav_line("[Data:3,A1]").normalized, "[Data:3,A1]")


if __name__ == "__main__":
    unittest.main()
