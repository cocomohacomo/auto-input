"""exe に同梱する第三者ソフトウェアのライセンス表示（THIRD_PARTY_NOTICES.txt）を作る。

    python tools/make_notices.py [--wheels DIR] [--output PATH]

ライセンス本文は手で書かず、各パッケージの配布物（dist-info のライセンスファイル）から写す。
探す順番:
  1. --wheels で渡したフォルダの .whl（Windows 用の wheel を pip download して使う。
     numpy の LICENSE.txt は Windows 版にだけ OpenBLAS などの同梱 DLL の表示が入る）
  2. いまの Python 環境に入っているパッケージ
Python 本体は sys.base_prefix の LICENSE.txt、Tcl/Tk は tools/notices/ の写しを使う。

同梱物が変わったら（requirements.lock を更新したら）作り直してコミットする。
tests/test_third_party_notices.py が、同梱パッケージと版が揃っているかを確かめる。
"""

from __future__ import annotations

import argparse
import importlib.metadata as metadata
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "THIRD_PARTY_NOTICES.txt"
VENDORED = ROOT / "tools" / "notices"
LOCK = ROOT / "requirements.lock"
BUILD_REQUIREMENTS = ROOT / "requirements-build.txt"

_LICENSE_NAME = re.compile(r"(licen[cs]e|copying|notice|authors)", re.IGNORECASE)


@dataclass(frozen=True)
class Package:
    dist: str  # 配布名（pip の名前）
    title: str  # 表示名
    url: str
    note: str = ""


# exe に入るもの。pywin32 は spec の excludes で外しているので入らない。
PACKAGES: tuple[Package, ...] = (
    Package("numpy", "NumPy", "https://numpy.org/",
            "OpenBLAS・LAPACK・GCC ランタイムなど、numpy に同梱された部品の表示を含みます。"),
    Package("pillow", "Pillow", "https://python-pillow.org/"),
    Package("openpyxl", "openpyxl", "https://foss.heptapod.net/openpyxl/openpyxl"),
    Package("et-xmlfile", "et_xmlfile", "https://foss.heptapod.net/openpyxl/et_xmlfile"),
    Package("xlrd", "xlrd", "https://github.com/python-excel/xlrd"),
    Package("tksheet", "tksheet", "https://github.com/ragardner/tksheet"),
    Package("pyvda", "pyvda", "https://github.com/mrob95/pyvda"),
    Package("comtypes", "comtypes", "https://github.com/enthought/comtypes"),
    Package("pyinstaller", "PyInstaller（ブートローダー）", "https://pyinstaller.org/",
            "exe の起動部分（ブートローダー）は、PyInstaller のライセンスの例外条項により、"
            "本ソフトウェアの配布条件に制約を加えません。"),
)


def pinned_versions() -> dict[str, str]:
    """requirements.lock と requirements-build.txt の固定版（配布名は小文字）。"""
    pins: dict[str, str] = {}
    for path in (LOCK, BUILD_REQUIREMENTS):
        for line in path.read_text(encoding="utf-8").splitlines():
            # PEP 508 environment markers (for example, "; sys_platform == \"win32\"")
            # constrain installation but are not part of the distribution version.
            requirement = line.split("#", 1)[0].split(";", 1)[0].strip()
            if "==" in requirement:
                name, version = requirement.split("==", 1)
                pins[name.strip().casefold()] = version.strip()
    return pins


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).casefold()


def _from_wheel(wheel_dir: Path, dist: str) -> tuple[str, list[tuple[str, str]]] | None:
    for wheel in sorted(wheel_dir.glob("*.whl")):
        name, version = wheel.name.split("-")[:2]
        if _normalize(name) != _normalize(dist):
            continue
        texts: list[tuple[str, str]] = []
        with zipfile.ZipFile(wheel) as archive:
            for member in sorted(archive.namelist()):
                head = member.split("/", 1)[0]
                if not head.endswith(".dist-info") or member.endswith("/"):
                    continue
                if _LICENSE_NAME.search(member.rsplit("/", 1)[-1]):
                    texts.append((member, archive.read(member).decode("utf-8", "replace")))
        return version, texts
    return None


def _from_installed(dist: str) -> tuple[str, list[tuple[str, str]]] | None:
    try:
        distribution = metadata.distribution(dist)
    except metadata.PackageNotFoundError:
        return None
    texts: list[tuple[str, str]] = []
    for file in distribution.files or ():
        text = str(file)
        if ".dist-info/" not in text.replace("\\", "/"):
            continue
        if _LICENSE_NAME.search(file.name):
            content = file.read_text(encoding="utf-8")
            if content is not None:
                texts.append((text, content))
    return distribution.version, sorted(texts)


def _python_license() -> str | None:
    candidates = [
        Path(sys.base_prefix) / "LICENSE.txt",
        Path(sys.base_prefix) / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "LICENSE.txt",
        Path("/usr/lib") / f"python{sys.version_info.major}.{sys.version_info.minor}" / "LICENSE.txt",
    ]
    for path in candidates:
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")
    return None


def _section(title: str, version: str, url: str, note: str, texts: list[tuple[str, str]]) -> str:
    rule = "=" * 78
    lines = [rule, f"{title} {version}".rstrip(), url]
    if note:
        lines.append(note)
    lines.append(rule)
    for name, text in texts:
        lines.append("")
        lines.append(f"--- {name} ---")
        lines.append(text.rstrip())
    lines.append("")
    return "\n".join(lines)


HEADER = """\
Auto-Input 第三者ソフトウェアのライセンス表示
==============================================

Auto-Input.exe には、以下の第三者ソフトウェアが含まれています。
各ソフトウェアの著作権は、それぞれの著作権者に帰属します。
以下は各ソフトウェアの配布物に含まれるライセンス文書の写しです
（tools/make_notices.py で作成）。

"""


def build_notices(wheel_dir: Path | None = None) -> str:
    """ライセンス表示の全文を返す。見つからない部品があれば LookupError。"""
    pins = pinned_versions()
    parts = [HEADER]
    missing: list[str] = []

    python_text = _python_license()
    if python_text is None:
        missing.append("Python")
    else:
        parts.append(_section(
            "Python", f"{sys.version_info.major}.{sys.version_info.minor}", "https://www.python.org/",
            "Python 本体と、その実行に必要なライブラリを含みます。", [("LICENSE.txt", python_text)],
        ))
    for name, title in (("tcl", "Tcl"), ("tk", "Tk")):
        path = VENDORED / f"{name}.license.terms"
        if not path.is_file():
            missing.append(title)
            continue
        parts.append(_section(
            title, "8.6", "https://www.tcl-lang.org/", "画面表示（tkinter）に使っています。",
            [("license.terms", path.read_text(encoding="utf-8"))],
        ))

    for package in PACKAGES:
        found = _from_wheel(wheel_dir, package.dist) if wheel_dir else None
        if found is None:
            found = _from_installed(package.dist)
        if found is None or not found[1]:
            missing.append(package.dist)
            continue
        version, texts = found
        pinned = pins.get(package.dist.casefold())
        if pinned and pinned != version:
            raise LookupError(f"{package.dist}: 固定版 {pinned} と違う版 {version} のライセンスを読もうとしました")
        parts.append(_section(package.title, version, package.url, package.note, texts))

    if missing:
        raise LookupError("ライセンス文書が見つかりません: " + ", ".join(missing))
    return "\n".join(parts).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="THIRD_PARTY_NOTICES.txt を作る")
    parser.add_argument("--wheels", type=Path, help="Windows 用 wheel を置いたフォルダ（pip download で用意）")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)
    try:
        text = build_notices(args.wheels)
    except LookupError as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1
    args.output.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {args.output} ({len(text)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
