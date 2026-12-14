"""配布用の利用ガイド（1 枚の HTML）を、リポジトリの原稿 3 つから作る。

原稿（readme.txt・user_guide_commands.txt・user_guide_advanced.txt）は編集用で、
配布物には入れない。

原稿の書き方:
  章        ===== の行で上下を挟んだ 1 行（例: ====\\n  画面と操作\\n====）
  小見出し  「■ 見出し」または「【見出し】」だけの行（字下げしてもよい）。
            ----- で上下を挟んだ 1 行（更新履歴の版）も小見出しになる
  本文      それ以外。字下げと桁揃えを保つため、整形済みテキストとして表示する
  章の参照  本文の「章の名前」は、その章へのリンクになる

章の並びと分類は PARTS で決める。原稿にあって PARTS に無い章（またはその逆）は
ビルドを止める（見出しの付け忘れ・分類漏れで目次が崩れないように）。
"""

from __future__ import annotations

import html
import re
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
DOCS_OUTPUT = ROOT / "docs" / "USER_GUIDE.html"
SOURCES = {
    "guide": ROOT / "readme.txt",
    "cmd": ROOT / "user_guide_commands.txt",
    "adv": ROOT / "user_guide_advanced.txt",
}

# (分類名, 説明, ((原稿, 章の名前), ...))
PARTS: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    (
        "はじめに",
        "何ができるか、最初の 1 回を動かすまで。",
        (
            ("guide", "Auto-Input について"),
            ("guide", "基本的な使い方"),
            ("cmd", "最初に覚える 3 つの規則"),
        ),
    ),
    (
        "画面と設定",
        "画面の各部、設定ウィンドウ、データファイルと画像の準備。",
        (
            ("guide", "画面と操作"),
            ("guide", "設定ウィンドウ"),
            ("guide", "入力データの準備"),
            ("guide", "画像テンプレートの登録"),
        ),
    ),
    (
        "コマンドリファレンス",
        "機能別・目的別の一覧から探し、各章でコマンドとオプションを 1 つずつ確かめます。",
        (
            ("guide", "コマンドの書き方（共通規則）"),
            ("cmd", "コマンド一覧（機能別）"),
            ("cmd", "コマンド一覧（目的別）"),
            ("cmd", "キー操作"),
            ("cmd", "待機"),
            ("cmd", "値を送る（文字・日付・表・セル）"),
            ("cmd", "値のオプション（送り方・形・整え方）"),
            ("cmd", "画像"),
            ("cmd", "ウィンドウ・アプリ・日本語入力"),
            ("cmd", "マウス"),
            ("cmd", "値の保存（Save / Load）"),
            ("cmd", "流れの制御（止める・飛ぶ・繰り返す）"),
            ("cmd", "確認・証跡・結果"),
            ("cmd", "入力を助ける機能"),
        ),
    ),
    (
        "高度な使い方",
        "条件分岐・ループ・再試行を組み合わせた、複雑な制御の型と実例。",
        (
            ("adv", "フロー制御（条件分岐）"),
            ("adv", "分岐のパターン"),
            ("adv", "ループのパターン"),
            ("adv", "待ちと再試行のパターン"),
            ("adv", "業務シナリオ例"),
            ("adv", "データ加工のパターン"),
            ("adv", "試してから本番へ"),
        ),
    ),
    (
        "実行と運用",
        "実行の流れ、止め方・試し方、安全に使うための注意。",
        (
            ("guide", "実行と結果"),
            ("guide", "実行を止める・試す・続ける"),
            ("cmd", "実行の流れと入力先"),
            ("guide", "安全上の注意とデータ保護"),
        ),
    ),
    (
        "困ったとき",
        "症状から原因と対処を探します。",
        (
            ("guide", "うまくいかないとき（画面・データ・設定）"),
            ("cmd", "うまくいかないとき（コマンド・入力）"),
        ),
    ),
    (
        "付録",
        "設定ファイルの場所、更新履歴。",
        (
            ("guide", "設定ファイル・ログ・出力先"),
            ("guide", "更新履歴"),
        ),
    ),
)

_BANNER = re.compile(r"^={8,}[ \t]*\n[ \t]*(\S.*?)[ \t]*\n={8,}[ \t]*$", re.MULTILINE)
_SUBHEADING = re.compile(r"^\s*(?:■\s*(?P<mark>\S.*?)|【(?P<bracket>[^】]+)】)\s*$")
# 更新履歴の版の見出し（----- で上下を挟んだ 1 行）。小見出しとして扱う。
_DASH_BANNER = re.compile(r"^[ \t]*-{20,}[ \t]*\n[ \t]*(\S.*?)[ \t]*\n[ \t]*-{20,}[ \t]*$", re.MULTILINE)


class GuideSourceError(ValueError):
    """原稿の章と PARTS が合わない。"""


class Block:
    """小見出し 1 つ分（title が空なら章の冒頭）。"""

    def __init__(self, title: str, text: str) -> None:
        self.title = title
        self.text = text
        self.anchor = ""


class Chapter:
    """章 1 つ。number・anchor は collect_chapters が振る。"""

    def __init__(self, source: str, title: str, blocks: list[Block]) -> None:
        self.source = source
        self.title = title
        self.blocks = blocks
        self.number = 0
        self.anchor = ""


def read_version() -> str:
    """表示用の版（src/paths.py の APP_VERSION）。import せずに読む。"""
    text = (ROOT / "src" / "paths.py").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else ""


def split_chapters(source_key: str, text: str) -> list[Chapter]:
    """原稿を章に分ける。最初の章より前の本文は許さない（見出しの無い本文になるため）。"""
    text = text.replace("\r\n", "\n")
    matches = list(_BANNER.finditer(text))
    if not matches:
        raise GuideSourceError(f"{source_key}: 章の見出し（===== で挟んだ行）がありません")
    if text[: matches[0].start()].strip():
        raise GuideSourceError(f"{source_key}: 最初の章より前に本文があります")
    chapters: list[Chapter] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end() : end]
        chapters.append(Chapter(source_key, match.group(1).strip(), split_blocks(body)))
    return chapters


def split_blocks(body: str) -> list[Block]:
    """章の本文を、小見出し（■ / 【】）ごとに分ける。"""
    blocks: list[Block] = []
    title = ""
    lines: list[str] = []

    def flush() -> None:
        content = _dedent("\n".join(lines))
        if content or title:
            blocks.append(Block(title, content))

    body = _DASH_BANNER.sub(lambda m: "■ " + m.group(1), body)
    for line in body.split("\n"):
        heading = _SUBHEADING.match(line)
        if heading:
            flush()
            title = (heading.group("mark") or heading.group("bracket") or "").strip()
            lines = []
        else:
            lines.append(line)
    flush()
    return blocks


def _dedent(text: str) -> str:
    """前後の空行を落とし、共通の字下げを外す（桁揃えは保つ）。"""
    stripped = text.strip("\n")
    if not stripped.strip():
        return ""
    return textwrap.dedent(stripped).rstrip()


def collect_chapters() -> list[tuple[str, str, list[Chapter]]]:
    """PARTS の順に章を並べ、番号と目印を振る。原稿と PARTS の食い違いはエラー。"""
    found: dict[tuple[str, str], Chapter] = {}
    for key, path in SOURCES.items():
        for chapter in split_chapters(key, path.read_text(encoding="utf-8")):
            ident = (key, chapter.title)
            if ident in found:
                raise GuideSourceError(f"{path.name}: 章「{chapter.title}」が 2 つあります")
            found[ident] = chapter
    listed = [ident for _part, _lead, idents in PARTS for ident in idents]
    missing = [ident for ident in listed if ident not in found]
    if missing:
        raise GuideSourceError(f"原稿に無い章が PARTS にあります: {missing}")
    unplaced = [ident for ident in found if ident not in listed]
    if unplaced:
        raise GuideSourceError(f"PARTS に分類されていない章があります: {unplaced}")
    if len(set(listed)) != len(listed):
        raise GuideSourceError("PARTS に同じ章が 2 回あります")
    titles = [title for _key, title in listed]
    if len(set(titles)) != len(titles):
        raise GuideSourceError("章の名前が重複しています（参照のリンク先が決まりません）")

    parts: list[tuple[str, str, list[Chapter]]] = []
    number = 0
    for part_title, lead, idents in PARTS:
        chapters: list[Chapter] = []
        for ident in idents:
            number += 1
            chapter = found[ident]
            chapter.number = number
            chapter.anchor = f"ch-{number}"
            sub = 0
            for block in chapter.blocks:
                if block.title:
                    sub += 1
                    block.anchor = f"{chapter.anchor}-{sub}"
            chapters.append(chapter)
        parts.append((part_title, lead, chapters))
    return parts


def _linked_text(text: str, links: dict[str, str]) -> str:
    """本文をエスケープし、「章の名前」を章へのリンクにする。"""
    escaped = html.escape(text, quote=False)
    if not links:
        return escaped
    pattern = re.compile("「(" + "|".join(re.escape(html.escape(t, quote=False)) for t in sorted(links, key=len, reverse=True)) + ")」")

    def repl(match: re.Match[str]) -> str:
        title = html.unescape(match.group(1))
        return f'<a href="#{links[title]}">「{match.group(1)}」</a>'

    return pattern.sub(repl, escaped)


def _toc(parts: list[tuple[str, str, list[Chapter]]]) -> str:
    """分類ごとの章の一覧（小見出しは各章の冒頭に出す）。"""
    groups = []
    for index, (part_title, _lead, chapters) in enumerate(parts, start=1):
        items = "".join(
            f'<li><a href="#{chapter.anchor}">{chapter.number}. {html.escape(chapter.title)}</a></li>'
            for chapter in chapters
        )
        groups.append(
            f'<div class="toc-part"><h3><a href="#part-{index}">{html.escape(part_title)}</a></h3>'
            f'<ol class="toc-chapters">{items}</ol></div>'
        )
    return "".join(groups)


def _chapter_index(chapter: Chapter) -> str:
    """章の冒頭に置く、小見出しへのリンク（2 つ以上あるときだけ）。"""
    subs = [block for block in chapter.blocks if block.title]
    if len(subs) < 2:
        return ""
    links = "".join(f'<li><a href="#{block.anchor}">{html.escape(block.title)}</a></li>' for block in subs)
    return f'<nav class="chapter-index" aria-label="この章の内容"><ul>{links}</ul></nav>'


def _chapter_html(chapter: Chapter, links: dict[str, str]) -> str:
    out = [f'<article class="chapter" id="{chapter.anchor}">',
           f"<h3>{chapter.number}. {html.escape(chapter.title)}</h3>",
           _chapter_index(chapter)]
    for block in chapter.blocks:
        if block.title:
            out.append(f'<h4 id="{block.anchor}">{html.escape(block.title)}</h4>')
        if block.text:
            out.append(f"<pre>{_linked_text(block.text, links)}</pre>")
    out.append('<p class="to-top"><a href="#toc">目次へ戻る</a></p></article>')
    return "".join(out)


def build_html() -> str:
    parts = collect_chapters()
    links = {chapter.title: chapter.anchor for _p, _l, chapters in parts for chapter in chapters}
    version = read_version()
    version_label = f" v{html.escape(version)}" if version else ""
    body = []
    for index, (part_title, lead, chapters) in enumerate(parts, start=1):
        body.append(
            f'<section class="part" id="part-{index}"><h2>{html.escape(part_title)}</h2>'
            f'<p class="part-lead">{html.escape(lead)}</p>'
            + "".join(_chapter_html(chapter, links) for chapter in chapters)
            + "</section>"
        )
    return f'''<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="Auto-Input の導入、画面・設定、コマンドの使い方をまとめたオフライン対応ガイド">
<title>Auto-Input{version_label} 利用ガイド</title>
<style>
:root{{color-scheme:light dark;font-family:system-ui,-apple-system,"Segoe UI","Yu Gothic UI",Meiryo,sans-serif;line-height:1.65}}
*{{box-sizing:border-box}}body{{margin:0;background:Canvas;color:CanvasText}}
header,main,footer{{max-width:1100px;margin:auto;padding:1rem clamp(1rem,3vw,2rem)}}
header{{border-bottom:1px solid color-mix(in srgb,CanvasText 20%,transparent)}}
h1{{font-size:1.8rem;margin:.2rem 0}}.lead{{color:GrayText;margin:.2rem 0 1rem}}
a{{color:LinkText}}
#toc{{border:1px solid color-mix(in srgb,CanvasText 20%,transparent);border-radius:.7rem;padding:1rem 1.2rem;margin:1rem 0}}
#toc>h2{{font-size:1.2rem;margin:0 0 .6rem}}
.toc-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:.4rem 2rem;align-items:start}}
.toc-part h3{{font-size:1.02rem;margin:.6rem 0 .2rem}}
.toc-chapters{{list-style:none;margin:0;padding:0}}.toc-chapters>li{{margin:.15rem 0}}
.chapter-index{{font-size:.9rem;margin:0 0 .8rem;padding:.5rem .8rem;border:1px solid color-mix(in srgb,CanvasText 15%,transparent);border-radius:.5rem}}
.chapter-index ul{{list-style:none;margin:0;padding:0}}.chapter-index li{{display:inline}}
.chapter-index li+li::before{{content:" ／ ";color:GrayText}}
.part{{margin-top:2.5rem}}
.part>h2{{font-size:1.5rem;margin:0;padding:.4rem .8rem;border-left:.35rem solid LinkText;background:color-mix(in srgb,CanvasText 6%,Canvas);border-radius:.3rem}}
.part-lead{{color:GrayText;margin:.4rem 0 0 .2rem}}
.chapter{{scroll-margin-top:1rem;border-top:1px solid color-mix(in srgb,CanvasText 20%,transparent);margin-top:1.4rem;padding-top:.6rem}}
.chapter h3{{font-size:1.3rem;margin:0 0 .6rem}}
.chapter h4{{font-size:1.05rem;margin:1.1rem 0 .4rem;padding-bottom:.15rem;border-bottom:1px dashed color-mix(in srgb,CanvasText 25%,transparent);scroll-margin-top:1rem}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;font-family:"BIZ UDGothic","MS Gothic",ui-monospace,Consolas,monospace;font-size:.92rem;line-height:1.6;margin:.3rem 0;background:color-mix(in srgb,CanvasText 5%,Canvas);padding:.8rem 1rem;border-radius:.5rem}}
.to-top{{text-align:right;font-size:.85rem;margin:.4rem 0 0}}
footer{{color:GrayText;font-size:.9rem;border-top:1px solid color-mix(in srgb,CanvasText 20%,transparent)}}
@media(max-width:640px){{h1{{font-size:1.45rem}}pre{{padding:.6rem;font-size:.85rem}}}}
@media print{{#toc{{break-after:page}}.to-top,.chapter-index{{display:none}}.chapter h3,.chapter h4{{break-after:avoid}}body{{color:#111;background:#fff}}pre{{background:#f5f5f5}}}}
</style></head><body>
<header><h1>Auto-Input{version_label} 利用ガイド</h1><p class="lead">画面・設定・データの扱い・全コマンドをまとめたオフライン対応の配布用マニュアルです。</p></header>
<main><nav id="toc" aria-label="目次"><h2>目次</h2><div class="toc-grid">{_toc(parts)}</div></nav>{"".join(body)}</main>
<footer>Auto-Input{version_label} 利用ガイド</footer>
</body></html>
'''


def main() -> None:
    content = build_html()
    for output in (DOCS_OUTPUT, DIST / "README.html"):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(content, encoding="utf-8", newline="\n")
        print(f"generated {output} ({output.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
