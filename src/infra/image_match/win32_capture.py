"""ウィンドウ矩形のスクリーンキャプチャ。"""

from __future__ import annotations

import math
from dataclasses import dataclass

import ctypes

from PIL import Image, ImageGrab

user32 = ctypes.WinDLL("user32", use_last_error=True)

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


def virtual_screen_rect() -> tuple[int, int, int, int]:
    """仮想画面全体の (left, top, right, bottom)。"""
    left = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
    top = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
    width = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    height = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    return (left, top, left + width, top + height)


@dataclass(frozen=True)
class ScreenScale:
    """user32 座標とスクリーンショット画素の対応。"""

    origin_x: int
    origin_y: int
    logical_width: int
    logical_height: int
    image_width: int
    image_height: int

    @classmethod
    def from_sizes(
        cls,
        *,
        origin: tuple[int, int],
        logical_size: tuple[int, int],
        image_size: tuple[int, int],
    ) -> ScreenScale:
        """論理サイズと画像サイズからスケールを作る。"""
        return cls(
            origin_x=int(origin[0]),
            origin_y=int(origin[1]),
            logical_width=max(1, int(logical_size[0])),
            logical_height=max(1, int(logical_size[1])),
            image_width=max(1, int(image_size[0])),
            image_height=max(1, int(image_size[1])),
        )

    @classmethod
    def from_image(cls, image: Image.Image) -> ScreenScale:
        """キャプチャ画像と仮想画面メトリクスからスケールを測る。"""
        left, top, right, bottom = virtual_screen_rect()
        return cls.from_sizes(
            origin=(left, top),
            logical_size=(right - left, bottom - top),
            image_size=image.size,
        )

    @property
    def scale_x(self) -> float:
        """横方向の 画像px / user32px。"""
        return self.image_width / self.logical_width

    @property
    def scale_y(self) -> float:
        """縦方向の 画像px / user32px。"""
        return self.image_height / self.logical_height

    def screen_to_image_bbox(
        self,
        bbox: tuple[int, int, int, int],
    ) -> tuple[int, int, int, int]:
        """user32 矩形を画像画素の crop 箱へ。"""
        left, top, right, bottom = bbox
        x0 = int(math.floor((left - self.origin_x) * self.scale_x))
        y0 = int(math.floor((top - self.origin_y) * self.scale_y))
        x1 = int(math.ceil((right - self.origin_x) * self.scale_x))
        y1 = int(math.ceil((bottom - self.origin_y) * self.scale_y))
        return x0, y0, x1, y1

    def image_to_screen(self, image_x: int, image_y: int) -> tuple[int, int]:
        """画像画素を user32 座標へ。"""
        screen_x = int(round(image_x / self.scale_x + self.origin_x))
        screen_y = int(round(image_y / self.scale_y + self.origin_y))
        return screen_x, screen_y


def tk_bbox_to_image_bbox(
    bbox: tuple[int, int, int, int],
    *,
    overlay_root: tuple[int, int],
    overlay_size: tuple[int, int],
    image_size: tuple[int, int],
) -> tuple[int, int, int, int]:
    """オーバーレイ上の root 座標 bbox を、指定画像サイズ上の画素へ。"""
    left, top, right, bottom = bbox
    ox, oy = overlay_root
    ow = max(1, int(overlay_size[0]))
    oh = max(1, int(overlay_size[1]))
    iw, ih = image_size

    def _to_image(x: int, y: int) -> tuple[int, int]:
        fx = (x - ox) / ow
        fy = (y - oy) / oh
        return int(round(fx * iw)), int(round(fy * ih))

    x0, y0 = _to_image(left, top)
    x1, y1 = _to_image(right, bottom)
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def overlay_selection_to_image_bbox(
    bbox: tuple[int, int, int, int],
    *,
    overlay_root: tuple[int, int],
    overlay_size: tuple[int, int],
    scale: ScreenScale,
) -> tuple[int, int, int, int]:
    """オーバーレイ選択を、仮想画面スクリーンショット上の画素へ。"""
    ox, oy = overlay_root
    ow = max(1, int(overlay_size[0]))
    oh = max(1, int(overlay_size[1]))
    overlay_box = scale.screen_to_image_bbox((ox, oy, ox + ow, oy + oh))
    left, top, right, bottom = overlay_box
    region_w = max(1, right - left)
    region_h = max(1, bottom - top)
    local = tk_bbox_to_image_bbox(
        bbox,
        overlay_root=overlay_root,
        overlay_size=(ow, oh),
        image_size=(region_w, region_h),
    )
    return (
        left + local[0],
        top + local[1],
        left + local[2],
        top + local[3],
    )


def clamp_bbox(
    bbox: tuple[int, int, int, int],
    image_size: tuple[int, int],
) -> tuple[int, int, int, int] | None:
    """crop 箱を画像内に収める。面積が無ければ None。"""
    left, top, right, bottom = bbox
    width, height = image_size
    left = max(0, min(width, left))
    top = max(0, min(height, top))
    right = max(0, min(width, right))
    bottom = max(0, min(height, bottom))
    if right - left < 1 or bottom - top < 1:
        return None
    return left, top, right, bottom


def match_click_screen_xy(
    *,
    scale: ScreenScale,
    region_box: tuple[int, int, int, int],
    match_x: int,
    match_y: int,
    template_width: int,
    template_height: int,
    offset_x: int = 0,
    offset_y: int = 0,
) -> tuple[int, int]:
    """マッチ結果を SetCursorPos 用の画面座標へ変換する。"""
    image_x = region_box[0] + match_x + template_width // 2
    image_y = region_box[1] + match_y + template_height // 2
    screen_x, screen_y = scale.image_to_screen(image_x, image_y)
    return screen_x + offset_x, screen_y + offset_y


def grab_virtual_screen() -> tuple[Image.Image, ScreenScale]:
    """仮想画面をキャプチャし、user32 とのスケールを返す。"""
    try:
        image = ImageGrab.grab(all_screens=True).convert("RGB")
    except TypeError:
        image = ImageGrab.grab().convert("RGB")
    return image, ScreenScale.from_image(image)


MASK_COLOR = (255, 0, 255)


def mask_boxes(
    image: Image.Image,
    boxes: list[tuple[int, int, int, int]],
) -> Image.Image:
    """画像の指定矩形を単色で塗りつぶす（画像マッチの対象から外す）。

    単色の領域は模様のあるテンプレートとほぼ一致しないため、
    塗った部分にマッチ（＝クリック）することはない。
    """
    if not boxes:
        return image
    from PIL import ImageDraw

    draw = ImageDraw.Draw(image)
    for box in boxes:
        clamped = clamp_bbox(box, image.size)
        if clamped is None:
            continue
        left, top, right, bottom = clamped
        draw.rectangle((left, top, right - 1, bottom - 1), fill=MASK_COLOR)
    return image


def capture_region(left: int, top: int, right: int, bottom: int) -> Image.Image:
    """画面矩形をキャプチャする（DPI スケールを補正）。"""
    width = max(0, right - left)
    height = max(0, bottom - top)
    if width == 0 or height == 0:
        return Image.new("RGB", (1, 1), color=(0, 0, 0))
    image, scale = grab_virtual_screen()
    box = clamp_bbox(
        scale.screen_to_image_bbox((left, top, right, bottom)),
        image.size,
    )
    if box is None:
        return Image.new("RGB", (1, 1), color=(0, 0, 0))
    return image.crop(box)


def capture_overlay_bbox(
    bbox: tuple[int, int, int, int],
    *,
    overlay_root: tuple[int, int],
    overlay_size: tuple[int, int],
) -> Image.Image:
    """選択オーバーレイの見た目位置でキャプチャする。"""
    image, scale = grab_virtual_screen()
    box = clamp_bbox(
        overlay_selection_to_image_bbox(
            bbox,
            overlay_root=overlay_root,
            overlay_size=overlay_size,
            scale=scale,
        ),
        image.size,
    )
    if box is None:
        return Image.new("RGB", (1, 1), color=(0, 0, 0))
    return image.crop(box)
