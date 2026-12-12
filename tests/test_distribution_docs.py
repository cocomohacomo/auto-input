"""Distribution guide generation and packaging contract tests."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import build_exe

ROOT = Path(__file__).resolve().parents[1]


def _load_generator():
    spec = importlib.util.spec_from_file_location(
        "build_user_guide", ROOT / "tools" / "build_user_guide.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_unified_guide_is_generated_from_both_authoring_sources():
    generator = _load_generator()
    html = generator.build_html()
    assert '<html lang="ja">' in html
    assert "画面・設定" in html
    assert "コマンドの使い方" in html
    assert "目次" in html
    assert 'href="#guide-' in html
    assert 'href="#cmd-' in html


def test_packaging_ships_only_one_user_guide_html():
    assert "readme.txt" not in build_exe.SIDECARS
    assert "user_guide_commands.txt" not in build_exe.SIDECARS
    source = (ROOT / "build_exe.py").read_text(encoding="utf-8")
    # Check the platform-independent Path composition used by the build step,
    # rather than requiring a POSIX-style path literal in Windows code.
    assert 'ROOT / "tools" / "build_user_guide.py"' in source
    assert "README.html" in source
    assert not (ROOT / "dist" / "readme.txt").exists()
    assert not (ROOT / "dist" / "user_guide_commands.txt").exists()
    assert (ROOT / "docs" / "USER_GUIDE.html").read_text(encoding="utf-8") == _load_generator().build_html()
