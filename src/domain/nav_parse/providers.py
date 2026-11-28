"""ナビ表示ラベルのプロバイダ。"""

from __future__ import annotations

from collections.abc import Callable

_data_name_provider: Callable[[int], str | None] = lambda _data_id: None
_image_label_provider: Callable[[str], str | None] = lambda _template_id: None


def set_nav_label_providers(
    *,
    data_name: Callable[[int], str | None] | None = None,
    image_label: Callable[[str], str | None] | None = None,
) -> None:
    """正規化時の [Table:ID,項目名] / [Image:ID,ラベル] 用プロバイダ。"""
    global _data_name_provider, _image_label_provider
    if data_name is not None:
        _data_name_provider = data_name
    if image_label is not None:
        _image_label_provider = image_label


def reset_nav_label_providers() -> None:
    """ラベルの提供元を既定（ラベル無し）に戻す。"""
    global _data_name_provider, _image_label_provider
    _data_name_provider = lambda _data_id: None
    _image_label_provider = lambda _template_id: None


def lookup_data_name(data_id: int) -> str | None:
    """列 ID に対応する項目名を返す。"""
    return _data_name_provider(data_id)


def lookup_image_label(template_id: str) -> str | None:
    """画像テンプレート ID に対応するラベルを返す。"""
    return _image_label_provider(template_id)


def _sanitize_display_label(text: str) -> str:
    """表示ラベル内の区切り文字を除去する。"""
    return text.replace(",", " ").replace("]", " ").strip()
