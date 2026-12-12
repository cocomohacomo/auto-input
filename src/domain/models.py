"""ドメインモデル。"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
import threading
from typing import Any

from src.domain.cell_value import CellRaw
from src.domain.flow_control import FlowControl
from src.domain.image_template import ImageTemplate

# 右ペイン: table=列プレビュー、sheet=Excel ビュー。
# 旧 config 値 "row" は読込時に table へ正規化する。
DATA_VIEW_TABLE = "table"
DATA_VIEW_SHEET = "sheet"
DATA_VIEW_ROW_LEGACY = "row"
SHEET_VIEW_MAX_ROWS = 2000
SHEET_VIEW_MAX_COLS = 100
CELL_WORKBOOK_CACHE_MAX_ENTRIES = 4096


@dataclass
class CellWorkbook:
    """シート／セル参照用キャッシュ（番地は遅延解決）。"""

    sheet_names: list[str]
    sheet_name_map: dict[str, str]
    cells: dict[str, dict[str, object]] = field(default_factory=dict)
    epoch: datetime | None = None
    _read_cell: Callable[[str, str], object] | None = field(
        default=None,
        repr=False,
        compare=False,
    )
    _close_source: Callable[[], None] | None = field(
        default=None,
        repr=False,
        compare=False,
    )
    _validate_source: Callable[[], None] | None = field(
        default=None,
        repr=False,
        compare=False,
    )
    _read_grid: Callable[[str], SheetGrid | None] | None = field(
        default=None,
        repr=False,
        compare=False,
    )
    _cell_cache_order: OrderedDict[tuple[str, str], None] = field(
        default_factory=OrderedDict,
        init=False,
        repr=False,
        compare=False,
    )
    _closed: bool = field(default=False, init=False, repr=False, compare=False)
    _lock: Any = field(
        default_factory=threading.RLock,
        init=False,
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        """初期セルも LRU 管理下に置き、上限を適用する。"""
        with self._lock:
            for sheet_key, sheet_cells in list(self.cells.items()):
                for coord in list(sheet_cells):
                    self._touch_cell_cache(sheet_key, coord)

    def _touch_cell_cache(self, sheet_key: str, coord: str) -> None:
        """セルを LRU の末尾へ移動し、上限を超えた古い値を退避する。"""
        cache_key = (sheet_key, coord)
        self._cell_cache_order.pop(cache_key, None)
        self._cell_cache_order[cache_key] = None
        while len(self._cell_cache_order) > CELL_WORKBOOK_CACHE_MAX_ENTRIES:
            old_sheet, old_coord = self._cell_cache_order.popitem(last=False)[0]
            old_cells = self.cells.get(old_sheet)
            if old_cells is not None:
                old_cells.pop(old_coord, None)
                if not old_cells:
                    self.cells.pop(old_sheet, None)

    @property
    def cached_cell_count(self) -> int:
        """現在キャッシュしているセル数（診断・テスト用）。"""
        with self._lock:
            return len(self._cell_cache_order)

    def resolve(
        self,
        sheet_name: str,
        address: str,
        kind: str = "display",
    ) -> str | None:
        """シートと番地の値を値型つきで返す。close 後は None。"""
        from src.domain.cell_value import format_cached_cell

        # Keep validation, lazy reads, LRU mutation and close mutually exclusive.
        # The lock is reentrant because validators/read callbacks may call back into
        # this object on the same thread. Callbacks must not wait for another thread
        # that is itself waiting for this workbook lock.
        with self._lock:
            if self._closed:
                return None
            self.validate_source()
            key = sheet_name.casefold()
            if key not in self.sheet_name_map:
                return None
            coord = address.replace("$", "").upper()
            sheet_cells = self.cells.setdefault(key, {})
            if coord not in sheet_cells:
                if self._read_cell is None:
                    value: object = ""
                else:
                    value = self._read_cell(key, coord)
                sheet_cells[coord] = value
            self._touch_cell_cache(key, coord)
            return format_cached_cell(
                sheet_cells[coord],
                kind,
                epoch=self.epoch,
            )

    def load_grid(self, sheet_name: str) -> SheetGrid | None:
        """シート全体（使用範囲）を表示用グリッドで返す。"""
        with self._lock:
            if self._closed or self._read_grid is None:
                return None
            self.validate_source()
            return self._read_grid(sheet_name)

    def validate_source(self) -> None:
        """遅延データソースが有効か確認する。キャッシュ返却前にも呼ぶ。"""
        with self._lock:
            if self._closed:
                return
            validator = self._validate_source
            if validator is not None:
                validator()

    def close(self) -> None:
        """遅延読込用ブックとセルキャッシュを解放する。close は冪等。"""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            closer = self._close_source
            self._read_cell = None
            self._read_grid = None
            self._close_source = None
            self._validate_source = None
            self.cells.clear()
            self._cell_cache_order.clear()
            if closer is not None:
                closer()

    def __enter__(self) -> CellWorkbook:
        """with 文で明示的に close する。"""
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


@dataclass(frozen=True)
class SheetGrid:
    """Excel ビューワ用の 2 次元セル配列。"""

    name: str
    values: list[list[str]]
    row_count: int
    column_count: int
    truncated: bool = False


@dataclass
class ExcelData:
    """Excel / CSV から読み込んだヘッダーとデータ行。"""

    headers: list[str]
    rows: Sequence[list[str]]
    workbook: CellWorkbook | None = None
    raw_rows: list[list[CellRaw]] = field(default_factory=list)

    @property
    def column_count(self) -> int:
        """データ列数（1 始まり ID の上限）。"""
        return len(self.headers)


@dataclass
class InputStep:
    """実行対象 1 フロー分の処理。"""

    order: int
    # 文字列を維持: token index / loop jump / UI参照の互換境界。
    # 実行側はブロック開始時にCommand列へ一度だけ解析する。
    tokens: list[str]
    flow_control: FlowControl | None = None


@dataclass
class ExecutionContext:
    """入力実行コンテキスト。"""

    image_templates: dict[str, ImageTemplate]
    image_timeout_ms: int = 3000
    image_default_confidence: float = 0.9
    excel: ExcelData | None = None
    current_row_index: int = 0
    current_sheet_name: str = ""
    clear_clipboard_per_flow: bool = False
    image_match_full_desktop: bool = False
    on_empty_data: str = "skip"
    stop_on_user_input: bool = False
    flow_interval_ms: int = 0
    # 自アプリ（Auto-Input）のウィンドウ。前面になったら入力を止める。
    self_hwnd: int = 0
    hardware_key_step_delay_ms: int = 50
    clipboard_sync_timeout_ms: int = 400
    # v2.7 で追加
    ime_off_on_start: bool = False  # 開始時に入力先の日本語入力をオフにする（A2）
    restore_clipboard: bool = False  # 終了時にクリップボードを実行前の内容へ戻す（A4）
    dry_run: bool = False  # 送らずに試す（C3）
    step_mode: bool = False  # 1 フローごとに一時停止する（C2）
    start_flow_index: int = 0  # この位置のフローから始める（C2。実行順の 0 始まり）
    error_screenshot_dir: str = ""  # エラー時に画面を保存するフォルダ。空なら保存しない（C4）
    # [Screenshot] / [WriteBack] の出力先と、結果ファイルに添える情報
    output_dir: str = ""
    scenario_name: str = ""
    data_file: str = ""


@dataclass
class WindowTarget:
    """特定された対象ウィンドウ。"""

    hwnd: int
    title: str
    class_name: str = ""
    width: int = 0
    height: int = 0
    left: int = 0
    top: int = 0
    is_child: bool = False

    @property
    def rect(self) -> tuple[int, int, int, int]:
        """(left, top, right, bottom)。"""
        return (
            self.left,
            self.top,
            self.left + self.width,
            self.top + self.height,
        )

    @property
    def summary(self) -> str:
        """一覧表示用。"""
        kind = "子" if self.is_child else "親"
        size = f"{self.width}x{self.height}" if self.width and self.height else "-"
        cls = self.class_name or "-"
        return f"[{kind}] {self.title}  ({cls}, {size})"
