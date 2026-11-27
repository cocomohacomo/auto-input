"""画像マッチエンジンファクトリ（OpenCV 固定）。"""

from __future__ import annotations

_ENGINE_CACHE: dict[str, object] = {}
ENGINE_NAME = "opencv"


def is_opencv_available() -> bool:
    """OpenCV が利用可能か。"""
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
    except ImportError:
        return False
    return True


def resolve_engine_name(name: str) -> str:
    """常に opencv を返す。"""
    return ENGINE_NAME


def default_engine_name() -> str:
    """既定の画像マッチエンジン名。"""
    return ENGINE_NAME


def get_image_match_engine(name: str = ENGINE_NAME):
    """OpenCV 画像マッチエンジンを返す。"""
    key = resolve_engine_name(name)
    if key in _ENGINE_CACHE:
        return _ENGINE_CACHE[key]
    if not is_opencv_available():
        raise ImportError("opencv-python-headless が必要です")
    from src.infra.image_match.opencv_engine import OpenCVImageMatchEngine

    engine = OpenCVImageMatchEngine()
    _ENGINE_CACHE[key] = engine
    return engine
