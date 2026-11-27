"""画面キャプチャ用の矩形選択オーバーレイ。"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from PIL import Image

from src.infra.image_match.win32_capture import capture_overlay_bbox


class ImageCaptureOverlay(tk.Toplevel):
    """全画面オーバーレイで矩形範囲を選択する。"""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        on_capture: Callable[[Image.Image], None],
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_capture = on_capture
        self._on_cancel = on_cancel
        self._start_x = 0
        self._start_y = 0
        self._rect_id: int | None = None

        self.attributes("-fullscreen", True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.25)
        self.configure(bg="black")
        self.overrideredirect(True)

        self._canvas = tk.Canvas(self, cursor="cross", highlightthickness=0, bg="black")
        self._canvas.pack(fill=tk.BOTH, expand=True)
        self._canvas.bind("<ButtonPress-1>", self._on_press)
        self._canvas.bind("<B1-Motion>", self._on_drag)
        self._canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", self._cancel)

        hint = tk.Label(
            self,
            text="ドラッグで範囲を選択 / Esc でキャンセル",
            bg="#222222",
            fg="white",
            padx=8,
            pady=4,
        )
        hint.place(relx=0.5, rely=0.02, anchor=tk.N)

    def _cancel(self, _event=None) -> None:
        if self._on_cancel:
            self._on_cancel()
        self.destroy()

    def _on_press(self, event: tk.Event) -> None:
        self._start_x = event.x_root
        self._start_y = event.y_root
        if self._rect_id is not None:
            self._canvas.delete(self._rect_id)
        self._rect_id = self._canvas.create_rectangle(
            event.x,
            event.y,
            event.x,
            event.y,
            outline="#00ccff",
            width=2,
        )

    def _on_drag(self, event: tk.Event) -> None:
        if self._rect_id is None:
            return
        x0 = event.x_root - self.winfo_rootx()
        y0 = event.y_root - self.winfo_rooty()
        x1 = self._start_x - self.winfo_rootx()
        y1 = self._start_y - self.winfo_rooty()
        self._canvas.coords(self._rect_id, x1, y1, x0, y0)

    def _on_release(self, event: tk.Event) -> None:
        x1 = event.x_root
        y1 = event.y_root
        left = min(self._start_x, x1)
        top = min(self._start_y, y1)
        right = max(self._start_x, x1)
        bottom = max(self._start_y, y1)
        if right - left < 4 or bottom - top < 4:
            self._cancel()
            return
        overlay_root = (self.winfo_rootx(), self.winfo_rooty())
        overlay_size = (
            max(1, self.winfo_width()),
            max(1, self.winfo_height()),
        )
        bbox = (left, top, right, bottom)
        self.withdraw()
        self.update_idletasks()
        image = capture_overlay_bbox(
            bbox,
            overlay_root=overlay_root,
            overlay_size=overlay_size,
        )
        self.destroy()
        if image.size[0] < 4 or image.size[1] < 4:
            if self._on_cancel:
                self._on_cancel()
            return
        self._on_capture(image)
