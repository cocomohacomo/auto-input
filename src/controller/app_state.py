"""アプリケーション状態モデル。"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.domain.empty_data_policy import DEFAULT_ON_EMPTY_DATA
from src.domain.flow_control import DEFAULT_MAX_SKIP_COUNT, FlowControl
from src.domain.image_template import DEFAULT_CONFIDENCE, ImageTemplate
from src.domain.models import DATA_VIEW_TABLE, ExcelData
from src.domain.trigger_parse import DEFAULT_HOTKEY, DEFAULT_PAUSE_HOTKEY, DEFAULT_STOP_HOTKEY
from src.infra.app_log import DEFAULT_LOG_LEVEL
from src.infra.hardware_keyboard import DEFAULT_STEP_DELAY_MS
from src.messages import (
    STATUS_WAITING,
)

MIN_FLOWS = 1


@dataclass
class AppState:
    """アプリケーション状態。"""

    excel: ExcelData | None = None
    excel_path: str = ""
    data_folder: str = ""
    current_row_index: int = 0  # テーブルのカレント行（0始まり）
    commands: list[str] = field(default_factory=lambda: [""])
    flow_labels: list[str] = field(default_factory=list)
    flow_controls: list[FlowControl] = field(default_factory=list)
    migration_fields: list[str] = field(default_factory=list)
    flow_evaluated_values: list[str] = field(default_factory=list)
    image_templates: list[ImageTemplate] = field(default_factory=list)
    image_default_confidence: float = DEFAULT_CONFIDENCE
    execution_flow_count: int = 0
    trigger_command: str = DEFAULT_HOTKEY
    command_interval_ms: int = 100
    max_skip_count: int | None = DEFAULT_MAX_SKIP_COUNT
    clear_clipboard_per_flow: bool = False
    always_on_top: bool = False
    image_match_full_desktop: bool = False
    data_view_mode: str = DATA_VIEW_TABLE
    current_sheet_name: str = ""
    flow_column_widths: dict[str, int] = field(default_factory=dict)
    scenario_name: str = "Scenario"
    log_level: str = DEFAULT_LOG_LEVEL
    on_empty_data: str = DEFAULT_ON_EMPTY_DATA
    stop_on_user_input: bool = False
    flow_interval_ms: int = 0
    notify_on_finish: bool = False
    # v2.7
    stop_hotkey: str = DEFAULT_STOP_HOTKEY
    pause_hotkey: str = DEFAULT_PAUSE_HOTKEY
    ime_off_on_start: bool = False
    restore_clipboard: bool = False
    error_screenshot: bool = True
    recent_scenarios: list[str] = field(default_factory=list)
    output_folder: str = ""
    # 実行の段取り（保存しない）: 連続実行（B3）・ステップ実行・ここから実行（C2）・送らずに試す（C3）
    batch_mode: bool = False
    batch_end_row: int | None = None
    step_mode: bool = False
    dry_run: bool = False
    start_flow_index: int = 0
    is_paused: bool = False
    is_recording: bool = False
    # 行ごとの結果（A5）: 0 始まりの行 → (状態, 説明)。状態は complete / ended / error / stopped
    row_results: dict[int, tuple[str, str]] = field(default_factory=dict)
    hardware_key_step_delay_ms: int = DEFAULT_STEP_DELAY_MS
    is_inputting: bool = False
    # 裏で読み込み・保存している間の表示（保存しない）。空でなければ編集・開始を止める。
    busy_message: str = ""
    processing_flow_order: int = 0
    is_trigger_armed: bool = False
    status_message: str = STATUS_WAITING
