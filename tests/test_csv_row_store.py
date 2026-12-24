"""Regression tests for the file-backed CSV row sequence."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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

    # 覚えている値を返すときの確認の使い回しを止めて、変更をすぐ見つけることを確かめる。
    @patch("src.domain.csv_row_store.VALIDATION_REUSE_SECONDS", 0.0)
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

    def test_same_size_edit_with_restored_mtime_is_detected(self) -> None:
        import os

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "same-size.csv"
            path.write_text("a,b\n11,22\n", encoding="utf-8")
            data = read_csv(path)
            try:
                before = path.stat()
                path.write_text("a,b\n33,44\n", encoding="utf-8")
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                with self.assertRaises(RuntimeError):
                    _ = data.rows[0]
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    # 覚えている値を返すときの確認の使い回しを止めて、変更をすぐ見つけることを確かめる。
    @patch("src.domain.csv_row_store.VALIDATION_REUSE_SECONDS", 0.0)
    def test_atomic_file_replacement_is_detected(self) -> None:
        import os

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "replace.csv"
            replacement = Path(directory) / "replacement.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            data = read_csv(path)
            replacement.write_text("a,b\n3,4\n", encoding="utf-8")
            os.replace(replacement, path)
            try:
                with self.assertRaises(RuntimeError):
                    len(data.rows)
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_iterator_detects_mutation_during_long_scan(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "during-iteration.csv"
            path.write_text(
                "a,b\n" + "".join(f"{i},v{i}\n" for i in range(600)),
                encoding="utf-8",
            )
            data = read_csv(path)
            iterator = iter(data.rows)
            self.assertEqual(next(iterator), ["0", "v0"])
            path.write_text("a,b\n" + "".join(f"{i},x{i}\n" for i in range(600)), encoding="utf-8")
            with self.assertRaises(RuntimeError):
                while True:
                    next(iterator)
            if data.workbook is not None:
                data.workbook.close()

    def test_concurrent_iteration_and_random_access_are_isolated(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "concurrent.csv"
            path.write_text(
                "id,value\n" + "".join(f"{i},value-{i}\n" for i in range(1200)),
                encoding="utf-8",
            )
            data = read_csv(path)
            try:
                def scan() -> list[str]:
                    return [row[0] for row in data.rows]

                def random_reads() -> list[str]:
                    return [data.rows[index][1] for index in range(1199, -1, -7)]

                with ThreadPoolExecutor(max_workers=2) as executor:
                    scan_future = executor.submit(scan)
                    random_future = executor.submit(random_reads)
                    scanned = scan_future.result()
                    random_values = random_future.result()
                self.assertEqual(scanned, [str(i) for i in range(1200)])
                self.assertEqual(random_values, [f"value-{i}" for i in range(1199, -1, -7)])
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_paused_iterator_does_not_block_random_access(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "paused-iterator.csv"
            path.write_text(
                "id,value\n" + "".join(f"{i},value-{i}\n" for i in range(600)),
                encoding="utf-8",
            )
            data = read_csv(path)
            iterator = iter(data.rows)
            try:
                self.assertEqual(next(iterator), ["0", "value-0"])
                # A suspended generator must not retain the process-wide CSV
                # parser lock while another thread performs random access.
                executor = ThreadPoolExecutor(max_workers=1)
                try:
                    future = executor.submit(lambda: data.rows[599])
                    self.assertEqual(future.result(timeout=5), ["599", "value-599"])
                    self.assertEqual(next(iterator), ["1", "value-1"])
                finally:
                    # Close the suspended generator before joining the worker.
                    # This also makes the test fail safely if a regression
                    # leaves the parser lock held across yield.
                    iterator.close()
                    executor.shutdown(wait=True, cancel_futures=True)
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_oversized_row_is_not_retained_in_cache(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oversized.csv"
            path.write_text("id,value\n1," + ("x" * 2048) + "\n", encoding="utf-8")
            data = read_csv(path)
            try:
                with patch("src.domain.csv_row_store.CACHE_MAX_BYTES", 256):
                    self.assertEqual(len(data.rows[0][1]), 2048)
                    self.assertEqual(data.rows.cached_row_count, 0)
                    self.assertEqual(data.rows.cached_bytes, 0)
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_file_size_limit_is_checked_before_indexing(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "large.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            with patch("src.services.data_reader.MAX_CSV_FILE_BYTES", 4):
                with self.assertRaisesRegex(ValueError, "大き過ぎます"):
                    read_csv(path)

    def test_column_limit_is_enforced(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wide.csv"
            path.write_text("a,b,c\n1,2,3\n", encoding="utf-8")
            with patch("src.services.data_reader.MAX_CSV_COLUMNS", 2):
                with self.assertRaisesRegex(ValueError, "列数"):
                    read_csv(path)

    def test_row_limit_is_enforced_during_index_build(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "many.csv"
            path.write_text("a,b\n1,2\n3,4\n", encoding="utf-8")
            with patch("src.domain.csv_row_store.MAX_CSV_ROWS", 1):
                with self.assertRaisesRegex(ValueError, "行数"):
                    read_csv(path)

    def test_field_size_limit_is_enforced(self) -> None:
        import csv
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wide-field.csv"
            path.write_text("a,b\n1," + ("x" * 32) + "\n", encoding="utf-8")
            with patch("src.domain.csv_row_store.MAX_CSV_FIELD_CHARS", 16):
                with self.assertRaises(csv.Error):
                    read_csv(path)

    def test_close_is_idempotent_and_clears_cache(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "close-twice.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            data = read_csv(path)
            store = data.rows
            _ = store[0]
            store.close()
            store.close()
            self.assertEqual(store.cached_row_count, 0)
            self.assertEqual(store.cached_bytes, 0)
            with self.assertRaises(ValueError):
                _ = store[0]

    # 覚えている値を返すときの確認の使い回しを止めて、変更をすぐ見つけることを確かめる。
    @patch("src.domain.csv_row_store.VALIDATION_REUSE_SECONDS", 0.0)
    def test_cached_cell_lookup_still_validates_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cached-cell.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            data = read_csv(path)
            assert data.workbook is not None
            self.assertEqual(data.workbook.resolve("cached-cell", "B2"), "2")
            path.write_text("a,b\n3,4\n", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                data.workbook.resolve("cached-cell", "B2")
            data.workbook.close()

    def test_recent_validation_is_reused_only_for_cached_rows(self) -> None:
        """画面の更新のたびにファイルを何十回も確かめない。ファイルから読むときは毎回確かめる。"""
        import os
        import time as time_module

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "reuse.csv"
            path.write_text("a,b\n" + "".join(f"{i},v{i}\n" for i in range(600)), encoding="utf-8")
            data = read_csv(path)
            store = data.rows
            try:
                self.assertEqual(store[0], ["0", "v0"])
                calls: list[int] = []
                real = store._stat_fingerprint

                def counting() -> tuple[int, int, int, int, int, bytes]:
                    calls.append(1)
                    return real()

                with patch.object(store, "_stat_fingerprint", side_effect=counting):
                    for _ in range(50):
                        len(store)
                        _ = store[0]
                self.assertLessEqual(len(calls), 1, "覚えている行を返すだけなら、直前の確認を使い回す")

                stat = path.stat()
                path.write_text("a,b\n" + "".join(f"{i},x{i}\n" for i in range(600)), encoding="utf-8")
                os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
                # 覚えていない行はファイルから読むので、すぐに変更を見つける。
                with self.assertRaises(RuntimeError):
                    _ = store[599]
                # 覚えている行も、使い回しの期限が過ぎれば見つける。
                time_module.sleep(0.6)
                with self.assertRaises(RuntimeError):
                    _ = store[0]
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_sequence_reverse_and_slice_step(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sequence.csv"
            path.write_text("a,b\n" + "".join(f"{i},v{i}\n" for i in range(8)), encoding="utf-8")
            data = read_csv(path)
            try:
                self.assertEqual(list(reversed(data.rows)), [[str(i), f"v{i}"] for i in range(7, -1, -1)])
                self.assertEqual(data.rows[1:7:2], [["1", "v1"], ["3", "v3"], ["5", "v5"]])
                with self.assertRaises(IndexError):
                    _ = data.rows[8]
            finally:
                if data.workbook is not None:
                    data.workbook.close()


if __name__ == "__main__":
    unittest.main()
