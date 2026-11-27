"""開始ホットキー監視の停止（Q-19）のテスト。

監視スレッドのメッセージループを模擬して、実際のスレッドで確かめる。
"""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.domain.trigger_parse import parse_hotkey
from src.infra import hotkey_listener as module
from src.infra.hotkey_listener import HotkeyListener
from src.messages import HOTKEY_PREVIOUS_STILL_RUNNING, HOTKEY_REGISTER_FAILED


class FakeLoop:
    """GetMessageW / PostThreadMessageW / UnregisterHotKey の模擬。"""

    def __init__(self, *, obey_quit: bool = True, failed_posts: int = 0) -> None:
        self.quit = threading.Event()
        self.release = threading.Event()
        self.obey_quit = obey_quit
        self.failed_posts = failed_posts
        self.posts = 0
        self.unregister_threads: list[str] = []

    def get_message(self, *_args: object) -> int:
        while True:
            if self.release.is_set():
                return 0
            if self.obey_quit and self.quit.wait(0.01):
                return 0  # WM_QUIT
            if not self.obey_quit:
                self.release.wait(0.01)

    def post(self, *_args: object) -> int:
        self.posts += 1
        if self.posts <= self.failed_posts:
            return 0  # キューがまだ無いなどで届かない
        self.quit.set()
        return 1

    def unregister(self, *_args: object) -> int:
        self.unregister_threads.append(threading.current_thread().name)
        return 1


class _Case(unittest.TestCase):
    def run_listener(self, loop: FakeLoop, callback=lambda: None) -> HotkeyListener:
        patches = [
            patch.object(module.user32, "GetMessageW", side_effect=loop.get_message),
            patch.object(module.user32, "PostThreadMessageW", side_effect=loop.post),
            patch.object(module.user32, "UnregisterHotKey", side_effect=loop.unregister),
            patch.object(module.user32, "RegisterHotKey", return_value=1),
            patch.object(module.user32, "PeekMessageW", return_value=0),
            patch("src.infra.hotkey_listener.install_hook", return_value=True),
            patch("src.infra.hotkey_listener.uninstall_hook"),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        listener = HotkeyListener(parse_hotkey("Ctrl+Shift+I"), callback)
        self.assertTrue(listener.start())
        self.addCleanup(loop.release.set)
        return listener


class TestStop(_Case):
    def test_stops_and_unregisters_on_listener_thread_only(self) -> None:
        loop = FakeLoop()
        listener = self.run_listener(loop)
        main = threading.current_thread().name
        self.assertTrue(listener.stop())
        self.assertFalse(listener.is_running)
        self.assertTrue(loop.unregister_threads)
        self.assertNotIn(main, loop.unregister_threads)

    def test_retries_quit_until_delivered(self) -> None:
        loop = FakeLoop(failed_posts=2)
        listener = self.run_listener(loop)
        self.assertTrue(listener.stop())
        self.assertGreaterEqual(loop.posts, 3)

    def test_stuck_thread_is_reported_and_ignored(self) -> None:
        fired: list[bool] = []
        loop = FakeLoop(obey_quit=False)
        listener = self.run_listener(loop, callback=lambda: fired.append(True))
        main = threading.current_thread().name
        self.assertFalse(listener.stop(timeout=0.2))
        self.assertTrue(listener.is_running)
        self.assertTrue(listener.is_abandoned)
        # 以前は呼び出し元のスレッドから UnregisterHotKey していた（解除されない）。
        self.assertNotIn(main, loop.unregister_threads)
        # 止めたあとに届いたホットキーでは実行しない（二重起動の防止）。
        listener._dispatch_hotkey()
        self.assertEqual(fired, [])
        # スレッドが後で終われば、もう一度 stop() で片付く。
        loop.release.set()
        self.assertTrue(listener.stop())
        self.assertFalse(listener.is_running)

    def test_stop_from_listener_thread_does_not_raise(self) -> None:
        loop = FakeLoop()
        result: list[object] = []
        holder: list[HotkeyListener] = []

        def callback() -> None:
            try:
                result.append(holder[0].stop())
            except Exception as exc:  # pragma: no cover - 失敗時の記録
                result.append(exc)

        listener = self.run_listener(loop, callback=callback)
        holder.append(listener)
        # コールバックが監視スレッド上で動く場合を、current_thread を合わせて再現する
        # （以前は自分自身を join しようとして RuntimeError になった）。
        with patch("threading.current_thread", return_value=listener._thread):
            listener._dispatch_hotkey()
        self.assertEqual(result, [True])
        listener._thread.join(2)
        self.assertFalse(listener.is_running)

    def test_stop_without_start(self) -> None:
        listener = HotkeyListener(parse_hotkey("Ctrl+Shift+I"), lambda: None)
        self.assertTrue(listener.stop())


class FakeListener:
    """コントローラ側の扱いを見るための監視の代役。"""

    def __init__(self, *, running: bool, stops: bool, starts: bool = True) -> None:
        self.is_running = running
        self.stops = stops
        self.starts = starts
        self.stop_calls = 0

    def stop(self, timeout: float = 2.0) -> bool:
        self.stop_calls += 1
        if self.stops:
            self.is_running = False
        return self.stops

    def start(self) -> bool:
        return self.starts


class TestControllerRestart(unittest.TestCase):
    def setUp(self) -> None:
        from src.infra import setting_store

        setting_store.reset_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.patcher = patch(
            "src.infra.setting_store.config_path",
            return_value=Path(self.tmp.name) / "config.json",
        )
        self.patcher.start()
        from src.app_controller import AppController

        self.controller = AppController()
        self.controller.state.is_trigger_armed = True

    def tearDown(self) -> None:
        from src.infra import setting_store

        self.patcher.stop()
        setting_store.reset_cache()
        self.tmp.cleanup()

    def test_stuck_previous_listener_is_kept_and_reported(self) -> None:
        stuck = FakeListener(running=True, stops=False)
        self.controller._hotkey_listener = stuck  # type: ignore[assignment]
        new_listener = FakeListener(running=False, stops=True, starts=False)
        with patch("src.controller.run_control.HotkeyListener", return_value=new_listener):
            error = self.controller._restart_hotkey_listener()
        self.assertEqual(error, HOTKEY_PREVIOUS_STILL_RUNNING)
        self.assertIn(stuck, self.controller._stale_hotkey_listeners)

        # 古い監視が終われば、次の再登録で片付き、通常のエラー文に戻る。
        stuck.stops = True
        with patch("src.controller.run_control.HotkeyListener", return_value=new_listener):
            error = self.controller._restart_hotkey_listener()
        self.assertEqual(error, HOTKEY_REGISTER_FAILED)
        self.assertEqual(self.controller._stale_hotkey_listeners, [])

    def test_clean_restart(self) -> None:
        old = FakeListener(running=True, stops=True)
        self.controller._hotkey_listener = old  # type: ignore[assignment]
        new_listener = FakeListener(running=False, stops=True, starts=True)
        with patch("src.controller.run_control.HotkeyListener", return_value=new_listener):
            self.assertIsNone(self.controller._restart_hotkey_listener())
        self.assertEqual(self.controller._stale_hotkey_listeners, [])
        self.assertEqual(old.stop_calls, 1)

    def test_shutdown_retries_stale_listeners(self) -> None:
        stale = FakeListener(running=True, stops=True)
        self.controller._stale_hotkey_listeners.append(stale)  # type: ignore[arg-type]
        self.controller._hotkey_listener = MagicMock()
        self.controller.shutdown(skip_save=True)
        self.assertEqual(stale.stop_calls, 1)
        self.assertEqual(self.controller._stale_hotkey_listeners, [])


if __name__ == "__main__":
    unittest.main()
