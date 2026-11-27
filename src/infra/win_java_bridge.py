"""Java Access Bridge (JAB) による Swing/AWT テキスト収集。"""

from __future__ import annotations

import ctypes
import glob
import os
from ctypes import wintypes
from pathlib import Path

from src.infra.win_accessible import AccessibleTextSnapshot, split_text_fragments
from src.paths import app_dir

user32 = ctypes.windll.user32

A11Y_PROPS_PATH = Path.home() / ".accessibility.properties"
A11Y_PROPS_CONTENT = (
    "assistive_technologies=com.sun.java.accessibility.AccessBridge\n"
    "screen_magnifier_present=true\n"
)

JAVA_CLASS_PREFIXES = (
    "SunAwt",
    "JComponent",
    "javax.swing",
    "java.awt",
)

_MAX_DEPTH = 64
_MAX_TEXT_LEN = 10240
_MAX_STRING_SIZE = 1024
_SHORT_STRING_SIZE = 256

JOBJECT64 = ctypes.c_int64
WCHAR = wintypes.WCHAR

_bridge_dll: ctypes.CDLL | None = None
_bridge_ready = False
_bridge_failed = False


class AccessibleContextInfo(ctypes.Structure):
    """JAB AccessibleContextInfo。"""

    _fields_ = [
        ("name", WCHAR * _MAX_STRING_SIZE),
        ("description", WCHAR * _MAX_STRING_SIZE),
        ("role", WCHAR * _SHORT_STRING_SIZE),
        ("role_en_US", WCHAR * _SHORT_STRING_SIZE),
        ("states", WCHAR * _SHORT_STRING_SIZE),
        ("states_en_US", WCHAR * _SHORT_STRING_SIZE),
        ("indexInParent", ctypes.c_int),
        ("childrenCount", ctypes.c_int),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("accessibleComponent", wintypes.BOOL),
        ("accessibleAction", wintypes.BOOL),
        ("accessibleSelection", wintypes.BOOL),
        ("accessibleText", wintypes.BOOL),
        ("accessibleValue", wintypes.BOOL),
    ]


class AccessibleTextInfo(ctypes.Structure):
    """JAB AccessibleTextInfo。"""

    _fields_ = [
        ("charCount", ctypes.c_int),
        ("caretIndex", ctypes.c_int),
        ("indexAtPoint", ctypes.c_int),
    ]


def is_java_window_class(class_name: str) -> bool:
    """Win32 クラス名が Java/Swing 由来か判定する。"""
    if not class_name:
        return False
    return class_name.startswith(JAVA_CLASS_PREFIXES)


def _jab_dir() -> Path:
    return app_dir() / "jab"


def _iter_bridge_dll_paths() -> list[Path]:
    """WindowsAccessBridge-64.dll の探索パス。"""
    paths: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        key = str(path).casefold()
        if key not in seen:
            seen.add(key)
            paths.append(path)

    add(_jab_dir() / "WindowsAccessBridge-64.dll")

    java_home = os.environ.get("JAVA_HOME", "").strip()
    if java_home:
        root = Path(java_home)
        add(root / "bin" / "WindowsAccessBridge-64.dll")
        add(root / "jre" / "bin" / "WindowsAccessBridge-64.dll")

    for pattern in (
        r"C:\Program Files\Java\*\bin\WindowsAccessBridge-64.dll",
        r"C:\Program Files\Java\*\jre\bin\WindowsAccessBridge-64.dll",
        r"C:\Program Files (x86)\Java\*\bin\WindowsAccessBridge-64.dll",
        r"C:\Program Files\Eclipse Adoptium\*\bin\WindowsAccessBridge-64.dll",
        r"C:\Program Files\Microsoft\jdk-*\bin\WindowsAccessBridge-64.dll",
        r"C:\Program Files\Amazon Corretto\*\bin\WindowsAccessBridge-64.dll",
        r"C:\Program Files\Zulu\*\bin\WindowsAccessBridge-64.dll",
    ):
        for match in glob.glob(pattern):
            add(Path(match))
    return paths


def ensure_access_bridge_enabled() -> None:
    """~/.accessibility.properties で JAB を有効化する（ABE 相当）。"""
    try:
        if A11Y_PROPS_PATH.is_file():
            current = A11Y_PROPS_PATH.read_text(encoding="utf-8")
            if current.strip() == A11Y_PROPS_CONTENT.strip():
                return
        A11Y_PROPS_PATH.write_text(A11Y_PROPS_CONTENT, encoding="utf-8")
    except OSError:
        pass


def _bind_bridge_functions(dll: ctypes.CDLL) -> None:
    """JAB DLL の関数シグネチャを設定する。"""
    prototypes: list[tuple[str, object, list[object]]] = [
        ("Windows_run", None, []),
        ("initializeAccessBridge", None, []),
        ("isJavaWindow", wintypes.BOOL, [wintypes.HWND]),
        (
            "getAccessibleContextFromHWND",
            wintypes.BOOL,
            [wintypes.HWND, ctypes.POINTER(ctypes.c_long), ctypes.POINTER(JOBJECT64)],
        ),
        (
            "getAccessibleContextInfo",
            wintypes.BOOL,
            [ctypes.c_long, JOBJECT64, ctypes.POINTER(AccessibleContextInfo)],
        ),
        (
            "getAccessibleChildFromContext",
            JOBJECT64,
            [ctypes.c_long, JOBJECT64, ctypes.c_int],
        ),
        (
            "getAccessibleTextInfo",
            wintypes.BOOL,
            [
                ctypes.c_long,
                JOBJECT64,
                ctypes.POINTER(AccessibleTextInfo),
                ctypes.c_int,
                ctypes.c_int,
            ],
        ),
        (
            "getAccessibleTextRange",
            wintypes.BOOL,
            [
                ctypes.c_long,
                JOBJECT64,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_short,
            ],
        ),
        (
            "getCurrentAccessibleValueFromContext",
            wintypes.BOOL,
            [
                ctypes.c_long,
                JOBJECT64,
                wintypes.LPWSTR,
                ctypes.c_short,
            ],
        ),
    ]
    for name, restype, argtypes in prototypes:
        fn = getattr(dll, name, None)
        if fn is None:
            continue
        fn.restype = restype
        fn.argtypes = argtypes


def initialize_java_access_bridge() -> bool:
    """JAB を初期化する。Tkinter メインスレッドから呼ぶ。"""
    global _bridge_dll, _bridge_ready, _bridge_failed

    if _bridge_ready:
        return True
    if _bridge_failed:
        return False

    ensure_access_bridge_enabled()

    dll: ctypes.CDLL | None = None
    for path in _iter_bridge_dll_paths():
        if not path.is_file():
            continue
        try:
            dll = ctypes.CDLL(str(path))
            break
        except OSError:
            continue

    if dll is None:
        _bridge_failed = True
        return False

    _bind_bridge_functions(dll)

    started = False
    for name in ("Windows_run", "initializeAccessBridge"):
        fn = getattr(dll, name, None)
        if fn is None:
            continue
        try:
            fn()
            started = True
            break
        except OSError:
            continue

    if not started:
        _bridge_failed = True
        return False

    _bridge_dll = dll
    _bridge_ready = True
    return True


def is_java_window(hwnd: int) -> bool:
    """JAB またはクラス名で Java ウィンドウか判定する。"""
    if initialize_java_access_bridge() and _bridge_dll is not None:
        try:
            if _bridge_dll.isJavaWindow(wintypes.HWND(hwnd)):
                return True
        except OSError:
            pass
    from src.infra.win_window import _get_class_name

    return is_java_window_class(_get_class_name(hwnd))


def _context_from_hwnd(hwnd: int) -> tuple[int, int] | None:
    if not initialize_java_access_bridge() or _bridge_dll is None:
        return None
    vm_id = ctypes.c_long(0)
    acc = JOBJECT64(0)
    try:
        ok = _bridge_dll.getAccessibleContextFromHWND(
            wintypes.HWND(hwnd),
            ctypes.byref(vm_id),
            ctypes.byref(acc),
        )
    except OSError:
        return None
    if not ok or not vm_id.value or not acc.value:
        return None
    return vm_id.value, int(acc.value)


def _decode_text_range(vm_id: int, acc: int, start: int, end: int) -> str:
    if end < start:
        return ""
    length = end - start + 1
    if length <= 0 or length > _MAX_TEXT_LEN:
        return ""
    buf = ctypes.create_string_buffer(length * 2 + 2)
    try:
        ok = _bridge_dll.getAccessibleTextRange(  # type: ignore[union-attr]
            vm_id,
            JOBJECT64(acc),
            start,
            end,
            buf,
            ctypes.c_short(length),
        )
    except OSError:
        return ""
    if not ok:
        return ""
    try:
        return buf.raw[: length * 2].decode("utf-16-le", errors="ignore").strip()
    except UnicodeDecodeError:
        return ""


def _context_text(vm_id: int, acc: int) -> str:
    info = AccessibleTextInfo()
    try:
        ok = _bridge_dll.getAccessibleTextInfo(  # type: ignore[union-attr]
            vm_id,
            JOBJECT64(acc),
            ctypes.byref(info),
            0,
            0,
        )
    except OSError:
        return ""
    if not ok or info.charCount <= 0:
        return ""
    end = min(info.charCount - 1, _MAX_TEXT_LEN - 1)
    return _decode_text_range(vm_id, acc, 0, end)


def _context_value(vm_id: int, acc: int) -> str:
    buf = ctypes.create_unicode_buffer(_MAX_STRING_SIZE)
    try:
        ok = _bridge_dll.getCurrentAccessibleValueFromContext(  # type: ignore[union-attr]
            vm_id,
            JOBJECT64(acc),
            buf,
            _MAX_STRING_SIZE,
        )
    except OSError:
        return ""
    if not ok:
        return ""
    return buf.value.strip()


def _add_strings(
    values: list[str],
    *,
    descriptions: list[str],
    display_texts: list[str],
    seen: set[str],
    desc_only: bool = False,
) -> None:
    for value in values:
        for fragment in split_text_fragments(value):
            if not fragment or fragment in seen:
                continue
            seen.add(fragment)
            if desc_only:
                descriptions.append(fragment)
            else:
                display_texts.append(fragment)


def _walk_context(
    vm_id: int,
    acc: int,
    depth: int,
    descriptions: list[str],
    display_texts: list[str],
    seen: set[str],
) -> None:
    if depth > _MAX_DEPTH or not acc or _bridge_dll is None:
        return

    info = AccessibleContextInfo()
    try:
        ok = _bridge_dll.getAccessibleContextInfo(
            vm_id,
            JOBJECT64(acc),
            ctypes.byref(info),
        )
    except OSError:
        return
    if not ok:
        return

    desc_text = str(info.description).strip()
    if desc_text:
        _add_strings(
            [desc_text],
            descriptions=descriptions,
            display_texts=display_texts,
            seen=seen,
            desc_only=True,
        )

    for field in (
        str(info.name),
        str(info.role),
        str(info.states),
    ):
        if field.strip():
            _add_strings(
                [field],
                descriptions=descriptions,
                display_texts=display_texts,
                seen=seen,
            )

    if info.accessibleText:
        text = _context_text(vm_id, acc)
        if text:
            _add_strings(
                [text],
                descriptions=descriptions,
                display_texts=display_texts,
                seen=seen,
            )

    if info.accessibleValue:
        value = _context_value(vm_id, acc)
        if value:
            _add_strings(
                [value],
                descriptions=descriptions,
                display_texts=display_texts,
                seen=seen,
            )

    child_count = min(max(0, int(info.childrenCount)), _MAX_DEPTH * 8)
    for index in range(child_count):
        try:
            child = int(
                _bridge_dll.getAccessibleChildFromContext(
                    vm_id,
                    JOBJECT64(acc),
                    index,
                )
            )
        except OSError:
            continue
        if child:
            _walk_context(
                vm_id,
                child,
                depth + 1,
                descriptions,
                display_texts,
                seen,
            )


def collect_java_accessible_snapshot(hwnd: int) -> AccessibleTextSnapshot:
    """Java ウィンドウから JAB 経由で表示テキストを収集する。"""
    descriptions: list[str] = []
    display_texts: list[str] = []
    seen: set[str] = set()

    if not is_java_window(hwnd):
        return AccessibleTextSnapshot(
            descriptions=tuple(descriptions),
            display_texts=tuple(display_texts),
        )

    context = _context_from_hwnd(hwnd)
    if context is None:
        return AccessibleTextSnapshot(
            descriptions=tuple(descriptions),
            display_texts=tuple(display_texts),
        )

    vm_id, acc = context
    _walk_context(vm_id, acc, 0, descriptions, display_texts, seen)
    return AccessibleTextSnapshot(
        descriptions=tuple(descriptions),
        display_texts=tuple(display_texts),
    )
