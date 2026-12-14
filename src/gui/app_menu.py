"""AutoInputApp の一部: ツールバー・メニューバー・フロー表の右クリックメニュー。

画面の上の並びは「作る → 実行する → 環境」の作業順にそろえる。

- ツールバー（左右のペインにまたがる 1 本）: よく使う操作だけ。
    作る:   ● 記録 / 挿入 / 削除 / ↑ / ↓ / 画像登録
    実行:   連続 / ステップ / 試す（次の開始の段取り）/ ⏸ 一時停止 / ■ 停止
    環境:   設定 / 最前面
- メニューバー: すべての操作の目録（Windows の標準の並び）。ツールバーの項目も同じ名前で入れる。
    ファイル / 編集 / 実行 / ツール / ヘルプ
"""

from __future__ import annotations

import functools
import os
import tkinter as tk
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING, Any

from src.gui.app_host import AppHost
from src.infra import fs_safe
from src.gui.widgets import Tooltip
from src.paths import APP_VERSION, app_dir

if TYPE_CHECKING:
    from src.gui.nav_palette import FlowFrame

MAX_RECENT_LABEL = 60
# 配布物の利用ガイド（tools/build_user_guide.py が exe の隣に作る）
USER_GUIDE_FILE = "README.html"
COLOR_RECORDING = "#b00020"


def _short_path(path: str) -> str:
    """メニューに出すパス（長ければ先頭を省く）。"""
    return path if len(path) <= MAX_RECENT_LABEL else "…" + path[-(MAX_RECENT_LABEL - 1) :]


class _MenuEntries:
    """メニュー項目を名前で引けるようにする（並べ替えても番号を直さなくてよい）。"""

    def __init__(self, menu: tk.Menu) -> None:
        self.menu = menu
        self.index: dict[str, int] = {}

    def command(self, key: str, **options: Any) -> None:
        self.menu.add_command(**options)
        self.index[key] = self._last_index()

    def check(self, key: str, **options: Any) -> None:
        self.menu.add_checkbutton(**options)
        self.index[key] = self._last_index()

    def cascade(self, key: str, **options: Any) -> None:
        self.menu.add_cascade(**options)
        self.index[key] = self._last_index()

    def _last_index(self) -> int:
        index = self.menu.index(tk.END)
        return 0 if index is None else int(index)

    def separator(self) -> None:
        self.menu.add_separator()

    def set(self, key: str, *, enabled: bool, label: str | None = None) -> None:
        options: dict[str, Any] = {"state": tk.NORMAL if enabled else tk.DISABLED}
        if label is not None:
            options["label"] = label
        self.menu.entryconfigure(self.index[key], **options)


class AppMenuMixin(AppHost):
    """ツールバーとメニュー。"""

    # --- ツールバー ---

    def _build_toolbar(self, parent: tk.Misc) -> FlowFrame:
        """画面の一番上のツールバー。作業の段階ごとに区切って並べる。

        まとまり（作る / 実行 / 環境）単位で、窓が狭いときは次の段へ折り返す（はみ出さない）。
        """
        from src.gui.nav_palette import FlowFrame

        bar = FlowFrame(parent, gap=10)
        state = self.controller.state
        self.batch_var = tk.BooleanVar(self.root, value=state.batch_mode)
        self.step_var = tk.BooleanVar(self.root, value=state.step_mode)
        self.dry_run_var = tk.BooleanVar(self.root, value=state.dry_run)
        self.topmost_var = tk.BooleanVar(self.root, value=state.always_on_top)
        style = ttk.Style(self.root)
        style.configure("Recording.TButton", foreground=COLOR_RECORDING)
        style.configure("Group.TLabel", foreground="#5f6b7a")

        def group(title: str) -> ttk.Frame:
            frame = ttk.Frame(bar)
            ttk.Label(frame, text=title, style="Group.TLabel").pack(side=tk.LEFT, padx=(0, 4))
            return frame

        def button(frame, text, command, tip, *, width=None) -> ttk.Button:
            widget = ttk.Button(frame, text=text, command=command, width=width, takefocus=False)
            widget.pack(side=tk.LEFT, padx=(0, 2))
            Tooltip(widget, tip)
            return widget

        def toggle(frame, text, variable, command, tip) -> ttk.Checkbutton:
            widget = ttk.Checkbutton(frame, text=text, variable=variable, command=command, takefocus=False)
            widget.pack(side=tk.LEFT, padx=(0, 4))
            Tooltip(widget, tip)
            return widget

        make = group("作る")
        self.record_btn = button(make, "● 記録", self._toggle_recording, "キーボード・マウスの操作を記録してフローにする（もう一度押すと終了）")
        self.add_flow_btn = button(make, "挿入", self._add_flow, "選択中のフローの下に空のフローを挿入（Ctrl+N）", width=5)
        self.remove_flow_btn = button(make, "削除", self._remove_flow, "選択中のフローを削除（Delete）", width=5)
        self.move_up_btn = button(make, "↑", self._move_flow_up, "フローを上へ（Alt+↑）", width=3)
        self.move_down_btn = button(make, "↓", self._move_flow_down, "フローを下へ（Alt+↓）", width=3)
        self.image_template_btn = button(make, "画像登録", self._open_image_templates, "[Image:…] で使う画像を登録・管理")
        run = group("実行")
        self.batch_check = toggle(
            run, "連続", self.batch_var,
            lambda: self.controller.set_run_options(batch_mode=self.batch_var.get(), batch_end_row=None),
            "1 行終わるたびに次の行を自動で始め、最後の行まで続ける",
        )
        self.step_check = toggle(
            run, "ステップ", self.step_var,
            lambda: self.controller.set_run_options(step_mode=self.step_var.get()),
            "1 フローごとに一時停止する（一時停止キーで次へ）",
        )
        self.dry_run_check = toggle(
            run, "試す", self.dry_run_var,
            lambda: self.controller.set_run_options(dry_run=self.dry_run_var.get()),
            "送らずに試す: 入力・クリックをせず、送る内容を最後に一覧で出す",
        )
        self.pause_btn = button(run, "一時停止", self.controller._on_pause_hotkey, "一時停止 / 再開（一時停止キーでも）")
        self.stop_btn = button(run, "停止", self.controller._on_stop_hotkey, "停止（停止キーでも）", width=5)
        env = group("環境")
        self.settings_btn = button(env, "設定", self._open_settings, "開始・停止キー、待機時間、安全、シナリオ名など")
        self.topmost_btn = ttk.Checkbutton(
            env, text="最前面", variable=self.topmost_var, command=self._toggle_always_on_top, takefocus=False
        )
        self.topmost_btn.pack(side=tk.LEFT)
        Tooltip(self.topmost_btn, "この画面をほかのウィンドウより手前に固定")
        self.root.attributes("-topmost", state.always_on_top)
        return bar

    def _toggle_recording(self) -> None:
        if self.controller.state.is_recording:
            self._menu_stop_recording()
        else:
            self._menu_start_recording()

    def _sync_toolbar(self) -> None:
        """実行中・記録中で使えるボタンを切り替え、チェックを状態に合わせる。"""
        state = self.controller.state
        busy = state.is_inputting
        recording = state.is_recording
        editing = not busy and not recording
        focus = self.grid_editor.focus_row_index
        count = len(state.commands)
        from src.controller.app_state import MIN_FLOWS

        def enable(widget: ttk.Button | ttk.Checkbutton, on: bool) -> None:
            widget.configure(state=tk.NORMAL if on else tk.DISABLED)

        enable(self.record_btn, not busy)
        record_text = "■ 記録終了" if recording else "● 記録"
        if self.record_btn.cget("text") != record_text:
            self.record_btn.configure(
                text=record_text,
                style="Recording.TButton" if recording else "TButton",
            )
            # 文字が変わると幅が変わるので並べ直す（重ならないように）。
            self.toolbar.update_idletasks()
            self.toolbar.relayout()
        enable(self.add_flow_btn, editing)
        enable(self.remove_flow_btn, editing and count > MIN_FLOWS)
        enable(self.move_up_btn, editing and focus > 0)
        enable(self.move_down_btn, editing and 0 < count and focus < count - 1)
        enable(self.image_template_btn, editing)
        for widget in (self.batch_check, self.step_check, self.dry_run_check):
            enable(widget, editing)
        enable(self.pause_btn, busy)
        enable(self.stop_btn, busy or recording)
        enable(self.settings_btn, editing)
        enable(self.topmost_btn, not busy)
        self.batch_var.set(state.batch_mode)
        self.step_var.set(state.step_mode)
        self.dry_run_var.set(state.dry_run)
        if self.topmost_var.get() != state.always_on_top:
            self.topmost_var.set(state.always_on_top)
            self.root.attributes("-topmost", state.always_on_top)

    # --- メニューバー ---

    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)
        self.root.configure(menu=menubar)
        self._menubar = menubar
        hotkey = self.controller.state

        file_menu = _MenuEntries(tk.Menu(menubar, tearoff=False, postcommand=self._fill_recent_menu))
        file_menu.command("open", label="シナリオを開く…", accelerator="Ctrl+O", command=self._menu_open_scenario)
        file_menu.command("save", label="シナリオを名前を付けて保存…", accelerator="Ctrl+Shift+S", command=self._menu_save_scenario)
        self._recent_menu = tk.Menu(file_menu.menu, tearoff=False)
        file_menu.cascade("recent", label="最近使ったシナリオ", menu=self._recent_menu)
        file_menu.separator()
        file_menu.command("exit", label="終了", command=self._on_close)
        menubar.add_cascade(label="ファイル", menu=file_menu.menu)

        edit = _MenuEntries(tk.Menu(menubar, tearoff=False))
        edit.command("record", label="操作を記録する", command=self._toggle_recording)
        edit.separator()
        edit.command("insert", label="フローを挿入", accelerator="Ctrl+N", command=self._add_flow)
        edit.command("delete", label="フローを削除", accelerator="Delete", command=self._remove_flow)
        edit.command("up", label="フローを上へ", accelerator="Alt+↑", command=self._move_flow_up)
        edit.command("down", label="フローを下へ", accelerator="Alt+↓", command=self._move_flow_down)
        edit.separator()
        edit.command("images", label="画像登録…", command=self._open_image_templates)
        menubar.add_cascade(label="編集", menu=edit.menu)

        run = _MenuEntries(tk.Menu(menubar, tearoff=False))
        run.command("how", label=f"開始: 入力先を前面にして {hotkey.trigger_command}", state=tk.DISABLED)
        run.separator()
        run.check(
            "batch",
            label="連続実行（最後の行まで続ける）",
            variable=self.batch_var,
            command=lambda: self.controller.set_run_options(batch_mode=self.batch_var.get(), batch_end_row=None),
        )
        run.check(
            "step",
            label="ステップ実行（1 フローごとに一時停止）",
            variable=self.step_var,
            command=lambda: self.controller.set_run_options(step_mode=self.step_var.get()),
        )
        run.check(
            "dry",
            label="送らずに試す（入力・クリックをしない）",
            variable=self.dry_run_var,
            command=lambda: self.controller.set_run_options(dry_run=self.dry_run_var.get()),
        )
        run.separator()
        run.command("from_flow", label="選んだフローから実行（次の開始だけ）", command=self._menu_run_from_flow)
        run.command("failed", label="失敗した行へ移動", command=self._menu_go_failed_row)
        run.separator()
        run.command("pause", label="一時停止 / 再開", command=self.controller._on_pause_hotkey)
        run.command("stop", label="停止", command=self.controller._on_stop_hotkey)
        menubar.add_cascade(label="実行", menu=run.menu)

        tools = _MenuEntries(tk.Menu(menubar, tearoff=False))
        tools.command("settings", label="設定…", command=self._open_settings)
        tools.check("topmost", label="最前面に固定", variable=self.topmost_var, command=self._toggle_always_on_top)
        menubar.add_cascade(label="ツール", menu=tools.menu)

        help_menu = _MenuEntries(tk.Menu(menubar, tearoff=False))
        # 配布物の利用ガイドは README.html 1 つ（readme.txt・user_guide_commands.txt は原稿で配布しない）
        help_menu.command("guide", label="利用ガイド", command=lambda: self._open_document(USER_GUIDE_FILE))
        help_menu.command(
            "licenses", label="第三者ライセンス", command=lambda: self._open_document("THIRD_PARTY_NOTICES.txt")
        )
        help_menu.separator()
        help_menu.command("about", label="バージョン情報", command=self._show_about)
        menubar.add_cascade(label="ヘルプ", menu=help_menu.menu)

        self._menus = {"file": file_menu, "edit": edit, "run": run, "tools": tools, "help": help_menu}

        self.root.bind("<Control-o>", lambda _e: self._shortcut(self._menu_open_scenario))
        self.root.bind("<Control-O>", lambda _e: self._shortcut(self._menu_open_scenario))
        self.root.bind("<Control-S>", lambda _e: self._shortcut(self._menu_save_scenario))

        self._grid_menu = tk.Menu(self.root, tearoff=False)
        self._grid_menu.add_command(label="このフローから実行（次の開始だけ）", command=self._menu_run_from_flow)
        self._grid_menu.add_separator()
        self._grid_menu.add_command(label="下にフローを挿入", command=self._add_flow)
        self._grid_menu.add_command(label="フローを削除", command=self._remove_flow)
        self.tree.bind("<Button-3>", self._on_grid_right_click, add="+")

    def _sync_menu(self) -> None:
        """実行中・記録中で使える項目を切り替える（チェックはツールバーと同じ変数）。"""
        state = self.controller.state
        busy = state.is_inputting
        recording = state.is_recording
        editing = not busy and not recording
        menus = self._menus
        for key in ("open", "save", "recent"):
            menus["file"].set(key, enabled=editing)
        menus["edit"].set(
            "record",
            enabled=not busy,
            label="記録を終える" if recording else "操作を記録する",
        )
        for key in ("insert", "delete", "up", "down", "images"):
            menus["edit"].set(key, enabled=editing)
        menus["run"].set("how", enabled=False, label=f"開始: 入力先を前面にして {state.trigger_command}")
        for key in ("batch", "step", "dry", "from_flow", "failed"):
            menus["run"].set(key, enabled=editing)
        menus["run"].set("pause", enabled=busy, label=self._key_label("一時停止 / 再開", state.pause_hotkey))
        menus["run"].set("stop", enabled=busy or recording, label=self._key_label("停止", state.stop_hotkey))
        menus["tools"].set("settings", enabled=editing)
        menus["tools"].set("topmost", enabled=not busy)

    @staticmethod
    def _key_label(text: str, hotkey: str) -> str:
        return f"{text}（{hotkey}）" if hotkey else text

    def _open_document(self, name: str) -> None:
        path = app_dir() / name
        if not fs_safe.is_file(path):
            messagebox.showinfo("ヘルプ", f"{name} が見つかりません（{path.parent}）。", parent=self.root)
            return
        try:
            os.startfile(path)
        except (OSError, AttributeError) as exc:
            messagebox.showinfo("ヘルプ", f"{path} を開けません（{exc}）。", parent=self.root)

    def _show_about(self) -> None:
        messagebox.showinfo(
            "バージョン情報",
            f"Auto-Input v{APP_VERSION}\n\n第三者ソフトウェアのライセンスは、ヘルプ →「第三者ライセンス」で確認できます。",
            parent=self.root,
        )

    def _fill_recent_menu(self) -> None:
        menu = self._recent_menu
        menu.delete(0, tk.END)
        paths = list(self.controller.state.recent_scenarios)
        if not paths:
            menu.add_command(label="（まだありません）", state=tk.DISABLED)
            return
        for path in paths:
            menu.add_command(
                label=_short_path(path),
                command=functools.partial(self._open_scenario_path, path, self.root),
            )

    def _menu_open_scenario(self) -> None:
        if not self.controller.state.is_inputting:
            self._import_scenario(self.root)

    def _menu_save_scenario(self) -> None:
        if not self.controller.state.is_inputting:
            self._export_scenario(self.root, self.controller.state.scenario_name)

    def _menu_run_from_flow(self) -> None:
        self.grid_editor._ensure_focus()
        self.controller.run_from_flow(self.grid_editor.focus_row_index)

    def _menu_go_failed_row(self) -> None:
        if not self.controller.go_to_first_failed_row():
            messagebox.showinfo("失敗した行", "失敗した行はありません。", parent=self.root)

    def _menu_start_recording(self) -> None:
        error = self.controller.start_recording()
        if error:
            messagebox.showwarning("記録", error, parent=self.root)

    def _menu_stop_recording(self) -> None:
        row = self.controller.stop_recording()
        if row is not None:
            self.grid_editor.focus_row_index = row
            self.grid_editor._ensure_focus()

    def _on_grid_right_click(self, event: tk.Event) -> str | None:
        if self.controller.state.is_inputting:
            return None
        item = self.tree.identify_row(event.y)
        if not item:
            return None
        self.grid_editor.focus_row_index = self.tree.index(item)
        self.grid_editor._ensure_focus()
        try:
            self._grid_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._grid_menu.grab_release()
        return "break"


def scenario_exists(path: str) -> bool:
    return fs_safe.is_file(path)
