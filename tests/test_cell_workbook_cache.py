"""CellWorkbook の遅延セルキャッシュ上限と close 契約。"""

from __future__ import annotations

from datetime import datetime
import unittest
from unittest.mock import patch

from src.domain.cell_value import CellRaw
from src.domain.models import (
    CELL_WORKBOOK_CACHE_MAX_ENTRIES,
    CellWorkbook,
    SheetGrid,
)


class TestCellWorkbookCache(unittest.TestCase):
    def test_resolved_cells_use_bounded_lru_across_sheets(self) -> None:
        reads: list[tuple[str, str]] = []

        def read_cell(sheet: str, coord: str) -> object:
            reads.append((sheet, coord))
            return f"{sheet}:{coord}"

        with patch(
            "src.domain.models.CELL_WORKBOOK_CACHE_MAX_ENTRIES",
            3,
        ):
            workbook = CellWorkbook(
                sheet_names=["one", "two"],
                sheet_name_map={"one": "one", "two": "two"},
                _read_cell=read_cell,
            )
            self.assertEqual(workbook.resolve("one", "A1"), "one:A1")
            self.assertEqual(workbook.resolve("one", "A2"), "one:A2")
            self.assertEqual(workbook.resolve("two", "B1"), "two:B1")
            # A1 を再参照して LRU の末尾へ移す。A2 が次の eviction 対象。
            self.assertEqual(workbook.resolve("one", "$A$1"), "one:A1")
            self.assertEqual(workbook.resolve("two", "B2"), "two:B2")
            self.assertLessEqual(workbook.cached_cell_count, 3)
            self.assertEqual(workbook.resolve("one", "A1"), "one:A1")
            self.assertEqual(workbook.resolve("one", "A2"), "one:A2")

        self.assertEqual(reads.count(("one", "A1")), 1)
        self.assertEqual(reads.count(("one", "A2")), 2)
        self.assertEqual(reads.count(("two", "B1")), 1)
        self.assertEqual(reads.count(("two", "B2")), 1)

    def test_initial_cells_are_also_bounded(self) -> None:
        with patch(
            "src.domain.models.CELL_WORKBOOK_CACHE_MAX_ENTRIES",
            2,
        ):
            workbook = CellWorkbook(
                sheet_names=["s"],
                sheet_name_map={"s": "s"},
                cells={"s": {"A1": "one", "A2": "two", "A3": "three"}},
            )

        self.assertEqual(workbook.cached_cell_count, 2)
        self.assertEqual(sum(map(len, workbook.cells.values())), 2)
        self.assertNotIn("A1", workbook.cells.get("s", {}))
        self.assertEqual(workbook.resolve("s", "A3"), "three")

    def test_eviction_preserves_raw_value_formatting(self) -> None:
        reads: list[str] = []

        def read_cell(_sheet: str, coord: str) -> object:
            reads.append(coord)
            if coord == "A1":
                return CellRaw(datetime(2025, 1, 2), "yyyy-mm-dd")
            return CellRaw("other")

        with patch(
            "src.domain.models.CELL_WORKBOOK_CACHE_MAX_ENTRIES",
            1,
        ):
            workbook = CellWorkbook(
                sheet_names=["s"],
                sheet_name_map={"s": "s"},
                _read_cell=read_cell,
            )
            self.assertEqual(workbook.resolve("s", "A1", kind="date"), "2025/01/02")
            self.assertEqual(workbook.resolve("s", "B1"), "other")
            self.assertEqual(workbook.resolve("s", "A1", kind="date"), "2025/01/02")

        self.assertEqual(reads, ["A1", "B1", "A1"])

    def test_close_clears_cache_and_disables_future_reads(self) -> None:
        reads: list[str] = []
        closes: list[bool] = []

        def read_cell(_sheet: str, coord: str) -> object:
            reads.append(coord)
            return coord

        def read_grid(name: str) -> SheetGrid | None:
            return SheetGrid(name, [["value"]], 1, 1)

        workbook = CellWorkbook(
            sheet_names=["s"],
            sheet_name_map={"s": "s"},
            _read_cell=read_cell,
            _read_grid=read_grid,
            _close_source=lambda: closes.append(True),
        )
        self.assertEqual(workbook.resolve("s", "A1"), "A1")
        self.assertIsNotNone(workbook.load_grid("s"))
        self.assertEqual(workbook.cached_cell_count, 1)

        workbook.close()
        workbook.close()

        self.assertEqual(closes, [True])
        self.assertEqual(workbook.cells, {})
        self.assertEqual(workbook.cached_cell_count, 0)
        self.assertIsNone(workbook.resolve("s", "A1"))
        self.assertIsNone(workbook.resolve("s", "B1"))
        self.assertIsNone(workbook.load_grid("s"))
        self.assertEqual(reads, ["A1"])

    def test_unknown_sheet_and_unclosed_fallback_keep_contract(self) -> None:
        workbook = CellWorkbook(
            sheet_names=["s"],
            sheet_name_map={"s": "s"},
        )
        self.assertIsNone(workbook.resolve("missing", "A1"))
        self.assertEqual(workbook.resolve("s", "A1"), "")
        self.assertEqual(workbook.cached_cell_count, 1)
        workbook.close()
        self.assertIsNone(workbook.resolve("s", "A1"))


if __name__ == "__main__":
    unittest.main()
