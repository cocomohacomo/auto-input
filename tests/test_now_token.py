"""[Now:書式] と Data 入れ子のテスト。"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock, patch

import unittest

from src.domain.models import ExcelData, ExecutionContext, InputStep, WindowTarget
from src.domain.nav_parse import (
    data_cell_parts,
    format_nav_line,
    is_bare_now_token,
    is_data_cell_token,
    is_now_token,
    normalize_nav_line,
    parse_nav_line,
    resolve_dynamic_sheet_name,
    validate_nav_line,
)
from src.domain.now_format import (
    STANDALONE_NOW_FORMAT,
    format_now,
    is_valid_now_format,
)
from src.domain.scope import (
    flow_requires_cell_data,
    referenced_data_sheets,
)
from src.services.input_router import TokenRoute, plan_token


class TestNowFormat(unittest.TestCase):
    """日時書式。"""

    def test_zero_padded_day_token_00(self) -> None:
        when = datetime(2026, 9, 8, 15, 4, 5)
        self.assertEqual(format_now("00", when), "08")
        self.assertEqual(format_now("dd", when), "08")

    def test_yyyymmdd_and_time(self) -> None:
        when = datetime(2026, 9, 8, 15, 4, 5)
        self.assertEqual(format_now("yyyyMMdd", when), "20260908")
        self.assertEqual(format_now("HH:mm:ss", when), "15:04:05")

    def test_standalone_display_pattern(self) -> None:
        when = datetime(2026, 9, 15, 22, 26, 0)
        self.assertEqual(
            format_now(STANDALONE_NOW_FORMAT, when),
            "2026/09/15 22:26",
        )

    def test_invalid_format_rejected(self) -> None:
        self.assertFalse(is_valid_now_format(""))
        self.assertFalse(is_valid_now_format("hello"))
        self.assertFalse(is_valid_now_format("Now:[00]"))


class TestNowParse(unittest.TestCase):
    """[Now:…] パースと入れ子。"""

    def test_parse_now_default_and_format(self) -> None:
        tokens = parse_nav_line("[Now]")
        self.assertEqual(tokens, ["now:"])
        self.assertTrue(is_bare_now_token(tokens[0]))
        self.assertEqual(parse_nav_line("[Now:00]"), ["now:00"])
        self.assertFalse(is_bare_now_token("now:00"))
        self.assertEqual(
            parse_nav_line("[Now:yyyyMMdd]"),
            ["now:yyyyMMdd"],
        )

    def test_normalize_now(self) -> None:
        self.assertEqual(normalize_nav_line("[Now]"), "[Now]")
        self.assertEqual(normalize_nav_line("[now]"), "[Now]")
        self.assertEqual(normalize_nav_line("[now:00]"), "[Now:00]")

    def test_nested_bare_now_requires_format(self) -> None:
        """[Now] の意味は 1 つ（yyyy/MM/dd HH:mm）。シート欄では書式が必要（Q-17）。"""
        from src.domain.nav_parse import upgrade_legacy_notation, validate_nav_line

        self.assertEqual(parse_nav_line("[Data:[Now],A2]"), [])
        self.assertIn("書式", validate_nav_line("[Data:[Now],A2]").error_message)
        # 保存済みの旧記法は、読込時に以前と同じ意味（日の 2 桁）へ書き換える。
        upgraded = upgrade_legacy_notation("[Data:[Now],a2]")
        tokens = parse_nav_line(upgraded)
        sheet, address, mode = data_cell_parts(tokens[0])
        self.assertEqual(sheet, "now:00")
        self.assertEqual(address, "A2")
        self.assertEqual(mode, "paste")
        self.assertEqual(normalize_nav_line(upgraded), "[Data:[Now:00],A2]")

    def test_nested_data_now_sheet(self) -> None:
        tokens = parse_nav_line("[Data:[Now:00],A2]")
        self.assertEqual(len(tokens), 1)
        self.assertTrue(is_data_cell_token(tokens[0]))
        sheet, address, mode = data_cell_parts(tokens[0])
        self.assertTrue(is_now_token(sheet))
        self.assertEqual(now_format_of(sheet), "00")
        self.assertEqual(address, "A2")
        self.assertEqual(mode, "paste")
        self.assertEqual(
            normalize_nav_line("[Data:[Now:00],a2]"),
            "[Data:[Now:00],A2]",
        )

    def test_nested_data_now_with_mode(self) -> None:
        tokens = parse_nav_line("[Data:[Now:yyyyMMdd],B5,type]")
        sheet, address, mode = data_cell_parts(tokens[0])
        self.assertEqual(sheet, "now:yyyyMMdd")
        self.assertEqual(address, "B5")
        self.assertEqual(mode, "type")

    def test_bare_now_sheet_without_extra_brackets(self) -> None:
        tokens = parse_nav_line("[Data:Now:00,A1]")
        sheet, address, _mode = data_cell_parts(tokens[0])
        self.assertEqual(sheet, "now:00")
        self.assertEqual(address, "A1")
        self.assertEqual(
            format_nav_line(tokens),
            "[Data:[Now:00],A1]",
        )

    def test_sequence_with_nested_data(self) -> None:
        tokens = parse_nav_line("[Tab],[Data:[Now:00],A2],[Enter]")
        self.assertEqual(tokens[0], "tab")
        self.assertTrue(is_data_cell_token(tokens[1]))
        self.assertEqual(tokens[2], "enter")

    def test_padded_now_format_normalizes(self) -> None:
        self.assertEqual(
            normalize_nav_line("[Data:[Now: 00],A1]"),
            "[Data:[Now:00],A1]",
        )
        self.assertEqual(normalize_nav_line("[Now: 00]"), "[Now:00]")

    def test_invalid_nested_now_format_message(self) -> None:
        result = validate_nav_line("[Data:[Now:hello],A1]")
        self.assertFalse(result.ok)
        self.assertIn("日時書式", result.error_message or "")
        standalone = validate_nav_line("[Now:hello]")
        self.assertFalse(standalone.ok)
        self.assertIn("日時書式", standalone.error_message or "")

    def test_nested_address_is_rejected(self) -> None:
        result = validate_nav_line("[Data:sheet,[Now:00]]")
        self.assertFalse(result.ok)
        self.assertIn("セル番地", result.error_message or "")
        missing = validate_nav_line("[Data:[Now:00]]")
        self.assertFalse(missing.ok)
        self.assertIn("セル番地がありません", missing.error_message or "")

    def test_nested_non_now_is_rejected(self) -> None:
        result = validate_nav_line("[Data:[Tab],A2]")
        self.assertFalse(result.ok)

    def test_quoted_nested_brackets_stay_literal(self) -> None:
        tokens = parse_nav_line('["see [Data:1]"]')
        self.assertEqual(len(tokens), 1)
        self.assertTrue(tokens[0].startswith("text:"))
        self.assertFalse(flow_requires_cell_data(['["see [Data:1]"]']))

    def test_unbalanced_nested_brackets_fail(self) -> None:
        result = validate_nav_line("[Data:[Now:00,A2]")
        self.assertFalse(result.ok)

    def test_referenced_sheet_keeps_now_token(self) -> None:
        names = referenced_data_sheets(["[Data:[Now:00],A2]"])
        self.assertEqual(names, {"now:00"})

    def test_resolve_dynamic_sheet_name(self) -> None:
        when = datetime(2026, 9, 8)
        with patch(
            "src.domain.now_format.local_now",
            return_value=when,
        ):
            self.assertEqual(resolve_dynamic_sheet_name("now:00"), "08")
            self.assertEqual(resolve_dynamic_sheet_name("now: 00"), "08")
            self.assertEqual(
                resolve_dynamic_sheet_name("sheet1"),
                "sheet1",
            )


def now_format_of(token: str) -> str:
    """テスト用: now: 以降を返す。"""
    from src.domain.nav_parse import now_token_format

    return now_token_format(token)


class TestNowExecution(unittest.TestCase):
    """実行経路。"""

    def test_invalid_now_format_raises(self) -> None:
        from src.domain.nav_parse import format_now_token_value

        with self.assertRaises(ValueError) as ctx:
            format_now_token_value("now:???")
        self.assertIn("日時書式", str(ctx.exception))

    def test_now_token_is_text_route(self) -> None:
        token = parse_nav_line("[Now:00]")[0]
        self.assertEqual(plan_token(token).route, TokenRoute.TEXT)
        self.assertEqual(
            plan_token(parse_nav_line("[Now]")[0]).route,
            TokenRoute.TEXT,
        )

    @patch("src.domain.now_format.local_now")
    @patch("src.services.input_engine.time.sleep")
    @patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v")
    @patch("src.services.input_router.execute_token")
    @patch("src.services.input_engine.win_clipboard")
    @patch("src.services.input_engine.win_window")
    def test_nested_now_sheet_sends_cell(
        self,
        mock_window: MagicMock,
        mock_clipboard: MagicMock,
        mock_press: MagicMock,
        mock_hotkey: MagicMock,
        mock_sleep: MagicMock,
        mock_now: MagicMock,
    ) -> None:
        from src.domain.models import CellWorkbook
        from src.services.input_engine import InputEngine

        mock_now.return_value = datetime(2026, 9, 8, 10, 0, 0)
        done = MagicMock()
        sent = MagicMock()
        engine = InputEngine(on_complete=done, on_evaluated_value=sent)
        steps = [
            InputStep(
                order=1,
                tokens=parse_nav_line("[Data:[Now:00],A2]"),
            ),
        ]
        workbook = CellWorkbook(
            sheet_names=["08"],
            sheet_name_map={"08": "08"},
            cells={"08": {"A2": "本日値"}},
        )
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=[], rows=[], workbook=workbook),
            current_row_index=0,
            clear_clipboard_per_flow=True,
        )
        mock_window.is_foreground.return_value = True
        mock_window.is_own_process_window.return_value = False
        mock_window.get_foreground_hwnd.return_value = 1
        engine.start(steps, WindowTarget(1, "Test"), 10, context)
        engine.join(timeout=5)
        self.assertFalse(engine.is_running)
        mock_clipboard.set_text.assert_called_once_with("本日値")
        mock_hotkey.assert_called_once()
        sent.assert_called_once_with(1, "本日値")
        done.assert_called_once()

    @patch("src.infra.win_clipboard.set_text")
    @patch("src.infra.win_keyboard.type_text")
    @patch("src.domain.now_format.local_now")
    def test_standalone_now_types_datetime(
        self,
        mock_now: MagicMock,
        type_text: MagicMock,
        set_text: MagicMock,
    ) -> None:
        """書式なし [Now] も他の生成文字列と同じく既定は直接入力（Q-02）。"""
        from src.services.input_router import execute_token

        mock_now.return_value = datetime(2026, 9, 15, 22, 26, 0)
        execute_token(parse_nav_line("[Now]")[0])
        type_text.assert_called_once_with("2026/09/15 22:26")
        set_text.assert_not_called()

    @patch("src.infra.win_keyboard.hotkey_ctrl_v")
    @patch("src.infra.win_clipboard.set_text")
    @patch("src.domain.now_format.local_now")
    def test_now_with_paste_mode_pastes(
        self,
        mock_now: MagicMock,
        set_text: MagicMock,
        hotkey: MagicMock,
    ) -> None:
        from src.services.input_router import execute_token

        mock_now.return_value = datetime(2026, 9, 15, 22, 26, 0)
        execute_token(parse_nav_line("[Now,paste]")[0])
        set_text.assert_called_once_with("2026/09/15 22:26")
        hotkey.assert_called_once()

    @patch("src.infra.win_keyboard.type_text")
    @patch("src.domain.now_format.local_now")
    def test_formatted_now_00_still_types(
        self,
        mock_now: MagicMock,
        type_text: MagicMock,
    ) -> None:
        from src.services.input_router import execute_token

        mock_now.return_value = datetime(2026, 9, 8, 15, 4, 5)
        execute_token(parse_nav_line("[Now:00]")[0])
        type_text.assert_called_once_with("08")

    @patch("src.infra.win_keyboard.type_text")
    @patch("src.domain.now_format.local_now")
    def test_standalone_now_types_formatted_date(
        self,
        mock_now: MagicMock,
        type_text: MagicMock,
    ) -> None:
        from src.services.input_router import execute_token

        mock_now.return_value = datetime(2026, 9, 8, 15, 4, 5)
        execute_token(parse_nav_line("[Now:yyyy/MM/dd]")[0])
        type_text.assert_called_once_with("2026/09/08")

    def _run_nested(
        self,
        command: str,
        workbook: object,
        *,
        now: datetime,
    ) -> tuple[MagicMock, MagicMock, MagicMock]:
        from src.services.input_engine import InputEngine

        err = MagicMock()
        sent = MagicMock()
        set_text = MagicMock()
        engine = InputEngine(on_error=err, on_evaluated_value=sent)
        steps = [InputStep(order=1, tokens=parse_nav_line(command))]
        context = ExecutionContext(
            image_templates={},
            excel=ExcelData(headers=[], rows=[], workbook=workbook),
            current_row_index=0,
        )
        with (
            patch(
                "src.services.input_engine.win_window.is_foreground",
                return_value=True,
            ),
            patch("src.services.input_engine.time.sleep"),
            patch(
                "src.services.input_engine.win_clipboard.set_text",
                set_text,
            ),
            patch("src.services.input_engine.win_keyboard.hotkey_ctrl_v"),
            patch("src.domain.now_format.local_now", return_value=now),
        ):
            engine.start(steps, WindowTarget(1, "Test"), 0, context)
            engine._thread.join(timeout=2)
        return err, sent, set_text

    def test_nested_now_missing_sheet_does_not_send(self) -> None:
        from src.domain.models import CellWorkbook

        workbook = CellWorkbook(
            sheet_names=["08"],
            sheet_name_map={"08": "08"},
            cells={"08": {"A1": "x"}},
        )
        err, sent, clipboard = self._run_nested(
            "[Data:[Now:00],A1]",
            workbook,
            now=datetime(2026, 9, 9),
        )
        err.assert_called_once()
        self.assertIn("09", err.call_args[0][0])
        sent.assert_not_called()
        clipboard.assert_not_called()

    def test_nested_now_invalid_sheet_chars_are_rejected_before_run(self) -> None:
        """シート名に使えない文字を作る書式は、入力時に検証エラーになる（Q-17）。

        以前は実行時（または実行前チェック）まで分からなかった。
        """
        from src.domain.nav_parse import validate_nav_line

        result = validate_nav_line("[Data:[Now:yyyy/MM/dd],A1]")
        self.assertFalse(result.ok)
        self.assertIn("/", result.error_message)
        self.assertEqual(parse_nav_line("[Data:[Now:yyyy/MM/dd],A1]"), [])

    def test_nested_empty_cell_does_not_send(self) -> None:
        from src.domain.models import CellWorkbook

        workbook = CellWorkbook(
            sheet_names=["08"],
            sheet_name_map={"08": "08"},
            cells={"08": {"A1": "   "}},
        )
        err, sent, clipboard = self._run_nested(
            "[Data:[Now:00],A1]",
            workbook,
            now=datetime(2026, 9, 8),
        )
        err.assert_not_called()
        sent.assert_not_called()
        clipboard.assert_not_called()

    def test_nested_unconvertible_kind_reports_error(self) -> None:
        from src.domain.models import CellWorkbook

        workbook = CellWorkbook(
            sheet_names=["08"],
            sheet_name_map={"08": "08"},
            cells={"08": {"A1": "abc"}},
        )
        err, sent, clipboard = self._run_nested(
            "[Data:[Now:00],A1,date]",
            workbook,
            now=datetime(2026, 9, 8),
        )
        err.assert_called_once()
        self.assertIn("変換", err.call_args[0][0])
        sent.assert_not_called()
        clipboard.assert_not_called()


if __name__ == "__main__":
    unittest.main()
