"""Excel（xlsx / xls）/ CSV 読込。"""

from __future__ import annotations

import csv
import re
import threading
import zipfile
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.utils import range_boundaries
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.utils.datetime import (
    CALENDAR_MAC_1904,
    CALENDAR_WINDOWS_1900,
)
from openpyxl.worksheet.worksheet import Worksheet

from src.domain.cell_value import CellRaw, format_cell_value
from src.domain.csv_row_store import (
    MAX_CSV_COLUMNS,
    MAX_CSV_FILE_BYTES,
    CsvRowStore,
    _bounded_csv_field_size,
)
from src.domain.models import (
    SHEET_VIEW_MAX_COLS,
    SHEET_VIEW_MAX_ROWS,
    CellWorkbook,
    ExcelData,
    SheetGrid,
)
from src.infra.cooperative import gc_paused, yield_to_other_threads
from src.messages import XLS_XLRD_REQUIRED, XLSX_CHANGED_AFTER_LOAD

try:
    import xlrd
except ImportError:  # pragma: no cover - 実行環境依存
    xlrd = None


def _format_cell(value: object, number_format: str = "") -> str:
    """セル値を表示に近い文字列に変換する。"""
    return format_cell_value(value, number_format, "display")


def _normalize_rows(
    headers: list[str],
    rows: list[list[str]],
    workbook: CellWorkbook | None = None,
    raw_rows: list[list[CellRaw]] | None = None,
) -> ExcelData:
    col_count = len(headers)
    data_rows: list[list[str]] = []
    data_raw: list[list[CellRaw]] = []
    for index, row in enumerate(rows):
        values = [str(v).strip() for v in row[:col_count]]
        if len(values) < col_count:
            values.extend([""] * (col_count - len(values)))
        if all(not v for v in values):
            continue
        data_rows.append(values)
        if raw_rows is not None and index < len(raw_rows):
            raw = list(raw_rows[index][:col_count])
            if len(raw) < col_count:
                raw.extend([CellRaw("")] * (col_count - len(raw)))
            data_raw.append(raw)
        else:
            data_raw.append([CellRaw(value) for value in values])
    return ExcelData(
        headers=headers,
        rows=data_rows,
        workbook=workbook,
        raw_rows=data_raw,
    )


class _MergeOriginIndex:
    """矩形結合範囲を保持し、ブロック上限で候補行だけを後方検索する。"""

    _BLOCK_SIZE = 16

    def __init__(
        self,
        ranges: list[tuple[int, int, int, int, tuple[int, int]]],
    ) -> None:
        # (min_row, min_col, max_row, max_col, origin)。セル数ではなく
        # 結合範囲数に比例するメモリだけを使用する。
        self._ranges = sorted(ranges, key=lambda item: (item[0], item[1]))
        self._min_rows = [item[0] for item in self._ranges]
        # 累積prefix maxは、先頭の巨大な縦結合があると後続全範囲の
        # max_rowを押し上げ、無関係な範囲までO(M)走査する。
        # 固定長ブロックごとのmax_rowなら、終了済みブロックを飛ばせる。
        self._block_max_rows: list[int] = []
        for start in range(0, len(self._ranges), self._BLOCK_SIZE):
            self._block_max_rows.append(
                max(item[2] for item in self._ranges[start:start + self._BLOCK_SIZE]),
            )

    def __len__(self) -> int:
        return len(self._ranges)

    def get(
        self,
        coordinate: tuple[int, int],
        default: tuple[int, int] | None = None,
    ) -> tuple[int, int] | None:
        row, column = coordinate
        index = bisect_right(self._min_rows, row) - 1
        while index >= 0:
            block = index // self._BLOCK_SIZE
            block_start = block * self._BLOCK_SIZE
            if self._block_max_rows[block] < row:
                index = block_start - 1
                continue
            while index >= block_start:
                min_row, min_col, max_row, max_col, origin = self._ranges[index]
                if min_row <= row <= max_row and min_col <= column <= max_col:
                    return origin
                index -= 1
        return default


def _merge_origin_map(sheet: Worksheet) -> _MergeOriginIndex:
    ranges = [
        (
            merged.min_row,
            merged.min_col,
            merged.max_row,
            merged.max_col,
            (merged.min_row, merged.min_col),
        )
        for merged in sheet.merged_cells.ranges
    ]
    return _MergeOriginIndex(ranges)


def _cell_raw_value(
    sheet: Worksheet,
    row: int,
    column: int,
    merge_map: Mapping[tuple[int, int], tuple[int, int]] | _MergeOriginIndex,
) -> CellRaw:
    origin = merge_map.get((row, column)) or (row, column)
    cell = sheet.cell(origin[0], origin[1])
    return CellRaw(cell.value, str(cell.number_format or ""))


def _cell_display_value(
    sheet: Worksheet,
    row: int,
    column: int,
    merge_map: Mapping[tuple[int, int], tuple[int, int]] | _MergeOriginIndex,
) -> str:
    raw = _cell_raw_value(sheet, row, column, merge_map)
    return format_cell_value(raw.value, raw.number_format, "display")


def build_worksheet_grid(
    sheet: Worksheet,
    merge_map: Mapping[tuple[int, int], tuple[int, int]] | _MergeOriginIndex | None = None,
    *,
    max_rows: int = SHEET_VIEW_MAX_ROWS,
    max_cols: int = SHEET_VIEW_MAX_COLS,
) -> SheetGrid:
    """使用範囲を行番号・列番号付き表示用グリッドにする。"""
    mapping = merge_map if merge_map is not None else _merge_origin_map(sheet)
    try:
        _min_c, _min_r, last_col, last_row = range_boundaries(
            sheet.calculate_dimension(),
        )
    except ValueError:
        last_col, last_row = 1, 1
    last_row = max(1, int(last_row or 1))
    last_col = max(1, int(last_col or 1))
    show_rows = min(last_row, max_rows)
    show_cols = min(last_col, max_cols)
    values: list[list[str]] = []
    for row in range(1, show_rows + 1):
        line: list[str] = []
        for column in range(1, show_cols + 1):
            line.append(_cell_display_value(sheet, row, column, mapping))
        values.append(line)
    return SheetGrid(
        name=str(sheet.title),
        values=values,
        row_count=show_rows,
        column_count=show_cols,
        truncated=last_row > max_rows or last_col > max_cols,
    )


def table_as_cell_grid(
    headers: list[str],
    rows: Sequence[list[str]],
    raw_rows: list[list[CellRaw]] | None = None,
) -> list[list[CellRaw]]:
    """ヘッダー＋データ行を A1=ヘッダー先頭のセル格子にする。"""
    width = len(headers)
    if width < 1:
        return [[CellRaw("")]]
    grid: list[list[CellRaw]] = [[CellRaw(cell) for cell in headers]]
    for index, row in enumerate(rows):
        if raw_rows is not None and index < len(raw_rows):
            raw = list(raw_rows[index][:width])
            if len(raw) < width:
                raw.extend([CellRaw("")] * (width - len(raw)))
            grid.append(raw)
            continue
        values = [str(cell) for cell in row[:width]]
        if len(values) < width:
            values.extend([""] * (width - len(values)))
        grid.append([CellRaw(value) for value in values])
    return grid


def sheet_grid_from_cell_grid(
    name: str,
    grid: list[list[CellRaw]],
    *,
    max_rows: int = SHEET_VIEW_MAX_ROWS,
    max_cols: int = SHEET_VIEW_MAX_COLS,
) -> SheetGrid:
    """セル格子をシート表示用グリッドにする。"""
    full_rows = max(len(grid), 1)
    full_cols = max((len(row) for row in grid), default=1)
    show_rows = min(full_rows, max_rows)
    show_cols = min(full_cols, max_cols) if full_cols else 1
    values: list[list[str]] = []
    for row_index in range(show_rows):
        source = grid[row_index] if row_index < len(grid) else []
        line: list[str] = []
        for column in range(show_cols):
            raw = source[column] if column < len(source) else CellRaw("")
            line.append(
                format_cell_value(raw.value, raw.number_format, "display"),
            )
        values.append(line)
    if not values:
        values = [[""]]
        show_cols = 1
    return SheetGrid(
        name=name,
        values=values,
        row_count=len(values),
        column_count=show_cols,
        truncated=full_rows > max_rows or full_cols > max_cols,
    )


def sheet_grid_from_table(
    headers: list[str],
    rows: Sequence[list[str]],
    *,
    name: str = "CSV",
    max_rows: int = SHEET_VIEW_MAX_ROWS,
    max_cols: int = SHEET_VIEW_MAX_COLS,
) -> SheetGrid:
    """表形式（ヘッダー＋データ行）をシート表示用にする。"""
    return sheet_grid_from_cell_grid(
        name,
        table_as_cell_grid(headers, rows),
        max_rows=max_rows,
        max_cols=max_cols,
    )


def cell_workbook_from_grids(
    sheets: dict[str, list[list[CellRaw]]],
    *,
    epoch: datetime | None = None,
) -> CellWorkbook:
    """メモリ上の格子から CellWorkbook を作る。A1 は 1 行 1 列。"""
    sheet_names: list[str] = []
    sheet_name_map: dict[str, str] = {}
    grids: dict[str, list[list[CellRaw]]] = {}
    for title, grid in sheets.items():
        name = str(title)
        key = name.casefold()
        sheet_names.append(name)
        sheet_name_map[key] = name
        grids[key] = grid

    def read_cell(sheet_key: str, coord: str) -> CellRaw:
        grid = grids.get(sheet_key)
        if grid is None:
            return CellRaw("")
        try:
            row, column = coordinate_to_tuple(coord)
        except ValueError:
            return CellRaw("")
        row_index = row - 1
        col_index = column - 1
        if row_index < 0 or row_index >= len(grid):
            return CellRaw("")
        line = grid[row_index]
        if col_index < 0 or col_index >= len(line):
            return CellRaw("")
        return line[col_index]

    def read_grid(sheet_name: str) -> SheetGrid | None:
        key = sheet_name.casefold()
        title = sheet_name_map.get(key)
        if title is None:
            return None
        return sheet_grid_from_cell_grid(title, grids.get(key, []))

    return CellWorkbook(
        sheet_names=sheet_names,
        sheet_name_map=sheet_name_map,
        cells={},
        epoch=epoch,
        _read_cell=read_cell,
        _read_grid=read_grid,
    )


def extract_cell_workbook(workbook: Workbook) -> CellWorkbook:
    """openpyxl ブックからシート名を抽出し、セルは遅延解決する。"""
    sheet_names: list[str] = []
    sheet_name_map: dict[str, str] = {}
    merge_maps: dict[str, _MergeOriginIndex] = {}
    for sheet in workbook.worksheets:
        title = str(sheet.title)
        key = title.casefold()
        sheet_names.append(title)
        sheet_name_map[key] = title
        merge_maps[key] = _merge_origin_map(sheet)

    def read_cell(sheet_key: str, coord: str) -> CellRaw:
        title = sheet_name_map.get(sheet_key)
        if title is None:
            return CellRaw("")
        try:
            row, column = coordinate_to_tuple(coord)
        except ValueError:
            return CellRaw("")
        sheet = workbook[title]
        return _cell_raw_value(
            sheet,
            row,
            column,
            merge_maps.get(sheet_key, {}),
        )

    def read_grid(sheet_name: str) -> SheetGrid | None:
        key = sheet_name.casefold()
        title = sheet_name_map.get(key)
        if title is None:
            return None
        return build_worksheet_grid(
            workbook[title],
            merge_maps.get(key, {}),
        )

    def close_source() -> None:
        workbook.close()

    return CellWorkbook(
        sheet_names=sheet_names,
        sheet_name_map=sheet_name_map,
        cells={},
        epoch=getattr(workbook, "epoch", None),
        _read_cell=read_cell,
        _read_grid=read_grid,
        _close_source=close_source,
    )


def _detect_csv_dialect(sample: str) -> type[csv.Dialect]:
    """カンマ／タブ／セミコロン／パイプを推定する。"""
    delimiters = ",\t;|"
    try:
        return csv.Sniffer().sniff(sample, delimiters=delimiters)
    except csv.Error:
        # Sniffer は列数が不揃いな TSV や空セルを含む短いサンプルで
        # 判定に失敗することがある。先頭の非空行を使って補完する。
        first_line = next((line for line in sample.splitlines() if line.strip()), "")
        counts = {delimiter: first_line.count(delimiter) for delimiter in delimiters}
        delimiter = max(counts, key=lambda item: counts[item])
        if counts[delimiter] > 0:
            return type(
                "DetectedDialect",
                (csv.excel,),
                {"delimiter": delimiter},
            )
        return csv.excel


def read_csv(path: str | Path) -> ExcelData:
    """CSV/TSVを疎インデックス付きファイルバック行列として開く。"""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"CSVファイルが見つかりません: {file_path}")
    if file_path.stat().st_size > MAX_CSV_FILE_BYTES:
        raise ValueError(f"CSVファイルが大き過ぎます（最大 {MAX_CSV_FILE_BYTES // (1024 * 1024)} MiB）")

    last_decode_error: UnicodeDecodeError | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp932"):
        try:
            with file_path.open(
                "r",
                encoding=encoding,
                errors="strict",
                newline="",
            ) as stream:
                sample = stream.read(8192)
                dialect = _detect_csv_dialect(sample)
                stream.seek(0)
                with _bounded_csv_field_size():
                    header_row = next(csv.reader(stream, dialect), None)
                if header_row is None:
                    return ExcelData(headers=[], rows=[])

            headers = [cell.strip() for cell in header_row]
            if not headers:
                return ExcelData(headers=[], rows=[])
            if len(headers) > MAX_CSV_COLUMNS:
                raise ValueError(f"CSVの列数が上限を超えています（最大 {MAX_CSV_COLUMNS:,} 列）")
            rows = CsvRowStore(
                file_path,
                encoding=encoding,
                dialect=dialect,
                column_count=len(headers),
                expected_headers=headers,
            )
            data = ExcelData(headers=headers, rows=rows)
            try:
                _attach_table_workbook(data, file_path.stem or "CSV")
                if data.workbook is not None:
                    data.workbook._close_source = rows.close
                    data.workbook._validate_source = rows.validate
                return data
            except Exception:
                rows.close()
                raise
        except UnicodeDecodeError as exc:
            last_decode_error = exc
            continue

    if last_decode_error is not None:
        raise ValueError(f"CSVの文字コードを判別できません: {file_path}") from last_decode_error
    raise ValueError(f"CSVの文字コードを判別できません: {file_path}")


MAX_XLSX_FILE_BYTES = 128 * 1024 * 1024
MAX_XLSX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_XLSX_ZIP_ENTRIES = 10_000
MAX_XLSX_SHEETS = 128
MAX_XLSX_MEMBER_BYTES = 128 * 1024 * 1024
MAX_XLSX_COMPRESSION_RATIO = 200
MAX_XLSX_CELLS = 10_000_000
MAX_XLSX_ROWS = 1_048_576
MAX_XLSX_COLUMNS = 16_384
MAX_XLS_SHEETS = 128
MAX_XLS_CELLS = 10_000_000


_XLSX_CELL_TAG = re.compile(rb"<(?:[A-Za-z_][\w.-]*:)?c[\s>/]")
_XLSX_DIMENSION_TAG = re.compile(
    rb"<(?:[A-Za-z_][\w.-]*:)?dimension\b[^>]*?\bref\s*=\s*[\"']([^\"']*)[\"']",
)
_XLSX_SCAN_CHUNK = 1024 * 1024
# 1 つのタグが読み取り単位の境目をまたいでも数え落とさないよう、前の単位の末尾を残す長さ。
_XLSX_SCAN_OVERLAP = 256


def _validate_xlsx_complexity(path: Path) -> None:
    """展開前に XLSX ZIP のサイズ・要素数・シート複雑度を制限する。

    セル数は XML を解析せず、展開したバイト列からセルの開始タグ（<c …>）を数えて調べる
    （以前は XML を 1 回まるごと解析していて、大きなファイルでは読み込み時間の 1〜2 割を占めた）。
    """
    if path.stat().st_size > MAX_XLSX_FILE_BYTES:
        raise ValueError("XLSXファイルが大き過ぎます（最大 128 MiB）")
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_XLSX_ZIP_ENTRIES:
                raise ValueError("XLSXのZIP要素数が上限を超えています")
            total = 0
            for entry in entries:
                if entry.file_size > MAX_XLSX_MEMBER_BYTES:
                    raise ValueError("XLSX内の単一データが大き過ぎます")
                total += entry.file_size
                if total > MAX_XLSX_UNCOMPRESSED_BYTES:
                    raise ValueError("XLSXの展開後サイズが上限を超えています")
                if entry.file_size and entry.compress_size == 0:
                    raise ValueError("XLSXの圧縮情報が不正です")
                if entry.compress_size and entry.file_size / entry.compress_size > MAX_XLSX_COMPRESSION_RATIO:
                    raise ValueError("XLSXの圧縮率が安全上限を超えています")
            sheets = [
                item for item in entries
                if item.filename.startswith("xl/worksheets/sheet")
                and item.filename.endswith(".xml")
            ]
            if len(sheets) > MAX_XLSX_SHEETS:
                raise ValueError(f"XLSXのシート数が上限を超えています（最大 {MAX_XLSX_SHEETS}）")
            total_cells = 0
            for sheet_info in sheets:
                with archive.open(sheet_info) as stream:
                    total_cells = _scan_xlsx_sheet(stream, total_cells)
    except zipfile.BadZipFile as exc:
        raise ValueError("XLSXファイルのZIP構造が壊れています") from exc


def _check_xlsx_dimension(reference: bytes) -> None:
    try:
        _min_col, _min_row, max_col, max_row = range_boundaries(reference.decode("ascii", "replace"))
    except (TypeError, ValueError):
        return
    if max_row and max_row > MAX_XLSX_ROWS:
        raise ValueError(f"XLSXの行数が上限を超えています（最大 {MAX_XLSX_ROWS:,} 行）")
    if max_col and max_col > MAX_XLSX_COLUMNS:
        raise ValueError(f"XLSXの列数が上限を超えています（最大 {MAX_XLSX_COLUMNS:,} 列）")


def _scan_xlsx_sheet(stream: Any, counted_before: int) -> int:
    """1 シートの XML を読み流し、範囲（dimension）を確かめてセル数を足した合計を返す。

    読み取り単位の末尾 _XLSX_SCAN_OVERLAP バイトで始まるタグは、その回は数えずに次の単位の
    先頭へ持ち越す（タグが境目で切れても数え落とさず、二重にも数えない）。
    """
    total = counted_before
    carry = b""
    dimension_checked = False
    while True:
        chunk = stream.read(_XLSX_SCAN_CHUNK)
        data = carry + chunk
        last = not chunk
        limit = len(data) if last else max(0, len(data) - _XLSX_SCAN_OVERLAP)
        if not dimension_checked:
            match = _XLSX_DIMENSION_TAG.search(data)
            if match:
                _check_xlsx_dimension(match.group(1))
                dimension_checked = True
            elif b"sheetData" in data:
                # 範囲の要素はセル（sheetData）より前にしか置けない。
                dimension_checked = True
        for match in _XLSX_CELL_TAG.finditer(data, 0, len(data)):
            if match.start() >= limit:
                break
            total += 1
        if total > MAX_XLSX_CELLS:
            raise ValueError(f"XLSXのセル数が上限を超えています（最大 {MAX_XLSX_CELLS:,} セル）")
        if last:
            return total
        carry = data[limit:]


def _file_identity(path: Path) -> tuple[int, int]:
    """読み込み後に変わったかを見るための (大きさ, 更新時刻)。"""
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def _read_xlsx_table(sheet: Any) -> tuple[list[str], list[list[str]], list[list[CellRaw]]]:
    """読み取り専用モードのシートから、見出し・表示用の行・生値の行を 1 回で作る。

    ファイル内の範囲情報（dimension）は作るソフトによって不正確なことがあるので使わず、
    実際のセルから列数を決める（通常モードの max_column と同じ）。行の前後の空白は除き、
    すべて空の行は飛ばす。
    """
    sheet.reset_dimensions()
    rows_iter = sheet.iter_rows()
    header_cells = next(rows_iter, None)
    if header_cells is None:
        return [], [], []
    headers = [_format_cell(cell.value, cell.number_format) for cell in header_cells]
    width = len(headers)
    display_rows: list[list[str]] = []
    raw_rows: list[list[CellRaw]] = []
    for row in rows_iter:
        # 裏スレッドで読むとき、XML の解析の間も画面が動けるよう 1 行ごとに順番を譲る。
        yield_to_other_threads()
        if not row:
            continue
        # 書式だけのセル（値は空）も、通常モードと同じく列数に数える。
        width = max(width, len(row))
        values = [_format_cell(cell.value, cell.number_format).strip() for cell in row]
        if not any(values):
            continue
        display_rows.append(values)
        raw_rows.append([_cell_raw(cell.value, cell.number_format) for cell in row])
    if len(headers) < width:
        headers.extend([""] * (width - len(headers)))
    for values, raw in zip(display_rows, raw_rows):
        if len(values) < width:
            missing = width - len(values)
            values.extend([""] * missing)
            # 通常モードでは、表の範囲内の空のセルは書式 "General" の空セルとして読める。
            raw.extend([_GENERAL_EMPTY_RAW] * missing)
    return headers, display_rows, raw_rows


_GENERAL_EMPTY_RAW = CellRaw(None, "General")


def _cell_raw(value: object, number_format: object) -> CellRaw:
    """生値。空のセル（大半を占める）は同じオブジェクトを使い回してメモリを抑える。

    読み取り専用モードは、ファイルに無い空のセルの書式を "" で返す。通常モードと同じ
    "General" にそろえる（書式の無いセルの既定）。
    """
    text_format = str(number_format or "") or "General"
    if value is None and text_format == "General":
        return _GENERAL_EMPTY_RAW
    return CellRaw(value, text_format)


def _lazy_xlsx_cell_workbook(
    path: Path,
    sheet_names: list[str],
    epoch: datetime | None,
    identity: tuple[int, int],
) -> CellWorkbook:
    """[Data] のセル参照・シート表示用のブック。全体は使うときに初めて読み込む。

    表（[Table]）だけを使うシナリオでは全体を読まないので、読み込みが速く、メモリも少ない。
    読み込んだ後にファイルが変わっていたら、表と食い違わないよう読まずにエラーにする。
    """
    sheet_name_map = {name.casefold(): name for name in sheet_names}
    state: dict[str, Any] = {"book": None, "merges": {}}
    lock = threading.Lock()

    def ensure_unchanged() -> None:
        try:
            current = _file_identity(path)
        except OSError as exc:
            raise RuntimeError(XLSX_CHANGED_AFTER_LOAD) from exc
        if current != identity:
            raise RuntimeError(XLSX_CHANGED_AFTER_LOAD)

    def full_book() -> tuple[Any, dict[str, _MergeOriginIndex]]:
        with lock:
            if state["book"] is None:
                ensure_unchanged()
                from openpyxl import load_workbook

                book = load_workbook(path, read_only=False, data_only=True)
                state["merges"] = {
                    str(sheet.title).casefold(): _merge_origin_map(sheet)
                    for sheet in book.worksheets
                }
                state["book"] = book
            return state["book"], state["merges"]

    def read_cell(sheet_key: str, coord: str) -> CellRaw:
        title = sheet_name_map.get(sheet_key)
        if title is None:
            return CellRaw("")
        try:
            row, column = coordinate_to_tuple(coord)
        except ValueError:
            return CellRaw("")
        book, merges = full_book()
        return _cell_raw_value(book[title], row, column, merges.get(sheet_key, {}))

    def read_grid(sheet_name: str) -> SheetGrid | None:
        key = sheet_name.casefold()
        title = sheet_name_map.get(key)
        if title is None:
            return None
        book, merges = full_book()
        return build_worksheet_grid(book[title], merges.get(key, {}))

    def validate() -> None:
        # 全体を読み込んだ後はメモリ上の内容を使うので、ファイルの変更は関係ない。
        if state["book"] is None:
            ensure_unchanged()

    def close_source() -> None:
        with lock:
            book = state["book"]
            state["book"] = None
            state["merges"] = {}
        if book is not None:
            book.close()

    return CellWorkbook(
        sheet_names=list(sheet_names),
        sheet_name_map=sheet_name_map,
        cells={},
        epoch=epoch,
        _read_cell=read_cell,
        _read_grid=read_grid,
        _close_source=close_source,
        _validate_source=validate,
    )


def read_excel(path: str | Path) -> ExcelData:
    """xlsx を読込む。

    表（アクティブなシート）は読み取り専用モードで 1 回読み流す（全セルのオブジェクトを
    メモリに持たない）。[Data] のセル参照・シート表示に要るブック全体は、使うときに読む。
    """
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Excelファイルが見つかりません: {file_path}")
    _validate_xlsx_complexity(file_path)
    identity = _file_identity(file_path)

    from openpyxl import load_workbook

    wb = load_workbook(file_path, read_only=True, data_only=True)
    try:
        sheet_names = [str(name) for name in wb.sheetnames]
        epoch = getattr(wb, "epoch", None)
        sheet = wb.active
        if sheet is None:
            raise ValueError("アクティブなシートがありません")
        headers, display_rows, raw_rows = _read_xlsx_table(sheet)
    finally:
        wb.close()
    if _file_identity(file_path) != identity:
        raise RuntimeError(XLSX_CHANGED_AFTER_LOAD)
    return ExcelData(
        headers=headers,
        rows=display_rows,
        workbook=_lazy_xlsx_cell_workbook(file_path, sheet_names, epoch, identity),
        raw_rows=raw_rows,
    )


def cell_workbook_from_table_data(
    headers: list[str],
    rows: Sequence[list[str]],
    sheet_name: str,
) -> CellWorkbook:
    """表データを全セル格子へ複製せず、行データからセルを遅延解決する。"""
    title = str(sheet_name)
    key = title.casefold()

    def read_cell(sheet_key: str, coord: str) -> CellRaw:
        if sheet_key != key:
            return CellRaw("")
        try:
            row, column = coordinate_to_tuple(coord)
        except ValueError:
            return CellRaw("")
        col_index = column - 1
        if col_index < 0 or col_index >= len(headers):
            return CellRaw("")
        if row == 1:
            return CellRaw(headers[col_index])
        row_index = row - 2
        if row_index < 0 or row_index >= len(rows):
            return CellRaw("")
        values = rows[row_index]
        if col_index >= len(values):
            return CellRaw("")
        return CellRaw(values[col_index])

    def read_grid(sheet_name: str) -> SheetGrid | None:
        if sheet_name.casefold() != key:
            return None
        full_rows = len(rows) + 1
        full_cols = len(headers)
        show_rows = min(full_rows, SHEET_VIEW_MAX_ROWS)
        show_cols = min(full_cols, SHEET_VIEW_MAX_COLS)
        values: list[list[str]] = []
        for row_index in range(show_rows):
            source = headers if row_index == 0 else rows[row_index - 1]
            values.append([
                str(source[column]) if column < len(source) else ""
                for column in range(show_cols)
            ])
        if not values:
            values = [[""]]
            show_cols = 1
        return SheetGrid(
            name=title,
            values=values,
            row_count=len(values),
            column_count=show_cols,
            truncated=full_rows > SHEET_VIEW_MAX_ROWS
            or full_cols > SHEET_VIEW_MAX_COLS,
        )

    return CellWorkbook(
        sheet_names=[title],
        sheet_name_map={key: title},
        cells={},
        _read_cell=read_cell,
        _read_grid=read_grid,
    )


def _attach_table_workbook(
    data: ExcelData,
    sheet_name: str,
) -> ExcelData:
    """表形式データに遅延 CellWorkbook を付ける。"""
    if not data.headers:
        return data
    if data.workbook is None:
        data.workbook = cell_workbook_from_table_data(
            data.headers,
            data.rows,
            sheet_name,
        )
    return data


def _require_xlrd() -> Any:
    """xlrd モジュールを返す。未導入なら日本語エラー。"""
    if xlrd is None:
        raise ValueError(XLS_XLRD_REQUIRED)
    return xlrd


def _xls_merge_origin_map(sheet: Any) -> _MergeOriginIndex:
    ranges = getattr(sheet, "merged_cells", None) or []
    rectangles = [
        (
            int(rlo) + 1,
            int(clo) + 1,
            int(rhi),
            int(chi),
            (int(rlo) + 1, int(clo) + 1),
        )
        for rlo, rhi, clo, chi in ranges
    ]
    return _MergeOriginIndex(rectangles)


def _xls_typed_value(cell: Any, datemode: int, xlrd_mod: Any) -> object:
    ctype = int(getattr(cell, "ctype", 0))
    value = getattr(cell, "value", None)
    empty = getattr(xlrd_mod, "XL_CELL_EMPTY", 0)
    blank = getattr(xlrd_mod, "XL_CELL_BLANK", 6)
    error = getattr(xlrd_mod, "XL_CELL_ERROR", 5)
    boolean = getattr(xlrd_mod, "XL_CELL_BOOLEAN", 4)
    date_type = getattr(xlrd_mod, "XL_CELL_DATE", 3)
    number = getattr(xlrd_mod, "XL_CELL_NUMBER", 2)
    if ctype in (empty, blank, error) or value is None:
        return ""
    if ctype == boolean:
        return bool(value)
    if ctype == date_type:
        try:
            return xlrd_mod.xldate_as_datetime(value, datemode)
        except (ValueError, OverflowError, OSError):
            return value
    if ctype == number:
        number_value = float(value)
        if number_value.is_integer():
            return int(number_value)
        return number_value
    return str(value).strip()


def _xls_cell_raw(
    sheet: Any,
    row: int,
    column: int,
    merge_map: Mapping[tuple[int, int], tuple[int, int]] | _MergeOriginIndex,
    datemode: int,
    xlrd_mod: Any,
) -> CellRaw:
    origin = merge_map.get((row, column)) or (row, column)
    row_index = origin[0] - 1
    col_index = origin[1] - 1
    nrows = int(getattr(sheet, "nrows", 0))
    ncols = int(getattr(sheet, "ncols", 0))
    if row_index < 0 or row_index >= nrows:
        return CellRaw("")
    if col_index < 0 or col_index >= ncols:
        return CellRaw("")
    cell = sheet.cell(row_index, col_index)
    return CellRaw(_xls_typed_value(cell, datemode, xlrd_mod))


def extract_xls_cell_workbook(book: Any, xlrd_mod: Any) -> CellWorkbook:
    """xlrd ブックからシート名を抽出し、セルは遅延解決する。"""
    sheet_names: list[str] = []
    sheet_name_map: dict[str, str] = {}
    merge_maps: dict[str, _MergeOriginIndex] = {}
    for sheet in book.sheets():
        title = str(sheet.name)
        key = title.casefold()
        sheet_names.append(title)
        sheet_name_map[key] = title
        merge_maps[key] = _xls_merge_origin_map(sheet)
    datemode = int(getattr(book, "datemode", 0) or 0)
    epoch = CALENDAR_MAC_1904 if datemode else CALENDAR_WINDOWS_1900

    def read_cell(sheet_key: str, coord: str) -> CellRaw:
        title = sheet_name_map.get(sheet_key)
        if title is None:
            return CellRaw("")
        try:
            row, column = coordinate_to_tuple(coord)
        except ValueError:
            return CellRaw("")
        sheet = book.sheet_by_name(title)
        return _xls_cell_raw(
            sheet,
            row,
            column,
            merge_maps.get(sheet_key, {}),
            datemode,
            xlrd_mod,
        )

    def read_grid(sheet_name: str) -> SheetGrid | None:
        key = sheet_name.casefold()
        title = sheet_name_map.get(key)
        if title is None:
            return None
        sheet = book.sheet_by_name(title)
        merge_map = merge_maps[key]
        last_row = max(1, int(sheet.nrows or 1))
        last_col = max(1, int(sheet.ncols or 1))
        show_rows = min(last_row, SHEET_VIEW_MAX_ROWS)
        show_cols = min(last_col, SHEET_VIEW_MAX_COLS)
        values: list[list[str]] = []
        for row in range(1, show_rows + 1):
            line: list[str] = []
            for column in range(1, show_cols + 1):
                raw = _xls_cell_raw(
                    sheet,
                    row,
                    column,
                    merge_map,
                    datemode,
                    xlrd_mod,
                )
                line.append(
                    format_cell_value(
                        raw.value,
                        raw.number_format,
                        "display",
                    ),
                )
            values.append(line)
        return SheetGrid(
            name=title,
            values=values,
            row_count=show_rows,
            column_count=show_cols,
            truncated=(
                last_row > SHEET_VIEW_MAX_ROWS
                or last_col > SHEET_VIEW_MAX_COLS
            ),
        )

    def close_source() -> None:
        release = getattr(book, "release_resources", None)
        if callable(release):
            release()

    return CellWorkbook(
        sheet_names=sheet_names,
        sheet_name_map=sheet_name_map,
        cells={},
        epoch=epoch,
        _read_cell=read_cell,
        _read_grid=read_grid,
        _close_source=close_source,
    )


def _release_xlrd_book(book: Any) -> None:
    """xlrd ブックのリソースを解放する。"""
    release = getattr(book, "release_resources", None)
    if callable(release):
        release()


def read_xls(path: str | Path) -> ExcelData:
    """xls（Excel 97-2003）を読込む。"""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(
            f"Excelファイルが見つかりません: {file_path}",
        )
    if file_path.stat().st_size > MAX_XLSX_FILE_BYTES:
        raise ValueError("XLSファイルが大き過ぎます（最大 128 MiB）")
    xlrd_mod = _require_xlrd()
    try:
        book = xlrd_mod.open_workbook(str(file_path))
    except Exception as exc:
        raise ValueError(
            f"Excel 97-2003（.xls）を読めません: {exc}",
        ) from exc
    try:
        cell_book = extract_xls_cell_workbook(book, xlrd_mod)
    except Exception:
        _release_xlrd_book(book)
        raise
    try:
        if book.nsheets > MAX_XLS_SHEETS:
            raise ValueError(f"XLSのシート数が上限を超えています（最大 {MAX_XLS_SHEETS}）")
        if book.nsheets < 1:
            return ExcelData(headers=[], rows=[], workbook=cell_book)
        total_cells = sum(int(sheet.nrows) * int(sheet.ncols) for sheet in book.sheets())
        if total_cells > MAX_XLS_CELLS:
            raise ValueError(f"XLSのセル数が上限を超えています（最大 {MAX_XLS_CELLS:,} セル）")
        sheet = book.sheet_by_index(0)
        datemode = int(getattr(book, "datemode", 0) or 0)
        if sheet.nrows < 1:
            return ExcelData(headers=[], rows=[], workbook=cell_book)
        merge_map = _xls_merge_origin_map(sheet)
        headers = [
            _format_cell(
                _xls_cell_raw(
                    sheet,
                    1,
                    column,
                    merge_map,
                    datemode,
                    xlrd_mod,
                ).value,
            )
            for column in range(1, sheet.ncols + 1)
        ]
        col_count = len(headers)
        display_rows: list[list[str]] = []
        raw_rows: list[list[CellRaw]] = []
        for row in range(2, sheet.nrows + 1):
            raw_values = [
                _xls_cell_raw(
                    sheet,
                    row,
                    column,
                    merge_map,
                    datemode,
                    xlrd_mod,
                )
                for column in range(1, col_count + 1)
            ]
            values = [
                _format_cell(raw.value, raw.number_format)
                for raw in raw_values
            ]
            display_rows.append(values)
            raw_rows.append(raw_values)
        return _normalize_rows(
            headers,
            display_rows,
            workbook=cell_book,
            raw_rows=raw_rows,
        )
    except Exception:
        cell_book.close()
        raise


def read_data(path: str | Path) -> ExcelData:
    """拡張子に応じて Excel / CSV を読込む。

    読む間はごみ集めを止める（たくさんのセルを作る間に何度も走り、そのたびに画面も止まるため）。
    """
    suffix = Path(path).suffix.lower()
    with gc_paused():
        if suffix in (".csv", ".tsv"):
            return read_csv(path)
        if suffix == ".xlsx":
            return read_excel(path)
        if suffix == ".xls":
            return read_xls(path)
    raise ValueError(f"対応していない形式です: {suffix}")


def write_sample_test_data(directory: str | Path) -> None:
    """テスト用 sample.csv / sample.xlsx を生成する。"""
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)

    csv_path = out / "sample.csv"
    csv_path.write_text(
        "name,rel,note\n"
        "山田太郎,東京,テスト1\n"
        "鈴木花子,大阪,テスト2\n",
        encoding="utf-8-sig",
    )

    xlsx_path = out / "sample.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "data"
    ws.append(["name", "rel", "note"])
    ws.append(["Yamada", "Tokyo", "sample-A"])
    ws.append(["Suzuki", "Osaka", "sample-B"])
    wb.save(xlsx_path)
    wb.close()
