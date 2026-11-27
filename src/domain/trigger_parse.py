"""開始ホットキーのパース。"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.infra.win_keyboard import VK_F1

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

DEFAULT_HOTKEY = "Ctrl+Shift+I"

_MODIFIER_ALIASES: dict[str, int] = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "alt": MOD_ALT,
}

_KEY_ALIASES: dict[str, int] = {
    "space": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
}


@dataclass(frozen=True)
class HotkeySpec:
    """RegisterHotKey 用の修飾キー + VK。"""

    modifiers: int
    vk: int

    @property
    def modifiers_with_norepeat(self) -> int:
        return self.modifiers | MOD_NOREPEAT


def _function_vk(number: int) -> int | None:
    if 1 <= number <= 12:
        return VK_F1 + number - 1
    return None


def _key_to_vk(token: str) -> int | None:
    text = token.strip()
    if not text:
        return None
    lowered = text.casefold()
    if lowered in _KEY_ALIASES:
        return _KEY_ALIASES[lowered]
    match = re.fullmatch(r"f(\d{1,2})", lowered)
    if match:
        return _function_vk(int(match.group(1)))
    if len(text) == 1 and text.isalpha():
        return ord(text.upper())
    if len(text) == 1 and text.isdigit():
        return ord(text)
    return None


def _modifier_label(flag: int) -> str:
    parts: list[str] = []
    if flag & MOD_CONTROL:
        parts.append("Ctrl")
    if flag & MOD_SHIFT:
        parts.append("Shift")
    if flag & MOD_ALT:
        parts.append("Alt")
    return "+".join(parts)


def _vk_label(vk: int) -> str:
    if VK_F1 <= vk <= VK_F1 + 11:
        return f"F{vk - VK_F1 + 1}"
    if 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x30 <= vk <= 0x39:
        return chr(vk)
    for name, code in _KEY_ALIASES.items():
        if code == vk:
            return name.capitalize()
    return f"VK{vk}"


def parse_hotkey(line: str) -> HotkeySpec:
    """ホットキー文字列を HotkeySpec に変換する。"""
    text = line.strip() or DEFAULT_HOTKEY
    parts = [part.strip() for part in text.split("+") if part.strip()]
    if not parts:
        return parse_hotkey(DEFAULT_HOTKEY)

    modifiers = 0
    key_part = parts[-1]
    for part in parts[:-1]:
        mod = _MODIFIER_ALIASES.get(part.casefold())
        if mod is None:
            return parse_hotkey(DEFAULT_HOTKEY)
        modifiers |= mod

    vk = _key_to_vk(key_part)
    if vk is None or modifiers == 0:
        return parse_hotkey(DEFAULT_HOTKEY)
    return HotkeySpec(modifiers=modifiers, vk=vk)


def format_hotkey(spec: HotkeySpec) -> str:
    """HotkeySpec を setting 保存用文字列へ変換する。"""
    mods = _modifier_label(spec.modifiers)
    key = _vk_label(spec.vk)
    return f"{mods}+{key}" if mods else key


def hotkey_description(line: str) -> str:
    """UI 表示用のホットキー説明。"""
    spec = parse_hotkey(line)
    return format_hotkey(spec)


# 後方互換エイリアス
DEFAULT_TRIGGER_COMMAND = DEFAULT_HOTKEY
parse_trigger_command = parse_hotkey
format_trigger_command = format_hotkey
trigger_description = hotkey_description
