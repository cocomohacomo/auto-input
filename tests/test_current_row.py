"""[CurrentRowUp/Down/Set] と Table 入れ子のテスト。"""

from __future__ import annotations

from unittest.mock import MagicMock, patch
import unittest

from src.domain.models import (
    ExcelData,
    ExecutionContext,
    InputStep,
    WindowTarget,
)
from src.domain.nav_parse import (
    CURRENT_ROW_DOWN_PREFIX,
    CURRENT_ROW_SET_PREFIX,
    CURRENT_ROW_UP_PREFIX,
    current_row_token_action,
    current_row_token_amount,
    is_current_row_token,
    is_table_token,
    normalize_nav_line,
    parse_nav_line,
    validate_nav_line,
)
from src.domain.scope import flow_requires_current_row, flow_requires_data
from src.messages import (
    CURRENT_ROW_NO_DATA,
    CURRENT_ROW_SET_OUT_OF_RANGE,
)
from src.services.input_engine import InputEngine


class TestCurrentRowParse(unittest.TestCase):
    """パース・正規化・入れ子。"""

    def test_standalone_parse_and_normalize(self) -> None:
        self.assertEqual(
            parse_nav_line("[CurrentRowUp:1]"),
            [f"{CURRENT_ROW_UP_PREFIX}1"],
        )
        self.assertEqual(
            parse_nav_line("[CurrentRowDown:2]"),
            [f"{CURRENT_ROW_DOWN_PREFIX}2"],
        )
        self.assertEqual(
            parse_nav_line("[CurrentRowSet:3]"),
            [f"{CURRENT_ROW_SET_PREFIX}3"],
        )
        self.assertEqual(
            normalize_nav_line("[currentrowup:1]"),
            "[CurrentRowUp:1]",
        )
        self.assertTrue(
            is_current_row_token(f"{CURRENT_ROW_UP_PREFIX}1"),
        )
        self.assertEqual(
            current_row_token_action(f"{CURRENT_ROW_DOWN_PREFIX}2"),
            "down",
        )
        self.assertEqual(
            current_row_token_amount(f"{CURRENT_ROW_SET_PREFIX}3"),
            3,
        )

    def test_nested_table_current_row(self) -> None:
        tokens = parse_nav_line("[Table:[CurrentRowUp:1]]")
        self.assertEqual(tokens, [f"{CURRENT_ROW_UP_PREFIX}1"])
        self.assertEqual(
            normalize_nav_line("[Table:[CurrentRowDown:1]]"),
            "[CurrentRowDown:1]",
        )

    def test_nested_table_current_row_with_column(self) -> None:
        from src.domain.nav_parse import set_nav_label_providers

        set_nav_label_providers(
            data_name=lambda _data_id: None,
            image_label=lambda _template_id: None,
        )
        tokens = parse_nav_line("[Table:[CurrentRowDown:1],2]")
        self.assertEqual(len(tokens), 2)
        self.assertEqual(tokens[0], f"{CURRENT_ROW_DOWN_PREFIX}1")
        self.assertTrue(is_table_token(tokens[1]))
        self.assertEqual(
            normalize_nav_line("[Table:[CurrentRowDown:1],2]"),
            "[CurrentRowDown:1],[Table:2]",
        )

    def test_zero_amount_rejected(self) -> None:
        self.assertEqual(parse_nav_line("[CurrentRowUp:0]"), [])
        result = validate_nav_line("[CurrentRowSet:0]")
        self.assertFalse(result.ok)

    def test_flow_requires_data(self) -> None:
        self.assertTrue(
            flow_requires_current_row(["[CurrentRowDown:1]"]),
        )
        self.assertTrue(flow_requires_data(["[CurrentRowSet:1]"]))
        self.assertTrue(
            flow_requires_data(["[Table:[CurrentRowUp:1]]"]),
        )


class TestCurrentRowExecution(unittest.TestCase):
    """実行時のカレント行更新。"""

    def _excel(self) -> ExcelData:
        return ExcelData(
            headers=["A", "B"],
            rows=[["a1", "b1"], ["a2", "b2"], ["a3", "b3"]],
        )

    def test_up_down_set_and_callback(self) -> None:
        rows: list[int] = []
        engine = InputEngine(on_current_row=rows.append)
        context = ExecutionContext(
            image_templates={},
            excel=self._excel(),
            current_row_index=1,
        )
        engine._apply_current_row_token(
            f"{CURRENT_ROW_UP_PREFIX}1",
            context,
        )
        self.assertEqual(context.current_row_index, 0)
        self.assertEqual(rows, [0])
        engine._apply_current_row_token(
            f"{CURRENT_ROW_DOWN_PREFIX}2",
            context,
        )
        self.assertEqual(context.current_row_index, 2)
        engine._apply_current_row_token(
            f"{CURRENT_ROW_SET_PREFIX}2",
            context,
        )
        self.assertEqual(context.current_row_index, 1)

    def test_set_out_of_range(self) -> None:
        engine = InputEngine()
        context = ExecutionContext(
            image_templates={},
            excel=self._excel(),
            current_row_index=0,
        )
        with self.assertRaises(ValueError) as raised:
            engine._apply_current_row_token(
                f"{CURRENT_ROW_SET_PREFIX}9",
                context,
            )
        self.assertEqual(str(raised.exception), CURRENT_ROW_SET_OUT_OF_RANGE)

    def test_no_data_rows(self) -> None:
        engine = InputEngine()
        context = ExecutionContext(
            image_templates={},
            excel=None,
            current_row_index=0,
        )
        with self.assertRaises(ValueError) as raised:
            engine._apply_current_row_token(
                f"{CURRENT_ROW_DOWN_PREFIX}1",
                context,
            )
        self.assertEqual(str(raised.exception), CURRENT_ROW_NO_DATA)

    @patch("src.services.input_engine.win_keyboard")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_nested_then_table_sends_next_row(
        self,
        _window: MagicMock,
        clipboard: MagicMock,
        _keyboard: MagicMock,
    ) -> None:
        clipboard.get_text.return_value = ""
        clipboard.get_sequence_number.return_value = 0
        done: list[str | None] = []
        engine = InputEngine(on_complete=lambda msg: done.append(msg))
        target = WindowTarget(hwnd=1, title="t", width=100, height=100)
        context = ExecutionContext(
            image_templates={},
            excel=self._excel(),
            current_row_index=0,
        )
        steps = [
            InputStep(
                order=1,
                tokens=parse_nav_line("[Table:[CurrentRowDown:1],1]"),
            ),
        ]
        engine._execute_token_block(
            steps[0].tokens,
            0,
            len(steps[0].tokens),
            0,
            target=target,
            context=context,
            steps=steps,
            pc=0,
            control=None,
        )
        self.assertEqual(context.current_row_index, 1)
        clipboard.set_text.assert_called_with("a2")


if __name__ == "__main__":
    unittest.main()
