"""Regression tests for E2E-F1: a foreign HKCU Run entry must not be adopted."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power_plan_switcher as app


class AutostartOwnershipTests(unittest.TestCase):
    @staticmethod
    def _runtime():
        runtime = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        runtime.config = app.deep_copy_json(app.DEFAULT_CONFIG)
        runtime.root = MagicMock()
        runtime.tray_icon = None
        runtime._reset_dynamic_state = MagicMock()
        runtime._cancel_dynamic_check = MagicMock()
        runtime._start_hotkey = MagicMock()
        runtime._schedule_dynamic_check = MagicMock()
        runtime._restore_runtime_profile_state = MagicMock(return_value=False)
        runtime._update_tray_status = MagicMock(return_value=True)
        runtime.last_applied_profile_id = None
        runtime.last_applied_plan_guid = None
        runtime.last_apply_status = None
        return runtime

    def test_existing_foreign_entry_is_not_enabled_or_overwritten(self):
        with tempfile.TemporaryDirectory(prefix="eplan-foreign-autostart-") as folder:
            foreign = Path(folder) / "ePlan-Switch.exe"
            foreign.write_bytes(b"fixture")
            with patch.object(app, "autostart_entry", return_value=f'"{foreign}"'), \
                 patch.object(app.winreg, "CreateKeyEx", return_value=MagicMock()), \
                 patch.object(app.winreg, "SetValueEx") as set_value:
                self.assertFalse(app.is_autostart_enabled())
                self.assertTrue(app.autostart_entry_is_foreign())
                with self.assertRaises(OSError):
                    app.set_autostart_enabled(True)
                set_value.assert_not_called()

    def test_existing_foreign_entry_is_not_deleted(self):
        with tempfile.TemporaryDirectory(prefix="eplan-foreign-autostart-") as folder:
            foreign = Path(folder) / "ePlan-Switch.exe"
            foreign.write_bytes(b"fixture")
            with patch.object(app, "autostart_entry", return_value=f'"{foreign}"'), \
                 patch.object(app.winreg, "CreateKeyEx", return_value=MagicMock()), \
                 patch.object(app.winreg, "DeleteValue") as delete_value:
                app.set_autostart_enabled(False)
                delete_value.assert_not_called()

    def test_missing_legacy_path_is_refreshed(self):
        with tempfile.TemporaryDirectory(prefix="eplan-stale-autostart-") as folder:
            stale = Path(folder) / "old" / "ePlan-Switch.exe"
            with patch.object(app, "autostart_entry", return_value=f'"{stale}"'):
                self.assertTrue(app.is_autostart_enabled())
                self.assertFalse(app.autostart_entry_is_foreign())
            with patch.object(app, "autostart_entry", return_value=f'"{stale}"'), \
                 patch.object(app.winreg, "CreateKeyEx", return_value=MagicMock()), \
                 patch.object(app.winreg, "SetValueEx") as set_value:
                app.set_autostart_enabled(True)
                set_value.assert_called_once()

    def test_entry_in_current_install_directory_is_owned(self):
        owned = app.APP_DIR / "ePlan-Switch.exe"
        with patch.object(app, "autostart_entry", return_value=f'"{owned}"'):
            self.assertTrue(app.is_autostart_enabled())
            self.assertFalse(app.autostart_entry_is_foreign())

    def test_reload_does_not_refresh_foreign_entry(self):
        runtime = self._runtime()
        updated = app.deep_copy_json(app.DEFAULT_CONFIG)
        updated["app"]["autostart"] = True
        with tempfile.TemporaryDirectory(prefix="eplan-foreign-reload-") as folder:
            foreign = Path(folder) / "ePlan-Switch.exe"
            foreign.write_bytes(b"fixture")
            with patch.object(app, "load_or_create_config", return_value=updated), \
                 patch.object(app, "autostart_entry", return_value=f'"{foreign}"'), \
                 patch.object(app, "set_autostart_enabled") as setter, \
                 patch.object(app.messagebox, "showwarning") as warning:
                self.assertTrue(runtime.reload_config(show_confirmation=False, initial=True))
                callback = runtime.root.after.call_args.args[1]
                callback()
        setter.assert_not_called()
        self.assertFalse(runtime.config["app"]["autostart"])
        warning.assert_called_once()
        self.assertIn(str(foreign), warning.call_args.args[1])

    def test_reload_refreshes_stale_entry(self):
        runtime = self._runtime()
        updated = app.deep_copy_json(app.DEFAULT_CONFIG)
        updated["app"]["autostart"] = True
        with tempfile.TemporaryDirectory(prefix="eplan-stale-reload-") as folder:
            stale = Path(folder) / "old" / "ePlan-Switch.exe"
            with patch.object(app, "load_or_create_config", return_value=updated), \
                 patch.object(app, "autostart_entry", return_value=f'"{stale}"'), \
                 patch.object(app, "set_autostart_enabled") as setter:
                self.assertTrue(runtime.reload_config(show_confirmation=False, initial=True))
        setter.assert_called_once_with(True)
        self.assertTrue(runtime.config["app"]["autostart"])

    def test_existing_foreign_widget_entry_is_not_enabled_or_overwritten(self):
        with tempfile.TemporaryDirectory(prefix="eplan-foreign-widget-") as folder:
            foreign = Path(folder) / "EPlanTaskbarWidget.exe"
            foreign.write_bytes(b"fixture")
            with patch.object(app, "widget_autostart_entry", return_value=f'"{foreign}"'), \
                 patch.object(app.winreg, "CreateKeyEx", return_value=MagicMock()), \
                 patch.object(app.winreg, "SetValueEx") as set_value:
                self.assertFalse(app.is_widget_autostart_enabled())
                self.assertTrue(app.widget_autostart_entry_is_foreign())
                with self.assertRaises(OSError):
                    app.set_widget_autostart_enabled(True)
                set_value.assert_not_called()

    def test_existing_foreign_widget_entry_is_not_deleted(self):
        with tempfile.TemporaryDirectory(prefix="eplan-foreign-widget-") as folder:
            foreign = Path(folder) / "EPlanTaskbarWidget.exe"
            foreign.write_bytes(b"fixture")
            with patch.object(app, "widget_autostart_entry", return_value=f'"{foreign}"'), \
                 patch.object(app.winreg, "CreateKeyEx", return_value=MagicMock()), \
                 patch.object(app.winreg, "DeleteValue") as delete_value:
                app.set_widget_autostart_enabled(False)
                delete_value.assert_not_called()

    def test_missing_legacy_widget_path_is_refreshed(self):
        with tempfile.TemporaryDirectory(prefix="eplan-stale-widget-") as folder:
            widget = Path(folder) / "TaskbarWidget" / "EPlanTaskbarWidget.exe"
            widget.parent.mkdir()
            widget.write_bytes(b"fixture")
            stale = Path(folder) / "old" / "EPlanTaskbarWidget.exe"
            with patch.object(app, "widget_autostart_entry", return_value=f'"{stale}"'), \
                 patch.object(app, "widget_executable_path", return_value=widget):
                self.assertTrue(app.is_widget_autostart_enabled())
                self.assertFalse(app.widget_autostart_entry_is_foreign())
            with patch.object(app, "widget_autostart_entry", return_value=f'"{stale}"'), \
                 patch.object(app, "widget_executable_path", return_value=widget), \
                 patch.object(app.winreg, "CreateKeyEx", return_value=MagicMock()), \
                 patch.object(app.winreg, "SetValueEx") as set_value:
                app.set_widget_autostart_enabled(True)
                set_value.assert_called_once()

    def test_widget_startup_does_not_delete_or_stop_foreign_entry(self):
        runtime = self._runtime()
        runtime.config["app"]["taskbar_widget"] = {"enabled": False, "autostart": False}
        with tempfile.TemporaryDirectory(prefix="eplan-foreign-widget-") as folder:
            foreign = Path(folder) / "EPlanTaskbarWidget.exe"
            foreign.write_bytes(b"fixture")
            with patch.object(app, "widget_autostart_entry", return_value=f'"{foreign}"'), \
                 patch.object(app, "sync_widget_runtime") as sync, \
                 patch.object(app, "log_event") as log:
                runtime._sync_widget_at_startup()
        sync.assert_not_called()
        log.assert_any_call("widget_autostart_foreign_entry", path=str(foreign))

    def test_widget_startup_warns_but_keeps_foreign_entry_with_autostart(self):
        runtime = self._runtime()
        runtime.config["app"]["taskbar_widget"] = {"enabled": True, "autostart": True}
        with tempfile.TemporaryDirectory(prefix="eplan-foreign-widget-") as folder:
            foreign = Path(folder) / "EPlanTaskbarWidget.exe"
            foreign.write_bytes(b"fixture")
            with patch.object(app, "widget_autostart_entry", return_value=f'"{foreign}"'), \
                 patch.object(app, "set_widget_autostart_enabled") as setter, \
                 patch.object(app, "sync_widget_runtime") as sync, \
                 patch.object(app.messagebox, "showwarning") as warning:
                runtime._sync_widget_at_startup()
                callback = runtime.root.after.call_args.args[1]
                callback()
        setter.assert_not_called()
        sync.assert_called_once_with(True)
        warning.assert_called_once()
        self.assertIn(str(foreign), warning.call_args.args[1])

    def test_widget_startup_refreshes_stale_entry(self):
        runtime = self._runtime()
        runtime.config["app"]["taskbar_widget"] = {"enabled": True, "autostart": True}
        with tempfile.TemporaryDirectory(prefix="eplan-stale-widget-") as folder:
            widget = Path(folder) / "TaskbarWidget" / "EPlanTaskbarWidget.exe"
            widget.parent.mkdir()
            widget.write_bytes(b"fixture")
            stale = Path(folder) / "old" / "EPlanTaskbarWidget.exe"
            with patch.object(app, "widget_autostart_entry", return_value=f'"{stale}"'), \
                 patch.object(app, "widget_executable_path", return_value=widget), \
                 patch.object(app, "set_widget_autostart_enabled") as setter, \
                 patch.object(app, "sync_widget_runtime") as sync:
                runtime._sync_widget_at_startup()
        setter.assert_called_once_with(True)
        sync.assert_called_once_with(True)


if __name__ == "__main__":
    unittest.main()
