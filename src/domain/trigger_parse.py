"""開始ホットキーのパース。

キー名はコマンドと同じ表（domain/key_names.py）を使う。コマンドで書ける
キー名・別名（PgUp, Del, Return など）は、開始ホットキーでもそのまま書ける。
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain import key_names

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

DEFAULT_HOTKEY = "Ctrl+Shift+I"

# 開始ホットキーに使える修飾キー（RegisterHotKey のフラグ）。
# Win は Windows 自身のショートカットと重なりやすいので使わない。
_MODIFIER_FLAGS: dict[str, int] = {
    "ctrl": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "alt": MOD_ALT,
}
# 表示・保存の並び（v2.6 と同じ Ctrl → Shift → Alt）。
_MODIFIER_DISPLAY_ORDER: tuple[tuple[int, str], ...] = (
    (MOD_CONTROL, "Ctrl"),
    (MOD_SHIFT, "Shift"),
    (MOD_ALT, "Alt"),
)


@dataclass(frozen=True)
class HotkeySpec:
    """RegisterHotKey 用の修飾キー + VK。"""

    modifiers: int
    vk: int

    @property
    def modifiers_with_norepeat(self) -> int:
        return self.modifiers | MOD_NOREPEAT


class HotkeyFormatError(ValueError):
    """開始ホットキーとして解釈できない。"""


def _key_to_vk(token: str) -> int | None:
    key = key_names.lookup_key(token)
    return key.vk if key is not None else None


def parse_hotkey_strict(line: str) -> HotkeySpec:
    """開始ホットキー文字列を解析する。解釈できなければ HotkeyFormatError。

    設定画面など、利用者の入力を確かめるときに使う。
    """
    text = line.strip()
    if not text:
        raise HotkeyFormatError("開始ホットキーを入力してください（例: Ctrl+Shift+I）。")
    parts = [part.strip() for part in text.split("+")]
    if any(not part for part in parts):
        raise HotkeyFormatError(f"「{text}」は開始ホットキーの形式ではありません（例: Ctrl+Shift+I）。")
    modifiers = 0
    for part in parts[:-1]:
        modifier = key_names.lookup_modifier(part)
        if modifier is None:
            raise HotkeyFormatError(
                f"「{part}」は修飾キーではありません。Ctrl / Shift / Alt を使ってください。",
            )
        flag = _MODIFIER_FLAGS.get(modifier.name)
        if flag is None:
            raise HotkeyFormatError(
                f"{modifier.label} は開始ホットキーに使えません"
                "（Windows のショートカットと重なるため）。Ctrl / Shift / Alt を使ってください。",
            )
        modifiers |= flag
    key_part = parts[-1]
    if key_names.lookup_modifier(key_part) is not None:
        raise HotkeyFormatError(
            "最後に修飾キー以外のキーを書いてください（例: Ctrl+Shift+I）。",
        )
    vk = _key_to_vk(key_part)
    if vk is None:
        raise HotkeyFormatError(f"「{key_part}」はキー名ではありません。")
    if modifiers == 0:
        raise HotkeyFormatError(
            "開始ホットキーには Ctrl / Shift / Alt のいずれかを含めてください。",
        )
    return HotkeySpec(modifiers=modifiers, vk=vk)


def hotkey_error(line: str) -> str | None:
    """開始ホットキーとして使えないときの説明。使えるときは None。"""
    try:
        parse_hotkey_strict(line)
    except HotkeyFormatError as exc:
        return str(exc)
    return None


def parse_hotkey(line: str) -> HotkeySpec:
    """ホットキー文字列を HotkeySpec に変換する。解釈できなければ既定値。

    config.json の読込など、壊れた値でも起動を続けたい場面で使う。
    利用者の入力を確かめるときは parse_hotkey_strict / hotkey_error を使う。
    """
    try:
        return parse_hotkey_strict(line or DEFAULT_HOTKEY)
    except HotkeyFormatError:
        return parse_hotkey_strict(DEFAULT_HOTKEY)


def _vk_label(vk: int) -> str:
    key = key_names.key_from_vk(vk)
    return key.label if key is not None else f"VK{vk}"


def format_hotkey(spec: HotkeySpec) -> str:
    """HotkeySpec を保存用の正式表記にする（別名は正式名になる）。"""
    mods = "+".join(
        label for flag, label in _MODIFIER_DISPLAY_ORDER if spec.modifiers & flag
    )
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
