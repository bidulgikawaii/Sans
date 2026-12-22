import unittest
from unittest.mock import patch

import pygame

import Server
from Config import (
    BULLET_MAX_TRAVEL_DISTANCE,
    BLACK_HOLE_RADIUS,
    BLACK_HOLE_DAMAGE,
    BOMB_DAMAGE,
    BOMB_DELAY_MS,
    PLASMA_CHARGE_DURATION_MS,
    PLASMA_CHARGE_FRAMES,
    PLASMA_BEAM_DURATION_MS,
    PLASMA_BEAM_WIDTH,
    PLASMA_DAMAGE,
    PLASMA_RANGE,
    FLAGDOWN_MAP_HEIGHT_TILES,
    FLAGDOWN_MAP_WIDTH_TILES,
    FPS,
    PLAYER_MAX_HP,
    SHIELD_HP,
)
from Weapon import SPECIAL_CRATE_WEAPONS, WEAPONS
from Bullet import Bullet
from GoldenRevolverEffects import GOLDEN_BULLET_MAX_SPEED_MULTIPLIER
from SkillAndSlot import (
    SKILL_BOOK,
    add_skill_to_inventory,
    owned_skills,
    remove_skill_from_inventory,
)


class SpecialWeaponFeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not pygame.display.get_init():
            pygame.display.init()
            cls.addClassCleanup(pygame.display.quit)
        if pygame.display.get_surface() is None:
            pygame.display.set_mode((1, 1))


    def test_golden_revolver_is_a_single_use_projectile_weapon(self):
        weapon = SPECIAL_CRATE_WEAPONS["Revolver_golden"]

        self.assertTrue(weapon.projectile)
        self.assertEqual(weapon.magazine_size, 1)
        self.assertEqual(weapon.reserve_ammo, 0)
        self.assertGreaterEqual(weapon.damage, PLAYER_MAX_HP + SHIELD_HP)
        self.assertLess(weapon.fire_interval, 0.45)

    def test_server_consumes_only_the_matching_unique_weapon(self):
        player = {"third_weapon_id": "Revolver_golden"}

        self.assertFalse(Server._consume_special_weapon(player, "bat"))
        self.assertEqual(player["third_weapon_id"], "Revolver_golden")
        self.assertTrue(
            Server._consume_special_weapon(player, "Revolver_golden")
        )
        self.assertIsNone(player["third_weapon_id"])

    def test_used_guns_are_consumed_from_server_requests(self):
        for weapon_id in (
            "Revolver_golden",
            "plasma_cannon",
            "blackhole_generator",
        ):
            with self.subTest(weapon_id=weapon_id):
                player = {"third_weapon_id": weapon_id}
                self.assertTrue(
                    Server._consume_requested_special_weapon(player, weapon_id)
                )
                self.assertIsNone(player["third_weapon_id"])

        bat = {"third_weapon_id": "bat"}
        self.assertFalse(Server._consume_requested_special_weapon(bat, "bat"))
        self.assertEqual(bat["third_weapon_id"], "bat")

    def test_bat_is_available_only_during_an_owned_attack_and_consumed_on_hit(self):
        player = {
            "third_weapon_id": "bat",
            "melee_attack_weapon_id": "bat",
            "melee_attack_until": 5.0,
        }

        self.assertTrue(Server._is_valid_bat_hit(player, "p1", "p1", 4.0))
        self.assertFalse(Server._is_valid_bat_hit(player, "p1", "p2", 4.0))
        self.assertFalse(Server._is_valid_bat_hit(player, "p1", "p1", 5.0))
        self.assertTrue(Server._consume_special_weapon(player, "bat"))
        self.assertFalse(Server._is_valid_bat_hit(player, "p1", "p1", 4.0))

    def test_unique_effect_hits_are_authorized_only_while_effect_is_active(self):
        events = {
            "weapon_effect_events": [
                {
                    "owner_id": "p1",
                    "type": "plasma_beam",
                    "created_at": 10.0,
                    "charge_ms": 1000,
                    "duration_ms": 2000,
                }
            ]
        }

        self.assertTrue(
            Server._has_active_weapon_effect(events, "p1", "plasma_beam", 12.9)
        )
        self.assertFalse(
            Server._has_active_weapon_effect(events, "p1", "plasma_beam", 13.0)
        )
        self.assertFalse(
            Server._has_active_weapon_effect(events, "p2", "plasma_beam", 12.0)
        )

    def test_plasma_beam_can_end_at_map_edges_but_not_beyond_them(self):
        self.assertTrue(
            Server._valid_plasma_beam_segment(
                1600, 1152, 3200, 1152, 100, 72
            )
        )
        self.assertTrue(
            Server._valid_plasma_beam_segment(
                1600, 1152, 1600, 2304, 100, 72
            )
        )
        self.assertFalse(
            Server._valid_plasma_beam_segment(
                1600, 1152, 3200.1, 1152, 100, 72
            )
        )

    def test_projectile_lifetimes_are_reduced_and_bounded(self):
        self.assertLess(WEAPONS["sniper"].bullet_lifetime, float("inf"))
        self.assertLess(
            SPECIAL_CRATE_WEAPONS["Revolver_golden"].bullet_lifetime, 0.3
        )
        self.assertGreater(WEAPONS["sniper"].bullet_speed, 40)
        map_short_edge = min(
            FLAGDOWN_MAP_WIDTH_TILES, FLAGDOWN_MAP_HEIGHT_TILES
        ) * 32
        for weapon_id, weapon in WEAPONS.items():
            if not weapon.projectile and weapon_id not in (
                "blackhole_generator",
                "Revolver_golden",
            ):
                continue
            maximum_speed = weapon.bullet_speed
            if weapon_id == "Revolver_golden":
                maximum_speed *= GOLDEN_BULLET_MAX_SPEED_MULTIPLIER
            # Bullet.update also caps flight by travel distance, even for a long lifetime.
            bullet = Bullet(weapon_id=weapon_id)
            bullet.launch(0, 0, 10000, 0, speed=weapon.bullet_speed)
            bullet.life_time = weapon.bullet_lifetime
            bullet.spawn_time = bullet.flight_start_time = 100.0
            bullet.aim_released = True
            self.assertTrue(bullet.is_active, weapon_id)
            for frame in range(1, 10 * FPS + 1):
                with patch("Bullet.time.monotonic", return_value=100 + frame / FPS):
                    bullet.update()
                if not bullet.is_active:
                    break
            self.assertFalse(bullet.is_active, weapon_id)
            self.assertLess(bullet.x, map_short_edge, weapon_id)
            self.assertLessEqual(bullet.x, BULLET_MAX_TRAVEL_DISTANCE + maximum_speed, weapon_id)
        self.assertLess(BULLET_MAX_TRAVEL_DISTANCE, map_short_edge)

    def test_spirit_bullet_is_registered_as_an_equipable_skill(self):
        self.assertIn("영혼탄환", SKILL_BOOK)
        self.assertTrue(add_skill_to_inventory("영혼탄환"))
        self.assertIn("영혼탄환", owned_skills)
        self.assertTrue(remove_skill_from_inventory("영혼탄환"))

    def test_shotgun_uses_a_round_pellet_sprite(self):
        pellet = Bullet(4, weapon_id="shotgun")
        self.assertEqual(pellet.surface.get_width(), pellet.surface.get_height())

    def test_sniper_bullet_uses_the_larger_shared_weapon_size(self):
        sniper = WEAPONS["sniper"]

        self.assertEqual(sniper.bullet_size, 12)

    def test_ultimate_laser_has_sustained_range_and_damage(self):
        self.assertEqual(PLASMA_CHARGE_FRAMES, 30)
        self.assertEqual(PLASMA_CHARGE_DURATION_MS, round(30 * 1000 / FPS))
        self.assertGreaterEqual(PLASMA_BEAM_DURATION_MS, 2000)
        self.assertGreater(PLASMA_BEAM_WIDTH, 9)
        self.assertGreater(PLASMA_DAMAGE, 17)
        self.assertGreater(PLASMA_RANGE, 950)

    def test_black_hole_radius_is_larger_than_original_radius(self):
        self.assertEqual(BLACK_HOLE_RADIUS, 32 * 20)
        self.assertGreater(BLACK_HOLE_DAMAGE, 35)

    def test_bomb_explodes_faster_and_deals_more_damage(self):
        self.assertLessEqual(BOMB_DELAY_MS, 300)
        self.assertGreater(BOMB_DAMAGE, 30)


if __name__ == "__main__":
    unittest.main()
