"""[Image:…] / [WaitImage:…] の解析と、紛らわしい指定の検出。"""

from __future__ import annotations

import re

from src.domain.nav_parse.constants import IMAGE_CLICK_MODES, IMAGE_MISS_MODES, IMAGE_MISS_REST
from src.domain.nav_parse.providers import _sanitize_display_label, lookup_image_label
from src.domain.nav_parse.tokens import _IMAGE_INT_RE, _IMAGE_NUMBER_RE, _build_image_token


_IMAGE_WORDS = frozenset(IMAGE_CLICK_MODES | IMAGE_MISS_MODES | {"offset"})
# 書き間違いを疑う語。rest は外す（test・reset・best などのラベルと近く、誤検出が多い。
# rest の書き間違いはラベル扱いになり、見つからないときにエラーで止まるだけなので安全側）。
_TYPO_WORDS = tuple(sorted(_IMAGE_WORDS - {IMAGE_MISS_REST}))
IMAGE_SYNTAX_HINT = (
    "書き方: [Image:ID,ラベル,一致度,タイムアウト(ms),クリック,offset,x,y,skip]"
    "（ID 以外は省略可。クリックは left / right / double。"
    "skip の代わりに rest でこのフローの残りを飛ばす）"
)


def _looks_like_image_param(text: str) -> bool:
    """画像コマンドの指定（数値・予約語）として読まれる文字列か。"""
    stripped = text.strip()
    return bool(_IMAGE_NUMBER_RE.fullmatch(stripped)) or (
        stripped.casefold() in _IMAGE_WORDS
    )


def _image_label_field(label: str) -> str:
    """正規化で書き出すラベル欄。指定と区別できないラベルは引用符で囲む。"""
    text = _sanitize_display_label(label).replace('"', "").strip()
    if not text:
        return ""
    if _looks_like_image_param(text) or _is_near_image_word(text):
        return f'"{text}"'
    return text


def _is_near_image_word(text: str) -> bool:
    """予約語（right / skip …）に近い語か（書き間違いと区別できない）。"""
    import difflib

    return bool(
        difflib.get_close_matches(
            text.casefold(),
            _TYPO_WORDS,
            n=1,
            cutoff=0.75,
        ),
    )


def _image_word_typo(template_id: str, field: str) -> str | None:
    """ラベル欄の語が、予約語（right / skip …）の書き間違いらしいときの説明。

    ラベルは表示用で読み捨てるため、"rigth" を黙ってラベル扱いすると
    右クリックのつもりが左クリックになる。登録済みのラベルと同じなら問題ない。
    """
    import difflib

    registered = lookup_image_label(template_id)
    if registered and _sanitize_display_label(registered).replace('"', "") == field:
        return None
    if not _is_near_image_word(field):
        return None
    close = difflib.get_close_matches(
        field.casefold(),
        _TYPO_WORDS,
        n=1,
        cutoff=0.75,
    )
    return (
        f"「{field}」は {close[0]} の書き間違いではありませんか。"
        f'ラベルとして書くなら "{field}" と引用符で囲んでください。'
    )


def _is_valid_confidence(text: str) -> bool:
    try:
        value = float(text)
    except ValueError:
        return False
    return 0.0 < value <= 1.0


def _analyze_image_bracket(
    inner: str,
    *,
    wait_only: bool,
) -> tuple[str | None, str | None]:
    """[Image:…] / [WaitImage:…] を解析する。(内部トークン, エラー説明)。

    Image でなければ (None, None)。推測で読み替えない（Q-13）:
    - 一致度は 0 より大きく 1 以下、タイムアウトは 0 以上の整数（ms）
    - 位置ずらしは offset,x,y。知らない語・重複したクリック種別はエラー
    - ラベルは ID の直後に 1 つだけ（指定と同じ字面なら "…" で囲む）
    旧形式は、意味が一通りに決まる 2 つだけ受け付ける:
    - [Image:ID,right,10,5]（クリック種別のあとに整数 2 つ）→ offset,10,5
    - [Image:ID,0.9,3000,10,5]（数値 4 つ）→ 0.9,3000,offset,10,5
    """
    prefix = "WaitImage:" if wait_only else "Image:"
    match = re.match(
        rf"^{re.escape(prefix)}(.*)$",
        inner.strip(),
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return None, None
    fields = [field.strip() for field in match.group(1).split(",")]
    if not fields or not fields[0]:
        return None, f"画像 ID がありません。{IMAGE_SYNTAX_HINT}"
    if any(not field for field in fields):
        return None, f"空の欄があります。{IMAGE_SYNTAX_HINT}"
    template_id = fields[0]
    if ":" in template_id or _looks_like_image_param(template_id) and not template_id.isdigit():
        return None, f"画像 ID が不正です: {template_id}"
    rest, error = _skip_label(template_id, fields[1:])
    if error:
        return None, error
    parsed, error = _read_image_fields(rest)
    if parsed is None:
        return None, error
    numbers, click, offset, miss_mode = parsed
    numbers, offset = _legacy_offset(numbers, click, offset)
    timing, error = _confidence_and_timeout(numbers)
    if timing is None:
        return None, error
    confidence, timeout_ms = timing
    if wait_only:
        # WaitImage はクリックしないので、クリック種別・位置ずらしは意味を持たない。
        click = None
        offset = None
    return (
        _build_image_token(
            template_id,
            confidence,
            timeout_ms,
            click=click or "left",
            offset_x=offset[0] if offset else 0,
            offset_y=offset[1] if offset else 0,
            miss_mode=miss_mode,
            wait_only=wait_only,
        ),
        None,
    )


def _skip_label(template_id: str, rest: list[str]) -> tuple[list[str], str | None]:
    """ID の直後のラベル（表示用。読み捨てる）を外す。予約語の書き間違いらしければエラー。"""
    if rest and rest[0].startswith('"') and rest[0].endswith('"') and len(rest[0]) >= 2:
        return rest[1:], None  # 引用符付きのラベル
    if rest and not _looks_like_image_param(rest[0]):
        typo = _image_word_typo(template_id, rest[0])
        if typo:
            return rest, typo
        return rest[1:], None
    return rest, None


_ImageFields = tuple[list[str], str | None, tuple[int, int] | None, str]


def _read_image_fields(rest: list[str]) -> tuple[_ImageFields | None, str | None]:
    """ラベルより後ろの欄を読む。（数値の欄, クリック種別, 位置ずらし, 見つからないとき skip / rest / ""）。"""
    numbers: list[str] = []
    click: str | None = None
    offset: tuple[int, int] | None = None
    miss_mode = ""
    index = 0
    while index < len(rest):
        field = rest[index]
        lowered = field.casefold()
        if lowered in IMAGE_CLICK_MODES:
            if click is not None and click != lowered:
                return None, f"クリックの種類が 2 つあります（{click} と {lowered}）。"
            click = lowered
        elif lowered in IMAGE_MISS_MODES:
            if miss_mode and miss_mode != lowered:
                return None, f"見つからないときの指定が 2 つあります（{miss_mode} と {lowered}）。どちらか 1 つにしてください。"
            miss_mode = lowered
        elif lowered == "offset":
            pair = rest[index + 1 : index + 3]
            if (
                offset is not None
                or len(pair) != 2
                or not all(_IMAGE_INT_RE.fullmatch(item) for item in pair)
            ):
                return None, "offset のあとには x,y を整数で書いてください（例: offset,10,-5）。"
            offset = (int(pair[0]), int(pair[1]))
            index += 2
        elif _IMAGE_NUMBER_RE.fullmatch(field):
            numbers.append(field)
        else:
            return None, f"画像コマンドの指定として読めません: {field}。{IMAGE_SYNTAX_HINT}"
        index += 1
    return (numbers, click, offset, miss_mode), None


def _legacy_offset(
    numbers: list[str],
    click: str | None,
    offset: tuple[int, int] | None,
) -> tuple[list[str], tuple[int, int] | None]:
    """旧形式の位置ずらし（意味が一通りに決まる 2 つだけ）を offset に読み替える。"""
    if offset is not None:
        return numbers, offset
    if len(numbers) == 4 and all(_IMAGE_INT_RE.fullmatch(n) for n in numbers[2:]):
        # [Image:ID,0.9,3000,10,5] → 0.9,3000,offset,10,5
        return numbers[:2], (int(numbers[2]), int(numbers[3]))
    if (
        len(numbers) == 2
        and click in ("right", "double")
        and all(_IMAGE_INT_RE.fullmatch(n) for n in numbers)
        and not _is_valid_confidence(numbers[0])
    ):
        # [Image:ID,right,10,5] → right,offset,10,5
        return [], (int(numbers[0]), int(numbers[1]))
    return numbers, offset


def _confidence_and_timeout(numbers: list[str]) -> tuple[tuple[str, str] | None, str | None]:
    """数値の欄（一致度, タイムアウト ms）を確かめる。（(一致度, タイムアウト), エラー）。"""
    if len(numbers) > 2:
        return None, (
            "数値が多すぎます。数値は「一致度, タイムアウト(ms)」の順に 2 つまでです。"
            "位置をずらすときは offset,x,y と書いてください。"
        )
    confidence = ""
    timeout_ms = ""
    if numbers:
        if not _is_valid_confidence(numbers[0]):
            return None, (
                f"一致度は 0 より大きく 1 以下で書いてください: {numbers[0]}"
                "（位置をずらすときは offset,x,y）。"
            )
        confidence = str(float(numbers[0]))
    if len(numbers) == 2:
        if not re.fullmatch(r"\d+", numbers[1]):
            return None, f"タイムアウトは 0 以上の整数（ミリ秒）で書いてください: {numbers[1]}"
        timeout_ms = str(int(numbers[1]))
    return (confidence, timeout_ms), None


def _parse_image_like_bracket(
    inner: str,
    *,
    wait_only: bool,
) -> str | None:
    token, _error = _analyze_image_bracket(inner, wait_only=wait_only)
    return token


def _image_bracket_error(inner: str) -> str | None:
    """画像コマンドとして読めないときの説明。画像コマンドでなければ None。"""
    for wait_only in (True, False):
        token, error = _analyze_image_bracket(inner, wait_only=wait_only)
        if token is not None:
            return None
        if error is not None:
            return error
    return None


def _parse_wait_image_bracket_inner(inner: str) -> str | None:
    return _parse_image_like_bracket(inner, wait_only=True)
