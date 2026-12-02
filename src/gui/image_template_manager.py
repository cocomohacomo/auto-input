"""画像テンプレート管理サブウィンドウ。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from src.domain.image_template import (
    DEFAULT_CONFIDENCE,
    ImageTemplate,
    MAX_IMAGE_TEMPLATES,
    validate_template_id,
)
from src.gui.image_capture_overlay import ImageCaptureOverlay
from src.gui.window_utils import center_toplevel
from src.infra.image_codec import decode_png, encode_png


class ImageTemplateFormDialog(tk.Toplevel):
    """画像テンプレートの新規登録・編集ダイアログ。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        mode: str,
        templates: list[ImageTemplate],
        template: ImageTemplate | None,
        common_confidence: float,
        on_saved: Callable[[ImageTemplate, bool], None],
    ) -> None:
        super().__init__(parent)
        self._mode = mode
        self._templates = templates
        self._source = template
        self._common_confidence = common_confidence
        self._on_saved = on_saved
        self._captured_image: Image.Image | None = None

        is_new = mode == "new"
        self.title("画像新規登録" if is_new else "画像編集")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)
        self._build_fields(frame)
        self._build_capture_and_buttons(frame, is_new=is_new)
        self._fill_initial_values(template, is_new=is_new)

        self.bind("<Escape>", lambda _event: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        center_toplevel(self)

    def _build_fields(self, frame: ttk.Frame) -> None:
        """入力欄: ID（自動）・ラベル・説明。"""
        ttk.Label(frame, text="ID:").grid(row=0, column=0, sticky=tk.W)
        self.id_var = tk.StringVar()
        id_entry = ttk.Entry(frame, textvariable=self.id_var, width=16, state="readonly")
        id_entry.grid(row=0, column=1, sticky=tk.W, padx=(8, 0))

        ttk.Label(frame, text="ラベル:").grid(row=1, column=0, sticky=tk.W, pady=(8, 0))
        self.label_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.label_var, width=32).grid(
            row=1,
            column=1,
            sticky=tk.EW,
            padx=(8, 0),
            pady=(8, 0),
        )

        ttk.Label(frame, text="説明:").grid(row=2, column=0, sticky=tk.NW, pady=(8, 0))
        self.description_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.description_var, width=32).grid(
            row=2,
            column=1,
            sticky=tk.EW,
            padx=(8, 0),
            pady=(8, 0),
        )

    def _build_capture_and_buttons(self, frame: ttk.Frame, *, is_new: bool) -> None:
        """「画面からキャプチャ」と案内、登録（保存）・キャンセル。"""
        ttk.Button(
            frame,
            text="画面からキャプチャ",
            command=self._capture,
        ).grid(row=3, column=0, columnspan=2, sticky=tk.W, pady=(12, 0))

        self._capture_hint = ttk.Label(
            frame,
            text="",
            foreground="#666666",
        )
        self._capture_hint.grid(
            row=4,
            column=0,
            columnspan=2,
            sticky=tk.W,
            pady=(4, 0),
        )

        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, columnspan=2, sticky=tk.E, pady=(16, 0))
        ttk.Button(buttons, text="キャンセル", command=self.destroy).pack(
            side=tk.RIGHT,
            padx=(6, 0),
        )
        save_label = "登録" if is_new else "保存"
        ttk.Button(buttons, text=save_label, command=self._save).pack(side=tk.RIGHT)

    def _fill_initial_values(self, template: ImageTemplate | None, *, is_new: bool) -> None:
        """新規なら次の ID、編集なら登録済みの値を入れる。"""
        if is_new:
            self.id_var.set(str(self._next_template_id()))
            self._capture_hint.config(text="キャプチャ後に登録できます。")
        elif template is not None:
            self.id_var.set(template.template_id)
            self.label_var.set(template.label)
            self.description_var.set(template.description)
            self._capture_hint.config(text="キャプチャし直すと画像を差し替えます。")

    def _next_template_id(self) -> int:
        used: set[int] = set()
        for item in self._templates:
            try:
                used.add(int(item.template_id))
            except ValueError:
                continue
        next_id = 1
        while next_id in used:
            next_id += 1
        return next_id

    def _capture(self) -> None:
        if self._mode == "new":
            template_id = self.id_var.get().strip()
            ok, message = validate_template_id(template_id)
            if not ok:
                messagebox.showerror("入力エラー", message, parent=self)
                return
            for item in self._templates:
                if item.template_id == template_id:
                    messagebox.showerror(
                        "入力エラー",
                        "同じ ID の画像が既に登録されています。",
                        parent=self,
                    )
                    return

        self.withdraw()

        def on_captured(image: Image.Image) -> None:
            self.deiconify()
            self._captured_image = image
            self._capture_hint.config(text="キャプチャ済み")

        def on_cancel() -> None:
            self.deiconify()

        ImageCaptureOverlay(
            self,
            on_capture=on_captured,
            on_cancel=on_cancel,
        )

    def _save(self) -> None:
        template_id = self.id_var.get().strip()
        ok, message = validate_template_id(template_id)
        if not ok:
            messagebox.showerror("入力エラー", message, parent=self)
            return

        label = self.label_var.get().strip() or template_id
        description = self.description_var.get().strip()

        if self._mode == "new":
            if self._captured_image is None:
                messagebox.showwarning(
                    "未キャプチャ",
                    "画面からキャプチャしてから登録してください。",
                    parent=self,
                )
                return
            for item in self._templates:
                if item.template_id == template_id:
                    messagebox.showerror(
                        "入力エラー",
                        "同じ ID の画像が既に登録されています。",
                        parent=self,
                    )
                    return
            encoded = encode_png(self._captured_image)
            item = ImageTemplate(
                template_id=template_id,
                label=label,
                description=description,
                data=encoded,
                default_confidence=self._common_confidence,
            )
            self._on_saved(item, True)
            messagebox.showinfo("登録", f"画像 {template_id} を登録しました。", parent=self)
            self.destroy()
            return

        if self._source is None:
            return
        if self._captured_image is not None:
            self._source.data = encode_png(self._captured_image)
        self._source.label = label
        self._source.description = description
        self._on_saved(self._source, False)
        messagebox.showinfo("保存", f"画像 {template_id} を更新しました。", parent=self)
        self.destroy()


class ImageTemplateManager(tk.Toplevel):
    """画像テンプレートの一覧・プレビュー。"""

    LIST_ROWS = 5
    PREVIEW_PADDING = 12
    _instance: ImageTemplateManager | None = None

    def __init__(
        self,
        parent: tk.Misc,
        *,
        templates: list[ImageTemplate],
        on_change: Callable[[list[ImageTemplate], float], None],
        on_closed: Callable[[], None] | None = None,
        image_default_confidence: float = DEFAULT_CONFIDENCE,
    ) -> None:
        super().__init__(parent)
        ImageTemplateManager._instance = self

        self.title("画像登録")
        self.geometry("720x360")
        self.minsize(680, 320)
        self.transient(parent.winfo_toplevel())
        self._templates = list(templates)
        self._on_change = on_change
        self._on_closed = on_closed
        self._preview_photo: ImageTk.PhotoImage | None = None
        self._preview_size: tuple[int, int] = (0, 0)
        self._common_confidence_var = tk.StringVar(
            value=str(image_default_confidence)
        )

        self._build_top_bar()
        self._build_content()
        self._refresh_list()
        self._adjust_window_width()
        center_toplevel(self)
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _build_top_bar(self) -> None:
        """上部: 新規・編集・削除のボタン、共通の一致度、閉じる。"""
        top = ttk.Frame(self, padding=10)
        top.pack(fill=tk.X)
        top.columnconfigure(1, weight=1)

        left_row = ttk.Frame(top)
        left_row.grid(row=0, column=0, sticky=tk.W)

        action_btns = ttk.Frame(left_row)
        action_btns.pack(side=tk.LEFT)
        ttk.Button(action_btns, text="新規", command=self._open_new).pack(
            side=tk.LEFT,
        )
        ttk.Button(action_btns, text="編集", command=self._open_edit).pack(
            side=tk.LEFT,
            padx=(6, 0),
        )
        ttk.Button(action_btns, text="削除", command=self._remove_selected).pack(
            side=tk.LEFT,
            padx=(6, 0),
        )

        info = ttk.Frame(left_row)
        info.pack(side=tk.LEFT, padx=(16, 0))
        ttk.Label(
            info,
            text=f"最大{MAX_IMAGE_TEMPLATES}件",
            foreground="#666666",
        ).pack(side=tk.LEFT)
        ttk.Label(info, text="規定一致度(共通):").pack(side=tk.LEFT, padx=(16, 4))
        ttk.Entry(info, textvariable=self._common_confidence_var, width=6).pack(
            side=tk.LEFT
        )

        ttk.Button(top, text="閉じる", command=self._close).grid(
            row=0,
            column=2,
            sticky=tk.E,
        )

    def _build_content(self) -> None:
        """本体: 登録済みの画像の一覧と、選んだ画像のプレビュー。"""
        content = ttk.Frame(self, padding=(10, 0, 10, 10))
        content.pack(fill=tk.BOTH, expand=True)
        content.columnconfigure(0, weight=0)
        content.columnconfigure(1, weight=1)
        content.rowconfigure(0, weight=1)

        left = ttk.Frame(content)
        left.grid(row=0, column=0, sticky=tk.NSEW)

        cols = ("id", "label", "description")
        self.tree = ttk.Treeview(
            left,
            columns=cols,
            show="headings",
            height=self.LIST_ROWS,
        )
        self.tree.heading("id", text="ID")
        self.tree.heading("label", text="ラベル")
        self.tree.heading("description", text="説明")
        self.tree.column("id", width=120)
        self.tree.column("label", width=160)
        self.tree.column("description", width=140)
        scroll = ttk.Scrollbar(left, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=0, column=0, sticky=tk.NSEW)
        scroll.grid(row=0, column=1, sticky=tk.NS)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        right = ttk.Frame(content, padding=(self.PREVIEW_PADDING, 0, 0, 0))
        right.grid(row=0, column=1, sticky=tk.NSEW)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)

        ttk.Label(right, text="プレビュー", foreground="#666666").grid(
            row=0,
            column=0,
            sticky=tk.W,
        )
        self.preview_label = ttk.Label(right, text="（未選択）")
        self.preview_label.grid(row=1, column=0, sticky=tk.NW, pady=(6, 0))

    @classmethod
    def focus_existing(cls) -> bool:
        """既存ウィンドウがあれば前面化する。"""
        if cls._instance is None or not cls._instance.winfo_exists():
            cls._instance = None
            return False
        cls._instance.focus_force()
        cls._instance.lift()
        return True

    def _parse_confidence(self) -> float:
        try:
            confidence = float(
                self._common_confidence_var.get().strip() or DEFAULT_CONFIDENCE
            )
        except ValueError:
            messagebox.showerror(
                "入力エラー",
                "規定一致度は数値で入力してください。",
                parent=self,
            )
            raise ValueError("invalid confidence") from None
        return max(0.1, min(1.0, confidence))

    def _notify_change(self) -> None:
        try:
            confidence = self._parse_confidence()
        except ValueError:
            return
        self._on_change(list(self._templates), confidence)

    def _refresh_list(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for item in self._templates:
            self.tree.insert(
                "",
                tk.END,
                iid=item.template_id,
                values=(item.template_id, item.label, item.description),
            )

    def _selected_template(self) -> ImageTemplate | None:
        selected = self.tree.selection()
        if not selected:
            return None
        template_id = selected[0]
        return next(
            (
                template
                for template in self._templates
                if template.template_id == template_id
            ),
            None,
        )

    def _on_select(self, _event=None) -> None:
        item = self._selected_template()
        if item is None:
            return
        try:
            image = decode_png(item.data)
            self._set_preview_image(image)
            self.preview_label.configure(image=self._preview_photo or "", text="")
        except OSError:
            self.preview_label.configure(image="", text="プレビュー不可")
            self._preview_photo = None
            self._preview_size = (0, 0)
            self._adjust_window_width()

    def _set_preview_image(self, image: Image.Image) -> None:
        """選択画像をプレビューへ設定し、必要なら横幅を広げる。"""
        max_height = max(180, self.winfo_height() - 140)
        max_width = max(240, self.winfo_screenwidth() - self.winfo_rootx() - 40)
        preview = image.copy()
        preview.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
        self._preview_size = (preview.width, preview.height)
        self._preview_photo = ImageTk.PhotoImage(preview)
        self.preview_label.configure(image=self._preview_photo, text="")
        self._adjust_window_width()

    def _adjust_window_width(self) -> None:
        """プレビュー幅に応じて右方向へ伸長する。"""
        self.update_idletasks()
        left_w = 420
        prev_w, _prev_h = self._preview_size
        desired = left_w + (prev_w + self.PREVIEW_PADDING if prev_w else 260)
        desired = min(desired, self.winfo_screenwidth() - 40)
        current_w = self.winfo_width()
        height = self.winfo_height()
        if desired > current_w:
            center_toplevel(self, width=desired, height=height)
        else:
            center_toplevel(self, width=current_w, height=height)

    def _open_new(self) -> None:
        if len(self._templates) >= MAX_IMAGE_TEMPLATES:
            messagebox.showwarning(
                "上限",
                f"画像テンプレートは最大{MAX_IMAGE_TEMPLATES}件です。",
                parent=self,
            )
            return
        try:
            confidence = self._parse_confidence()
        except ValueError:
            return
        ImageTemplateFormDialog(
            self,
            mode="new",
            templates=self._templates,
            template=None,
            common_confidence=confidence,
            on_saved=self._on_form_saved,
        )

    def _open_edit(self) -> None:
        item = self._selected_template()
        if item is None:
            messagebox.showinfo("選択", "編集する画像を選択してください。", parent=self)
            return
        try:
            confidence = self._parse_confidence()
        except ValueError:
            return
        ImageTemplateFormDialog(
            self,
            mode="edit",
            templates=self._templates,
            template=item,
            common_confidence=confidence,
            on_saved=self._on_form_saved,
        )

    def _on_form_saved(self, item: ImageTemplate, is_new: bool) -> None:
        if is_new:
            self._templates.append(item)
        self._notify_change()
        self._refresh_list()
        self.tree.selection_set(item.template_id)
        self.tree.focus(item.template_id)
        self._on_select()

    def _remove_selected(self) -> None:
        item = self._selected_template()
        if item is None:
            messagebox.showinfo("選択", "削除する画像を選択してください。", parent=self)
            return
        self._templates = [
            template
            for template in self._templates
            if template.template_id != item.template_id
        ]
        self._notify_change()
        self._refresh_list()
        self.preview_label.configure(image="", text="（未選択）")
        self._preview_photo = None
        self._preview_size = (0, 0)
        self._adjust_window_width()

    def abandon(self) -> None:
        """変更を保存せずに閉じる。"""
        if ImageTemplateManager._instance is self:
            ImageTemplateManager._instance = None
        self._on_closed = None
        self.destroy()

    def _close(self) -> None:
        try:
            raw = self._common_confidence_var.get().strip()
            confidence = float(raw or DEFAULT_CONFIDENCE)
        except ValueError:
            confidence = DEFAULT_CONFIDENCE
        confidence = max(0.1, min(1.0, confidence))
        self._on_change(list(self._templates), confidence)
        if ImageTemplateManager._instance is self:
            ImageTemplateManager._instance = None
        if self._on_closed:
            self._on_closed()
        self.destroy()
