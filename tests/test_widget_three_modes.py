"""Independent startup matrix for all three valid taskbar-widget settings."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power_plan_switcher as app


class WidgetThreeModesTests(unittest.TestCase):
    def _startup(self, enabled, autostart, existing_run=False):
        owner = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        owner.config = copy.deepcopy(app.DEFAULT_CONFIG)
        owner.config["app"]["taskbar_widget"] = {
            "enabled": enabled, "autostart": autostart,
        }
        actions = []
        with patch.object(app, "is_widget_autostart_enabled", return_value=existing_run), \
             patch.object(app, "set_widget_autostart_enabled",
                          side_effect=lambda value: actions.append(("run", value))), \
             patch.object(app, "sync_widget_runtime",
                          side_effect=lambda value: actions.append(("runtime", value))):
            owner._sync_widget_at_startup()
        return actions

    def test_off_no_run_entry_and_widget_stopped(self):
        self.assertEqual(self._startup(False, False), [("runtime", False)])

    def test_off_removes_stale_legacy_autostart(self):
        self.assertEqual(
            self._startup(False, False, existing_run=True),
            [("run", False), ("runtime", False)],
        )

    def test_enabled_without_autostart_does_not_launch_or_kill(self):
        self.assertEqual(self._startup(True, False), [])

    def test_enabled_without_autostart_removes_old_run_but_preserves_process(self):
        self.assertEqual(self._startup(True, False, existing_run=True), [("run", False)])

    def test_enabled_with_autostart_launches_and_registers(self):
        self.assertEqual(
            self._startup(True, True),
            [("run", True), ("runtime", True)],
        )

    def test_enabled_with_autostart_reuses_existing_run_and_launches(self):
        self.assertEqual(
            self._startup(True, True, existing_run=True),
            [("runtime", True)],
        )

    def test_legacy_config_missing_flag_stops_widget(self):
        owner = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        owner.config = copy.deepcopy(app.DEFAULT_CONFIG)
        del owner.config["app"]["taskbar_widget"]
        actions = []
        with patch.object(app, "is_widget_autostart_enabled", return_value=False), \
             patch.object(app, "sync_widget_runtime", side_effect=lambda x: actions.append(x)):
            owner._sync_widget_at_startup()
        self.assertEqual(actions, [False])


if __name__ == "__main__":
    unittest.main()
