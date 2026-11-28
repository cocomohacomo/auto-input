"""Auto-Input メイン GUI。"""

from __future__ import annotations

import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from src.app_controller import AppController
from src.infra.debug_log import debug_log
from src.infra.setting_store import atomic_write_text
from src.controller.app_state import MIN_FLOWS
from src.paths import APP_VERSION
from src.gui.data_panel import DataPanel
from src.gui.grid_editor import DataGridEditor
from src.gui.main_thread import MainThreadDispatcher
from src.gui.flow_control_panel import FlowControlPanel
from src.gui.status_bar import StatusBar
from src.controller.status_view import ACTION_EDIT_COMMAND, ACTION_FIX_INVALID, ACTION_LOAD_DATA
from src.gui.image_template_manager import ImageTemplateManager
from src.gui.settings_dialog import SettingsDialog, SettingsForm
from src.gui.widgets import Tooltip, TreeCellTooltip
from src.gui.tree_column_fit import (
    layout_widths,
    compute_column_widths,
    needs_horizontal_scroll,
    scale_xview_scroll_args,
)
from src.gui.tree_highlight import (
    COMMAND_PLACEHOLDER,
    PLACEHOLDER_TAG,
    configure_placeholder_tag,
    INVALID_MARK,
    configure_invalid_tag,
    configure_processing_tag,
    marked_row_values,
    enable_treeview_item_tags,
    processing_row_index,
    row_tags_for_index,
    scroll_highlight_into_view,
)


class AutoInputApp:
    """Tkinter GUI。"""

    _GRID_COL_RATIOS: tuple[tuple[str, float, str], ...] = (
        # コマンドが一番読みたい列なので広く取る。ほかの列の全文はツールチップで出す。
        ("order", 0.08, tk.CENTER),
        ("label", 0.14, tk.W),
        ("command", 0.46, tk.W),
        ("sent", 0.14, tk.W),
        ("flow", 0.18, tk.W),
    )
    # 従来（画面幅の 1/2）の 1.5 倍。
    _INITIAL_WIDTH_RATIO = 0.75
    MIN_WINDOW_SIZE = (760, 420)
    _RESIZE_SYNC_DELAY_MS = 80

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        # ほかのスレッドからの画面更新は、すべてこのキュー経由で画面スレッドへ渡す（R-12）。
        self._ui_thread_id = threading.get_ident()
        self._dispatcher = MainThreadDispatcher(
            lambda ms, fn: self.root.after(ms, fn),
        )
        self.root.title(f"Auto-Input v{APP_VERSION}")
        # ツールバー・データパネルの操作が窓の外へはみ出さない大きさ。
        self.root.minsize(*self.MIN_WINDOW_SIZE)
        self.controller = AppController(on_change=self._refresh_ui)
        from src.infra.app_log import write

        write("info", "app.start")
        self._image_manager: ImageTemplateManager | None = None
        self._grid_columns_applied = False
        self._last_root_size = (0, 0)
        self._resize_sync_after_id: str | None = None
        self._refresh_pending = False
        self._closed = False
        self._build_ui()
        self._set_initial_geometry()
        self.grid_editor = DataGridEditor(
            self.root,
            self.tree,
            is_blocked=self._grid_edit_blocked,
            on_command_commit=self.controller.set_command,
            on_label_commit=self.controller.set_label,
            on_move_up=self.controller.move_flow_up,
            on_move_down=self.controller.move_flow_down,
            can_edit_column=self._can_edit_grid_column,
            on_edit_flow_control=self._edit_flow_control,
        )
        TreeCellTooltip(self.tree, self._grid_cell_tooltip)
        self.tree.bind("<Delete>", self._on_grid_delete_key, add="+")
        self.root.bind("<Control-n>", lambda _e: self._shortcut(self._add_flow))
        self.root.bind("<Control-N>", lambda _e: self._shortcut(self._add_flow))
        self.controller.set_main_thread_runner(self._call_on_main)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Configure>", self._on_root_configure, add="+")
        self.root.after(100, self._register_hwnd)
        self.root.after_idle(self._apply_pane_sash)
        self._dispatcher.start()
        self._refresh_ui()

    def _set_initial_geometry(self) -> None:
        """起動時ウィンドウサイズを設定する。"""
        self.root.update_idletasks()
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = max(
            self.root.minsize()[0],
            int(screen_w * self._INITIAL_WIDTH_RATIO),
        )
        height = max(self.root.minsize()[1], screen_h // 2)
        self.root.geometry(f"{width}x{height}")

    def _grid_visible_width(self) -> int:
        return max(self.tree.winfo_width() - 2, 0)

    def _show_grid_horizontal_scroll(self, *, needed: bool) -> None:
        if needed:
            if not self._hscroll.winfo_ismapped():
                self._hscroll.grid(row=1, column=0, sticky=tk.EW)
        else:
            self._hscroll.grid_remove()
            self.tree.xview_moveto(0)

    def _on_grid_xview(self, *args: str) -> None:
        """横スクロールバー操作を列幅に見合う量で Treeview へ渡す。"""
        scaled = scale_xview_scroll_args(args)
        self.tree.xview(*scaled)

    def _on_tree_xscroll(self, first: str, last: str) -> None:
        if self._hscroll.winfo_ismapped():
            self._hscroll.set(first, last)
        self._on_grid_view_scrolled()

    def _on_tree_yscroll(self, first: str, last: str) -> None:
        self._vscroll.set(first, last)
        self._on_grid_view_scrolled()

    def _on_grid_view_scrolled(self) -> None:
        """スクロールに合わせて選択枠を追従させる。"""
        if self._resize_sync_after_id is not None:
            return
        if getattr(self, "_grid_scroll_syncing", False):
            return
        if not hasattr(self, "grid_editor"):
            return
        self._grid_scroll_syncing = True
        try:
            self.grid_editor.on_tree_scrolled()
        finally:
            self._grid_scroll_syncing = False

    def _on_grid_shift_wheel(self, event) -> str | None:
        """Shift+ホイールで左ペインを横スクロールする。"""
        if not event.state & 0x0001:
            return None
        if not self._hscroll.winfo_ismapped():
            return None
        step = -1 if int(event.delta) > 0 else 1
        self._on_grid_xview("scroll", str(step), "units")
        return "break"

    def _on_hscroll_wheel(self, event) -> str:
        """横スクロールバー上のホイール。"""
        step = -1 if int(event.delta) > 0 else 1
        self._on_grid_xview("scroll", str(step), "units")
        return "break"

    def _on_grid_column_resize(self, event) -> None:
        region = self.tree.identify_region(event.x, event.y)
        if region != "separator":
            return
        self.controller.set_flow_column_widths(
            self._current_grid_column_widths(),
        )
        self._fill_command_column()
        self._update_grid_hscroll()

    def _current_grid_column_widths(self) -> dict[str, int]:
        """表示中の左ペイン列幅。"""
        return {
            name: max(24, int(self.tree.column(name, "width")))
            for name, _ratio, _anchor in self._GRID_COL_RATIOS
        }

    def _apply_grid_column_widths(self, widths: dict[str, int]) -> None:
        """固定列幅を Treeview へ適用する。"""
        for name, _ratio, anchor in self._GRID_COL_RATIOS:
            width = max(24, int(widths.get(name, 24)))
            self.tree.column(
                name,
                width=width,
                minwidth=24,
                stretch=False,
                anchor=anchor,
            )
        self._update_grid_hscroll()

    def _layout_initial_grid_columns(self) -> None:
        """保存幅または既存比率で左ペイン列を一度だけ決める。"""
        if self._grid_columns_applied:
            return
        visible = self._grid_visible_width()
        if visible <= 2:
            return
        saved = self.controller.state.flow_column_widths
        if saved:
            self._apply_grid_column_widths(saved)
        else:
            computed = compute_column_widths(
                self._GRID_COL_RATIOS,
                visible,
            )
            if computed is None:
                return
            widths = {
                name: width
                for (name, _ratio, _anchor), width in zip(
                    self._GRID_COL_RATIOS,
                    computed,
                )
            }
            self._apply_grid_column_widths(widths)
            self.controller.set_flow_column_widths(widths)
        self._grid_columns_applied = True

    def _fill_command_column(self) -> None:
        """コマンド列に残りの幅をあてる（窓・ペインの大きさに追従する）。

        ほかの列は利用者が決めた幅（保存値）を保ち、入りきらないときだけ表示上で縮める。
        """
        visible = self._grid_visible_width()
        if visible <= 2 or not self._grid_columns_applied:
            return
        preferred = dict(self.controller.state.flow_column_widths) or self._current_grid_column_widths()
        widths = layout_widths(
            {name: preferred.get(name, 80) for name, _r, _a in self._GRID_COL_RATIOS},
            "command",
            visible,
        )
        for name, width in widths.items():
            if int(self.tree.column(name, "width")) != width:
                self.tree.column(name, width=width)

    def _update_grid_hscroll(self) -> None:
        """列幅合計が表示幅を超えたら横スクロールを出す。"""
        visible = self._grid_visible_width()
        if visible <= 2:
            return
        total = sum(
            int(self.tree.column(name, "width"))
            for name, _ratio, _anchor in self._GRID_COL_RATIOS
        )
        needed = needs_horizontal_scroll(total, visible)
        self._show_grid_horizontal_scroll(needed=needed)
        if needed:
            self._hscroll.set(*self.tree.xview())

    def _schedule_pane_column_sync(self, _event=None) -> None:
        """右ペイン列幅と左ペイン横スクロールを間引く。"""
        if self._resize_sync_after_id is None:
            if hasattr(self, "grid_editor"):
                self.grid_editor._hide_focus_ring()
        else:
            self.root.after_cancel(self._resize_sync_after_id)
        self._resize_sync_after_id = self.root.after(
            self._RESIZE_SYNC_DELAY_MS,
            self._run_pane_column_sync,
        )

    def _on_ui_thread(self) -> bool:
        return threading.get_ident() == self._ui_thread_id

    def _ui_alive(self) -> bool:
        """ウィンドウが破棄されたあとの更新を止める。画面スレッドからだけ呼ぶ。"""
        if self._closed:
            return False
        try:
            return bool(self.root.winfo_exists())
        except tk.TclError as exc:
            debug_log("gui.app.ui_alive_failed", error=repr(exc))
            return False

    def _call_on_main(self, fn: object) -> None:
        """ワーカーから画面スレッドへ処理を渡す。破棄後は渡さない。

        どのスレッドから呼ばれても Tk には触れず、キューに入れるだけにする。
        """
        if self._closed:
            return
        self._dispatcher.post(fn)  # type: ignore[arg-type]

    def _run_pane_column_sync(self) -> None:
        self._resize_sync_after_id = None
        if not self._ui_alive():
            return
        try:
            self._layout_initial_grid_columns()
            self._fill_command_column()
            self._update_grid_hscroll()
            self.data_panel.sync_columns()
            if hasattr(self, "grid_editor") and not self.grid_editor.is_editing:
                self.grid_editor._update_focus_ring()
        except tk.TclError as exc:
            debug_log("gui.app.pane_sync_failed", error=repr(exc))
            return

    def _on_root_configure(self, event) -> None:
        if event.widget is not self.root:
            return
        size = (int(event.width), int(event.height))
        if size == self._last_root_size:
            return
        self._last_root_size = size
        self._schedule_pane_column_sync()

    def _on_sash_release(self, _event=None) -> None:
        """サッシュ確定後に右ペイン列幅と左ペイン横スクロールを更新する。"""
        if self._resize_sync_after_id is not None:
            self.root.after_cancel(self._resize_sync_after_id)
            self._resize_sync_after_id = None
        self._run_pane_column_sync()

    def _grid_edit_blocked(self) -> bool:
        return self.controller.state.is_inputting

    def _can_edit_grid_column(self, column: str) -> bool:
        return column in (
            DataGridEditor.LABEL_COL,
            DataGridEditor.COMMAND_COL,
            DataGridEditor.FLOW_COL,
        )

    def _register_hwnd(self) -> None:
        if not self._ui_alive():
            return
        try:
            self.controller.set_self_hwnd(self.root.winfo_id())
        except tk.TclError as exc:
            debug_log("gui.app.register_hwnd_failed", error=repr(exc))
            return
        self.controller.startup()

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=(8, 8, 8, 4))
        main.pack(fill=tk.BOTH, expand=True)
        main.rowconfigure(0, weight=1)
        main.columnconfigure(0, weight=1)

        self.paned = ttk.Panedwindow(main, orient=tk.HORIZONTAL)
        self.paned.grid(row=0, column=0, sticky=tk.NSEW)
        self.paned.bind("<ButtonRelease-1>", self._on_sash_release, add="+")

        left_wrap = ttk.Frame(self.paned, padding=(0, 0, 4, 0))
        left_wrap.columnconfigure(0, weight=1)
        left_wrap.rowconfigure(1, weight=1)
        self.paned.add(left_wrap, weight=3)

        # 「フロー」の操作と「アプリ」の操作を分けて並べる。
        left_toolbar = ttk.Frame(left_wrap)
        left_toolbar.grid(row=0, column=0, sticky=tk.W, pady=(0, 4))

        def tool(text: str, command, tip: str, *, width: int | None = None) -> ttk.Button:
            button = ttk.Button(left_toolbar, text=text, command=command, width=width)
            button.pack(side=tk.LEFT, padx=(4, 0) if left_toolbar.winfo_children()[:-1] else 0)
            Tooltip(button, tip)
            return button

        def separator() -> None:
            ttk.Separator(left_toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=(8, 4))

        self.move_up_btn = tool("↑", self._move_flow_up, "フローを上へ（Alt+↑）", width=3)
        self.move_down_btn = tool("↓", self._move_flow_down, "フローを下へ（Alt+↓）", width=3)
        self.add_flow_btn = tool("フロー挿入", self._add_flow, "選択中のフローの下に空のフローを挿入（Ctrl+N）")
        self.remove_flow_btn = tool("フロー削除", self._remove_flow, "選択中のフローを削除（Delete）")
        separator()
        self.image_template_btn = tool("画像登録", self._open_image_templates, "[Image:…] で使う画像を登録・管理")
        self.settings_btn = tool("設定", self._open_settings, "開始ホットキー・待機時間・安全設定など")
        self.topmost_var = tk.BooleanVar(value=self.controller.state.always_on_top)
        self.topmost_btn = ttk.Checkbutton(
            left_toolbar,
            text="最前面固定",
            variable=self.topmost_var,
            command=self._toggle_always_on_top,
        )
        self.topmost_btn.pack(side=tk.LEFT, padx=(8, 0))
        Tooltip(self.topmost_btn, "この画面をほかのウィンドウより手前に固定")
        self.root.attributes("-topmost", self.controller.state.always_on_top)

        grid_frame = ttk.LabelFrame(left_wrap, text="フロー", padding=4)
        grid_frame.grid(row=1, column=0, sticky=tk.NSEW)
        grid_frame.columnconfigure(0, weight=1)
        grid_frame.rowconfigure(0, weight=1)
        self._grid_frame = grid_frame

        cols = ("order", "label", "command", "sent", "flow")
        self.tree = ttk.Treeview(
            grid_frame,
            columns=cols,
            show="headings",
        )
        self.tree.heading("order", text="フロー")
        self.tree.heading("label", text="ラベル")
        self.tree.heading("command", text="コマンド")
        self.tree.heading("sent", text="評価値")
        self.tree.heading("flow", text="フロー制御")
        for name, ratio, anchor in self._GRID_COL_RATIOS:
            self.tree.column(
                name,
                width=max(24, int(400 * ratio)),
                minwidth=24,
                stretch=False,
                anchor=anchor,
            )
        scroll = ttk.Scrollbar(
            grid_frame, orient=tk.VERTICAL, command=self.tree.yview
        )
        self._vscroll = scroll
        self._hscroll = ttk.Scrollbar(
            grid_frame, orient=tk.HORIZONTAL, command=self._on_grid_xview
        )
        self.tree.configure(
            yscrollcommand=self._on_tree_yscroll,
            xscrollcommand=self._on_tree_xscroll,
        )
        configure_processing_tag(self.tree)
        configure_invalid_tag(self.tree)
        configure_placeholder_tag(self.tree)
        self.tree.grid(row=0, column=0, sticky=tk.NSEW)
        scroll.grid(row=0, column=1, sticky=tk.NS)
        self._hscroll.grid(row=1, column=0, sticky=tk.EW)
        self._hscroll.grid_remove()
        self.tree.bind(
            "<ButtonRelease-1>",
            self._on_grid_column_resize,
            add="+",
        )
        self.tree.bind("<MouseWheel>", self._on_grid_shift_wheel, add="+")
        self._hscroll.bind("<MouseWheel>", self._on_hscroll_wheel)

        # 選択中のフローのフロー制御（ダイアログではなく、表の下でその場で編集する）。
        self.flow_panel = FlowControlPanel(left_wrap, on_change=self.controller.set_flow_control)
        self.flow_panel.grid(row=2, column=0, sticky=tk.EW, pady=(4, 0))
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_flow_panel(), add="+")

        self.status_bar = StatusBar(left_wrap, on_action=self._on_status_action)
        self.status_bar.grid(row=3, column=0, sticky=tk.EW, pady=(4, 0))
        self._grid_font = tkfont.nametofont("TkDefaultFont")

        right_wrap = ttk.Frame(self.paned, padding=(4, 0, 0, 0))
        right_wrap.columnconfigure(0, weight=1)
        right_wrap.rowconfigure(0, weight=1)
        self.paned.add(right_wrap, weight=2)
        self.data_panel = DataPanel(
            right_wrap,
            data_folder=self.controller.state.data_folder,
            on_load=self.controller.load_data,
            on_clear=self.controller.clear_data,
            on_prev=self.controller.prev_row,
            on_next=self.controller.next_row,
            on_first=self.controller.first_row,
            on_last=self.controller.last_row,
            table_preview=self.controller.table_column_preview,
            row_label_text=self.controller.data_row_label_text,
            excel_path=lambda: self.controller.state.excel_path,
            is_blocked=self._grid_edit_blocked,
            can_navigate_rows=self.controller.has_excel_rows,
            view_mode=lambda: self.controller.state.data_view_mode,
            set_view_mode=self.controller.set_data_view_mode,
            sheet_names=self.controller.data_sheet_names,
            current_sheet=lambda: self.controller.state.current_sheet_name,
            set_current_sheet=self.controller.set_current_sheet,
            sheet_grid=self.controller.current_sheet_grid,
            on_insert_data_cell=self._insert_data_cell_flow,
            on_append_data_cell=self._append_data_cell_flow,
        )
        self.data_panel.grid(row=0, column=0, sticky=tk.NSEW)

        style = ttk.Style(self.root)
        enable_treeview_item_tags(style)
        style.map(
            "Treeview",
            background=[("selected", "#d9ebf9")],
            foreground=[("selected", "#000000")],
        )

    def _toggle_always_on_top(self) -> None:
        enabled = self.topmost_var.get()
        self.root.attributes("-topmost", enabled)
        self.controller.set_always_on_top(enabled)

    def _apply_pane_sash(self) -> None:
        self.root.update_idletasks()
        width = self.paned.winfo_width()
        if width <= 1:
            self.root.after(50, self._apply_pane_sash)
            return
        self.paned.sashpos(0, int(width * 0.58))
        self._run_pane_column_sync()

    def _move_flow_up(self) -> None:
        if self.controller.state.is_inputting:
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        if self.controller.move_flow_up(row_index):
            self.grid_editor.focus_row_index = max(0, row_index - 1)

    def _move_flow_down(self) -> None:
        if self.controller.state.is_inputting:
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        if self.controller.move_flow_down(row_index):
            self.grid_editor.focus_row_index = row_index + 1

    def _add_flow(self) -> None:
        if self.controller.state.is_inputting:
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        new_index = self.controller.insert_flow_after(row_index)
        if new_index is not None:
            self.grid_editor.focus_row_index = new_index

    def _insert_data_cell_flow(
        self,
        token: str,
        before: bool,
    ) -> None:
        """データトークンを現在フロー行の前/後に挿入する。"""
        if self.controller.state.is_inputting:
            return
        if not token.strip():
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        new_index = self.controller.insert_flow_command(
            row_index,
            token,
            before=before,
        )
        if new_index is not None:
            self.grid_editor.focus_row_index = new_index

    def _append_data_cell_flow(self, token: str) -> None:
        """データトークンを現在フロー行へ追加する。"""
        if self.controller.state.is_inputting:
            return
        if not token.strip():
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        new_index = self.controller.append_flow_command(row_index, token)
        if new_index is not None:
            self.grid_editor.focus_row_index = new_index

    def _remove_flow(self) -> None:
        if self.controller.state.is_inputting:
            return
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        new_index = self.controller.remove_flow_at(row_index)
        if new_index is not None:
            self.grid_editor.focus_row_index = new_index

    def _edit_flow_control(self) -> None:
        """表のフロー制御列で F2 / ダブルクリック: 下の詳細欄へ移る。"""
        if self.controller.state.is_inputting:
            return
        self._sync_flow_panel()
        self.flow_panel.focus_editor()

    def _sync_flow_panel(self) -> None:
        """詳細欄を、表で選んでいるフローに合わせる。"""
        commands = self.controller.state.commands
        if not commands or not hasattr(self, "grid_editor"):
            return
        row_index = max(0, min(self.grid_editor.focus_row_index, len(commands) - 1))
        control = self.controller.get_flow_control(row_index).normalized()
        busy = self.controller.state.is_inputting
        self.flow_panel.set_enabled(not busy)
        if self.flow_panel.row_index == row_index and self.flow_panel.current_control() == control:
            # 同じ内容なら作り直さない（比較値を打っている途中のカーソルを動かさない）。
            self.flow_panel.set_target_count(len(commands))
            return
        self.flow_panel.load(
            row_index,
            self.controller.get_flow_control(row_index),
            flow_count=len(commands),
        )

    def _on_status_action(self, action: str) -> None:
        """ステータスバーのクリック: 開始できない原因の場所へ。"""
        if self.controller.state.is_inputting:
            return
        if action == ACTION_FIX_INVALID:
            self._jump_to_first_invalid()
        elif action == ACTION_LOAD_DATA:
            self.data_panel._browse()
        elif action == ACTION_EDIT_COMMAND:
            items = self.tree.get_children()
            if items:
                self.grid_editor.focus_row_index = 0
                self.grid_editor._begin_cell_edit(items[0], DataGridEditor.COMMAND_COL)

    def _open_image_templates(self) -> None:
        if self.controller.state.is_inputting:
            return
        if ImageTemplateManager.focus_existing():
            return

        def on_change(templates, common_confidence) -> None:
            self.controller.set_image_templates(templates)
            self.controller.set_image_default_confidence(common_confidence)

        def on_closed() -> None:
            self._image_manager = None

        self._image_manager = ImageTemplateManager(
            self.root,
            templates=list(self.controller.state.image_templates),
            image_default_confidence=(
                self.controller.state.image_default_confidence
            ),
            on_change=on_change,
            on_closed=on_closed,
        )

    def _import_scenario(self, parent: tk.Misc) -> SettingsForm | None:
        """シナリオ JSON を読み込む。成功時は設定欄用の値を返す。"""
        if self.controller.state.is_inputting:
            return None
        path = filedialog.askopenfilename(
            parent=parent,
            title="シナリオのインポート",
            filetypes=[("JSON", "*.json"), ("すべて", "*.*")],
        )
        if not path:
            return None
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except OSError as exc:
            messagebox.showerror(
                "シナリオのインポート",
                f"ファイルを読み取れません。 ({exc})",
                parent=parent,
            )
            return None
        error = self.controller.import_scenario_text(text)
        if error:
            messagebox.showerror(
                "シナリオのインポート",
                error,
                parent=parent,
            )
            return None
        if self._image_manager is not None:
            self._image_manager.abandon()
            self._image_manager = None
        self._apply_imported_view()
        messagebox.showinfo(
            "シナリオのインポート",
            "シナリオを読み込みました。",
            parent=parent,
        )
        return self._settings_form()

    def _apply_imported_view(self) -> None:
        """インポート後の最前面と列幅を画面へ反映する。"""
        state = self.controller.state
        self.topmost_var.set(state.always_on_top)
        self.root.attributes("-topmost", state.always_on_top)
        if state.flow_column_widths:
            self._apply_grid_column_widths(state.flow_column_widths)

    def _export_scenario(self, parent: tk.Misc, scenario_name: str) -> None:
        """表示中のシナリオ名をファイル名にして JSON を書き出す。"""
        if self.controller.state.is_inputting:
            return
        path = filedialog.asksaveasfilename(
            parent=parent,
            title="シナリオのエクスポート",
            initialfile=f"{scenario_name}.json",
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
            confirmoverwrite=True,
        )
        if not path:
            return
        error = self.controller.set_scenario_name(scenario_name)
        if error:
            messagebox.showwarning("シナリオ名", error, parent=parent)
            return
        text, export_error = self.controller.export_scenario_text()
        if export_error or text is None:
            messagebox.showerror(
                "シナリオのエクスポート",
                export_error or "シナリオを書き出せません。",
                parent=parent,
            )
            return
        try:
            atomic_write_text(Path(path), text)
        except OSError as exc:
            messagebox.showerror(
                "シナリオのエクスポート",
                f"ファイルを保存できません。 ({exc})",
                parent=parent,
            )

    def _settings_form(self) -> SettingsForm:
        """現在の状態から設定ウィンドウの表示値を作る。"""
        state = self.controller.state
        return SettingsForm(
            trigger_command=state.trigger_command,
            command_interval_ms=state.command_interval_ms,
            max_skip_count=state.max_skip_count,
            clear_clipboard_per_flow=state.clear_clipboard_per_flow,
            image_match_full_desktop=state.image_match_full_desktop,
            scenario_name=state.scenario_name,
            log_level=state.log_level,
            on_empty_data=state.on_empty_data,
            stop_on_user_input=state.stop_on_user_input,
            notify_on_finish=state.notify_on_finish,
            hardware_key_step_delay_ms=state.hardware_key_step_delay_ms,
            flow_interval_ms=state.flow_interval_ms,
        )

    def _open_settings(self) -> None:
        if self.controller.state.is_inputting:
            return
        SettingsDialog(
            self.root,
            form=self._settings_form(),
            on_apply=self.controller.apply_settings,
            on_import=self._import_scenario,
            on_export=self._export_scenario,
        )

    def _shortcut(self, action) -> str | None:
        """画面全体のショートカット。セル編集中・実行中は入力欄に任せる。"""
        if self.controller.state.is_inputting or self.grid_editor.is_editing:
            return None
        action()
        return "break"

    def _on_grid_delete_key(self, _event=None) -> str | None:
        """Delete でフローを削除する。中身がある行は確認してから。"""
        if self.controller.state.is_inputting or self.grid_editor.is_editing:
            return None
        self.grid_editor._ensure_focus()
        row_index = self.grid_editor.focus_row_index
        commands = self.controller.state.commands
        command = commands[row_index] if 0 <= row_index < len(commands) else ""
        if command.strip() and not messagebox.askyesno(
            "フロー削除",
            f"フロー{row_index + 1} を削除しますか？\n{command}",
            parent=self.root,
        ):
            return "break"
        self._remove_flow()
        return "break"

    def _grid_cell_tooltip(self, item: str, column: str) -> str | None:
        """セルのツールチップ: 誤りのある行はエラー、ほかは列幅に収まらない全文。"""
        row_index = self.tree.index(item)
        error = getattr(self, "_invalid_rows", {}).get(row_index)
        if error and column in (DataGridEditor.COMMAND_COL, "#1"):
            return f"{INVALID_MARK} {error}"
        try:
            index = int(column.lstrip("#")) - 1
            value = str(self.tree.item(item, "values")[index])
        except (ValueError, IndexError):
            return None
        name = self._GRID_COL_RATIOS[index][0]
        width = int(self.tree.column(name, "width"))
        if value and self._grid_font.measure(value) > width - 8:
            return value
        return None

    def _jump_to_first_invalid(self, _event=None) -> None:
        """ステータスバーのクリックで、最初の誤りのある行のコマンドを編集する。"""
        invalid = getattr(self, "_invalid_rows", {})
        if not invalid or self.controller.state.is_inputting:
            return
        row_index = min(invalid)
        items = self.tree.get_children()
        if row_index >= len(items):
            return
        self.tree.see(items[row_index])
        self.grid_editor.focus_row_index = row_index
        self.grid_editor._begin_cell_edit(items[row_index], DataGridEditor.COMMAND_COL)

    def _refresh_ui(self) -> None:
        if not self._on_ui_thread():
            # コントローラの通知がワーカーから来た場合も、Tk は画面スレッドでだけ触る。
            self._call_on_main(self._refresh_ui)
            return
        if self._refresh_pending or not self._ui_alive():
            return
        self._refresh_pending = True
        try:
            self.root.after(0, self._run_refresh_ui)
        except tk.TclError as exc:
            debug_log("gui.app.refresh_schedule_failed", error=repr(exc))
            self._refresh_pending = False

    def _apply_grid_rows(self, highlight: int | None) -> bool:
        """グリッドを更新する。全削除した場合 True。"""
        rows = self.controller.grid_rows()
        invalid = self._invalid_rows
        rows = [marked_row_values(row, index in invalid) for index, row in enumerate(rows)]
        # まだ何も入力していなければ、最初の行に入力例を出す。
        placeholder = not any(command.strip() for command in self.controller.state.commands)
        if placeholder and rows:
            first = rows[0]
            rows[0] = (first[0], first[1], COMMAND_PLACEHOLDER, *first[3:])

        def tags(row_index: int) -> tuple[str, ...]:
            if placeholder and row_index == 0:
                return (PLACEHOLDER_TAG,)
            return row_tags_for_index(row_index, highlight, invalid)

        items = self.tree.get_children()
        if (
            self.controller.state.is_inputting
            and len(items) == len(rows)
        ):
            for row_index, (item, row) in enumerate(zip(items, rows)):
                self.tree.item(
                    item,
                    values=row,
                    tags=tags(row_index),
                )
            return False
        for item in items:
            self.tree.delete(item)
        for row_index, row in enumerate(rows):
            self.tree.insert(
                "",
                tk.END,
                values=row,
                tags=tags(row_index),
            )
        return True

    def _run_refresh_ui(self) -> None:
        self._refresh_pending = False
        if not self._ui_alive():
            return
        try:
            self._apply_refresh()
        except tk.TclError as exc:
            debug_log("gui.app.refresh_failed", error=repr(exc))
            return

    def _apply_refresh(self) -> None:
        st = self.controller.state
        self._invalid_rows = self.controller.invalid_flow_errors()
        self.status_bar.show(self.controller.status_view())
        if self.topmost_var.get() != st.always_on_top:
            self.topmost_var.set(st.always_on_top)
            self.root.attributes("-topmost", st.always_on_top)

        grid_rebuilt = False
        highlight = processing_row_index(
            is_inputting=st.is_inputting,
            processing_flow_order=st.processing_flow_order,
        )
        if not self.grid_editor.is_editing:
            grid_rebuilt = self._apply_grid_rows(highlight)
        self._sync_flow_panel()

        busy = st.is_inputting
        focus = self.grid_editor.focus_row_index
        count = len(st.commands)
        can_up = (not busy) and focus > 0
        can_down = (not busy) and count > 0 and focus < count - 1
        self.settings_btn.config(state=tk.DISABLED if busy else tk.NORMAL)
        self.topmost_btn.config(state=tk.DISABLED if busy else tk.NORMAL)
        self.move_up_btn.config(
            state=tk.NORMAL if can_up else tk.DISABLED
        )
        self.move_down_btn.config(
            state=tk.NORMAL if can_down else tk.DISABLED
        )
        self.add_flow_btn.config(state=tk.DISABLED if busy else tk.NORMAL)
        can_remove = not busy and len(st.commands) > MIN_FLOWS
        self.remove_flow_btn.config(
            state=tk.NORMAL if can_remove else tk.DISABLED
        )
        self.image_template_btn.config(
            state=tk.DISABLED if busy else tk.NORMAL
        )
        self.data_panel.set_data_folder(st.data_folder)
        self.data_panel.refresh(busy=busy)

        if self.controller.pending_finish_notice and not st.is_inputting:
            title, message, kind = self.controller.pending_finish_notice
            self.controller.pending_finish_notice = None
            if kind == "warning":
                messagebox.showwarning(title, message)
            elif kind == "error":
                messagebox.showerror(title, message)
            else:
                messagebox.showinfo(title, message)

        if self.controller.pending_error and not st.is_inputting:
            msg = self.controller.pending_error
            self.controller.pending_error = None
            messagebox.showerror("エラー", msg)

        if highlight is not None:
            scroll_highlight_into_view(self.tree, highlight)
        if not self.grid_editor.is_editing:
            self.grid_editor.after_refresh(
                processing=highlight is not None,
            )
        if grid_rebuilt:
            self._run_pane_column_sync()

    def _on_close(self) -> None:
        from src.messages import (
            CLOSE_WHILE_RUNNING,
            ENGINE_STILL_RUNNING,
            INPUT_STOPPED_ON_CLOSE_CANCEL,
        )

        if self.controller.state.is_inputting:
            if not messagebox.askokcancel(
                "終了確認",
                CLOSE_WHILE_RUNNING,
                parent=self.root,
            ):
                return
            if not self.controller.stop_and_wait_input(timeout=6.0):
                messagebox.showwarning(
                    "終了できません",
                    ENGINE_STILL_RUNNING,
                    parent=self.root,
                )
                return
        err = self.controller.try_save(force=True)
        if err:
            messagebox.showwarning(
                "保存できません",
                (
                    f"{err}\n\n"
                    "config.json への書き込み権限を確認してください。"
                ),
                parent=self.root,
            )
            if not messagebox.askokcancel(
                "終了確認",
                "設定を保存せずに終了しますか？",
                parent=self.root,
            ):
                self.controller.state.status_message = (
                    INPUT_STOPPED_ON_CLOSE_CANCEL
                )
                self.controller.notify_change()
                return
        self._closed = True
        if self._resize_sync_after_id is not None:
            try:
                self.root.after_cancel(self._resize_sync_after_id)
            except tk.TclError as exc:
                debug_log(
                    "gui.app.resize_cancel_failed",
                    error=repr(exc),
                )
            self._resize_sync_after_id = None
        self.controller.shutdown(skip_save=True)
        self._dispatcher.close()
        self.root.destroy()


def run_app() -> None:
    """GUI を起動する。"""
    root = tk.Tk()
    AutoInputApp(root)
    root.mainloop()
