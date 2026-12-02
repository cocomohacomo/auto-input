"""[CurrentSheet] トークンのテスト。"""

from __future__ import annotations

from unittest.mock import MagicMock, patch
import unittest

from src.domain.models import (
    CellWorkbook,
    ExcelData,
    ExecutionContext,
    InputStep,
    WindowTarget,
)
from src.domain.nav_parse import (
    CURRENT_SHEET_TOKEN,
    data_cell_parts,
    data_token_value_kind,
    is_current_sheet_token,
    is_data_cell_token,
    normalize_nav_line,
    parse_nav_line,
    resolve_dynamic_sheet_name,
    validate_nav_line,
)
from src.domain.scope import (
    flow_requires_current_sheet,
    referenced_data_sheets,
)
from src.services.input_router import (
    RouterContext,
    TokenRoute,
    plan_token,
)


class TestCurrentSheetParse(unittest.TestCase):
    """パース・正規化・入れ子。"""

    def test_standalone_parse_and_normalize(self) -> None:
        self.assertEqual(
            parse_nav_line("[CurrentSheet]"),
            [CURRENT_SHEET_TOKEN],
        )
        self.assertEqual(
            parse_nav_line("[currentsheet]"),
            [CURRENT_SHEET_TOKEN],
        )
        self.assertEqual(
            normalize_nav_line("[currentsheet]"),
            "[CurrentSheet]",
        )
        self.assertTrue(is_current_sheet_token(CURRENT_SHEET_TOKEN))

    def test_nested_data_current_sheet(self) -> None:
        tokens = parse_nav_line("[Data:[CurrentSheet],B2]")
        self.assertEqual(len(tokens), 1)
        self.assertTrue(is_data_cell_token(tokens[0]))
        sheet, address, mode = data_cell_parts(tokens[0])
        self.assertEqual(sheet, CURRENT_SHEET_TOKEN)
        self.assertEqual(address, "B2")
        self.assertEqual(mode, "paste")
        self.assertEqual(
            normalize_nav_line("[Data:[CurrentSheet],b2]"),
            "[Data:[CurrentSheet],B2]",
        )

    def test_bare_current_sheet_without_extra_brackets(self) -> None:
        tokens = parse_nav_line("[Data:CurrentSheet,B2]")
        sheet, address, _mode = data_cell_parts(tokens[0])
        self.assertEqual(sheet, CURRENT_SHEET_TOKEN)
        self.assertEqual(address, "B2")
        self.assertEqual(
            normalize_nav_line("[Data:CurrentSheet,B2]"),
            "[Data:[CurrentSheet],B2]",
        )

    def test_nested_with_value_kind_and_mode(self) -> None:
        tokens = parse_nav_line(
            "[Data:[CurrentSheet],B2,date,type]",
        )
        sheet, address, mode = data_cell_parts(tokens[0])
        self.assertEqual(sheet, CURRENT_SHEET_TOKEN)
        self.assertEqual(address, "B2")
        self.assertEqual(mode, "type")
        self.assertEqual(data_token_value_kind(tokens[0]), "date")
        self.assertEqual(
            normalize_nav_line("[Data:[CurrentSheet],B2,date,type]"),
            "[Data:[CurrentSheet],B2,date,type]",
        )

    def test_referenced_sheet_keeps_token(self) -> None:
        names = referenced_data_sheets(
            ["[Data:[CurrentSheet],A2]"],
        )
        self.assertEqual(names, {CURRENT_SHEET_TOKEN})
        self.assertTrue(
            flow_requires_current_sheet(["[CurrentSheet]"]),
        )
        self.assertTrue(
            flow_requires_current_sheet(
                ["[Data:[CurrentSheet],A1]"],
            ),
        )
        self.assertFalse(flow_requires_current_sheet(["[Data:1]"]))

    def test_resolve_dynamic_sheet_name(self) -> None:
        self.assertEqual(
            resolve_dynamic_sheet_name("currentsheet", "請求書"),
            "請求書",
        )
        self.assertEqual(
            resolve_dynamic_sheet_name("sheet1", "請求書"),
            "sheet1",
        )

    def test_invalid_nested_still_fails(self) -> None:
        result = validate_nav_line("[Data:[Tab],A2]")
        self.assertFalse(result.ok)
        self.assertIn("入れ子", result.error_message or "")

    def test_nested_address_current_sheet_rejected(self) -> None:
        result = validate_nav_line("[Data:sheet,[CurrentSheet]]")
        self.assertFalse(result.ok)
        self.assertIn("セル番地", result.error_message or "")

    def test_nested_current_sheet_requires_address(self) -> None:
        result = validate_nav_line("[Data:[CurrentSheet]]")
        self.assertFalse(result.ok)
        self.assertIn("セル番地がありません", result.error_message or "")


class TestCurrentSheetExecution(unittest.TestCase):
    """実行経路。"""

    def test_standalone_is_text_route(self) -> None:
        token = parse_nav_line("[CurrentSheet]")[0]
        self.assertEqual(plan_token(token).route, TokenRoute.TEXT)

    @patch("src.infra.win_clipboard.set_text")
    @patch("src.infra.win_keyboard.type_text")
    def test_standalone_types_sheet_name(
        self,
        type_text: MagicMock,
        set_text: MagicMock,
    ) -> None:
        """既定は直接入力（SPEC §7.2.3 / Q-02）。クリップボードは使わない。"""
        from src.services.input_router import execute_token

        execute_token(
            parse_nav_line("[CurrentSheet]")[0],
            RouterContext(current_sheet_name="請求書"),
        )
        type_text.assert_called_once_with("請求書")
        set_text.assert_not_called()

    @patch("src.infra.win_keyboard.hotkey_ctrl_v")
    @patch("src.infra.win_clipboard.set_text")
    def test_paste_mode_pastes_sheet_name(
        self,
        set_text: MagicMock,
        hotkey: MagicMock,
    ) -> None:
        from src.services.input_router import execute_token

        execute_token(
            parse_nav_line("[CurrentSheet,paste]")[0],
            RouterContext(current_sheet_name="請求書"),
        )
        set_text.assert_called_once_with("請求書")
        hotkey.assert_called_once()

    def test_standalone_empty_sheet_raises(self) -> None:
        from src.messages import CURRENT_SHEET_NOT_SELECTED
        from src.services.input_router import execute_token

        with self.assertRaises(ValueError) as ctx:
            execute_token(
                parse_nav_line("[CurrentSheet]")[0],
                RouterContext(current_sheet_name=""),
            )
        self.assertEqual(str(ctx.exception), CURRENT_SHEET_NOT_SELECTED)

    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_nested_current_sheet_sends_cell(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        mock_press: MagicMock,
        mock_hotkey: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        from src.services.input_engine import InputEngine

        done = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_complete=done, on_evaluated_value=sent)
        steps = [
            InputStep(
                order=1,
                tokens=parse_nav_line("[Data:[CurrentSheet],A2]"),
            ),
        ]
        workbook = CellWorkbook(
            sheet_names=["請求書"],
            sheet_name_map={"請求書": "請求書"},
            cells={"請求書": {"A2": "帳票値"}},
        )
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=[], rows=[], workbook=workbook),
            current_row_index=0,
            current_sheet_name="請求書",
            clear_clipboard_per_flow=True,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine._thread.join(timeout=2)
        mock_clipboard.set_text.assert_called_once_with("帳票値")
        mock_hotkey.assert_called_once()
        sent.assert_called_once_with(1, "帳票値")
        done.assert_called_once()


if __name__ == "__main__":
    unittest.main()
