"""OS ショートカットの Shell API フォールバック。"""

from __future__ import annotations

import subprocess
import time

from src.infra.debug_log import debug_log

RUN_DIALOG_GUID = "shell:::{2559a1f3-21d7-11d4-bdaf-00c04f60b9f0}"
SHORTCUT_VERIFY_SEC = 0.35


def _launch_uri(uri: str) -> bool:
    """URI スキームを起動する。"""
    try:
        completed = subprocess.run(
            ["cmd", "/c", "start", "", uri],
            check=False,
            timeout=10,
            capture_output=True,
        )
        ok = completed.returncode == 0
        debug_log("shell_shortcut.launch", uri=uri, ok=ok)
        return ok
    except OSError as exc:
        debug_log("shell_shortcut.launch.error", uri=uri, error=str(exc))
        return False


def _launch_process(args: list[str]) -> bool:
    """プロセスを起動する。"""
    try:
        subprocess.Popen(args, close_fds=True)
        debug_log("shell_shortcut.process", args=args, ok=True)
        return True
    except OSError as exc:
        debug_log("shell_shortcut.process.error", args=args, error=str(exc))
        return False


def _mods_and_actions(
    hold_names: list[str],
    action_keys: list[str],
) -> tuple[frozenset[str], list[str]]:
    mods = frozenset(name.casefold() for name in hold_names)
    actions = [key.casefold() for key in action_keys]
    return mods, actions


def is_known_shell_shortcut(
    hold_names: list[str],
    action_keys: list[str],
) -> bool:
    """Shell フォールバック対象のショートカットか。"""
    mods, actions = _mods_and_actions(hold_names, action_keys)
    if mods == {"shift", "win"} and actions == ["s"]:
        return True
    if mods == {"win"} and actions in (["e"], ["r"], ["i"]):
        return True
    return False


def _foreground_class() -> str:
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    hwnd = int(user32.GetForegroundWindow() or 0)
    if not hwnd:
        return ""
    buffer = ctypes.create_unicode_buffer(256)
    if user32.GetClassNameW(hwnd, buffer, 256) <= 0:
        return ""
    return buffer.value


def shortcut_effect_visible(
    hold_names: list[str],
    action_keys: list[str],
) -> bool:
    """既知ショートカットの効果が見えるか。"""
    mods, actions = _mods_and_actions(hold_names, action_keys)
    class_name = _foreground_class()
    if mods == {"win"} and actions == ["e"]:
        return class_name == "CabinetWClass"
    if mods == {"win"} and actions == ["r"]:
        return class_name == "#32770"
    if mods == {"win"} and actions == ["i"]:
        from src.infra.win_key import window_process_name
        from src.infra.win_keyboard import user32

        hwnd = int(user32.GetForegroundWindow() or 0)
        exe = window_process_name(hwnd) if hwnd else ""
        return exe in {"systemsettings.exe", "applicationframehost.exe"}
    return False


def try_shell_shortcut_fallback(
    hold_names: list[str],
    action_keys: list[str],
) -> bool:
    """既知の OS ショートカットを Shell API で起動する。"""
    mods, actions = _mods_and_actions(hold_names, action_keys)

    if mods == {"shift", "win"} and actions == ["s"]:
        return _launch_uri("ms-screenclip:")
    if mods == {"win"} and actions == ["e"]:
        return _launch_process(["explorer.exe"])
    if mods == {"win"} and actions == ["r"]:
        return _launch_process(["explorer.exe", RUN_DIALOG_GUID])
    if mods == {"win"} and actions == ["i"]:
        return _launch_uri("ms-settings:")
    return False


def _screen_clip_visible() -> bool:
    """Shift+Win+S の切り取りホストが見えるか。"""
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.FindWindowW.restype = ctypes.c_void_p
    return bool(user32.FindWindowW("ScreenClippingHost", None))


def confirm_verifiable_shortcut(
    hold_names: list[str],
    action_keys: list[str],
    *,
    verify_sec: float = SHORTCUT_VERIFY_SEC,
    already_fell_back: bool = False,
) -> bool:
    """Win+E と Shift+Win+S だけ効果を確認する。

    見えないときは Shell フォールバックを一度試し、まだ見えなければ失敗。
    Win+Tab など確認できない組み合わせは成功のままにする。
    """
    mods, actions = _mods_and_actions(hold_names, action_keys)
    if mods == {"win"} and actions == ["e"]:
        visible = lambda: shortcut_effect_visible(hold_names, action_keys)
    elif mods == {"shift", "win"} and actions == ["s"]:
        visible = _screen_clip_visible
    else:
        return True
    if verify_sec > 0:
        time.sleep(verify_sec)
    if visible():
        return True
    if already_fell_back or not try_shell_shortcut_fallback(
        hold_names,
        action_keys,
    ):
        return False
    if verify_sec > 0:
        time.sleep(verify_sec)
    return bool(visible())


def ensure_shell_shortcut(
    hold_names: list[str],
    action_keys: list[str],
    *,
    verify_sec: float = SHORTCUT_VERIFY_SEC,
) -> bool:
    """送信後に効果を確認し、無ければ Shell フォールバックする。"""
    mods, actions = _mods_and_actions(hold_names, action_keys)
    if not (mods == {"win"} and actions in (["e"], ["r"], ["i"])):
        return True
    if verify_sec > 0:
        time.sleep(verify_sec)
    if shortcut_effect_visible(hold_names, action_keys):
        return True
    ok = try_shell_shortcut_fallback(hold_names, action_keys)
    debug_log(
        "shell_shortcut.ensure",
        hold=hold_names,
        actions=action_keys,
        fallback=ok,
    )
    return ok
