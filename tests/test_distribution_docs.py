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
    source = source.replace("\r\n", "\n")
    return re.sub(r">\s+<", "><", source).strip()


def test_unified_guide_is_generated_from_both_authoring_sources():
    generator = _load_generator()
    html = generator.build_html()
    assert '<html lang="ja">' in html
    assert "目次" in html
    # 両方の原稿の章が入る（readme.txt の「画面と操作」、user_guide_commands.txt の「キー」）
    assert ">4. 画面と操作</h3>" in html or "画面と操作</h3>" in html
    assert "キー</h3>" in html


def test_chapters_are_grouped_into_the_listed_parts():
    generator = _load_generator()
    parts = generator.collect_chapters()
    assert [title for title, _lead, _chapters in parts] == [title for title, _lead, _ids in generator.PARTS]
    numbers = [chapter.number for _t, _l, chapters in parts for chapter in chapters]
    assert numbers == list(range(1, len(numbers) + 1)), "章番号は通し番号"
    for _title, _lead, chapters in parts:
        assert chapters, "空の分類が無い"


def test_chapter_titles_come_from_the_banner_not_the_first_body_line():
    """以前は ===== の 2 本目で見出しが本文の 1 行目に置き換わっていた。"""
    generator = _load_generator()
    titles = {chapter.title for _t, _l, chapters in generator.collect_chapters() for chapter in chapters}
    assert "基本的な使い方" in titles
    assert "1. Auto-Input.exe を起動する。" not in titles
    html = generator.build_html()
    body_start = "Auto-Input.exe を起動する。"
    assert f"<h3>{body_start}" not in html and f"{body_start}</h3>" not in html
    assert body_start in html, "本文の 1 行目が消えない"


def test_subheadings_become_headings_and_anchors_are_unique():
    generator = _load_generator()
    html = generator.build_html()
    assert "<h4" in html
    # ■ / 【】だけの行は見出しになり、本文には残らない（文中の「■ 記録終了」などは残る）
    pre_text = "\n".join(re.findall(r"<pre>(.*?)</pre>", html, flags=re.S))
    assert not re.search(r"(?m)^\s*■", pre_text)
    assert not re.search(r"(?m)^\s*【[^】]+】\s*$", pre_text)
    anchors = re.findall(r'id="([^"]+)"', html)
    assert len(anchors) == len(set(anchors))
    for target in re.findall(r'href="#([^"]+)"', html):
        assert target in anchors, target


def test_every_chapter_reference_points_to_a_chapter():
    """本文の「…」の章 と「このガイドの見方」の章名は、実在する章を指す。"""
    generator = _load_generator()
    titles = {chapter.title for _t, _l, chapters in generator.collect_chapters() for chapter in chapters}
    texts = [path.read_text(encoding="utf-8") for path in generator.SOURCES.values()]
    referenced = {ref for text in texts for ref in re.findall(r"「([^「」]+)」の章", text)}
    guide_map = texts[0].split("【このガイドの見方】", 1)[1].split("【", 1)[0]
    referenced |= set(re.findall(r"「([^「」]+)」", guide_map))
    assert referenced, "参照が見つからない（原稿の形が変わった）"
    assert referenced <= titles, sorted(referenced - titles)


def test_unshipped_source_files_are_not_referenced():
    html = _load_generator().build_html()
    assert "readme.txt" not in html
    assert "user_guide_commands.txt" not in html


def test_unplaced_or_missing_chapters_stop_the_build(tmp_path, monkeypatch):
    generator = _load_generator()
    bar = "=" * 80
    guide = tmp_path / "readme.txt"
    guide.write_text(f"{bar}\n  Auto-Input について\n{bar}\n本文\n{bar}\n  分類されていない章\n{bar}\n本文\n", encoding="utf-8")
    monkeypatch.setattr(generator, "SOURCES", {"guide": guide})
    monkeypatch.setattr(generator, "PARTS", (("はじめに", "", (("guide", "Auto-Input について"),)),))
    try:
        generator.collect_chapters()
    except generator.GuideSourceError as exc:
        assert "分類されていない章" in str(exc)
    else:
        raise AssertionError("分類漏れでビルドが止まらない")
    monkeypatch.setattr(
        generator,
        "PARTS",
        (("はじめに", "", (("guide", "Auto-Input について"), ("guide", "分類されていない章"), ("guide", "無い章"))),),
    )
    try:
        generator.collect_chapters()
    except generator.GuideSourceError as exc:
        assert "無い章" in str(exc)
    else:
        raise AssertionError("原稿に無い章でビルドが止まらない")


def test_help_menu_opens_the_shipped_guide():
    from src.gui import app_menu

    assert app_menu.USER_GUIDE_FILE == "README.html"
    generator_source = (ROOT / "tools" / "build_user_guide.py").read_text(encoding="utf-8")
    assert 'DIST / "README.html"' in generator_source
    menu_source = (ROOT / "src" / "gui" / "app_menu.py").read_text(encoding="utf-8")
    assert '_open_document("readme.txt")' not in menu_source
    assert '_open_document("user_guide_commands.txt")' not in menu_source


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
