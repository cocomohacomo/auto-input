"""画像テンプレートモデル。"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_IMAGE_TEMPLATES = 200
MAX_COMPRESSED_BYTES = 200 * 1024
DEFAULT_CONFIDENCE = 0.9

_ID_PATTERN = re.compile(r"^[1-9]\d*$")


@dataclass
class ImageTemplate:
    """画像マッチ用テンプレート。"""

    template_id: str
    label: str
    data: str
    description: str = ""
    format: str = "png"
    encoding: str = "zlib+base64"
    default_confidence: float = DEFAULT_CONFIDENCE


def validate_template_id(template_id: str) -> tuple[bool, str]:
    """ID を検証する。"""
    text = template_id.strip()
    if not text:
        return False, "ID を入力してください。"
    if not _ID_PATTERN.fullmatch(text):
        return False, "ID は 1 以上の整数（例: 1,2,3...）で入力してください。"
    return True, ""


def image_template_from_dict(data: dict) -> ImageTemplate | None:
    """辞書から ImageTemplate を構築する。"""
    if not isinstance(data, dict):
        return None
    template_id = str(data.get("id", "")).strip()
    if not template_id:
        return None
    try:
        confidence = float(data.get("default_confidence", DEFAULT_CONFIDENCE))
    except (TypeError, ValueError):
        confidence = DEFAULT_CONFIDENCE
    return ImageTemplate(
        template_id=template_id,
        label=str(data.get("label", template_id)),
        description=str(data.get("description", "")),
        data=str(data.get("data", "")),
        format=str(data.get("format", "png")),
        encoding=str(data.get("encoding", "zlib+base64")),
        default_confidence=max(0.1, min(1.0, confidence)),
    )


def image_template_to_dict(item: ImageTemplate) -> dict:
    """ImageTemplate を辞書化する。"""
    return {
        "id": item.template_id,
        "label": item.label,
        "description": item.description,
        "format": item.format,
        "encoding": item.encoding,
        "data": item.data,
        "default_confidence": item.default_confidence,
    }
