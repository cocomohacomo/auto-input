"""Generate the single offline distribution guide from the maintained text sources.

The source files at the repository root are authoring inputs only. This script
combines them into one responsive, self-contained HTML document for dist/.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
DOCS_OUTPUT = ROOT / "docs" / "USER_GUIDE.html"
SOURCES = (
    ("使い方・画面・設定", ROOT / "readme.txt", "guide"),
    ("コマンドガイド", ROOT / "user_guide_commands.txt", "cmd"),
)


def split_sections(label: str, source: str, prefix: str) -> list[tuple[str, str, str]]:
    lines = source.replace("\r\n", "\n").split("\n")
    sections: list[tuple[str, str, str]] = []
    title = label
    body: list[str] = []

    def flush() -> None:
        nonlocal body
        content = "\n".join(body)
        if content.strip():
            sections.append((f"{prefix}-{len(sections) + 1}", title, content))
        body = []

    index = 0
    while index < len(lines):
        if re.fullmatch(r"={8,}\s*", lines[index].strip()):
            flush()
            next_index = index + 1
            while next_index < len(lines) and not lines[next_index].strip():
                next_index += 1
            if next_index < len(lines) and not re.fullmatch(
                r"={8,}\s*", lines[next_index].strip()
            ):
                title = lines[next_index].strip()
                index = next_index
            else:
                title = label
        else:
            body.append(lines[index])
        index += 1
    flush()
    return sections


def build_html() -> str:
    sections = [
        section
        for label, path, prefix in SOURCES
        for section in split_sections(label, path.read_text(encoding="utf-8"), prefix)
    ]
    navigation = "\n".join(
        f'<li><a href="#{anchor}">{html.escape(title)}</a></li>'
        for anchor, title, _body in sections
    )
    articles = "\n".join(
        f'<section id="{anchor}"><h2>{html.escape(title)}</h2>'
        f'<pre>{html.escape(body)}</pre></section>'
        for anchor, title, body in sections
    )
    return f'''<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="Auto-Input の導入、画面・設定、コマンドの使い方をまとめたオフライン対応ガイド">
<title>Auto-Input 利用ガイド</title>
<style>
:root{{color-scheme:light dark;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;line-height:1.65}}
*{{box-sizing:border-box}}body{{margin:0;background:Canvas;color:CanvasText}}
header,main{{max-width:1100px;margin:auto;padding:1rem clamp(1rem,3vw,2rem)}}
header{{border-bottom:1px solid color-mix(in srgb,CanvasText 20%,transparent)}}
h1{{font-size:1.8rem;margin:.2rem 0}}.lead{{color:GrayText;margin:.2rem 0 1rem}}
nav{{border:1px solid color-mix(in srgb,CanvasText 20%,transparent);border-radius:.7rem;padding:1rem;margin:1rem 0}}
nav h2{{font-size:1.15rem;margin:0 0 .5rem}}nav ul{{columns:2;column-gap:2rem;margin:.4rem 0;padding-left:1.3rem}}
nav li{{break-inside:avoid;margin:.2rem 0}}a{{color:LinkText}}
section{{scroll-margin-top:1rem;border-top:1px solid color-mix(in srgb,CanvasText 20%,transparent);padding:1rem 0}}
section h2{{font-size:1.25rem;margin:0 0 .5rem}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;margin:0;background:color-mix(in srgb,CanvasText 5%,Canvas);padding:1rem;border-radius:.5rem}}
footer{{max-width:1100px;margin:auto;padding:1rem 2rem;color:GrayText;font-size:.9rem}}
@media(max-width:640px){{nav ul{{columns:1}}h1{{font-size:1.45rem}}pre{{padding:.7rem}}}}
@media print{{nav{{break-after:page}}section{{break-inside:avoid}}body{{color:#111;background:#fff}}pre{{background:#f5f5f5}}}}
</style></head><body>
<header><h1>Auto-Input 利用ガイド</h1><p class="lead">画面・設定・データの扱い・全コマンドをまとめたオフライン対応の配布用マニュアルです。</p></header>
<main><nav aria-label="目次"><h2>目次</h2><ul>{navigation}</ul></nav>{articles}</main>
<footer>Auto-Input 利用ガイド。最新の配布物に同梱された内容を参照してください。</footer>
</body></html>'''


def main() -> None:
    DIST.mkdir(parents=True, exist_ok=True)
    content = build_html()
    for output in (DOCS_OUTPUT, DIST / "README.html"):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(content, encoding="utf-8")
        print(f"generated {output} ({output.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
