"""config.json の読込・保存（v3）。"""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.domain.empty_data_policy import (
    normalize_on_empty_data,
)
from src.domain.flow_control import (
    FlowControl,
    normalize_max_skip_count,
)
from src.domain.image_template import (
    MAX_IMAGE_TEMPLATES,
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
from src.infra.background_writer import BackgroundWriter
# 互換のため、変換側の公開名もここから import できるようにする。
from src.infra.setting_schema import (  # noqa: F401
    OPTION_FIELDS,
    CONFIG_VERSION,
    SettingFile,
    _MAX_RECENT,
    _parse_command_interval,
    _parse_data_file,
    _parse_data_view_mode,
    _settings_from_data,
    _settings_payload,
    normalize_flow_column_widths,
    normalize_scenario_name,
    scenario_name_error,
)


_CONFIG_UNREADABLE = (
    "config.json を読めません。ファイルは変更していません。"
)
_CONFIG_WRITE_BLOCKED = (
    "config.json を読めなかったため、上書き保存を停止しています。"
)

class SettingsRepository:
    """設定ファイルと読込状態を所有するリポジトリ。

    path は Path または Path を返す callable。省略時は config_path() を
    遅延評価するため、既存のテストでの config_path patch も維持できる。
    """

    def __init__(self, path: Path | Callable[[], Path] | None = None) -> None:
        if path is None:
            self._path_provider: Callable[[], Path] = lambda: config_path()
        elif callable(path):
            self._path_provider = path
        else:
            self._path_provider = lambda: path
        self._lock = threading.RLock()
        self._active: SettingFile | None = None
        self._load_warning: str | None = None
        self._config_write_blocked = False
        # 画面から使うときだけ有効にする裏の書き込み役（enable_background_writes）。
        self._writer: BackgroundWriter | None = None

    def enable_background_writes(
        self,
        on_error: Callable[[OSError], None] | None = None,
        on_success: Callable[[], None] | None = None,
    ) -> None:
        """以後の書き込みを裏スレッドで行う。

        on_error / on_success は、裏で書き終えたとき裏スレッドから呼ばれる。
        """
        with self._lock:
            if self._writer is not None:
                self._writer.flush()
            self._writer = BackgroundWriter(
                lambda path, text: _atomic_write_text(path, text),
                on_error=on_error,
                on_success=on_success,
                name="config-writer",
            )

    def flush_writes(self, timeout: float | None = None) -> bool:
        """裏で待っている書き込みが終わるまで待つ。終われば True（裏書き込みが無効でも True）。"""
        writer = self._writer
        return True if writer is None else writer.flush(timeout)

    def consume_load_warning(self) -> str | None:
        """起動時に一度だけ返す設定読込の警告。"""
        with self._lock:
            message = self._load_warning
            self._load_warning = None
            return message

    def _write_json(self, settings: SettingFile, *, background: bool = False) -> None:
        """JSON にして書く。文字列化は呼び出し元のスレッドで済ませ、裏へは文字列だけ渡す。

        background=True で裏書き込みが有効なら、頼んですぐ戻る（失敗は on_error へ）。
        それ以外は書き終わるまで待ち、失敗は OSError で返す。
        """
        if self._config_write_blocked:
            raise OSError(_CONFIG_WRITE_BLOCKED)
        payload = _settings_payload(settings)
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        path = self._path_provider()
        writer = self._writer
        if writer is None:
            _atomic_write_text(path, text)
        elif background:
            writer.submit(path, text)
        else:
            # 裏で待っている古い内容より後に書くため、同じ書き込み役に並べて待つ。
            writer.write_now(path, text)

    def _remember_corrupt_config(self, path: Path) -> None:
        """壊れた JSON を退避し、初期設定で続ける。"""
        backed_up = _backup_unreadable_config(path)
        if backed_up is None:
            self._load_warning = (
                "config.json が壊れていたため初期設定で起動しました。"
                "退避コピーは作成できませんでした。"
            )
            return
        self._load_warning = (
            "config.json が壊れていたため初期設定で起動しました。"
            f"元の内容は {backed_up} に退避しています。"
        )

    def _load_from_disk(self) -> SettingFile:
        self._config_write_blocked = False
        json_path = self._path_provider()
        try:
            if not json_path.exists():
                return SettingFile(commands=[""])
            text = json_path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            self._config_write_blocked = True
            self._load_warning = f"{_CONFIG_UNREADABLE} ({exc})"
            return SettingFile(commands=[""])
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            self._remember_corrupt_config(json_path)
            return SettingFile(commands=[""])
        if not isinstance(data, dict):
            self._remember_corrupt_config(json_path)
            return SettingFile(commands=[""])
        return _settings_from_data(data)

    def clear_cache(self) -> None:
        """ファイルを変更せず、インスタンス内の読込状態だけを初期化する。"""
        # 次に読むときに古いファイルを読まないよう、裏で待っている書き込みを先に終える。
        self.flush_writes()
        with self._lock:
            self._active = None
            self._load_warning = None
            self._config_write_blocked = False

    def reset_cache(self, *, delete_file: bool = True) -> None:
        """キャッシュを初期化する。テスト向けの既定動作は従来どおりファイルも削除。

        裏書き込みも終えてから無効に戻す（次のテストへ持ち越さない）。
        """
        with self._lock:
            self.clear_cache()
            self._writer = None
            if delete_file:
                try:
                    path = self._path_provider()
                    if path.exists():
                        path.unlink()
                except OSError:
                    pass

    def _load_active_locked(self) -> SettingFile:
        """Lock 保持中に内部の正本を取得する。"""
        if self._active is None:
            self._active = self._load_from_disk()
        return self._active

    def load_settings(self) -> SettingFile:
        """設定の独立snapshotを返す。返却後の変更はRepositoryへ波及しない。"""
        with self._lock:
            return copy.deepcopy(self._load_active_locked())

    def save_settings(
        self,
        data_folder: str,
        trigger_command: str,
        command_interval_ms: int,
        commands: list[str],
        *,
        options: dict[str, object] | None = None,
        background: bool = False,
        **changes: Any,
    ) -> None:
        """このリポジトリの config.json を UTF-8 で保存する。

        background=True は編集のたびの自動保存用。裏書き込みが有効なら書き込みを頼んで
        すぐ戻り、メモリ上の設定（load_settings が返す内容）は先に新しくする。
        """
        unknown = sorted(set(changes) - set(_FIELD_NORMALIZERS))
        if unknown:
            raise TypeError(
                f"save_settings() got unexpected keyword argument(s): {', '.join(unknown)}"
            )
        with self._lock:
            current = self._load_active_locked()
            values: dict[str, Any] = {}
            for name, normalize in _FIELD_NORMALIZERS.items():
                given = name in changes and not (
                    changes[name] is None and name in _NONE_MEANS_KEEP
                )
                values[name] = normalize(
                    changes[name] if given else getattr(current, name)
                )
            count = len(commands)
            for name, fill in _PER_FLOW_FILL.items():
                items = values[name]
                items.extend(fill() for _ in range(count - len(items)))
                values[name] = items[:count]
            values["recent_nav_tokens"] = values["recent_nav_tokens"][:_MAX_RECENT]

            candidate = SettingFile(
                data_folder=data_folder,
                trigger_command=format_hotkey(parse_hotkey(trigger_command)),
                command_interval_ms=max(0, command_interval_ms),
                commands=list(commands),
                **values,
            )
            for name in OPTION_FIELDS:
                value = (options or {}).get(name, getattr(current, name))
                setattr(
                    candidate,
                    name,
                    list(value) if isinstance(value, list) else value,
                )
            if self._config_write_blocked:
                raise OSError(_CONFIG_WRITE_BLOCKED)
            self._write_json(candidate, background=background)
            self._active = candidate

    def replace_settings(self, settings: SettingFile) -> None:
        """検証済み設定のsnapshotを原子的に置き換える。"""
        candidate = copy.deepcopy(settings)
        with self._lock:
            self._write_json(candidate)
            self._active = candidate

    def get_recent_nav_tokens(self) -> list[str]:
        with self._lock:
            return list(self._load_active_locked().recent_nav_tokens)

    def record_recent_nav_tokens(self, normalized_line: str) -> None:
        if not split_recent_tokens(normalized_line):
            return
        with self._lock:
            settings = self._load_active_locked()
            settings.recent_nav_tokens = merge_recent_tokens(
                settings.recent_nav_tokens,
                normalized_line,
                limit=_MAX_RECENT,
            )


# 既存呼び出し元向けの互換ファサード。可変状態の正本は repository 側に置く。
_default_repository = SettingsRepository()


def consume_load_warning() -> str | None:
    return _default_repository.consume_load_warning()


def atomic_write_text(path: Path, text: str) -> None:
    """同じフォルダの一時ファイルへ書いてから置換する。"""
    _atomic_write_text(path, text)



# 一時ファイルの作成は並行化し、Windowsで競合しやすい最終置換だけを直列化する。
_ATOMIC_REPLACE_LOCK = threading.Lock()


def _replace_atomically_with_retry(temporary: Path, destination: Path) -> None:
    """Windows の一時的な共有違反を限定的に再試行して置換する。"""
    delays = (0.01, 0.02, 0.04, 0.08, 0.16)
    for attempt, delay in enumerate((*delays, None)):
        try:
            with _ATOMIC_REPLACE_LOCK:
                os.replace(temporary, destination)
            return
        except PermissionError as exc:
            # Windows の共有違反・アクセス競合だけを再試行する。
            if getattr(exc, "winerror", None) not in (5, 32) or delay is None:
                raise
            time.sleep(delay)


def _atomic_write_text(path: Path, text: str) -> None:
    """同一ディレクトリの一意な一時ファイルへ書き、閉じてから置換する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        stream = os.fdopen(descriptor, "w", encoding="utf-8")
        descriptor = -1
        with stream:
            stream.write(text)
            stream.flush()
        # Windows では開いたままの一時ファイルを replace できないため、close 後に置換する。
        _replace_atomically_with_retry(temporary, path)
    except BaseException:
        if descriptor >= 0:
            try:
                os.close(descriptor)
            except OSError:
                pass
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def _backup_unreadable_config(path: Path) -> str | None:
    """壊れた config を、既存ファイルを上書きせず退避する。"""
    try:
        source = path.open("rb")
    except OSError:
        return None

    with source:
        index = 0
        while True:
            if index == 0:
                target = path.with_name(path.name + ".bak")
            elif index == 1:
                target = path.with_name(path.name + ".broken")
            else:
                target = path.with_name(f"{path.name}.broken.{index - 1}")
            try:
                fd = os.open(
                    target,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    0o666,
                )
            except FileExistsError:
                index += 1
                continue
            except OSError:
                return None

            try:
                destination = os.fdopen(fd, "wb")
                fd = -1
                with destination:
                    shutil.copyfileobj(source, destination)
                    destination.flush()
                shutil.copystat(path, target)
            except OSError:
                if fd >= 0:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                try:
                    target.unlink()
                except OSError:
                    pass
                return None
            return target.name

def _write_json(settings: SettingFile) -> None:
    _default_repository._write_json(settings)


def _load_from_disk() -> SettingFile:
    return _default_repository._load_from_disk()


def clear_cache() -> None:
    """設定ファイルは残したまま、既定リポジトリのメモリ状態だけを初期化する。"""
    _default_repository.clear_cache()


def reset_cache() -> None:
    """テスト用にキャッシュを初期化し、従来どおり config ファイルも削除する。"""
    _default_repository.reset_cache()


def load_settings() -> SettingFile:
    """config.json を読込む。"""
    return _default_repository.load_settings()


def get_recent_nav_tokens() -> list[str]:
    """最近使用したコマンドトークン。"""
    return _default_repository.get_recent_nav_tokens()


def record_recent_nav_tokens(normalized_line: str) -> None:
    """正規化済み行から最近使用トークンを更新する（メモリのみ）。"""
    _default_repository.record_recent_nav_tokens(normalized_line)


def _clamp_confidence(value: object) -> float:
    return max(0.1, min(1.0, float(value)))  # type: ignore[arg-type]


def _copy_list(value: object) -> list:
    return list(value)  # type: ignore[call-overload]


def _flow_interval(value: object) -> int:
    return _parse_command_interval(value, default=0)


def _identity(value: object) -> object:
    return value


# save_settings で変えられる項目と、その正規化。
# 渡さなかった項目は今の値を引き継ぐ（今の値も同じ正規化を通す）。
# 設定の項目を足すときは、SettingFile とここ（と画面の状態から保存する一覧）に足す。
_FIELD_NORMALIZERS: dict[str, Callable[[object], object]] = {
    "flow_labels": _copy_list,
    "flow_controls": _copy_list,
    "image_templates": _copy_list,
    "image_default_confidence": _clamp_confidence,
    "recent_nav_tokens": _copy_list,
    "migration_fields": _copy_list,
    "clear_clipboard_per_flow": _identity,
    "always_on_top": _identity,
    "image_match_full_desktop": _identity,
    "data_view_mode": _parse_data_view_mode,
    "data_file": _parse_data_file,
    "flow_column_widths": normalize_flow_column_widths,
    "max_skip_count": normalize_max_skip_count,
    "scenario_name": normalize_scenario_name,
    "log_level": normalize_log_level,
    "on_empty_data": normalize_on_empty_data,
    "stop_on_user_input": bool,
    "notify_on_finish": bool,
    "hardware_key_step_delay_ms": normalize_step_delay_ms,
    "flow_interval_ms": _flow_interval,
}
# None を「渡さなかった（今の値を引き継ぐ）」と読む項目。
# max_skip_count などは None に意味がある（上限なし）ので含めない。
_NONE_MEANS_KEEP = frozenset(
    {
        "flow_labels",
        "flow_controls",
        "image_templates",
        "image_default_confidence",
        "recent_nav_tokens",
        "migration_fields",
        "clear_clipboard_per_flow",
        "always_on_top",
        "image_match_full_desktop",
        "data_view_mode",
        "data_file",
        "flow_column_widths",
        "stop_on_user_input",
        "notify_on_finish",
    }
)
# 画面の状態（AppState）に同じ名前で持っていて、そのまま保存する項目。
# data_file（状態では excel_path）と recent_nav_tokens（この部品が持つ）は呼び出し側で足す。
STATE_FIELDS: tuple[str, ...] = tuple(
    name for name in _FIELD_NORMALIZERS if name not in ("data_file", "recent_nav_tokens")
)
# フローごとの一覧（コマンドの数にそろえる）と、足りないときに埋める値。
_PER_FLOW_FILL: dict[str, Callable[[], object]] = {
    "flow_labels": str,
    "flow_controls": FlowControl,
    "migration_fields": str,
}


def save_settings(
    data_folder: str,
    trigger_command: str,
    command_interval_ms: int,
    commands: list[str],
    *,
    options: dict[str, object] | None = None,
    background: bool = False,
    **changes: Any,
) -> None:
    """既定リポジトリへの互換ファサード。"""
    _default_repository.save_settings(
        data_folder,
        trigger_command,
        command_interval_ms,
        commands,
        options=options,
        background=background,
        **changes,
    )


def enable_background_writes(
    on_error: Callable[[OSError], None] | None = None,
    on_success: Callable[[], None] | None = None,
) -> None:
    """既定リポジトリの書き込みを裏スレッドで行う（画面から使うとき）。"""
    _default_repository.enable_background_writes(on_error, on_success)


def flush_writes(timeout: float | None = None) -> bool:
    """既定リポジトリの裏書き込みが終わるまで待つ。"""
    return _default_repository.flush_writes(timeout)


def scenario_json_text(settings: SettingFile | None = None) -> str:
    """現在の設定を圧縮しない JSON 文字列にする。"""
    current = settings if settings is not None else load_settings()
    return json.dumps(
        _settings_payload(current),
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def validate_scenario_text(text: str) -> tuple[SettingFile | None, str | None]:
    """シナリオ JSON を検証する。失敗時は設定を返さない。

    形式 → 版番号 → シナリオ名 → フロー → 画像テンプレート の順に確かめ、最初の誤りを返す。
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None, "JSON として読み取れません。"
    if not isinstance(data, dict):
        return None, "シナリオファイルの形式ではありません。"
    for check in (
        _scenario_shape_error,
        _scenario_version_error,
        _scenario_name_field_error,
        _scenario_flows_error,
        _scenario_templates_error,
    ):
        error = check(data)
        if error:
            return None, error
    try:
        settings = _settings_from_data(data)
    except (TypeError, ValueError):
        return None, "シナリオファイルの形式ではありません。"
    return settings, None


_SCENARIO_KEYS = ("version", "flows", "trigger_command", "image_templates", "scenario_name")


def _scenario_shape_error(data: dict) -> str | None:
    """シナリオらしい項目が 1 つも無ければ誤り。"""
    if not any(key in data for key in _SCENARIO_KEYS):
        return "シナリオファイルの形式ではありません。"
    return None


def _scenario_version_error(data: dict) -> str | None:
    if "version" not in data or data["version"] is None:
        return None
    raw_version = data["version"]
    if isinstance(raw_version, bool):
        return "未対応のシナリオです。"
    try:
        version = int(raw_version)
    except (TypeError, ValueError):
        return "version が不正です。"
    if version < 1 or version > CONFIG_VERSION:
        return "未対応のシナリオです。"
    return None


def _scenario_name_field_error(data: dict) -> str | None:
    if "scenario_name" not in data:
        return None
    raw_name = data["scenario_name"]
    if not isinstance(raw_name, str):
        return "シナリオ名が不正です。"
    if scenario_name_error(raw_name):
        return scenario_name_error(raw_name) or "シナリオ名が不正です。"
    return None


def _scenario_flows_error(data: dict) -> str | None:
    """各フローの形式と書き方、フローをまたぐ構造（ループの対応など）。"""
    flows = data.get("flows", [])
    if not isinstance(flows, list):
        return "flows の形式が不正です。"
    commands_for_structure: list[str] = []
    for index, flow in enumerate(flows, start=1):
        if not isinstance(flow, dict):
            return f"フロー {index} の形式が不正です。"
        command = str(flow.get("command", ""))
        commands_for_structure.append(upgrade_legacy_notation(command))
        if not command.strip():
            continue
        result = validate_nav_line(commands_for_structure[-1])
        if not result.ok:
            detail = result.error_message or "形式が不正です。"
            return f"フロー {index}: {detail}"
    from src.domain.scope import find_invalid_command

    structure = find_invalid_command(commands_for_structure)
    if structure is not None:
        order, result = structure
        detail = result.error_message or "形式が不正です。"
        return f"フロー {order}: {detail}"
    return None


def _scenario_templates_error(data: dict) -> str | None:
    """画像テンプレートの数・ID（重複を含む）・画像データ。"""
    templates = data.get("image_templates", [])
    if not isinstance(templates, list):
        return "image_templates の形式が不正です。"
    if len(templates) > MAX_IMAGE_TEMPLATES:
        return f"画像テンプレートは最大{MAX_IMAGE_TEMPLATES}件です。"
    seen_ids: set[str] = set()
    for index, item in enumerate(templates, start=1):
        if not isinstance(item, dict):
            return f"画像テンプレート {index} の形式が不正です。"
        template_id = str(item.get("id", "")).strip()
        ok, message = validate_template_id(template_id)
        if not ok:
            return f"画像テンプレート {index}: {message}"
        if template_id in seen_ids:
            return f"画像テンプレート ID {template_id} が重複しています。"
        seen_ids.add(template_id)
        if not isinstance(item.get("data"), str):
            return f"画像テンプレート {index} の画像データが不正です。"
    return None


def replace_settings(settings: SettingFile) -> None:
    """既定リポジトリへの互換ファサード。"""
    _default_repository.replace_settings(settings)
