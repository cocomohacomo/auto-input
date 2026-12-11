"""アプリ本体フォルダと、設定・ログを置くフォルダの解決。

設定（config.json）・実行ログ（Auto-Input.log）・エラー時の画面（errors フォルダ）は
「データフォルダ」に置く:
  - 既定: exe（開発時は main.py）と同じフォルダ
  - そのフォルダに書き込めないとき（Program Files など）: %APPDATA%\\Auto-Input
  - AUTO_INPUT_DATA_DIR が指定されていれば、そのフォルダ
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

APP_NAME = "Auto-Input"
# データフォルダを移すときに写すファイル。
DATA_FILES = ("config.json",)

# 製品／リリース版。config.json のスキーマ version（3）とは別。
APP_VERSION = "2.9.0"


def app_dir() -> Path:
    """exe または main.py と同階層のディレクトリを返す。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parents[1]


def resource_path(relative: str) -> Path:
    """同梱した資源（アイコンなど）のパス。exe では展開先（_MEIPASS）、開発時はリポジトリ直下。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parents[1] / relative


def _roaming_dir() -> Path | None:
    appdata = os.environ.get("APPDATA", "").strip()
    if not appdata:
        return None
    return Path(appdata) / APP_NAME


# フォルダ → 書き込めるか。起動中に置き場所が変わらないよう、1 度調べたら覚えておく。
_writable_cache: dict[Path, bool] = {}


def is_writable_dir(folder: Path) -> bool:
    """folder にファイルを作れるか。実際に小さなファイルを作って消して確かめる。

    Windows では os.access が ACL を見ないため、試し書きで判定する。
    """
    cached = _writable_cache.get(folder)
    if cached is not None:
        return cached
    probe: Path | None = None
    fd: int | None = None
    try:
        fd, probe_name = tempfile.mkstemp(prefix=".auto-input-write-test-", dir=folder)
        probe = Path(probe_name)
        os.close(fd)
        fd = None
        ok = True
    except OSError:
        ok = False
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    finally:
        if probe is not None:
            try:
                probe.unlink()
            except OSError:
                # 作成できた事実と後始末の成否は分ける。削除不能でも起動判定は妨げない。
                pass
    _writable_cache[folder] = ok
    return ok


def data_dir() -> Path:
    """設定・ログ・エラー画面を置くフォルダ（作成はしない）。

    既定は exe と同じフォルダ。書き込めなければ %APPDATA%\\Auto-Input に切り替える。
    """
    override = os.environ.get("AUTO_INPUT_DATA_DIR", "").strip()
    if override:
        return Path(override)
    home = app_dir()
    if is_writable_dir(home):
        return home
    return _roaming_dir() or home


def config_path() -> Path:
    """config.json のフルパス。"""
    return data_dir() / "config.json"


def migrate_legacy_data() -> list[str]:
    """もう一方の置き場所にある config.json を、データフォルダにまだ無ければ写す。

    - exe の隣に書き込めず %APPDATA% を使うとき: exe の隣の config.json を写す
    - exe の隣を使うとき: %APPDATA%\\Auto-Input の config.json（以前そこを使っていた場合）を写す
    元のファイルは消さない。写したファイル名を返す。写せなかったときは何もしない
    （起動は続け、データフォルダ側で初期設定から始まる）。
    """
    target = data_dir()
    home = app_dir()
    source = _roaming_dir() if target == home else home
    if source is None or source == target:
        return []
    copied: list[str] = []
    for name in DATA_FILES:
        old = source / name
        new = target / name
        try:
            if new.exists() or not old.is_file():
                continue
            target.mkdir(parents=True, exist_ok=True)
            fd, temporary_name = tempfile.mkstemp(
                prefix=f".{name}.",
                suffix=".migration.tmp",
                dir=target,
            )
            os.close(fd)
            temporary = Path(temporary_name)
            try:
                shutil.copy2(old, temporary)
                # コピー内容を検証し、完成した一時ファイルだけを公開する。
                with temporary.open("r+b") as handle:
                    handle.flush()
                    os.fsync(handle.fileno())
                if old.stat().st_size != temporary.stat().st_size:
                    raise OSError("migration size verification failed")
                if _sha256_file(old) != _sha256_file(temporary):
                    raise OSError("migration content verification failed")
                # hard link は宛先が既に作られていた場合に上書きしない。
                os.link(temporary, new)
            finally:
                try:
                    temporary.unlink()
                except FileNotFoundError:
                    pass
        except OSError:
            continue
        copied.append(name)
    return copied


def _sha256_file(path: Path) -> str:
    """移行元と一時コピーの内容一致をストリーム単位で確認する。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
