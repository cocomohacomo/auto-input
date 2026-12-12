"""事務作業向けに足したコマンドのテスト。

整形オプション（date=・和暦・前後・half / full・digits など）、[Join]、[Confirm]、
[Screenshot]、[WriteBack]、[WaitWindowGone]、[LoopRows:empty=N]、出力フォルダの設定。
"""

from __future__ import annotations

import csv
import threading
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from src.domain.models import ExcelData, ExecutionContext, InputStep, WindowTarget
from src.domain.nav_parse import format_nav_line, nav_line_error, parse_nav_line
from src.domain.nav_parse.command import CommandKind, to_command
from src.domain.now_format import format_now
from src.domain.value_fx import (
    apply_fx_to_text,
    apply_text_filters,
    to_fullwidth,
    to_halfwidth,
)
from src.infra.setting_schema import normalize_options
from src.infra import win_actions
from src.services.data_values import resolve_data_token_value, resolve_join_token_value
from src.services.input_engine import InputEngine
from src.services.run_outputs import (
    RESULT_HEADER,
    RowInfo,
    append_result,
    expand_screenshot_name,
    result_file_path,
)


def roundtrip(line: str) -> str:
    tokens = parse_nav_line(line)
    assert tokens, f"parse failed: {line}"
    formatted = format_nav_line(tokens)
    assert parse_nav_line(formatted) == tokens, formatted
    return formatted


def context_with(rows: list[list[str]], headers: list[str] | None = None, row: int = 0) -> ExecutionContext:
    return ExecutionContext(
        image_templates={},
        excel=ExcelData(headers=headers or [f"c{i}" for i in range(len(rows[0]))], rows=rows),
        current_row_index=row,
    )


class TestFxNotation(unittest.TestCase):
    def test_roundtrip(self) -> None:
        for line in (
            "[Table:3,date=yyyyMMdd]",
            "[Table:3,date=yyyy/MM/dd HH:mm]",
            "[Table:2,digits,key]",
            "[Table:1,half,pad=7]",
            "[Table:1,date,+1d,monthend]",
            "[Data:sheet1,A2,full]",
            "[Data:[Now:00],A2,trim,key,each=Tab]",
            "[Now:yyyy/MM/dd,+1d]",
            "[Now,-1m]",
            '["ｶﾞｷﾞ abc",full]',
            "[CurrentSheet,half,paste]",
            '[Join:"{1} {2}"]',
            '[Join:"〒{5}",digits,type]',
        ):
            with self.subTest(line=line):
                self.assertEqual(roundtrip(line), line)

    def test_label_is_dropped_but_options_kept(self) -> None:
        self.assertEqual(roundtrip("[Table:1,氏名,half,pad=7]"), "[Table:1,half,pad=7]")

    def test_errors_are_explained(self) -> None:
        cases = {
            "[Table:1,pad=99]": "pad=1〜30",
            "[Table:1,half,full]": "half と full",
            '["abc",+1d]': "表・セル・[Now]",
            "[Now:yyyy,+1x]": "+1d",
            "[Table:1,serial,+1d]": "serial / text",
            "[Now:yyyy,date=MM,+1d]": "[Now:書式]",
            "[Table:1,date=zz]": "書式が読めません",
            '[Join:"abc"]': "{列ID}",
        }
        for line, expected in cases.items():
            with self.subTest(line=line):
                result = nav_line_error(line)
                self.assertIsNotNone(result)
                assert result is not None
                self.assertIn(expected, result.error_message)

    def test_existing_notation_unchanged(self) -> None:
        for line in ("[Table:1,date,type]", "[Now:yyyyMMdd]", '["a,b"]', "[Data:[Now:00],A2]", "[LoopRows]"):
            with self.subTest(line=line):
                self.assertEqual(roundtrip(line), line)


class TestTransforms(unittest.TestCase):
    def test_wareki(self) -> None:
        self.assertEqual(format_now("gggee年M月d日", datetime(2026, 12, 12)), "令和08年12月12日")
        self.assertEqual(format_now("ge.MM.dd", datetime(2019, 4, 30)), "H31.04.30")
        self.assertEqual(format_now("gge年", datetime(1989, 1, 7)), "昭64年")

    def test_era_letters_need_g(self) -> None:
        # 以前の書式の e は文字のまま（g を含むときだけ和暦）。
        self.assertEqual(format_now("yyyyMMdd e", datetime(2026, 1, 1)), "20260101 e")

    def test_date_shift_and_format(self) -> None:
        self.assertEqual(apply_fx_to_text("2026/01/31", ("+1m", "date=yyyyMMdd")), "20260228")
        self.assertEqual(apply_fx_to_text("2026/02/10 00:00:00", ("monthend",)), "2026/02/28")
        self.assertEqual(apply_fx_to_text("2026/03/10", ("monthstart", "-1d")), "2026/02/28")
        self.assertEqual(apply_fx_to_text("2024/02/29", ("+1y",)), "2025/02/28")
        with self.assertRaisesRegex(ValueError, "範囲を超えました"):
            apply_fx_to_text("9999/12/31", ("+1d",))

    def test_width(self) -> None:
        self.assertEqual(to_halfwidth("ＡＢＣ１２３　ガギグ・ー"), "ABC123 ｶﾞｷﾞｸﾞ･ｰ")
        self.assertEqual(to_fullwidth("ABC 123 ｶﾞｷﾞﾊﾟ"), "ＡＢＣ　１２３　ガギパ")

    def test_text_filters(self) -> None:
        self.assertEqual(apply_text_filters("〒１２３－４５６７", ("digits",)), "1234567")
        self.assertEqual(apply_text_filters("1234567.5", ("comma",)), "1,234,567.5")
        self.assertEqual(apply_text_filters("42", ("pad=6",)), "000042")
        self.assertEqual(apply_text_filters("-42", ("pad=6",)), "-00042")
        self.assertEqual(apply_text_filters("+42", ("pad=6",)), "+00042")
        self.assertEqual(apply_text_filters(" 山田　太郎 ", ("trim", "nospace")), "山田太郎")
        self.assertEqual(apply_text_filters("1\n2", ("nospace",)), "12")
        self.assertEqual(apply_text_filters("9" * 5000, ("comma",)).count(","), 1666)
        with self.assertRaises(ValueError):
            apply_text_filters("abc", ("comma",))


class TestValueResolution(unittest.TestCase):
    def test_table_options_applied(self) -> None:
        context = context_with([["2026/01/31", "03-1234-5678", "ﾔﾏﾀﾞ"]])
        cases = {
            "[Table:1,date=yyyyMMdd]": "20260131",
            "[Table:1,date,+1d]": "2026/02/01",
            "[Table:1,date=gggee年M月d日]": "令和08年1月31日",
            "[Table:2,digits]": "0312345678",
            "[Table:3,full]": "ヤマダ",
        }
        for line, expected in cases.items():
            with self.subTest(line=line):
                token = parse_nav_line(line)[0]
                self.assertEqual(resolve_data_token_value(token, context), expected)

    def test_empty_after_filter_is_empty_data(self) -> None:
        context = context_with([["abc"]])
        token = parse_nav_line("[Table:1,digits]")[0]
        self.assertIsNone(resolve_data_token_value(token, context))

    def test_join(self) -> None:
        context = context_with([["山田", "太郎", "１２３"]])
        token = parse_nav_line('[Join:"{1} {2}"]')[0]
        self.assertEqual(to_command(token).kind, CommandKind.JOIN)
        self.assertEqual(to_command(token).send_mode, "paste")
        self.assertEqual(resolve_join_token_value(token, context), "山田 太郎")
        token = parse_nav_line('[Join:"No.{3}",half]')[0]
        self.assertEqual(resolve_join_token_value(token, context), "No.123")

    def test_join_all_empty_and_missing_column(self) -> None:
        context = context_with([["", ""]])
        self.assertIsNone(resolve_join_token_value(parse_nav_line('[Join:"{1}-{2}"]')[0], context))
        with self.assertRaises(ValueError):
            resolve_join_token_value(parse_nav_line('[Join:"{9}"]')[0], context)

    def test_now_shift(self) -> None:
        from src.domain.nav_parse import format_now_token_value

        with patch("src.domain.now_format.local_now", return_value=datetime(2026, 12, 31, 9, 0)):
            self.assertEqual(format_now_token_value("now:yyyy/MM/dd", fx=("+1d",)), "2027/01/01")
            self.assertEqual(format_now_token_value("now:yyyy/MM/dd", fx=("monthstart",)), "2026/12/01")


def run_block(engine: InputEngine, line: str, context: ExecutionContext) -> tuple[str, int | None, str | None]:
    tokens = parse_nav_line(line)
    return engine._execute_token_block(
        tokens,
        0,
        len(tokens),
        0,
        target=WindowTarget(hwnd=0, title=""),
        context=context,
        steps=[InputStep(order=1, tokens=tokens)],
        pc=0,
        control=None,
    )


def quiet_engine(sent: list[str]) -> InputEngine:
    engine = InputEngine()
    engine._sleep_ms = lambda _ms: None  # type: ignore[method-assign]
    engine._abort_check = lambda: None  # type: ignore[method-assign]
    engine._transmit_data_value = lambda _token, value: sent.append(value)  # type: ignore[method-assign]
    return engine


class TestLoopRowsEmpty(unittest.TestCase):
    def test_only_rows_with_empty_column(self) -> None:
        sent: list[str] = []
        context = context_with([["a", "済"], ["b", ""], ["c", "済"], ["d", " "]])
        run_block(quiet_engine(sent), "[LoopRows:empty=2],[Table:1],[EndLoop]", context)
        self.assertEqual(sent, ["b", "d"])

    def test_no_rows_skips_loop(self) -> None:
        sent: list[str] = []
        context = context_with([["a", "済"]])
        run_block(quiet_engine(sent), '[LoopRows:empty=2],[Table:1],[EndLoop],["end"]', context)
        self.assertEqual(sent, [])

    def test_flow_level_loop_rows_visits_only_empty_column_rows(self) -> None:
        context = context_with([["a", "済"], ["b", ""], ["c", "済"], ["d", " "]])
        engine = quiet_engine([])
        frames = []
        command = to_command(parse_nav_line("[LoopRows:empty=2]")[0])

        self.assertEqual(engine._start_loop(command, 1, 3, frames, context), 1)
        visited = [context.current_row_index]
        while frames:
            next_pc, again = engine._finish_loop_lap(frames, context)
            if again:
                visited.append(context.current_row_index)
            else:
                self.assertEqual(next_pc, 4)
        self.assertEqual(visited, [1, 3])

    def test_notation(self) -> None:
        self.assertEqual(roundtrip("[LoopRows:empty=5]"), "[LoopRows:empty=5]")
        self.assertIsNotNone(nav_line_error("[LoopRows:empty=0]"))


class TestConfirm(unittest.TestCase):
    def test_ok_continues_cancel_ends(self) -> None:
        for answer, expected in ((True, ["x"]), (False, [])):
            with self.subTest(answer=answer):
                sent: list[str] = []
                engine = quiet_engine(sent)
                asked: list[str] = []

                def ask(message: str, cancelled: threading.Event, answer: bool = answer) -> bool:
                    asked.append(message)
                    return answer

                engine.set_confirm_handler(None, ask)
                with patch("src.services.input_engine.win_keyboard.wait_for_physical_release"):
                    action, _skip, message = run_block(
                        engine, '[Confirm:"金額は?"],[Table:1]', context_with([["x"]])
                    )
                self.assertEqual(asked, ["金額は?"])
                self.assertEqual(sent, expected)
                if not answer:
                    self.assertEqual(action, "end")
                    self.assertIn("[Confirm]", message or "")

    def test_without_handler_is_error(self) -> None:
        with self.assertRaises(ValueError):
            run_block(quiet_engine([]), "[Confirm]", context_with([["x"]]))

    def test_stop_closes_active_confirmation_and_cannot_continue(self) -> None:
        engine = quiet_engine([])
        queued: list[object] = []
        started = threading.Event()
        errors: list[BaseException] = []

        def ask(_message: str, cancelled: threading.Event) -> bool:
            started.set()
            cancelled.wait(timeout=1)
            # Deliberately return True even after stop to exercise the worker-side guard.
            return True

        engine.set_confirm_handler(queued.append, ask)

        def run_confirm() -> None:
            try:
                engine._ask_confirm("確認")
            except BaseException as exc:
                errors.append(exc)

        worker = threading.Thread(target=run_confirm)
        worker.start()
        for _ in range(100):
            if queued:
                break
            threading.Event().wait(0.01)
        self.assertEqual(len(queued), 1)
        ui = threading.Thread(target=queued[0])  # type: ignore[arg-type]
        ui.start()
        self.assertTrue(started.wait(1))
        engine.stop()
        worker.join(timeout=1)
        ui.join(timeout=1)
        self.assertFalse(worker.is_alive())
        self.assertFalse(ui.is_alive())
        self.assertEqual(len(errors), 1)


class TestOutputs(unittest.TestCase):
    def test_screenshot_name(self) -> None:
        info = RowInfo(3, 2)
        when = datetime(2026, 12, 12, 9, 5, 7)
        self.assertEqual(expand_screenshot_name("{行}_{日付}", info, when), "3_20261212")
        self.assertEqual(expand_screenshot_name("", info, when), "20261212_090507_行3")
        self.assertEqual(expand_screenshot_name("f{flow}-{time}", info, when), "f2-090507")

    def test_append_result_writes_header_once(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            info = RowInfo(1, 1, "A001")
            append_result(folder, "受付", "C:/x/data.xlsx", info, "番号", "123")
            append_result(folder, "受付", "C:/x/data.xlsx", info, "状態", "済")
            path = result_file_path(folder, "受付")
            with open(path, encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
        self.assertEqual(tuple(rows[0]), RESULT_HEADER)
        self.assertEqual(rows[1][2:], ["data.xlsx", "1", "A001", "番号", "123"])
        self.assertEqual(rows[2][5:], ["状態", "済"])

    def test_append_result_rejects_unrelated_existing_csv(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = result_file_path(folder, "受付")
            path.write_text("別のCSV,見出し\\r\\nkeep,me\\r\\n", encoding="utf-8")
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "見出しが想定と異なります"):
                append_result(folder, "受付", "data.csv", RowInfo(1, 1), "状態", "済")
            self.assertEqual(path.read_bytes(), before)

    def test_append_result_is_thread_safe_and_escapes_csv_fields(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        with tempfile.TemporaryDirectory() as folder:
            def append(index: int) -> None:
                append_result(
                    folder,
                    "受付",
                    "data.csv",
                    RowInfo(index + 1, 1, f"K,{index}"),
                    "備考",
                    f"line1\\nline2,{index}",
                )

            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(append, range(40)))
            path = result_file_path(folder, "受付")
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(tuple(rows[0]), RESULT_HEADER)
            self.assertEqual(len(rows), 41)
            self.assertEqual(rows[1][4], "K,0")
            self.assertEqual(rows[1][6], "line1\\nline2,0")

    def test_windows_reserved_screenshot_stems_are_safe(self) -> None:
        from src.services.run_outputs import safe_file_stem

        for name in ("CON", "nul", "COM1", "LPT9", "CON.txt"):
            with self.subTest(name=name):
                self.assertEqual(safe_file_stem(name), f"_{name}")

    def test_screenshot_never_overwrites_on_name_collision(self) -> None:
        class FakeImage:
            def save(self, handle, format: str) -> None:
                self.assert_png_format = format
                handle.write(b"png")

        with tempfile.TemporaryDirectory() as folder:
            image = FakeImage()
            with patch(
                "src.infra.image_match.win32_capture.grab_virtual_screen",
                return_value=(image, 1.0),
            ):
                first = win_actions.save_screenshot(Path(folder), "evidence")
                second = win_actions.save_screenshot(Path(folder), "evidence")
            self.assertEqual(first.name if first else None, "evidence.png")
            self.assertEqual(second.name if second else None, "evidence_2.png")
            self.assertEqual(first.read_bytes() if first else None, b"png")
            self.assertEqual(second.read_bytes() if second else None, b"png")

    def test_screenshot_failure_removes_partial_file(self) -> None:
        class BrokenImage:
            def save(self, handle, format: str) -> None:
                handle.write(b"partial")
                raise OSError("disk full")

        with tempfile.TemporaryDirectory() as folder:
            with (
                patch(
                    "src.infra.image_match.win32_capture.grab_virtual_screen",
                    return_value=(BrokenImage(), 1.0),
                ),
                patch("src.infra.win_actions.write_exception"),
            ):
                saved = win_actions.save_screenshot(Path(folder), "broken")
            self.assertIsNone(saved)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_confirm_callback_queued_before_stop_is_ignored(self) -> None:
        engine = quiet_engine([])
        queued: list[object] = []
        asked: list[str] = []
        engine.set_confirm_handler(queued.append, lambda message, cancelled: asked.append(message) or True)
        errors: list[BaseException] = []

        def wait_for_confirm() -> None:
            try:
                engine._ask_confirm("確認")
            except BaseException as exc:
                errors.append(exc)

        import threading

        worker = threading.Thread(target=wait_for_confirm)
        worker.start()
        # _ask_confirm が UI callback をキューへ渡したことを確認してから停止する。
        for _ in range(100):
            if queued:
                break
            threading.Event().wait(0.01)
        self.assertEqual(len(queued), 1)
        engine.stop()
        worker.join(timeout=1)
        self.assertFalse(worker.is_alive())
        queued[0]()  # type: ignore[operator]
        self.assertEqual(asked, [])
        self.assertEqual(len(errors), 1)

    def test_writeback_and_screenshot_from_engine(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            context = context_with([["K1"]])
            context.output_dir = folder
            context.scenario_name = "s"
            engine = quiet_engine([])
            saved: list[tuple[Path, str]] = []

            def fake_save(target: Path, stem: str) -> Path:
                saved.append((target, stem))
                return target / f"{stem}.png"

            with patch("src.services.input_engine.win_actions.save_screenshot", side_effect=fake_save):
                run_block(engine, '[WriteBack:状態,"済"],[Screenshot:"r{行}"]', context)
            with open(Path(folder) / "結果_s.csv", encoding="utf-8-sig") as handle:
                self.assertIn("K1,状態,済", handle.read())
            self.assertEqual(saved, [(Path(folder) / "screenshots", "r1")])

    def test_writeback_uses_clipboard_when_value_is_omitted(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            context = context_with([["K2"]])
            context.output_dir = folder
            context.scenario_name = "s"
            with patch("src.services.input_engine.win_clipboard.get_text", return_value="clipboard value"):
                run_block(quiet_engine([]), "[WriteBack:結果]", context)
            with (Path(folder) / "結果_s.csv").open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[1][5:], ["結果", "clipboard value"])

    def test_action_notation(self) -> None:
        for line in (
            "[Confirm]",
            '[Confirm:"確認"]',
            "[Screenshot]",
            '[Screenshot:"{行}_{日付}"]',
            "[WriteBack:受付番号]",
            '[WriteBack:状態,"済"]',
            '[WaitWindowGone:"保存中"]',
            '[WaitWindowGone:"保存中",5000]',
        ):
            with self.subTest(line=line):
                self.assertEqual(roundtrip(line), line)
        self.assertIsNotNone(nav_line_error('[Screenshot:"a/b"]'))
        self.assertIsNotNone(nav_line_error("[WriteBack:]"))

    def test_wait_window_gone_returns_only_after_title_disappears(self) -> None:
        engine = quiet_engine([])
        checks = iter((123, 0))
        seen: list[str] = []
        with (
            patch("src.services.input_engine.win_actions.find_window", side_effect=lambda title: seen.append(title) or next(checks)),
            patch("src.services.input_engine.win_actions.wait_until", side_effect=lambda condition, **kwargs: condition() or condition()),
            patch.object(engine, "_follow_foreground"),
        ):
            run_block(engine, '[WaitWindowGone:"保存中",5000]', context_with([["x"]]))
        self.assertEqual(seen, ["保存中", "保存中"])

    def test_wait_window_gone_timeout_is_reported(self) -> None:
        engine = quiet_engine([])
        with (
            patch("src.services.input_engine.win_actions.find_window", return_value=123),
            patch("src.services.input_engine.win_actions.wait_until", return_value=False),
        ):
            with self.assertRaisesRegex(ValueError, "閉じませんでした"):
                run_block(engine, '[WaitWindowGone:"保存中",100]', context_with([["x"]]))

    def test_output_folder_setting(self) -> None:
        self.assertEqual(normalize_options({"output_folder": " D:\\out "})["output_folder"], "D:\\out")
        self.assertEqual(normalize_options({"output_folder": 3})["output_folder"], "")
        self.assertEqual(normalize_options({})["output_folder"], "")

    def test_output_folder_setting_persists_through_repository(self) -> None:
        import json

        from src.infra.setting_store import SettingsRepository

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            output = str(Path(folder) / "evidence")
            repository = SettingsRepository(path)
            repository.save_settings(
                "",
                "Ctrl+Shift+I",
                100,
                [""],
                options={"output_folder": output},
            )
            self.assertEqual(repository.load_settings().output_folder, output)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["output_folder"], output)


if __name__ == "__main__":
    unittest.main()
