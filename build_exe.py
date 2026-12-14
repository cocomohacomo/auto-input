"""最新ソースから Auto-Input.exe をビルドし、同梱ドキュメントを揃える。

製品版は src.paths.APP_VERSION。config.json は dist へコピーしない。

使い方:
    python build_exe.py              いまの Python 環境でビルドする
    python build_exe.py --clean-env  専用の仮想環境（.venv-build）を作ってビルドする（推奨）

ビルド環境にアプリが使わないパッケージがあると、PyInstaller のフックや間接 import で
exe に同梱されてしまう（docs/CODE_REVIEW.md R-02 / R-39）。--clean-env は
requirements-build.txt だけを入れた環境でビルドするので、それが起きない。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
SPEC = ROOT / "Auto-Input.spec"
# THIRD_PARTY_NOTICES.txt は exe に含まれる第三者ソフトウェアのライセンス表示（tools/make_notices.py で作る）。
# SPEC.md は開発者向けの仕様書なので配布物に含めない。
SIDECARS = ("THIRD_PARTY_NOTICES.txt",)
ICON = ROOT / "assets" / "app.ico"
ICON_SCRIPT = ROOT / "tools" / "make_icon.py"
BUILD_VENV = ROOT / ".venv-build"
BUILD_REQUIREMENTS = ROOT / "requirements-build.txt"
PINNED_PIP_VERSION = "26.3.1"


def _configure_console_output() -> None:
    """Windows の cp1252 等で日本語の進捗表示がビルドを失敗させないようにする。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, OSError, ValueError):
            # IDE / test runner が差し替えた stream は変更できない場合がある。
            pass

# 入っていると exe が大きくなる、アプリが使わないパッケージ（spec の excludes と同じ考え方）。
UNWANTED_PACKAGES = (
    "opencv-python-headless",
    "opencv-python",
    "lxml",
    "pythonnet",
    "beautifulsoup4",
    "PyYAML",
    "cffi",
    "psutil",
    "cryptography",
    "pytest",
    "ipython",
)


def _venv_python(path: Path) -> Path:
    if sys.platform == "win32":
        return path / "Scripts" / "python.exe"
    return path / "bin" / "python"


def prepare_clean_env(path: Path = BUILD_VENV) -> Path:
    """ビルド専用の仮想環境を用意し、その python のパスを返す。"""
    # 毎回venvを再作成する。既存環境を再利用すると、requirements-build.txtから
    # 削除された古いパッケージが残り、manifestと実際のビルド入力が一致しなくなる。
    print(f"Recreating isolated build environment: {path}")
    venv.EnvBuilder(with_pip=True, clear=True).create(path)
    python = _venv_python(path)
    pip_cmd = [
        str(python), "-m", "pip", "install", "--disable-pip-version-check",
        f"pip=={PINNED_PIP_VERSION}",
    ]
    print(" ".join(pip_cmd))
    subprocess.run(pip_cmd, cwd=ROOT, check=True)
    cmd = [
        str(python), "-m", "pip", "install", "--disable-pip-version-check",
        "-r", str(BUILD_REQUIREMENTS),
    ]
    print(" ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)
    return python


def installed_unwanted(python: Path | str) -> list[str]:
    """ビルド環境に入っている、exe に入れたくないパッケージ名。"""
    completed = subprocess.run(
        [str(python), "-m", "pip", "list", "--format=freeze"],
        capture_output=True,
        text=True,
        check=False,
    )
    names = {
        line.split("==", 1)[0].strip().casefold()
        for line in completed.stdout.splitlines()
        if line.strip()
    }
    return [name for name in UNWANTED_PACKAGES if name.casefold() in names]


def build(python: Path | str) -> int:
    """PyInstaller を実行し、ガイド類を dist へコピーする。"""
    if not SPEC.is_file():
        print(f"spec がありません: {SPEC}", file=sys.stderr)
        return 1
    if not ICON.is_file():
        # アイコンが無いと spec の icon / datas でビルドが失敗するので、先に作る。
        print(f"アイコンを作ります: {ICON}")
        made = subprocess.run([str(python), str(ICON_SCRIPT)], cwd=ROOT, check=False)
        if made.returncode != 0 or not ICON.is_file():
            print("アイコンを作れませんでした（tools/make_icon.py）", file=sys.stderr)
            return made.returncode or 1
    unwanted = installed_unwanted(python)
    if unwanted:
        print(
            "警告: ビルド環境にアプリが使わないパッケージがあります: "
            + ", ".join(unwanted)
            + "（spec の excludes で除外しますが、--clean-env でのビルドを推奨します）",
            file=sys.stderr,
        )
    cmd = [
        str(python),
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
    for obsolete in ("readme.txt", "user_guide_commands.txt", "SPEC.md", "build-manifest.json"):
        (DIST / obsolete).unlink(missing_ok=True)
    for name in SIDECARS:
        src = ROOT / name
        if not src.is_file():
            print(f"警告: {name} がありません", file=sys.stderr)
            continue
        dest = DIST / name
        shutil.copy2(src, dest)
        print(f"copied {name} -> {dest}")
    guide_cmd = [str(python), str(ROOT / "tools" / "build_user_guide.py")]
    guide_result = subprocess.run(guide_cmd, cwd=ROOT, check=False)
    if guide_result.returncode != 0 or not (DIST / "README.html").is_file():
        print("エラー: 配布用 HTML ガイドを生成できませんでした", file=sys.stderr)
        return guide_result.returncode or 1
    manifest_cmd = [str(python), str(ROOT / "tools" / "write_build_manifest.py")]
    print(" ".join(manifest_cmd))
    manifest_result = subprocess.run(manifest_cmd, cwd=ROOT, check=False)
    if manifest_result.returncode != 0:
        print("エラー: ビルドmanifestを作成できませんでした", file=sys.stderr)
        return manifest_result.returncode
    exe = DIST / "Auto-Input.exe"
    if exe.is_file():
        size_mb = exe.stat().st_size / 1_000_000
        print(f"exe: {exe} ({exe.stat().st_size} bytes, {size_mb:.1f} MB)")
    else:
        print("警告: Auto-Input.exe が見つかりません", file=sys.stderr)
        return 1
    return self_check(exe)


def self_check(exe: Path) -> int:
    """できた exe で主要な部品が動くかを確かめる（Windows だけ）。

    ビルドは成功しても、PyInstaller と numpy などの組み合わせが合わないと起動時に import で落ちる
    （PyInstaller 6.11.1 と numpy 2.4 で発生）。画面は開かない。
    """
    if sys.platform != "win32":
        return 0
    print(f"{exe.name} --self-check")
    completed = subprocess.run([str(exe), "--self-check"], cwd=ROOT, check=False, timeout=120)
    if completed.returncode != 0:
        print(
            "エラー: できた exe で部品の確認に失敗しました（numpy・Pillow などを読み込めない）。"
            "requirements-build.txt の PyInstaller の版と、依存の組み合わせを確かめてください。",
            file=sys.stderr,
        )
        return completed.returncode
    print("部品の確認: OK")
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_console_output()
    parser = argparse.ArgumentParser(description="Auto-Input.exe をビルドする")
    parser.add_argument(
        "--clean-env",
        action="store_true",
        help="専用の仮想環境（.venv-build）を用意してビルドする（推奨）",
    )
    args = parser.parse_args(argv)
    python: Path | str = sys.executable
    if args.clean_env:
        python = prepare_clean_env()
    return build(python)


if __name__ == "__main__":
    raise SystemExit(main())
