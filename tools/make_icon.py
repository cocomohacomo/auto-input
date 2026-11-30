"""アプリのアイコン（assets/app.ico・assets/app.png）を作る。

    python tools/make_icon.py

図柄: 青い角丸の四角に、白いキー（キーボードのキー）と、自動で進むことを表すオレンジの ▶。
小さいサイズ（24px 以下）は文字を省き、形だけにして潰れないようにする。
各サイズを 4 倍で描いてから縮小する（輪郭をなめらかにする）。
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
SCALE = 4

BG_TOP = (37, 99, 235)  # 青
BG_BOTTOM = (14, 64, 160)
KEY = (255, 255, 255)
KEY_SHADE = (203, 213, 225)
PLAY = (249, 115, 22)  # オレンジ
INK = (30, 58, 138)


def _font(size: int) -> ImageFont.ImageFont:
    for name in ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _gradient(size: int) -> Image.Image:
    image = Image.new("RGB", (size, size))
    draw = ImageDraw.Draw(image)
    for y in range(size):
        t = y / max(1, size - 1)
        color = tuple(round(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOTTOM))
        draw.line([(0, y), (size, y)], fill=color)
    return image


def render(size: int) -> Image.Image:
    """size×size のアイコン 1 枚。"""
    big = size * SCALE
    simple = size <= 24
    canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))

    # 背景: 角丸の四角（小さいサイズは余白を詰める）
    margin = round(big * (0.02 if simple else 0.04))
    radius = round(big * 0.22)
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle([margin, margin, big - margin - 1, big - margin - 1], radius, fill=255)
    canvas.paste(_gradient(big), (0, 0), mask)
    draw = ImageDraw.Draw(canvas)

    # キー（下側に影を付けて押せるキーに見せる）
    left, top = big * 0.17, big * 0.18
    right, bottom = big * 0.70, big * 0.70
    key_radius = round(big * 0.09)
    shade = round(big * 0.05)
    draw.rounded_rectangle([left, top + shade, right, bottom + shade], key_radius, fill=KEY_SHADE)
    draw.rounded_rectangle([left, top, right, bottom], key_radius, fill=KEY)
    if not simple:
        font = _font(round(big * 0.34))
        text = "A"
        box = draw.textbbox((0, 0), text, font=font)
        tw, th = box[2] - box[0], box[3] - box[1]
        draw.text(((left + right - tw) / 2 - box[0], (top + bottom - th) / 2 - box[1]), text, font=font, fill=INK)

    # ▶（右下。白い縁で背景・キーから浮かせる）
    cx, cy = big * 0.70, big * 0.70
    r = big * (0.24 if simple else 0.20)
    triangle = [(cx - r * 0.75, cy - r), (cx - r * 0.75, cy + r), (cx + r * 1.0, cy)]
    draw.polygon(triangle, fill=PLAY, outline=KEY, width=max(SCALE, round(big * 0.03)))

    return canvas.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    images = [render(size) for size in ICO_SIZES]
    images[-1].save(
        ASSETS / "app.ico",
        format="ICO",
        sizes=[(size, size) for size in ICO_SIZES],
        append_images=images[:-1],
    )
    images[-1].save(ASSETS / "app.png", format="PNG")
    # Tk の iconphoto 用に、タイトルバー・タスクバーでよく使う大きさも書き出す
    render(32).save(ASSETS / "app_32.png", format="PNG")
    print("wrote", ASSETS / "app.ico", ASSETS / "app.png")


if __name__ == "__main__":
    main()
