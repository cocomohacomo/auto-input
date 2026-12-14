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
    # 3 つの原稿の章が入る（readme.txt・user_guide_commands.txt・user_guide_advanced.txt）
    assert "画面と操作</h3>" in html
    assert "キー操作</h3>" in html
    assert "分岐のパターン</h3>" in html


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
    for text in texts:
        for line in re.findall(r"参照する章:(.*)", text):
            referenced |= set(re.findall(r"「([^「」]+)」", line))
    assert referenced, "参照が見つからない（原稿の形が変わった）"
    assert referenced <= titles, sorted(referenced - titles)


def test_unshipped_source_files_are_not_referenced():
    html = _load_generator().build_html()
    assert "readme.txt" not in html
    assert "user_guide_commands.txt" not in html
    assert "user_guide_advanced.txt" not in html


# ---------------------------------------------------------------- 例の文法

# 「フロー 3「名前」」「フロー 3:」のような、フロー番号の見出し。
_FLOW_HEADING = re.compile(r"^\s*フロー ?(\d+)(?:「[^」]*」|[:：])?(?:\s+(\[.*))?\s*$")
# 表の中で名前として挙げるだけのもの（例ではない）。
_NAME_ONLY = {"[Table]", "[Data]", "[Join]", "[Save]", "[WaitWindow]"}


def _example_segments(line: str) -> list[str]:
    """1 行から、コマンドの例らしい部分（[ で始まり ] で終わる）を取り出す。

    説明は 2 文字以上の空白で区切って書く約束。〈 〉を含む書式の見本は対象外。
    「○」「×」の印は残す（× はエラーになるべき例）。
    """
    segments = []
    for part in re.split(r"\s{2,}", line.strip()):
        body = part[1:].strip() if part[:1] in ("○", "×") else part
        if not (body.startswith("[") and body.endswith("]")):
            continue
        # 〈 〉は置き換える部分、… は省略、" / " と "] [" は名前の並び（どれも書式の見本）。
        if any(mark in body for mark in ("〈", "…", " / ", "] [")) or body in _NAME_ONLY:
            continue
        segments.append(part)
    return segments


def _guide_examples():
    generator = _load_generator()
    for key, path in generator.SOURCES.items():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            match = _FLOW_HEADING.match(line)
            text = (match.group(2) or "") if match else line
            for segment in _example_segments(text):
                yield f"{path.name}:{number}", segment


def test_every_command_example_in_the_guide_is_valid():
    """原稿のコマンド例はすべて確定できる。× の例は確定できない。"""
    from src.domain.nav_parse import validate_nav_line

    checked = 0
    wrong: list[str] = []
    for where, segment in _guide_examples():
        expect_error = segment.startswith("×")
        example = segment.lstrip("○×").strip()
        result = validate_nav_line(example)
        if result.ok == expect_error:
            wrong.append(f"{where}: {segment} -> {result.error_message or result.normalized}")
        checked += 1
    assert checked > 300, checked
    assert not wrong, "\n".join(wrong)


def _flow_scenarios(text: str):
    """「フロー 1」から始まる番号付きの例を、フローの並び（シナリオ）にまとめる。"""
    scenarios: list[dict[int, str]] = []
    current: dict[int, str] | None = None
    pending: int | None = None
    for line in text.splitlines():
        if re.match(r"^={8,}", line):
            current, pending = None, None
            continue
        match = _FLOW_HEADING.match(line)
        if match:
            number = int(match.group(1))
            if number == 1:
                current = {}
                scenarios.append(current)
            if current is None:
                continue
            rest = (match.group(2) or "").strip()
            if rest.startswith("["):
                current[number] = re.split(r"\s{2,}", rest)[0]
                pending = None
            else:
                pending = number
            continue
        stripped = line.strip()
        if pending is not None and current is not None and stripped.startswith("["):
            current[pending] = re.split(r"\s{2,}", stripped)[0]
            pending = None
    return scenarios


def test_multi_flow_examples_are_valid_scenarios():
    """番号付きの複数フローの例は、シナリオ全体として実行前の検査を通る。"""
    from src.domain.scope import find_invalid_command

    generator = _load_generator()
    count = 0
    for path in generator.SOURCES.values():
        for scenario in _flow_scenarios(path.read_text(encoding="utf-8")):
            numbers = sorted(scenario)
            assert numbers == list(range(1, len(numbers) + 1)), (path.name, scenario)
            flows = [scenario[number] for number in numbers]
            found = find_invalid_command(flows)
            assert found is None, (path.name, flows, found)
            count += 1
    assert count >= 25, count


def test_single_line_loop_examples_are_valid_scenarios():
    """1 行で完結するループの例は、ループの規則（対応・中身・入れ子）も満たす。"""
    from src.domain.scope import find_invalid_command

    for where, segment in _guide_examples():
        if segment.startswith("×"):
            continue
        example = segment.lstrip("○").strip()
        if "[Loop" in example and "[EndLoop]" in example:
            assert find_invalid_command([example]) is None, (where, example)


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
    assert "SPEC.md" not in build_exe.SIDECARS
    assert "build-manifest.json" not in build_exe.SIDECARS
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
