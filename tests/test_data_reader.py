"""data_reader のテスト。"""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from src.domain.models import ExcelData
from src.services.data_reader import (
    build_worksheet_grid,
    cell_workbook_from_grids,
    read_csv,
    read_data,
    read_excel,
    read_xls,
    sheet_grid_from_table,
    table_as_cell_grid,
    write_sample_test_data,
    _MergeOriginIndex,
    _merge_origin_map,
    _xls_merge_origin_map,
)


def _create_sample_xlsx(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.append(["name", "rel"])
    ws.append(["Yamada", "Tokyo"])
    ws.append(["", ""])
    wb.save(path)
    wb.close()


class TestDataReader(unittest.TestCase):
    """Excel / CSV 読込。"""

    def test_xlsx_cell_complexity_limit_is_checked_before_loading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "too-many-cells.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.append(["a", "b", "c"])
            ws.append([1, 2, 3])
            wb.save(path)
            wb.close()
            with patch("src.services.data_reader.MAX_XLSX_CELLS", 5):
                with self.assertRaisesRegex(ValueError, "セル数"):
                    read_excel(path)

    def test_xlsx_file_size_limit_is_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "too-large.xlsx"
            _create_sample_xlsx(path)
            with patch("src.services.data_reader.MAX_XLSX_FILE_BYTES", 1):
                with self.assertRaisesRegex(ValueError, "大き過ぎます"):
                    read_excel(path)

    def test_read_excel_skips_empty_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.xlsx"
            _create_sample_xlsx(path)
            data = read_excel(path)
            try:
                self.assertEqual(data.headers, ["name", "rel"])
                self.assertEqual(len(data.rows), 1)
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_read_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.csv"
            path.write_text(
                "name,rel\nYamada,Tokyo\n\n",
                encoding="utf-8-sig",
            )
            data = read_csv(path)
            try:
                self.assertEqual(data.headers, ["name", "rel"])
                self.assertEqual(data.rows, [["Yamada", "Tokyo"]])
                self.assertIsNotNone(data.workbook)
                assert data.workbook is not None
                self.assertEqual(data.workbook.sheet_names, ["sample"])
                self.assertEqual(
                    data.workbook.resolve("sample", "A1"),
                    "name",
                )
                self.assertEqual(
                    data.workbook.resolve("sample", "B2"),
                    "Tokyo",
                )
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_read_csv_does_not_read_entire_file_as_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stream.csv"
            path.write_text("a,b\n1,2\n", encoding="utf-8")
            with patch.object(
                Path,
                "read_bytes",
                side_effect=AssertionError("CSV must be streamed"),
            ):
                data = read_csv(path)
            self.assertEqual(data.rows, [["1", "2"]])
            if data.workbook is not None:
                data.workbook.close()

    def test_read_csv_streams_cp932_and_preserves_quoted_newlines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.csv"
            path.write_bytes(
                '氏名,備考\r\n山田,"1 行目\r\n2 行目"\r\n佐藤,東京\r\n'.encode("cp932"),
            )
            data = read_csv(path)
            try:
                self.assertEqual(data.headers, ["氏名", "備考"])
                self.assertEqual(
                    data.rows,
                    [["山田", "1 行目\r\n2 行目"], ["佐藤", "東京"]],
                )
                # CSV has no Excel number-format metadata; avoid a duplicate
                # CellRaw object graph for every value.
                self.assertEqual(data.raw_rows, [])
                assert data.workbook is not None
                self.assertEqual(
                    data.workbook.resolve("legacy", "B2"),
                    "1 行目\r\n2 行目",
                )
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_read_csv_streams_tab_delimited_and_normalizes_width(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.tsv"
            path.write_text(
                "a\tb\tc\n1\t2\n\t\t\n3\t4\t5\tignored\n",
                encoding="utf-8",
            )
            data = read_csv(path)
            try:
                self.assertEqual(data.headers, ["a", "b", "c"])
                self.assertEqual(data.rows, [["1", "2", ""], ["3", "4", "5"]])
                assert data.workbook is not None
                self.assertEqual(data.workbook.resolve("sample", "C2"), "")
                self.assertEqual(data.workbook.resolve("sample", "C3"), "5")
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_read_csv_large_input_avoids_raw_rows_and_full_cell_grid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "large.csv"
            with path.open("w", encoding="utf-8", newline="") as stream:
                stream.write("id,value\n")
                for index in range(50_000):
                    stream.write(f"{index},value-{index}\n")
            data = read_csv(path)
            try:
                self.assertEqual(len(data.rows), 50_000)
                self.assertEqual(data.raw_rows, [])
                assert data.workbook is not None
                self.assertEqual(data.workbook.cells, {})
                self.assertEqual(
                    data.workbook.resolve("large", "B50001"),
                    "value-49999",
                )
                grid = data.workbook.load_grid("large")
                assert grid is not None
                self.assertEqual(grid.row_count, 2_000)
                self.assertTrue(grid.truncated)
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_read_data_by_extension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "a.csv"
            csv_path.write_text("a,b\n1,2\n", encoding="utf-8")
            xlsx_path = Path(tmp) / "a.xlsx"
            _create_sample_xlsx(xlsx_path)
            csv_data = read_data(csv_path)
            self.assertEqual(csv_data.headers, ["a", "b"])
            try:
                self.assertIsNotNone(csv_data.workbook)
                assert csv_data.workbook is not None
                self.assertEqual(
                    csv_data.workbook.resolve("a", "B2"),
                    "2",
                )
            finally:
                if csv_data.workbook is not None:
                    csv_data.workbook.close()
            xlsx_data = read_data(xlsx_path)
            try:
                self.assertEqual(xlsx_data.headers, ["name", "rel"])
            finally:
                if xlsx_data.workbook is not None:
                    xlsx_data.workbook.close()

    def test_not_found(self) -> None:
        with self.assertRaises(FileNotFoundError):
            read_excel("missing.xlsx")

    def test_read_excel_cell_lookup_other_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "form.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "一覧"
            ws.append(["name"])
            ws.append(["Yamada"])
            form = wb.create_sheet("請求書")
            form["B5"] = "帳票タイトル"
            form.merge_cells("D2:E2")
            form["D2"] = "結合値"
            wb.save(path)
            wb.close()
            data = read_excel(path)
            try:
                self.assertIsNotNone(data.workbook)
                assert data.workbook is not None
                self.assertEqual(data.workbook.cells, {})
                self.assertIn("請求書", data.workbook.sheet_names)
                self.assertEqual(
                    data.workbook.resolve("請求書", "B5"),
                    "帳票タイトル",
                )
                self.assertEqual(data.workbook.resolve("請求書", "E2"), "結合値")
                self.assertEqual(data.workbook.resolve("一覧", "A2"), "Yamada")
                grid = data.workbook.load_grid("請求書")
                self.assertIsNotNone(grid)
                assert grid is not None
                self.assertEqual(grid.name, "請求書")
                self.assertGreaterEqual(grid.row_count, 5)
                self.assertGreaterEqual(grid.column_count, 2)
                self.assertEqual(grid.values[4][1], "帳票タイトル")
                self.assertEqual(grid.values[1][3], "結合値")
                self.assertIsNone(data.workbook.load_grid("存在しない"))
            finally:
                if data.workbook is not None:
                    data.workbook.close()
                    self.assertIsNone(data.workbook.load_grid("請求書"))

    def test_write_sample_test_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "test_data"
            write_sample_test_data(out)
            self.assertTrue((out / "sample.csv").exists())
            self.assertTrue((out / "sample.xlsx").exists())
            csv_data = read_csv(out / "sample.csv")
            try:
                self.assertEqual(len(csv_data.rows), 2)
                assert csv_data.workbook is not None
                self.assertEqual(
                    csv_data.workbook.resolve("sample", "B2"),
                    "東京",
                )
            finally:
                if csv_data.workbook is not None:
                    csv_data.workbook.close()

    def test_sheet_grid_from_table_includes_header_row(self) -> None:
        grid = sheet_grid_from_table(
            ["name", "rel"],
            [["Yamada", "Tokyo"]],
            name="sample",
        )
        self.assertEqual(grid.name, "sample")
        self.assertEqual(grid.values[0], ["name", "rel"])
        self.assertEqual(grid.values[1], ["Yamada", "Tokyo"])
        self.assertEqual(grid.row_count, 2)
        self.assertEqual(grid.column_count, 2)
        self.assertFalse(grid.truncated)

    def test_sheet_grid_from_table_caps_size(self) -> None:
        headers = ["a", "b", "c"]
        rows = [["1", "2", "3"], ["4", "5", "6"], ["7", "8", "9"]]
        grid = sheet_grid_from_table(
            headers,
            rows,
            name="wide",
            max_rows=2,
            max_cols=2,
        )
        self.assertEqual(grid.row_count, 2)
        self.assertEqual(grid.column_count, 2)
        self.assertTrue(grid.truncated)
        self.assertEqual(grid.values[0], ["a", "b"])
        self.assertEqual(grid.values[1], ["1", "2"])

    def test_build_worksheet_grid_caps_size(self) -> None:
        wb = Workbook()
        ws = wb.active
        ws.title = "wide"
        ws["A1"] = "a"
        ws["C3"] = "c3"
        grid = build_worksheet_grid(ws, max_rows=2, max_cols=2)
        wb.close()
        self.assertEqual(grid.row_count, 2)
        self.assertEqual(grid.column_count, 2)
        self.assertTrue(grid.truncated)
        self.assertEqual(grid.values[0][0], "a")

    def test_read_excel_keeps_raw_serial_for_value_kind(self) -> None:
        from datetime import datetime

        from openpyxl.utils.datetime import to_excel

        from src.domain.cell_value import format_cell_value

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dates.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "data"
            ws.append(["day"])
            ws.append([datetime(2023, 1, 1)])
            ws["A2"].number_format = "General"
            wb.save(path)
            wb.close()
            data = read_excel(path)
            try:
                self.assertEqual(len(data.rows), 1)
                self.assertEqual(len(data.raw_rows), 1)
                raw = data.raw_rows[0][0]
                self.assertEqual(
                    format_cell_value(
                        raw.value,
                        raw.number_format,
                        "date",
                    ),
                    "2023/01/01",
                )
                self.assertEqual(
                    data.workbook.resolve("data", "A2", kind="date"),
                    "2023/01/01",
                )
                serial = str(int(to_excel(datetime(2023, 1, 1))))
                self.assertEqual(
                    data.workbook.resolve("data", "A2", kind="serial"),
                    serial,
                )
            finally:
                if data.workbook is not None:
                    data.workbook.close()

    def test_cell_workbook_from_grids_maps_header_and_data(self) -> None:
        from src.domain.cell_value import CellRaw
        from src.domain.scope import resolve_cell_value, resolve_data_value

        grid = table_as_cell_grid(
            ["name", "rel"],
            [["Yamada", "Tokyo"]],
        )
        workbook = cell_workbook_from_grids({"sample": grid})
        excel = ExcelData(
            headers=["name", "rel"],
            rows=[["Yamada", "Tokyo"]],
            workbook=workbook,
            raw_rows=[[CellRaw("Yamada"), CellRaw("Tokyo")]],
        )
        try:
            self.assertEqual(workbook.resolve("sample", "A1"), "name")
            self.assertEqual(workbook.resolve("sample", "B2"), "Tokyo")
            self.assertEqual(workbook.resolve("SAMPLE", "A2"), "Yamada")
            self.assertEqual(
                resolve_cell_value(excel, "sample", "B2"),
                "Tokyo",
            )
            self.assertEqual(resolve_data_value(excel, 0, 1), "Yamada")
            self.assertEqual(resolve_data_value(excel, 0, 2), "Tokyo")
            loaded = workbook.load_grid("sample")
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.values[0], ["name", "rel"])
            self.assertEqual(loaded.values[1], ["Yamada", "Tokyo"])
        finally:
            workbook.close()

    def test_read_xls_missing_xlrd(self) -> None:
        from unittest.mock import patch

        from src.messages import XLS_XLRD_REQUIRED

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.xls"
            path.write_bytes(b"placeholder")
            with patch("src.services.data_reader.xlrd", None):
                with self.assertRaises(ValueError) as ctx:
                    read_xls(path)
        self.assertEqual(str(ctx.exception), XLS_XLRD_REQUIRED)

    def test_read_xls_and_cells(self) -> None:
        try:
            import xlwt
        except ImportError:
            self.skipTest("xlwt が無いため .xls フィクスチャを作れません")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "form.xls"
            book = xlwt.Workbook()
            sheet = book.add_sheet("data")
            sheet.write(0, 0, "name")
            sheet.write(0, 1, "rel")
            sheet.write(1, 0, "Yamada")
            sheet.write(1, 1, "Tokyo")
            form = book.add_sheet("請求書")
            form.write(4, 1, "帳票タイトル")
            book.save(str(path))
            data = read_data(path)
            try:
                self.assertEqual(data.headers, ["name", "rel"])
                self.assertEqual(data.rows, [["Yamada", "Tokyo"]])
                self.assertIsNotNone(data.workbook)
                assert data.workbook is not None
                self.assertIn("請求書", data.workbook.sheet_names)
                self.assertEqual(
                    data.workbook.resolve("data", "B2"),
                    "Tokyo",
                )
                self.assertEqual(
                    data.workbook.resolve("請求書", "B5"),
                    "帳票タイトル",
                )
            finally:
                if data.workbook is not None:
                    data.workbook.close()


class TestCellWorkbookConcurrency(unittest.TestCase):
    def test_close_waits_for_inflight_lazy_read(self) -> None:
        entered = threading.Event()
        release = threading.Event()
        closed = threading.Event()

        def read_cell(_sheet: str, _coord: str) -> object:
            entered.set()
            if not release.wait(2):
                raise TimeoutError("test read was not released")
            return "value"

        def close_source() -> None:
            closed.set()

        workbook = cell_workbook_from_grids({"unused": [["x"]]})
        workbook._read_cell = read_cell
        workbook._close_source = close_source
        result: list[str | None] = []
        reader = threading.Thread(
            target=lambda: result.append(workbook.resolve("unused", "A1"))
        )
        reader.start()
        self.assertTrue(entered.wait(1))
        closer = threading.Thread(target=workbook.close)
        closer.start()
        self.assertFalse(closed.wait(0.05))
        release.set()
        reader.join(2)
        closer.join(2)
        self.assertFalse(reader.is_alive())
        self.assertFalse(closer.is_alive())
        self.assertEqual(result, ["value"])
        self.assertTrue(closed.is_set())
        self.assertIsNone(workbook.resolve("unused", "A1"))
        self.assertEqual(workbook.cached_cell_count, 0)


class TestMergeOriginRectangleIndex(unittest.TestCase):
    def test_xlsx_merge_map_stores_one_rectangle_not_each_cell(self) -> None:
        from types import SimpleNamespace
        from openpyxl.worksheet.cell_range import CellRange

        sheet = SimpleNamespace(
            merged_cells=SimpleNamespace(
                ranges=[CellRange("B2:XFD1048576")],
            ),
        )
        index = _merge_origin_map(sheet)  # type: ignore[arg-type]
        self.assertEqual(len(index), 1)
        self.assertEqual(index.get((2, 2)), (2, 2))
        self.assertEqual(index.get((1048576, 16384)), (2, 2))
        self.assertIsNone(index.get((1, 2)))
        self.assertIsNone(index.get((2, 1)))
        self.assertIsNone(index.get((2, 16383 + 1 + 1)))

    def test_xls_merge_map_stores_one_rectangle_not_each_cell(self) -> None:
        from types import SimpleNamespace

        sheet = SimpleNamespace(merged_cells=[(1, 1048576, 1, 16384)])
        index = _xls_merge_origin_map(sheet)
        self.assertEqual(len(index), 1)
        self.assertEqual(index.get((2, 2)), (2, 2))
        self.assertEqual(index.get((1048576, 16384)), (2, 2))
        self.assertIsNone(index.get((1, 2)))
        self.assertIsNone(index.get((2, 1)))

    def test_rectangle_index_handles_separate_and_adjacent_ranges(self) -> None:
        from types import SimpleNamespace
        from openpyxl.worksheet.cell_range import CellRange

        sheet = SimpleNamespace(
            merged_cells=SimpleNamespace(
                ranges=[
                    CellRange("A1:B2"),
                    CellRange("D1:E2"),
                    CellRange("A5:B6"),
                ],
            ),
        )
        index = _merge_origin_map(sheet)  # type: ignore[arg-type]
        self.assertEqual(len(index), 3)
        self.assertEqual(index.get((2, 2)), (1, 1))
        self.assertEqual(index.get((1, 4)), (1, 4))
        self.assertEqual(index.get((6, 2)), (5, 1))
        self.assertIsNone(index.get((3, 2)))
        self.assertIsNone(index.get((2, 3)))

    def test_rectangle_index_skips_expired_ranges_after_long_vertical_merge(self) -> None:
        # A full-height merge in the last column used to keep a cumulative
        # prefix maximum high for every later range. A miss near the bottom
        # therefore scanned all expired ranges. Block maxima retain the
        # rectangle representation while allowing those blocks to be skipped.
        ranges = [
            (1, 16_384, 1_048_576, 16_384, (1, 16_384)),
        ]
        ranges.extend(
            (row, 1, row + 1, 1, (row, 1))
            for row in range(1, 20_001, 2)
        )
        index = _MergeOriginIndex(ranges)
        self.assertEqual(len(index), 10_001)
        self.assertEqual(index.get((20_100, 1)), None)
        self.assertEqual(index.get((19_999, 1)), (19_999, 1))
        self.assertEqual(index.get((1_048_576, 16_384)), (1, 16_384))
        self.assertEqual(
            len(index._block_max_rows),
            (len(ranges) + index._BLOCK_SIZE - 1) // index._BLOCK_SIZE,
        )


if __name__ == "__main__":
    unittest.main()
