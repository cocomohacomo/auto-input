"""最新ソースから Auto-Input.exe をビルドし、同梱ドキュメントを揃える。

製品版は src.paths.APP_VERSION（現行 2.6）。config.json は dist へコピーしない。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
SPEC = ROOT / "Auto-Input.spec"
SIDECARS = ("readme.txt", "SPEC.md", "user_guide_commands.txt")


def main() -> int:
    """PyInstaller 実行後、ガイド類を dist へコピーする。"""
    if not SPEC.is_file():
        print(f"spec がありません: {SPEC}", file=sys.stderr)
        return 1
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        str(SPEC),
    ]
    print(" ".join(cmd))
    completed = subprocess.run(cmd, cwd=ROOT, check=False)
    if completed.returncode != 0:
        return completed.returncode
    DIST.mkdir(parents=True, exist_ok=True)
    for name in SIDECARS:
        src = ROOT / name
        if not src.is_file():
            print(f"警告: {name} がありません", file=sys.stderr)
            continue
        dest = DIST / name
        shutil.copy2(src, dest)
        print(f"copied {name} -> {dest}")
    exe = DIST / "Auto-Input.exe"
    if exe.is_file():
        print(f"exe: {exe} ({exe.stat().st_size} bytes)")
    else:
        print("警告: Auto-Input.exe が見つかりません", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
