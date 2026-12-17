"""Deterministic Win32 hotkey lifecycle checks without live global hotkeys."""
import queue
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import power_plan_switcher as app


class FakeWin32:
    def __init__(self, block_registration=False, refuse_posts=False):
        self.registration_entered = threading.Event()
        self.release_registration = threading.Event()
        self.message_queue_ready = threading.Event()
        self.message_loop_entered = threading.Event()
        self.deliver_quit = threading.Event()
        self.block_registration = block_registration
        self.refuse_posts = refuse_posts
        self.register_calls = 0
        self.unregister_calls = 0
        self.post_calls = 0
        self.posts_before_queue = 0

    def PeekMessageW(self, *_args):
        self.message_queue_ready.set()
        return 0

    def RegisterHotKey(self, *_args):
        self.register_calls += 1
        self.registration_entered.set()
        if self.block_registration and not self.release_registration.wait(timeout=5):
            raise RuntimeError("Test registration gate timed out")
        return True

    def GetMessageW(self, *_args):
        self.message_loop_entered.set()
        if not self.deliver_quit.wait(timeout=5):
            raise RuntimeError("Test message-loop timeout")
        return 0

    def UnregisterHotKey(self, *_args):
        self.unregister_calls += 1
        return True

    def PostThreadMessageW(self, *_args):
        self.post_calls += 1
        if not self.message_queue_ready.is_set():
            self.posts_before_queue += 1
            return 0
        if self.refuse_posts:
            return 0
        self.deliver_quit.set()
        return 1


class HotkeyLifecycleTests(unittest.TestCase):
    def _start_fixture(self, fake):
        actions = queue.Queue()
        thread = app.HotkeyThread({"key": "F11", "ctrl": True}, "en", actions)
        kernel = SimpleNamespace(GetCurrentThreadId=lambda: 9090)
        win_dll = patch.object(app.ctypes, "WinDLL", side_effect=lambda name, **kw: fake if name == "user32" else kernel)
        win_dispatch = patch.object(app.ctypes, "windll", SimpleNamespace(user32=fake))
        win_dll.start()
        win_dispatch.start()
        self.addCleanup(win_dll.stop)
        self.addCleanup(win_dispatch.stop)
        self.addCleanup(self._cleanup_thread, thread, fake)
        return thread, actions

    @staticmethod
    def _cleanup_thread(thread, fake):
        fake.release_registration.set()
        fake.refuse_posts = False
        fake.deliver_quit.set()
        if thread.is_alive():
            thread.stop()
            thread.join(timeout=3)
        assert not thread.is_alive(), "Simulated hotkey worker leaked"

    def test_stop_before_start_prevents_registration(self):
        fake = FakeWin32()
        thread, actions = self._start_fixture(fake)
        thread.stop()
        thread.start()
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(fake.register_calls, 0)
        self.assertEqual(fake.posts_before_queue, 0)
        self.assertTrue(actions.empty())

    def test_stop_during_registration_unregisters_without_ready_event(self):
        fake = FakeWin32(block_registration=True)
        thread, actions = self._start_fixture(fake)
        thread.start()
        self.assertTrue(fake.registration_entered.wait(timeout=2))
        self.assertTrue(fake.message_queue_ready.is_set())
        thread.stop()
        fake.release_registration.set()
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(fake.unregister_calls, 1)
        self.assertEqual(fake.posts_before_queue, 0)
        self.assertTrue(actions.empty(), "Stopped hotkey must not announce late readiness")

    def test_stop_after_registration_unregisters_cleanly(self):
        fake = FakeWin32()
        thread, actions = self._start_fixture(fake)
        thread.start()
        self.assertEqual(actions.get(timeout=2)[0], "hotkey_ready")
        self.assertTrue(fake.message_loop_entered.wait(timeout=2))
        thread.stop()
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(fake.unregister_calls, 1)
        self.assertFalse(thread._registered)
        self.assertTrue(actions.empty())

    def test_blocked_old_thread_prevents_replacement_and_keeps_reference(self):
        fake = FakeWin32(block_registration=True)
        thread, _ = self._start_fixture(fake)
        thread.start()
        self.assertTrue(fake.registration_entered.wait(timeout=2))
        owner = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        owner.hotkey_thread = thread
        with self.assertRaisesRegex(RuntimeError, "Previous hotkey thread is still running"):
            owner._start_hotkey()
        self.assertIs(owner.hotkey_thread, thread)
        self.assertEqual(fake.register_calls, 1)
        fake.release_registration.set()
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        owner._stop_hotkey()
        self.assertIsNone(owner.hotkey_thread)

    def test_failed_post_never_reports_clean_stop(self):
        fake = FakeWin32(refuse_posts=True)
        thread, actions = self._start_fixture(fake)
        thread.start()
        self.assertEqual(actions.get(timeout=2)[0], "hotkey_ready")
        self.assertTrue(fake.message_loop_entered.wait(timeout=2))
        owner = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        owner.hotkey_thread = thread
        with self.assertRaisesRegex(RuntimeError, "Previous hotkey thread is still running"):
            owner._stop_hotkey()
        self.assertIs(owner.hotkey_thread, thread)
        fake.refuse_posts = False
        owner._stop_hotkey()
        self.assertIsNone(owner.hotkey_thread)
        self.assertEqual(fake.unregister_calls, 1)


if __name__ == "__main__":
    unittest.main()
