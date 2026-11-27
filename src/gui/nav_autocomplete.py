"""遷移コマンド入力用オートコンプリート。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from src.domain.nav_catalog import NavCommandSuggestion
from src.domain.nav_parse import preview_normalize, validate_nav_line
from src.domain.nav_suggestions import (
    apply_suggestion,
    context_tip_for,
    filter_suggestions,
)
from src.gui.nav_palette import MiniNavPalette
from src.infra.debug_log import debug_log

POPUP_HELP = "候補 Alt+↓ / [ ^ ! #"


class NavCommandAutocomplete(ttk.Frame):
    """Tip 付き入力候補・プレビュー付きエディタ。"""

    POPUP_HEIGHT = 200
    TRIGGER_CHARS = frozenset({"[", "^", "!", "#"})

    def __init__(
        self,
        parent: tk.Misc,
        *,
        on_commit: Callable[..., None],
    ) -> None:
        super().__init__(parent)
        self._parent = parent
        self._on_commit = on_commit
        self.entry = ttk.Entry(self)
        self.entry.pack(fill=tk.X)

        helper = ttk.Frame(self)
        helper.pack(fill=tk.X, pady=(2, 0))
        self._palette_btn = ttk.Button(
            helper, text="…", width=3, command=self._open_mini_palette
        )
        self._palette_btn.pack(side=tk.RIGHT)
        self._context_label = ttk.Label(
            helper,
            text="",
            foreground="#666666",
            wraplength=360,
        )
        self._context_label.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self._preview_label = ttk.Label(
            self,
            text="",
            foreground="#0066aa",
            wraplength=380,
        )
        self._preview_label.pack(anchor=tk.W, pady=(2, 0))

        self._popup: tk.Toplevel | None = None
        self._listbox: tk.Listbox | None = None
        self._popup_help_label: tk.Label | None = None
        self._tip_label: ttk.Label | None = None
        self._preview_popup_label: ttk.Label | None = None
        self._suggestions: list[NavCommandSuggestion] = []
        self._active_palette: tk.Toplevel | None = None

        self.entry.bind("<KeyPress>", self._on_key_press)
        self.entry.bind("<KeyRelease>", self._on_key_release)
        self.entry.bind("<Return>", self._on_return)
        self.entry.bind("<Escape>", self._on_escape)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self.entry.bind("<Tab>", self._on_tab)
        self.entry.bind("<Alt-Down>", self._show_tip)

    def place(self, **kwargs) -> None:
        super().place(**kwargs)

    def focus_set(self) -> None:
        self.entry.focus_set()

    def insert(self, index: str, text: str) -> None:
        self.entry.insert(index, text)
        self._update_helpers(text)

    def select_range(self, start: int, end: int) -> None:
        self.entry.select_range(start, end)

    def get(self) -> str:
        return self.entry.get()

    def unbind_focus_out(self) -> None:
        self.entry.unbind("<FocusOut>")

    def bind_focus_out(self) -> None:
        """警告ダイアログ後に、フォーカス外れでの確定を戻す。"""
        self.entry.bind("<FocusOut>", self._on_focus_out)

    def destroy(self) -> None:
        self._hide_popup()
        super().destroy()

    def _open_mini_palette(self) -> None:
        self._show_palette(
            MiniNavPalette(
                self.winfo_toplevel(),
                current=self.get(),
                on_insert=self._append_token,
                get_current=self.get,
                anchor=self.entry,
            )
        )

    def _show_palette(self, palette: tk.Toplevel) -> None:
        """パレット表示中は FocusOut による編集確定を抑止する。"""
        self._active_palette = palette

        def _on_palette_closed(_event: tk.Event | None = None) -> None:
            if self._active_palette is palette:
                self._active_palette = None
            if self.entry.winfo_exists():
                self.entry.focus_set()

        palette.bind("<Destroy>", _on_palette_closed, add="+")

    def _set_value(self, value: str) -> None:
        self.entry.delete(0, tk.END)
        self.entry.insert(0, value)
        self.entry.focus_set()
        self.entry.icursor(tk.END)
        self._update_helpers(value)

    def _append_token(self, token: str) -> None:
        from src.domain.nav_suggestions import append_token

        value = append_token(self.get(), token)
        self._set_value(value)

    def _show_tip(self, _event: tk.Event | None = None) -> str:
        self._refresh_suggestions(self.get())
        return "break"

    def _should_show_popup(self, text: str, char: str = "") -> bool:
        if char in self.TRIGGER_CHARS:
            return True
        stripped = text.rsplit(",", maxsplit=1)[-1].strip()
        if stripped and stripped[0] in "^!#":
            return True
        return False

    def _on_key_press(self, event: tk.Event) -> str | None:
        if event.keysym == "Down" and self._popup_visible():
            self._activate_listbox()
            return "break"
        if event.char in self.TRIGGER_CHARS:
            self.entry.after_idle(
                lambda: self._refresh_suggestions(self.get())
            )
        return None

    def _on_key_release(self, event: tk.Event) -> None:
        if event.keysym in (
            "Return",
            "Escape",
            "Tab",
            "Up",
            "Shift_L",
            "Shift_R",
            "Alt_L",
            "Alt_R",
            "Control_L",
            "Control_R",
        ):
            return
        if event.keysym == "Down" and self._listbox_has_focus():
            return
        text = self.get()
        self._update_helpers(text)
        if self._should_show_popup(text, event.char):
            self._refresh_suggestions(text)
        elif event.char in "^!#" or (
            self._popup_visible() and any(ch in text for ch in "^!#[")
        ):
            self._refresh_suggestions(text)

    def _update_helpers(self, text: str) -> None:
        self._context_label.config(text=context_tip_for(text))
        preview = preview_normalize(text)
        if preview:
            self._preview_label.config(text=f"正規化: {preview}")
        else:
            result = validate_nav_line(text)
            if text.strip() and not result.ok:
                self._preview_label.config(
                    text=f"エラー: {result.error_message}",
                    foreground="#aa0000",
                )
            else:
                self._preview_label.config(text="", foreground="#0066aa")

    def _popup_visible(self) -> bool:
        return bool(
            self._popup
            and self._popup.winfo_exists()
            and self._popup.winfo_viewable()
        )

    def _listbox_has_focus(self) -> bool:
        return bool(
            self._listbox
            and self._parent.focus_get() == self._listbox
        )

    def _on_tab(self, _event: tk.Event) -> str | None:
        if self._popup_visible() and self._listbox is not None:
            self._activate_listbox()
            return "break"
        return None

    def _activate_listbox(self) -> None:
        if not self._listbox:
            return
        self._listbox.focus_set()
        if self._listbox.size() > 0:
            self._listbox.selection_clear(0, tk.END)
            self._listbox.selection_set(0)
            self._listbox.activate(0)
            self._update_tip(0)

    def _on_return(self, _event: tk.Event) -> str:
        if self._listbox_has_focus() and self._listbox:
            selection = self._listbox.curselection()
            if selection:
                self._apply_index(selection[0])
            return "break"
        self._hide_popup()
        self._on_commit()
        return "break"

    def _on_escape(self, _event: tk.Event) -> str:
        if self._listbox_has_focus():
            self.entry.focus_set()
            return "break"
        self._hide_popup()
        self._on_commit(cancel=True)
        return "break"

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._parent.after(50, self._check_focus_out)

    def _check_focus_out(self) -> None:
        if not self.entry.winfo_exists():
            return
        try:
            focus = self._parent.focus_get()
        except KeyError:
            return
        if self._should_keep_editing(focus):
            return
        self._hide_popup()
        self._on_commit()

    def _should_keep_editing(self, focus: tk.Misc | None) -> bool:
        """フォーカス先がコマンド編集を継続すべきウィジェットか。"""
        keep_focus: set[tk.Misc] = {self.entry, self._palette_btn}
        if self._listbox is not None:
            keep_focus.add(self._listbox)
        if self._popup is not None and self._popup.winfo_exists():
            keep_focus.add(self._popup)
        if focus in keep_focus:
            return True
        if self._active_palette is not None and self._active_palette.winfo_exists():
            widget = focus
            try:
                while widget is not None:
                    if widget == self._active_palette:
                        return True
                    widget = widget.master
            except tk.TclError as exc:
                debug_log(
                    "gui.nav_autocomplete.palette_parent_failed",
                    error=repr(exc),
                )
        return False

    def _ensure_popup(self) -> None:
        if self._popup and self._popup.winfo_exists():
            return

        self._popup = tk.Toplevel(self._parent)
        self._popup.withdraw()
        self._popup.overrideredirect(True)
        self._popup.attributes("-topmost", True)
        self._popup.configure(bg="#ffffff")

        frame = tk.Frame(
            self._popup,
            bg="#ffffff",
            bd=1,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground="#cccccc",
        )
        frame.pack(fill=tk.BOTH, expand=True)

        self._listbox = tk.Listbox(
            frame,
            height=7,
            activestyle=tk.NONE,
            exportselection=False,
            relief=tk.FLAT,
            bd=0,
            highlightthickness=0,
            selectbackground="#0078d4",
            selectforeground="#ffffff",
            bg="#ffffff",
            fg="#000000",
            font=("Segoe UI", 9),
        )
        self._listbox.pack(fill=tk.BOTH, expand=True, padx=4, pady=(4, 0))
        self._listbox.bind("<ButtonRelease-1>", self._on_list_select)
        self._listbox.bind("<Return>", self._on_list_select)
        self._listbox.bind("<<ListboxSelect>>", self._on_listbox_select)
        self._listbox.bind("<Tab>", self._on_listbox_tab)
        self._listbox.bind("<Escape>", self._on_listbox_escape)

        self._popup_help_label = tk.Label(
            frame,
            text=POPUP_HELP,
            anchor=tk.W,
            justify=tk.LEFT,
            bg="#ffffff",
            fg="#666666",
            font=("Segoe UI", 9),
            padx=4,
            pady=2,
        )
        self._popup_help_label.pack(fill=tk.X)

        self._tip_label = tk.Label(
            frame,
            text="",
            anchor=tk.W,
            justify=tk.LEFT,
            wraplength=320,
            bg="#ffffff",
            fg="#333333",
            font=("Segoe UI", 9),
            padx=4,
        )
        self._tip_label.pack(fill=tk.X, pady=(0, 2))
        self._preview_popup_label = tk.Label(
            frame,
            text="",
            anchor=tk.W,
            justify=tk.LEFT,
            wraplength=320,
            bg="#ffffff",
            fg="#0066aa",
            font=("Segoe UI", 9),
            padx=4,
        )
        self._preview_popup_label.pack(fill=tk.X, pady=(0, 4))

    def _position_popup(self) -> None:
        if not self._popup:
            return
        self.entry.update_idletasks()
        x = self.entry.winfo_rootx()
        y = self.entry.winfo_rooty() + self.entry.winfo_height()
        width = max(self.entry.winfo_width(), 360)
        self._popup.geometry(f"{width}x{self.POPUP_HEIGHT}+{x}+{y}")

    def _refresh_suggestions(self, text: str) -> None:
        self._suggestions = filter_suggestions(text)
        if not self._suggestions:
            self._hide_popup()
            return

        self._ensure_popup()
        assert self._listbox is not None

        self._listbox.delete(0, tk.END)
        for item in self._suggestions:
            self._listbox.insert(tk.END, item.display)

        preview = preview_normalize(text)
        if self._preview_popup_label is not None:
            if preview:
                self._preview_popup_label.config(
                    text=f"正規化: {preview}",
                    foreground="#0066aa",
                )
            else:
                self._preview_popup_label.config(text="")

        self._position_popup()
        self._popup.deiconify()
        if self._listbox.size() > 0 and not self._listbox_has_focus():
            self._listbox.selection_clear(0, tk.END)
            self._listbox.selection_set(0)
            self._listbox.activate(0)
            self._update_tip(0)

    def _update_tip(self, index: int) -> None:
        if not self._tip_label or index < 0 or index >= len(self._suggestions):
            return
        item = self._suggestions[index]
        caret = f"  入力例: {item.caret}" if item.caret else ""
        self._tip_label.config(text=f"Tip: {item.tip}{caret}")

    def _on_listbox_select(self, _event: tk.Event) -> None:
        if not self._listbox:
            return
        selection = self._listbox.curselection()
        if selection:
            self._update_tip(selection[0])

    def _on_list_select(self, _event: tk.Event) -> str:
        if not self._listbox:
            return "break"
        selection = self._listbox.curselection()
        if not selection:
            return "break"
        self._apply_index(selection[0])
        return "break"

    def _apply_index(self, index: int) -> None:
        if index < 0 or index >= len(self._suggestions):
            return
        token = self._suggestions[index].token
        value = apply_suggestion(self.get(), token)
        self.entry.delete(0, tk.END)
        self.entry.insert(0, value)
        self.entry.focus_set()
        self.entry.icursor(tk.END)
        self._update_helpers(value)
        self._refresh_suggestions(value)

    def _on_listbox_tab(self, _event: tk.Event) -> str:
        self.entry.focus_set()
        return "break"

    def _on_listbox_escape(self, _event: tk.Event) -> str:
        self.entry.focus_set()
        return "break"

    def _hide_popup(self) -> None:
        if self._popup and self._popup.winfo_exists():
            self._popup.withdraw()
