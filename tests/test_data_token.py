"""[Table:N] / [Data:sheet,A1] トークンのテスト。"""

import unittest

from src.domain.nav_parse import (
    data_cell_parts,
    data_token_index,
    data_token_mode,
    format_nav_line,
    has_data_tokens,
    is_data_cell_token,
    is_data_column_token,
    is_data_token,
    normalize_cell_address,
    normalize_nav_line,
    parse_nav_line,
    set_nav_label_providers,
    validate_nav_line,
)


class TestDataToken(unittest.TestCase):
    """Data トークンのパース・検証。"""

    def setUp(self) -> None:
        set_nav_label_providers(data_name=lambda _: None, image_label=lambda _: None)

    def test_parse_data_token(self) -> None:
        tokens = parse_nav_line("[Tab],[Data:1],[Data:12]")
        self.assertIn("table:1", tokens)
        self.assertIn("table:12", tokens)

    def test_is_data_token(self) -> None:
        self.assertTrue(is_data_token("table:3"))
        self.assertTrue(is_data_token("data:3"))
        self.assertFalse(is_data_token("tab"))

    def test_data_token_index(self) -> None:
        self.assertEqual(data_token_index("table:5"), 5)
        self.assertEqual(data_token_index("data:5"), 5)

    def test_format_nav_line(self) -> None:
        line = format_nav_line(["tab", "table:2"])
        self.assertIn("[Table:2]", line)

    def test_has_data_tokens(self) -> None:
        self.assertTrue(has_data_tokens("[Data:1]"))
        self.assertFalse(has_data_tokens("[Tab]"))
        self.assertFalse(has_data_tokens('["see [Data:1]"]'))

    def test_validate_rejects_non_integer_id(self) -> None:
        result = validate_nav_line("[Data:name]")
        self.assertFalse(result.ok)

    def test_parse_cell_data_token(self) -> None:
        from src.domain.nav_parse import (
            data_cell_parts,
            data_token_mode,
            is_data_cell_token,
            is_data_column_token,
            normalize_nav_line,
        )

        tokens = parse_nav_line("[Data:sheet1,A2]")
        self.assertEqual(len(tokens), 1)
        self.assertTrue(is_data_cell_token(tokens[0]))
        self.assertFalse(is_data_column_token(tokens[0]))
        sheet, address, mode = data_cell_parts(tokens[0])
        self.assertEqual(sheet, "sheet1")
        self.assertEqual(address, "A2")
        self.assertEqual(mode, "paste")
        self.assertEqual(normalize_nav_line("[Data:sheet1,a2]"), "[Data:sheet1,A2]")

    def test_parse_cell_data_token_with_mode(self) -> None:
        from src.domain.nav_parse import data_token_mode, normalize_nav_line

        tokens = parse_nav_line("[Data:請求書,$B$12,type]")
        self.assertEqual(data_token_mode(tokens[0]), "type")
        self.assertEqual(
            normalize_nav_line("[Data:請求書,$b$12,type]"),
            "[Data:請求書,B12,type]",
        )

    def test_numeric_sheet_with_cell_address_is_cell_ref(self) -> None:
        from src.domain.nav_parse import (
            data_cell_parts,
            is_data_cell_token,
            is_data_column_token,
            normalize_nav_line,
        )

        tokens = parse_nav_line("[Data:1,A2]")
        self.assertTrue(is_data_cell_token(tokens[0]))
        self.assertFalse(is_data_column_token(tokens[0]))
        sheet, address, mode = data_cell_parts(tokens[0])
        self.assertEqual(sheet, "1")
        self.assertEqual(address, "A2")
        self.assertEqual(mode, "paste")
        self.assertEqual(normalize_nav_line("[Data:1,A2]"), "[Data:1,A2]")

    def test_zero_padded_sheet_stays_cell_not_column_header(self) -> None:
        from src.domain.nav_parse import (
            data_cell_parts,
            is_data_cell_token,
            normalize_nav_line,
        )

        set_nav_label_providers(
            data_name=lambda data_id: (
                "1行目の値" if data_id == 4 else None
            ),
        )
        try:
            tokens = parse_nav_line("[Data:04,A2]")
            self.assertEqual(len(tokens), 1)
            self.assertTrue(is_data_cell_token(tokens[0]))
            sheet, address, _mode = data_cell_parts(tokens[0])
            self.assertEqual(sheet, "04")
            self.assertEqual(address, "A2")
            self.assertEqual(
                normalize_nav_line("[Data:04,A2]"),
                "[Data:04,A2]",
            )
            self.assertEqual(normalize_nav_line("[Data:4]"), "[Table:4,1行目の値]")
            self.assertEqual(
                parse_nav_line("[Data:4,氏名]"),
                ["table:4"],
            )
            self.assertEqual(
                normalize_nav_line("[Data:4,氏名]"),
                "[Table:4,1行目の値]",
            )
        finally:
            set_nav_label_providers(
                data_name=lambda _: None,
                image_label=lambda _: None,
            )

    def test_column_form_without_address_stays_column(self) -> None:
        self.assertEqual(parse_nav_line("[Data:4]"), ["table:4"])
        self.assertEqual(parse_nav_line("[Data:4,type]"), ["table:4:type"])
        self.assertEqual(parse_nav_line("[Data:4,氏名]"), ["table:4"])
        self.assertEqual(
            parse_nav_line("[Data:4,氏名,type]"),
            ["table:4:type"],
        )

    def test_sheet_name_with_comma(self) -> None:
        from src.domain.nav_parse import data_token_sheet

        tokens = parse_nav_line("[Data:売上,東京,B5]")
        self.assertEqual(data_token_sheet(tokens[0]), "売上,東京")

    def test_has_data_tokens_includes_cell_form(self) -> None:
        self.assertTrue(has_data_tokens("[Data:sheet1,A2]"))

    def test_validate_rejects_invalid_cell_address(self) -> None:
        result = validate_nav_line("[Data:sheet1,1A]")
        self.assertFalse(result.ok)


class TestDataColumnVsCellDiscrimination(unittest.TestCase):
    """末尾フィールドが A1 番地ならセル、それ以外は列 ID。"""

    def setUp(self) -> None:
        set_nav_label_providers(
            data_name=lambda _: None,
            image_label=lambda _: None,
        )

    def _parse_one(self, line: str) -> str:
        tokens = parse_nav_line(line)
        self.assertEqual(len(tokens), 1, line)
        return tokens[0]

    def _assert_column(
        self,
        line: str,
        data_id: int,
        *,
        mode: str = "paste",
        token: str | None = None,
    ) -> None:
        parsed = self._parse_one(line)
        self.assertTrue(is_data_column_token(parsed), line)
        self.assertFalse(is_data_cell_token(parsed), line)
        self.assertEqual(data_token_index(parsed), data_id, line)
        self.assertEqual(data_token_mode(parsed), mode, line)
        if token is not None:
            self.assertEqual(parsed, token, line)

    def _assert_cell(
        self,
        line: str,
        sheet: str,
        address: str,
        *,
        mode: str = "paste",
    ) -> None:
        parsed = self._parse_one(line)
        self.assertTrue(is_data_cell_token(parsed), line)
        self.assertFalse(is_data_column_token(parsed), line)
        with self.assertRaises(ValueError):
            data_token_index(parsed)
        got_sheet, got_address, got_mode = data_cell_parts(parsed)
        self.assertEqual(got_sheet, sheet, line)
        self.assertEqual(got_address, address, line)
        self.assertEqual(got_mode, mode, line)

    def _assert_fail(self, line: str) -> None:
        self.assertEqual(parse_nav_line(line), [])
        result = validate_nav_line(line)
        self.assertFalse(result.ok, line)

    def test_address_like_labels_become_cell_refs(self) -> None:
        """A1 に見えるラベルは仕様どおりセル参照（列ラベル不可）。"""
        cases = {
            "A1": "A1",
            "B12": "B12",
            "$A$1": "A1",
            "AA100": "AA100",
            "XFD1": "XFD1",
            "IV1": "IV1",
            "AAA1": "AAA1",
        }
        for label, address in cases.items():
            with self.subTest(label=label):
                self.assertEqual(
                    normalize_cell_address(label),
                    address,
                )
                self._assert_cell(f"[Data:1,{label}]", "1", address)
                self.assertEqual(
                    normalize_nav_line(f"[Data:1,{label}]"),
                    f"[Data:1,{address}]",
                )

    def test_non_address_labels_stay_column(self) -> None:
        labels = [
            "氏名",
            "A",
            "AA",
            "1",
            "1A",
            "A0",
            "AAAA1",
            "C3PO",
            "A1B",
            "日本語",
            "XFE1",
            "IV",
        ]
        for label in labels:
            with self.subTest(label=label):
                self.assertIsNone(normalize_cell_address(label))
                self._assert_column(
                    f"[Data:1,{label}]",
                    1,
                    token="table:1",
                )

    def test_modes_on_column_and_cell(self) -> None:
        self._assert_column("[Data:1,type]", 1, mode="type")
        self._assert_column("[Data:1,append]", 1, mode="append")
        self._assert_column("[Data:1,paste]", 1, mode="paste")
        self.assertEqual(
            normalize_nav_line("[Data:1,paste]"),
            "[Table:1]",
        )
        self._assert_cell(
            "[Data:sheet,A2,type]",
            "sheet",
            "A2",
            mode="type",
        )
        self._assert_cell("[Data:1,A2,type]", "1", "A2", mode="type")
        self._assert_cell(
            "[Data:1,A2,append]",
            "1",
            "A2",
            mode="append",
        )
        self._assert_cell("[Data:1,A2,paste]", "1", "A2")
        self.assertEqual(
            normalize_nav_line("[Data:1,A2,paste]"),
            "[Data:1,A2]",
        )

    def test_three_or_more_fields(self) -> None:
        self._assert_column("[Data:1,氏名,type]", 1, mode="type")
        self._assert_cell("[Data:売上,東京,B5]", "売上,東京", "B5")
        # 末尾が番地でないため列 ID。A2 はラベルとして捨てられる。
        self._assert_column("[Data:1,A2,氏名]", 1, token="table:1")
        # 末尾が番地なのでシート名「1,氏名」のセル参照。
        self._assert_cell("[Data:1,氏名,A2]", "1,氏名", "A2")

    def test_numeric_sheet_with_address(self) -> None:
        self._assert_cell("[Data:04,A2]", "04", "A2")
        self._assert_cell("[Data:08,B12]", "08", "B12")
        self._assert_cell("[Data:1,A2]", "1", "A2")
        self._assert_cell(
            "[Data:04,A2,type]",
            "04",
            "A2",
            mode="type",
        )

    def test_zero_padded_without_address_is_column(self) -> None:
        self._assert_column("[Data:04]", 4, token="table:4")
        self._assert_column("[Data:08]", 8, token="table:8")
        self.assertEqual(normalize_nav_line("[Data:04]"), "[Table:4]")
        self._assert_fail("[Data:0]")
        self._assert_fail("[Data:00]")

    def test_nested_now_sheet(self) -> None:
        self._assert_cell("[Data:[Now:00],A2]", "now:00", "A2")
        self.assertEqual(
            normalize_nav_line("[Data:[Now:00],A2]"),
            "[Data:[Now:00],A2]",
        )

    def test_whitespace_and_case(self) -> None:
        self._assert_cell("[Data: 1 , a2 ]", "1", "A2")
        self._assert_column("[Data: 1]", 1, token="table:1")
        self._assert_column("[Data:1 ]", 1, token="table:1")
        self._assert_column("[Data: 1, type]", 1, mode="type")
        self._assert_cell("[data:1,a2]", "1", "A2")
        self.assertEqual(
            normalize_nav_line("[Data: 1 , a2 ]"),
            "[Data:1,A2]",
        )

    def test_invalid_address_without_integer_prefix_fails(self) -> None:
        self._assert_fail("[Data:sheet,1A]")
        self._assert_fail("[Data:sheet,A]")
        self._assert_fail("[Data:sheet,A0]")

    def test_sheet_named_type_or_a1(self) -> None:
        self._assert_cell("[Data:type,A2]", "type", "A2")
        self._assert_cell("[Data:A1,B2]", "A1", "B2")
        self._assert_fail("[Data:type]")
        self._assert_fail("[Data:A1]")
        self._assert_cell(
            "[Data:type,A1,type]",
            "type",
            "A1",
            mode="type",
        )
        self._assert_cell("[Data:A1,B2,type]", "A1", "B2", mode="type")
        # type が末尾でないためモードではなくシート名の一部。
        self._assert_cell("[Data:1,type,A2]", "1,type", "A2")


class TestDataValueKinds(unittest.TestCase):
    """名前付き値型 date / datetime / time / serial / text。"""

    def setUp(self) -> None:
        set_nav_label_providers(
            data_name=lambda _: None,
            image_label=lambda _: None,
        )

    def test_column_value_kinds(self) -> None:
        from src.domain.nav_parse import data_token_value_kind

        self.assertEqual(parse_nav_line("[Data:1,date]"), ["table:1:date"])
        self.assertEqual(
            parse_nav_line("[Data:1,date,type]"),
            ["table:1:date:type"],
        )
        self.assertEqual(
            data_token_value_kind(parse_nav_line("[Data:1]")[0]),
            "display",
        )
        self.assertEqual(
            data_token_value_kind(parse_nav_line("[Data:1,datetime]")[0]),
            "datetime",
        )
        self.assertEqual(
            normalize_nav_line("[Data:1,DATE,TYPE]"),
            "[Table:1,date,type]",
        )
        self.assertEqual(
            normalize_nav_line("[Data:1,paste]"),
            "[Table:1]",
        )

    def test_cell_value_kinds(self) -> None:
        from src.domain.nav_parse import data_token_value_kind

        tokens = parse_nav_line("[Data:sheet,B2,serial]")
        self.assertTrue(is_data_cell_token(tokens[0]))
        sheet, address, mode = data_cell_parts(tokens[0])
        self.assertEqual(sheet, "sheet")
        self.assertEqual(address, "B2")
        self.assertEqual(mode, "paste")
        self.assertEqual(data_token_value_kind(tokens[0]), "serial")
        self.assertEqual(
            normalize_nav_line("[Data:sheet,B2,text,append]"),
            "[Data:sheet,B2,text,append]",
        )

    def test_numeric_sheet_with_kind_stays_cell(self) -> None:
        tokens = parse_nav_line("[Data:1,A2,date]")
        self.assertTrue(is_data_cell_token(tokens[0]))
        sheet, address, mode = data_cell_parts(tokens[0])
        self.assertEqual((sheet, address, mode), ("1", "A2", "paste"))
        self.assertEqual(
            normalize_nav_line("[Data:1,A2,date,type]"),
            "[Data:1,A2,date,type]",
        )

    def test_label_then_kind_stays_column(self) -> None:
        self.assertEqual(
            parse_nav_line("[Data:1,氏名,date]"),
            ["table:1:date"],
        )
        self.assertEqual(
            normalize_nav_line("[Data:1,氏名,date]"),
            "[Table:1,date]",
        )


class TestTableToken(unittest.TestCase):
    """[Table:N] が列専用。旧 [Data:N] は Table へ正規化。"""

    def setUp(self) -> None:
        set_nav_label_providers(
            data_name=lambda _: None,
            image_label=lambda _: None,
        )

    def test_parse_table_canonical(self) -> None:
        self.assertEqual(parse_nav_line("[Table:1]"), ["table:1"])
        self.assertEqual(
            parse_nav_line("[Table:1,type]"),
            ["table:1:type"],
        )
        self.assertEqual(
            normalize_nav_line("[table:2]"),
            "[Table:2]",
        )

    def test_legacy_data_column_normalizes_to_table(self) -> None:
        self.assertEqual(parse_nav_line("[Data:1]"), ["table:1"])
        self.assertEqual(normalize_nav_line("[Data:1]"), "[Table:1]")
        self.assertEqual(
            normalize_nav_line("[Data:1,type]"),
            "[Table:1,type]",
        )

    def test_table_with_address_like_label_stays_column(self) -> None:
        tokens = parse_nav_line("[Table:1,A2]")
        self.assertEqual(tokens, ["table:1"])
        self.assertTrue(is_data_column_token(tokens[0]))
        self.assertFalse(is_data_cell_token(tokens[0]))

    def test_data_with_address_stays_cell(self) -> None:
        tokens = parse_nav_line("[Data:1,A2]")
        self.assertTrue(is_data_cell_token(tokens[0]))

    def test_csv_stem_sheet_is_cell_ref(self) -> None:
        tokens = parse_nav_line("[Data:sample,B2]")
        self.assertTrue(is_data_cell_token(tokens[0]))
        sheet, address, mode = data_cell_parts(tokens[0])
        self.assertEqual((sheet, address, mode), ("sample", "B2", "paste"))
        self.assertEqual(
            normalize_nav_line("[Data:sample,b2]"),
            "[Data:sample,B2]",
        )


if __name__ == "__main__":
    unittest.main()
