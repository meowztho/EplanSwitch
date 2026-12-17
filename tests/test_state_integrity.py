"""State/config/OS boundary regressions; no real Windows plan or registry writes."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import power_plan_switcher as app


class StateIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="eplan-state-integrity-")
        self.addCleanup(self.temp.cleanup)
        self.state_path = Path(self.temp.name) / "state.json"
        state_patch = patch.object(app, "RUNTIME_STATE_PATH", self.state_path)
        state_patch.start()
        self.addCleanup(state_patch.stop)
        self.guid = app.BALANCED_GUID
        self.old = app.deep_copy_json(app.DEFAULT_CONFIG)
        self.old["app"]["dynamic_switch"]["mode"] = "disabled"
        self.new = app.deep_copy_json(self.old)
        self.new["profiles"]["summer"]["settings"]["processor_min_ac_percent"] = 42
        self.new["app"]["hotkey"]["key"] = "F11"
        self.old["profiles"]["summer"]["plan"]["guid"] = self.guid
        self.new["profiles"]["summer"]["plan"]["guid"] = self.guid

    def seed_state(self, profile="summer", config=None):
        config = config or self.old
        app.save_runtime_state(
            profile, self.guid, "success",
            app.profile_runtime_fingerprint(config["profiles"][profile], self.guid, config)
        )
        return self.state_path.read_bytes()

    def os_reads(self):
        return (
            patch.object(app, "list_power_plans", return_value=[{"guid": self.guid, "name": "Balanced"}]),
            patch.object(app, "resolve_plan_guid", return_value=self.guid),
            patch.object(app, "get_active_plan_guid", return_value=self.guid),
        )

    def runtime(self, config=None):
        rt = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        rt.config = config if config is not None else self.old
        rt.last_applied_profile_id = "summer"
        rt.last_applied_plan_guid = self.guid
        rt.last_apply_status = "success"
        rt.tray_icon = object()
        rt._reset_dynamic_state = lambda: None
        rt._cancel_dynamic_check = lambda: None
        rt._start_hotkey = lambda: None
        rt._schedule_dynamic_check = lambda delay: None
        rt.root = MagicMock()
        return rt

    def test_reload_late_tray_failure_preserves_exact_old_file_and_restart_identity(self):
        old_bytes = self.seed_state()
        rt = self.runtime()
        calls = []
        def tray(**_kw):
            calls.append(True)
            return len(calls) > 1
        rt._update_tray_status = tray
        plans, resolve, active = self.os_reads()
        with patch.object(app, "load_or_create_config", return_value=self.new), \
             patch.object(app, "is_autostart_enabled", return_value=False), \
             plans, resolve, active:
            self.assertFalse(rt.reload_config(show_confirmation=False))
            self.assertIs(rt.config, self.old)
            self.assertEqual(rt.last_applied_profile_id, "summer")
            self.assertEqual(self.state_path.read_bytes(), old_bytes)
            restart = self.runtime()
            restart.last_applied_profile_id = None
            restart._restore_runtime_profile_state()
            self.assertEqual(restart.last_applied_profile_id, "summer")
        self.assertEqual(len(calls), 2)

    def test_successful_reload_clears_only_after_consumer_commit(self):
        self.seed_state()
        rt = self.runtime()
        def tray(**_kw):
            self.assertTrue(self.state_path.exists(), "state was destroyed before tray accepted config")
            return True
        rt._update_tray_status = tray
        plans, resolve, active = self.os_reads()
        with patch.object(app, "load_or_create_config", return_value=self.new), \
             patch.object(app, "is_autostart_enabled", return_value=False), \
             plans, resolve, active:
            self.assertTrue(rt.reload_config(show_confirmation=False))
        self.assertIs(rt.config, self.new)
        self.assertIsNone(rt.last_applied_profile_id)
        self.assertFalse(self.state_path.exists())

    def test_successful_reload_removed_profile_invalidates_stale_state(self):
        self.seed_state()
        del self.new["profiles"]["summer"]
        self.new["app"]["profile_order"] = ["performance"]
        rt = self.runtime()
        rt._update_tray_status = lambda **_kw: True
        plans, resolve, active = self.os_reads()
        with patch.object(app, "load_or_create_config", return_value=self.new), \
             patch.object(app, "is_autostart_enabled", return_value=False), \
             plans, resolve, active:
            self.assertTrue(rt.reload_config(show_confirmation=False))
        self.assertFalse(self.state_path.exists())
        self.assertIsNone(rt.last_applied_profile_id)

    def test_failed_persist_after_os_effect_leaves_no_obsolete_shared_guid_identity(self):
        self.old["profiles"]["performance"]["plan"]["guid"] = self.guid
        self.seed_state()
        rt = self.runtime()
        rt.is_switching = False
        rt.show_popup = MagicMock()
        rt._update_tray_status = lambda **_kw: True
        ops = []
        plans, resolve, active = self.os_reads()
        with plans, resolve, active, \
             patch.object(app, "apply_profile_settings", return_value=[]), \
             patch.object(app, "run_powercfg", side_effect=lambda args: ops.append(args)), \
             patch.object(app, "save_runtime_state", side_effect=PermissionError("fixture: disk locked")):
            self.assertFalse(rt.apply_profile("performance"))
            self.assertEqual(ops, [["/setactive", self.guid]])
            self.assertFalse(self.state_path.exists(), "old summer identity must not survive")
            self.assertEqual(rt.last_applied_profile_id, "performance")
            self.assertEqual(rt.last_apply_status, "degraded")
            self.assertIn("fixture: disk locked", str(rt.show_popup.call_args_list[-1]))
            self.assertTrue(rt.show_popup.call_args_list[-1].kwargs["error"])
            restart = self.runtime()
            restart.last_applied_profile_id = None
            restart._restore_runtime_profile_state()
            self.assertIsNone(restart.last_applied_profile_id)

    def test_persist_failure_refreshes_actual_tray_title_as_degraded(self):
        """Recheck reviewer EPLAN-RR-01 with real tray title/menu methods."""
        self.old["profiles"]["performance"]["plan"]["guid"] = self.guid
        self.seed_state()
        rt = self.runtime()
        rt.is_switching = False
        rt.tray_icon = MagicMock()
        rt.show_popup = MagicMock()
        plans, resolve, active = self.os_reads()
        with plans, resolve, active:
            rt.tray_icon.title = rt._tray_title()
            old_tray_title = rt.tray_icon.title
            with patch.object(app, "apply_profile_settings", return_value=[]), \
                 patch.object(app, "run_powercfg", return_value=None), \
                 patch.object(app, "save_runtime_state", side_effect=PermissionError("fixture: disk locked")):
                self.assertFalse(rt.apply_profile("performance"))
            self.assertNotEqual(rt.tray_icon.title, old_tray_title)
            self.assertEqual(rt.tray_icon.title, rt._tray_title())
            self.assertIn("Leistung", rt.tray_icon.title)
            self.assertIn("teilweise angewendet", rt.tray_icon.title)
            self.assertEqual(rt.tray_icon.update_menu.call_count, 1)
            self.assertFalse(self.state_path.exists())
            self.assertEqual(rt.last_apply_status, "degraded")
            self.assertIn("fixture: disk locked", rt.show_popup.call_args_list[-1].args[0])
            self.assertTrue(rt.show_popup.call_args_list[-1].kwargs["error"])

    def test_successful_application_still_refreshes_tray_once(self):
        self.old["profiles"]["performance"]["plan"]["guid"] = self.guid
        self.seed_state()
        rt = self.runtime()
        rt.is_switching = False
        rt.tray_icon = MagicMock()
        rt.show_popup = MagicMock()
        plans, resolve, active = self.os_reads()
        with plans, resolve, active, \
             patch.object(app, "apply_profile_settings", return_value=[]), \
             patch.object(app, "run_powercfg", return_value=None):
            self.assertTrue(rt.apply_profile("performance"))
            self.assertEqual(rt.tray_icon.title, rt._tray_title())
            self.assertIn("Leistung", rt.tray_icon.title)
            self.assertNotIn("teilweise angewendet", rt.tray_icon.title)
            self.assertEqual(rt.tray_icon.update_menu.call_count, 1)
            self.assertEqual(app.load_runtime_state()["active_profile_id"], "performance")

    def test_persistence_error_is_reported_even_if_tray_update_fails(self):
        self.old["profiles"]["performance"]["plan"]["guid"] = self.guid
        self.seed_state()
        rt = self.runtime()
        rt.is_switching = False
        rt.tray_icon = MagicMock()
        rt.show_popup = MagicMock()
        rt._update_tray_status = MagicMock(side_effect=RuntimeError("fixture: tray backend failed"))
        plans, resolve, active = self.os_reads()
        with plans, resolve, active, \
             patch.object(app, "apply_profile_settings", return_value=[]), \
             patch.object(app, "run_powercfg", return_value=None), \
             patch.object(app, "save_runtime_state", side_effect=PermissionError("fixture: disk locked")):
            self.assertFalse(rt.apply_profile("performance"))
        rt._update_tray_status.assert_called_once_with(rebuild_menu=True)
        self.assertIn("fixture: disk locked", rt.show_popup.call_args_list[-1].args[0])
        self.assertNotIn("fixture: tray backend failed", rt.show_popup.call_args_list[-1].args[0])
        self.assertFalse(self.state_path.exists())

    def test_startup_reapply_persistence_failure_refreshes_actual_tray(self):
        self.seed_state()
        rt = self.runtime()
        rt.tray_icon = MagicMock()
        rt.show_popup = MagicMock()
        plans, resolve, active = self.os_reads()
        with plans, resolve, active:
            rt.tray_icon.title = rt._tray_title()
            with patch.object(app, "apply_profile_settings", return_value=[]), \
                 patch.object(app, "save_runtime_state", side_effect=PermissionError("fixture: state denied")):
                rt._apply_active_profile_settings_only()
            self.assertEqual(rt.tray_icon.title, rt._tray_title())
            self.assertIn("teilweise angewendet", rt.tray_icon.title)
            self.assertEqual(rt.tray_icon.update_menu.call_count, 1)
            self.assertFalse(self.state_path.exists())
            self.assertIn("fixture: state denied", rt.show_popup.call_args_list[-1].args[0])
            self.assertTrue(rt.show_popup.call_args_list[-1].kwargs["error"])

    def test_powercfg_setactive_failure_refreshes_unknown_tray_after_partial_effect(self):
        """CR-DD7-01: /setactive can fail after CPU settings took effect."""
        self.old["profiles"]["performance"]["plan"]["guid"] = self.guid
        self.seed_state()
        rt = self.runtime()
        rt.is_switching = False
        rt.tray_icon = MagicMock()
        rt.show_popup = MagicMock()
        effects = []
        plans, resolve, active = self.os_reads()
        with plans, resolve, active:
            rt.tray_icon.title = rt._tray_title()
            old_title = rt.tray_icon.title
            with patch.object(app, "apply_profile_settings", side_effect=lambda *_: effects.append("cpu") or []), \
                 patch.object(app, "run_powercfg", side_effect=RuntimeError("fixture: setactive denied")):
                self.assertFalse(rt.apply_profile("performance"))
            self.assertEqual(effects, ["cpu"])
            self.assertNotEqual(rt.tray_icon.title, old_title)
            self.assertEqual(rt.tray_icon.title, rt._tray_title())
            self.assertIn("Unbekannt", rt.tray_icon.title)
            self.assertEqual(rt.tray_icon.update_menu.call_count, 1)
            self.assertIsNone(rt.last_applied_profile_id)
            self.assertFalse(self.state_path.exists())
            self.assertIn("fixture: setactive denied", rt.show_popup.call_args_list[-1].args[0])
            self.assertTrue(rt.show_popup.call_args_list[-1].kwargs["error"])

    def test_cpu_settings_exception_refreshes_unknown_tray(self):
        self.seed_state()
        rt = self.runtime()
        rt.is_switching = False
        rt.tray_icon = MagicMock()
        rt.show_popup = MagicMock()
        plans, resolve, active = self.os_reads()
        with plans, resolve, active:
            rt.tray_icon.title = rt._tray_title()
            with patch.object(app, "apply_profile_settings", side_effect=RuntimeError("fixture: CPU setting denied")), \
                 patch.object(app, "run_powercfg") as powercfg:
                self.assertFalse(rt.apply_profile("performance"))
            powercfg.assert_not_called()
            self.assertEqual(rt.tray_icon.title, rt._tray_title())
            self.assertIn("Unbekannt", rt.tray_icon.title)
            self.assertEqual(rt.tray_icon.update_menu.call_count, 1)
            self.assertFalse(self.state_path.exists())
            self.assertIn("fixture: CPU setting denied", rt.show_popup.call_args_list[-1].args[0])

    def test_failed_setactive_keeps_original_error_if_tray_refresh_throws(self):
        self.seed_state()
        rt = self.runtime()
        rt.is_switching = False
        rt.show_popup = MagicMock()
        rt._update_tray_status = MagicMock(side_effect=RuntimeError("fixture: tray failed"))
        plans, resolve, active = self.os_reads()
        with plans, resolve, active, \
             patch.object(app, "apply_profile_settings", return_value=[]), \
             patch.object(app, "run_powercfg", side_effect=RuntimeError("fixture: setactive failed")):
            self.assertFalse(rt.apply_profile("performance"))
        rt._update_tray_status.assert_called_once_with(rebuild_menu=True)
        self.assertIn("fixture: setactive failed", rt.show_popup.call_args_list[-1].args[0])
        self.assertNotIn("fixture: tray failed", rt.show_popup.call_args_list[-1].args[0])
        self.assertFalse(self.state_path.exists())

    def test_startup_reapply_failed_settings_refreshes_unknown_tray(self):
        self.seed_state()
        rt = self.runtime()
        rt.tray_icon = MagicMock()
        rt.show_popup = MagicMock()
        plans, resolve, active = self.os_reads()
        with plans, resolve, active:
            rt.tray_icon.title = rt._tray_title()
            with patch.object(app, "apply_profile_settings", side_effect=RuntimeError("fixture: startup CPU failure")), \
                 patch.object(app, "save_runtime_state") as save:
                rt._apply_active_profile_settings_only()
            save.assert_not_called()
            self.assertEqual(rt.tray_icon.title, rt._tray_title())
            self.assertIn("Unbekannt", rt.tray_icon.title)
            self.assertEqual(rt.tray_icon.update_menu.call_count, 1)
            self.assertFalse(self.state_path.exists())
            self.assertIn("fixture: startup CPU failure", rt.show_popup.call_args_list[-1].args[0])

    def test_unremovable_old_state_blocks_os_writes(self):
        self.seed_state()
        rt = self.runtime()
        rt.is_switching = False
        rt.show_popup = MagicMock()
        plans, resolve, active = self.os_reads()
        with plans, resolve, active, \
             patch.object(app.Path, "unlink", side_effect=PermissionError("fixture: delete denied")), \
             patch.object(app, "apply_profile_settings") as settings, \
             patch.object(app, "run_powercfg") as powercfg:
            self.assertFalse(rt.apply_profile("performance"))
        settings.assert_not_called()
        powercfg.assert_not_called()
        self.assertTrue(self.state_path.exists())
        self.assertEqual(rt.last_applied_profile_id, "summer")

    def test_successful_apply_shared_guid_persists_new_identity_for_restart(self):
        self.old["profiles"]["performance"]["plan"]["guid"] = self.guid
        self.seed_state()
        rt = self.runtime()
        rt.is_switching = False
        rt.show_popup = MagicMock()
        rt._update_tray_status = lambda **_kw: True
        plans, resolve, active = self.os_reads()
        with plans, resolve, active, \
             patch.object(app, "apply_profile_settings", return_value=[]), \
             patch.object(app, "run_powercfg", return_value=None):
            self.assertTrue(rt.apply_profile("performance"))
            self.assertEqual(app.load_runtime_state()["active_profile_id"], "performance")
            restart = self.runtime()
            restart.last_applied_profile_id = None
            restart._restore_runtime_profile_state()
            self.assertEqual(restart.last_applied_profile_id, "performance")
            self.assertEqual(restart.last_apply_status, "success")

    def test_startup_settings_reapply_persist_failure_clears_old_identity(self):
        self.seed_state()
        rt = self.runtime()
        rt._detect_active_profile_id = lambda: "summer"
        rt.show_popup = MagicMock()
        rt._update_tray_status = lambda **_kw: True
        with patch.object(app, "get_active_plan_guid", return_value=self.guid), \
             patch.object(app, "apply_profile_settings", return_value=[]), \
             patch.object(app, "save_runtime_state", side_effect=PermissionError("fixture: state denied")):
            rt._apply_active_profile_settings_only()
        self.assertFalse(self.state_path.exists())
        self.assertEqual(rt.last_apply_status, "degraded")
        self.assertTrue(rt.show_popup.called)


if __name__ == "__main__":
    unittest.main()
