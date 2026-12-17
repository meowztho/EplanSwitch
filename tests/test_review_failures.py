"""Reviewer cba8c2e follow-ups, isolated from productive config/registry/powercfg."""
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power_plan_switcher as app
import test_editor_ui


class ReviewFollowupTests(unittest.TestCase):
    def test_save_reports_disk_commit_but_failed_activation_without_success(self):
        fixture = test_editor_ui.EditorTests("test_editor_window_fit_to_screen")
        fixture.setUp()
        try:
            editor = fixture.editor
            editor.variables["hotkey.key"].set("F11")
            editor.app.reload_config = MagicMock(return_value=False)
            with tempfile.TemporaryDirectory(prefix="eplan-reload-failure-") as folder:
                target = Path(folder) / "config.json"
                with patch.object(app, "CONFIG_PATH", target), \
                     patch.object(app.messagebox, "showinfo") as info, \
                     patch.object(app.messagebox, "showerror") as error:
                    editor.save()
                    stored = app.json.loads(target.read_text(encoding="utf-8"))
                self.assertEqual(stored["app"]["hotkey"]["key"], "F11")
                info.assert_not_called()
                error.assert_called_once()
                self.assertTrue(editor.window.winfo_exists())
                self.assertIn("gespeichert", error.call_args.args[1].lower())
        finally:
            fixture.tearDown()

    def test_reviewer_probe_b_full_save_and_reload_path(self):
        fixture = test_editor_ui.EditorTests("test_editor_window_fit_to_screen")
        fixture.setUp()
        try:
            editor = fixture.editor
            editor.variables["hotkey.key"].set("F11")
            running = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
            running.config = app.deep_copy_json(fixture.cfg)
            running.root = MagicMock()
            editor.app.reload_config = lambda **kw: running.reload_config(**kw)
            with tempfile.TemporaryDirectory(prefix="eplan-review-b-recheck-") as folder:
                target = Path(folder) / "config.json"
                with patch.object(app, "CONFIG_PATH", target), \
                     patch.object(app, "load_or_create_config", side_effect=ValueError("invalid reread")), \
                     patch.object(app.messagebox, "showinfo") as info, \
                     patch.object(app.messagebox, "showerror") as error:
                    editor.save()
                    disk_hotkey = app.json.loads(target.read_text(encoding="utf-8"))["app"]["hotkey"]["key"]
                self.assertEqual(disk_hotkey, "F11")
                self.assertEqual(running.config["app"]["hotkey"]["key"], "F12")
                info.assert_not_called()
                error.assert_called_once()
                self.assertTrue(editor.window.winfo_exists())
        finally:
            fixture.tearDown()

    def test_registry_query_failure_not_interpreted_as_disabled(self):
        with patch.object(app.winreg, "OpenKey", side_effect=OSError("access denied")):
            with self.assertRaises(OSError):
                app.is_autostart_enabled()

    def test_registry_absent_is_disabled(self):
        with patch.object(app.winreg, "OpenKey", side_effect=FileNotFoundError()):
            self.assertFalse(app.is_autostart_enabled())

    def test_failed_registry_read_aborts_save_before_persistence(self):
        fixture = test_editor_ui.EditorTests("test_editor_window_fit_to_screen")
        fixture.setUp()
        try:
            e = fixture.editor
            e.variables["autostart"].set(False)
            with patch.object(app, "is_autostart_enabled", side_effect=OSError("read denied")), \
                 patch.object(app, "write_json_atomic") as write, \
                 patch.object(app, "set_autostart_enabled") as set_registry, \
                 patch.object(app.messagebox, "showinfo") as info, \
                 patch.object(app.messagebox, "showerror") as error:
                e.save()
                write.assert_not_called()
                set_registry.assert_not_called()
                info.assert_not_called()
                error.assert_called_once()
        finally:
            fixture.tearDown()

    @staticmethod
    def _runtime():
        rt = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        rt.config = app.deep_copy_json(app.DEFAULT_CONFIG)
        old = rt.config
        updated = app.deep_copy_json(old)
        updated["app"]["language"] = "en"
        updated["app"]["dynamic_switch"]["mode"] = "load"
        rt.root = MagicMock()
        rt.tray_icon = MagicMock()
        rt._restore_runtime_profile_state = MagicMock()
        rt._reset_dynamic_state = MagicMock()
        rt._cancel_dynamic_check = MagicMock()
        rt._start_hotkey = MagicMock()
        rt._update_tray_status = MagicMock()
        rt._schedule_dynamic_check = MagicMock()
        rt.last_applied_profile_id = "summer"
        rt.last_applied_plan_guid = app.BALANCED_GUID
        rt.last_apply_status = "success"
        return rt, old, updated

    def test_failed_hotkey_restart_rolls_back_and_rearms_old_automatik(self):
        rt, old, updated = self._runtime()
        rt._start_hotkey.side_effect = [OSError("hotkey failure"), None]
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False):
            self.assertFalse(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, old)
        self.assertEqual(rt._start_hotkey.call_count, 2)
        rt._schedule_dynamic_check.assert_called()
        rt.root.after.assert_not_called()
        self.assertEqual(rt.last_applied_profile_id, "summer")

    def test_failed_timer_schedule_rolls_back_and_rearms_old_automatik(self):
        rt, old, updated = self._runtime()
        rt._schedule_dynamic_check.side_effect = [OSError("timer failure"), None]
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False):
            self.assertFalse(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, old)
        self.assertEqual(rt._schedule_dynamic_check.call_count, 2)
        self.assertEqual(rt._start_hotkey.call_count, 2)

    def test_failed_runtime_restore_rolls_back_without_partial_commit(self):
        rt, old, updated = self._runtime()
        rt._restore_runtime_profile_state.side_effect = OSError("state read failure")
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False):
            self.assertFalse(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, old)
        rt._schedule_dynamic_check.assert_called()

    def test_real_tray_update_reports_failure_to_reload_owner(self):
        rt, old, updated = self._runtime()
        # Exercise the real tray method, which previously swallowed its error.
        rt._update_tray_status = app.PowerPlanSwitcherApp._update_tray_status.__get__(rt, app.PowerPlanSwitcherApp)
        rt._tray_title = MagicMock(return_value="ePlan test")
        rt._create_tray_menu = MagicMock(return_value="test menu")
        rt.tray_icon.update_menu.side_effect = [OSError("tray backend failed"), None]
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False):
            self.assertFalse(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, old)
        self.assertEqual(rt.tray_icon.update_menu.call_count, 2)
        self.assertEqual(rt._schedule_dynamic_check.call_count, 2)

    def test_tray_update_failure_restarts_old_consumers(self):
        rt, old, updated = self._runtime()
        rt._update_tray_status.side_effect = [OSError("tray failure"), None]
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False):
            self.assertFalse(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, old)
        self.assertEqual(rt._start_hotkey.call_count, 2)
        self.assertEqual(rt._schedule_dynamic_check.call_count, 2)
        self.assertEqual(rt._update_tray_status.call_count, 2)

    def test_second_hotkey_failure_still_rearms_old_scheduler(self):
        rt, old, updated = self._runtime()
        rt._start_hotkey.side_effect = OSError("hotkey unavailable")
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False):
            self.assertFalse(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, old)
        self.assertEqual(rt._start_hotkey.call_count, 2)
        rt._schedule_dynamic_check.assert_called_once()
        rt.root.after.assert_not_called()

    def test_registry_read_failure_does_not_modify_running_config(self):
        rt, old, updated = self._runtime()
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", side_effect=OSError("HKCU not readable")):
            self.assertFalse(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, old)
        rt._cancel_dynamic_check.assert_not_called()
        rt._start_hotkey.assert_not_called()
        rt.root.after.assert_not_called()

    def test_manual_reload_failure_schedules_one_error(self):
        rt, old, updated = self._runtime()
        with patch.object(app, "load_or_create_config", side_effect=ValueError("bad manual reload")):
            self.assertFalse(rt.reload_config(show_confirmation=True))
        self.assertIs(rt.config, old)
        rt.root.after.assert_called_once()

    def test_successful_reload_returns_true_and_preserves_consumers(self):
        rt, old, updated = self._runtime()
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False):
            self.assertTrue(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, updated)
        self.assertEqual(rt._start_hotkey.call_count, 1)
        self.assertEqual(rt._schedule_dynamic_check.call_count, 1)


    def test_real_scheduler_activates_load_and_idle_or_accepts_disabled_without_timer(self):
        for mode in ("load", "idle", "disabled"):
            with self.subTest(mode=mode):
                rt, old, updated = self._runtime()
                updated["app"]["dynamic_switch"]["mode"] = mode
                rt.dynamic_after_id = None
                rt._schedule_dynamic_check = app.PowerPlanSwitcherApp._schedule_dynamic_check.__get__(rt)
                rt.root.winfo_exists.return_value = True
                rt.root.after.return_value = "scheduled-1"
                with patch.object(app, "load_or_create_config", return_value=updated), \
                     patch.object(app, "is_autostart_enabled", return_value=False):
                    self.assertTrue(rt.reload_config(show_confirmation=False))
                self.assertIs(rt.config, updated)
                if mode == "disabled":
                    self.assertIsNone(rt.dynamic_after_id)
                    rt.root.after.assert_not_called()
                else:
                    self.assertEqual(rt.dynamic_after_id, "scheduled-1")
                    rt.root.after.assert_called_once()

    def test_real_timer_failure_rejects_reload_and_restores_old_runtime(self):
        for mode in ("load", "idle"):
            with self.subTest(mode=mode):
                rt, old, updated = self._runtime()
                updated["app"]["dynamic_switch"]["mode"] = mode
                rt.dynamic_after_id = None
                rt._schedule_dynamic_check = app.PowerPlanSwitcherApp._schedule_dynamic_check.__get__(rt)
                rt.root.winfo_exists.return_value = True
                rt.root.after.side_effect = app.tk.TclError("fixture: scheduling unavailable")
                with patch.object(app, "load_or_create_config", return_value=updated), \
                     patch.object(app, "is_autostart_enabled", return_value=False), \
                     self.assertLogs(app.LOGGER, level="ERROR") as captured:
                    self.assertFalse(rt.reload_config(show_confirmation=False))
                self.assertIs(rt.config, old)
                self.assertIsNone(rt.dynamic_after_id)
                self.assertEqual(rt._start_hotkey.call_count, 2)
                self.assertIn("no further automatic profile switches", "\n".join(captured.output))

    def test_timer_without_callback_id_does_not_confirm_automation(self):
        rt, old, updated = self._runtime()
        rt.dynamic_after_id = None
        rt._schedule_dynamic_check = app.PowerPlanSwitcherApp._schedule_dynamic_check.__get__(rt)
        rt.root.winfo_exists.return_value = True
        rt.root.after.return_value = None
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False):
            self.assertFalse(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, old)
        self.assertIsNone(rt.dynamic_after_id)

    def test_scheduler_error_dialog_survives_broken_tk_timer(self):
        rt, old, updated = self._runtime()
        rt.dynamic_after_id = None
        rt._schedule_dynamic_check = app.PowerPlanSwitcherApp._schedule_dynamic_check.__get__(rt)
        rt.root.winfo_exists.return_value = True
        rt.root.after.side_effect = app.tk.TclError("fixture: scheduling unavailable")
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False), \
             patch.object(app.messagebox, "showerror") as error:
            self.assertFalse(rt.reload_config(show_confirmation=True))
        self.assertIs(rt.config, old)
        error.assert_called_once()
        self.assertIn("automatic profile switches", error.call_args.args[1])

    def test_timer_loss_during_active_poll_reports_stop(self):
        rt, _, updated = self._runtime()
        rt.config = updated
        rt.dynamic_after_id = None
        rt._schedule_dynamic_check = app.PowerPlanSwitcherApp._schedule_dynamic_check.__get__(rt)
        rt.root.winfo_exists.return_value = True
        rt.root.after.side_effect = app.tk.TclError("fixture: timer lost")
        rt._check_load_dynamic = MagicMock(return_value=2500)
        with patch.object(app.messagebox, "showerror") as error:
            rt._check_dynamic_switch()
        self.assertIsNone(rt.dynamic_after_id)
        error.assert_called_once()
        self.assertIn("automatic profile switches", error.call_args.args[1])

    def test_autostart_refresh_failure_does_not_report_reload_success(self):
        rt, old, updated = self._runtime()
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=True), \
             patch.object(app, "set_autostart_enabled", side_effect=OSError("fixture: registry write denied")) as setter:
            self.assertFalse(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, old)
        setter.assert_called_once_with(True)
        rt._start_hotkey.assert_called_once()  # Recovery of the old consumer, not new success.

    def test_autostart_refresh_succeeds_without_registry_leaks(self):
        rt, _, updated = self._runtime()
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=True), \
             patch.object(app, "set_autostart_enabled") as setter:
            self.assertTrue(rt.reload_config(show_confirmation=False))
        setter.assert_called_once_with(True)
        self.assertIs(rt.config, updated)

    def test_initial_autostart_refresh_failure_warns_without_blocking_startup(self):
        rt, _, updated = self._runtime()
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=True), \
             patch.object(app, "set_autostart_enabled", side_effect=OSError("fixture: HKCU denied")), \
             patch.object(app.messagebox, "showwarning") as warning:
            self.assertTrue(rt.reload_config(show_confirmation=False, initial=True))
            callback = rt.root.after.call_args.args[1]
            callback()
        warning.assert_called_once()
        self.assertIn("autostart", warning.call_args.args[1].lower())
        rt._start_hotkey.assert_not_called()

    def test_stale_autostart_value_with_denied_registry_write_rejects_reload(self):
        rt, old, updated = self._runtime()
        registry_key = MagicMock()
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app.winreg, "OpenKey", return_value=registry_key), \
             patch.object(app.winreg, "QueryValueEx", return_value=(r'"C:\\Old\\ePlan.exe"', app.winreg.REG_SZ)), \
             patch.object(app.winreg, "CreateKeyEx", side_effect=OSError("fixture: HKCU write denied")):
            self.assertFalse(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, old)
        registry_key.__enter__.assert_called_once()

    def test_real_hotkey_thread_reports_registration_denial_after_start(self):
        actions = app.queue.Queue()
        entered_registration = threading.Event()
        release_registration = threading.Event()

        class FakeUser32:
            def PeekMessageW(self, *_args):
                return 0  # Creates the Win32 queue before registration.

            def RegisterHotKey(self, *_args):
                entered_registration.set()
                release_registration.wait(timeout=2)
                return False

        class FakeKernel32:
            def GetCurrentThreadId(self):
                return 1234

        thread = app.HotkeyThread({"key": "F11", "ctrl": True}, "en", actions)
        with patch.object(app.ctypes, "WinDLL", side_effect=[FakeUser32(), FakeKernel32()]):
            try:
                thread.start()
                self.assertTrue(entered_registration.wait(timeout=2))
                self.assertTrue(actions.empty(), "Registration is not confirmed synchronously")
            finally:
                release_registration.set()
                thread.join(timeout=2)
        self.assertFalse(thread.is_alive())
        kind, message = actions.get_nowait()
        self.assertEqual(kind, "hotkey_error")
        self.assertIn("could not be registered", message)
        self.assertFalse(thread._registered)

    def test_delayed_hotkey_failure_remains_visible_after_successful_reload(self):
        rt, _, updated = self._runtime()
        rt.action_queue = app.queue.Queue()
        rt.show_popup = MagicMock()
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False):
            self.assertTrue(rt.reload_config(show_confirmation=False))
        # RegisterHotKey completes asynchronously after Thread.start/reload.
        rt.action_queue.put(("hotkey_error", "fixture: registration refused"))
        rt._process_action_queue()
        rt.show_popup.assert_called_once_with("fixture: registration refused", error=True)
        rt.root.after.assert_called_once()


if __name__ == "__main__":
    unittest.main()
