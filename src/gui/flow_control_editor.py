"""フロー制御設定ダイアログ。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from src.domain.flow_control import (
    ON_MATCH_ABORT,
    ON_MATCH_SKIP_TO,
    SOURCE_CLIPBOARD,
    SOURCE_IMAGE,
    SOURCE_NUMERIC,
    FlowControl,
    SOURCE_LABEL_ORDER,
    operator_display_label,
    operator_from_display,
    operators_for_source,
    source_display_label,
    source_from_display,
)
from src.gui.window_utils import center_toplevel


class FlowControlEditor(tk.Toplevel):
    """フロー制御を編集するダイアログ。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        flow_number: int,
        control: FlowControl,
        max_flow: int,
        on_save: Callable[[FlowControl], None],
    ) -> None:
        super().__init__(parent)
        self.title(f"フロー{flow_number} フロー制御")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self._on_save = on_save

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)

        self.enabled_var = tk.BooleanVar(value=control.enabled)
        ttk.Checkbutton(
            frame,
            text="フロー制御を有効にする",
            variable=self.enabled_var,
        ).grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 8))

        ttk.Label(frame, text="評価対象:").grid(row=1, column=0, sticky=tk.W)
        self._source_labels = [
            source_display_label(key) for key in SOURCE_LABEL_ORDER
        ]
        self.source_var = tk.StringVar(
            value=source_display_label(control.source),
        )
        source_box = ttk.Combobox(
            frame,
            textvariable=self.source_var,
            values=self._source_labels,
            state="readonly",
            width=22,
        )
        source_box.grid(row=1, column=1, sticky=tk.W, pady=2)
        source_box.bind("<<ComboboxSelected>>", self._on_source_changed)

        ttk.Label(frame, text="条件:").grid(row=2, column=0, sticky=tk.W)
        self.operator_var = tk.StringVar(
            value=operator_display_label(control.operator),
        )
        self.operator_box = ttk.Combobox(
            frame,
            textvariable=self.operator_var,
            values=self._operator_labels_for(control.source),
            state="readonly",
            width=18,
        )
        self.operator_box.grid(row=2, column=1, sticky=tk.W, pady=2)
        self._hint_label = ttk.Label(
            frame,
            text=self._build_hint_text(control.source),
            foreground="#666666",
            wraplength=360,
        )
        self._hint_label.grid(row=3, column=0, columnspan=2, sticky=tk.W, pady=(0, 6))

        ttk.Label(frame, text="比較値:").grid(row=4, column=0, sticky=tk.W)
        self.value_var = tk.StringVar(value=control.value)
        ttk.Entry(frame, textvariable=self.value_var, width=28).grid(
            row=4,
            column=1,
            sticky=tk.W,
            pady=2,
        )

        self.case_var = tk.BooleanVar(value=control.case_insensitive)
        self._case_check = ttk.Checkbutton(
            frame,
            text="大文字小文字を区別しない",
            variable=self.case_var,
        )
        self._case_check.grid(row=5, column=0, columnspan=2, sticky=tk.W, pady=4)

        action_frame = ttk.LabelFrame(frame, text="成立時の動作", padding=8)
        action_frame.grid(row=6, column=0, columnspan=2, sticky=tk.EW, pady=8)
        self.action_var = tk.StringVar(
            value=ON_MATCH_ABORT if control.on_match == ON_MATCH_ABORT else ON_MATCH_SKIP_TO
        )
        ttk.Radiobutton(
            action_frame,
            text="実行を終了する（abort）",
            variable=self.action_var,
            value=ON_MATCH_ABORT,
        ).pack(anchor=tk.W)
        skip_row = ttk.Frame(action_frame)
        skip_row.pack(anchor=tk.W, fill=tk.X, pady=(4, 0))
        ttk.Radiobutton(
            skip_row,
            text="フローへスキップ:",
            variable=self.action_var,
            value=ON_MATCH_SKIP_TO,
        ).pack(side=tk.LEFT)
        self.target_var = tk.IntVar(
            value=max(1, min(control.target_flow or 1, max_flow)),
        )
        ttk.Spinbox(
            skip_row,
            from_=1,
            to=max(1, max_flow),
            textvariable=self.target_var,
            width=5,
        ).pack(side=tk.LEFT, padx=4)

        buttons = ttk.Frame(frame)
        buttons.grid(row=7, column=0, columnspan=2, sticky=tk.E, pady=(8, 0))
        ttk.Button(buttons, text="キャンセル", command=self.destroy).pack(
            side=tk.RIGHT,
            padx=(4, 0),
        )
        ttk.Button(buttons, text="保存", command=self._save).pack(side=tk.RIGHT)

        self._sync_case_visibility(control.source)
        self.bind("<Escape>", lambda _event: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        center_toplevel(self)

    def _operator_labels_for(self, source: str) -> list[str]:
        return [
            operator_display_label(key)
            for key in operators_for_source(source_from_display(source))
        ]

    @staticmethod
    def _build_hint_text(source: str) -> str:
        key = source_from_display(source)
        if key == SOURCE_NUMERIC:
            return (
                "比較値の評価タイミング: [Table:N]・[Data:sheet,A1] は送信直前"
                "（成立すると送りません）。Ctrl+C・Ctrl+X は更新直後。"
                "数値として比較します。"
            )
        if key == SOURCE_IMAGE:
            return (
                "比較値の評価タイミング: 画像マッチ成功直後"
                "（[Image:ID] / [WaitImage:ID]）。比較値には画像 ID を指定します。"
            )
        return (
            "比較値の評価タイミング: [Table:N]・[Data:sheet,A1] は送信直前"
            "（成立すると送りません）。Ctrl+C・Ctrl+X は更新直後。"
        )

    def _sync_case_visibility(self, source: str) -> None:
        key = source_from_display(source)
        if key in (SOURCE_NUMERIC, SOURCE_IMAGE):
            self._case_check.grid_remove()
        else:
            self._case_check.grid()

    def _on_source_changed(self, _event: tk.Event | None = None) -> None:
        source = source_from_display(self.source_var.get())
        labels = self._operator_labels_for(source)
        self.operator_box.configure(values=labels)
        if self.operator_var.get() not in labels:
            self.operator_var.set(labels[0])
        self._hint_label.configure(text=self._build_hint_text(source))
        self._sync_case_visibility(source)

    def _save(self) -> None:
        source = source_from_display(self.source_var.get())
        control = FlowControl(
            enabled=self.enabled_var.get(),
            source=source,
            operator=operator_from_display(self.operator_var.get()),
            value=self.value_var.get(),
            on_match=self.action_var.get(),
            target_flow=int(self.target_var.get()),
            case_insensitive=self.case_var.get(),
        ).normalized()
        self._on_save(control)
        self.destroy()
