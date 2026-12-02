"""データパネル（ファイル選択・テーブル行ナビ・プレビュー）。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from src.domain.models import (
    DATA_VIEW_SHEET,
    DATA_VIEW_TABLE,
    SHEET_VIEW_MAX_COLS,
    SHEET_VIEW_MAX_ROWS,
    SheetGrid,
)
from src.gui.sheet_viewer import (
    MENU_APPEND_CURRENT,
    MENU_INSERT_AFTER,
    MENU_INSERT_BEFORE,
    SheetViewer,
)
from src.gui.tree_column_fit import ColumnSpec, fit_treeview_columns
from src.gui.widgets import Tooltip
from src.infra import fs_safe
from src.infra.app_log import write_exception
from src.infra.debug_log import debug_log

DATA_FILE_TYPES: tuple[tuple[str, str], ...] = (
    ("Excel / CSV", "*.xlsx;*.xls;*.csv"),
    ("Excel", "*.xlsx;*.xls"),
    ("CSV", "*.csv"),
    ("All files", "*.*"),
)


def build_table_column_token(data_id: int | str) -> str:
    """列 ID から [Table:N] を作る。"""
    try:
        column_id = int(str(data_id).strip())
    except (TypeError, ValueError):
        return ""
    if column_id < 1:
        return ""
    return f"[Table:{column_id}]"


class DataPanel(ttk.Frame):
    """右ペインのテーブル／シートプレビュー。"""

    _COL_RATIOS: tuple[ColumnSpec, ...] = (
        ("id", 0.12, tk.CENTER),
        ("name", 0.38, tk.W),
        ("value", 0.50, tk.W),
    )

    def __init__(
        self,
        parent: tk.Misc,
        *,
        data_folder: str,
        on_load: Callable[[str], str | None],
        on_clear: Callable[[], None],
        on_prev: Callable[[], None],
        on_next: Callable[[], None],
        on_first: Callable[[], None],
        on_last: Callable[[], None],
        table_preview: Callable[[], list[tuple[int, str, str]]],
        row_label_text: Callable[[], str],
        excel_path: Callable[[], str],
        is_blocked: Callable[[], bool],
        can_navigate_rows: Callable[[], bool],
        view_mode: Callable[[], str],
        set_view_mode: Callable[[str], None],
        sheet_names: Callable[[], list[str]],
        current_sheet: Callable[[], str],
        set_current_sheet: Callable[[str], None],
        sheet_grid: Callable[[], SheetGrid | None],
        on_insert_data_cell: (
            Callable[[str, bool], None] | None
        ) = None,
        on_append_data_cell: Callable[[str], None] | None = None,
        data_loaded: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_load = on_load
        self._on_clear = on_clear
        self._on_prev = on_prev
        self._on_next = on_next
        self._on_first = on_first
        self._on_last = on_last
        self._table_preview = table_preview
        self._row_label_text = row_label_text
        self._excel_path = excel_path
        self._is_blocked = is_blocked
        self._can_navigate_rows = can_navigate_rows
        self._view_mode = view_mode
        self._set_view_mode = set_view_mode
        self._sheet_names = sheet_names
        self._current_sheet = current_sheet
        self._set_current_sheet = set_current_sheet
        self._sheet_grid = sheet_grid
        self._data_loaded = data_loaded
        self._on_insert_data_cell = on_insert_data_cell
        self._on_append_data_cell = on_append_data_cell
        self._data_folder = data_folder
        self._last_visible_width = 0
        self._sheet_visible = False
        self._view_signature_cache: tuple | None = None
        self.view_var = tk.StringVar(value=DATA_VIEW_TABLE)

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        self._build_header()
        self._build_preview()
        self._build_status_bar()

    def _build_header(self) -> None:
        """上部: ファイル操作・表示の切り替え（1 段目）と、カレント行の移動（2 段目）。"""
        # 2 段に分ける。1 段目: ファイルと表示の切り替え、2 段目: カレント行の移動。
        # 1 段に並べると、窓が狭いとき行の移動ボタンが右端の外へ押し出されて見えなくなる。
        header = ttk.Frame(self)
        header.grid(row=0, column=0, sticky=tk.EW, pady=(0, 4))
        # ファイル操作と表示の切り替えを 2 つのまとまりにし、狭いときは次の段へ折り返す。
        from src.gui.nav_palette import FlowFrame

        file_row = FlowFrame(header, gap=10)
        file_row.pack(fill=tk.X)
        file_group = ttk.Frame(file_row)
        self.file_btn = ttk.Button(file_group, text="ファイル選択", command=self._browse)
        self.file_btn.pack(side=tk.LEFT)
        self.clear_btn = ttk.Button(file_group, text="クリア", command=self._clear)
        self.clear_btn.pack(side=tk.LEFT, padx=(4, 0))
        view_group = ttk.Frame(file_row)
        ttk.Label(view_group, text="表示", foreground="#5f6b7a").pack(side=tk.LEFT, padx=(0, 4))
        for text, value in (("テーブル", DATA_VIEW_TABLE), ("シート", DATA_VIEW_SHEET)):
            ttk.Radiobutton(
                view_group,
                text=text,
                value=value,
                variable=self.view_var,
                command=self._change_view,
            ).pack(side=tk.LEFT, padx=(0, 4))

        nav_row = ttk.Frame(header)
        nav_row.pack(fill=tk.X, pady=(4, 0))
        self.first_btn = ttk.Button(nav_row, text="\u226a", width=3, command=self._on_first)
        self.prev_btn = ttk.Button(nav_row, text="<", width=3, command=self._on_prev)
        self.next_btn = ttk.Button(nav_row, text=">", width=3, command=self._on_next)
        self.last_btn = ttk.Button(nav_row, text="\u226b", width=3, command=self._on_last)
        for index, button in enumerate((self.first_btn, self.prev_btn, self.next_btn, self.last_btn)):
            button.pack(side=tk.LEFT, padx=(0 if index == 0 else 4, 0))
        self.row_label = ttk.Label(nav_row, text="行: -")
        self.row_label.pack(side=tk.LEFT, padx=(8, 0))
        self.sheet_combo = ttk.Combobox(nav_row, state="readonly", width=12)
        self.sheet_combo.pack(side=tk.RIGHT, padx=(8, 0), fill=tk.X, expand=True)
        self.sheet_combo.bind("<<ComboboxSelected>>", self._change_sheet)
        Tooltip(self.sheet_combo, "シート表示・[CurrentSheet] で使うシート")
        for button, tip in (
            (self.first_btn, "最初の行"),
            (self.prev_btn, "前の行"),
            (self.next_btn, "次の行"),
            (self.last_btn, "最後の行"),
        ):
            Tooltip(button, tip)

    def _build_preview(self) -> None:
        """データの表示: テーブル（Treeview）・シート・未読込の案内・右クリックメニュー。"""
        preview_frame = ttk.LabelFrame(self, text="データ", padding=4)
        preview_frame.grid(row=1, column=0, sticky=tk.NSEW)
        preview_frame.columnconfigure(0, weight=1)
        preview_frame.rowconfigure(0, weight=1)
        self._preview_frame = preview_frame
        cols = ("id", "name", "value")
        self.tree = ttk.Treeview(
            preview_frame,
            columns=cols,
            show="headings",
        )
        self.tree.heading("id", text="ID")
        self.tree.heading("name", text="項目名")
        self.tree.heading("value", text="値")
        for name, ratio, anchor in self._COL_RATIOS:
            self.tree.column(
                name,
                width=max(24, int(200 * ratio)),
                minwidth=24,
                stretch=False,
                anchor=anchor,
            )
        self._vscroll = ttk.Scrollbar(
            preview_frame,
            orient=tk.VERTICAL,
            command=self.tree.yview,
        )
        self._hscroll = ttk.Scrollbar(
            preview_frame,
            orient=tk.HORIZONTAL,
            command=self.tree.xview,
        )
        self.tree.configure(
            yscrollcommand=self._vscroll.set,
            xscrollcommand=self._on_tree_xscroll,
        )
        self.tree.grid(row=0, column=0, sticky=tk.NSEW)
        self._vscroll.grid(row=0, column=1, sticky=tk.NS)
        self._hscroll.grid(row=1, column=0, sticky=tk.EW)
        self._hscroll.grid_remove()
        # データ未読込のとき、空の表の代わりに何をすればよいかを出す（クリックでファイル選択）。
        self.empty_hint = tk.Label(
            preview_frame,
            text=self._empty_hint_text(""),
            fg="#5f6b7a",
            bg="#ffffff",
            justify=tk.CENTER,
            cursor="hand2",
        )
        self.empty_hint.bind("<Button-1>", lambda _e: self._browse())
        self.tree.bind(
            "<ButtonRelease-1>",
            self._on_column_resize,
            add="+",
        )
        self._table_menu_enabled = True
        self._table_menu = self._build_table_menu()
        self.tree.bind("<Button-3>", self._on_table_right_click)
        self.sheet_viewer = SheetViewer(
            preview_frame,
            on_select=self._on_sheet_cell,
            on_insert_flow=self._on_sheet_insert,
            on_append_flow=self._on_sheet_append,
        )
        self.sheet_viewer.grid(row=0, column=0, sticky=tk.NSEW)
        self.sheet_viewer.grid_remove()
        self.cell_label = ttk.Label(preview_frame, text="")
        self.cell_label.grid(row=2, column=0, columnspan=2, sticky=tk.W, pady=(4, 0))

    def _build_status_bar(self) -> None:
        """下部: 読み込んだファイル名。"""
        self.file_status_label = tk.Label(
            self,
            text="（未選択）",
            anchor=tk.W,
            padx=8,
            pady=3,
            relief=tk.SUNKEN,
            bd=1,
        )
        self.file_status_label.grid(row=2, column=0, sticky=tk.EW, pady=(4, 0))

    def _visible_width(self) -> int:
        return max(self.tree.winfo_width() - 2, 0)

    def _show_horizontal_scroll(self, *, needed: bool) -> None:
        if self._sheet_visible:
            self._hscroll.grid_remove()
            return
        if needed:
            if not self._hscroll.winfo_ismapped():
                self._hscroll.grid(row=1, column=0, sticky=tk.EW)
        else:
            self._hscroll.grid_remove()
            self.tree.xview_moveto(0)

    def _on_tree_xscroll(self, first: float | str, last: float | str) -> None:
        if self._hscroll.winfo_ismapped():
            self._hscroll.set(first, last)

    def _on_column_resize(self, event) -> None:
        region = self.tree.identify_region(event.x, event.y)
        if region == "separator":
            self._sync_columns(force=True)

    def _sync_columns(self, _event=None, *, force: bool = False) -> None:
        """列幅を表示幅へ比率配分する。"""
        if self._sheet_visible:
            return
        visible = self._visible_width()
        if visible <= 2:
            return
        if not force and visible == self._last_visible_width:
            return
        self._last_visible_width = visible
        needs_scroll = fit_treeview_columns(
            self.tree,
            self._COL_RATIOS,
            visible,
        )
        self._show_horizontal_scroll(needed=needs_scroll)
        if needs_scroll:
            self._hscroll.set(*self.tree.xview())

    def sync_columns(self) -> None:
        """外部から列幅・横スクロールを再同期する。"""
        self._sync_columns()

    def set_data_folder(self, folder: str) -> None:
        self._data_folder = folder

    def _initial_dir(self) -> str | None:
        """ファイル選択の開始フォルダ。前回のフォルダが無ければ、残っている親フォルダ。

        前回のファイルやフォルダが消えた・ネットワークが切れた・アクセスできないときも
        例外にしない（ここで止まるとファイル選択が開かなくなる）。
        """
        candidates = [self._data_folder]
        path = self._excel_path()
        if path:
            candidates.append(str(Path(path).parent))
        for text in candidates:
            if not text or not str(text).strip():
                continue
            current = Path(text)
            for folder in (current, *current.parents):
                # アクセス権の無いフォルダは「在る」と判定されても中を開けないので飛ばす。
                if fs_safe.is_dir(folder) and fs_safe.can_list_dir(folder):
                    return str(folder)
        return None

    def _ask_data_file(self) -> str:
        from src.gui.window_utils import shrink_open_file_dialog

        dialog_kwargs: dict = {
            "title": "データファイルを選択",
            "filetypes": list(DATA_FILE_TYPES),
            "parent": self.winfo_toplevel(),
        }
        initial = self._initial_dir()
        if initial:
            dialog_kwargs["initialdir"] = initial
        # OS 既定のファイル選択が過大になりがちなので、表示後に縮小する。
        shrink_open_file_dialog(title=str(dialog_kwargs["title"]))
        try:
            return str(filedialog.askopenfilename(**dialog_kwargs) or "")
        except tk.TclError as exc:
            # 開始フォルダが原因で開けないときは、指定なしでもう一度開く。
            debug_log("data_panel.browse.retry", error=repr(exc))
            dialog_kwargs.pop("initialdir", None)
            return str(filedialog.askopenfilename(**dialog_kwargs) or "")

    def _browse(self) -> None:
        if self._is_blocked():
            return
        try:
            path = self._ask_data_file()
        except Exception as exc:  # noqa: BLE001 - 黙って何も起きないより、理由を見せる
            write_exception("error", "data_panel.browse.failed", exc, with_traceback=True)
            messagebox.showerror("ファイル選択", f"ファイル選択を開けませんでした（{exc}）。", parent=self.winfo_toplevel())
            return
        if not path:
            return
        err = self._on_load(path)
        if err:
            messagebox.showerror("エラー", err)

    @staticmethod
    def _empty_hint_text(missing_name: str) -> str:
        if missing_name:
            return (
                f"前回のデータファイル「{missing_name}」が\n"
                "見つからないか、読み込めません。\n\n"
                "［ファイル選択］またはここをクリック"
            )
        return (
            "データファイル（Excel / CSV）を読み込むと、\n"
            "カレント行の値がここに出ます。\n\n"
            "［ファイル選択］またはここをクリック"
        )

    def _clear(self) -> None:
        if self._is_blocked():
            return
        if not self._excel_path():
            return
        self._on_clear()

    def _change_view(self) -> None:
        self._set_view_mode(self.view_var.get())

    def _change_sheet(self, _event: object = None) -> None:
        name = str(self.sheet_combo.get() or "").strip()
        if name:
            self._set_current_sheet(name)

    def _truncation_note(self, grid: SheetGrid | None) -> str:
        """上限超過時の注記。"""
        if grid is None or not grid.truncated:
            return ""
        return (
            f"先頭 {SHEET_VIEW_MAX_ROWS} 行 / "
            f"{SHEET_VIEW_MAX_COLS} 列まで表示"
        )

    def _refresh_cell_label(
        self,
        address: str = "",
        grid: SheetGrid | None = None,
    ) -> None:
        """選択番地と上限注記を更新する。"""
        if grid is None:
            grid = self._sheet_grid()
        note = self._truncation_note(grid)
        sheet = self._current_sheet()
        if address and sheet:
            text = f"{sheet}!{address}  [Data:{sheet},{address}]"
            if note:
                text = f"{text}  ({note})"
            self.cell_label.config(text=text)
            return
        self.cell_label.config(text=note)

    def _on_sheet_cell(self, address: str) -> None:
        self._refresh_cell_label(address)

    def _on_sheet_insert(self, token: str, before: bool) -> None:
        """シートセルを現在フロー行の前/後へ挿入する。"""
        if self._is_blocked() or self._on_insert_data_cell is None:
            return
        if not token:
            return
        self._on_insert_data_cell(token, before)

    def _on_sheet_append(self, token: str) -> None:
        """シートセルを現在フロー行へ追加する。"""
        if self._is_blocked() or self._on_append_data_cell is None:
            return
        if not token:
            return
        self._on_append_data_cell(token)

    def _build_table_menu(self) -> tk.Menu:
        """テーブル行の右クリック用メニューを作る。"""
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(
            label=MENU_APPEND_CURRENT,
            command=self._request_table_append,
        )
        menu.add_command(
            label=MENU_INSERT_BEFORE,
            command=lambda: self._request_table_insert(
                before=True,
            ),
        )
        menu.add_command(
            label=MENU_INSERT_AFTER,
            command=lambda: self._request_table_insert(
                before=False,
            ),
        )
        return menu

    def table_context_menu_labels(self) -> tuple[str, ...]:
        """テーブル右クリックメニューの表示名。"""
        last = self._table_menu.index(tk.END)
        if last is None:
            return ()
        return tuple(
            str(self._table_menu.entrycget(index, "label"))
            for index in range(int(last) + 1)
        )

    def selected_table_token(self) -> str:
        """選択行の [Table:N]。未選択は空。"""
        selection = self.tree.selection()
        if len(selection) != 1:
            return ""
        values = self.tree.item(selection[0], "values")
        if not values:
            return ""
        return build_table_column_token(values[0])

    def _set_table_menu_enabled(self, enabled: bool) -> None:
        """テーブル右クリックの有効/無効。"""
        self._table_menu_enabled = enabled
        state = tk.NORMAL if enabled else tk.DISABLED
        last = self._table_menu.index(tk.END)
        if last is None:
            return
        for index in range(int(last) + 1):
            self._table_menu.entryconfig(index, state=state)

    def _can_show_table_menu(self) -> bool:
        if not self._table_menu_enabled:
            return False
        if self._is_blocked():
            return False
        if (
            self._on_insert_data_cell is None
            and self._on_append_data_cell is None
        ):
            return False
        return bool(self.selected_table_token())

    def _on_table_right_click(self, event: tk.Event | None = None) -> None:
        if self._sheet_visible:
            return
        if event is None or not hasattr(event, "x"):
            return
        try:
            region = self.tree.identify_region(event.x, event.y)
        except tk.TclError as exc:
            debug_log(
                "gui.data_panel.identify_region_failed",
                error=repr(exc),
            )
            return
        except (AttributeError, TypeError):
            return
        if region not in ("cell", "tree"):
            return
        try:
            row_id = self.tree.identify_row(event.y)
        except tk.TclError as exc:
            debug_log(
                "gui.data_panel.identify_row_failed",
                error=repr(exc),
            )
            return
        except (AttributeError, TypeError):
            return
        if not row_id:
            return
        self.tree.selection_set(row_id)
        self.tree.focus(row_id)
        if not self._can_show_table_menu():
            return
        try:
            self._table_menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                self._table_menu.grab_release()
            except tk.TclError as exc:
                debug_log(
                    "gui.data_panel.menu_release_failed",
                    error=repr(exc),
                )

    def _request_table_insert(self, *, before: bool) -> None:
        if not self._can_show_table_menu():
            return
        token = self.selected_table_token()
        if not token or self._on_insert_data_cell is None:
            return
        self._on_insert_data_cell(token, before)

    def _request_table_append(self) -> None:
        if not self._can_show_table_menu():
            return
        token = self.selected_table_token()
        if not token or self._on_append_data_cell is None:
            return
        self._on_append_data_cell(token)

    def _show_table_view(self) -> None:
        self._sheet_visible = False
        self.sheet_viewer.grid_remove()
        self.tree.grid(row=0, column=0, sticky=tk.NSEW)
        self._vscroll.grid(row=0, column=1, sticky=tk.NS)
        self._sync_columns(force=True)

    def _show_sheet_view(self) -> None:
        self._sheet_visible = True
        self._hscroll.grid_remove()
        self._vscroll.grid_remove()
        self.tree.grid_remove()
        self.sheet_viewer.grid(row=0, column=0, sticky=tk.NSEW)
        grid = self._sheet_grid()
        self.sheet_viewer.show_grid(grid)
        self._refresh_cell_label(
            self.sheet_viewer.selected_address(),
            grid,
        )

    def _view_signature(
        self,
        *,
        path: str,
        row_label: str,
        mode: str,
        names: tuple[str, ...],
        preview: tuple[tuple[int, str, str], ...],
    ) -> tuple:
        """表とシートの中身が同じなら再描画を省くための印。"""
        grid_id = None
        if mode == DATA_VIEW_SHEET:
            grid = self._sheet_grid()
            grid_id = id(grid) if grid is not None else None
        return (
            path,
            row_label,
            mode,
            self._current_sheet(),
            names,
            preview,
            grid_id,
        )

    def refresh(self, *, busy: bool) -> None:
        """表示を更新する。中身が同じときはボタン状態だけ変える。"""
        path = self._excel_path()
        row_label = self._row_label_text()
        # 設定に残ったファイルが見つからない・読めないときは、未読込と分かるように出す。
        missing = bool(path) and self._data_loaded is not None and not self._data_loaded()
        name = Path(path).name if path else "（未選択）"
        self.file_status_label.config(text=f"{name}（読み込めません）" if missing else name)
        if path and not missing:
            self.empty_hint.place_forget()
        else:
            self.empty_hint.config(text=self._empty_hint_text(name if missing else ""))
            self.empty_hint.place(relx=0.5, rely=0.4, anchor=tk.CENTER)
        self.row_label.config(text=row_label)
        mode = self._view_mode()
        self.view_var.set(mode)
        names = tuple(self._sheet_names())
        self.sheet_combo["values"] = names
        current = self._current_sheet()
        if current and current in names:
            self.sheet_combo.set(current)
        elif names:
            self.sheet_combo.set(names[0])
        else:
            self.sheet_combo.set("")
        combo_state = (
            "readonly" if names and not busy else "disabled"
        )
        self.sheet_combo.config(state=combo_state)
        preview = tuple(self._table_preview())
        signature = self._view_signature(
            path=path,
            row_label=row_label,
            mode=mode,
            names=names,
            preview=preview,
        )
        if signature != self._view_signature_cache:
            for item in self.tree.get_children():
                self.tree.delete(item)
            for row in preview:
                self.tree.insert("", tk.END, values=row)
            if mode == DATA_VIEW_SHEET:
                self._show_sheet_view()
            else:
                self.cell_label.config(text="")
                self._show_table_view()
            self._view_signature_cache = signature
        self._set_table_menu_enabled(not busy)
        self.sheet_viewer.set_menu_enabled(not busy)
        state = tk.DISABLED if busy else tk.NORMAL
        self.file_btn.config(state=state)
        has_file = bool(path)
        clear_state = tk.NORMAL if has_file and not busy else tk.DISABLED
        self.clear_btn.config(state=clear_state)
        has_rows = (not busy) and self._can_navigate_rows()
        self.first_btn.config(state=state if has_rows else tk.DISABLED)
        self.prev_btn.config(state=state if has_rows else tk.DISABLED)
        self.next_btn.config(state=state if has_rows else tk.DISABLED)
        self.last_btn.config(state=state if has_rows else tk.DISABLED)
