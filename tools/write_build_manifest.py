"""ビルド環境の追跡情報をJSON manifestとして出力する。

Manifestは再現ビルドの入力条件を記録するもので、bit-for-bit再現性を保証しない。
時刻や絶対パスは含めず、同一条件の比較を容易にする。
"""
from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
# 開発・CI 用の追跡情報なので、配布フォルダ（dist/）ではなくビルド作業フォルダに出す。
OUTPUT = ROOT / "build" / "build-manifest.json"
LOCK_FILES = ("requirements.lock", "requirements-build.txt")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _commit(root: Path) -> str | None:
    try:
        value = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return value or None


def create_manifest(root: Path = ROOT) -> dict[str, Any]:
    """現在のビルド環境と依存lockの識別情報を返す。"""
    dependencies = sorted(
        (
            {"name": dist.metadata["Name"], "version": dist.version}
            for dist in metadata.distributions()
            if dist.metadata.get("Name")
        ),
        key=lambda item: (item["name"].casefold(), item["version"]),
    )
    missing_locks = [name for name in LOCK_FILES if not (root / name).is_file()]
    if missing_locks:
        raise FileNotFoundError(
            "required build lockfile(s) missing: " + ", ".join(missing_locks)
        )
    locks = {name: _sha256(root / name) for name in LOCK_FILES}
    try:
        pip_version = metadata.version("pip")
    except metadata.PackageNotFoundError:
        pip_version = None
    return {
        "schema_version": 1,
        "source_commit": _commit(root),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
        },
        "pip_version": pip_version,
        "lockfiles": locks,
        "installed_packages": dependencies,
        "reproducibility": {
            "dependency_inputs_recorded": True,
            "bit_for_bit_binary_reproducibility_claimed": False,
        },
    }


def write_manifest(output: Path, root: Path = ROOT) -> dict[str, Any]:
    """Manifestを書き込み、作成した内容を返す。"""
    manifest = create_manifest(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> int:
    output = OUTPUT
    manifest = write_manifest(output)
    print(f"build manifest: {output} (schema {manifest['schema_version']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
