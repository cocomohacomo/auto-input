"""セル値型変換のテスト。"""

from __future__ import annotations

from datetime import date, datetime, time
import unittest

from openpyxl.utils.datetime import to_excel

from src.domain.cell_value import (
    CellRaw,
    format_cached_cell,
    format_cell_value,
)


class TestFormatCellValue(unittest.TestCase):
    """date / datetime / time / serial / text。"""

    def test_serial_float_to_date(self) -> None:
        serial = float(to_excel(datetime(2023, 1, 1)))
        self.assertEqual(
            format_cell_value(serial, kind="date"),
            "2023/01/01",
        )

    def test_datetime_object_to_date(self) -> None:
        self.assertEqual(
            format_cell_value(datetime(2023, 1, 1, 15, 4, 5), kind="date"),
            "2023/01/01",
        )

    def test_serial_to_datetime_and_time(self) -> None:
        serial = float(to_excel(datetime(2023, 1, 1, 12, 30, 0)))
        self.assertEqual(
            format_cell_value(serial, kind="datetime"),
            "2023/01/01 12:30:00",
        )
        self.assertEqual(
            format_cell_value(serial, kind="time"),
            "12:30:00",
        )

    def test_datetime_to_serial_integer_day(self) -> None:
        self.assertEqual(
            format_cell_value(datetime(2023, 1, 1), kind="serial"),
            str(int(to_excel(datetime(2023, 1, 1)))),
        )

    def test_float_serial_text_drops_trailing_zero(self) -> None:
        self.assertEqual(format_cell_value(44927.0, kind="text"), "44927")
        self.assertEqual(format_cell_value(44927.0, kind="serial"), "44927")

    def test_text_keeps_plain_string(self) -> None:
        self.assertEqual(format_cell_value("abc", kind="text"), "abc")

    def test_display_datetime_without_hour_format(self) -> None:
        self.assertEqual(
            format_cell_value(datetime(2023, 1, 1, 12, 0, 0)),
            "2023/01/01",
        )
        self.assertEqual(
            format_cell_value(
                datetime(2023, 1, 1, 12, 0, 0),
                "yyyy/mm/dd hh:mm",
            ),
            "2023/01/01 12:00:00",
        )

    def test_date_string_and_numeric_string(self) -> None:
        self.assertEqual(
            format_cell_value("2023/01/01", kind="date"),
            "2023/01/01",
        )
        serial = str(int(to_excel(datetime(2023, 1, 1))))
        self.assertEqual(
            format_cell_value(serial, kind="date"),
            "2023/01/01",
        )

    def test_empty_and_invalid(self) -> None:
        self.assertEqual(format_cell_value(None, kind="date"), "")
        self.assertEqual(format_cell_value("  ", kind="date"), "")
        with self.assertRaises(ValueError):
            format_cell_value("hello", kind="date")

    def test_cached_string_display_passthrough(self) -> None:
        self.assertEqual(
            format_cached_cell("帳票値", kind="display"),
            "帳票値",
        )
        raw = CellRaw(44927.0, "General")
        self.assertEqual(
            format_cached_cell(raw, kind="date"),
            format_cell_value(44927.0, kind="date"),
        )

    def test_time_object(self) -> None:
        self.assertEqual(
            format_cell_value(time(9, 5, 6), kind="time"),
            "09:05:06",
        )
        self.assertEqual(
            format_cell_value(date(2023, 1, 1), kind="date"),
            "2023/01/01",
        )


if __name__ == "__main__":
    unittest.main()
