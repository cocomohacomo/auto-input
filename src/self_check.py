"""exe の中で主要な部品が動くかを確かめる（Auto-Input.exe --self-check）。

PyInstaller の版と numpy などの組み合わせが合わないと、ビルドは成功しても起動時に import で落ちる
（PyInstaller 6.11.1 と numpy 2.4 で発生）。画面は開かずに各部品を少しずつ動かし、終了コードで知らせる。
"""

from __future__ import annotations

import sys
import traceback
from collections.abc import Callable


def _numpy() -> None:
    import numpy

    numpy.fft.rfft2(numpy.zeros((4, 4)))


def _images() -> None:
    from PIL import Image

    from src.infra.image_codec import decode_png, encode_png

    if decode_png(encode_png(Image.new("RGB", (8, 8)))).size != (8, 8):
        raise RuntimeError("画像の保存と読み込みが一致しません")


def _image_match() -> None:
    from PIL import Image

    from src.infra.image_match.ncc_engine import ImageMatchEngine

    screen = Image.new("RGB", (120, 90), (255, 255, 255))
    screen.paste(Image.new("RGB", (20, 20), (0, 0, 0)), (40, 30))
    found = ImageMatchEngine().locate(screen.crop((35, 25, 65, 55)), screen, confidence=0.8)
    if (found.x, found.y) != (35, 25):
        raise RuntimeError(f"画像マッチの位置が違います: {found}")


def _data_files() -> None:
    import tempfile
    from pathlib import Path

    from src.services.data_reader import read_data, write_sample_test_data

    with tempfile.TemporaryDirectory() as tmp:
        write_sample_test_data(tmp)
        for path in sorted(Path(tmp).iterdir()):
            read_data(path)


def _gui_modules() -> None:
    import importlib

    # どれも main.py などから普通に import されるので exe に入る。ここでは読み込めるかだけ確かめる。
    for name in ("tksheet", "src.app_controller", "src.gui.app"):
        importlib.import_module(name)


CHECKS: tuple[tuple[str, Callable[[], None]], ...] = (
    ("numpy", _numpy),
    ("画像の保存・読み込み（Pillow）", _images),
    ("画像マッチ", _image_match),
    ("Excel / CSV の読み込み", _data_files),
    ("画面の部品", _gui_modules),
)


def run_self_check() -> int:
    """各部品を動かし、すべて動けば 0、どれかが失敗したら 1。結果は標準エラーへ（あれば）。"""
    failed = 0
    lines: list[str] = []
    for name, check in CHECKS:
        try:
            check()
            lines.append(f"OK   {name}")
        except Exception:  # noqa: BLE001 - どの部品で何が起きたかを全部出す
            failed += 1
            lines.append(f"FAIL {name}\n{traceback.format_exc()}")
    # exe（ウィンドウ版）には標準エラーが無いことがある。
    if sys.stderr is not None:
        print("\n".join(lines), file=sys.stderr)
    return 1 if failed else 0
