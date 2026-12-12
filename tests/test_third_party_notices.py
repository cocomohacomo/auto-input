"""THIRD_PARTY_NOTICES.txt が、exe に同梱する部品と版を漏れなく表示していること。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import build_exe

ROOT = Path(__file__).resolve().parents[1]
NOTICES = ROOT / "THIRD_PARTY_NOTICES.txt"


def _load_tool():
    spec = importlib.util.spec_from_file_location("make_notices", ROOT / "tools" / "make_notices.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["make_notices"] = module
    spec.loader.exec_module(module)
    return module


def test_notices_cover_every_bundled_package_at_the_pinned_version():
    tool = _load_tool()
    text = NOTICES.read_text(encoding="utf-8")
    pins = tool.pinned_versions()
    for package in tool.PACKAGES:
        version = pins.get(package.dist.casefold())
        heading = f"{package.title} {version}" if version else package.title
        assert heading in text, f"{heading} の表示がありません（tools/make_notices.py で作り直す）"
    for title in ("Python", "Tcl 8.6", "Tk 8.6"):
        assert title in text



def test_pinned_versions_ignores_pep508_environment_markers(tmp_path, monkeypatch):
    tool = _load_tool()
    runtime = tmp_path / "requirements.lock"
    build = tmp_path / "requirements-build.txt"
    runtime.write_text(
        'pyvda==0.5.0; sys_platform == "win32"\\n'
        "numpy==2.4.2\\n",
        encoding="utf-8",
    )
    build.write_text("pyinstaller==6.22.3\\n", encoding="utf-8")
    monkeypatch.setattr(tool, "LOCK", runtime)
    monkeypatch.setattr(tool, "BUILD_REQUIREMENTS", build)

    assert tool.pinned_versions() == {
        "pyvda": "0.5.0",
        "numpy": "2.4.2",
        "pyinstaller": "6.22.3",
    }

def test_every_locked_runtime_package_is_listed():
    tool = _load_tool()
    listed = {package.dist.casefold() for package in tool.PACKAGES}
    for name in tool.pinned_versions():
        assert name in listed, f"{name} を tools/make_notices.py の PACKAGES に追加する"


def test_notices_are_shipped_next_to_the_exe():
    assert "THIRD_PARTY_NOTICES.txt" in build_exe.SIDECARS
    assert (ROOT / "dist" / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8") == NOTICES.read_text(
        encoding="utf-8"
    )


def test_vendored_tcl_tk_terms_exist():
    for name in ("tcl", "tk"):
        assert (ROOT / "tools" / "notices" / f"{name}.license.terms").is_file()
