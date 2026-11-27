"""コマンド送信モードの項目名バリデーション。"""

from __future__ import annotations

MAX_FLOW_LABEL_LENGTH = 200


def validate_flow_label(value: str) -> tuple[bool, str]:
    """項目名を検証する。"""
    if "\t" in value or "\n" in value or "\r" in value:
        return False, "項目名にタブや改行は使えません。"
    if len(value) > MAX_FLOW_LABEL_LENGTH:
        return False, f"項目名は {MAX_FLOW_LABEL_LENGTH} 文字以内で入力してください。"
    return True, ""
