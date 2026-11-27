"""IAccessible による UI 要素の全表示テキスト収集（Java/Swing 等）。"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

oleacc = ctypes.windll.oleacc
oleaut32 = ctypes.windll.oleaut32

CHILDID_SELF = 0
OBJID_WINDOW = 0
OBJID_CLIENT = 0xFFFFFFFC
VT_I4 = 3
VT_DISPATCH = 9
_MAX_ACC_DEPTH = 64
_MAX_ACC_CHILDREN = 512
_ACC_BATCH = 64


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]


IID_IAccessible = GUID(
    0x618736E0,
    0x3C3D,
    0x11CF,
    (0x81, 0x0C, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71),
)


class VARIANT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [
            ("llVal", ctypes.c_longlong),
            ("pdispVal", ctypes.c_void_p),
        ]

    _anonymous_ = ("u",)
    _fields_ = [
        ("vt", wintypes.USHORT),
        ("wReserved1", wintypes.USHORT),
        ("wReserved2", wintypes.USHORT),
        ("wReserved3", wintypes.USHORT),
        ("u", _U),
        ("decVal", ctypes.c_byte * 16),
    ]


oleacc.AccessibleChildren.argtypes = [
    ctypes.c_void_p,
    ctypes.c_long,
    ctypes.c_long,
    ctypes.POINTER(VARIANT),
    ctypes.POINTER(ctypes.c_long),
]
oleacc.AccessibleChildren.restype = ctypes.c_long
oleacc.GetRoleTextW.argtypes = [wintypes.DWORD, wintypes.LPWSTR, wintypes.UINT]
oleacc.GetRoleTextW.restype = wintypes.UINT
oleacc.GetStateTextW.argtypes = [wintypes.DWORD, wintypes.LPWSTR, wintypes.UINT]
oleacc.GetStateTextW.restype = wintypes.UINT


def split_text_fragments(text: str) -> list[str]:
    """改行区切りの表示文字列を検索用に分割する。"""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    parts = [part.strip() for part in normalized.split("\n") if part.strip()]
    if parts:
        return parts
    stripped = text.strip()
    return [stripped] if stripped else []


@dataclass(frozen=True)
class AccessibleTextSnapshot:
    """HWND から収集した MSAA テキスト。"""

    descriptions: tuple[str, ...]
    display_texts: tuple[str, ...]

    @property
    def all_texts(self) -> tuple[str, ...]:
        seen: set[str] = set()
        merged: list[str] = []
        for text in (*self.descriptions, *self.display_texts):
            if text not in seen:
                seen.add(text)
                merged.append(text)
        return tuple(merged)


def _variant_i4(value: int) -> VARIANT:
    var = VARIANT()
    var.vt = VT_I4
    var.llVal = value
    return var


def _clear_variant(var: VARIANT) -> None:
    oleaut32.VariantClear(ctypes.byref(var))


def _bstr_to_str(bstr: int) -> str:
    if not bstr:
        return ""
    try:
        return ctypes.wstring_at(bstr)
    except (OSError, ValueError, TypeError, ctypes.ArgumentError, OverflowError):
        return ""
    finally:
        try:
            oleaut32.SysFreeString(ctypes.c_void_p(bstr))
        except (OSError, ctypes.ArgumentError, OverflowError):
            pass


def _accessible_from_window(hwnd: int, obj_id: int) -> ctypes.c_void_p | None:
    ptr = ctypes.c_void_p()
    hr = oleacc.AccessibleObjectFromWindow(
        wintypes.HWND(hwnd),
        obj_id,
        ctypes.byref(IID_IAccessible),
        ctypes.byref(ptr),
    )
    if hr != 0 or not ptr.value:
        return None
    return ptr


def _vtable_fn(interface: ctypes.c_void_p, index: int, restype, *argtypes):
    vtable_ptr = ctypes.cast(
        interface,
        ctypes.POINTER(ctypes.c_void_p),
    ).contents.value
    vtable = ctypes.cast(vtable_ptr, ctypes.POINTER(ctypes.c_void_p))
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(vtable[index])


def _acc_property_bstr(accessible: ctypes.c_void_p, index: int, child: int) -> str:
    try:
        fn = _vtable_fn(
            accessible,
            index,
            ctypes.c_long,
            ctypes.POINTER(VARIANT),
            ctypes.POINTER(ctypes.c_void_p),
        )
        child_var = _variant_i4(child)
        out_ptr = ctypes.c_void_p()
        hr = fn(accessible, ctypes.byref(child_var), ctypes.byref(out_ptr))
        _clear_variant(child_var)
        if hr != 0 or not out_ptr.value:
            return ""
        return _bstr_to_str(out_ptr.value)
    except (OSError, ValueError, TypeError, ctypes.ArgumentError, OverflowError):
        return ""


def _acc_role(accessible: ctypes.c_void_p, child: int) -> int:
    try:
        fn = _vtable_fn(
            accessible,
            13,
            ctypes.c_long,
            ctypes.POINTER(VARIANT),
            ctypes.POINTER(VARIANT),
        )
        child_var = _variant_i4(child)
        out = VARIANT()
        hr = fn(accessible, ctypes.byref(child_var), ctypes.byref(out))
        _clear_variant(child_var)
        if hr != 0:
            return 0
        try:
            if out.vt == VT_I4:
                return int(out.llVal)
            return 0
        finally:
            _clear_variant(out)
    except (OSError, ValueError, TypeError, ctypes.ArgumentError, OverflowError):
        return 0


def _acc_state(accessible: ctypes.c_void_p, child: int) -> int:
    try:
        fn = _vtable_fn(
            accessible,
            14,
            ctypes.c_long,
            ctypes.POINTER(VARIANT),
            ctypes.POINTER(VARIANT),
        )
        child_var = _variant_i4(child)
        out = VARIANT()
        hr = fn(accessible, ctypes.byref(child_var), ctypes.byref(out))
        _clear_variant(child_var)
        if hr != 0:
            return 0
        try:
            if out.vt == VT_I4:
                return int(out.llVal)
            return 0
        finally:
            _clear_variant(out)
    except (OSError, ValueError, TypeError, ctypes.ArgumentError, OverflowError):
        return 0


def _role_text(role: int) -> str:
    if role <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(128)
    copied = oleacc.GetRoleTextW(role, buf, len(buf))
    if copied <= 0:
        return ""
    return buf.value.strip()


def _state_text(state: int) -> str:
    if state <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(128)
    copied = oleacc.GetStateTextW(state, buf, len(buf))
    if copied <= 0:
        return ""
    return buf.value.strip()


def _acc_child_count(accessible: ctypes.c_void_p) -> int:
    try:
        fn = _vtable_fn(accessible, 8, ctypes.c_long)
        return max(0, int(fn(accessible)))
    except (OSError, ValueError, TypeError, ctypes.ArgumentError, OverflowError):
        return 0


def _accessible_children(
    accessible: ctypes.c_void_p,
    first: int,
    count: int,
) -> list[VARIANT]:
    if count <= 0:
        return []
    batch = min(count, _ACC_BATCH)
    array = (VARIANT * batch)()
    obtained = ctypes.c_long(0)
    hr = oleacc.AccessibleChildren(
        accessible,
        first,
        batch,
        array,
        ctypes.byref(obtained),
    )
    if hr != 0 or obtained.value <= 0:
        return []
    return [array[i] for i in range(obtained.value)]


def _collect_node_strings(accessible: ctypes.c_void_p, child_id: int) -> list[str]:
    """1 ノード分の表示文字列を収集する。"""
    strings = [
        _acc_property_bstr(accessible, 12, child_id),  # Description
        _acc_property_bstr(accessible, 10, child_id),  # Name
        _acc_property_bstr(accessible, 11, child_id),  # Value
        _acc_property_bstr(accessible, 15, child_id),  # Help
        _acc_property_bstr(accessible, 20, child_id),  # DefaultAction
        _acc_property_bstr(accessible, 17, child_id),  # KeyboardShortcut
        _role_text(_acc_role(accessible, child_id)),
        _state_text(_acc_state(accessible, child_id)),
    ]
    merged: list[str] = []
    seen: set[str] = set()
    for value in strings:
        for fragment in split_text_fragments(value):
            if fragment not in seen:
                seen.add(fragment)
                merged.append(fragment)
    return merged


def _walk_accessible(
    accessible: ctypes.c_void_p,
    child_id: int,
    depth: int,
    descriptions: list[str],
    display_texts: list[str],
    seen: set[str],
) -> None:
    if depth > _MAX_ACC_DEPTH:
        return

    node_strings = _collect_node_strings(accessible, child_id)
    if node_strings:
        desc_text = _acc_property_bstr(accessible, 12, child_id)
        for fragment in split_text_fragments(desc_text):
            if fragment and fragment not in seen:
                seen.add(fragment)
                descriptions.append(fragment)
        for fragment in node_strings:
            if fragment not in seen:
                seen.add(fragment)
                display_texts.append(fragment)

    if child_id != CHILDID_SELF:
        return

    total = min(_acc_child_count(accessible), _MAX_ACC_CHILDREN)
    index = 0
    while index < total:
        children = _accessible_children(accessible, index, total - index)
        if not children:
            break
        for child in children:
            try:
                if child.vt == VT_DISPATCH and child.pdispVal:
                    _walk_accessible(
                        ctypes.c_void_p(child.pdispVal),
                        CHILDID_SELF,
                        depth + 1,
                        descriptions,
                        display_texts,
                        seen,
                    )
                elif child.vt == VT_I4:
                    _walk_accessible(
                        accessible,
                        int(child.llVal),
                        depth + 1,
                        descriptions,
                        display_texts,
                        seen,
                    )
            finally:
                _clear_variant(child)
        index += len(children)


def collect_accessible_snapshot(hwnd: int) -> AccessibleTextSnapshot:
    """HWND から MSAA 表示テキストを収集する。"""
    descriptions: list[str] = []
    display_texts: list[str] = []
    seen: set[str] = set()

    for obj_id in (OBJID_CLIENT, OBJID_WINDOW):
        accessible = _accessible_from_window(hwnd, obj_id)
        if accessible is None:
            continue
        try:
            _walk_accessible(
                accessible,
                CHILDID_SELF,
                0,
                descriptions,
                display_texts,
                seen,
            )
        except (OSError, ValueError, TypeError):
            pass
    return AccessibleTextSnapshot(
        descriptions=tuple(descriptions),
        display_texts=tuple(display_texts),
    )


def collect_accessible_texts(hwnd: int) -> list[str]:
    """後方互換。"""
    return list(collect_accessible_snapshot(hwnd).all_texts)
