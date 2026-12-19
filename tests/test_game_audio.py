import os
import unicodedata
import unittest
from pathlib import Path

os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from Config import (
    BOMB_DELAY_MS,
    BOMB_SOUND_DELAY_MS,
    EXPLOSION_SOUND_POST_DELAY_MS,
    SUICIDE_FUSE_MS,
    SUICIDE_SOUND_DELAY_MS,
)
import GameAudio
from GameAudio import (
    WEAPON_SOUND_FILES,
    load_effect_sound,
    load_weapon_sounds,
    play_effect_sound,
    play_scheduled_effect_sounds,
    play_weapon_sound,
    schedule_effect_sound,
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

    def test_pistol_sounds_are_pitched_up_versions_of_sniper_sounds(self):
        sounds = load_weapon_sounds()
        self.assertAlmostEqual(
            sounds["pistol_fire"].get_length() / sounds["sniper_fire"].get_length(),
            1 / 1.4,
            delta=0.02,
        )
        self.assertAlmostEqual(
            sounds["pistol_reload"].get_length()
            / sounds["sniper_reload"].get_length(),
            1 / 1.4,
            delta=0.02,
        )

    def test_hit_sound_asset_loads_at_reduced_volume(self):
        sound = load_effect_sound("Hit.wav", 0.3)

        self.assertIsNotNone(sound)
        self.assertAlmostEqual(GameAudio._sound_volume_scales[id(sound)], 0.3)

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
        self.assertEqual(GameAudio.SPATIAL_SOUND_RADII, (360, 520, 720))
        for radius, inside, outside in ((360, 1.0, 0.62), (520, 0.62, 0.3), (720, 0.3, 0.0)):
            self.assertEqual(spatial_sound_volume_scale(radius), inside)
            self.assertEqual(spatial_sound_volume_scale(radius + 1), outside)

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

    def test_scheduled_effect_sound_waits_until_its_deadline(self):
        sound = object()
        with (
            patch.object(GameAudio, "_scheduled_effect_sounds", []),
            patch.object(GameAudio, "play_effect_sound") as play,
        ):
            self.assertTrue(
                schedule_effect_sound(sound, "bomb.wav", 150, now=1000)
            )

            self.assertEqual(play_scheduled_effect_sounds(now=1149), 0)
            play.assert_not_called()
            self.assertEqual(play_scheduled_effect_sounds(now=1150), 1)

        play.assert_called_once_with(sound, "bomb.wav", 1.0)

    def test_explosion_sounds_play_shortly_after_their_visual_fuse(self):
        sound = object()
        self.assertEqual(
            BOMB_SOUND_DELAY_MS,
            BOMB_DELAY_MS + EXPLOSION_SOUND_POST_DELAY_MS,
        )
        self.assertEqual(
            SUICIDE_SOUND_DELAY_MS,
            SUICIDE_FUSE_MS + EXPLOSION_SOUND_POST_DELAY_MS,
        )

        with (
            patch.object(GameAudio, "_scheduled_effect_sounds", []),
            patch.object(GameAudio, "play_effect_sound") as play,
        ):
            schedule_effect_sound(
                sound, "bomb.wav", BOMB_SOUND_DELAY_MS, now=1000
            )
            schedule_effect_sound(
                sound, "suicide.wav", SUICIDE_SOUND_DELAY_MS, now=1000
            )

            self.assertEqual(play_scheduled_effect_sounds(now=1249), 0)
            self.assertEqual(play_scheduled_effect_sounds(now=1250), 1)
            self.assertEqual(play_scheduled_effect_sounds(now=1749), 0)
            self.assertEqual(play_scheduled_effect_sounds(now=1750), 1)

        self.assertEqual(play.call_count, 2)


if __name__ == "__main__":
    unittest.main()
