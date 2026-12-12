"""Distribution guide generation and packaging contract tests."""
from __future__ import annotations

import importlib.util
import re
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


def _normalize_html_layout(source: str) -> str:
    """Ignore formatting-only whitespace between HTML tags."""
    source = source.replace("\\r\\n", "\\n")
    return re.sub(r">\\s+<", "><", source).strip()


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

    checked_in_guide = (ROOT / "docs" / "USER_GUIDE.html").read_text(encoding="utf-8")
    generated_guide = _load_generator().build_html()
    # The checked-in artifact may be formatted by an HTML formatter. Compare
    # markup/content while ignoring whitespace only between adjacent tags;
    # preserve all whitespace inside text and preformatted command examples.
    assert _normalize_html_layout(checked_in_guide) == _normalize_html_layout(generated_guide)
