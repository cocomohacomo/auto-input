"""AppController の一部: データファイルの読込・解放、カレント行の移動、シート表示。

AppController（src/app_controller.py）が継承する。状態は AppController.__init__ が用意する
（self.state・self._engine など）。docs/CODE_REVIEW.md R-31。
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from src.controller.host import ControllerHost

from src.domain.models import DATA_VIEW_SHEET, DATA_VIEW_TABLE, ExcelData, SheetGrid
from src.domain.scope import flow_requires_cell_data, flow_requires_column_data
from src.infra import fs_safe
from src.infra.setting_schema import normalize_data_file_path
from src.infra.app_log import write_exception
from src.messages import (
    BACKGROUND_TASK_FAILED,
    DATA_CLEARED,
    DATA_FILE_NOT_FOUND,
    DATA_LOADED,
    DATA_LOAD_BLOCKED_RUNNING,
    DATA_LOADING,
    DATA_NO_SHEET,
    NO_HEADER,
)


# 行ごとの結果（A5）の表示名
ROW_RESULT_LABELS = {"complete": "完了", "ended": "終了", "error": "エラー", "stopped": "中断"}


class DataSessionMixin(ControllerHost):
    """データファイルの読込・解放、カレント行の移動、シート表示。"""

    def _data_header_name(self, data_id: int) -> str | None:
        """列 ID に対応するヘッダー名を返す。"""
        excel = self.state.excel
        if excel is None or data_id < 1 or data_id > excel.column_count:
            return None
        name = excel.headers[data_id - 1].strip()
        return name or None

    def run_busy_task(
        self,
        message: str,
        work: Callable[[], Any],
        done: Callable[[Any, BaseException | None], None],
        *,
        name: str = "busy-task",
    ) -> None:
        """時間のかかる処理（ファイルの読み込みなど）を裏スレッドで行う。

        その間は state.busy_message に message を出し（画面は進み具合の窓を出す）、編集と開始を止める。
        done(結果, 例外) は画面スレッドで呼ぶ。画面が無いとき（テストなど）はその場で順に行う。
        """
        if self._main_thread_runner is None:
            try:
                result = work()
            except Exception as exc:  # noqa: BLE001 - 結果として done へ渡す
                write_exception("error", f"{name}.failed", exc, with_traceback=True)
                done(None, exc)
                return
            done(result, None)
            return
        self._busy_token += 1
        token = self._busy_token
        self.state.busy_message = message
        self.notify_change()

        def finish(result: Any, error: BaseException | None) -> None:
            # 後から始めた処理があれば、表示はそちらが消す。
            if token == self._busy_token:
                self.state.busy_message = ""
            try:
                done(result, error)
            finally:
                self.notify_change()

        def runner() -> None:
            result: Any = None
            error: BaseException | None = None
            try:
                result = work()
            except Exception as exc:  # noqa: BLE001 - 画面スレッドの done へ渡す
                write_exception("error", f"{name}.failed", exc, with_traceback=True)
                error = exc
            self._schedule_main(lambda: finish(result, error), important=True)

        threading.Thread(target=runner, name=name, daemon=True).start()

    def _restore_data_file(self, on_done: Callable[[str | None], None] | None = None) -> bool:
        """前回のデータファイルを読み直す。読込を試したら True。

        画面があるときは裏で読み、終わったら on_done(エラー文言 / None) を呼ぶ。
        """
        path = self.state.excel_path.strip()
        if not path:
            return False

        def finished(err: str | None) -> None:
            if err:
                self.state.status_message = err
                self.notify_change()
            if on_done is not None:
                on_done(err)

        self.load_data_async(path, finished)
        return True

    def read_data_file(self, path: str) -> tuple[ExcelData | None, str | None]:
        """データファイルを読み、(データ, None) か (None, エラー文言) を返す。

        画面の状態には触らないので、裏スレッドから呼べる。
        """
        try:
            excel = read_data(path)
        except FileNotFoundError:
            return None, DATA_FILE_NOT_FOUND
        except ValueError as exc:
            return None, str(exc)
        except OSError as exc:
            reason = fs_safe.access_error_reason(exc)
            if reason:
                return None, f"ファイルを読み込めません。{reason}。（{Path(path).name}）"
            return None, f"ファイルの読み込みに失敗しました: {exc}"
        if not excel.headers:
            workbook = excel.workbook
            if workbook is None:
                return None, NO_HEADER
            if not workbook.sheet_names:
                workbook.close()
                return None, DATA_NO_SHEET
        return excel, None

    def load_data(self, path: str) -> str | None:
        """データファイルを読込む（読み終わるまで待つ）。エラー時はメッセージ、成功時 None。"""
        if self.state.is_inputting:
            return DATA_LOAD_BLOCKED_RUNNING
        excel, error = self.read_data_file(path)
        if error is not None or excel is None:
            return error or NO_HEADER
        self._apply_loaded_data(path, excel)
        return None

    def load_data_async(self, path: str, on_done: Callable[[str | None], None] | None = None) -> None:
        """データファイルを裏で読み、読み終えたら画面へ反映する（画面スレッドで on_done(エラー / None)）。

        大きな Excel や共有フォルダのファイルは数秒かかるので、その間も画面を止めない。
        読み込み中にもう一度読み込みを始めたら、先の結果は捨てる。先の読み込みを待っていた
        on_done には、後の読み込みの結果を知らせる（起動時の読み直しの最中にシナリオを開いたときなど）。
        """
        if self.state.is_inputting:
            if on_done is not None:
                on_done(DATA_LOAD_BLOCKED_RUNNING)
            return
        self._data_load_token += 1
        token = self._data_load_token
        if on_done is not None:
            self._data_load_waiters.append(on_done)

        def done(result: tuple[ExcelData | None, str | None] | None, exc: BaseException | None) -> None:
            excel, error = result if result is not None else (None, None)
            if exc is not None:
                error = BACKGROUND_TASK_FAILED.format(name=type(exc).__name__)
            stale = token != self._data_load_token or self._closing
            if excel is not None and (stale or self.state.is_inputting):
                if excel.workbook is not None:
                    excel.workbook.close()
                excel = None
                if not stale:
                    error = DATA_LOAD_BLOCKED_RUNNING
            if stale:
                return
            if excel is not None:
                self._apply_loaded_data(path, excel)
            elif error is None:
                error = NO_HEADER
            waiters, self._data_load_waiters = self._data_load_waiters, []
            for waiter in waiters:
                waiter(error)

        self.run_busy_task(
            f"{DATA_LOADING}: {Path(path).name}",
            lambda: self.read_data_file(path),
            done,
            name="data-load",
        )

    def _apply_loaded_data(self, path: str, excel: ExcelData) -> None:
        """読み終えたデータを画面の状態へ反映する（画面スレッド）。"""
        self._release_excel()
        resolved = normalize_data_file_path(path)
        self.state.excel = excel
        self.state.row_results = {}
        self.state.excel_path = resolved or str(Path(path))
        self.state.data_folder = str(Path(self.state.excel_path).parent)
        self.state.current_row_index = 0
        self._sheet_grid_cache.clear()
        names = self.data_sheet_names()
        self.state.current_sheet_name = names[0] if names else ""
        self._apply_field_migration()
        self._recalc_scope()
        self._sync_nav_suggestions()
        self.state.status_message = DATA_LOADED
        self._autosave()
        self.notify_change()

    def clear_data(self) -> None:
        """読込データをクリアする。データフォルダ設定は維持する。"""
        if self.state.is_inputting:
            return
        self._release_excel()
        self.state.excel = None
        self.state.excel_path = ""
        self.state.current_row_index = 0
        self.state.current_sheet_name = ""
        self._sheet_grid_cache.clear()
        self.state.flow_evaluated_values = [""] * len(self.state.commands)
        self._sync_nav_suggestions()
        self.state.status_message = DATA_CLEARED
        self._autosave()
        self.notify_change()

    def _release_excel(self) -> None:
        """読込済みブックの遅延ハンドルを閉じる。"""
        excel = self.state.excel
        if excel is not None and excel.workbook is not None:
            excel.workbook.close()

    def has_excel_rows(self) -> bool:
        """データ行（ヘッダー以外）があるか。"""
        return bool(self.state.excel and self.state.excel.rows)

    def data_row_label_text(self) -> str:
        """データパネルの行表示文言。"""
        excel = self.state.excel
        if excel is None:
            return "行: -"
        if not excel.rows:
            commands = self._active_commands()
            if (
                flow_requires_cell_data(commands)
                and not flow_requires_column_data(commands)
            ):
                return "セル参照"
            return "行: -"
        text = f"行 {self.state.current_row_index + 1} / {len(excel.rows)}"
        result = self.state.row_results.get(self.state.current_row_index)
        if result is not None:
            text = f"{text}（前回: {ROW_RESULT_LABELS.get(result[0], result[0])}）"
        return text

    def prev_row(self) -> None:
        if self.state.is_inputting:
            return
        if self.state.current_row_index > 0:
            self.state.current_row_index -= 1
            self.notify_change()

    def next_row(self) -> None:
        if self.state.is_inputting:
            return
        if (
            self.state.excel
            and self.state.current_row_index < len(self.state.excel.rows) - 1
        ):
            self.state.current_row_index += 1
            self.notify_change()

    def first_row(self) -> None:
        if self.state.is_inputting:
            return
        if (
            self.state.excel
            and self.state.excel.rows
            and self.state.current_row_index > 0
        ):
            self.state.current_row_index = 0
            self.notify_change()

    def last_row(self) -> None:
        if self.state.is_inputting:
            return
        if self.state.excel and self.state.excel.rows:
            last_index = len(self.state.excel.rows) - 1
            if self.state.current_row_index < last_index:
                self.state.current_row_index = last_index
                self.notify_change()

    def table_column_preview(self) -> list[tuple[int, str, str]]:
        """テーブル表示用（列 ID / 項目名 / カレント行の値）。"""
        if self.state.excel is None:
            return []
        headers = self.state.excel.headers
        row = (
            self.state.excel.rows[self.state.current_row_index]
            if self.state.excel.rows
            else []
        )
        preview: list[tuple[int, str, str]] = []
        for idx, header in enumerate(headers):
            value = row[idx] if idx < len(row) else ""
            preview.append((idx + 1, header, value))
        return preview

    def data_column_count(self) -> int:
        """読込済みデータの列数。"""
        if self.state.excel is None:
            return 0
        return self.state.excel.column_count

    def data_sheet_names(self) -> list[str]:
        """シート表示用のシート名一覧。"""
        excel = self.state.excel
        if excel is None:
            return []
        if excel.workbook is not None:
            return list(excel.workbook.sheet_names)
        if excel.headers or excel.rows:
            return [self._csv_sheet_name()]
        return []

    def _csv_sheet_name(self) -> str:
        path = self.state.excel_path
        if path:
            return Path(path).stem or "CSV"
        return "CSV"

    def set_data_view_mode(self, mode: str) -> None:
        """右ペインの表示モードを切り替える。"""
        if self.state.is_inputting:
            return
        normalized = (
            DATA_VIEW_SHEET if mode == DATA_VIEW_SHEET else DATA_VIEW_TABLE
        )
        if self.state.data_view_mode == normalized:
            return
        self.state.data_view_mode = normalized
        self._autosave()
        self.notify_change()

    def set_current_sheet(self, name: str) -> None:
        """シートビューの表示シートを切り替える。"""
        if self.state.is_inputting:
            return
        names = self.data_sheet_names()
        if name not in names:
            return
        if self.state.current_sheet_name == name:
            return
        self.state.current_sheet_name = name
        # A SheetGrid can hold up to 2,000 x 100 Python strings. Keep only the
        # visible sheet so browsing many sheets cannot grow memory monotonically.
        self._sheet_grid_cache.clear()
        self.notify_change()

    def current_sheet_grid(self) -> SheetGrid | None:
        """現在のシート表示データを返す。"""
        excel = self.state.excel
        if excel is None:
            return None
        names = self.data_sheet_names()
        if not names:
            return None
        if excel.workbook is not None:
            excel.workbook.validate_source()
        sheet = self.state.current_sheet_name
        if sheet not in names:
            sheet = names[0]
            self.state.current_sheet_name = sheet
        cached = self._sheet_grid_cache.get(sheet)
        if cached is not None:
            return cached
        # Defensive bound for callers that change current_sheet_name without
        # going through set_current_sheet().
        self._sheet_grid_cache.clear()
        if excel.workbook is not None:
            grid = excel.workbook.load_grid(sheet)
        else:
            grid = sheet_grid_from_table(
                excel.headers,
                excel.rows,
                name=sheet,
            )
        if grid is not None:
            self._sheet_grid_cache[sheet] = grid
        return grid


# data_reader は openpyxl（と numpy）を読み込むので、データを開くときまで読み込まない（起動を速くする）。
# テストが差し替えられるよう、名前はこのモジュールに置く。
def read_data(path: str | Path) -> ExcelData:
    """データファイルを読む（src.services.data_reader.read_data）。"""
    from src.services.data_reader import read_data as _read_data

    return _read_data(path)


def sheet_grid_from_table(headers: list[str], rows: Sequence[list[str]], *, name: str = "CSV") -> SheetGrid:
    """表データからシート表示を作る（src.services.data_reader.sheet_grid_from_table）。"""
    from src.services.data_reader import sheet_grid_from_table as _sheet_grid_from_table

    return _sheet_grid_from_table(headers, rows, name=name)
