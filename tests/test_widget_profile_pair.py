"""Three-plus ePlan profiles with exactly two user-selected widget identities."""
import copy
import queue
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power_plan_switcher as app


class WidgetProfilePairTests(unittest.TestCase):
    def setUp(self):
        self.config = copy.deepcopy(app.DEFAULT_CONFIG)
        self.config["profiles"]["profile_1"] = copy.deepcopy(self.config["profiles"]["summer"])
        self.config["profiles"]["profile_1"]["display_name"] = "Drittes Profil"
        self.config["app"]["profile_order"] = ["summer", "performance", "profile_1"]
        self.config["app"]["taskbar_widget"]["enabled"] = True

    def test_visual_role_follows_selected_ids_not_windows_guids(self):
        pair = ("summer", "performance")
        self.assertEqual(app.widget_role_for_profile("summer", pair), "first")
        self.assertEqual(app.widget_role_for_profile("performance", pair), "second")
        self.assertEqual(app.widget_role_for_profile("profile_1", pair), "other")
        self.assertEqual(app.widget_role_for_profile("profile_1", ("profile_1", "summer")), "first")
        self.assertEqual(app.widget_role_for_profile("summer", ("profile_1", "summer")), "second")
        self.assertEqual(app.widget_role_for_profile("performance", ("profile_1", "summer")), "other")
        self.assertEqual(app.widget_role_for_profile("summer", pair, enabled=False), "other")

    def test_legacy_three_profiles_defaults_to_first_two(self):
        self.assertEqual(app.widget_profile_pair(self.config), ("summer", "performance"))
        app.validate_config(self.config)

    def test_explicit_pair_can_select_third(self):
        self.config["app"]["taskbar_widget"]["profile_ids"] = ["profile_1", "performance"]
        self.assertEqual(app.widget_profile_pair(self.config), ("profile_1", "performance"))
        app.validate_config(self.config)

    def test_shared_plan_guid_does_not_collapse_distinct_profiles(self):
        self.config["profiles"]["profile_1"]["plan"]["guid"] = self.config["profiles"]["summer"]["plan"]["guid"]
        self.config["app"]["taskbar_widget"]["profile_ids"] = ["summer", "profile_1"]
        self.assertEqual(app.widget_profile_pair(self.config), ("summer", "profile_1"))
        app.validate_config(self.config)

    def test_duplicate_or_disabled_pair_is_rejected(self):
        for pair in (["summer", "summer"], ["summer", "missing"], ["summer"], ["summer", None]):
            with self.subTest(pair=pair):
                c = copy.deepcopy(self.config)
                c["app"]["taskbar_widget"]["profile_ids"] = pair
                with self.assertRaises(ValueError):
                    app.validate_config(c)
        self.config["profiles"]["performance"]["enabled"] = False
        self.config["app"]["taskbar_widget"]["profile_ids"] = ["summer", "performance"]
        with self.assertRaises(ValueError):
            app.validate_config(self.config)

    def test_invalid_explicit_selection_never_silently_chooses_another(self):
        self.config["app"]["taskbar_widget"]["profile_ids"] = ["missing", "performance"]
        self.assertIsNone(app.widget_profile_pair(self.config))

    def test_poll_dispatches_only_selected_profiles_into_existing_action_owner(self):
        owner = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        owner.config = self.config
        owner.action_queue = queue.Queue()
        owner._widget_command_events = [10, 20]
        kernel = MagicMock()
        kernel.WaitForSingleObject.side_effect = lambda handle, timeout: 0
        with patch.object(app.ctypes, "windll", create=True) as dll:
            dll.kernel32 = kernel
            owner._poll_widget_command_events()
        self.assertEqual(owner.action_queue.get_nowait(), ("apply_profile", "summer"))
        self.assertEqual(owner.action_queue.get_nowait(), ("apply_profile", "performance"))
        self.assertTrue(owner.action_queue.empty())

    def test_third_profile_can_be_explicit_widget_target(self):
        self.config["app"]["taskbar_widget"]["profile_ids"] = ["performance", "profile_1"]
        owner = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        owner.config = self.config
        owner.action_queue = queue.Queue()
        owner._widget_command_events = [10, 20]
        kernel = MagicMock()
        kernel.WaitForSingleObject.side_effect = [0, 0]
        with patch.object(app.ctypes, "windll", create=True) as dll:
            dll.kernel32 = kernel
            owner._poll_widget_command_events()
        self.assertEqual(owner.action_queue.get_nowait(), ("apply_profile", "performance"))
        self.assertEqual(owner.action_queue.get_nowait(), ("apply_profile", "profile_1"))

    def test_widget_disabled_discards_pending_signals(self):
        self.config["app"]["taskbar_widget"]["enabled"] = False
        owner = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        owner.config = self.config
        owner.action_queue = queue.Queue()
        owner._widget_command_events = [10, 20]
        kernel = MagicMock()
        kernel.WaitForSingleObject.return_value = 0
        with patch.object(app.ctypes, "windll", create=True) as dll:
            dll.kernel32 = kernel
            owner._poll_widget_command_events()
        self.assertTrue(owner.action_queue.empty())

    def test_invalid_pair_drops_event_without_power_write(self):
        self.config["app"]["taskbar_widget"]["profile_ids"] = ["missing", "performance"]
        owner = app.PowerPlanSwitcherApp.__new__(app.PowerPlanSwitcherApp)
        owner.config = self.config
        owner.action_queue = queue.Queue()
        owner._widget_command_events = [10, 20]
        kernel = MagicMock()
        kernel.WaitForSingleObject.return_value = 0
        with patch.object(app.ctypes, "windll", create=True) as dll:
            dll.kernel32 = kernel
            owner._poll_widget_command_events()
        self.assertTrue(owner.action_queue.empty())

    def test_widget_has_no_third_party_sources_or_packages(self):
        root = Path(__file__).resolve().parents[1]
        widget = root / "widget/EPlanTaskbarWidget"
        self.assertFalse((widget / "THIRD_PARTY_NOTICES.md").exists())
        self.assertFalse((widget / "UPSTREAM-MIT-LICENSE.txt").exists())
        project = (widget / "EPlanTaskbarWidget.csproj").read_text(encoding="utf-8")
        self.assertNotIn("PackageReference", project)
        self.assertNotIn("THIRD_PARTY", project)
        self.assertNotIn("UPSTREAM", project)
        for path in [*widget.glob("*.cs"), widget / "README.md", widget / "EPlanTaskbarWidget.csproj"]:
            text = path.read_text(encoding="utf-8").lower()
            for forbidden in ("codex-usage-widget", "ognjeeen", "third_party_notices", "upstream-mit", "derived from", "adapted in concept", "minimixer"):
                self.assertNotIn(forbidden, text, f"{forbidden!r} still referenced in {path.name}")


if __name__ == "__main__":
    unittest.main()
