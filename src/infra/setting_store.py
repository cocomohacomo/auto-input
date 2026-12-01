"""config.json の読込・保存（v3）。"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from src.domain.empty_data_policy import (
    normalize_on_empty_data,
)
from src.domain.flow_control import (
    FlowControl,
    normalize_max_skip_count,
)
from src.domain.image_template import (
    MAX_IMAGE_TEMPLATES,
    ImageTemplate,
    validate_template_id,
)
from src.domain.nav_parse import (
    upgrade_legacy_notation,
    validate_nav_line,
)
from src.domain.recent_nav import merge_recent_tokens, split_recent_tokens
from src.domain.trigger_parse import format_hotkey, parse_hotkey
from src.paths import config_path
from src.infra.hardware_keyboard import (
    normalize_step_delay_ms,
)
from src.infra.app_log import normalize_log_level
# 互換のため、変換側の公開名もここから import できるようにする。
from src.infra.setting_schema import (  # noqa: F401
    OPTION_FIELDS,
    CONFIG_VERSION,
    DEFAULT_SCENARIO_NAME,
    FLOW_COLUMN_MIN_WIDTH,
    FLOW_COLUMN_NAMES,
    SettingFile,
    _MAX_RECENT,
    _parse_command_interval,
    _parse_data_file,
    _parse_data_view_mode,
    _settings_from_data,
    _settings_payload,
    normalize_data_file_path,
    normalize_flow_column_widths,
    normalize_scenario_name,
    scenario_name_error,
)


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


def consume_load_warning() -> str | None:
    """起動時に一度だけ返す設定読込の警告。"""
    global _load_warning
    message = _load_warning
    _load_warning = None
    return message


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
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass
        raise


def _backup_unreadable_config(path: Path) -> str | None:
    """壊れた config を退避する。既存の .bak は上書きしない。"""
    backup = path.with_name(path.name + ".bak")
    try:
        target = backup if not backup.exists() else path.with_name(
            path.name + ".broken",
        )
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
    try:
        if not json_path.exists():
            return SettingFile(commands=[""])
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
    if not split_recent_tokens(normalized_line):
        return
    settings = load_settings()
    settings.recent_nav_tokens = merge_recent_tokens(
        settings.recent_nav_tokens,
        normalized_line,
        limit=_MAX_RECENT,
    )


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
    options: dict[str, object] | None = None,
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
    # v2.7 の項目は options で渡したものだけ変え、ほかは今の値を引き継ぐ。
    for name in OPTION_FIELDS:
        value = (options or {}).get(name, getattr(current, name))
        setattr(_active, name, list(value) if isinstance(value, list) else value)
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
    commands_for_structure: list[str] = []
    for index, flow in enumerate(flows, start=1):
        if not isinstance(flow, dict):
            return None, f"フロー {index} の形式が不正です。"
        command = str(flow.get("command", ""))
        commands_for_structure.append(upgrade_legacy_notation(command))
        if not command.strip():
            continue
        result = validate_nav_line(commands_for_structure[-1])
        if not result.ok:
            detail = result.error_message or "形式が不正です。"
            return None, f"フロー {index}: {detail}"
    from src.domain.scope import find_invalid_command

    structure = find_invalid_command(commands_for_structure)
    if structure is not None:
        order, result = structure
        detail = result.error_message or "形式が不正です。"
        return None, f"フロー {order}: {detail}"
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
