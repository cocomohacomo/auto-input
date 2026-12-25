"""Auto-Input メイン GUI。"""

from __future__ import annotations

import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk

from src.app_controller import AppController
from src.gui.app_dialogs import AppDialogsMixin
from src.gui.app_icon import apply_app_icon, set_app_user_model_id
from src.gui.app_menu import AppMenuMixin
from src.gui.data_panel import DataPanel
from src.gui.flow_actions import FlowActionsMixin
from src.gui.flow_control_panel import FlowControlPanel
from src.gui.flow_grid_view import FlowGridViewMixin
from src.gui.grid_editor import DataGridEditor
from src.gui.image_template_manager import ImageTemplateManager
from src.gui.main_thread import MainThreadDispatcher
from src.gui.tree_column_fit import ColumnSpec
from src.gui.busy_overlay import BusyOverlay
from src.gui.status_bar import StatusBar
from src.gui.tree_highlight import (
    configure_placeholder_tag,
    configure_invalid_tag,
    configure_processing_tag,
    enable_treeview_item_tags,
    processing_row_index,
    scroll_highlight_into_view,
)
from src.gui.widgets import TreeCellTooltip
from src.infra.debug_log import debug_log
from src.paths import APP_VERSION


class AutoInputApp(FlowGridViewMixin, FlowActionsMixin, AppDialogsMixin, AppMenuMixin):
    """Tkinter GUI。"""

    _GRID_COL_RATIOS: tuple[ColumnSpec, ...] = (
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
        self._icon_images = apply_app_icon(self.root)
        # ツールバー・データパネルの操作が窓の外へはみ出さない大きさ。
        self.root.minsize(*self.MIN_WINDOW_SIZE)
        self.controller = AppController(on_change=self._refresh_ui)
        from src.infra.app_log import write

        write("info", "app.start")
        # exe では標準エラーが無いので、画面操作中の例外が黙って消える（ボタンを押しても何も起きない）。
        # ログに残し、ステータスバーにも出す。
        self.root.report_callback_exception = self._report_callback_exception
        self._image_manager: ImageTemplateManager | None = None
        self._grid_columns_applied = False
        self._grid_rows_shown: list[tuple[tuple, tuple[str, ...]]] = []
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
        self._build_menu()
        self.tree.bind("<Delete>", self._on_grid_delete_key, add="+")
        self.root.bind("<Control-n>", lambda _e: self._shortcut(self._add_flow))
        self.root.bind("<Control-N>", lambda _e: self._shortcut(self._add_flow))
        self._busy_overlay = BusyOverlay(self.root)
        self.controller.set_main_thread_runner(self._call_on_main)
        self.controller.set_confirm_dialog(self._ask_run_confirm)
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

    def _report_callback_exception(self, exc_type, exc, tb) -> None:  # noqa: ANN001 - Tk の決まった引数
        """ボタンなどの処理で起きた想定外のエラーを、ログとステータスバーへ出す。"""
        from src.infra.app_log import write_exception
        from src.infra.log_privacy import safe_exception_fields

        write_exception("error", "gui.callback_exception", exc, with_traceback=True)
        debug_log("gui.callback_exception", **safe_exception_fields(exc, tb))
        try:
            self.controller.state.status_message = (
                f"操作中にエラーが起きました（{exc_type.__name__}）。ログに記録しました。"
            )
            self.controller.notify_change()
        except Exception as report_exc:  # noqa: BLE001 - 報告の失敗で二重に落とさない
            write_exception("warning", "gui.callback_exception_report_failed", report_exc)

    def _ui_alive(self) -> bool:
        """ウィンドウが破棄されたあとの更新を止める。画面スレッドからだけ呼ぶ。"""
        if self._closed:
            return False
        try:
            return bool(self.root.winfo_exists())
        except tk.TclError as exc:
            debug_log("gui.app.ui_alive_failed", error=repr(exc))
            return False

    def _call_on_main(
        self,
        fn: object,
        *,
        key: object | None = None,
        important: bool = False,
    ) -> None:
        """ワーカーから画面スレッドへ処理を渡す。破棄後は渡さない。

        どのスレッドから呼ばれても Tk には触れず、キューに入れるだけにする。
        受理結果を返し、重要通知が有限予約枠を使い切った場合は診断ログへ残す。
        """
        if self._closed:
            return
        is_important = important or bool(getattr(fn, "_dispatcher_important", False))
        accepted = self._dispatcher.post(
            fn,  # type: ignore[arg-type]
            key=key if key is not None else getattr(fn, "_dispatcher_key", None),
            important=is_important,
        )
        if not accepted and is_important and not self._dispatcher.closed:
            debug_log(
                "gui.dispatcher.important_rejected",
                pending=self._dispatcher.pending_count,
                rejected=self._dispatcher.rejected_important_count,
            )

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

    def _load_data_from_panel(self, path: str) -> str | None:
        """「ファイル選択」から: 裏で読み、失敗したら読み終えたときに知らせる。"""

        def finished(error: str | None) -> None:
            if error and self._ui_alive():
                messagebox.showerror("エラー", error, parent=self.root)

        self.controller.load_data_async(path, finished)
        return None

    def _grid_edit_blocked(self) -> bool:
        state = self.controller.state
        return state.is_inputting or bool(state.busy_message)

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
        main = ttk.Frame(self.root, padding=(8, 6, 8, 4))
        main.pack(fill=tk.BOTH, expand=True)
        main.rowconfigure(1, weight=1)
        main.columnconfigure(0, weight=1)

        # 作る → 実行 → 環境 の順のツールバー。左右のペインにまたがる 1 本（app_menu.py）。
        self.toolbar = self._build_toolbar(main)
        self.toolbar.grid(row=0, column=0, sticky=tk.EW, pady=(0, 6))

        self.paned = ttk.Panedwindow(main, orient=tk.HORIZONTAL)
        self.paned.grid(row=1, column=0, sticky=tk.NSEW)
        self.paned.bind("<ButtonRelease-1>", self._on_sash_release, add="+")

        self._build_flow_pane()
        self._build_data_pane()
        self._apply_tree_style()

    def _build_flow_pane(self) -> None:
        """左のペイン: フローの表・条件分岐・ステータスバー。"""
        left_wrap = ttk.Frame(self.paned, padding=(0, 0, 4, 0))
        left_wrap.columnconfigure(0, weight=1)
        left_wrap.rowconfigure(1, weight=1)
        self.paned.add(left_wrap, weight=3)
        self._build_flow_grid(left_wrap)

        # 選択中のフローのフロー制御（ダイアログではなく、表の下でその場で編集する）。
        self.flow_panel = FlowControlPanel(left_wrap, on_change=self.controller.set_flow_control)
        self.flow_panel.grid(row=2, column=0, sticky=tk.EW, pady=(4, 0))
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_flow_panel(), add="+")

        self.status_bar = StatusBar(left_wrap, on_action=self._on_status_action)
        self.status_bar.grid(row=3, column=0, sticky=tk.EW, pady=(4, 0))
        self._grid_font = tkfont.nametofont("TkDefaultFont")

    def _build_flow_grid(self, parent: ttk.Frame) -> None:
        """フローの表（Treeview）と縦横のスクロールバー。"""
        grid_frame = ttk.LabelFrame(parent, text="フロー", padding=4)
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
        self.tree.heading("flow", text="条件分岐")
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

    def _build_data_pane(self) -> None:
        """右のペイン: データファイルとカレント行（DataPanel）。"""
        right_wrap = ttk.Frame(self.paned, padding=(4, 0, 0, 0))
        right_wrap.columnconfigure(0, weight=1)
        right_wrap.rowconfigure(0, weight=1)
        self.paned.add(right_wrap, weight=2)
        self.data_panel = DataPanel(
            right_wrap,
            data_folder=self.controller.state.data_folder,
            on_load=self._load_data_from_panel,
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
            data_loaded=lambda: self.controller.state.excel is not None,
        )
        self.data_panel.grid(row=0, column=0, sticky=tk.NSEW)

    def _apply_tree_style(self) -> None:
        """表の選択色と、行の印（実行中・誤り・例）の色。"""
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

    def _refresh_ui(self) -> None:
        if not self._on_ui_thread():
            # コントローラの通知がワーカーから来た場合も、Tk は画面スレッドでだけ触る。
            self._call_on_main(self._refresh_ui, key="refresh")
            return
        if self._refresh_pending or not self._ui_alive():
            return
        self._refresh_pending = True
        try:
            self.root.after(0, self._run_refresh_ui)
        except tk.TclError as exc:
            debug_log("gui.app.refresh_schedule_failed", error=repr(exc))
            self._refresh_pending = False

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

        grid_rebuilt = False
        highlight = processing_row_index(
            is_inputting=st.is_inputting,
            processing_flow_order=st.processing_flow_order,
        )
        if not self.grid_editor.is_editing:
            grid_rebuilt = self._apply_grid_rows(highlight)
        self._sync_flow_panel()
        self._sync_toolbar()
        self._sync_menu()

        self._busy_overlay.sync(st.busy_message)
        busy = st.is_inputting or bool(st.busy_message)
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
        if self.controller.state.is_recording:
            try:
                self.controller.stop_recording()
            except Exception as exc:  # noqa: BLE001 - hook が残る状態で終了しない
                from src.infra.app_log import write_exception

                write_exception("error", "app.recording_stop_on_close_failed", exc)
                messagebox.showwarning(
                    "記録を停止できません",
                    "入力記録フックの終了を確認できませんでした。"
                    "記録を停止してから、もう一度終了してください。",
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


def run_app() -> int:
    """GUI を起動する。終了コードを返す（起動に失敗したら 1）。

    - 想定外のエラーはログへ残し、ログの場所を表示する（src/infra/crash_report.py）
    - 2 つ目の起動は画面を開かず、先に開いている画面を前面に出す（src/infra/single_instance.py）
    - 旧版が exe の隣に置いた config.json をデータフォルダへ写す（src/paths.py）
    """
    from src.infra import app_log, crash_report
    from src.infra.single_instance import SingleInstance, bring_existing_to_front
    from src.paths import migrate_legacy_data

    crash_report.install()
    instance = SingleInstance()
    if not instance.acquire():
        if instance.acquire_failed:
            app_log.write("error", "app.single_instance_unavailable")
            crash_report.show_error_box(
                "二重起動防止機能を初期化できなかったため、安全のため起動を中止しました。"
                "Windows を再起動しても解決しない場合は、管理者またはサポートへお問い合わせください。"
            )
            return 1
        app_log.write("info", "app.already_running")
        if not bring_existing_to_front():
            crash_report.show_error_box("Auto-Input はすでに起動しています。")
        return 0
    copied = migrate_legacy_data()
    if copied:
        app_log.write("info", "app.data_migrated", files=",".join(copied))

    def _start() -> None:
        set_app_user_model_id()
        root = tk.Tk()
        AutoInputApp(root)
        root.mainloop()

    try:
        return crash_report.run_guarded(_start)
    finally:
        instance.release()
