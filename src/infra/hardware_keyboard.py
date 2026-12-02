"""SendInput によるハードウェアレベル（ paced 逐次）キー送信。"""

from __future__ import annotations

import time
from typing import Callable

from src.infra.app_log import write_exception
from src.infra.debug_log import debug_log

DEFAULT_STEP_DELAY_MS = 50
DEFAULT_STEP_DELAY_SEC = DEFAULT_STEP_DELAY_MS / 1000.0
_configured_step_delay_sec = DEFAULT_STEP_DELAY_SEC


def configure_step_delay_ms(ms: int) -> None:
    """SendInput 間隔（ms）を設定する。

    実行エンジンが実行の間だけ設定し、終了時に step_delay_reset で既定へ戻す（R-36）。
    設定の読込・変更ではプロセス全体の値を書き換えない（実行ごとに ExecutionContext から渡す）。
    """
    global _configured_step_delay_sec
    _configured_step_delay_sec = max(0, int(ms)) / 1000.0


def step_delay_reset() -> None:
    """SendInput 間隔を既定に戻す。"""
    global _configured_step_delay_sec
    _configured_step_delay_sec = DEFAULT_STEP_DELAY_SEC


def configured_step_delay_sec() -> float:
    """現在のプロセス既定 SendInput 間隔（秒）。"""
    return _configured_step_delay_sec


def normalize_step_delay_ms(value: object, default: int = DEFAULT_STEP_DELAY_MS) -> int:
    """キー送信間隔 ms を正規化する。"""
    try:
        return max(0, int(str(value).strip() or str(default)))
    except (TypeError, ValueError):
        return default


def _failsafe_check() -> None:
    """キー送信直前に FAILSAFE を確認する。"""
    from src.infra.win_keyboard import _check_failsafe

    _check_failsafe()


def _vk_is_extended(vk: int, requested: bool = False) -> bool:
    """Win と、呼び出し側が拡張指定したキーを EXTENDEDKEY にする。"""
    from src.infra.win_keyboard import WIN_EXTENDED_VKS

    return bool(requested) or vk in WIN_EXTENDED_VKS


def _hold_down(
    vk: int,
    pressed: list[tuple[int, bool]],
    *,
    step_delay_sec: float,
    on_event: Callable[[int, bool], None] | None,
) -> None:
    """修飾キーを押し、離すときと同じ拡張フラグを記録する。"""
    from src.infra.win_keyboard import _send_vk_hardware

    _failsafe_check()
    extended = _vk_is_extended(vk)
    _send_vk_hardware(
        vk,
        key_up=False,
        extended=extended,
        on_event=on_event,
    )
    pressed.append((vk, extended))
    time.sleep(step_delay_sec)


def send_chord_shell(
    modifier_vks: list[int],
    action_vks: list[int],
    *,
    action_extended_flags: list[bool] | None = None,
    step_delay_sec: float | None = None,
    on_event: Callable[[int, bool], None] | None = None,
) -> None:
    """修飾キー→アクションキーを順に DOWN し、逆順で UP する。

    Shift+Win+S 等の OS ショートカット向け。
    Home 等は action_extended_flags で KEYEVENTF_EXTENDEDKEY を付ける。
    """
    from src.infra.win_keyboard import _send_vk_hardware

    delay = (
        configured_step_delay_sec()
        if step_delay_sec is None
        else step_delay_sec
    )
    pressed: list[tuple[int, bool]] = []
    flags = list(action_extended_flags or [])
    try:
        for vk in modifier_vks:
            _failsafe_check()
            extended = _vk_is_extended(vk)
            _send_vk_hardware(
                vk,
                key_up=False,
                extended=extended,
                on_event=on_event,
            )
            pressed.append((vk, extended))
            time.sleep(delay)
        for index, vk in enumerate(action_vks):
            _failsafe_check()
            requested = flags[index] if index < len(flags) else False
            extended = _vk_is_extended(vk, requested)
            _send_vk_hardware(
                vk,
                key_up=False,
                extended=extended,
                on_event=on_event,
            )
            pressed.append((vk, extended))
            time.sleep(delay)
        while pressed:
            vk, extended = pressed[-1]
            _failsafe_check()
            _send_vk_hardware(
                vk,
                key_up=True,
                extended=extended,
                on_event=on_event,
            )
            pressed.pop()
            time.sleep(delay)
    finally:
        _release_all_pressed(
            pressed,
            step_delay_sec=delay,
            on_event=on_event,
        )


def send_chord_hotkey(
    modifier_vks: list[int],
    action_vk: int,
    *,
    repeat: int = 1,
    action_extended: bool = False,
    step_delay_sec: float | None = None,
    on_event: Callable[[int, bool], None] | None = None,
) -> None:
    """修飾キーを押したままアクションキーを repeat 回タップする。"""
    from src.infra.win_keyboard import _send_vk_hardware

    if repeat < 1:
        return
    delay = (
        configured_step_delay_sec()
        if step_delay_sec is None
        else step_delay_sec
    )
    pressed: list[tuple[int, bool]] = []
    try:
        for vk in modifier_vks:
            _hold_down(
                vk,
                pressed,
                step_delay_sec=delay,
                on_event=on_event,
            )
        for _ in range(repeat):
            _failsafe_check()
            _send_vk_hardware(
                action_vk,
                key_up=False,
                extended=action_extended,
                on_event=on_event,
            )
            pressed.append((action_vk, action_extended))
            time.sleep(delay)
            _failsafe_check()
            _send_vk_hardware(
                action_vk,
                key_up=True,
                extended=action_extended,
                on_event=on_event,
            )
            pressed.pop()
            time.sleep(delay)
    finally:
        _release_all_pressed(
            pressed,
            step_delay_sec=delay,
            on_event=on_event,
        )


def send_chord_hold(
    modifier_vks: list[int],
    action_vks: list[int],
    *,
    action_extended_flags: list[bool] | None = None,
    step_delay_sec: float | None = None,
    on_event: Callable[[int, bool], None] | None = None,
) -> None:
    """修飾キー長押しのまま各アクションキーを順にタップする。"""
    from src.infra.win_keyboard import _send_vk_hardware

    delay = (
        configured_step_delay_sec()
        if step_delay_sec is None
        else step_delay_sec
    )
    flags = list(action_extended_flags or [])
    pressed: list[tuple[int, bool]] = []
    try:
        for vk in modifier_vks:
            _hold_down(
                vk,
                pressed,
                step_delay_sec=delay,
                on_event=on_event,
            )
        for index, vk in enumerate(action_vks):
            ext = flags[index] if index < len(flags) else False
            _failsafe_check()
            _send_vk_hardware(
                vk,
                key_up=False,
                extended=ext,
                on_event=on_event,
            )
            pressed.append((vk, ext))
            time.sleep(delay)
            _failsafe_check()
            _send_vk_hardware(
                vk,
                key_up=True,
                extended=ext,
                on_event=on_event,
            )
            pressed.pop()
            time.sleep(delay)
    finally:
        _release_all_pressed(
            pressed,
            step_delay_sec=delay,
            on_event=on_event,
        )


def send_chord_from_names(
    mod_names: list[str],
    action_names: list[str],
    *,
    repeat: int = 1,
    step_delay_sec: float | None = None,
) -> None:
    """修飾キー名・アクションキー名からハードウェアレベル送信する。"""
    from src.infra.win_keyboard import (
        EXTENDED_KEYS,
        HOTKEY_MOD_MAP,
        HOTKEY_MOD_PRESS_ORDER,
        KeyboardError,
        _check_failsafe,
        _grant_foreground_permission,
        _ordered_hotkey_modifiers,
        _resolve_key_vk,
    )

    delay = (
        configured_step_delay_sec()
        if step_delay_sec is None
        else step_delay_sec
    )
    if not action_names:
        raise KeyboardError("送信するキーがありません")
    # 押したままにするキー: 修飾キーは OS 向けの順（Win → Ctrl → Alt → Shift）、
    # 修飾キー以外（[A+B+C] の A・B 等）はその後ろに記述順で押す。
    normalized_holds = [name.casefold() for name in mod_names]
    modifier_names = [
        name for name in normalized_holds if name in HOTKEY_MOD_MAP
    ]
    mod_vks = _ordered_hotkey_modifiers(modifier_names)
    expected_mods = [
        name for name in HOTKEY_MOD_PRESS_ORDER if name in modifier_names
    ]
    if len(mod_vks) != len(expected_mods):
        raise KeyboardError("修飾キー指定が不正です")
    for name in normalized_holds:
        if name in HOTKEY_MOD_MAP:
            continue
        vk = _resolve_key_vk(name)
        if vk is None:
            raise KeyboardError(f"キーが解決できません: {name}")
        if vk not in mod_vks:
            mod_vks.append(vk)

    action_vks: list[int] = []
    for name in action_names:
        vk = _resolve_key_vk(name)
        if vk is None:
            raise KeyboardError(f"キーが解決できません: {name}")
        action_vks.append(vk)

    _check_failsafe()
    _grant_foreground_permission()

    has_win = "win" in mod_names
    debug_log(
        "hardware_keyboard.send_chord",
        mods=mod_names,
        actions=action_names,
        repeat=repeat,
        has_win=has_win,
        step_delay_sec=delay,
    )

    if len(action_vks) == 1 and repeat > 1:
        send_chord_hotkey(
            mod_vks,
            action_vks[0],
            repeat=repeat,
            action_extended=action_names[0].casefold() in EXTENDED_KEYS,
            step_delay_sec=delay,
        )
        return

    if has_win and len(action_vks) == 1:
        send_chord_shell(
            mod_vks,
            action_vks,
            action_extended_flags=[
                action_names[0].casefold() in EXTENDED_KEYS
            ],
            step_delay_sec=delay,
        )
        return

    send_chord_hold(
        mod_vks,
        action_vks,
        action_extended_flags=[
            name.casefold() in EXTENDED_KEYS for name in action_names
        ],
        step_delay_sec=delay,
    )


def _release_all_pressed(
    pressed: list[tuple[int, bool]],
    *,
    step_delay_sec: float,
    on_event: Callable[[int, bool], None] | None,
) -> None:
    """押下済みキーをすべて上げる。失敗しても残りは試し、最後に例外にする。"""
    from src.infra.win_keyboard import KeyboardError, _send_vk_hardware

    failed: list[int] = []
    for vk, extended in reversed(pressed):
        try:
            _send_vk_hardware(
                vk,
                key_up=True,
                extended=extended,
                on_event=on_event,
            )
            time.sleep(step_delay_sec)
        except Exception as exc:  # noqa: BLE001 - 残りのキーも解放を試みる
            failed.append(vk)
            write_exception("warning", "hardware_keyboard.release_failed", exc)
    if failed:
        raise KeyboardError("修飾キーを解放できませんでした")


def release_stuck_modifiers() -> list[int]:
    """実行終了時に残りがちな修飾キーを上げる。

    失敗しても例外にしない。解放に失敗した VK 一覧を返す。
    """
    from src.infra.win_keyboard import (
        STUCK_MODIFIER_VKS,
        WIN_EXTENDED_VKS,
        _send_vk_hardware,
    )

    failed: list[int] = []
    for vk in STUCK_MODIFIER_VKS:
        try:
            _send_vk_hardware(
                vk,
                key_up=True,
                extended=vk in WIN_EXTENDED_VKS,
            )
        except Exception:
            failed.append(vk)
            debug_log(
                "hardware_keyboard.release_stuck_failed",
                vk=vk,
            )
    return failed
