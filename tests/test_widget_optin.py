"""Widget opt-in boundary: schema defaults, no parallel power owner, runtime actions."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power_plan_switcher as app


class WidgetOptinTests(unittest.TestCase):
    def test_default_is_explicitly_off(self):
        self.assertEqual(app.DEFAULT_CONFIG["app"]["taskbar_widget"], {"enabled": False, "autostart": False})

    def test_legacy_config_without_widget_remains_disabled(self):
        raw = copy.deepcopy(app.DEFAULT_CONFIG)
        del raw["app"]["taskbar_widget"]
        merged = app.deep_merge(app.DEFAULT_CONFIG, app.migrate_config(raw))
        self.assertEqual(merged["app"]["taskbar_widget"], {"enabled": False, "autostart": False})
        app.validate_config(merged)

    def test_reject_autostart_without_enable(self):
        raw = copy.deepcopy(app.DEFAULT_CONFIG)
        raw["app"]["taskbar_widget"] = {"enabled": False, "autostart": True}
        with self.assertRaisesRegex(ValueError, "requires widget enabled"):
            app.validate_config(raw)

    def test_reject_strings_as_widget_booleans(self):
        for field in ("enabled", "autostart"):
            with self.subTest(field=field):
                raw = copy.deepcopy(app.DEFAULT_CONFIG)
                raw["app"]["taskbar_widget"][field] = "false"
                with self.assertRaisesRegex(ValueError, "booleans"):
                    app.validate_config(raw)

    def test_disabled_runtime_only_sends_widget_shutdown(self):
        with patch.object(app, "stop_widget") as stopped, \
             patch.object(app.subprocess, "Popen") as started:
            app.sync_widget_runtime(False)
        stopped.assert_called_once_with()
        started.assert_not_called()

    def test_enabled_runtime_starts_existing_widget_without_powercfg(self):
        path = Path("C:/Mock/EPlanTaskbarWidget.exe")
        with patch.object(app, "widget_executable_path", return_value=path), \
             patch.object(Path, "is_file", return_value=True), \
             patch.object(app.subprocess, "Popen") as started, \
             patch.object(app, "run_powercfg") as power:
            app.sync_widget_runtime(True)
        started.assert_called_once_with([str(path)], cwd=str(path.parent), close_fds=True)
        power.assert_not_called()

    def test_missing_widget_cannot_be_started(self):
        path = Path("C:/Mock/does-not-exist.exe")
        with patch.object(app, "widget_executable_path", return_value=path), \
             patch.object(Path, "is_file", return_value=False), \
             patch.object(app.subprocess, "Popen") as started:
            with self.assertRaises(FileNotFoundError):
                app.sync_widget_runtime(True)
        started.assert_not_called()

    def test_no_widget_run_value_is_disabled(self):
        with patch.object(app.winreg, "OpenKey", side_effect=FileNotFoundError("missing")):
            self.assertFalse(app.is_widget_autostart_enabled())

    def test_widget_run_write_failure_propagates(self):
        key = MagicMock()
        key.__enter__.return_value = object()
        with patch.object(app.winreg, "CreateKeyEx", return_value=key), \
             patch.object(app.winreg, "SetValueEx", side_effect=PermissionError("denied")):
            path = Path("C:/Mock/EPlanTaskbarWidget.exe")
            with patch.object(app, "widget_executable_path", return_value=path), \
                 patch.object(Path, "is_file", return_value=True):
                with self.assertRaises(PermissionError):
                    app.set_widget_autostart_enabled(True)

if __name__ == "__main__":
    unittest.main()
