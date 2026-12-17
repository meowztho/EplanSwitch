"""Windows hotkey and tray dispatch contract tests without powercfg mutations."""
import ctypes
import queue
import tkinter as tk
import unittest
from ctypes import wintypes
from unittest.mock import patch

import power_plan_switcher as app


class WindowsControlsTests(unittest.TestCase):
    def test_hotkey_registers_and_dispatches_windows_message(self):
        actions = queue.Queue()
        combo = {"key": "F11", "ctrl": True, "alt": True, "shift": True, "win": False}
        thread = app.HotkeyThread(combo, "de", actions)
        try:
            thread.start()
            name, detail = actions.get(timeout=4)
            self.assertEqual(name, "hotkey_ready", detail)
            self.assertTrue(thread._registered)
            self.assertIsNotNone(thread.thread_id)
            sent = ctypes.windll.user32.PostThreadMessageW(
                wintypes.DWORD(thread.thread_id), app.WM_HOTKEY, 1, 0
            )
            self.assertNotEqual(sent, 0, "Windows did not dispatch WM_HOTKEY")
            self.assertEqual(actions.get(timeout=4), ("toggle", None))
        finally:
            thread.stop()
            thread.join(timeout=4)
        self.assertFalse(thread.is_alive())
        self.assertFalse(thread._registered)

    def test_tray_actions_queue_intents_without_applying_power(self):
        instance = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        instance.action_queue = queue.Queue()
        instance._tray_toggle(None, None)
        instance._tray_edit_config(None, None)
        instance._tray_reload_config(None, None)
        instance._tray_open_folder(None, None)
        instance._profile_menu_action("summer")(None, None)
        self.assertEqual(
            [instance.action_queue.get_nowait() for _ in range(5)],
            [
                ("toggle", None), ("edit_config", None), ("reload_config", True),
                ("open_folder", None), ("apply_profile", "summer"),
            ],
        )


    def test_win32_hotkey_conflict_then_reacquire(self):
        """Real Win32: another owner must be rejected; release permits reacquire."""
        combo = {"key": "F24", "ctrl": True, "alt": True, "shift": True, "win": False}
        started = []

        def register():
            actions = queue.Queue()
            worker = app.HotkeyThread(combo, "en", actions)
            started.append(worker)
            worker.start()
            return worker, actions.get(timeout=4)

        def stop(worker):
            worker.stop()
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
            self.assertFalse(worker._registered)

        try:
            first, result = register()
            self.assertEqual(result[0], "hotkey_ready", result)
            duplicate, result = register()
            self.assertEqual(result[0], "hotkey_error", result)
            stop(duplicate)
            stop(first)
            for _ in range(3):
                worker, result = register()
                self.assertEqual(result[0], "hotkey_ready", result)
                stop(worker)
        finally:
            for worker in started:
                if worker.is_alive():
                    worker.stop()
                    worker.join(timeout=3)

    def test_real_reload_replaces_hotkey_and_rolls_back_after_late_failure(self):
        """Real Tk + real Win32 hotkeys; configuration/registry effects isolated."""
        root = tk.Tk()
        root.withdraw()
        instance = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        instance.root = root
        instance.config = app.deep_copy_json(app.DEFAULT_CONFIG)
        instance.config["app"]["hotkey"] = {
            "key": "F24", "ctrl": True, "alt": True, "shift": True, "win": False
        }
        instance.config["app"]["dynamic_switch"]["mode"] = "disabled"
        instance.action_queue = queue.Queue()
        instance.hotkey_thread = None
        instance.tray_icon = None
        instance.dynamic_after_id = None
        instance.last_applied_profile_id = None
        instance.last_applied_plan_guid = None
        instance.last_apply_status = None
        instance._reset_dynamic_state = lambda: None
        instance._restore_runtime_profile_state = lambda **_kw: None
        loaded = app.deep_copy_json(instance.config)
        loaded["app"]["language"] = "en"

        try:
            with patch.object(app, "load_or_create_config", return_value=loaded), \
                 patch.object(app, "is_autostart_enabled", return_value=False):
                self.assertTrue(instance.reload_config(show_confirmation=False))
                first = instance.hotkey_thread
                self.assertEqual(instance.action_queue.get(timeout=4)[0], "hotkey_ready")

                self.assertTrue(instance.reload_config(show_confirmation=False))
                second = instance.hotkey_thread
                self.assertEqual(instance.action_queue.get(timeout=4)[0], "hotkey_ready")
                self.assertIsNot(second, first)
                self.assertFalse(first.is_alive())
                self.assertFalse(first._registered)

                previous = instance.config
                def restore_failure():
                    raise OSError("fixture: runtime state unavailable")

                instance._restore_runtime_profile_state = restore_failure
                self.assertFalse(instance.reload_config(show_confirmation=False))
                self.assertIs(instance.config, previous)
                self.assertFalse(second.is_alive())
                self.assertFalse(second._registered)
                self.assertTrue(instance.hotkey_thread.is_alive())
                instance._stop_hotkey()
                self.assertIsNone(instance.hotkey_thread)
        finally:
            if instance.hotkey_thread is not None:
                instance._stop_hotkey()
            root.destroy()


if __name__ == "__main__":
    unittest.main()
