"""Regression tests for the file-backed CSV row sequence."""
from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from src.domain.csv_row_store import CsvRowStore
from src.services.data_reader import read_csv


class TestCsvRowStore(unittest.TestCase):
    def test_random_access_and_sequence_compatibility(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rows.csv"
            path.write_text(
                "id,note\n" + "".join(f'{i},"値 {i}"\n' for i in range(700)),
                encoding="utf-8",
                newline="",
            )
            data = read_csv(path)
            try:
                self.assertEqual(len(data.rows), 700)
                self.assertEqual(data.rows[0], ["0", "値 0"])
                self.assertEqual(data.rows[256], ["256", "値 256"])
                self.assertEqual(data.rows[-1], ["699", "値 699"])
                self.assertEqual(data.rows[250:258], [
                    [str(i), f"値 {i}"] for i in range(250, 258)
                ])
                self.assertEqual(data.rows, [
                    [str(i), f"値 {i}"] for i in range(700)
                ])
                self.assertLessEqual(data.rows.cached_row_count, 512)
                self.assertEqual(data.rows.checkpoint_count, 3)
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_quoted_newlines_and_empty_rows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "quoted.csv"
            path.write_text(
                'id,note\n1,"first\nsecond"\n,,\n2,"日本語"\n',
                encoding="utf-8",
                newline="",
            )
            data = read_csv(path)
            try:
                self.assertEqual(data.rows, [["1", "first\nsecond"], ["2", "日本語"]])
                self.assertEqual(data.rows[1], ["2", "日本語"])
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_cp932_and_tsv(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.csv"
            path.write_bytes("氏名,備考\n山田,東京\n".encode("cp932"))
            data = read_csv(path)
            try:
                self.assertEqual(data.rows[0], ["山田", "東京"])
            finally:
                if data.workbook is not None:
                    data.workbook.close()

            tsv = Path(directory) / "sample.tsv"
            tsv.write_text("a\tb\n1\t2\n", encoding="utf-8", newline="")
            data = read_csv(tsv)
            try:
                self.assertEqual(data.rows[0], ["1", "2"])
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_source_change_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "change.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            data = read_csv(path)
            path.write_text("a,b\n3,4\n", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                len(data.rows)
            if data.workbook is not None:
                data.workbook.close()

    def test_close_releases_row_store(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "close.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            data = read_csv(path)
            store = data.rows
            self.assertEqual(store[0], ["1", "2"])
            assert data.workbook is not None
            data.workbook.close()
            with self.assertRaises(ValueError):
                len(store)


if __name__ == "__main__":
    unittest.main()
