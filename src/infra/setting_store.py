"""config.json の読込・保存（v3）。"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from src.domain.empty_data_policy import (
    DEFAULT_ON_EMPTY_DATA,
    normalize_on_empty_data,
)
from src.domain.flow_control import (
    DEFAULT_MAX_SKIP_COUNT,
    FlowControl,
    flow_control_from_dict,
    flow_control_to_dict,
    normalize_max_skip_count,
)
from src.domain.image_template import (
    DEFAULT_CONFIDENCE,
    MAX_IMAGE_TEMPLATES,
    ImageTemplate,
    image_template_from_dict,
    image_template_to_dict,
    validate_template_id,
)
from src.domain.nav_parse import (
    format_nav_line,
    parse_nav_line,
    upgrade_legacy_notation,
    validate_nav_line,
)
from src.domain.models import (
    DATA_VIEW_ROW_LEGACY,
    DATA_VIEW_SHEET,
    DATA_VIEW_TABLE,
)
from src.domain.trigger_parse import DEFAULT_HOTKEY, format_hotkey, parse_hotkey
from src.infra.hardware_keyboard import (
    DEFAULT_STEP_DELAY_MS,
    normalize_step_delay_ms,
)
from src.infra.image_match.factory import ENGINE_NAME, default_engine_name
from src.infra.app_log import DEFAULT_LOG_LEVEL, normalize_log_level
from src.paths import config_path, legacy_recent_nav_path, legacy_setting_path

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

_active: SettingFile | None = None
_load_warning: str | None = None
_config_write_blocked = False
_UNSET = object()
_CONFIG_UNREADABLE = (
    "config.json を読めません。ファイルは変更していません。"
)
_CONFIG_WRITE_BLOCKED = (
    "config.json を読めなかったため、上書き保存を停止しています。"
)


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
    image_match_engine: str = field(default_factory=default_engine_name)
    image_default_confidence: float = DEFAULT_CONFIDENCE
    recent_nav_tokens: list[str] = field(default_factory=list)
    flow_column_widths: dict[str, int] = field(default_factory=dict)
    scenario_name: str = DEFAULT_SCENARIO_NAME
    log_level: str = DEFAULT_LOG_LEVEL
    on_empty_data: str = DEFAULT_ON_EMPTY_DATA
    stop_on_user_input: bool = False
    notify_on_finish: bool = False
    hardware_key_step_delay_ms: int = DEFAULT_STEP_DELAY_MS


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


def consume_load_warning() -> str | None:
    """起動時に一度だけ返す設定読込の警告。"""
    global _load_warning
    message = _load_warning
    _load_warning = None
    return message


def _parse_schema_version(value: object) -> int:
    """スキーマ番号。解釈できない値は 1。"""
    if isinstance(value, bool) or value is None:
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


def _parse_data_file(value: object) -> str:
    """JSON 読込用にデータファイルパスを正規化する。"""
    return normalize_data_file_path(value)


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


def _apply_flows_v3(settings: SettingFile, flows: list[dict]) -> None:
    settings.commands = []
    settings.flow_labels = []
    settings.flow_controls = []
    settings.migration_fields = []
    for item in flows:
        if not isinstance(item, dict):
            continue
        # 旧記法は同じ意味の現在の記法へ書き換える（[Data:[Now],A2] → [Now:00]）。
        command = upgrade_legacy_notation(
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
        command = upgrade_legacy_notation(command)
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
        image_match_engine=ENGINE_NAME,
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
        settings.recent_nav_tokens = [
            text
            for text in (str(item) for item in recent)
            if _is_single_command(text)
        ][:_MAX_RECENT]
    if not _looks_like_trigger(settings.trigger_command):
        settings.trigger_command = DEFAULT_HOTKEY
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
        "image_match_engine": ENGINE_NAME,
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
    return payload


def atomic_write_text(path: Path, text: str) -> None:
    """同じフォルダの一時ファイルへ書いてから置換する。"""
    _atomic_write_text(path, text)


def _atomic_write_text(path: Path, text: str) -> None:
    """同じフォルダの一時ファイルへ書いてから置換する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    try:
        os.replace(temporary, path)
    except OSError:
        if temporary.exists():
            temporary.unlink()
        raise


def _backup_unreadable_config(path: Path) -> str | None:
    """壊れた config を退避する。既存の .bak は上書きしない。"""
    backup = path.with_name(path.name + ".bak")
    target = backup if not backup.exists() else path.with_name(
        path.name + ".broken",
    )
    try:
        shutil.copy2(path, target)
    except OSError:
        return None
    return target.name


def _write_json(settings: SettingFile) -> None:
    if _config_write_blocked:
        raise OSError(_CONFIG_WRITE_BLOCKED)
    payload = _settings_payload(settings)
    path = config_path()
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(path, text)


def _remember_corrupt_config(path: Path) -> None:
    """壊れた JSON を退避し、初期設定で続ける。"""
    global _load_warning
    backed_up = _backup_unreadable_config(path)
    if backed_up is None:
        _load_warning = (
            "config.json が壊れていたため初期設定で起動しました。"
            "退避コピーは作成できませんでした。"
        )
        return
    _load_warning = (
        "config.json が壊れていたため初期設定で起動しました。"
        f"元の内容は {backed_up} に退避しています。"
    )


def _load_from_disk() -> SettingFile:
    global _load_warning, _config_write_blocked
    _config_write_blocked = False
    json_path = config_path()
    if not json_path.exists():
        return SettingFile(commands=[""])
    try:
        text = json_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        _config_write_blocked = True
        _load_warning = f"{_CONFIG_UNREADABLE} ({exc})"
        return SettingFile(commands=[""])
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        _remember_corrupt_config(json_path)
        return SettingFile(commands=[""])
    if not isinstance(data, dict):
        _remember_corrupt_config(json_path)
        return SettingFile(commands=[""])
    return _settings_from_data(data)


def reset_cache() -> None:
    """テスト用にメモリキャッシュをクリアする。"""
    global _active, _load_warning, _config_write_blocked
    _active = None
    _load_warning = None
    _config_write_blocked = False
    try:
        path = config_path()
        if path.exists():
            path.unlink()
    except OSError:
        pass


def _is_single_command(text: str) -> bool:
    """1 つのコマンドの正式表記か（最近使ったコマンドとして保存できるか）。"""
    tokens = parse_nav_line(text)
    return len(tokens) == 1 and format_nav_line(tokens) == text


def load_settings() -> SettingFile:
    """config.json を読込む。"""
    global _active
    if _active is None:
        _active = _load_from_disk()
    return _active


def get_recent_nav_tokens() -> list[str]:
    """最近使用したコマンドトークン。"""
    return list(load_settings().recent_nav_tokens)


def record_recent_nav_tokens(normalized_line: str) -> None:
    """正規化済み行から最近使用トークンを更新する（メモリのみ）。"""
    if not normalized_line.strip():
        return
    # コマンド自体にカンマが入る（[Table:1,氏名,key] 等）ので、文字のカンマでは切らない。
    parts = [format_nav_line([token]) for token in parse_nav_line(normalized_line)]
    if not parts:
        return
    settings = load_settings()
    recent = list(settings.recent_nav_tokens)
    for token in reversed(parts):
        if token in recent:
            recent.remove(token)
        recent.insert(0, token)
    settings.recent_nav_tokens = recent[:_MAX_RECENT]


def save_settings(
    data_folder: str,
    trigger_command: str,
    command_interval_ms: int,
    commands: list[str],
    *,
    flow_labels: list[str] | None = None,
    flow_controls: list[FlowControl] | None = None,
    image_templates: list[ImageTemplate] | None = None,
    image_default_confidence: float | None = None,
    recent_nav_tokens: list[str] | None = None,
    migration_fields: list[str] | None = None,
    clear_clipboard_per_flow: bool | None = None,
    always_on_top: bool | None = None,
    image_match_full_desktop: bool | None = None,
    data_view_mode: str | None = None,
    data_file: str | None = None,
    flow_column_widths: dict[str, int] | None = None,
    max_skip_count: object = _UNSET,
    scenario_name: object = _UNSET,
    log_level: object = _UNSET,
    on_empty_data: object = _UNSET,
    stop_on_user_input: bool | None = None,
    notify_on_finish: bool | None = None,
    hardware_key_step_delay_ms: object = _UNSET,
    flow_interval_ms: object = _UNSET,
) -> None:
    """config.json を UTF-8 で保存する。"""
    global _active
    if _config_write_blocked:
        raise OSError(_CONFIG_WRITE_BLOCKED)
    current = load_settings()
    labels = list(flow_labels) if flow_labels is not None else list(current.flow_labels)
    controls = (
        list(flow_controls)
        if flow_controls is not None
        else list(current.flow_controls)
    )
    templates = (
        list(image_templates)
        if image_templates is not None
        else list(current.image_templates)
    )
    default_confidence = (
        max(0.1, min(1.0, float(image_default_confidence)))
        if image_default_confidence is not None
        else max(0.1, min(1.0, float(current.image_default_confidence)))
    )
    recent = (
        list(recent_nav_tokens)
        if recent_nav_tokens is not None
        else list(current.recent_nav_tokens)
    )
    pending = (
        list(migration_fields)
        if migration_fields is not None
        else list(current.migration_fields)
    )
    clear_per_flow = (
        clear_clipboard_per_flow
        if clear_clipboard_per_flow is not None
        else current.clear_clipboard_per_flow
    )
    on_top = (
        always_on_top
        if always_on_top is not None
        else current.always_on_top
    )
    full_desktop = (
        image_match_full_desktop
        if image_match_full_desktop is not None
        else current.image_match_full_desktop
    )
    view_mode = _parse_data_view_mode(
        data_view_mode
        if data_view_mode is not None
        else current.data_view_mode
    )
    data_path = _parse_data_file(
        data_file if data_file is not None else current.data_file
    )
    column_widths = normalize_flow_column_widths(
        flow_column_widths
        if flow_column_widths is not None
        else current.flow_column_widths
    )
    if max_skip_count is _UNSET:
        skip_limit = current.max_skip_count
    else:
        skip_limit = normalize_max_skip_count(max_skip_count)
    if scenario_name is _UNSET:
        name = current.scenario_name
    else:
        name = normalize_scenario_name(scenario_name)
    if log_level is _UNSET:
        level = current.log_level
    else:
        level = normalize_log_level(log_level)
    if on_empty_data is _UNSET:
        empty_policy = current.on_empty_data
    else:
        empty_policy = normalize_on_empty_data(on_empty_data)
    user_input_stop = (
        current.stop_on_user_input
        if stop_on_user_input is None
        else bool(stop_on_user_input)
    )
    finish_notify = (
        current.notify_on_finish
        if notify_on_finish is None
        else bool(notify_on_finish)
    )
    if hardware_key_step_delay_ms is _UNSET:
        key_delay = current.hardware_key_step_delay_ms
    else:
        key_delay = normalize_step_delay_ms(hardware_key_step_delay_ms)
    if flow_interval_ms is _UNSET:
        flow_gap = current.flow_interval_ms
    else:
        flow_gap = _parse_command_interval(flow_interval_ms, default=0)
    count = len(commands)
    while len(labels) < count:
        labels.append("")
    while len(controls) < count:
        controls.append(FlowControl())
    while len(pending) < count:
        pending.append("")

    _active = SettingFile(
        data_folder=data_folder,
        data_file=data_path,
        trigger_command=format_hotkey(parse_hotkey(trigger_command)),
        command_interval_ms=max(0, command_interval_ms),
        flow_interval_ms=flow_gap,
        max_skip_count=skip_limit,
        clear_clipboard_per_flow=clear_per_flow,
        always_on_top=on_top,
        image_match_full_desktop=full_desktop,
        data_view_mode=view_mode,
        commands=list(commands),
        flow_labels=labels[:count],
        flow_controls=controls[:count],
        migration_fields=pending[:count],
        image_templates=list(templates),
        image_match_engine=ENGINE_NAME,
        image_default_confidence=default_confidence,
        recent_nav_tokens=recent[:_MAX_RECENT],
        flow_column_widths=column_widths,
        scenario_name=name,
        log_level=level,
        on_empty_data=empty_policy,
        stop_on_user_input=user_input_stop,
        notify_on_finish=finish_notify,
        hardware_key_step_delay_ms=key_delay,
    )
    _write_json(_active)


def scenario_json_text(settings: SettingFile | None = None) -> str:
    """現在の設定を圧縮しない JSON 文字列にする。"""
    current = settings if settings is not None else load_settings()
    return json.dumps(
        _settings_payload(current),
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def validate_scenario_text(text: str) -> tuple[SettingFile | None, str | None]:
    """シナリオ JSON を検証する。失敗時は設定を返さない。"""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None, "JSON として読み取れません。"
    if not isinstance(data, dict):
        return None, "シナリオファイルの形式ではありません。"
    if not any(
        key in data
        for key in (
            "version",
            "flows",
            "trigger_command",
            "image_templates",
            "scenario_name",
        )
    ):
        return None, "シナリオファイルの形式ではありません。"
    if "version" in data and data["version"] is not None:
        raw_version = data["version"]
        if isinstance(raw_version, bool):
            return None, "未対応のシナリオです。"
        try:
            version = int(raw_version)
        except (TypeError, ValueError):
            return None, "version が不正です。"
        if version < 1 or version > CONFIG_VERSION:
            return None, "未対応のシナリオです。"
    if "scenario_name" in data:
        raw_name = data["scenario_name"]
        if not isinstance(raw_name, str) or scenario_name_error(raw_name):
            detail = (
                scenario_name_error(raw_name)
                if isinstance(raw_name, str)
                else "シナリオ名が不正です。"
            )
            return None, detail or "シナリオ名が不正です。"
    flows = data.get("flows", [])
    if not isinstance(flows, list):
        return None, "flows の形式が不正です。"
    for index, flow in enumerate(flows, start=1):
        if not isinstance(flow, dict):
            return None, f"フロー {index} の形式が不正です。"
        command = str(flow.get("command", ""))
        if not command.strip():
            continue
        result = validate_nav_line(upgrade_legacy_notation(command))
        if not result.ok:
            detail = result.error_message or "形式が不正です。"
            return None, f"フロー {index}: {detail}"
    templates = data.get("image_templates", [])
    if not isinstance(templates, list):
        return None, "image_templates の形式が不正です。"
    if len(templates) > MAX_IMAGE_TEMPLATES:
        return None, f"画像テンプレートは最大{MAX_IMAGE_TEMPLATES}件です。"
    seen_ids: set[str] = set()
    for index, item in enumerate(templates, start=1):
        if not isinstance(item, dict):
            return None, f"画像テンプレート {index} の形式が不正です。"
        template_id = str(item.get("id", "")).strip()
        ok, message = validate_template_id(template_id)
        if not ok:
            return None, f"画像テンプレート {index}: {message}"
        if template_id in seen_ids:
            return None, f"画像テンプレート ID {template_id} が重複しています。"
        seen_ids.add(template_id)
        if not isinstance(item.get("data"), str):
            return None, f"画像テンプレート {index} の画像データが不正です。"
    try:
        settings = _settings_from_data(data)
    except (TypeError, ValueError):
        return None, "シナリオファイルの形式ではありません。"
    return settings, None


def replace_settings(settings: SettingFile) -> None:
    """検証済み設定で config.json を上書きする。"""
    global _active
    previous = _active
    _active = settings
    try:
        _write_json(settings)
    except Exception:
        _active = previous
        raise
