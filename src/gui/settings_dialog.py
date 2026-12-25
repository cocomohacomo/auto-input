"""設定ダイアログ（実行・タイミング・データ・シナリオ）。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from tkinter import messagebox, ttk

from src.domain.empty_data_policy import (
    DEFAULT_ON_EMPTY_DATA,
    ON_EMPTY_ERROR,
    ON_EMPTY_SKIP,
    ON_EMPTY_WARN,
    normalize_on_empty_data,
)
from src.domain.flow_control import DEFAULT_MAX_SKIP_COUNT
from src.domain.trigger_parse import DEFAULT_PAUSE_HOTKEY, DEFAULT_STOP_HOTKEY, DEFAULT_HOTKEY, hotkey_error
from src.gui.window_utils import center_toplevel
from src.infra.debug_log import debug_log
from src.infra.app_log import (
    DEFAULT_LOG_LEVEL,
    LOG_LEVEL_LABELS,
    LOG_LEVELS,
    normalize_log_level,
)
from src.infra.hardware_keyboard import DEFAULT_STEP_DELAY_MS
from src.infra.setting_store import scenario_name_error

_EMPTY_DATA_LABELS = {
    ON_EMPTY_SKIP: "空ならスキップ",
    ON_EMPTY_WARN: "空なら警告してスキップ",
    ON_EMPTY_ERROR: "空ならエラーで停止",
}
_EMPTY_DATA_VALUES = {
    label: key for key, label in _EMPTY_DATA_LABELS.items()
}
_HINT_FG = "#666666"
_LABEL_WIDTH = 18
_DIALOG_WIDTH = 600
# タブの中の説明文の折り返し幅（右端で切れないように）。
_HINT_WRAP = 500
TAB_RUN = "実行"
TAB_DATA = "データ"
TAB_SAFETY = "安全"
TAB_SCENARIO = "シナリオ・ログ"
_TAB_NAMES = (TAB_RUN, TAB_DATA, TAB_SAFETY, TAB_SCENARIO)
# 警告の見出し → その項目があるタブ
_WARNING_TABS = {
    "開始ホットキー": TAB_RUN,
    "タイミング": TAB_RUN,
    "データとフロー": TAB_DATA,
    "シナリオ": TAB_SCENARIO,
}


@dataclass(frozen=True)
class SettingsForm:
    """設定ウィンドウに表示する値。"""

    trigger_command: str
    command_interval_ms: int
    max_skip_count: int | None
    clear_clipboard_per_flow: bool
    image_match_full_desktop: bool
    scenario_name: str
    log_level: str = DEFAULT_LOG_LEVEL
    on_empty_data: str = DEFAULT_ON_EMPTY_DATA
    stop_on_user_input: bool = False
    notify_on_finish: bool = False
    hardware_key_step_delay_ms: int = DEFAULT_STEP_DELAY_MS
    flow_interval_ms: int = 0
    stop_hotkey: str = DEFAULT_STOP_HOTKEY
    pause_hotkey: str = DEFAULT_PAUSE_HOTKEY
    ime_off_on_start: bool = False
    restore_clipboard: bool = False
    error_screenshot: bool = True
    output_folder: str = ""


class SettingsDialog(tk.Toplevel):
    """実行・タイミング・データ・シナリオを編集する。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        form: SettingsForm,
        on_apply: Callable[..., str | None],
        on_import: Callable[[tk.Misc, Callable[[SettingsForm], None]], None],
        on_export: Callable[[tk.Misc, str], None],
    ) -> None:
        super().__init__(parent)
        self.title("設定")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()
        self._on_apply = on_apply
        self._on_import = on_import
        self._on_export = on_export

        root = ttk.Frame(self, padding=(16, 14))
        root.pack(fill=tk.BOTH, expand=True)

        # 項目が多いので、目的ごとのタブに分ける（縦に長い 2 列並びをやめる）。
        self._notebook = ttk.Notebook(root)
        self._notebook.pack(fill=tk.BOTH, expand=True)
        self._tabs: dict[str, ttk.Frame] = {}
        for name in _TAB_NAMES:
            tab = ttk.Frame(self._notebook, padding=(10, 10, 10, 0))
            self._notebook.add(tab, text=name)
            self._tabs[name] = tab
        self._build_execution_section(self._tabs[TAB_RUN], form)
        self._build_stop_section(self._tabs[TAB_RUN], form)
        self._build_timing_section(self._tabs[TAB_RUN], form)
        self._build_data_section(self._tabs[TAB_DATA], form)
        self._build_safety_section(self._tabs[TAB_SAFETY], form)
        self._build_assist_section(self._tabs[TAB_SAFETY], form)
        self._build_scenario_section(self._tabs[TAB_SCENARIO], form)
        self._build_output_section(self._tabs[TAB_SCENARIO], form)
        self._build_log_section(self._tabs[TAB_SCENARIO], form)
        self._build_footer(root)

        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<Return>", self._on_return)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.update_idletasks()
        center_toplevel(
            self,
            width=_DIALOG_WIDTH,
            height=self.winfo_reqheight(),
        )
        self.after_idle(self._focus_primary)

    def _warn(self, title: str, message: str, **_kwargs: object) -> None:
        """入力の誤りを知らせる。その項目があるタブを先に開く。"""
        tab = _WARNING_TABS.get(title)
        if tab is not None:
            self._notebook.select(self._tabs[tab])
        messagebox.showwarning(title, message, parent=self)

    def _section(
        self,
        parent: ttk.Frame,
        title: str,
        *,
        pady: tuple[int, int] = (0, 10),
    ) -> ttk.LabelFrame:
        """見出し付きセクションを追加する。"""
        box = ttk.LabelFrame(parent, text=title, padding=(10, 8))
        box.pack(fill=tk.X, pady=pady)
        box.columnconfigure(1, weight=1)
        return box

    def _hint(self, parent: tk.Misc, text: str, *, row: int) -> None:
        """欄の下に薄い説明を置く。"""
        ttk.Label(parent, text=text, foreground=_HINT_FG, wraplength=_HINT_WRAP).grid(
            row=row,
            column=0,
            columnspan=2,
            sticky=tk.W,
            padx=(4, 0),
            pady=(2, 0),
        )

    def _label(self, parent: tk.Misc, text: str, *, row: int) -> None:
        """左ラベル列。"""
        ttk.Label(parent, text=text, width=_LABEL_WIDTH, anchor=tk.W).grid(
            row=row,
            column=0,
            sticky=tk.NW,
            pady=(4, 0),
        )

    def _build_execution_section(
        self,
        parent: ttk.Frame,
        form: SettingsForm,
    ) -> None:
        """いちばん使う起動キー。"""
        box = self._section(parent, "実行開始", pady=(0, 10))
        self._label(box, "開始ホットキー", row=0)
        self.trigger_var = tk.StringVar(
            value=form.trigger_command or DEFAULT_HOTKEY,
        )
        self._trigger_entry = ttk.Entry(
            box,
            textvariable=self.trigger_var,
            width=20,
        )
        self._trigger_entry.grid(
            row=0,
            column=1,
            sticky=tk.W,
            padx=(8, 0),
            pady=(4, 0),
        )
        self._hint(
            box,
            "例: Ctrl+Shift+I　※他アプリと重複すると登録できません",
            row=1,
        )

    def _build_timing_section(
        self,
        parent: ttk.Frame,
        form: SettingsForm,
    ) -> None:
        """間隔系を並べて比較しやすくする。"""
        box = self._section(parent, "タイミング")
        self._label(box, "コマンド間隔 (ms)", row=0)
        self.interval_var = tk.StringVar(value=str(form.command_interval_ms))
        ttk.Entry(box, textvariable=self.interval_var, width=10).grid(
            row=0,
            column=1,
            sticky=tk.W,
            padx=(8, 0),
            pady=(4, 0),
        )
        self._hint(
            box,
            "フロー内のコマンドとコマンドの間の待ち。[N] で個別に変更可（既定 100）",
            row=1,
        )

        self._label(box, "フロー間隔 (ms)", row=2)
        self.flow_interval_var = tk.StringVar(value=str(form.flow_interval_ms))
        ttk.Entry(box, textvariable=self.flow_interval_var, width=10).grid(
            row=2,
            column=1,
            sticky=tk.W,
            padx=(8, 0),
            pady=(8, 0),
        )
        self._hint(
            box,
            "フローが終わってから次のフローを始めるまでの待ち（既定 0）",
            row=3,
        )

        self._label(box, "キー打鍵間隔 (ms)", row=4)
        self.key_delay_var = tk.StringVar(
            value=str(form.hardware_key_step_delay_ms),
        )
        ttk.Entry(box, textvariable=self.key_delay_var, width=10).grid(
            row=4,
            column=1,
            sticky=tk.W,
            padx=(8, 0),
            pady=(8, 0),
        )
        self._hint(
            box,
            "1キーごとの送信間隔。遅いPCや取りこぼし時は増やします（既定 50）",
            row=5,
        )

    def _build_data_section(
        self,
        parent: ttk.Frame,
        form: SettingsForm,
    ) -> None:
        """表データとフロー制御まわり。"""
        box = self._section(parent, "データとフロー", pady=(0, 0))
        self._build_empty_data_row(box, form)
        self._build_skip_limit_row(box, form)

        self.clear_clipboard_var = tk.BooleanVar(
            value=form.clear_clipboard_per_flow,
        )
        ttk.Checkbutton(
            box,
            text="各フローの終わりでクリップボードを空にする",
            variable=self.clear_clipboard_var,
        ).grid(
            row=4,
            column=0,
            columnspan=2,
            sticky=tk.W,
            pady=(10, 0),
        )

    def _build_empty_data_row(self, box: tk.Misc, form: SettingsForm) -> None:
        """「空データのとき」（0〜1 段目）。"""
        self._label(box, "空データのとき", row=0)
        empty_mode = normalize_on_empty_data(form.on_empty_data)
        self.on_empty_data_var = tk.StringVar(
            value=_EMPTY_DATA_LABELS[empty_mode],
        )
        ttk.Combobox(
            box,
            textvariable=self.on_empty_data_var,
            values=list(_EMPTY_DATA_LABELS.values()),
            state="readonly",
            width=22,
        ).grid(
            row=0,
            column=1,
            sticky=tk.W,
            padx=(8, 0),
            pady=(4, 0),
        )
        self._hint(
            box,
            "[Table] / [Data] が空欄のときの扱い",
            row=1,
        )

    def _build_skip_limit_row(self, box: tk.Misc, form: SettingsForm) -> None:
        """「スキップ上限」と「上限なし」（2〜3 段目）。"""
        unlimited = form.max_skip_count is None
        shown_limit = (
            DEFAULT_MAX_SKIP_COUNT if unlimited else form.max_skip_count
        )
        self._label(box, "スキップ上限", row=2)
        skip_box = ttk.Frame(box)
        skip_box.grid(
            row=2,
            column=1,
            sticky=tk.W,
            padx=(8, 0),
            pady=(8, 0),
        )
        self.skip_limit_var = tk.StringVar(value=str(shown_limit))
        self.skip_unlimited_var = tk.BooleanVar(value=unlimited)
        self.skip_entry = ttk.Entry(
            skip_box,
            textvariable=self.skip_limit_var,
            width=8,
        )
        self.skip_entry.pack(side=tk.LEFT)
        ttk.Label(skip_box, text="回").pack(side=tk.LEFT, padx=(4, 0))
        ttk.Checkbutton(
            skip_box,
            text="上限なし",
            variable=self.skip_unlimited_var,
            command=self._sync_skip_limit_entry,
        ).pack(side=tk.LEFT, padx=(10, 0))
        self._hint(
            box,
            "[Skip] とフロー制御ジャンプの回数上限（既定 10）",
            row=3,
        )
        self._sync_skip_limit_entry()

    def _build_stop_section(self, parent: ttk.Frame, form: SettingsForm) -> None:
        """実行中に止める・一時停止するキー（A1）。"""
        box = self._section(parent, "停止・一時停止")
        self.stop_hotkey_var = tk.StringVar(value=form.stop_hotkey)
        self.pause_hotkey_var = tk.StringVar(value=form.pause_hotkey)
        for row, (label, var) in enumerate((("停止キー", self.stop_hotkey_var), ("一時停止キー", self.pause_hotkey_var))):
            self._label(box, label, row=row)
            ttk.Entry(box, textvariable=var, width=20).grid(row=row, column=1, sticky=tk.W, padx=(8, 0), pady=(4, 0))
        self._hint(
            box,
            "実行中・記録中にこのキーで止めます。一時停止キーで再開・ステップ実行の次へ。空にすると使いません",
            row=2,
        )

    def _build_assist_section(self, parent: ttk.Frame, form: SettingsForm) -> None:
        """入力の失敗を減らすオプション（A2・A4・C4）。"""
        box = self._section(parent, "入力の補助")
        self.ime_off_var = tk.BooleanVar(value=form.ime_off_on_start)
        self.restore_clipboard_var = tk.BooleanVar(value=form.restore_clipboard)
        self.error_screenshot_var = tk.BooleanVar(value=form.error_screenshot)
        rows = (
            (self.ime_off_var, "開始時に入力先の日本語入力をオフにする", "IME がオンのまま英数字を送って変換されるのを防ぎます"),
            (self.restore_clipboard_var, "終了後にクリップボードを実行前の内容へ戻す", "貼り付けに使ったクリップボードを元に戻します（文字だけ）"),
            (self.error_screenshot_var, "エラー時に画面を保存する", "config.json と同じフォルダの errors に PNG で保存します"),
        )
        for index, (var, text, hint) in enumerate(rows):
            ttk.Checkbutton(box, text=text, variable=var).grid(
                row=index * 2, column=0, columnspan=2, sticky=tk.W, pady=(8 if index else 0, 0)
            )
            self._hint(box, hint, row=index * 2 + 1)

    def _build_safety_section(
        self,
        parent: ttk.Frame,
        form: SettingsForm,
    ) -> None:
        """誤入力を減らすオプション。"""
        box = self._section(parent, "安全と画像")

        self.stop_on_user_input_var = tk.BooleanVar(
            value=form.stop_on_user_input,
        )
        ttk.Checkbutton(
            box,
            text="実行中にキーボード・マウスを操作したら停止する",
            variable=self.stop_on_user_input_var,
        ).grid(row=0, column=0, columnspan=2, sticky=tk.W)
        self._hint(
            box,
            "人の操作で入力先が変わり、別のウィンドウへ誤送信するのを防ぎます"
            "（シナリオによるウィンドウの切り替えでは止まりません）",
            row=1,
        )

        self.notify_on_finish_var = tk.BooleanVar(
            value=form.notify_on_finish,
        )
        ttk.Checkbutton(
            box,
            text="終了を通知する",
            variable=self.notify_on_finish_var,
        ).grid(
            row=2,
            column=0,
            columnspan=2,
            sticky=tk.W,
            pady=(8, 0),
        )
        self._hint(
            box,
            "シナリオ終了・中断・エラー時にメッセージを表示します",
            row=3,
        )

        self.image_match_full_desktop_var = tk.BooleanVar(
            value=form.image_match_full_desktop,
        )
        ttk.Checkbutton(
            box,
            text="画像マッチをデスクトップ全体で行う",
            variable=self.image_match_full_desktop_var,
        ).grid(
            row=4,
            column=0,
            columnspan=2,
            sticky=tk.W,
            pady=(8, 0),
        )
        self._hint(
            box,
            "オフ時は開始時のアクティブウィンドウ内だけを探します",
            row=5,
        )

    def _build_output_section(self, parent: ttk.Frame, form: SettingsForm) -> None:
        """[Screenshot] の画面と [WriteBack] の結果ファイルの置き場所。"""
        box = self._section(parent, "出力")
        self._label(box, "出力フォルダ", row=0)
        self.output_folder_var = tk.StringVar(value=form.output_folder)
        row = ttk.Frame(box)
        row.grid(row=0, column=1, sticky=tk.EW, padx=(8, 0), pady=(4, 0))
        ttk.Entry(row, textvariable=self.output_folder_var, width=28).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(row, text="参照…", command=self._choose_output_folder).pack(side=tk.LEFT, padx=(4, 0))
        self._hint(
            box,
            "[Screenshot] の画面（screenshots フォルダ）と [WriteBack] の結果ファイル"
            "（結果_シナリオ名.csv）を置きます。空ならデータフォルダの output です",
            row=1,
        )

    def _choose_output_folder(self) -> None:
        from tkinter import filedialog

        chosen = filedialog.askdirectory(
            parent=self,
            title="出力フォルダを選ぶ",
            initialdir=self.output_folder_var.get().strip() or None,
            mustexist=False,
        )
        if chosen:
            self.output_folder_var.set(chosen)

    def _build_scenario_section(
        self,
        parent: ttk.Frame,
        form: SettingsForm,
    ) -> None:
        """名前とファイル入出力。"""
        box = self._section(parent, "シナリオ")
        self._label(box, "シナリオ名", row=0)
        self.scenario_name_var = tk.StringVar(value=form.scenario_name)
        ttk.Entry(
            box,
            textvariable=self.scenario_name_var,
            width=28,
        ).grid(
            row=0,
            column=1,
            sticky=tk.EW,
            padx=(8, 0),
            pady=(4, 0),
        )
        self._hint(
            box,
            "エクスポート時のファイル名になります",
            row=1,
        )

        buttons = ttk.Frame(box)
        buttons.grid(
            row=2,
            column=0,
            columnspan=2,
            sticky=tk.E,
            pady=(8, 0),
        )
        ttk.Button(
            buttons,
            text="インポート…",
            command=self._import_scenario,
        ).pack(side=tk.LEFT)
        ttk.Button(
            buttons,
            text="エクスポート…",
            command=self._export_scenario,
        ).pack(side=tk.LEFT, padx=(8, 0))

    def _build_log_section(
        self,
        parent: ttk.Frame,
        form: SettingsForm,
    ) -> None:
        """変更頻度の低い診断設定。"""
        box = self._section(parent, "ログ", pady=(0, 0))
        self._label(box, "ログレベル", row=0)
        self.log_level_var = tk.StringVar(
            value=LOG_LEVEL_LABELS[normalize_log_level(form.log_level)],
        )
        ttk.Combobox(
            box,
            textvariable=self.log_level_var,
            values=[LOG_LEVEL_LABELS[name] for name in LOG_LEVELS],
            state="readonly",
            width=16,
        ).grid(
            row=0,
            column=1,
            sticky=tk.W,
            padx=(8, 0),
            pady=(4, 0),
        )
        self._hint(
            box,
            "Auto-Input.log（実行ファイルと同じフォルダ、最大 5MB）",
            row=1,
        )

    def _build_footer(self, parent: ttk.Frame) -> None:
        """確定／取消。"""
        ttk.Separator(parent, orient=tk.HORIZONTAL).pack(
            fill=tk.X,
            pady=(6, 8),
        )
        buttons = ttk.Frame(parent)
        buttons.pack(fill=tk.X)
        ttk.Button(
            buttons,
            text="キャンセル",
            command=self.destroy,
            width=12,
        ).pack(side=tk.RIGHT)
        self._ok_button = ttk.Button(
            buttons,
            text="OK",
            command=self._apply,
            width=12,
        )
        self._ok_button.pack(side=tk.RIGHT, padx=(0, 8))

    def _on_return(self, event: tk.Event) -> str | None:
        """Combobox では確定せず、Entry / OK からは適用する。"""
        widget = event.widget
        if isinstance(widget, ttk.Combobox):
            return "break"
        self._apply()
        return "break"

    def _focus_primary(self) -> None:
        """開いた直後はホットキー欄へ。"""
        try:
            self._trigger_entry.focus_set()
            self._trigger_entry.selection_range(0, tk.END)
        except tk.TclError as exc:
            debug_log(
                "gui.settings_dialog.primary_focus_failed",
                error=repr(exc),
            )
            return

    def _sync_skip_limit_entry(self) -> None:
        """上限なしのときは回数入力を無効にする。"""
        if self.skip_unlimited_var.get():
            self.skip_entry.state(["disabled"])
            return
        self.skip_entry.state(["!disabled"])

    def _read_max_skip_count(self) -> int | None:
        """入力中のスキップ上限。不正なら ValueError。"""
        if self.skip_unlimited_var.get():
            return None
        raw = self.skip_limit_var.get().strip()
        try:
            count = int(raw)
        except ValueError:
            count = 0
        if count < 1:
            raise ValueError(
                "スキップ上限は 1 以上の整数か、上限なしを選んでください。",
            )
        return count

    def _commit_form(self) -> bool:
        """画面の値を controller へ適用する。成功時 True。"""
        trigger = self._read_hotkeys()
        if trigger is None:
            return False
        interval = self._read_non_negative_int(self.interval_var, 100, "コマンド間隔")
        if interval is None:
            return False
        flow_interval = self._read_non_negative_int(self.flow_interval_var, 0, "フロー間隔")
        if flow_interval is None:
            return False
        try:
            max_skip = self._read_max_skip_count()
        except ValueError as exc:
            self._warn("データとフロー", str(exc), parent=self)
            return False
        key_delay = self._read_non_negative_int(self.key_delay_var, DEFAULT_STEP_DELAY_MS, "キー打鍵間隔")
        if key_delay is None:
            return False
        empty_mode = _EMPTY_DATA_VALUES.get(self.on_empty_data_var.get(), DEFAULT_ON_EMPTY_DATA)
        name = self.scenario_name_var.get()
        name_error = scenario_name_error(name)
        if name_error:
            self._warn("シナリオ", name_error, parent=self)
            return False
        applied = self._on_apply(
            trigger,
            interval,
            max_skip,
            bool(self.clear_clipboard_var.get()),
            bool(self.image_match_full_desktop_var.get()),
            name.strip(),
            normalize_log_level(self.log_level_var.get()),
            on_empty_data=empty_mode,
            stop_on_user_input=bool(self.stop_on_user_input_var.get()),
            notify_on_finish=bool(self.notify_on_finish_var.get()),
            hardware_key_step_delay_ms=key_delay,
            flow_interval_ms=flow_interval,
            options={
                "stop_hotkey": self.stop_hotkey_var.get().strip(),
                "pause_hotkey": self.pause_hotkey_var.get().strip(),
                "ime_off_on_start": bool(self.ime_off_var.get()),
                "restore_clipboard": bool(self.restore_clipboard_var.get()),
                "error_screenshot": bool(self.error_screenshot_var.get()),
                "output_folder": self.output_folder_var.get().strip(),
            },
        )
        if applied:
            self._warn("シナリオ", applied, parent=self)
            return False
        return True

    def _read_hotkeys(self) -> str | None:
        """開始・停止・一時停止キーを確かめ、開始ホットキーを返す。誤りがあれば知らせて None。"""
        trigger = self.trigger_var.get().strip() or DEFAULT_HOTKEY
        for title, var in (("停止キー", self.stop_hotkey_var), ("一時停止キー", self.pause_hotkey_var)):
            text = var.get().strip()
            if text:
                key_error = hotkey_error(text)
                if key_error:
                    self._warn("開始ホットキー", f"{title}: {key_error}", parent=self)
                    return None
                if text.casefold() == trigger.strip().casefold():
                    self._warn("開始ホットキー", f"{title}が開始ホットキーと同じです", parent=self)
                    return None
        trigger_error = hotkey_error(trigger)
        if trigger_error:
            # 以前は打ち間違いが黙って既定値（Ctrl+Shift+I）に置き換わっていた。
            self._warn("開始ホットキー", trigger_error, parent=self)
            self._trigger_entry.focus_set()
            return None
        return trigger

    def _read_non_negative_int(self, var: tk.StringVar, default: int, label: str) -> int | None:
        """0 以上の整数の欄（空なら既定値）。整数でなければ「タイミング」の注意を出して None。"""
        try:
            return max(0, int(var.get().strip() or str(default)))
        except ValueError:
            self._warn("タイミング", f"{label}は 0 以上の整数で入力してください。", parent=self)
            return None

    def _apply(self) -> None:
        if self._commit_form():
            self.destroy()

    def _import_scenario(self) -> None:
        """シナリオを読み込み、成功したら表示中の値を置き換える（読み込みは裏で行う）。"""
        self._on_import(self, self._show_loaded_form)

    def _show_loaded_form(self, form: SettingsForm) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._show_form(form)

    def _export_scenario(self) -> None:
        """画面の未適用変更を先に保存してから書き出す。"""
        if not self._commit_form():
            return
        self._on_export(self, self.scenario_name_var.get().strip())

    def _show_form(self, form: SettingsForm) -> None:
        """読み込んだ設定を各欄へ反映する。"""
        self.trigger_var.set(form.trigger_command or DEFAULT_HOTKEY)
        self.interval_var.set(str(form.command_interval_ms))
        self.flow_interval_var.set(str(form.flow_interval_ms))
        unlimited = form.max_skip_count is None
        shown_limit = (
            DEFAULT_MAX_SKIP_COUNT if unlimited else form.max_skip_count
        )
        self.skip_limit_var.set(str(shown_limit))
        self.skip_unlimited_var.set(unlimited)
        self._sync_skip_limit_entry()
        self.clear_clipboard_var.set(form.clear_clipboard_per_flow)
        self.image_match_full_desktop_var.set(form.image_match_full_desktop)
        empty_mode = normalize_on_empty_data(form.on_empty_data)
        self.on_empty_data_var.set(_EMPTY_DATA_LABELS[empty_mode])
        self.stop_on_user_input_var.set(form.stop_on_user_input)
        self.notify_on_finish_var.set(form.notify_on_finish)
        self.key_delay_var.set(str(form.hardware_key_step_delay_ms))
        self.stop_hotkey_var.set(form.stop_hotkey)
        self.pause_hotkey_var.set(form.pause_hotkey)
        self.ime_off_var.set(form.ime_off_on_start)
        self.restore_clipboard_var.set(form.restore_clipboard)
        self.error_screenshot_var.set(form.error_screenshot)
        self.output_folder_var.set(form.output_folder)
        self.scenario_name_var.set(form.scenario_name)
        self.log_level_var.set(
            LOG_LEVEL_LABELS[normalize_log_level(form.log_level)],
        )
