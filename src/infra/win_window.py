"""Win32 ウィンドウ列挙・アクティブ化。"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

from src.domain.models import WindowMatch, WindowTarget

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SendMessageW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.SendMessageW.restype = wintypes.LPARAM

SW_RESTORE = 9
SW_SHOW = 5
GW_OWNER = 4
GW_CHILD = 5
GW_HWNDNEXT = 2
GW_HWNDPREV = 3
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
VK_MENU = 0x12
WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E
LB_GETCOUNT = 0x018B
LB_GETTEXT = 0x0189
LB_GETTEXTLEN = 0x018A
CB_GETCOUNT = 0x0146
CB_GETLBTEXT = 0x0148
CB_GETLBTEXTLEN = 0x0149
LVM_FIRST = 0x1000
LVM_GETITEMCOUNT = LVM_FIRST + 4
LVM_GETITEMTEXTW = LVM_FIRST + 115
LVIF_TEXT = 0x0001
TVM_FIRST = 0x1100
TVM_GETNEXTITEM = TVM_FIRST + 1
TVM_GETITEMW = TVM_FIRST + 62
TVGN_ROOT = 0x0000
TVGN_CHILD = 0x0004
TVGN_NEXT = 0x0001
TVIF_TEXT = 0x0001
_MAX_LIST_ITEMS = 500
_MAX_LISTVIEW_ROWS = 200
_MAX_LISTVIEW_COLS = 16
_MAX_TREE_DEPTH = 64
_FALLBACK_TEXT_LEN = 4096
TCM_FIRST = 0x1300
TCM_GETITEMCOUNT = TCM_FIRST + 4
TCM_GETITEMW = TCM_FIRST + 60
TCIF_TEXT = 0x0001
SB_GETPARTS = 0x0406
SB_GETTEXTW = 0x040D
HDM_FIRST = 0x1200
HDM_GETITEMCOUNT = HDM_FIRST + 0
HDM_GETITEMW = HDM_FIRST + 11
HDI_TEXT = 0x00000002


class WindowError(Exception):
    """ウィンドウ操作失敗。"""


@dataclass(frozen=True)
class WindowTextSnapshot:
    """HWND 単位に収集した表示テキスト。"""

    hwnd: int
    title: str
    descriptions: tuple[str, ...] = ()
    display_texts: tuple[str, ...] = ()

    @property
    def texts(self) -> tuple[str, ...]:
        """後方互換。"""
        return self.display_texts

    @property
    def all_display_texts(self) -> tuple[str, ...]:
        seen: set[str] = set()
        merged: list[str] = []
        for text in (*self.descriptions, *self.display_texts):
            if text not in seen:
                seen.add(text)
                merged.append(text)
        return tuple(merged)

    @property
    def search_blob(self) -> str:
        return "\n".join(self.all_display_texts).casefold()


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class LVITEMW(ctypes.Structure):
    _fields_ = [
        ("mask", wintypes.UINT),
        ("iItem", ctypes.c_int),
        ("iSubItem", ctypes.c_int),
        ("state", wintypes.UINT),
        ("stateMask", wintypes.UINT),
        ("pszText", wintypes.LPWSTR),
        ("cchTextMax", ctypes.c_int),
        ("iImage", ctypes.c_int),
        ("iSelectedImage", ctypes.c_int),
        ("cChildren", ctypes.c_int),
        ("lParam", wintypes.LPARAM),
        ("iIndent", ctypes.c_int),
        ("iGroupId", ctypes.c_int),
        ("cColumns", wintypes.UINT),
        ("puColumns", wintypes.LPUINT),
        ("piColFmt", ctypes.POINTER(ctypes.c_int)),
        ("iGroup", ctypes.c_int),
    ]


class TVITEMW(ctypes.Structure):
    _fields_ = [
        ("mask", wintypes.UINT),
        ("hItem", wintypes.HANDLE),
        ("state", wintypes.UINT),
        ("stateMask", wintypes.UINT),
        ("pszText", wintypes.LPWSTR),
        ("cchTextMax", ctypes.c_int),
        ("iImage", ctypes.c_int),
        ("iSelectedImage", ctypes.c_int),
        ("cChildren", ctypes.c_int),
        ("lParam", wintypes.LPARAM),
        ("iIntegral", ctypes.c_int),
        ("uStateEx", wintypes.UINT),
        ("hwnd", wintypes.HWND),
        ("iExpandedImage", ctypes.c_int),
        ("iSelectedImage2", ctypes.c_int),
    ]


class TCITEMW(ctypes.Structure):
    _fields_ = [
        ("mask", wintypes.UINT),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("pszText", wintypes.LPWSTR),
        ("cchTextMax", ctypes.c_int),
        ("iImage", ctypes.c_int),
        ("lParam", wintypes.LPARAM),
    ]


class HDITEMW(ctypes.Structure):
    _fields_ = [
        ("mask", wintypes.UINT),
        ("cxy", ctypes.c_int),
        ("pszText", wintypes.LPWSTR),
        ("hbm", wintypes.HANDLE),
        ("cchTextMax", ctypes.c_int),
        ("fmt", ctypes.c_int),
        ("lParam", wintypes.LPARAM),
        ("iImage", ctypes.c_int),
        ("iOrder", ctypes.c_int),
    ]


EnumWindowsProc = ctypes.WINFUNCTYPE(
    wintypes.BOOL,
    wintypes.HWND,
    wintypes.LPARAM,
)
EnumChildProc = ctypes.WINFUNCTYPE(
    wintypes.BOOL,
    wintypes.HWND,
    wintypes.LPARAM,
)


def _send_message(hwnd: int, msg: int, wparam: int = 0, lparam: int = 0) -> int:
    return int(user32.SendMessageW(hwnd, msg, wparam, lparam))


def _ptr(value: ctypes.Array | ctypes.Structure | int) -> int:
    if isinstance(value, int):
        return value
    return ctypes.addressof(value)


def _get_window_text(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _get_class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _get_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return 0, 0, 0, 0
    return rect.left, rect.top, rect.right, rect.bottom


def get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """対象ウィンドウの現在の画面矩形。失敗時は空矩形。"""
    if not hwnd:
        return 0, 0, 0, 0
    return _get_rect(int(hwnd))


def make_target(hwnd: int) -> WindowTarget:
    """HWND から WindowTarget を生成する。"""
    return _make_target(hwnd)


def _make_target(hwnd: int) -> WindowTarget:
    left, top, right, bottom = _get_rect(hwnd)
    return WindowTarget(
        hwnd=hwnd,
        title=_get_window_text(hwnd),
        class_name=_get_class_name(hwnd),
        width=max(0, right - left),
        height=max(0, bottom - top),
        left=left,
        top=top,
        is_child=False,
    )


def _is_title_candidate(hwnd: int, self_hwnd: int) -> bool:
    """トップレベル HWND がタイトル検索対象か。"""
    if hwnd == self_hwnd:
        return False
    if not user32.IsWindow(hwnd):
        return False
    return bool(_get_window_text(hwnd).strip())


def _title_matches(hwnd: int, title_needle: str) -> bool:
    title = _get_window_text(hwnd)
    return title_needle in title.casefold()


def find_windows_by_title(
    title_query: str,
    *,
    self_hwnd: int | None = None,
) -> list[int]:
    """段階1: ウィンドウ名の部分一致でトップレベル HWND を列挙する。"""
    q = title_query.strip()
    if not q:
        return []

    if self_hwnd is None:
        self_hwnd = user32.GetForegroundWindow()

    title_needle = q.casefold()
    matches: list[int] = []

    def top_callback(hwnd, _lparam):
        if not _is_title_candidate(hwnd, self_hwnd):
            return True
        if _title_matches(hwnd, title_needle):
            matches.append(hwnd)
        return True

    user32.EnumWindows(EnumWindowsProc(top_callback), 0)
    matches.sort(key=lambda item: (_get_window_text(item).casefold(), item))
    return matches


def _get_message_text(hwnd: int) -> str:
    """WM_GETTEXT で取得できる表示テキスト。"""
    length = _send_message(hwnd, WM_GETTEXTLENGTH)
    if length > 0:
        buf = ctypes.create_unicode_buffer(length + 1)
        _send_message(hwnd, WM_GETTEXT, length + 1, _ptr(buf))
        if buf.value:
            return buf.value

    buf = ctypes.create_unicode_buffer(_FALLBACK_TEXT_LEN)
    copied = _send_message(hwnd, WM_GETTEXT, _FALLBACK_TEXT_LEN, _ptr(buf))
    if copied > 0 and buf.value:
        return buf.value
    return ""


def _get_listbox_texts(hwnd: int) -> list[str]:
    count = _send_message(hwnd, LB_GETCOUNT)
    if count <= 0:
        return []
    texts: list[str] = []
    for index in range(min(count, _MAX_LIST_ITEMS)):
        length = _send_message(hwnd, LB_GETTEXTLEN, index)
        if length < 0:
            continue
        buf = ctypes.create_unicode_buffer(length + 1)
        _send_message(hwnd, LB_GETTEXT, index, _ptr(buf))
        if buf.value.strip():
            texts.append(buf.value)
    return texts


def _get_combobox_texts(hwnd: int) -> list[str]:
    texts: list[str] = []
    display = _get_message_text(hwnd)
    if display.strip():
        texts.append(display)
    count = _send_message(hwnd, CB_GETCOUNT)
    if count <= 0:
        return texts
    for index in range(min(count, _MAX_LIST_ITEMS)):
        length = _send_message(hwnd, CB_GETLBTEXTLEN, index)
        if length < 0:
            continue
        buf = ctypes.create_unicode_buffer(length + 1)
        _send_message(hwnd, CB_GETLBTEXT, index, _ptr(buf))
        if buf.value.strip():
            texts.append(buf.value)
    return texts


def _get_listview_texts(hwnd: int) -> list[str]:
    count = _send_message(hwnd, LVM_GETITEMCOUNT)
    if count <= 0:
        return []
    texts: list[str] = []
    for row in range(min(count, _MAX_LISTVIEW_ROWS)):
        row_has_text = False
        for col in range(_MAX_LISTVIEW_COLS):
            buf = ctypes.create_unicode_buffer(512)
            item = LVITEMW(
                mask=LVIF_TEXT,
                iItem=row,
                iSubItem=col,
                pszText=ctypes.cast(buf, wintypes.LPWSTR),
                cchTextMax=len(buf),
            )
            copied = _send_message(
                hwnd,
                LVM_GETITEMTEXTW,
                row,
                _ptr(item),
            )
            if copied <= 0 and col > 0:
                break
            if buf.value.strip():
                texts.append(buf.value)
                row_has_text = True
        if not row_has_text and row > 0:
            break
    return texts


def _collect_treeview_texts(
    hwnd: int,
    item: int,
    texts: list[str],
    *,
    depth: int = 0,
) -> None:
    if depth > _MAX_TREE_DEPTH or not item:
        return
    buf = ctypes.create_unicode_buffer(512)
    tv_item = TVITEMW(
        mask=TVIF_TEXT,
        hItem=item,
        pszText=ctypes.cast(buf, wintypes.LPWSTR),
        cchTextMax=len(buf),
    )
    _send_message(hwnd, TVM_GETITEMW, 0, _ptr(tv_item))
    if buf.value.strip():
        texts.append(buf.value)
    child = _send_message(hwnd, TVM_GETNEXTITEM, TVGN_CHILD, item)
    while child:
        _collect_treeview_texts(hwnd, child, texts, depth=depth + 1)
        child = _send_message(hwnd, TVM_GETNEXTITEM, TVGN_NEXT, child)


def _get_treeview_texts(hwnd: int) -> list[str]:
    root = _send_message(hwnd, TVM_GETNEXTITEM, TVGN_ROOT, 0)
    if not root:
        return []
    texts: list[str] = []
    _collect_treeview_texts(hwnd, root, texts)
    return texts


def _get_tab_texts(hwnd: int) -> list[str]:
    count = _send_message(hwnd, TCM_GETITEMCOUNT)
    if count <= 0:
        return []
    texts: list[str] = []
    for index in range(min(count, _MAX_LIST_ITEMS)):
        buf = ctypes.create_unicode_buffer(512)
        item = TCITEMW(
            mask=TCIF_TEXT,
            pszText=ctypes.cast(buf, wintypes.LPWSTR),
            cchTextMax=len(buf),
        )
        ok = _send_message(hwnd, TCM_GETITEMW, index, _ptr(item))
        if ok and buf.value.strip():
            texts.append(buf.value)
    return texts


def _get_statusbar_texts(hwnd: int) -> list[str]:
    parts = _send_message(hwnd, SB_GETPARTS, 0, 0)
    if parts <= 0:
        return []
    texts: list[str] = []
    for index in range(min(parts, 32)):
        buf = ctypes.create_unicode_buffer(512)
        _send_message(hwnd, SB_GETTEXTW, index, _ptr(buf))
        if buf.value.strip():
            texts.append(buf.value)
    return texts


def _get_header_texts(hwnd: int) -> list[str]:
    count = _send_message(hwnd, HDM_GETITEMCOUNT)
    if count <= 0:
        return []
    texts: list[str] = []
    for index in range(min(count, _MAX_LISTVIEW_COLS)):
        buf = ctypes.create_unicode_buffer(512)
        item = HDITEMW(
            mask=HDI_TEXT,
            pszText=ctypes.cast(buf, wintypes.LPWSTR),
            cchTextMax=len(buf),
        )
        ok = _send_message(hwnd, HDM_GETITEMW, index, _ptr(item))
        if ok and buf.value.strip():
            texts.append(buf.value)
    return texts


def _get_element_display_texts(hwnd: int) -> list[str]:
    """1 要素から表示テキスト断片を収集する。"""
    from src.infra.win_accessible import split_text_fragments

    parts: list[str] = []
    seen: set[str] = set()

    def add(text: str) -> None:
        for fragment in split_text_fragments(text):
            if fragment not in seen:
                seen.add(fragment)
                parts.append(fragment)

    add(_get_window_text(hwnd))
    add(_get_message_text(hwnd))

    class_name = _get_class_name(hwnd)
    collectors = {
        "ListBox": _get_listbox_texts,
        "ComboBox": _get_combobox_texts,
        "ComboBoxEx32": _get_combobox_texts,
        "SysListView32": _get_listview_texts,
        "SysTreeView32": _get_treeview_texts,
        "SysTabControl32": _get_tab_texts,
        "msctls_statusbar32": _get_statusbar_texts,
        "SysHeader32": _get_header_texts,
    }
    collector = collectors.get(class_name)
    if collector:
        for text in collector(hwnd):
            add(text)

    return parts


def _collect_all_descendant_hwnds(root_hwnd: int) -> list[int]:
    """子孫 HWND を列挙する（EnumChildWindows + GetWindow 走査）。"""
    descendants: list[int] = []
    seen: set[int] = set()

    def visit(hwnd: int) -> None:
        if not hwnd or hwnd in seen:
            return
        seen.add(hwnd)
        descendants.append(hwnd)

        def enum_child(child, _lparam):
            visit(child)
            return True

        user32.EnumChildWindows(hwnd, EnumChildProc(enum_child), 0)

        child = user32.GetWindow(hwnd, GW_CHILD)
        while child:
            if child not in seen:
                visit(child)
            child = user32.GetWindow(child, GW_HWNDNEXT)

    visit(root_hwnd)
    return descendants[1:] if descendants else []


def collect_window_text_snapshot(hwnd: int) -> WindowTextSnapshot:
    """段階2: HWND 単位で UI 要素の全表示テキストを収集する。"""
    from src.infra.win_accessible import collect_accessible_snapshot
    from src.infra.win_java_bridge import (
        collect_java_accessible_snapshot,
        is_java_window,
    )

    descriptions: list[str] = []
    display_texts: list[str] = []
    seen: set[str] = set()
    java_root_collected = False

    def add_strings(values: list[str], *, desc: bool = False) -> None:
        for value in values:
            if not value:
                continue
            if value not in seen:
                seen.add(value)
                display_texts.append(value)
            if desc and value not in descriptions:
                descriptions.append(value)

    def collect_hwnd(target_hwnd: int) -> None:
        add_strings(_get_element_display_texts(target_hwnd))
        acc = collect_accessible_snapshot(target_hwnd)
        add_strings(list(acc.descriptions), desc=True)
        add_strings(list(acc.display_texts))

    def collect_java_root() -> None:
        nonlocal java_root_collected
        if java_root_collected:
            return
        java_root_collected = True
        jab = collect_java_accessible_snapshot(hwnd)
        add_strings(list(jab.descriptions), desc=True)
        add_strings(list(jab.display_texts))

    collect_hwnd(hwnd)
    if is_java_window(hwnd):
        collect_java_root()

    for child_hwnd in _collect_all_descendant_hwnds(hwnd):
        if is_java_window(child_hwnd) and is_java_window(hwnd):
            continue
        collect_hwnd(child_hwnd)
        if is_java_window(child_hwnd):
            jab = collect_java_accessible_snapshot(child_hwnd)
            add_strings(list(jab.descriptions), desc=True)
            add_strings(list(jab.display_texts))

    return WindowTextSnapshot(
        hwnd=hwnd,
        title=_get_window_text(hwnd),
        descriptions=tuple(descriptions),
        display_texts=tuple(display_texts),
    )


def pick_frontmost_hwnd(hwnds: list[int]) -> int:
    """複数 HWND から Z 順で最前面のものを選ぶ。"""
    if not hwnds:
        raise ValueError("hwnds must not be empty")
    if len(hwnds) == 1:
        return hwnds[0]

    candidate_set = set(hwnds)
    current = user32.GetForegroundWindow()
    while current:
        if current in candidate_set:
            return current
        current = user32.GetWindow(current, GW_HWNDNEXT)
    return hwnds[0]


def filter_snapshots_by_content(
    snapshots: list[WindowTextSnapshot],
    content_texts: list[str],
) -> list[WindowTextSnapshot]:
    """段階3: 収集済みテキストで AND フィルタする。"""
    needles = [text.strip() for text in content_texts if text.strip()]
    if not needles:
        return snapshots

    folded = [needle.casefold() for needle in needles]
    filtered: list[WindowTextSnapshot] = []
    for snapshot in snapshots:
        blob = snapshot.search_blob
        if all(needle in blob for needle in folded):
            filtered.append(snapshot)
    return filtered


def _matches_content(hwnd: int, content_texts: list[str]) -> bool:
    """後方互換の内容一致判定。"""
    snapshot = collect_window_text_snapshot(hwnd)
    return bool(
        filter_snapshots_by_content([snapshot], content_texts)
    )


def search_windows(
    title_query: str,
    content_texts: list[str] | None = None,
    *,
    self_hwnd: int | None = None,
) -> list[WindowTarget]:
    """タイトル検索 → テキスト収集 → 内容フィルタの段階的検索。"""
    hwnds = find_windows_by_title(title_query, self_hwnd=self_hwnd)
    if not hwnds:
        return []

    snapshots = [collect_window_text_snapshot(hwnd) for hwnd in hwnds]
    matched = filter_snapshots_by_content(snapshots, content_texts or [])
    if len(matched) > 1:
        front_hwnd = pick_frontmost_hwnd([item.hwnd for item in matched])
        matched = [item for item in matched if item.hwnd == front_hwnd]
    return [_make_target(snapshot.hwnd) for snapshot in matched]


def find_windows(
    query: str,
    content_texts: list[str] | None = None,
    *,
    self_hwnd: int | None = None,
) -> tuple[WindowMatch, list[WindowTarget]]:
    """後方互換。"""
    targets = search_windows(query, content_texts, self_hwnd=self_hwnd)
    if not targets:
        return WindowMatch.NONE, []
    return WindowMatch.CANDIDATES, targets


def window_exists(hwnd: int) -> bool:
    """HWND がまだウィンドウか。前面かどうかは見ない。"""
    if not hwnd:
        return False
    return bool(user32.IsWindow(hwnd))


def is_valid_target(hwnd: int, *, self_hwnd: int) -> bool:
    """選択済み HWND がまだ有効か。"""
    if not hwnd or hwnd == self_hwnd:
        return False
    return bool(user32.IsWindow(hwnd))


def is_own_process_window(hwnd: int) -> bool:
    """Auto-Input 自身のプロセスのウィンドウか（メイン・設定・パレット等すべて）。"""
    import os

    if not hwnd:
        return False
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value) == os.getpid()


GA_ROOT = 2


def own_process_window_rects() -> list[tuple[int, int, int, int]]:
    """画面に表示中の、Auto-Input 自身のトップレベルウィンドウの矩形。

    「最前面固定」で入力先に重なっていることがあるため、画像マッチで
    自分の画面を拾ったり、自分の画面をクリックしたりしないよう使う。
    """
    rects: list[tuple[int, int, int, int]] = []

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        if not is_own_process_window(int(hwnd)):
            return True
        left, top, right, bottom = _get_rect(int(hwnd))
        if right > left and bottom > top:
            rects.append((left, top, right, bottom))
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return rects


def is_own_process_window_at(x: int, y: int) -> bool:
    """画面上の点 (x, y) に Auto-Input 自身のウィンドウがあるか。"""
    hwnd = user32.WindowFromPoint(POINT(int(x), int(y)))
    if not hwnd:
        return False
    root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    return is_own_process_window(int(root))


def window_title(hwnd: int) -> str:
    """ウィンドウのタイトル。取れなければ空文字。"""
    if not hwnd:
        return ""
    try:
        return _get_window_text(int(hwnd))
    except Exception:
        return ""


def get_foreground_hwnd() -> int:
    """前面ウィンドウの HWND。"""
    return int(user32.GetForegroundWindow())


def is_foreground(hwnd: int) -> bool:
    """指定 HWND が前面ウィンドウか。"""
    return user32.GetForegroundWindow() == hwnd


def _is_foreground(hwnd: int) -> bool:
    return is_foreground(hwnd)


def _activate_with_thread_input(hwnd: int) -> bool:
    foreground = user32.GetForegroundWindow()
    fg_thread = (
        user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    )
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)
    attached = False
    try:
        if fg_thread and fg_thread != target_thread:
            attached = bool(
                user32.AttachThreadInput(fg_thread, target_thread, True)
            )
        user32.BringWindowToTop(hwnd)
        user32.ShowWindow(hwnd, SW_SHOW)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(fg_thread, target_thread, False)
    return _is_foreground(hwnd)


def _activate_with_topmost(hwnd: int) -> bool:
    flags = SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
    user32.SetForegroundWindow(hwnd)
    return _is_foreground(hwnd)


def _activate_with_alt_trick(hwnd: int) -> bool:
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY, 0)
    try:
        user32.SetForegroundWindow(hwnd)
    finally:
        user32.keybd_event(
            VK_MENU, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0
        )
    return _is_foreground(hwnd)


def _activate_with_switch(hwnd: int) -> bool:
    try:
        switch = user32.SwitchToThisWindow
    except AttributeError:
        return False
    switch(hwnd, True)
    return _is_foreground(hwnd)


def activate(hwnd: int) -> None:
    """ウィンドウを前面に表示してアクティブ化する。"""
    if not user32.IsWindow(hwnd):
        raise WindowError("Invalid window handle")
    if _is_foreground(hwnd):
        return

    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)

    for attempt in (
        _activate_with_thread_input,
        _activate_with_topmost,
        _activate_with_alt_trick,
        _activate_with_switch,
    ):
        if attempt(hwnd):
            return

    raise WindowError("SetForegroundWindow failed")
