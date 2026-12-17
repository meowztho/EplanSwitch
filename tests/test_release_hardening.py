"""Release-hardening regressions; isolated from productive config, state, registry and powercfg."""
import os
import queue
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power_plan_switcher as app


class PowercfgResolutionTests(unittest.TestCase):
    def test_canonical_system_directory_wins_over_poisoned_systemroot(self):
        class FakeKernel:
            def GetSystemDirectoryW(self, buffer, _size):
                buffer.value = r"C:\Windows\System32"
                return len(buffer.value)

        with patch.dict(os.environ, {"SystemRoot": r"C:\Poisoned"}), \
             patch.object(app.ctypes, "windll", types.SimpleNamespace(kernel32=FakeKernel())):
            resolved = app.resolve_powercfg_path()
        self.assertEqual(resolved, str(Path(r"C:\Windows\System32") / "powercfg.exe"))
        self.assertNotIn("Poisoned", resolved)

    def test_non_canonical_system_directory_is_rejected(self):
        class FakeKernel:
            def GetSystemDirectoryW(self, buffer, _size):
                buffer.value = r"C:\Poisoned\Temp"
                return len(buffer.value)

        with patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}), \
             patch.object(app.ctypes, "windll", types.SimpleNamespace(kernel32=FakeKernel())):
            resolved = app.resolve_powercfg_path()
        self.assertEqual(resolved, str(Path(r"C:\Windows") / "System32" / "powercfg.exe"))

    def test_resolution_failure_falls_back_to_systemroot(self):
        class FakeKernel:
            def GetSystemDirectoryW(self, _buffer, _size):
                raise OSError("unavailable")

        with patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}), \
             patch.object(app.ctypes, "windll", types.SimpleNamespace(kernel32=FakeKernel())):
            resolved = app.resolve_powercfg_path()
        self.assertEqual(resolved, str(Path(r"C:\Windows") / "System32" / "powercfg.exe"))

    def test_module_uses_resolved_powercfg(self):
        self.assertEqual(app.POWERCFG, app.resolve_powercfg_path())
        self.assertEqual(Path(app.POWERCFG).name.lower(), "powercfg.exe")


class DurableAtomicWriteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="eplan-hardening-")
        self.addCleanup(self.temp.cleanup)
        self.target = Path(self.temp.name) / "state.json"
        self.temporary = self.target.with_suffix(".json.tmp")

    def test_write_flushes_fsyncs_and_replaces_atomically(self):
        payload = {"schema_version": 1, "label": "Größe"}
        with patch.object(app.os, "fsync", wraps=os.fsync) as fsync_spy, \
             patch.object(app.os, "replace", wraps=os.replace) as replace_spy:
            app.write_json_atomic(self.target, payload)
        self.assertGreaterEqual(fsync_spy.call_count, 1)
        replace_spy.assert_called_once_with(self.temporary, self.target)
        self.assertEqual(app.json.loads(self.target.read_text(encoding="utf-8")), payload)
        self.assertFalse(self.temporary.exists())

    def test_fsync_failure_keeps_previous_file_and_removes_temp(self):
        app.write_json_atomic(self.target, {"version": 1})
        previous = self.target.read_bytes()
        with patch.object(app.os, "fsync", side_effect=OSError("fixture: disk full")):
            with self.assertRaises(OSError):
                app.write_json_atomic(self.target, {"version": 2})
        self.assertEqual(self.target.read_bytes(), previous)
        self.assertFalse(self.temporary.exists())

    def test_replace_failure_keeps_previous_file_and_removes_temp(self):
        app.write_json_atomic(self.target, {"version": 1})
        previous = self.target.read_bytes()
        with patch.object(app.os, "replace", side_effect=PermissionError("fixture: locked")):
            with self.assertRaises(PermissionError):
                app.write_json_atomic(self.target, {"version": 2})
        self.assertEqual(self.target.read_bytes(), previous)
        self.assertFalse(self.temporary.exists())


class StrictConfigValidationTests(unittest.TestCase):
    def valid_config(self):
        config = app.deep_copy_json(app.DEFAULT_CONFIG)
        app.validate_config(config)
        return config

    def test_setting_values_reject_booleans_and_accept_legacy_integer_strings(self):
        config = self.valid_config()
        config["profiles"]["summer"]["settings"]["processor_min_ac_percent"] = True
        with self.assertRaisesRegex(ValueError, "not a boolean"):
            app.validate_config(config)

        config = self.valid_config()
        config["profiles"]["summer"]["settings"]["processor_min_ac_percent"] = "42"
        app.validate_config(config)

    def test_setting_value_rejects_fractional_numbers(self):
        config = self.valid_config()
        config["profiles"]["summer"]["settings"]["processor_min_ac_percent"] = 42.5
        with self.assertRaises(ValueError):
            app.validate_config(config)

    def test_profile_settings_must_be_an_object(self):
        config = self.valid_config()
        config["profiles"]["summer"]["settings"] = ["processor_min_ac_percent"]
        with self.assertRaisesRegex(ValueError, "settings must be an object"):
            app.validate_config(config)

    def test_load_thresholds_reject_booleans(self):
        config = self.valid_config()
        config["app"]["dynamic_switch"]["mode"] = "load"
        config["app"]["dynamic_switch"]["load"]["cpu_high_percent"] = True
        with self.assertRaisesRegex(ValueError, "cpu_high_percent"):
            app.validate_config(config)

    def test_idle_minutes_rejects_boolean(self):
        config = self.valid_config()
        config["app"]["dynamic_switch"]["mode"] = "idle"
        config["app"]["dynamic_switch"]["idle"]["idle_minutes"] = True
        with self.assertRaises(ValueError):
            app.validate_config(config)

    def test_numeric_order_check_rejects_boolean_bounds(self):
        config = self.valid_config()
        config["profiles"]["summer"]["settings"]["processor_min_ac_percent"] = False
        config["profiles"]["summer"]["settings"]["processor_max_ac_percent"] = 50
        with self.assertRaisesRegex(ValueError, "not a boolean"):
            app.validate_config(config)


class StructuredLoggingTests(unittest.TestCase):
    def test_log_event_is_single_line_and_bounded(self):
        logger = MagicMock()
        with patch.object(app, "LOGGER", logger):
            app.log_event("profile\napplied", detail="line1\nline2", long="x" * 500)
        logger.info.assert_called_once()
        template, event_name, fields = logger.info.call_args.args
        self.assertEqual(template, "event=%s%s")
        self.assertEqual(event_name, "profile applied")
        self.assertNotIn("\n", fields)
        self.assertIn('detail="line1 line2"', fields)
        self.assertIn("x" * 197 + "...", fields)
        self.assertNotIn("x" * 198, fields)

    def test_log_event_omits_empty_field_suffix(self):
        logger = MagicMock()
        with patch.object(app, "LOGGER", logger):
            app.log_event("app_exit")
        logger.info.assert_called_once_with("event=%s%s", "app_exit", "")

    def test_apply_profile_emits_structured_success_and_failure_events(self):
        rt = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        rt.config = app.deep_copy_json(app.DEFAULT_CONFIG)
        rt.is_switching = False
        rt.last_applied_profile_id = None
        rt.last_applied_plan_guid = None
        rt.last_apply_status = None
        rt.manual_override_pending = False
        rt.show_popup = MagicMock()
        rt._persist_runtime_profile_state = MagicMock()
        rt._update_tray_status = MagicMock(return_value=True)
        plans = [{"guid": app.BALANCED_GUID, "name": "Balanced"}]
        with patch.object(app, "list_power_plans", return_value=plans), \
             patch.object(app, "resolve_plan_guid", return_value=app.BALANCED_GUID), \
             patch.object(app, "clear_runtime_state"), \
             patch.object(app, "apply_profile_settings", return_value=[]), \
             patch.object(app, "run_powercfg", return_value=None):
            logger = MagicMock()
            with patch.object(app, "LOGGER", logger):
                self.assertTrue(rt.apply_profile("summer"))
            events = [call.args[1] for call in logger.info.call_args_list if call.args[0] == "event=%s%s"]
            self.assertIn("profile_applied", events)

            logger = MagicMock()
            with patch.object(app, "LOGGER", logger), \
                 patch.object(app, "run_powercfg", side_effect=RuntimeError("fixture: refused")):
                self.assertFalse(rt.apply_profile("summer"))
            failure_events = [
                call.args for call in logger.info.call_args_list if call.args[0] == "event=%s%s"
            ]
            self.assertEqual(len(failure_events), 1)
            self.assertEqual(failure_events[0][1], "profile_apply_failed")
            self.assertIn('error_type="RuntimeError"', failure_events[0][2])
            self.assertIn('status="failed"', failure_events[0][2])


class ActionTimerLifecycleTests(unittest.TestCase):
    def make_runtime(self):
        rt = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        rt.action_after_id = None
        rt.dynamic_after_id = None
        rt.action_queue = queue.Queue()
        rt.root = MagicMock()
        rt._poll_widget_command_events = MagicMock()
        return rt

    def test_process_action_queue_tracks_rescheduled_timer(self):
        rt = self.make_runtime()
        rt.root.winfo_exists.return_value = True
        rt.root.after.return_value = "after#9"
        rt._process_action_queue()
        rt.root.after.assert_called_once()
        self.assertEqual(rt.root.after.call_args.args[0], app.ACTION_QUEUE_POLL_MS)
        self.assertEqual(rt.action_after_id, "after#9")

    def test_process_action_queue_clears_timer_when_root_is_gone(self):
        rt = self.make_runtime()
        rt.action_after_id = "after#stale"
        rt.root.winfo_exists.side_effect = app.tk.TclError("fixture: destroyed")
        rt._process_action_queue()
        self.assertIsNone(rt.action_after_id)
        rt.root.after.assert_not_called()

    def test_process_action_queue_exit_does_not_reschedule(self):
        rt = self.make_runtime()
        rt.exit_app = MagicMock()
        rt.action_queue.put(("exit", None))
        rt._process_action_queue()
        rt.exit_app.assert_called_once_with()
        rt.root.after.assert_not_called()

    def test_exit_app_cancels_pending_action_timer(self):
        rt = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        rt.action_after_id = "after#42"
        rt.dynamic_after_id = None
        rt.root = MagicMock()
        rt.load_monitor = MagicMock()
        rt._stop_hotkey = MagicMock()
        rt.popup = None
        rt.popup_after_ids = []
        rt._widget_command_events = []
        rt.tray_icon = None
        rt.config_editor = None
        rt.mutex_handle = 0
        fake_kernel32 = types.SimpleNamespace(CloseHandle=MagicMock())
        with patch.object(app.ctypes, "windll", types.SimpleNamespace(kernel32=fake_kernel32)):
            rt.exit_app()
        rt.root.after_cancel.assert_called_once_with("after#42")
        self.assertIsNone(rt.action_after_id)
        rt.root.quit.assert_called_once_with()
        rt.root.destroy.assert_called_once_with()


class MigrationAndCrashRecoveryTests(unittest.TestCase):
    def test_legacy_config_migration_preserves_unknown_data_without_overwriting_disk(self):
        legacy = {
            "schema_version": 2,
            "custom_section": {"keep": True},
            "app": {
                "language": "en",
                "dynamic_switch": {
                    "mode": "idle",
                    "idle": {
                        "active_profile_id": "work",
                        "idle_profile_id": "rest",
                        "idle_minutes": 20,
                    },
                    "load": {"always_process_patterns": ["rdpclip.exe", "custom.exe"]},
                },
            },
            "profiles": {
                "work": {
                    "display_name": "Work",
                    "plan": {"guid": app.BALANCED_GUID},
                    "settings": {"processor_min_ac_percent": "25", "custom_setting": "kept"},
                },
                "rest": {
                    "display_name": "Rest",
                    "plan": {"guid": app.POWER_SAVER_GUID},
                    "settings": {},
                },
            },
        }
        with tempfile.TemporaryDirectory(prefix="eplan-migration-") as folder:
            config_path = Path(folder) / "config.json"
            original = app.json.dumps(legacy, ensure_ascii=False, indent=2)
            config_path.write_text(original, encoding="utf-8")
            with patch.object(app, "CONFIG_PATH", config_path), \
                 patch.object(app, "LOGGER", MagicMock()):
                loaded = app.load_or_create_config()
            self.assertEqual(config_path.read_text(encoding="utf-8"), original)
        self.assertEqual(loaded["schema_version"], app.CONFIG_SCHEMA_VERSION)
        self.assertEqual(loaded["custom_section"], {"keep": True})
        self.assertEqual(loaded["profiles"]["work"]["settings"]["processor_min_ac_percent"], "25")
        self.assertEqual(loaded["profiles"]["work"]["settings"]["custom_setting"], "kept")
        self.assertIsNone(loaded["profiles"]["work"]["settings"]["core_parking_min_ac_percent"])
        self.assertEqual(
            loaded["app"]["dynamic_switch"]["load"]["always_process_patterns"],
            ["custom.exe"],
        )

    def test_corrupt_config_is_backed_up_and_defaults_are_recovered(self):
        with tempfile.TemporaryDirectory(prefix="eplan-corrupt-") as folder:
            folder_path = Path(folder)
            config_path = folder_path / "config.json"
            config_path.write_text('{"schema_version": 8, "profiles": ', encoding="utf-8")
            with patch.object(app, "APP_DIR", folder_path), \
                 patch.object(app, "CONFIG_PATH", config_path), \
                 patch.object(app, "LOGGER", MagicMock()):
                with self.assertRaises(ValueError):
                    app.load_or_create_config()
            backups = list(folder_path.glob("config-fehlerhaft-*.json"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), '{"schema_version": 8, "profiles": ')
            recovered = app.json.loads(config_path.read_text(encoding="utf-8"))
            self.assertEqual(recovered, app.DEFAULT_CONFIG)

    def test_truncated_runtime_state_is_ignored_without_crashing(self):
        with tempfile.TemporaryDirectory(prefix="eplan-state-") as folder:
            state_path = Path(folder) / "state.json"
            state_path.write_text('{"schema_version": 1, "active_', encoding="utf-8")
            with patch.object(app, "RUNTIME_STATE_PATH", state_path), \
                 patch.object(app, "LOGGER", MagicMock()):
                self.assertEqual(app.load_runtime_state(), {})

    def test_future_config_schema_is_refused_and_left_untouched(self):
        with tempfile.TemporaryDirectory(prefix="eplan-future-") as folder:
            folder_path = Path(folder)
            config_path = folder_path / "config.json"
            future = '{"schema_version": 999, "profiles": {}, "app": {}}'
            config_path.write_text(future, encoding="utf-8")
            with patch.object(app, "APP_DIR", folder_path), \
                 patch.object(app, "CONFIG_PATH", config_path):
                with self.assertRaises(app.UnsupportedConfigVersionError):
                    app.load_or_create_config()
            self.assertEqual(config_path.read_text(encoding="utf-8"), future)
            self.assertEqual(list(folder_path.glob("config-fehlerhaft-*.json")), [])


if __name__ == "__main__":
    unittest.main()
