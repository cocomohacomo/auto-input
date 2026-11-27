"""キー組み合わせ（KeyChord）の内部表現。

RPA のキー操作は「押したままにするキー」と「その間に順に押して離すキー」の
2 つで表せる。`[Ctrl+C]`・`^c`・`[Alt+Tab*3]`・`[(Ctrl+Win)+Right]` など
記法が違っても、意味が同じなら同じ KeyChord・同じ内部トークンになる。

内部トークン形式: ``chord:<押下キー+...>|<アクション>|<アクション>...``

- 押下キー（hold）: 1 個以上。修飾キーは Ctrl → Alt → Shift → Win の順に並べ、
  修飾キー以外（英数など）はその後ろに記述順で並べる。重複は除く。
- アクション（actions）: 1 個以上。押下キーを押したまま、記述順に 1 回ずつ押して離す。
  `*N` は同じアクションを N 回並べたものとして持つ。

実際に OS へ押す順序（Win → Ctrl → Alt → Shift）は送信層が決める。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from src.domain import key_names

CHORD_PREFIX = "chord:"
# 修飾キーの並び（Ctrl → Alt → Shift → Win）と別名は、キー名の表（key_names）から作る。
MODIFIER_KEYS: tuple[str, ...] = tuple(key.name for key in key_names.MODIFIER_KEYS)
_MODIFIER_ALIASES: dict[str, str] = key_names.modifier_spellings()
CLIPBOARD_UPDATE_ACTIONS = frozenset({"c", "x"})


class KeyChordError(ValueError):
    """キー組み合わせとして成り立たない。"""


def _normalize_key_name(name: str) -> str:
    key = str(name).strip().casefold()
    if not key:
        raise KeyChordError("キー名が空です")
    if "|" in key or ":" in key:
        raise KeyChordError(f"キー名に使えない文字があります: {name}")
    return _MODIFIER_ALIASES.get(key, key)


def _canonical_hold(names: Iterable[str]) -> tuple[str, ...]:
    keys: list[str] = []
    for name in names:
        key = _normalize_key_name(name)
        if key not in keys:
            keys.append(key)
    modifiers = [key for key in MODIFIER_KEYS if key in keys]
    others = [key for key in keys if key not in MODIFIER_KEYS]
    return tuple(modifiers + others)


@dataclass(frozen=True)
class KeyChord:
    """押したままにするキーと、その間に押すキー列。"""

    hold: tuple[str, ...]
    actions: tuple[str, ...]

    @classmethod
    def of(
        cls,
        hold: Iterable[str],
        actions: Iterable[str],
    ) -> KeyChord:
        """名前を正規化して KeyChord を作る。"""
        canonical_hold = _canonical_hold(hold)
        canonical_actions = tuple(_normalize_key_name(key) for key in actions)
        if not canonical_hold:
            raise KeyChordError("押したままにするキーがありません")
        if not canonical_actions:
            raise KeyChordError("押したまま送るキーがありません")
        return cls(hold=canonical_hold, actions=canonical_actions)

    @property
    def modifiers(self) -> tuple[str, ...]:
        """押下キーのうち修飾キー（Ctrl → Alt → Shift → Win 順）。"""
        return tuple(key for key in self.hold if key in MODIFIER_KEYS)

    @property
    def extra_hold(self) -> tuple[str, ...]:
        """押下キーのうち修飾キー以外。"""
        return tuple(key for key in self.hold if key not in MODIFIER_KEYS)

    @property
    def has_win(self) -> bool:
        """Win を押したままにするか。"""
        return "win" in self.hold

    @property
    def is_uniform(self) -> bool:
        """アクションがすべて同じキーか（`*N` で表せるか）。"""
        return all(key == self.actions[0] for key in self.actions)

    @property
    def repeat(self) -> int:
        """同じキーの繰り返し回数。キーが混在するときは 1。"""
        return len(self.actions) if self.is_uniform else 1

    @property
    def spec(self) -> str:
        """押下キー＋先頭アクションの `ctrl+c` 形式（`*N` なし）。"""
        return "+".join(self.hold + self.actions[:1])

    @property
    def updates_clipboard(self) -> bool:
        """Ctrl+C / Ctrl+X のように、クリップボードを更新する操作か。"""
        return (
            self.hold == ("ctrl",)
            and self.actions[-1] in CLIPBOARD_UPDATE_ACTIONS
        )

    def to_token(self) -> str:
        """内部トークン文字列にする。"""
        return f"{CHORD_PREFIX}{'+'.join(self.hold)}|{'|'.join(self.actions)}"


def chord_token(hold: Iterable[str], actions: Iterable[str]) -> str:
    """押下キーとアクション列から内部トークンを作る。"""
    return KeyChord.of(hold, actions).to_token()


def repeated_chord_token(
    hold: Iterable[str],
    key: str,
    *,
    repeat: int = 1,
) -> str:
    """押下キーのまま key を repeat 回押す内部トークンを作る。"""
    if repeat < 1:
        raise KeyChordError("繰り返し回数は 1 以上にしてください")
    return chord_token(hold, [key] * repeat)


def is_chord_token(token: str) -> bool:
    """キー組み合わせトークンか。"""
    return token.startswith(CHORD_PREFIX)


def parse_chord_token(token: str) -> KeyChord:
    """内部トークンを KeyChord に戻す。"""
    if not is_chord_token(token):
        raise KeyChordError(f"キー組み合わせではありません: {token}")
    body = token[len(CHORD_PREFIX) :]
    hold_part, sep, action_part = body.partition("|")
    if not sep:
        raise KeyChordError(f"キー組み合わせではありません: {token}")
    return KeyChord.of(
        hold_part.split("+"),
        action_part.split("|"),
    )
