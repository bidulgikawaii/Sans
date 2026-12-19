import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pygame

import Settings


class SettingsTests(unittest.TestCase):
    def test_healing_rebind_and_reload(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            Settings, "SETTINGS_PATH", Path(directory) / "settings.json"
        ), patch.dict(Settings.key_bindings, Settings.DEFAULT_KEY_BINDINGS, clear=True):
            for key in (*range(pygame.K_a, pygame.K_z + 1), pygame.K_LEFT, pygame.K_5):
                with self.subTest(key=key):
                    Settings.key_bindings.update(Settings.DEFAULT_KEY_BINDINGS)
                    self.assertTrue(Settings.rebind_key("use_healing", key))
                    expected = Settings.key_bindings.copy()
                    self.assertEqual(len(set(expected.values())), len(expected))
                    self.assertEqual(expected["use_healing"], key)
                    Settings.save_settings()
                    Settings.key_bindings.update(Settings.DEFAULT_KEY_BINDINGS)
                    Settings.load_settings()
                    self.assertEqual(Settings.key_bindings, expected)

    def test_fixed_shortcuts_do_not_overwrite_bindings(self):
        before = Settings.key_bindings.copy()
        for key in Settings.RESERVED_KEYS:
            self.assertFalse(Settings.rebind_key("use_healing", key))
        self.assertEqual(Settings.key_bindings, before)

    def test_legacy_b_inventory_binding_migrates_to_tab(self):
        original_bindings = Settings.key_bindings.copy()
        original_settings = Settings.settings.copy()
        try:
            with tempfile.TemporaryDirectory() as directory:
                settings_path = Path(directory) / "settings.json"
                settings_path.write_text(
                    json.dumps({"key_bindings": {"skill_inventory": pygame.K_b}}),
                    encoding="utf-8",
                )
                Settings.key_bindings.update(Settings.DEFAULT_KEY_BINDINGS)
                with patch.object(Settings, "SETTINGS_PATH", settings_path):
                    Settings.load_settings()

            self.assertEqual(Settings.key_bindings["skill_inventory"], pygame.K_TAB)
        finally:
            Settings.key_bindings.clear()
            Settings.key_bindings.update(original_bindings)
            Settings.settings.clear()
            Settings.settings.update(original_settings)

    def test_skill_action_key_is_configurable(self):
        self.assertEqual(Settings.DEFAULT_KEY_BINDINGS["skill_action"], pygame.K_f)
        self.assertEqual(Settings.KEY_ACTION_LABELS["skill_action"], "텔레포트")
        self.assertNotIn(pygame.K_f, Settings.RESERVED_KEYS)

    def test_key_conflicts_only_match_other_actions(self):
        original_bindings = Settings.key_bindings.copy()
        try:
            Settings.key_bindings["skill_action"] = pygame.K_f
            Settings.key_bindings["use_healing"] = pygame.K_h

            self.assertTrue(Settings.is_key_in_use("skill_action", pygame.K_h))
            self.assertFalse(Settings.is_key_in_use("skill_action", pygame.K_f))
        finally:
            Settings.key_bindings.clear()
            Settings.key_bindings.update(original_bindings)

    def test_sound_zone_visibility_setting_is_loaded(self):
        original_settings = Settings.settings.copy()
        try:
            with tempfile.TemporaryDirectory() as directory:
                settings_path = Path(directory) / "settings.json"
                settings_path.write_text(
                    json.dumps({"show_sound_zones": True}),
                    encoding="utf-8",
                )
                Settings.settings["show_sound_zones"] = False
                with patch.object(Settings, "SETTINGS_PATH", settings_path):
                    Settings.load_settings()

            self.assertTrue(Settings.settings["show_sound_zones"])
        finally:
            Settings.settings.clear()
            Settings.settings.update(original_settings)


if __name__ == "__main__":
    unittest.main()
