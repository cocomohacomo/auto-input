"""scope のテスト。"""

import unittest

from src.domain.models import ExcelData
from src.domain.nav_parse import parse_nav_commands
from src.domain.nav_parse.command import CommandKind
from src.domain.scope import (
    build_flow_steps,
    calc_execution_flow_count,
    flow_requires_cell_data,
    flow_requires_column_data,
    flow_requires_data,
    referenced_data_ids,
    referenced_data_sheets,
    resolve_cell_value,
    resolve_data_value,
)


class TestScope(unittest.TestCase):
    """実行対象フロー・ステップ構築。"""

    def test_calc_execution_flow_count_stops_at_blank(self) -> None:
        commands = ["[Tab]", "", "[Tab]"]
        self.assertEqual(calc_execution_flow_count(commands), 1)

    def test_flow_requires_data(self) -> None:
        self.assertTrue(flow_requires_data(["[Tab],[Data:1]"]))
        self.assertTrue(flow_requires_data(["[Data:sheet1,A2]"]))
        self.assertFalse(flow_requires_data(["[Tab]"]))

    def test_flow_requires_column_vs_cell(self) -> None:
        self.assertTrue(flow_requires_column_data(["[Data:1]"]))
        self.assertFalse(flow_requires_column_data(["[Data:sheet1,A2]"]))
        self.assertTrue(flow_requires_cell_data(["[Data:sheet1,A2]"]))
        self.assertFalse(flow_requires_cell_data(["[Data:1]"]))

    def test_scope_classifies_data_and_current_row_with_typed_commands(self) -> None:
        parsed = parse_nav_commands("[Data:sheet1,A2],[CurrentRowDown:1],[LoopRows]")
        self.assertEqual(
            [command.kind for command in parsed],
            [CommandKind.DATA, CommandKind.CURRENT_ROW, CommandKind.LOOP_START],
        )
        self.assertTrue(parsed[2].loop_rows)
        self.assertTrue(flow_requires_cell_data(["[Data:sheet1,A2]"]))
        self.assertTrue(flow_requires_data(["[CurrentRowDown:1]"]))

    def test_quoted_data_literal_is_not_column_ref(self) -> None:
        line = '["see [Data:1]"]'
        self.assertFalse(flow_requires_column_data([line]))
        self.assertEqual(referenced_data_ids([line]), set())

    def test_referenced_data_ids(self) -> None:
        ids = referenced_data_ids(["[Data:1],[Data:3]"])
        self.assertEqual(ids, {1, 3})
        self.assertEqual(referenced_data_ids(["[Data:sheet1,A2]"]), set())

    def test_referenced_data_sheets(self) -> None:
        names = referenced_data_sheets(["[Data:sheet1,A2],[Data:請求書,B1]"])
        self.assertEqual(names, {"sheet1", "請求書"})

    def test_resolve_cell_value(self) -> None:
        from src.domain.models import CellWorkbook

        workbook = CellWorkbook(
            sheet_names=["sheet1"],
            sheet_name_map={"sheet1": "sheet1"},
            cells={"sheet1": {"A2": "hello"}},
        )
        excel = ExcelData(headers=[], rows=[], workbook=workbook)
        self.assertEqual(resolve_cell_value(excel, "Sheet1", "A2"), "hello")
        self.assertEqual(resolve_cell_value(excel, "sheet1", "B9"), "")
        self.assertIsNone(resolve_cell_value(excel, "missing", "A1"))

    def test_resolve_data_value(self) -> None:
        excel = ExcelData(headers=["a", "b"], rows=[["x", "y"]])
        self.assertEqual(resolve_data_value(excel, 0, 1), "x")
        self.assertEqual(resolve_data_value(excel, 0, 2), "y")
        self.assertIsNone(resolve_data_value(excel, 0, 3))

    def test_resolve_csv_grid_table_and_cell(self) -> None:
        from src.services.data_reader import (
            cell_workbook_from_grids,
            table_as_cell_grid,
        )

        grid = table_as_cell_grid(["a", "b"], [["x", "y"]])
        workbook = cell_workbook_from_grids({"sample": grid})
        excel = ExcelData(
            headers=["a", "b"],
            rows=[["x", "y"]],
            workbook=workbook,
        )
        try:
            self.assertEqual(resolve_data_value(excel, 0, 1), "x")
            self.assertEqual(
                resolve_cell_value(excel, "sample", "B2"),
                "y",
            )
            self.assertIsNone(resolve_cell_value(excel, "missing", "A1"))
        finally:
            workbook.close()

    def test_build_flow_steps(self) -> None:
        commands = ["[Tab],[Tab]", "[Space],[100]"]
        steps = build_flow_steps(commands)
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0].tokens, ["tab", "tab"])
        self.assertEqual(steps[1].tokens, ["space", "delay:100"])


if __name__ == "__main__":
    unittest.main()
