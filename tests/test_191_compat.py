"""Compatibility regressions for features introduced in ePlan Switch 1.9.1."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power_plan_switcher as app


class Original191Contracts(unittest.TestCase):
    def setUp(self):
        self.plans = [
            {"guid": "11111111-1111-1111-1111-111111111111", "name": "Balanced"},
            {"guid": "22222222-2222-2222-2222-222222222222", "name": "Balanced Backup"},
        ]
        self.cfg = app.deep_copy_json(app.DEFAULT_CONFIG)

    def test_explicit_guid_takes_precedence(self):
        profile = {"plan": {"guid": self.plans[1]["guid"], "name_contains": ["Balanced"]}}
        self.assertEqual(app.resolve_plan_guid(profile, self.plans, self.cfg), self.plans[1]["guid"])

    def test_ambiguous_name_fallback_rejected(self):
        profile = {"plan": {"guid": "missing", "name_contains": ["Balanced"]}}
        with self.assertRaises(RuntimeError):
            app.resolve_plan_guid(profile, self.plans, self.cfg)

    def test_unique_name_fallback_accepted(self):
        profile = {"plan": {"guid": "missing", "name_contains": ["Backup"]}}
        self.assertEqual(app.resolve_plan_guid(profile, self.plans, self.cfg), self.plans[1]["guid"])

    def test_future_configuration_schema_refused(self):
        config = app.deep_copy_json(self.cfg)
        config["schema_version"] = app.CONFIG_SCHEMA_VERSION + 1
        with self.assertRaises(app.UnsupportedConfigVersionError):
            app.migrate_config(config)

    def test_future_configuration_never_overwritten(self):
        future = '{"schema_version": 999, "profiles": {}, "app": {}}'
        with patch.object(app, "CONFIG_PATH") as cfg_path, \
             patch.object(app, "write_json_atomic") as write:
            cfg_path.exists.return_value = True
            cfg_path.read_text.return_value = future
            with self.assertRaises(app.UnsupportedConfigVersionError):
                app.load_or_create_config()
            cfg_path.replace.assert_not_called()
            write.assert_not_called()

    def test_profile_enabled_requires_real_boolean_without_mutation(self):
        for valid in (True, False):
            config = app.deep_copy_json(self.cfg)
            config["profiles"]["summer"]["enabled"] = valid
            app.validate_config(config)
            self.assertIs(config["profiles"]["summer"]["enabled"], valid)
        for invalid in ("false", "true", 0, 1, None):
            config = app.deep_copy_json(self.cfg)
            config["profiles"]["summer"]["enabled"] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                app.validate_config(config)
            self.assertEqual(config["profiles"]["summer"]["enabled"], invalid)

    def test_reload_failure_keeps_current_runtime_config_and_consumers(self):
        from unittest.mock import MagicMock
        instance = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        instance.config = app.deep_copy_json(self.cfg)
        instance.config["app"]["language"] = "en"
        previous = instance.config
        instance.root = MagicMock()
        instance._reset_dynamic_state = MagicMock()
        instance._cancel_dynamic_check = MagicMock()
        instance._start_hotkey = MagicMock()
        instance._schedule_dynamic_check = MagicMock()
        with patch.object(app, "load_or_create_config", side_effect=ValueError("bad config")):
            instance.reload_config(show_confirmation=False)
        self.assertIs(instance.config, previous)
        instance._reset_dynamic_state.assert_not_called()
        instance._cancel_dynamic_check.assert_not_called()
        instance._start_hotkey.assert_not_called()
        instance._schedule_dynamic_check.assert_not_called()
        instance.root.after.assert_not_called()

    def test_reload_validation_failure_keeps_current_runtime_config(self):
        from unittest.mock import MagicMock
        instance = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        instance.config = app.deep_copy_json(self.cfg)
        previous = instance.config
        instance.root = MagicMock()
        invalid = app.deep_copy_json(self.cfg)
        invalid["profiles"]["summer"]["enabled"] = "false"
        with patch.object(app, "load_or_create_config", return_value=invalid):
            instance.reload_config(show_confirmation=False)
        self.assertIs(instance.config, previous)
        instance.root.after.assert_not_called()

    def test_valid_reload_updates_config_and_existing_consumers(self):
        from unittest.mock import MagicMock
        instance = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        instance.config = app.deep_copy_json(self.cfg)
        updated = app.deep_copy_json(self.cfg)
        updated["app"]["language"] = "en"
        instance.root = MagicMock()
        instance.tray_icon = MagicMock()
        instance._restore_runtime_profile_state = MagicMock()
        instance._reset_dynamic_state = MagicMock()
        instance._cancel_dynamic_check = MagicMock()
        instance._start_hotkey = MagicMock()
        instance._update_tray_status = MagicMock()
        instance._schedule_dynamic_check = MagicMock()
        with patch.object(app, "load_or_create_config", return_value=updated), \
             patch.object(app, "is_autostart_enabled", return_value=False):
            instance.reload_config(show_confirmation=False)
        self.assertIs(instance.config, updated)
        instance._restore_runtime_profile_state.assert_called_once()
        instance._reset_dynamic_state.assert_called_once()
        instance._cancel_dynamic_check.assert_called_once()
        instance._start_hotkey.assert_called_once()
        instance._update_tray_status.assert_called_once()
        instance._schedule_dynamic_check.assert_called_once()

    def test_runtime_state_owner_preserved(self):
        for name in (
            "load_runtime_state", "save_runtime_state", "clear_runtime_state",
            "profile_runtime_fingerprint",
        ):
            self.assertTrue(callable(getattr(app, name)))


if __name__ == "__main__":
    unittest.main()
