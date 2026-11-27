"""OS ショートカットの効果確認と Shell API フォールバック（Q-18: 表で一般化）。

Win キーを含むショートカットは、キーを送っても OS 側で効かないことがある
（開始ホットキーの押し残し、フォーカスの状態など）。そこで、効果を確かめる方法と
同じ効果を Shell から起こす方法が分かっているショートカットを 1 つの表にまとめる。

- 効果確認（effect_visible）: 送ったあと、その効果が画面に出たか
- 代わりの起動（launch）: キー送信に失敗した／効果が出ないとき、Shell から起こす
- 送信後に確かめるか（verify_after_send）: True のものだけ、送信後に効果を確かめ、
  出ていなければ代わりの起動を 1 回試す

新しいショートカットに対応するときは SHELL_SHORTCUTS に 1 行足すだけでよい。
表に無いショートカット（Win+Tab など）は、キーを送って成功とする。
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass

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


def _foreground_hwnd() -> int:
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    return int(user32.GetForegroundWindow() or 0)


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


def _foreground_class_is(*class_names: str) -> bool:
    """前面ウィンドウのクラス名がいずれかに一致するか。"""
    return _foreground_class() in class_names


def _foreground_process_is(*exe_names: str) -> bool:
    """前面ウィンドウのプロセス名（小文字）がいずれかに一致するか。"""
    from src.infra.win_key import window_process_name

    hwnd = _foreground_hwnd()
    exe = window_process_name(hwnd) if hwnd else ""
    return exe in exe_names


def _window_class_exists(class_name: str) -> bool:
    """そのクラス名のトップレベルウィンドウがあるか（前面でなくてよい）。"""
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.FindWindowW.restype = ctypes.c_void_p
    return bool(user32.FindWindowW(class_name, None))


def _screen_clip_visible() -> bool:
    """Shift+Win+S の切り取りホストが見えるか。"""
    return _window_class_exists("ScreenClippingHost")


@dataclass(frozen=True)
class ShellShortcut:
    """効果確認・代わりの起動が分かっている OS ショートカット 1 つ。"""

    hold: frozenset[str]
    action: str
    name: str
    launch: Callable[[], bool]
    effect_visible: Callable[[], bool] | None = None
    verify_after_send: bool = False


# 表の関数は呼ぶときにモジュールの関数を引く（テストで差し替えられるよう lambda で包む）。
SHELL_SHORTCUTS: tuple[ShellShortcut, ...] = (
    ShellShortcut(
        hold=frozenset({"win"}),
        action="e",
        name="エクスプローラー",
        launch=lambda: _launch_process(["explorer.exe"]),
        effect_visible=lambda: _foreground_class_is("CabinetWClass"),
        verify_after_send=True,
    ),
    ShellShortcut(
        hold=frozenset({"shift", "win"}),
        action="s",
        name="画面の切り取り",
        launch=lambda: _launch_uri("ms-screenclip:"),
        effect_visible=lambda: _screen_clip_visible(),
        verify_after_send=True,
    ),
    # Win+R / Win+I は効果の見分け方（ダイアログのクラス・プロセス名）は分かっているが、
    # 環境差の確認が済んでいないため、送信後の確認はまだしない（送信失敗時の代替のみ）。
    ShellShortcut(
        hold=frozenset({"win"}),
        action="r",
        name="ファイル名を指定して実行",
        launch=lambda: _launch_process(["explorer.exe", RUN_DIALOG_GUID]),
        effect_visible=lambda: _foreground_class_is("#32770"),
    ),
    ShellShortcut(
        hold=frozenset({"win"}),
        action="i",
        name="設定",
        launch=lambda: _launch_uri("ms-settings:"),
        effect_visible=lambda: _foreground_process_is(
            "systemsettings.exe",
            "applicationframehost.exe",
        ),
    ),
)


def find_shell_shortcut(
    hold_names: list[str],
    action_keys: list[str],
) -> ShellShortcut | None:
    """表にあるショートカットなら返す（押下キーの順序は問わない）。"""
    mods = frozenset(name.casefold() for name in hold_names)
    actions = [key.casefold() for key in action_keys]
    if len(actions) != 1:
        return None
    for shortcut in SHELL_SHORTCUTS:
        if shortcut.hold == mods and shortcut.action == actions[0]:
            return shortcut
    return None


def is_known_shell_shortcut(
    hold_names: list[str],
    action_keys: list[str],
) -> bool:
    """Shell フォールバック対象のショートカットか。"""
    return find_shell_shortcut(hold_names, action_keys) is not None


def shortcut_effect_visible(
    hold_names: list[str],
    action_keys: list[str],
) -> bool:
    """表のショートカットの効果が見えるか。見分け方が無ければ False。"""
    shortcut = find_shell_shortcut(hold_names, action_keys)
    if shortcut is None or shortcut.effect_visible is None:
        return False
    return bool(shortcut.effect_visible())


def try_shell_shortcut_fallback(
    hold_names: list[str],
    action_keys: list[str],
) -> bool:
    """表のショートカットを Shell API で起動する。表に無ければ False。"""
    shortcut = find_shell_shortcut(hold_names, action_keys)
    if shortcut is None:
        return False
    ok = bool(shortcut.launch())
    debug_log("shell_shortcut.fallback", name=shortcut.name, ok=ok)
    return ok


def confirm_verifiable_shortcut(
    hold_names: list[str],
    action_keys: list[str],
    *,
    verify_sec: float = SHORTCUT_VERIFY_SEC,
    already_fell_back: bool = False,
) -> bool:
    """送信後に効果を確かめる（表で verify_after_send のものだけ）。

    見えないときは代わりの起動を 1 回試し、まだ見えなければ失敗。
    表に無い・確かめ方が無い組み合わせ（Win+Tab など）は成功のままにする。
    """
    shortcut = find_shell_shortcut(hold_names, action_keys)
    if (
        shortcut is None
        or not shortcut.verify_after_send
        or shortcut.effect_visible is None
    ):
        return True
    if verify_sec > 0:
        time.sleep(verify_sec)
    if shortcut_effect_visible(hold_names, action_keys):
        return True
    if already_fell_back or not try_shell_shortcut_fallback(
        hold_names,
        action_keys,
    ):
        return False
    if verify_sec > 0:
        time.sleep(verify_sec)
    return bool(shortcut_effect_visible(hold_names, action_keys))


def ensure_shell_shortcut(
    hold_names: list[str],
    action_keys: list[str],
    *,
    verify_sec: float = SHORTCUT_VERIFY_SEC,
) -> bool:
    """送信後に効果を確かめ、無ければ代わりに起動する（確かめ方のある表の項目すべて）。"""
    shortcut = find_shell_shortcut(hold_names, action_keys)
    if shortcut is None or shortcut.effect_visible is None:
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
