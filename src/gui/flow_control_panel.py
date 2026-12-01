"""フロー制御の詳細欄（フロー表の下。ダイアログを使わず、選択中のフローをその場で編集する）。

- 表で選んだフローの制御を表示し、変えるとすぐ反映する（保存ボタンは無い）。
- 無効のときは 1 行だけにして、表の高さを奪わない。
- 比較値の入力は、打ち終わってから（少し止まるか、欄を離れたとき）反映する。
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from src.domain.flow_control import (
    ON_MATCH_NEXT_ROW,
    SOURCE_DATA_COLUMN,
    ON_MATCH_ABORT,
    ON_MATCH_SKIP_TO,
    SOURCE_IMAGE,
    SOURCE_LABEL_ORDER,
    SOURCE_NUMERIC,
    FlowControl,
    operator_display_label,
    operator_from_display,
    operators_for_source,
    source_display_label,
    source_from_display,
)

COLOR_MUTED = "#5f6b7a"
VALUE_APPLY_DELAY_MS = 400


def source_hint(source_key: str) -> str:
    """評価対象ごとの、比較のタイミングの説明。"""
    if source_key == SOURCE_NUMERIC:
        return (
            "[Table:N]・[Data:sheet,A1] は送信直前（成立すると送らない）、"
            "Ctrl+C・Ctrl+X は更新直後に、数値として比較します。"
        )
    if source_key == SOURCE_IMAGE:
        return "画像マッチ成功直後（[Image:ID] / [WaitImage:ID]）に比較します。比較値は画像 ID です。"
    if source_key == SOURCE_DATA_COLUMN:
        return "フローの最初に、カレント行の指定した列の値と比較します（例: 列 5 が空なら「この行を飛ばす」）。"
    return "[Table:N]・[Data:sheet,A1] は送信直前（成立すると送らない）、Ctrl+C・Ctrl+X は更新直後に比較します。"


class FlowControlPanel(ttk.LabelFrame):
    """選択中のフローのフロー制御を編集する欄。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        on_change: Callable[[int, FlowControl], None],
    ) -> None:
        super().__init__(
            parent,
            text="条件分岐（if）",
            padding=(8, 2, 8, 4),
        )
        self._on_change = on_change
        self._row_index: int | None = None
        self._loading = False
        self._value_job: str | None = None
        self._marker_locked = False
        self.columnconfigure(3, weight=1)

        self.enabled_var = tk.BooleanVar(self, value=False)
        self.enabled_check = ttk.Checkbutton(
            self,
            text="条件が成り立ったら（終了 / フローへ / この行を飛ばす）",
            variable=self.enabled_var,
            command=self._on_enabled,
        )
        self.enabled_check.grid(row=0, column=0, columnspan=5, sticky=tk.W)

        self._detail = ttk.Frame(self)
        # 伸びるのは右端の空き列だけ（伸びる列は狭いとき先に潰れるため、部品の列には付けない）。
        self._detail.columnconfigure(4, weight=1)
        self._build_condition_rows(self._detail)
        self._build_action_row(self._detail)

        self.hint = ttk.Label(self._detail, foreground=COLOR_MUTED, justify=tk.LEFT)
        self.hint.grid(row=4, column=0, columnspan=5, sticky=tk.W, pady=(2, 0))
        self._detail.bind("<Configure>", lambda e: self.hint.configure(wraplength=max(160, e.width - 8)))

    def _build_condition_rows(self, detail: ttk.Frame) -> None:
        """条件の行: 評価対象・比較のしかた・比較する値・データ列・大文字小文字。"""
        ttk.Label(detail, text="評価対象").grid(row=0, column=0, sticky=tk.W)
        self.source_var = tk.StringVar(self)
        self.source_box = ttk.Combobox(
            detail,
            textvariable=self.source_var,
            values=[source_display_label(key) for key in SOURCE_LABEL_ORDER],
            state="readonly",
            width=16,
        )
        self.source_box.grid(row=0, column=1, sticky=tk.W, padx=(4, 12), pady=2)
        self.source_box.bind("<<ComboboxSelected>>", self._on_source_changed)
        ttk.Label(detail, text="条件").grid(row=0, column=2, sticky=tk.W)
        self.operator_var = tk.StringVar(self)
        self.operator_box = ttk.Combobox(detail, textvariable=self.operator_var, state="readonly", width=12)
        self.operator_box.grid(row=0, column=3, sticky=tk.W, padx=(4, 0), pady=2)
        self.operator_box.bind("<<ComboboxSelected>>", lambda _e: self._apply())

        self.column_label = ttk.Label(detail, text="データ列")
        self.column_label.grid(row=2, column=0, sticky=tk.W)
        self.column_var = tk.StringVar(self, value="1")
        self.column_spin = ttk.Spinbox(detail, from_=1, to=999, textvariable=self.column_var, width=4, command=self._apply)
        self.column_spin.grid(row=2, column=1, sticky=tk.W, padx=(4, 0), pady=2)
        self.column_spin.bind("<FocusOut>", lambda _e: self._apply())
        self.column_spin.bind("<Return>", lambda _e: self._apply())
        ttk.Label(detail, text="比較値").grid(row=1, column=0, sticky=tk.W)
        self.value_var = tk.StringVar(self)
        self.value_entry = ttk.Entry(detail, textvariable=self.value_var)
        self.value_entry.grid(row=1, column=1, columnspan=3, sticky=tk.EW, padx=(4, 0), pady=2)
        self.value_var.trace_add("write", lambda *_a: self._schedule_value_apply())
        self.value_entry.bind("<FocusOut>", lambda _e: self._apply_value_now())
        self.value_entry.bind("<Return>", lambda _e: self._apply_value_now())
        self.case_var = tk.BooleanVar(self, value=True)
        self.case_check = ttk.Checkbutton(
            detail,
            text="大文字小文字を区別しない",
            variable=self.case_var,
            command=self._apply,
        )
        self.case_check.grid(row=2, column=2, columnspan=3, sticky=tk.W)

    def _build_action_row(self, detail: ttk.Frame) -> None:
        """「成り立ったら」の行: 終了 / フローへ / この行を飛ばす。"""
        action = ttk.Frame(detail)
        action.grid(row=3, column=0, columnspan=5, sticky=tk.W, pady=(2, 0))
        ttk.Label(action, text="成り立ったら").pack(side=tk.LEFT, padx=(0, 6))
        self.action_var = tk.StringVar(self, value=ON_MATCH_ABORT)
        self.abort_radio = ttk.Radiobutton(
            action,
            text="終了",
            variable=self.action_var,
            value=ON_MATCH_ABORT,
            command=self._apply,
        )
        self.abort_radio.pack(side=tk.LEFT)
        self.skip_radio = ttk.Radiobutton(
            action,
            text="フローへ:",
            variable=self.action_var,
            value=ON_MATCH_SKIP_TO,
            command=self._apply,
        )
        self.skip_radio.pack(side=tk.LEFT, padx=(8, 0))
        self.target_var = tk.StringVar(self, value="1")
        self.target_spin = ttk.Spinbox(
            action,
            from_=1,
            to=1,
            textvariable=self.target_var,
            width=5,
            command=self._apply,
        )
        self.target_spin.pack(side=tk.LEFT, padx=(4, 0))
        self.target_spin.bind("<FocusOut>", lambda _e: self._apply())
        self.target_spin.bind("<Return>", lambda _e: self._apply())
        self.next_row_radio = ttk.Radiobutton(
            action,
            text="この行を飛ばす",
            variable=self.action_var,
            value=ON_MATCH_NEXT_ROW,
            command=self._apply,
        )
        self.next_row_radio.pack(side=tk.LEFT, padx=(8, 0))

    # --- 外から ---

    @property
    def row_index(self) -> int | None:
        return self._row_index

    @property
    def marker_locked(self) -> bool:
        """ループマーカー行で条件分岐がロックされているか。"""
        return self._marker_locked

    def load(
        self,
        row_index: int,
        control: FlowControl,
        *,
        flow_count: int,
        command: str = "",
    ) -> None:
        """フローを選んだとき・表を作り直したときに、表示を合わせる。"""
        self._flush_value()
        self._loading = True
        try:
            self._row_index = row_index
            from src.domain.loop_control import is_loop_marker_command

            marker = is_loop_marker_command(command)
            title = f"フロー{row_index + 1} の条件分岐（if）"
            if marker:
                title += " — ループマーカーでは使えません"
            self.configure(text=title)
            item = control.normalized()
            if marker:
                item = FlowControl(
                    enabled=False,
                    source=item.source,
                    operator=item.operator,
                    value=item.value,
                    on_match=item.on_match,
                    target_flow=item.target_flow,
                    case_insensitive=item.case_insensitive,
                    data_column=item.data_column,
                )
            self.enabled_var.set(item.enabled)
            self.source_var.set(source_display_label(item.source))
            self._set_operator_choices(item.source, operator_display_label(item.operator))
            self.value_var.set(item.value)
            self.case_var.set(item.case_insensitive)
            self.action_var.set(item.on_match)
            self.target_spin.configure(to=max(1, flow_count))
            self.target_var.set(str(max(1, min(item.target_flow or 1, max(1, flow_count)))))
            self.column_var.set(str(item.data_column))
            self._sync_visibility()
            # マーカー行は条件分岐を編集させない（実行中以外でも）
            self._marker_locked = marker
            if marker:
                self.set_enabled(False)
        finally:
            self._loading = False

    def set_target_count(self, flow_count: int) -> None:
        """飛び先に選べるフロー数（フローの追加・削除に合わせる）。"""
        self.target_spin.configure(to=max(1, flow_count))

    def set_enabled(self, enabled: bool) -> None:
        """実行中は編集できないようにする。マーカー行は常に無効。"""
        allow = enabled and not self._marker_locked
        state = ["!disabled"] if allow else ["disabled"]
        for widget in (
            self.enabled_check,
            self.value_entry,
            self.case_check,
            self.target_spin,
            self.column_spin,
            self.abort_radio,
            self.skip_radio,
            self.next_row_radio,
        ):
            widget.state(state)
        for box in (self.source_box, self.operator_box):
            box.configure(state="readonly" if allow else "disabled")

    def focus_editor(self) -> None:
        """表のフロー制御列で F2 / ダブルクリックしたとき。"""
        if self.enabled_var.get():
            self.source_box.focus_set()
        else:
            self.enabled_check.focus_set()

    def current_control(self) -> FlowControl:
        try:
            target = int(self.target_var.get())
        except ValueError:
            target = 1
        try:
            column = int(self.column_var.get())
        except ValueError:
            column = 1
        return FlowControl(
            enabled=self.enabled_var.get(),
            source=source_from_display(self.source_var.get()),
            operator=operator_from_display(self.operator_var.get()),
            value=self.value_var.get(),
            on_match=self.action_var.get(),
            target_flow=target,
            case_insensitive=self.case_var.get(),
            data_column=column,
        ).normalized()

    # --- 内部 ---

    def _set_operator_choices(self, source: str, selected: str | None = None) -> None:
        labels = [operator_display_label(key) for key in operators_for_source(source_from_display(source))]
        self.operator_box.configure(values=labels)
        if selected in labels:
            self.operator_var.set(selected)
        elif self.operator_var.get() not in labels and labels:
            self.operator_var.set(labels[0])

    def _sync_visibility(self) -> None:
        if self.enabled_var.get():
            self._detail.grid(row=1, column=0, columnspan=5, sticky=tk.EW)
        else:
            self._detail.grid_remove()
        source = source_from_display(self.source_var.get())
        self.hint.configure(text=source_hint(source))
        if source in (SOURCE_NUMERIC, SOURCE_IMAGE):
            self.case_check.grid_remove()
        else:
            self.case_check.grid()
        if source == SOURCE_DATA_COLUMN:
            self.column_label.grid()
            self.column_spin.grid()
        else:
            self.column_label.grid_remove()
            self.column_spin.grid_remove()

    def _on_enabled(self) -> None:
        self._sync_visibility()
        self._apply()

    def _on_source_changed(self, _event: tk.Event | None = None) -> None:
        self._set_operator_choices(self.source_var.get())
        self._sync_visibility()
        self._apply()

    def _schedule_value_apply(self) -> None:
        if self._loading:
            return
        if self._value_job is not None:
            self.after_cancel(self._value_job)
        self._value_job = self.after(VALUE_APPLY_DELAY_MS, self._apply_value_now)

    def _flush_value(self) -> None:
        """フローを切り替える前に、打ちかけの比較値を元のフローへ反映する。"""
        if self._value_job is not None:
            self._apply_value_now()

    def _apply_value_now(self) -> None:
        if self._value_job is not None:
            self.after_cancel(self._value_job)
            self._value_job = None
        self._apply()

    def _apply(self) -> None:
        if self._loading or self._row_index is None or self._marker_locked:
            return
        self._on_change(self._row_index, self.current_control())
