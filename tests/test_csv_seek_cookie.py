"""CSV RowStore の seek cookie 方式を検証する Stage 2A テスト。

TextIOWrapper.tell() の戻り値は byte offset ではなく、不透明な seek cookie
として同じ stream に戻す。このテストは引用符内改行を含む論理レコード境界で
cookie を採取し、同一 stream 上で再読込できることを保証する。
"""
from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path
from typing import TextIO


class _ReadlineIterator:
    """csv.reader に readline() ベースの iterator を渡す。"""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream

    def __iter__(self) -> _ReadlineIterator:
        return self

    def __next__(self) -> str:
        line = self._stream.readline()
        if line == "":
            raise StopIteration
        return line


class TestCsvSeekCookie(unittest.TestCase):
    def test_cookie_restores_logical_record_after_quoted_newline(self) -> None:
        source = (
            'id,note\r\n'
            '1,"first line\r\nsecond line"\r\n'
            '2,"plain"\r\n'
            '3,"last"\r\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "quoted.csv"
            path.write_text(source, encoding="utf-8", newline="")

            with path.open("r", encoding="utf-8", newline="") as stream:
                reader = csv.reader(_ReadlineIterator(stream))
                header = next(reader)
                first = next(reader)
                second_start_cookie = stream.tell()
                second = next(reader)
                third_start_cookie = stream.tell()

                self.assertEqual(header, ["id", "note"])
                self.assertEqual(first, ["1", "first line\r\nsecond line"])
                self.assertEqual(second, ["2", "plain"])

                stream.seek(second_start_cookie)
                self.assertEqual(
                    next(csv.reader(_ReadlineIterator(stream))),
                    ["2", "plain"],
                )

                stream.seek(third_start_cookie)
                self.assertEqual(
                    next(csv.reader(_ReadlineIterator(stream))),
                    ["3", "last"],
                )

    def test_cookie_is_not_assumed_to_be_a_byte_offset(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "multibyte.csv"
            path.write_text(
                'id,value\n1,"日本語"\n2,"終端"\n',
                encoding="utf-8",
                newline="",
            )
            with path.open("r", encoding="utf-8", newline="") as stream:
                reader = csv.reader(_ReadlineIterator(stream))
                next(reader)
                next(reader)
                cookie = stream.tell()
                self.assertIsInstance(cookie, int)
                stream.seek(cookie)
                self.assertEqual(
                    next(csv.reader(_ReadlineIterator(stream))),
                    ["2", "終端"],
                )

    def test_cookie_capture_with_file_iterator_is_not_supported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "iterator.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            with path.open("r", encoding="utf-8", newline="") as stream:
                reader = csv.reader(stream)
                next(reader)
                with self.assertRaises(OSError):
                    stream.tell()


if __name__ == "__main__":
    unittest.main()
