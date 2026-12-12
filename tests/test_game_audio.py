import os
import unicodedata
import unittest
from pathlib import Path

os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

import GameAudio
from GameAudio import (
    WEAPON_SOUND_FILES,
    load_weapon_sounds,
    play_effect_sound,
    play_weapon_sound,
    spatial_sound_volume_scale,
)
from unittest.mock import patch


class GameAudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()
        if pygame.mixer.get_init() is None:
            pygame.mixer.init()

    @classmethod
    def tearDownClass(cls):
        pygame.quit()

    def test_weapon_sound_assets_load_from_the_sound_folder(self):
        sounds = load_weapon_sounds()
        sound_directory = Path(__file__).resolve().parents[1] / "Sound"

        self.assertEqual(set(sounds), set(WEAPON_SOUND_FILES))
        for sound_id, filename in WEAPON_SOUND_FILES.items():
            path = sound_directory / unicodedata.normalize("NFD", filename)
            with self.subTest(sound_id=sound_id):
                self.assertTrue(path.is_file(), filename)
                self.assertIsNotNone(sounds[sound_id])

    def test_followup_sound_queues_after_primary_sound(self):
        class FakeChannel:
            def __init__(self):
                self.queued_sound = None

            def queue(self, sound):
                self.queued_sound = sound

        class FakeSound:
            def __init__(self, channel=None):
                self.channel = channel

            def set_volume(self, _volume):
                pass

            def play(self):
                return self.channel

        channel = FakeChannel()
        followup = FakeSound()
        sounds = {
            "shotgun_fire": FakeSound(channel),
            "shotgun_interval": followup,
        }

        play_weapon_sound(sounds, "shotgun_fire", "shotgun_interval")

        self.assertIs(channel.queued_sound, followup)

    def test_spatial_sound_volume_has_three_distance_tiers_and_outer_cutoff(self):
        self.assertEqual(spatial_sound_volume_scale(300), 1.0)
        self.assertEqual(spatial_sound_volume_scale(500), 0.62)
        self.assertEqual(spatial_sound_volume_scale(900), 0.3)
        self.assertEqual(spatial_sound_volume_scale(1080), 0.3)
        self.assertEqual(spatial_sound_volume_scale(1081), 0.0)

    def test_effect_volume_respects_bat_and_distance_scales(self):
        class FakeSound:
            def __init__(self):
                self.volume = None

            def set_volume(self, volume):
                self.volume = volume

            def play(self):
                return None

        sound = FakeSound()
        with (
            patch.object(GameAudio, "settings", {"sound_volume": 0.7}),
            patch.object(GameAudio, "_sound_volume_scales", {id(sound): 0.8}),
        ):
            play_effect_sound(sound, "bat.wav", 0.62)

        self.assertAlmostEqual(sound.volume, 0.7 * 0.8 * 0.62)


if __name__ == "__main__":
    unittest.main()
