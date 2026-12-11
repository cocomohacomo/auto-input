"""画像マッチクリック実行。"""

from __future__ import annotations

import os
import time
from collections.abc import Callable

from PIL import Image

from src.domain.image_template import ImageTemplate
from src.domain.nav_parse import image_token_parts, image_token_skip_on_miss
from src.infra import win_keyboard
from src.infra.app_log import write_exception
from src.infra.debug_log import debug_log
from src.infra.dpi_context import physical_screen
from src.infra.image_codec import ImageDataError, decode_png
from src.infra.image_match.result import (
    ImageMatchError,
    ImageMatchNotFound,
    ImageMatchTimeout,
)
from src.infra.image_match.win32_capture import (
    clamp_bbox,
    grab_virtual_screen,
    mask_boxes,
    match_click_screen_xy,
    virtual_screen_rect,
)
from src.infra.image_match.ncc_engine import get_image_match_engine
from src.infra.image_match.runner import (
    ImageMatchBusy,
    locate_timeout_for,
    run_locate,
)
from src.paths import data_dir


class ImageClickBlocked(Exception):
    """クリック位置に Auto-Input 自身の画面があるため、クリックしなかった。"""


IMAGE_CLICK_BLOCKED = (
    "クリック位置に Auto-Input の画面が重なっているため停止しました。"
    "Auto-Input を入力先と重ならない位置へ移してください。"
)


def _own_window_boxes(scale) -> list[tuple[int, int, int, int]]:
    """スクリーンショット上の、Auto-Input 自身のウィンドウの範囲。"""
    from src.infra import win_window

    try:
        rects = win_window.own_process_window_rects()
    except Exception as exc:  # 取得できなくても検索は続ける
        write_exception("warning", "image_click.own_rects_failed", exc)
        return []
    return [scale.screen_to_image_bbox(rect) for rect in rects]


class ImageMatchInterrupted(Exception):
    """画像マッチ処理の中断。"""


def _sleep_interruptible(
    seconds: float,
    abort_check: Callable[[], None] | None,
) -> None:
    """短い待機中も中断可能にする。"""
    remaining = max(0.0, seconds)
    while remaining > 0:
        if abort_check is not None:
            abort_check()
        step = min(0.05, remaining)
        time.sleep(step)
        remaining -= step


def _keep_error(last: Exception | None, new: ImageMatchError) -> ImageMatchError | Exception:
    """最後に知らせる理由を選ぶ。照合の結果（見つからない・曖昧）を、待ち・時間切れより優先する。"""
    if last is None or isinstance(last, (ImageMatchBusy, ImageMatchTimeout)):
        return new
    if isinstance(new, (ImageMatchBusy, ImageMatchTimeout)):
        return last
    return new


def _resolve_image_token(
    token: str,
    *,
    templates: dict[str, ImageTemplate],
    default_timeout_ms: int,
) -> tuple[ImageTemplate, Image.Image, float, int, str, int, int]:
    (
        template_id,
        confidence,
        timeout_ms,
        click,
        offset_x,
        offset_y,
        _skip_on_miss,
    ) = image_token_parts(token)
    item = templates.get(template_id)
    if item is None:
        raise ImageMatchError(f"未登録の画像 ID: {template_id}")
    if confidence is None:
        confidence = item.default_confidence
    if timeout_ms is None:
        timeout_ms = default_timeout_ms
    try:
        template_image = decode_png(item.data)
    except ImageDataError as exc:
        raise ImageMatchError(f"画像 ID {template_id} のデータを読めません: {exc}") from exc
    return item, template_image, confidence, timeout_ms, click, offset_x, offset_y


def _close_image(image: Image.Image | None) -> None:
    """画面コピーを手放す。閉じ損ねても検索は続ける。"""
    if image is None:
        return
    try:
        image.close()
    except Exception as exc:
        debug_log(
            "image_click.image_close_failed",
            error=repr(exc),
        )


def _search_rect(
    window_rect: tuple[int, int, int, int],
    *,
    target_hwnd: int | None,
    full_desktop: bool,
) -> tuple[int, int, int, int]:
    """スクリーンショットと同じ座標系の検索範囲。"""
    if full_desktop:
        return virtual_screen_rect()
    if target_hwnd:
        from src.infra.win_window import get_window_rect

        current = get_window_rect(target_hwnd)
        if current[2] > current[0] and current[3] > current[1]:
            return current
    return window_rect


def locate_image_token(
    token: str,
    *,
    templates: dict[str, ImageTemplate],
    window_rect: tuple[int, int, int, int],
    default_timeout_ms: int = 3000,
    abort_check: Callable[[], None] | None = None,
    target_hwnd: int | None = None,
    full_desktop: bool = False,
) -> tuple[int, int, str]:
    """画像トークンの一致位置を返す。(x, y, template_id)"""
    with physical_screen():
        return _locate_image_token(
            token,
            templates=templates,
            window_rect=window_rect,
            default_timeout_ms=default_timeout_ms,
            abort_check=abort_check,
            target_hwnd=target_hwnd,
            full_desktop=full_desktop,
        )


def _locate_image_token(
    token: str,
    *,
    templates: dict[str, ImageTemplate],
    window_rect: tuple[int, int, int, int],
    default_timeout_ms: int,
    abort_check: Callable[[], None] | None,
    target_hwnd: int | None,
    full_desktop: bool,
) -> tuple[int, int, str]:
    """physical_screen の中で一致位置を決める。"""
    item, template_image, confidence, timeout_ms, _, offset_x, offset_y = (
        _resolve_image_token(
            token,
            templates=templates,
            default_timeout_ms=default_timeout_ms,
        )
    )
    engine = get_image_match_engine()
    deadline = time.monotonic() + timeout_ms / 1000.0
    last_error: Exception | None = None
    screen: Image.Image | None = None
    grab_image: Image.Image | None = None
    searched = False
    try:
        # 待ち時間 0（[WaitImageGone] の確認など）でも、少なくとも 1 回は画面を調べる。
        while not searched or time.monotonic() <= deadline:
            if abort_check is not None:
                abort_check()
            _close_image(screen)
            _close_image(grab_image)
            screen = None
            grab_image = None
            grab_image, scale = grab_virtual_screen()
            # 最前面固定の Auto-Input が重なっていても、自分の画面には一致させない。
            grab_image = mask_boxes(grab_image, _own_window_boxes(scale))
            search_rect = _search_rect(
                window_rect,
                target_hwnd=target_hwnd,
                full_desktop=full_desktop,
            )
            region_box = clamp_bbox(
                scale.screen_to_image_bbox(search_rect),
                grab_image.size,
            )
            if region_box is None:
                searched = True
                last_error = _keep_error(last_error, ImageMatchError("検索範囲が画面外です"))
                _sleep_interruptible(0.15, abort_check)
                continue
            screen = grab_image.crop(region_box)
            searched = True
            try:
                # 照合 1 回の上限は待ち時間で削らない。待ち時間の終わり際に始めた照合も最後まで
                # 調べ、「見つかりません（最高一致度）」で知らせる（削ると時間切れの文言になる）。
                match = run_locate(
                    engine,
                    template_image,
                    screen,
                    confidence=confidence,
                    abort_check=abort_check,
                    timeout_sec=locate_timeout_for(screen.size),
                )
                tw = match.template_width or template_image.width
                th = match.template_height or template_image.height
                click_x, click_y = match_click_screen_xy(
                    scale=scale,
                    region_box=region_box,
                    match_x=match.x,
                    match_y=match.y,
                    template_width=tw,
                    template_height=th,
                    offset_x=offset_x,
                    offset_y=offset_y,
                )
                return click_x, click_y, item.template_id
            except ImageMatchBusy as exc:
                # 先の照合（時間切れで中断を頼んだもの）が終わるのを待ってから再検索する。
                last_error = _keep_error(last_error, exc)
                _sleep_interruptible(0.05, abort_check)
            except ImageMatchError as exc:
                last_error = _keep_error(last_error, exc)
                _sleep_interruptible(0.15, abort_check)
        message = str(last_error) if last_error else "画像が見つかりません"
        if os.environ.get("AUTO_INPUT_IMAGE_DEBUG", "").strip() == "1":
            try:
                out_dir = data_dir() / "debug"
                out_dir.mkdir(parents=True, exist_ok=True)
                template_path = out_dir / f"template_{item.template_id}.png"
                screen_path = out_dir / f"screen_{item.template_id}.png"
                template_image.save(template_path)
                if screen is not None:
                    screen.save(screen_path)
                message = (
                    f"{message}\n"
                    f"debug: {template_path.name}, {screen_path.name}"
                )
            except OSError as exc:
                debug_log(
                    "image_click.debug_image_save_failed",
                    error=repr(exc),
                    template_id=item.template_id,
                )
        if isinstance(
            last_error,
            (ImageMatchBusy, ImageMatchTimeout, ImageMatchNotFound),
        ):
            # 呼び出し側が busy / timeout / 未検出を区別できるよう種類を保つ。
            raise type(last_error)(message)
        raise ImageMatchError(message)
    finally:
        _close_image(screen)
        _close_image(grab_image)
        _close_image(template_image)


def wait_image_token(
    token: str,
    *,
    templates: dict[str, ImageTemplate],
    window_rect: tuple[int, int, int, int],
    default_timeout_ms: int = 3000,
    abort_check: Callable[[], None] | None = None,
    target_hwnd: int | None = None,
    full_desktop: bool = False,
) -> str | None:
    """waitimage: で出現を待つ。不一致スキップ時は None。"""
    try:
        _, _, template_id = locate_image_token(
            token,
            templates=templates,
            window_rect=window_rect,
            default_timeout_ms=default_timeout_ms,
            abort_check=abort_check,
            target_hwnd=target_hwnd,
            full_desktop=full_desktop,
        )
    except ImageMatchNotFound:
        if image_token_skip_on_miss(token):
            return None
        raise
    return template_id


def press_image_token(
    token: str,
    *,
    templates: dict[str, ImageTemplate],
    window_rect: tuple[int, int, int, int],
    default_timeout_ms: int = 3000,
    abort_check: Callable[[], None] | None = None,
    target_hwnd: int | None = None,
    full_desktop: bool = False,
) -> str | None:
    """image: を実行する。不一致スキップ時は None。"""
    (
        _template_id,
        _confidence,
        _timeout_ms,
        click,
        _offset_x,
        _offset_y,
        _skip_on_miss,
    ) = image_token_parts(token)
    try:
        with physical_screen():
            click_x, click_y, template_id = _locate_image_token(
                token,
                templates=templates,
                window_rect=window_rect,
                default_timeout_ms=default_timeout_ms,
                abort_check=abort_check,
                target_hwnd=target_hwnd,
                full_desktop=full_desktop,
            )
            button = "right" if click == "right" else "left"
            double = click == "double"
            from src.infra import win_window

            if win_window.is_own_process_window_at(click_x, click_y):
                # Auto-Input のボタンやグリッドを押してしまわないよう、クリックしない。
                raise ImageClickBlocked(IMAGE_CLICK_BLOCKED)
            win_keyboard.click_at(
                click_x,
                click_y,
                button=button,
                double=double,
            )
    except ImageMatchNotFound:
        if image_token_skip_on_miss(token):
            return None
        raise
    return template_id
