"""Isolated editor tests: real Tk widgets, mocked powercfg/registry/config side effects."""
import sys
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power_plan_switcher as appmod

BALANCED = appmod.BALANCED_GUID
ULTIMATE = appmod.ULTIMATE_GUID
PLANS = [
    {"guid": BALANCED, "name": "Ausbalanciert", "active": False},
    {"guid": ULTIMATE, "name": "Ultimative Leistung", "active": True},
]


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.cfg = appmod.deep_copy_json(appmod.DEFAULT_CONFIG)
        self.app = SimpleNamespace(
            root=self.root,
            config=self.cfg,
            language="de",
            cpu_info={"name": "Test CPU", "logical_processors": 8,
                      "vendor_family": "Test", "architecture": "AMD64"},
            t=lambda key, **kw: appmod.translate(self.cfg, key, **kw),
            cpu_capability_text=lambda: "Test capabilities",
            safe_list_power_plans=lambda show_error=False: PLANS,
            reload_config=lambda **kw: True,
            apply_profile=lambda pid: False,
        )
        self.patches = [
            patch.object(appmod, "is_autostart_enabled", return_value=False),
            patch.object(appmod, "list_power_plans", return_value=PLANS),
            patch.object(appmod, "get_active_plan_guid", return_value=ULTIMATE),
        ]
        for patcher in self.patches:
            patcher.start()
        self.editor = appmod.ConfigEditor(self.app)
        self.root.update()

    def tearDown(self):
        self.editor.close()
        self.root.destroy()
        for patcher in reversed(self.patches):
            patcher.stop()

    def widgets_of_type(self, cls, parent=None):
        found = []
        def walk(widget):
            if isinstance(widget, cls):
                found.append(widget)
            for child in widget.winfo_children():
                walk(child)
        walk(parent if parent is not None else self.editor.window)
        return found

    def test_three_profiles_widget_pair_saved_by_stable_ids(self):
        e = self.editor
        e.add_profile()
        self.assertEqual(len(e.profile_order), 3)
        self.assertEqual(len(e.widget_profile_map), 3)
        by_id = {pid: label for label, pid in e.widget_profile_map.items()}
        e.variables["taskbar_widget.enabled"].set(True)
        e.variables["taskbar_widget.first"].set(by_id["summer"])
        e.variables["taskbar_widget.second"].set(by_id["profile_1"])
        committed = []
        with patch.object(appmod, "widget_executable_path", return_value=Path("C:/mock/widget.exe")), \
             patch.object(Path, "is_file", return_value=True), \
             patch.object(appmod, "write_json_atomic", side_effect=lambda _path, cfg: committed.append(cfg)), \
             patch.object(appmod, "is_widget_autostart_enabled", return_value=False), \
             patch.object(appmod, "sync_widget_runtime"), \
             patch.object(appmod.messagebox, "showinfo"), \
             patch.object(appmod.messagebox, "showerror") as errors:
            e.save()
        errors.assert_not_called()
        self.assertEqual(committed[-1]["app"]["taskbar_widget"]["profile_ids"], ["summer", "profile_1"])
        self.assertEqual(len(committed[-1]["profiles"]), 3)

    def test_three_profiles_same_widget_selection_rejected(self):
        e = self.editor
        e.add_profile()
        by_id = {pid: label for label, pid in e.widget_profile_map.items()}
        e.variables["taskbar_widget.enabled"].set(True)
        e.variables["taskbar_widget.first"].set(by_id["summer"])
        e.variables["taskbar_widget.second"].set(by_id["summer"])
        with patch.object(appmod, "widget_executable_path", return_value=Path("C:/mock/widget.exe")), \
             patch.object(Path, "is_file", return_value=True), \
             patch.object(appmod, "write_json_atomic") as writer, \
             patch.object(appmod.messagebox, "showerror") as errors:
            e.save()
        writer.assert_not_called()
        errors.assert_called()

    def test_widget_roles_follow_selected_profile_ids(self):
        e = self.editor
        e.add_profile()
        by_id = {pid: name for name, pid in e.widget_profile_map.items()}
        self.assertEqual(e.widget_role_labels["summer"].cget("text").strip(), e.t("widget_role_first"))
        self.assertEqual(e.widget_role_labels["profile_1"].cget("text").strip(), e.t("widget_role_other"))
        e.variables["taskbar_widget.first"].set(by_id["profile_1"])
        e.variables["taskbar_widget.second"].set(by_id["summer"])
        self.root.update()
        self.assertEqual(e.widget_role_labels["profile_1"].cget("text").strip(), e.t("widget_role_first"))
        self.assertEqual(e.widget_role_labels["summer"].cget("text").strip(), e.t("widget_role_second"))
        self.assertEqual(e.widget_role_labels["performance"].cget("text").strip(), e.t("widget_role_other"))
        self.assertEqual(e.main_notebook.tab(e.profile_tabs["performance"], "image"),
                         (str(e.widget_role_images["other"]),))
        e.profile_variables["profile_1"]["enabled"].set(False)
        self.assertEqual(e.widget_role_labels["profile_1"].cget("text").strip(), e.t("widget_role_other"))

    def test_tab_role_icons_use_widget_vector_geometry(self):
        import re
        from pathlib import Path
        e = self.editor
        source = (Path(__file__).resolve().parents[1] / "widget/EPlanTaskbarWidget/WidgetWindow.cs").read_text(encoding="utf-8")
        leaf = re.search(r'LeafIconGeometry\s*=\s*\n?\s*"([^"]+)"', source)
        bolt = re.search(r'BoltIconGeometry\s*=\s*"([^"]+)"', source)
        self.assertIsNotNone(leaf)
        self.assertIsNotNone(bolt)
        self.assertEqual(leaf.group(1), appmod.WIDGET_LEAF_ICON_GEOMETRY)
        self.assertEqual(bolt.group(1), appmod.WIDGET_BOLT_ICON_GEOMETRY)
        self.assertGreater(len(appmod.widget_icon_polygon(appmod.WIDGET_LEAF_ICON_GEOMETRY)), 50)
        self.assertEqual(len(appmod.widget_icon_polygon(appmod.WIDGET_BOLT_ICON_GEOMETRY)), 6)
        rendered = {role: appmod.render_widget_role_icon(role).tobytes() for role in ("first", "second", "other")}
        self.assertEqual(len(set(rendered.values())), 3)
        self.assertEqual(e.widget_role_images["first"].width(), 20)
        self.assertEqual(e.widget_role_images["first"].height(), 20)

    def test_widget_setting_is_opt_in_and_autostart_requires_enable(self):
        e = self.editor
        self.assertFalse(e.variables["taskbar_widget.enabled"].get())
        self.assertFalse(e.variables["taskbar_widget.autostart"].get())
        e.variables["taskbar_widget.enabled"].set(True)
        e.variables["taskbar_widget.autostart"].set(True)
        self.assertTrue(e.variables["taskbar_widget.autostart"].get())
        e.variables["taskbar_widget.enabled"].set(False)
        self.assertFalse(e.variables["taskbar_widget.autostart"].get())

    def test_widget_enabled_save_starts_only_after_config_commit(self):
        e = self.editor
        e.variables["taskbar_widget.enabled"].set(True)
        e.variables["taskbar_widget.autostart"].set(True)
        events = []
        with patch.object(appmod, "widget_executable_path", return_value=Path("C:/mock/widget.exe")), \
             patch.object(Path, "is_file", return_value=True), \
             patch.object(appmod, "is_widget_autostart_enabled", return_value=False), \
             patch.object(appmod, "write_json_atomic", side_effect=lambda *_: events.append("config")), \
             patch.object(appmod, "set_widget_autostart_enabled", side_effect=lambda enabled: events.append(f"registry:{enabled}")), \
             patch.object(appmod, "sync_widget_runtime", side_effect=lambda enabled: events.append(f"runtime:{enabled}")), \
             patch.object(appmod.messagebox, "showinfo"), \
             patch.object(appmod.messagebox, "showerror") as errors:
            e.save()
        self.assertEqual(events, ["config", "registry:True", "runtime:True"])
        errors.assert_not_called()

    def test_missing_widget_blocks_widget_enable_before_config_write(self):
        e = self.editor
        e.variables["taskbar_widget.enabled"].set(True)
        with patch.object(appmod, "widget_executable_path", return_value=Path("C:/missing/widget.exe")), \
             patch.object(Path, "is_file", return_value=False), \
             patch.object(appmod, "write_json_atomic") as writer, \
             patch.object(appmod, "set_widget_autostart_enabled") as registry, \
             patch.object(appmod.messagebox, "showerror") as errors:
            e.save()
        writer.assert_not_called()
        registry.assert_not_called()
        errors.assert_called_once()

    def test_single_scroll_container_per_main_tab(self):
        editor = self.editor
        # Only general and two profile tabs own canvases, none inside AC/DC.
        self.assertEqual(len(self.widgets_of_type(tk.Canvas)), 3)
        for tab in editor.profile_tabs.values():
            self.assertEqual(len(self.widgets_of_type(tk.Canvas, tab)), 1)
        self.assertEqual(len(self.widgets_of_type(tk.Canvas, editor.plans_tab)), 0)
        self.assertFalse(editor.window.bind_all("<MouseWheel>"))

    def test_scroll_wheel_moves_only_current_page(self):
        editor = self.editor
        notebook = editor.main_notebook
        notebook.select(editor.profile_tabs["summer"])
        self.root.update()
        canvas = self.widgets_of_type(tk.Canvas, editor.profile_tabs["summer"])[0]
        before = canvas.yview()[0]
        self.assertLess(canvas.yview()[1], 1.0, "Profile should scroll at compact dimensions")
        # Child widget wheel dispatch through owning toplevel, never bind_all.
        event = SimpleNamespace(widget=self.widgets_of_type(tk.Canvas, editor.profile_tabs["summer"])[0],
                                delta=-120)
        self.assertEqual(editor._route_mousewheel(event), "break")
        self.root.update()
        self.assertGreater(canvas.yview()[0], before)
        canvas.yview_moveto(0.0)
        self.root.update()
        canvas.event_generate("<MouseWheel>", delta=-120, x=20, y=20)
        self.root.update()
        self.assertGreater(canvas.yview()[0], before, "Tk wheel binding must scroll the actual viewport")
        self.assertIsNone(editor._route_mousewheel(SimpleNamespace(widget=editor.window, delta=-120)))

    def test_profile_notes_do_not_obscure_general_and_plan_management(self):
        e = self.editor
        self.assertFalse(e._footer_profile_note.winfo_ismapped())
        self.assertFalse(e._footer_time_note.winfo_ismapped())
        e.main_notebook.select(e.profile_tabs["summer"])
        self.root.update()
        self.assertTrue(e._footer_profile_note.winfo_ismapped())
        self.assertTrue(e._footer_time_note.winfo_ismapped())
        e.main_notebook.select(e.plans_tab)
        self.root.update()
        self.assertFalse(e._footer_profile_note.winfo_ismapped())
        self.assertFalse(e._footer_time_note.winfo_ismapped())
        e.main_notebook.select(e.profile_tabs["performance"])
        self.root.update()
        self.assertTrue(e._footer_profile_note.winfo_ismapped())

    def test_responsive_action_label_and_help_wrapping(self):
        e = self.editor
        e.window.geometry("760x560")
        self.root.update()
        e._full_action_width = 10000
        e._fit_editor_chrome(SimpleNamespace(widget=e.window, width=760))
        self.assertEqual(e.save_apply_button.cget("text"), e.t("save_apply_compact"))
        self.assertEqual(int(e._help_label.cget("wraplength")), 728)
        e._fit_editor_chrome(SimpleNamespace(widget=e.window, width=12000))
        self.assertEqual(e.save_apply_button.cget("text"), e.t("save_apply"))

    def test_compact_window_preserves_general_scroll_and_save_actions(self):
        e = self.editor
        e.window.geometry("760x560")
        e.main_notebook.select(0)
        self.root.update()
        general = self.widgets_of_type(tk.Canvas, e.main_notebook)[0]
        self.assertLess(general.yview()[1], 1.0)
        self.assertEqual(len(self.widgets_of_type(tk.Canvas)), 3)
        self.assertFalse(hasattr(e, "_section_bar"))
        footer_buttons = self.widgets_of_type(appmod.ttk.Button, e.window)
        save_button = next(button for button in footer_buttons if button.cget("text") == e.t("save"))
        self.assertTrue(save_button.winfo_ismapped())
        self.assertLessEqual(
            save_button.winfo_rooty() + save_button.winfo_height(),
            e.window.winfo_rooty() + e.window.winfo_height(),
        )
        general.event_generate("<MouseWheel>", delta=-120, x=10, y=10)
        self.root.update()
        self.assertGreater(general.yview()[0], 0.0)
        e.main_notebook.select(e.profile_tabs["summer"])
        self.root.update()
        self.assertTrue(e.save_apply_button.winfo_ismapped())
        e.main_notebook.select(0)
        self.root.update()
        self.assertFalse(hasattr(e, "_section_bar"))

    def test_mousewheel_over_process_text_reaches_outer_page(self):
        e = self.editor
        e.main_notebook.select(0)
        e.variables["dynamic_switch.mode"].set(e.t("automatic_mode_load"))
        e._update_dynamic_control_state()
        self.root.update()
        canvas = self.widgets_of_type(tk.Canvas, e.main_notebook)[0]
        text = e.dynamic_text_widgets["load_process_patterns"]
        self.assertTrue(text.winfo_ismapped())
        self.assertGreaterEqual(text.yview()[1], 0.99)
        initial = canvas.yview()[0]
        text.event_generate("<MouseWheel>", delta=-120, x=10, y=10)
        self.root.update()
        self.assertGreater(canvas.yview()[0], initial, "Wheel over a short Text should scroll the containing page")

    def test_action_only_on_profile_tabs(self):
        e = self.editor
        self.assertEqual(str(e.save_apply_button.cget("state")), "disabled")
        e.main_notebook.select(e.profile_tabs["summer"])
        self.root.update()
        self.assertEqual(str(e.save_apply_button.cget("state")), "normal")
        e.main_notebook.select(e.plans_tab)
        self.root.update()
        self.assertEqual(str(e.save_apply_button.cget("state")), "disabled")
        self.assertEqual(str(e.dynamic_manual_override_check.cget("state")), "disabled")
        e.variables["dynamic_switch.mode"].set(e.t("automatic_mode_load"))
        e._update_dynamic_control_state()
        self.assertEqual(str(e.dynamic_manual_override_check.cget("state")), "normal")

    def test_plan_protection_preserves_saved_unsaved_profile(self):
        e = self.editor
        self.assertTrue(e._profile_uses_guid(BALANCED))
        # Mimic unsaved deletion of a saved profile.
        e.working_profiles.pop("summer")
        e.profile_order.remove("summer")
        self.assertTrue(e._profile_uses_guid(BALANCED))
        selected = PLANS[0]
        e._selected_plan = lambda: selected
        with patch.object(appmod.messagebox, "askyesno", return_value=True), \
             patch.object(appmod.messagebox, "showerror") as err, \
             patch.object(appmod, "remove_power_plan") as delete:
            e.remove_selected_plan()
            delete.assert_not_called()
            err.assert_called_once()

    def test_ambiguous_saved_alias_blocks_all_candidate_deletions(self):
        e = self.editor
        extra = [
            {"guid": "11111111-1111-1111-1111-111111111111", "name": "Matched plan A", "active": False},
            {"guid": "22222222-2222-2222-2222-222222222222", "name": "Matched plan B", "active": False},
        ]
        e.app.config["profiles"]["ambiguous"] = {
            "display_name": "Legacy",
            "plan": {"guid": "missing", "name_contains": ["Matched"]},
        }
        e.app.safe_list_power_plans = lambda show_error=False: PLANS + extra
        self.assertTrue(e._profile_uses_guid(extra[0]["guid"]))
        self.assertTrue(e._profile_uses_guid(extra[1]["guid"]))

    def test_unused_plan_may_still_be_deleted_after_confirmation(self):
        e = self.editor
        other = {"guid": "11111111-1111-1111-1111-111111111111",
                 "name": "Unused test plan", "active": False}
        e._selected_plan = lambda: other
        e.app.safe_list_power_plans = lambda show_error=False: PLANS + [other]
        e.app.show_popup = lambda text: None
        self.assertFalse(e._profile_uses_guid(other["guid"]))
        with patch.object(appmod.messagebox, "askyesno", return_value=True), \
             patch.object(appmod.messagebox, "showerror") as err, \
             patch.object(appmod, "remove_power_plan") as delete, \
             patch.object(e, "refresh_plan_views"):
            e.remove_selected_plan()
            delete.assert_called_once_with(other["guid"])
            err.assert_not_called()

    def test_plan_that_becomes_active_during_confirmation_is_protected(self):
        e = self.editor
        other = {"guid": "11111111-1111-1111-1111-111111111111",
                 "name": "Unused test plan", "active": False}
        e._selected_plan = lambda: other
        e.app.safe_list_power_plans = lambda show_error=False: PLANS + [other]
        with patch.object(appmod, "get_active_plan_guid", side_effect=[ULTIMATE, other["guid"]]), \
             patch.object(appmod.messagebox, "askyesno", return_value=True), \
             patch.object(appmod.messagebox, "showerror") as err, \
             patch.object(appmod, "remove_power_plan") as delete:
            e.remove_selected_plan()
            delete.assert_not_called()
            err.assert_called_once()
            self.assertIn(e.t("cannot_remove_active"), err.call_args.args[1])

    def test_unsaved_selection_of_new_plan_is_protected(self):
        e = self.editor
        other_guid = "11111111-1111-1111-1111-111111111111"
        e.plan_values["Selected new test plan"] = other_guid
        e.profile_variables["summer"]["plan_selection"].set("Selected new test plan")
        e.app.safe_list_power_plans = lambda show_error=False: PLANS + [
            {"guid": other_guid, "name": "New test plan", "active": False}
        ]
        self.assertTrue(e._profile_uses_guid(other_guid))

    def test_successful_save_keeps_editor_open_until_user_closes(self):
        e = self.editor
        with patch.object(appmod, "write_json_atomic"), \
             patch.object(appmod, "set_autostart_enabled"), \
             patch.object(appmod.messagebox, "showinfo") as success, \
             patch.object(appmod.messagebox, "showerror") as err:
            e.save()
            success.assert_called_once()
            err.assert_not_called()
            self.assertTrue(e.window.winfo_exists())
        e.close()
        self.assertFalse(e.window.winfo_exists())

    def test_language_switch_rebuilds_editor_and_switching_back_saves(self):
        e = self.editor
        committed = []

        def write_config(_path, config):
            committed.append(appmod.deep_copy_json(config))

        def reload_config(**_kwargs):
            self.cfg = appmod.deep_copy_json(committed[-1])
            self.app.config = self.cfg
            return True

        e.app.reload_config = reload_config
        with patch.object(appmod, "write_json_atomic", side_effect=write_config), \
             patch.object(appmod, "set_autostart_enabled"), \
             patch.object(appmod, "sync_widget_runtime"), \
             patch.object(appmod.messagebox, "showinfo"), \
             patch.object(appmod.messagebox, "showerror") as errors:
            e.variables["language"].set("English")
            e.save()
            errors.assert_not_called()
            self.assertEqual(self.app.config["app"]["language"], "en")
            self.assertEqual(e._ui_language, "en")
            self.assertEqual(e.variables["language"].get(), "English")
            self.assertEqual(e._help_label.cget("text"), appmod.translate(self.app.config, "editor_help"))
            self.assertEqual(
                e.profile_variables["summer"]["processor_boost_mode_ac"].get(),
                appmod.translate(self.app.config, "boost_0"),
            )

            e.variables["language"].set("Deutsch")
            e.save()
            errors.assert_not_called()
            self.assertEqual(self.app.config["app"]["language"], "de")
            self.assertEqual(e._ui_language, "de")
            self.assertEqual(e.variables["language"].get(), "Deutsch")
            self.assertEqual(e._help_label.cget("text"), appmod.translate(self.app.config, "editor_help"))
            self.assertEqual(
                e.profile_variables["summer"]["processor_boost_mode_ac"].get(),
                appmod.translate(self.app.config, "boost_0"),
            )
            self.assertTrue(e.window.winfo_exists())

    def test_language_dropdown_previews_live_without_saving_or_losing_edits(self):
        e = self.editor
        original_config = appmod.deep_copy_json(self.app.config)

        def label_for(mapping, value):
            return next(label for label, candidate in mapping.items() if candidate == value)

        def set_language(display):
            combo = e.language_combo
            self.assertIsNotNone(combo)
            combo.set(display)
            combo.event_generate("<<ComboboxSelected>>")
            self.root.update()
            self.assertIsNotNone(e.language_combo)
            self.assertIsNotNone(e.main_notebook)

        # Unsaved edits across the general tab, a newly added profile and plan selection.
        e.variables["autostart"].set(True)
        e.variables["hotkey.key"].set("F11")
        e.variables["show_startup_popup"].set(False)
        e.variables["popup.hold_ms"].set("1234")
        e.variables["dynamic_switch.mode"].set(label_for(e.dynamic_mode_map, "load"))
        e._update_dynamic_control_state()
        e.variables["dynamic_switch.idle.idle_minutes"].set("42")
        e.variables["dynamic_switch.load.cpu_high_percent"].set("77")
        e.dynamic_text_widgets["always_process_patterns"].insert("1.0", "game.exe\n")
        e.add_profile()
        e.profile_variables["profile_1"]["display_name"].set("Mein Profil")
        e.profile_variables["summer"]["display_name"].set("Sommer Umbenannt")
        e.profile_variables["summer"]["enabled"].set(False)
        e.profile_variables["profile_1"]["processor_min_ac_percent"].set("17")
        e.profile_variables["profile_1"]["processor_boost_mode_ac"].set(label_for(e._boost_labels(), 2))
        e.profile_variables["profile_1"]["cooling_policy_dc"].set(label_for(e._cooling_labels(), 1))
        e.profile_variables["profile_1"]["core_parking_mode_ac"].set(label_for(e._parking_labels(), "custom"))
        e.profile_variables["profile_1"]["energy_preference_enabled_ac"].set(True)
        e.profile_variables["profile_1"]["energy_preference_ac_percent"].set("63")
        ultimate_display = next(display for display, guid in e.plan_values.items() if guid == ULTIMATE)
        e.profile_variables["profile_1"]["plan_selection"].set(ultimate_display)
        e.variables["taskbar_widget.enabled"].set(True)
        e.variables["taskbar_widget.autostart"].set(True)
        e.variables["taskbar_widget.first"].set(label_for(e.widget_profile_map, "profile_1"))
        e.variables["taskbar_widget.second"].set(label_for(e.widget_profile_map, "performance"))
        e.variables["dynamic_switch.idle.active_profile_id"].set(label_for(e.dynamic_profile_map, "profile_1"))
        e.variables["dynamic_switch.idle.idle_profile_id"].set(label_for(e.dynamic_profile_map, "summer"))
        e.main_notebook.select(0)
        self.root.update()

        committed = []

        def write_config(_path, config):
            committed.append(appmod.deep_copy_json(config))

        def reload_config(**_kwargs):
            self.cfg = appmod.deep_copy_json(committed[-1])
            self.app.config = self.cfg
            return True

        reload_mock = Mock(side_effect=reload_config)
        e.app.reload_config = reload_mock
        with patch.object(appmod, "write_json_atomic", side_effect=write_config) as writer, \
             patch.object(appmod, "set_autostart_enabled") as autostart_registry, \
             patch.object(appmod, "set_widget_autostart_enabled") as widget_registry, \
             patch.object(appmod, "sync_widget_runtime") as widget_runtime, \
             patch.object(appmod, "widget_executable_path", return_value=Path("C:/mock/widget.exe")), \
             patch.object(appmod, "is_widget_autostart_enabled", return_value=False), \
             patch.object(Path, "is_file", return_value=True), \
             patch.object(appmod.messagebox, "showinfo"), \
             patch.object(appmod.messagebox, "showerror") as errors:
            set_language("English")
            # The preview rebuilds the whole editor without persisting or touching runtime state.
            writer.assert_not_called()
            reload_mock.assert_not_called()
            autostart_registry.assert_not_called()
            widget_registry.assert_not_called()
            widget_runtime.assert_not_called()
            self.assertEqual(self.app.config, original_config)
            self.assertEqual(e._ui_language, "en")
            self.assertEqual(e.variables["language"].get(), "English")
            self.assertEqual(e._help_label.cget("text"), appmod.translate({"app": {"language": "en"}}, "editor_help"))
            self.assertEqual(e._selected_tab_state(), ("general", None))
            self.assertEqual(e.main_notebook.index("current"), 0)
            self.assertTrue(e.window.winfo_exists())

            # All unsaved edits survive the live rebuild and translated choices use the new labels.
            self.assertEqual(e.variables["hotkey.key"].get(), "F11")
            self.assertTrue(e.variables["autostart"].get())
            self.assertFalse(e.variables["show_startup_popup"].get())
            self.assertEqual(e.variables["popup.hold_ms"].get(), "1234")
            self.assertEqual(e.dynamic_mode_map[str(e.variables["dynamic_switch.mode"].get())], "load")
            self.assertEqual(e.variables["dynamic_switch.idle.idle_minutes"].get(), "42")
            self.assertEqual(e.variables["dynamic_switch.load.cpu_high_percent"].get(), "77")
            self.assertIn("game.exe", e.dynamic_text_widgets["always_process_patterns"].get("1.0", "end"))
            self.assertEqual(e.profile_order, ["summer", "performance", "profile_1"])
            self.assertEqual(e.profile_variables["profile_1"]["display_name"].get(), "Mein Profil")
            self.assertEqual(e.profile_variables["summer"]["display_name"].get(), "Sommer Umbenannt")
            self.assertFalse(e.profile_variables["summer"]["enabled"].get())
            self.assertTrue(e.profile_variables["profile_1"]["enabled"].get())
            self.assertEqual(e.profile_variables["profile_1"]["processor_min_ac_percent"].get(), "17")
            boost_labels_en = {label: value for label, value in e._boost_labels().items()}
            cooling_labels_en = {label: value for label, value in e._cooling_labels().items()}
            parking_labels_en = {label: value for label, value in e._parking_labels().items()}
            self.assertNotIn(e.profile_variables["profile_1"]["processor_boost_mode_ac"].get(), ("0 - Deaktiviert", "1 - Aktiviert", "2 - Aggressiv"))
            self.assertEqual(boost_labels_en[e.profile_variables["profile_1"]["processor_boost_mode_ac"].get()], 2)
            self.assertEqual(cooling_labels_en[e.profile_variables["profile_1"]["cooling_policy_dc"].get()], 1)
            self.assertEqual(parking_labels_en[e.profile_variables["profile_1"]["core_parking_mode_ac"].get()], "custom")
            self.assertTrue(e.profile_variables["profile_1"]["energy_preference_enabled_ac"].get())
            self.assertEqual(e.profile_variables["profile_1"]["energy_preference_ac_percent"].get(), "63")
            self.assertEqual(
                e.plan_values[e.profile_variables["profile_1"]["plan_selection"].get()],
                ULTIMATE,
            )
            self.assertTrue(e.variables["taskbar_widget.enabled"].get())
            self.assertTrue(e.variables["taskbar_widget.autostart"].get())
            self.assertEqual(e.widget_profile_map[str(e.variables["taskbar_widget.first"].get())], "profile_1")
            self.assertEqual(e.widget_profile_map[str(e.variables["taskbar_widget.second"].get())], "performance")
            self.assertEqual(e.dynamic_profile_map[str(e.variables["dynamic_switch.idle.active_profile_id"].get())], "profile_1")
            self.assertEqual(e.dynamic_profile_map[str(e.variables["dynamic_switch.idle.idle_profile_id"].get())], "summer")
            self.assertTrue(e.profile_tabs["summer"].winfo_exists())
            self.assertFalse(e.profile_variables["summer"]["enabled"].get())
            self.assertIn(e.t("profile_disabled_suffix"), e._profile_tab_title("summer"))
            # Raw config stays untouched until Save.
            self.assertEqual(self.app.config["app"]["language"], "de")

            set_language("Deutsch")
            self.assertEqual(e._ui_language, "de")
            self.assertEqual(self.app.config, original_config)
            writer.assert_not_called()
            reload_mock.assert_not_called()
            self.assertEqual(e.profile_variables["profile_1"]["display_name"].get(), "Mein Profil")
            self.assertEqual(e.profile_variables["profile_1"]["processor_min_ac_percent"].get(), "17")
            self.assertEqual(
                e._boost_labels()[e.profile_variables["profile_1"]["processor_boost_mode_ac"].get()],
                2,
            )
            self.assertEqual(
                e.widget_profile_map[str(e.variables["taskbar_widget.first"].get())],
                "profile_1",
            )
            self.assertEqual(e._selected_tab_state(), ("general", None))

            # The preview keeps the open profile tab when the user switches on a profile page.
            e.main_notebook.select(e.profile_tabs["profile_1"])
            self.root.update()
            self.assertEqual(e._selected_tab_state(), ("profile", "profile_1"))
            set_language("English")
            self.assertEqual(e._selected_tab_state(), ("profile", "profile_1"))

            # Saving after a live preview commits language and unsaved edits without another rebuild.
            combo_after_preview = e.language_combo
            e.save()
            errors.assert_not_called()
            writer.assert_called_once()
            reload_mock.assert_called_once()
            self.assertEqual(committed[-1]["app"]["language"], "en")
            self.assertEqual(committed[-1]["app"]["hotkey"]["key"], "F11")
            self.assertTrue(committed[-1]["app"]["autostart"])
            self.assertEqual(committed[-1]["app"]["popup"]["hold_ms"], 1234)
            self.assertEqual(committed[-1]["app"]["dynamic_switch"]["mode"], "load")
            self.assertEqual(committed[-1]["app"]["dynamic_switch"]["idle"]["idle_minutes"], 42)
            self.assertEqual(committed[-1]["app"]["dynamic_switch"]["load"]["cpu_high_percent"], 77)
            self.assertEqual(committed[-1]["app"]["dynamic_switch"]["load"]["always_process_patterns"], ["game.exe"])
            self.assertEqual(committed[-1]["app"]["taskbar_widget"]["profile_ids"], ["profile_1", "performance"])
            self.assertEqual(committed[-1]["profiles"]["profile_1"]["display_name"], "Mein Profil")
            self.assertEqual(committed[-1]["profiles"]["profile_1"]["settings"]["processor_boost_mode_ac"], 2)
            self.assertEqual(committed[-1]["profiles"]["profile_1"]["settings"]["energy_preference_ac_percent"], 63)
            self.assertEqual(committed[-1]["profiles"]["profile_1"]["plan"]["guid"], ULTIMATE)
            self.assertFalse(committed[-1]["profiles"]["summer"]["enabled"])
            self.assertIs(e.language_combo, combo_after_preview)
            self.assertEqual(e._ui_language, "en")
            self.assertEqual(e.variables["language"].get(), "English")
            self.assertTrue(e.window.winfo_exists())

    def test_successful_apply_reports_success_and_keeps_editor_open(self):
        e = self.editor
        e.main_notebook.select(e.profile_tabs["summer"])
        self.root.update()
        e.app.apply_profile = lambda _id: True
        with patch.object(appmod, "write_json_atomic"), \
             patch.object(appmod, "set_autostart_enabled"), \
             patch.object(appmod.messagebox, "showinfo") as success, \
             patch.object(appmod.messagebox, "showerror") as err:
            e.save(apply_selected=True)
            success.assert_called_once()
            err.assert_not_called()
            self.assertTrue(e.window.winfo_exists())

    def test_failed_apply_does_not_report_success_or_close(self):
        e = self.editor
        e.main_notebook.select(e.profile_tabs["summer"])
        self.root.update()
        with patch.object(appmod, "write_json_atomic"), \
             patch.object(appmod, "set_autostart_enabled"), \
             patch.object(appmod.messagebox, "showinfo") as success, \
             patch.object(appmod.messagebox, "showerror") as err:
            e.save(apply_selected=True)
            success.assert_not_called()
            err.assert_called_once()
            self.assertIn("gespeichert", err.call_args.args[1])
            self.assertTrue(e.window.winfo_exists())

    def test_failed_config_write_never_changes_autostart(self):
        e = self.editor
        e.variables["autostart"].set(True)
        with patch.object(appmod, "write_json_atomic", side_effect=OSError("disk full")), \
             patch.object(appmod, "set_autostart_enabled") as registry, \
             patch.object(appmod.messagebox, "showerror") as error:
            e.save()
            registry.assert_not_called()
            error.assert_called_once()
            self.assertTrue(e.window.winfo_exists())

    def test_successful_config_write_precedes_registry_change(self):
        e = self.editor
        e.variables["autostart"].set(True)
        actions = []
        with patch.object(appmod, "write_json_atomic", side_effect=lambda *_: actions.append("config")), \
             patch.object(appmod, "set_autostart_enabled", side_effect=lambda *_: actions.append("registry")), \
             patch.object(appmod.messagebox, "showinfo"), \
             patch.object(appmod.messagebox, "showerror") as error:
            e.save()
        self.assertEqual(actions, ["config", "registry"])
        error.assert_not_called()

    def test_registry_failure_restores_previous_config(self):
        e = self.editor
        e.variables["autostart"].set(True)
        stored = appmod.deep_copy_json(e.app.config)
        written = []
        registry = [False]
        def write(_path, value):
            written.append(appmod.deep_copy_json(value))
        def set_registry(enabled):
            if enabled:
                registry[0] = True
                raise OSError("registry denied after write")
            registry[0] = False
        with patch.object(appmod, "write_json_atomic", side_effect=write), \
             patch.object(appmod, "set_autostart_enabled", side_effect=set_registry), \
             patch.object(appmod.messagebox, "showerror") as error:
            e.save()
            error.assert_called_once()
            self.assertEqual(written[-1], stored)
            self.assertFalse(registry[0])
            self.assertTrue(e.window.winfo_exists())

    def test_registry_failure_restores_real_temp_config_bytes(self):
        import tempfile
        e = self.editor
        e.variables["autostart"].set(True)
        with tempfile.TemporaryDirectory(prefix="eplan-core-first-") as directory:
            isolated_path = Path(directory) / "config.json"
            appmod.write_json_atomic(isolated_path, e.app.config)
            original = isolated_path.read_bytes()
            registry = [False]
            def change_registry(enabled):
                registry[0] = enabled
                if enabled:
                    raise OSError("mock partial registry write")
            with patch.object(appmod, "CONFIG_PATH", isolated_path), \
                 patch.object(appmod, "set_autostart_enabled", side_effect=change_registry), \
                 patch.object(appmod.messagebox, "showerror") as error:
                e.save()
                error.assert_called_once()
            self.assertEqual(isolated_path.read_bytes(), original)
            self.assertFalse(registry[0])

    def test_editor_window_fit_to_screen(self):
        e = self.editor
        self.assertLessEqual(e.window.winfo_width(), e.window.winfo_screenwidth())
        self.assertLessEqual(e.window.winfo_height(), e.window.winfo_screenheight())


if __name__ == "__main__":
    unittest.main(verbosity=2)
