"""遷移コマンドの入力候補。"""

from __future__ import annotations

from collections.abc import Callable

from src.domain.nav_catalog import (
    NAV_COMMAND_CATALOG,
    NavCommandSuggestion,
    data_suggestions_for,
)
from src.domain.nav_parse import parse_nav_line

CATEGORY_ORDER = (
    "最近",
    "移動",
    "修飾キー",
    "待機",
    "文字列",
    "制御",
    "ウィンドウ",
    "マウス",
    "表",
    "データ",
    "画像",
)

_data_column_provider: Callable[[], int] = lambda: 0
_sheet_names_provider: Callable[[], list[str]] = lambda: []
_image_templates_provider: Callable[[], list] = lambda: []
# 最近使ったコマンド（保存先はコントローラが渡す。domain から infra を呼ばない、R-30）。
_recent_tokens_provider: Callable[[], list[str]] = lambda: []


def set_data_column_provider(provider: Callable[[], int]) -> None:
    """[Table:N] 候補用の列数プロバイダを登録する。"""
    global _data_column_provider
    _data_column_provider = provider


def set_sheet_names_provider(provider: Callable[[], list[str]]) -> None:
    """[Data:sheet,A1] 候補用のシート名プロバイダを登録する。"""
    global _sheet_names_provider
    _sheet_names_provider = provider


def set_image_templates_provider(provider: Callable[[], list]) -> None:
    """画像候補用のテンプレート一覧プロバイダを登録する。"""
    global _image_templates_provider
    _image_templates_provider = provider


def set_recent_tokens_provider(provider: Callable[[], list[str]]) -> None:
    """最近使ったコマンドの提供元を登録する。"""
    global _recent_tokens_provider
    _recent_tokens_provider = provider


def reset_providers() -> None:
    """候補の提供元をすべて既定（データ・画像・最近使ったコマンド無し）に戻す。"""
    set_data_column_provider(lambda: 0)
    set_sheet_names_provider(lambda: [])
    set_image_templates_provider(lambda: [])
    set_recent_tokens_provider(lambda: [])


def data_column_count() -> int:
    """登録済みプロバイダから列数を返す。"""
    return _data_column_provider()


def data_sheet_names() -> list[str]:
    """登録済みプロバイダからシート名を返す。"""
    return list(_sheet_names_provider())


def image_templates() -> list:
    """登録済みプロバイダから画像テンプレート一覧を返す。"""
    return list(_image_templates_provider())


def _data_suggestions() -> list[NavCommandSuggestion]:
    return data_suggestions_for(
        _data_column_provider(),
        _sheet_names_provider(),
    )


def _scan_state(ch: str, depth: int, quoted: bool) -> tuple[int, bool]:
    """1 文字読み進めたあとの (括弧の深さ, 引用符の中か)。"""
    if quoted:
        return depth, ch != '"'
    if ch == '"':
        return depth, True
    if ch == "[":
        return depth + 1, False
    if ch == "]":
        return max(0, depth - 1), False
    return depth, False


def fragment_span(text: str, cursor: int | None = None) -> tuple[int, int]:
    """カーソルがあるコマンド 1 つの範囲 (start, end)。

    区切りは括弧・引用符の外のカンマ（[Table:1,氏名] や [Data:[Now:00],A1] の
    中のカンマでは切らない）。書きかけで閉じていない [… があっても次のコマンドを
    巻き込まないよう、「,[」は常に区切りとみなす（括弧の中で「,[」と続く書き方は無い）。
    先頭の空白は範囲に含めない。
    """
    cursor = len(text) if cursor is None else max(0, min(cursor, len(text)))

    def is_boundary(index: int, depth: int, quoted: bool) -> bool:
        if text[index] != "," or quoted:
            return False
        return depth == 0 or text[index + 1 : index + 2] == "["

    depth, quoted, start = 0, False, 0
    for index in range(cursor):
        if is_boundary(index, depth, quoted):
            start, depth = index + 1, 0
            continue
        depth, quoted = _scan_state(text[index], depth, quoted)
    end = len(text)
    for index in range(cursor, len(text)):
        if is_boundary(index, depth, quoted):
            end = index
            break
        depth, quoted = _scan_state(text[index], depth, quoted)
    while start < end and text[start].isspace():
        start += 1
    return start, end


def _input_fragment(text: str, cursor: int | None = None) -> str:
    """候補の絞り込みに使う、入力中のコマンド断片（小文字）。"""
    start, _end = fragment_span(text, cursor)
    stop = len(text) if cursor is None else cursor
    partial = text[start:stop].strip().casefold()
    if partial.startswith("["):
        return partial
    for marker in ("^", "!", "#"):
        if marker in partial:
            return partial[partial.rfind(marker) :]
    return partial


def _recent_suggestions() -> list[NavCommandSuggestion]:
    items: list[NavCommandSuggestion] = []
    for token in _recent_tokens_provider():
        items.append(
            NavCommandSuggestion(
                token=token,
                tip="最近使用",
                category="最近",
                keywords=token.casefold(),
            )
        )
    return items


def _matches(item: NavCommandSuggestion, fragment: str) -> bool:
    if not fragment:
        return True
    token_cf = item.token.casefold()
    # [Tab] と衝突しないよう、[tabl まで Table 候補を出さない。
    if token_cf.startswith("[table") and fragment.startswith("[t"):
        if not fragment.startswith("[tabl"):
            return False
    haystacks = (
        token_cf,
        item.tip.casefold(),
        item.caret.casefold(),
        item.keywords.casefold(),
        item.category.casefold(),
    )
    return any(fragment in hay for hay in haystacks if hay)


def _image_suggestions() -> list[NavCommandSuggestion]:
    from src.domain.nav_parse import _image_label_field, lookup_image_label

    items: list[NavCommandSuggestion] = []
    for template in image_templates():
        label = lookup_image_label(template.template_id) or template.label
        label_field = _image_label_field(label) if label else ""
        if label_field:
            # ラベルが right / 100 などの指定と同じ字面なら引用符で囲む。
            token = f"[Image:{template.template_id},{label_field}]"
        else:
            token = f"[Image:{template.template_id}]"
        items.append(
            NavCommandSuggestion(
                token=token,
                tip=f"画像マッチ: {label or template.template_id}",
                category="画像",
                keywords=(
                    f"image {template.template_id} {label or ''} {template.label}"
                ),
            )
        )
    return items


def filter_suggestions(text: str, cursor: int | None = None) -> list[NavCommandSuggestion]:
    """入力中テキスト（カーソル位置のコマンド）に一致する候補を返す。"""
    fragment = _input_fragment(text, cursor)
    recent = _recent_suggestions()
    catalog = list(NAV_COMMAND_CATALOG)
    data_items = _data_suggestions()
    images = _image_suggestions()
    if not fragment:
        return _sort_suggestions(recent + catalog + data_items + images)
    matched_recent = [item for item in recent if _matches(item, fragment)]
    matched_catalog = [item for item in catalog if _matches(item, fragment)]
    matched_data = [item for item in data_items if _matches(item, fragment)]
    matched_images = [item for item in images if _matches(item, fragment)]
    return _sort_suggestions(
        matched_recent + matched_catalog + matched_data + matched_images,
    )


def _sort_suggestions(items: list[NavCommandSuggestion]) -> list[NavCommandSuggestion]:
    seen: set[str] = set()
    ordered: list[NavCommandSuggestion] = []
    for category in CATEGORY_ORDER:
        for item in items:
            if item.category != category or item.token in seen:
                continue
            seen.add(item.token)
            ordered.append(item)
    for item in items:
        if item.token not in seen:
            seen.add(item.token)
            ordered.append(item)
    return ordered


def context_tip_for(text: str, cursor: int | None = None) -> str:
    """カーソル付近の入力断片に対する説明。"""
    fragment = _input_fragment(text, cursor).strip()
    if not fragment:
        return (
            "Tip: ^Ctrl +Shift !Alt #Win | [Table:N]=列 | "
            "[Data:sheet,A1]=セル | [Now]=日時 | "
            "[Image:ID]=画像"
        )
    if fragment.startswith("^"):
        return "Tip: 修飾キー入力中 (^c→Ctrl+C, ^+Tab→Ctrl+Shift+Tab)"
    if fragment.startswith("!"):
        return "Tip: Alt 修飾キー入力中 (!Tab→Alt+Tab)"
    if fragment.startswith("#"):
        return "Tip: Windows キー入力中 (#Tab→Win+Tab, #+Up→最大化)"
    if fragment.startswith("["):
        if "waitimage:" in fragment.casefold():
            return (
                "Tip: 画像出現待ち "
                "([WaitImage:ID,0.9,3000] / "
                "[WaitImage:ID,skip] 見つからなければ続行)"
            )
        if "image:" in fragment.casefold():
            return (
                "Tip: 画像マッチクリック "
                "([Image:ID,0.85,3000] / "
                "[Image:ID,skip] 見つからなければ続行)"
            )
        if "data:" in fragment.casefold():
            return (
                "Tip: セル ([Data:sheet1,A1] / "
                "[Data:[Now:00],A1] 日付シート / "
                "[Data:[CurrentSheet],A1] 選択シート / "
                "列は [Table:N] / "
                ",date 日付 / ,serial シリアル / "
                ",type 直接入力 / ,append 追記)"
            )
        if "table:" in fragment.casefold() or fragment.casefold() in {
            "[table",
            "[tabl",
        }:
            return (
                "Tip: 表の列 ([Table:1] 貼り付け / "
                "[Table:[CurrentRowDown:1]] 行送り / "
                "[Table:[CurrentRowDown:1],1] 行送り+列 / "
                "[Table:1,date] 日付 / ,type 直接入力)"
            )
        if "currentrow" in fragment.casefold():
            return (
                "Tip: カレント行 "
                "([CurrentRowUp:N] / [CurrentRowDown:N] / "
                "[CurrentRowSet:N] / "
                "[Table:[CurrentRowDown:1]] 入れ子)"
            )
        if (
            "currentsheet" in fragment.casefold()
            or fragment.casefold() == "[currentsheet"
            or fragment.casefold() == "[current"
        ):
            return (
                "Tip: 選択中シート名を貼り付け ([CurrentSheet] / "
                "[Data:[CurrentSheet],A1] 入れ子)"
            )
        if (
            "now:" in fragment.casefold()
            or fragment.casefold() in {"[now", "[now]"}
        ):
            return (
                "Tip: 現在日時 ([Now]=yyyy/MM/dd HH:mm 貼り付け / "
                "[Now:00]=日 / [Now:yyyyMMdd] / "
                "[Data:[Now:00],A1] 入れ子)"
            )
        return "Tip: ブラケット内コマンド入力中"
    return "Tip: 省略記法 t/s/e または ^修飾キー が使えます"


def _is_incomplete_bracket(fragment: str) -> bool:
    return fragment.startswith("[") and not parse_nav_line(fragment)


def replace_fragment(text: str, cursor: int, token: str) -> tuple[str, int]:
    """候補を確定する。(新しい文字列, 新しいカーソル位置) を返す。

    入力途中の [… は候補で置き換え、書き終わったコマンドの上なら、その後ろに足す。
    """
    start, end = fragment_span(text, cursor)
    fragment = text[start:end].strip()
    if not fragment or _is_incomplete_bracket(fragment):
        new_text = text[:start] + token + text[end:]
        return new_text, start + len(token)
    return _insert_after(text, end, token)


def insert_token(text: str, cursor: int, token: str) -> tuple[str, int]:
    """カーソル位置のコマンドの後ろへトークンを足す（パレットからの挿入）。"""
    if not text.strip():
        return token, len(token)
    start, end = fragment_span(text, cursor)
    if not text[start:end].strip():
        new_text = text[:start] + token + text[end:]
        return new_text, start + len(token)
    return _insert_after(text, end, token)


def _insert_after(text: str, end: int, token: str) -> tuple[str, int]:
    head = text[:end].rstrip()
    new_text = f"{head},{token}{text[end:]}"
    return new_text, len(head) + 1 + len(token)


def apply_suggestion(current: str, token: str) -> str:
    """末尾で候補を確定したときの文字列。"""
    return replace_fragment(current, len(current), token)[0]


def append_token(current: str, token: str) -> str:
    """トークンを末尾に追記する。"""
    if current.rstrip().endswith(","):
        return f"{current}{token}"
    return insert_token(current, len(current), token)[0]


def palette_suggestions() -> list[NavCommandSuggestion]:
    """パレットの一覧に出す全コマンド（画像はクリック・待機と、見つからないとき続行の 4 種）。"""
    items = list(NAV_COMMAND_CATALOG) + _data_suggestions()
    for template in image_templates():
        label = template.label or template.template_id
        for prefix, suffix, tip in (
            ("Image", "", "クリック"),
            ("Image", ",skip", "クリック（見つからなければ続行）"),
            ("WaitImage", "", "出現を待つ"),
            ("WaitImage", ",skip", "出現を待つ（出なければ続行）"),
        ):
            items.append(
                NavCommandSuggestion(
                    token=f"[{prefix}:{template.template_id}{suffix}]",
                    tip=f"{label}: {tip}",
                    category="画像",
                    keywords=f"image {template.template_id} {label}",
                )
            )
    return _sort_suggestions(items)


def search_suggestions(
    items: list[NavCommandSuggestion],
    query: str,
) -> list[NavCommandSuggestion]:
    """検索語（空白区切りの全語を含む）で絞り込む。"""
    words = query.casefold().split()
    return [item for item in items if all(_matches(item, word) for word in words)]
