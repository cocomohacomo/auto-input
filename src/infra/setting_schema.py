"""config.json の中身と設定（SettingFile）の相互変換（R-34）。

ファイルの読み書き・キャッシュは setting_store が行う。ここは dict と SettingFile の変換だけで、
値の検証・既定値への丸め、v1 / v2 形式（フローの待機・旧表記）から v3 への移行を含む。"""

from __future__ import annotations

from typing import Any

import re
from dataclasses import dataclass, field
from pathlib import Path

from src.domain.empty_data_policy import DEFAULT_ON_EMPTY_DATA, normalize_on_empty_data
from src.domain.flow_control import (
    DEFAULT_MAX_SKIP_COUNT,
    FlowControl,
    flow_control_from_dict,
    flow_control_to_dict,
    normalize_max_skip_count,
)
from src.domain.image_template import (
    DEFAULT_CONFIDENCE,
    ImageTemplate,
    image_template_from_dict,
    image_template_to_dict,
)
from src.domain.nav_parse import (
    format_commands,
    parse_nav_commands,
    upgrade_legacy_notation,
    validate_nav_line,
)
from src.domain.models import DATA_VIEW_ROW_LEGACY, DATA_VIEW_SHEET, DATA_VIEW_TABLE
from src.domain.trigger_parse import (
    DEFAULT_HOTKEY,
    DEFAULT_PAUSE_HOTKEY,
    DEFAULT_STOP_HOTKEY,
    HotkeyFormatError,
    format_hotkey,
    parse_hotkey,
    parse_hotkey_strict,
)
from src.infra.hardware_keyboard import DEFAULT_STEP_DELAY_MS, normalize_step_delay_ms
from src.infra.app_log import DEFAULT_LOG_LEVEL, normalize_log_level


# JSON スキーマ番号。アプリ版（APP_VERSION）とは独立して進める。
CONFIG_VERSION = 3


DEFAULT_SCENARIO_NAME = "Scenario"


_MAX_SCENARIO_NAME = 80


_SCENARIO_NAME_FORBIDDEN = frozenset('\\/:*?"<>|')


_MAX_RECENT = 8


FLOW_COLUMN_NAMES: tuple[str, ...] = (
    "order",
    "label",
    "command",
    "sent",
    "flow",
)


FLOW_COLUMN_MIN_WIDTH = 24


_TRIGGER_HINT = re.compile(r"\[(Tab|Space|Enter|Up|Down|Left|Right|F\d{1,2})\]", re.I)


_DELAY_SUFFIX_RE = re.compile(r"\[\d+\]\s*$")


@dataclass
class SettingFile:
    """アプリ設定。"""

    data_folder: str = ""
    data_file: str = ""
    trigger_command: str = DEFAULT_HOTKEY
    command_interval_ms: int = 100
    # フローとフローの間の待機（ms）。v2.6 まではフロー間に待機が無かったので既定 0。
    flow_interval_ms: int = 0
    max_skip_count: int | None = DEFAULT_MAX_SKIP_COUNT
    clear_clipboard_per_flow: bool = False
    always_on_top: bool = False
    image_match_full_desktop: bool = False
    data_view_mode: str = DATA_VIEW_TABLE
    commands: list[str] = field(default_factory=list)
    flow_labels: list[str] = field(default_factory=list)
    flow_controls: list[FlowControl] = field(default_factory=list)
    migration_fields: list[str] = field(default_factory=list)
    image_templates: list[ImageTemplate] = field(default_factory=list)
    image_default_confidence: float = DEFAULT_CONFIDENCE
    recent_nav_tokens: list[str] = field(default_factory=list)
    flow_column_widths: dict[str, int] = field(default_factory=dict)
    scenario_name: str = DEFAULT_SCENARIO_NAME
    log_level: str = DEFAULT_LOG_LEVEL
    on_empty_data: str = DEFAULT_ON_EMPTY_DATA
    stop_on_user_input: bool = False
    notify_on_finish: bool = False
    hardware_key_step_delay_ms: int = DEFAULT_STEP_DELAY_MS
    # v2.7 で追加（無い config は既定値で読む。旧版はこれらを無視する）
    stop_hotkey: str = DEFAULT_STOP_HOTKEY
    pause_hotkey: str = DEFAULT_PAUSE_HOTKEY
    ime_off_on_start: bool = False
    restore_clipboard: bool = False
    error_screenshot: bool = True
    recent_scenarios: list[str] = field(default_factory=list)
    # [Screenshot] / [WriteBack] の出力先。空ならデータフォルダの output
    output_folder: str = ""
    # 読込時のみ（永続化しない）。マーカー条件無効化などのお知らせ。
    load_notices: list[str] = field(default_factory=list)


# save_settings の options で個別に渡せる、v2.7 で足した項目。
OPTION_FIELDS: tuple[str, ...] = (
    "stop_hotkey",
    "pause_hotkey",
    "ime_off_on_start",
    "restore_clipboard",
    "error_screenshot",
    "recent_scenarios",
    "output_folder",
)
MAX_OUTPUT_FOLDER_LEN = 260


def normalize_output_folder(value: object) -> str:
    """出力フォルダ。文字列でない・長すぎるものは空（既定の場所）にする。"""
    if not isinstance(value, str):
        return ""
    text = value.strip().strip('"')
    if len(text) > MAX_OUTPUT_FOLDER_LEN or "\x00" in text:
        return ""
    return text
MAX_RECENT_SCENARIOS = 8


def normalize_optional_hotkey(value: object, default: str) -> str:
    """停止・一時停止のホットキー。空は「使わない」。解釈できなければ既定値。"""
    if value is None:
        return default
    text = str(value).strip()
    if not text:
        return ""
    try:
        return format_hotkey(parse_hotkey_strict(text))
    except HotkeyFormatError:
        return default


def normalize_recent_scenarios(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    paths: list[str] = []
    for item in value:
        text = str(item).strip()
        if text and text not in paths:
            paths.append(text)
    return paths[:MAX_RECENT_SCENARIOS]


def normalize_options(data: dict) -> dict[str, Any]:
    """config の dict から v2.7 の項目を読む。"""
    return {
        "stop_hotkey": normalize_optional_hotkey(data.get("stop_hotkey"), DEFAULT_STOP_HOTKEY),
        "pause_hotkey": normalize_optional_hotkey(data.get("pause_hotkey"), DEFAULT_PAUSE_HOTKEY),
        "ime_off_on_start": _parse_bool(data.get("ime_off_on_start"), default=False),
        "restore_clipboard": _parse_bool(data.get("restore_clipboard"), default=False),
        "error_screenshot": _parse_bool(data.get("error_screenshot"), default=True),
        "recent_scenarios": normalize_recent_scenarios(data.get("recent_scenarios")),
        "output_folder": normalize_output_folder(data.get("output_folder")),
    }


def _looks_like_trigger(line: str) -> bool:
    text = line.strip()
    if not text:
        return False
    lowered = text.casefold()
    if "+" in text and any(
        key in lowered for key in ("ctrl", "control", "shift", "alt")
    ):
        return True
    return bool(_TRIGGER_HINT.search(text))


def _parse_schema_version(value: object) -> int:
    """スキーマ番号。解釈できない値は 1。"""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return 1
    try:
        version = int(value)
    except (TypeError, ValueError):
        return 1
    return version if version >= 1 else 1


def _parse_confidence(value: object) -> float:
    """画像一致度。不正値は既定へ戻す。"""
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return DEFAULT_CONFIDENCE
    if number != number:
        return DEFAULT_CONFIDENCE
    return max(0.1, min(1.0, number))


def _parse_command_interval(value: object, default: int = 100) -> int:
    try:
        return max(0, int(str(value).strip() or str(default)))
    except ValueError:
        return default


def _parse_data_view_mode(value: object) -> str:
    """テーブル / シート表示モードを正規化する。"""
    text = str(value or "").strip().casefold()
    if text in (DATA_VIEW_SHEET, "excel", "workbook"):
        return DATA_VIEW_SHEET
    if text in (DATA_VIEW_TABLE, DATA_VIEW_ROW_LEGACY, ""):
        return DATA_VIEW_TABLE
    return DATA_VIEW_TABLE


def normalize_flow_column_widths(value: object) -> dict[str, int]:
    """左ペイン列幅を正規化する。不正なら空。"""
    if not isinstance(value, dict):
        return {}
    result: dict[str, int] = {}
    for name in FLOW_COLUMN_NAMES:
        raw = value.get(name)
        if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
            return {}
        try:
            width = int(raw)
        except (TypeError, ValueError):
            return {}
        if width < FLOW_COLUMN_MIN_WIDTH:
            return {}
        result[name] = width
    return result


def scenario_name_error(value: str) -> str | None:
    """シナリオ名がファイル名に使えないときの説明。"""
    text = value.strip()
    if not text:
        return "シナリオ名を入力してください。"
    if len(text) > _MAX_SCENARIO_NAME:
        return f"シナリオ名は{_MAX_SCENARIO_NAME}文字以内にしてください。"
    if text in (".", "..") or text.endswith(" ") or text.endswith("."):
        return "シナリオ名に使えない文字があります。"
    if any(char in _SCENARIO_NAME_FORBIDDEN or ord(char) < 32 for char in text):
        return "シナリオ名に使えない文字があります。"
    return None


def normalize_scenario_name(value: object) -> str:
    """保存済みシナリオ名を正規化する。不正なら既定名。"""
    if not isinstance(value, str):
        return DEFAULT_SCENARIO_NAME
    if scenario_name_error(value):
        return DEFAULT_SCENARIO_NAME
    return value.strip()


def normalize_data_file_path(value: object) -> str:
    """データファイルのフルパスを正規化する。"""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        path = Path(text).expanduser()
        if path.exists():
            return str(path.resolve())
        return str(path)
    except OSError:
        return text


def resolve_data_file_for_scenario(
    data_file: object,
    scenario_dir: str | Path | None,
) -> str:
    """シナリオ JSON の親フォルダを基準に data_file を解決する。

    相対パスは常にシナリオフォルダ優先（CWD の同名ファイルより先）。
    """
    text = str(data_file or "").strip()
    if not text:
        return ""
    try:
        path = Path(text).expanduser()
    except OSError:
        return text
    if scenario_dir is not None:
        try:
            base = Path(scenario_dir)
            if path.is_absolute():
                return normalize_data_file_path(text)
            candidate = (base / path).expanduser()
            if candidate.exists():
                return str(candidate.resolve())
            return str(candidate)
        except OSError:
            pass
    return normalize_data_file_path(text)


def _parse_data_file(value: object) -> str:
    """JSON 読込用にデータファイルパスを取り出す。

    相対パスはここでは CWD へ解決しない（シナリオ読込時に
    resolve_data_file_for_scenario で親フォルダ基準にする）。
    """
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        path = Path(text).expanduser()
        if path.is_absolute():
            return normalize_data_file_path(text)
    except OSError:
        return text
    return text


def _parse_bool(value: object, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().casefold()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return default if text == "" else False
    return default


def _append_wait_token(command: str, wait_ms: str) -> str:
    text = command.strip()
    wait = wait_ms.strip()
    if not wait or wait == "0":
        return text
    if not wait.isdigit():
        return text
    if _DELAY_SUFFIX_RE.search(text.replace(" ", "")):
        return text
    suffix = f"[{wait}]"
    return f"{text},{suffix}" if text else suffix


def _pending_migration_field(item: dict, command: str) -> str:
    """未解決の旧 field を返す。列トークン済みなら空。"""
    field_name = str(item.get("field", "")).strip()
    if field_name in ("", "-"):
        return ""
    if "[data:" in command.casefold():
        return ""
    return field_name


def _flow_command_from_legacy(item: dict) -> tuple[str, str]:
    """v2 フロー行から (command, pending_field) を返す。"""
    raw_command = str(item.get("command") or item.get("nav_command", ""))
    wait_ms = str(item.get("wait_ms", "0"))
    command = _append_wait_token(raw_command, wait_ms)
    return command, _pending_migration_field(item, command)


def _normalize_loaded_command(raw: str) -> str:
    """読込時に旧記法を現記法へ直し、解釈できる行は正規表記へ揃える。"""
    command = upgrade_legacy_notation(raw)
    result = validate_nav_line(command)
    if result.ok and result.normalized:
        return result.normalized
    return command


def _apply_flows_v3(settings: SettingFile, flows: list[dict]) -> None:
    settings.commands = []
    settings.flow_labels = []
    settings.flow_controls = []
    settings.migration_fields = []
    for item in flows:
        if not isinstance(item, dict):
            continue
        # 旧記法は同じ意味の現在の記法へ書き換える
        # （[Data:[Now],A2] → [Now:00]、[Repeat] → [Loop]）。
        command = _normalize_loaded_command(
            str(item.get("command") or item.get("nav_command", "")),
        )
        settings.flow_labels.append(str(item.get("label", "")))
        settings.commands.append(command)
        settings.migration_fields.append(
            _pending_migration_field(item, command),
        )
        settings.flow_controls.append(
            flow_control_from_dict(item.get("flow_control")),
        )


def _apply_flows_legacy(settings: SettingFile, flows: list[dict]) -> None:
    settings.commands = []
    settings.flow_labels = []
    settings.flow_controls = []
    settings.migration_fields = []
    for item in flows:
        if not isinstance(item, dict):
            continue
        command, pending = _flow_command_from_legacy(item)
        command = _normalize_loaded_command(command)
        settings.flow_labels.append(str(item.get("label", "")))
        settings.commands.append(command)
        settings.migration_fields.append(pending)
        settings.flow_controls.append(
            flow_control_from_dict(item.get("flow_control")),
        )


def _apply_image_templates(settings: SettingFile, items: list[dict]) -> None:
    templates: list[ImageTemplate] = []
    if not isinstance(items, list):
        settings.image_templates = templates
        return
    for item in items:
        if not isinstance(item, dict):
            continue
        template = image_template_from_dict(item)
        if template is not None:
            templates.append(template)
    settings.image_templates = templates


def _settings_from_data(data: dict) -> SettingFile:
    """辞書を設定へ変換する。呼び出し側で形式を確認済みであること。"""
    version = _parse_schema_version(data.get("version", 1))
    settings = SettingFile(
        data_folder=str(data.get("data_folder", "")),
        data_file=_parse_data_file(
            data.get("data_file", data.get("excel_path", "")),
        ),
        trigger_command=str(data.get("trigger_command", DEFAULT_HOTKEY)),
        command_interval_ms=_parse_command_interval(data.get("command_interval_ms", 100)),
        flow_interval_ms=_parse_command_interval(
            data.get("flow_interval_ms", 0),
            default=0,
        ),
        max_skip_count=(
            normalize_max_skip_count(data["max_skip_count"])
            if "max_skip_count" in data
            else DEFAULT_MAX_SKIP_COUNT
        ),
        clear_clipboard_per_flow=_parse_bool(
            data.get("clear_clipboard_per_flow"),
            default=False,
        ),
        always_on_top=_parse_bool(
            data.get("always_on_top"),
            default=False,
        ),
        image_match_full_desktop=_parse_bool(
            data.get("image_match_full_desktop"),
            default=False,
        ),
        data_view_mode=_parse_data_view_mode(data.get("data_view_mode")),
        image_default_confidence=_parse_confidence(
            data.get("image_default_confidence", DEFAULT_CONFIDENCE),
        ),
        flow_column_widths=normalize_flow_column_widths(
            data.get("flow_column_widths"),
        ),
        scenario_name=normalize_scenario_name(data.get("scenario_name")),
        log_level=normalize_log_level(
            data.get("log_level", DEFAULT_LOG_LEVEL),
        ),
        on_empty_data=normalize_on_empty_data(
            data.get("on_empty_data", DEFAULT_ON_EMPTY_DATA),
        ),
        # 旧キー pause_on_focus_loss（前面でなくなったら停止）は、
        # 誤送信を防ぐ同じ目的の「利用者の操作を検知したら停止」として読む。
        stop_on_user_input=_parse_bool(
            data.get("stop_on_user_input", data.get("pause_on_focus_loss")),
            default=False,
        ),
        notify_on_finish=_parse_bool(
            data.get("notify_on_finish"),
            default=False,
        ),
        hardware_key_step_delay_ms=normalize_step_delay_ms(
            data.get(
                "hardware_key_step_delay_ms",
                DEFAULT_STEP_DELAY_MS,
            ),
        ),
        **normalize_options(data),
    )
    flows = data.get("flows", [])
    if isinstance(flows, list):
        if version >= 3:
            _apply_flows_v3(settings, flows)
        else:
            _apply_flows_legacy(settings, flows)
    while len(settings.flow_controls) < len(settings.commands):
        settings.flow_controls.append(FlowControl())
    templates = data.get("image_templates", [])
    if isinstance(templates, list):
        _apply_image_templates(settings, templates)
    recent = data.get("recent_nav_tokens", [])
    if isinstance(recent, list):
        # 以前の版がカンマで切って保存した断片（"[Table:1" 等）は捨てる（R-10）。
        # 旧 [Repeat] / [EndRepeat] は現記法へ揃える。
        migrated: list[str] = []
        for item in recent:
            text = _normalize_loaded_command(str(item))
            if _is_single_command(text):
                migrated.append(text)
        settings.recent_nav_tokens = migrated[:_MAX_RECENT]
    if not _looks_like_trigger(settings.trigger_command):
        settings.trigger_command = DEFAULT_HOTKEY
    # C1: ループマーカーフローの条件分岐は無効化する
    from src.domain.loop_control import strip_marker_flow_controls

    settings.load_notices = strip_marker_flow_controls(
        settings.commands,
        settings.flow_controls,
    )
    return settings


def _settings_payload(settings: SettingFile) -> dict:
    """config.json と同じ辞書を返す。"""
    flow_count = len(settings.commands)
    flows: list[dict] = []
    for idx in range(flow_count):
        control = (
            settings.flow_controls[idx]
            if idx < len(settings.flow_controls)
            else FlowControl()
        )
        flow: dict = {
            "label": (
                settings.flow_labels[idx]
                if idx < len(settings.flow_labels)
                else ""
            ),
            "command": (
                settings.commands[idx]
                if idx < len(settings.commands)
                else ""
            ),
            "flow_control": flow_control_to_dict(control),
        }
        pending = (
            settings.migration_fields[idx]
            if idx < len(settings.migration_fields)
            else ""
        )
        if pending.strip():
            flow["field"] = pending.strip()
        flows.append(flow)
    payload = {
        "version": CONFIG_VERSION,
        "data_folder": settings.data_folder,
        "data_file": settings.data_file,
        "trigger_command": format_hotkey(parse_hotkey(settings.trigger_command)),
        "command_interval_ms": max(0, settings.command_interval_ms),
        "flow_interval_ms": max(0, settings.flow_interval_ms),
        "max_skip_count": settings.max_skip_count,
        "clear_clipboard_per_flow": settings.clear_clipboard_per_flow,
        "always_on_top": settings.always_on_top,
        "image_match_full_desktop": settings.image_match_full_desktop,
        "data_view_mode": settings.data_view_mode,
        "flow_column_widths": dict(settings.flow_column_widths),
        "image_default_confidence": max(
            0.1,
            min(1.0, float(settings.image_default_confidence)),
        ),
        "image_templates": [
            image_template_to_dict(item) for item in settings.image_templates
        ],
        "flows": flows,
        "recent_nav_tokens": settings.recent_nav_tokens[:_MAX_RECENT],
        "scenario_name": normalize_scenario_name(settings.scenario_name),
        "log_level": normalize_log_level(settings.log_level),
        "on_empty_data": normalize_on_empty_data(settings.on_empty_data),
        "stop_on_user_input": bool(settings.stop_on_user_input),
        "notify_on_finish": bool(settings.notify_on_finish),
        "hardware_key_step_delay_ms": normalize_step_delay_ms(
            settings.hardware_key_step_delay_ms,
        ),
    }
    payload.update(normalize_options({name: getattr(settings, name) for name in OPTION_FIELDS}))
    return payload


def _is_single_command(text: str) -> bool:
    """1 つのコマンドの正式表記か（最近使ったコマンドとして保存できるか）。"""
    commands = parse_nav_commands(text)
    return len(commands) == 1 and format_commands(commands) == text
