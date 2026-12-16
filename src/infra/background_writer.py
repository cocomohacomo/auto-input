"""ファイルの書き込みを、画面を止めないよう 1 本の裏スレッドで順に行う。

config.json は編集のたびに保存する。保存先が共有フォルダや同期フォルダで、
ウイルス対策のスキャンも入ると 1 回の書き込みに数秒かかることがあり、
画面スレッドで書くとその間アプリが固まる。

- submit: 書き込みを頼んですぐ戻る。まだ書いていない依頼は最新の 1 件だけ残す
  （連続して編集しても、書くのは最後の内容 1 回）。
- write_now: 頼んだ内容が書き終わるまで待ち、失敗なら OSError を出す
  （終了時の保存・シナリオの取り込みなど、結果を確かめたいとき）。
  裏で待っている依頼より後に書くので、古い内容で上書きされない。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from src.infra.app_log import write_exception


class BackgroundWriter:
    """1 つのファイルへの書き込みを裏スレッドでまとめて行う。"""

    def __init__(
        self,
        write: Callable[[Path, str], None],
        *,
        on_error: Callable[[OSError], None] | None = None,
        on_success: Callable[[], None] | None = None,
        name: str = "background-writer",
    ) -> None:
        self._write = write
        self._on_error = on_error
        self._on_success = on_success
        self._name = name
        self._cond = threading.Condition()
        self._pending: tuple[int, Path, str] | None = None
        self._last_gen = 0
        self._done_gen = 0
        # 書き終えた依頼番号 → 失敗した例外（成功は None）。待っている呼び出し元が読む。
        self._outcomes: dict[int, OSError | None] = {}
        # write_now で結果を待っている依頼番号（裏の失敗通知と二重に知らせない）。
        self._waiting: set[int] = set()
        self._busy = False
        self._thread: threading.Thread | None = None

    def submit(self, path: Path, text: str) -> int:
        """書き込みを頼み、待たずに戻る。依頼番号を返す。"""
        with self._cond:
            self._last_gen += 1
            gen = self._last_gen
            self._pending = (gen, path, text)
            self._ensure_thread()
            self._cond.notify_all()
            return gen

    def write_now(self, path: Path, text: str, timeout: float | None = None) -> None:
        """書き終わるまで待つ。失敗は OSError、時間切れは TimeoutError。"""
        with self._cond:
            self._last_gen += 1
            gen = self._last_gen
            self._pending = (gen, path, text)
            self._waiting.add(gen)
            self._ensure_thread()
            self._cond.notify_all()
            try:
                if not self._cond.wait_for(lambda: self._done_gen >= gen, timeout):
                    raise TimeoutError(f"{path} の保存が終わりませんでした。")
                error = self._outcome_for(gen)
            finally:
                self._waiting.discard(gen)
        if error is not None:
            raise error

    def flush(self, timeout: float | None = None) -> bool:
        """頼んだ書き込みがすべて終わるまで待つ。終われば True。"""
        with self._cond:
            return self._cond.wait_for(
                lambda: self._pending is None and not self._busy,
                timeout,
            )

    @property
    def idle(self) -> bool:
        """書き込み中・待ちの依頼が無ければ True。"""
        with self._cond:
            return self._pending is None and not self._busy

    def _outcome_for(self, gen: int) -> OSError | None:
        """gen を含む書き込み（gen 以上で最初に書いたもの）の結果。"""
        covering = min(done for done in self._outcomes if done >= gen)
        return self._outcomes[covering]

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._pending is not None)
                assert self._pending is not None
                gen, path, text = self._pending
                self._pending = None
                self._busy = True
            error: OSError | None = None
            try:
                self._write(path, text)
            except OSError as exc:
                error = exc
            except Exception as exc:  # 想定外でも裏スレッドを止めず、失敗として知らせる。
                write_exception("error", f"{self._name}.write_failed", exc, with_traceback=True)
                error = OSError(f"{type(exc).__name__}: {exc}")
            with self._cond:
                first_covered = self._done_gen + 1
                self._done_gen = gen
                self._outcomes[gen] = error
                # 待っている人が読み終えたら不要なので、古い結果は捨てる。
                oldest_waiting = min(self._waiting, default=gen)
                for done in [d for d in self._outcomes if d < oldest_waiting and d != gen]:
                    del self._outcomes[done]
                waited = any(first_covered <= w <= gen for w in self._waiting)
                # write_now の待ちはここで起こす。flush の待ちは、結果の通知を終えてから起こす。
                self._cond.notify_all()
            callback: Callable[[], None] | None = None
            if error is None:
                callback = self._on_success
            elif not waited and self._on_error is not None:
                on_error = self._on_error
                callback = lambda: on_error(error)  # noqa: E731
            if callback is not None:
                try:
                    callback()
                except Exception as exc:
                    write_exception("error", f"{self._name}.callback_failed", exc, with_traceback=True)
            with self._cond:
                self._busy = False
                self._cond.notify_all()
