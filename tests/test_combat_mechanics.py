import unittest

import pygame

from Config import PLASMA_BEAM_HITBOX_PADDING
from CombatMechanics import (
    apply_shield_activation,
    expire_shield,
    is_suicide_hit,
    plasma_beam_intersects_rect,
    resolve_hit_weapon_id,
    spirit_linked_body_damage,
)


class ShieldActivationTests(unittest.TestCase):
    def test_delayed_token_does_not_remove_active_shield(self):
        self.assertEqual(
            apply_shield_activation(3, 65, 2, 100, 100),
            (3, 65),
        )

    def test_new_token_activates_full_shield_for_living_player(self):
        self.assertEqual(
            apply_shield_activation(3, 0, 4, 100, 100),
            (4, 100),
        )

    def test_dead_player_cannot_activate_shield(self):
        self.assertEqual(
            apply_shield_activation(3, 0, 4, 0, 100),
            (3, 0),
        )

    def test_expired_shield_is_removed_at_deadline(self):
        self.assertEqual(expire_shield(75, 13.0, 12.999), (75, 13.0))
        self.assertEqual(expire_shield(75, 13.0, 13.0), (0, 0.0))
        self.assertEqual(expire_shield(0, 13.0, 12.0), (0, 0.0))

    def test_only_explicit_self_destruct_is_labeled_as_suicide(self):
        self.assertTrue(is_suicide_hit("player", "player", "자폭"))
        self.assertFalse(is_suicide_hit("player", "player", None))
        self.assertFalse(is_suicide_hit("attacker", "victim", "자폭"))

    def test_spirit_clone_transfers_only_thirty_percent_to_linked_body(self):
        damage, remainder = spirit_linked_body_damage(25)
        self.assertEqual(damage, 7)
        damage, remainder = spirit_linked_body_damage(25, remainder)
        self.assertEqual(damage, 8)
        self.assertEqual(remainder, 0)

    def test_verified_bullet_controls_kill_weapon_attribution(self):
        weapon_configs = {"rifle": object(), "knife": object()}

        self.assertEqual(
            resolve_hit_weapon_id(
                "rifle", "knife", "pistol", weapon_configs, "pistol"
            ),
            "knife",
        )

    def test_unverified_hit_uses_reported_weapon_before_equipped_weapon(self):
        weapon_configs = {"rifle": object(), "knife": object()}

        self.assertEqual(
            resolve_hit_weapon_id(
                "knife", None, "rifle", weapon_configs, "pistol"
            ),
            "knife",
        )


class PlasmaBeamCollisionTests(unittest.TestCase):
    def test_hitbox_starts_forward_and_does_not_hit_behind_source(self):
        beam = (100, 100, 300, 100, 1, 0)

        self.assertFalse(
            plasma_beam_intersects_rect(
                *beam, pygame.Rect(88, 92, 20, 16), padding=12, start_offset=24
            )
        )
        self.assertTrue(
            plasma_beam_intersects_rect(
                *beam, pygame.Rect(145, 92, 20, 16), padding=12, start_offset=24
            )
        )

    def test_plasma_hitbox_padding_includes_a_wider_damage_radius(self):
        beam = (100, 100, 300, 100, 1, 0)
        near_beam = pygame.Rect(145, 116, 20, 8)

        self.assertFalse(
            plasma_beam_intersects_rect(
                *beam, near_beam, padding=12, start_offset=24
            )
        )
        self.assertTrue(
            plasma_beam_intersects_rect(
                *beam,
                near_beam,
                padding=PLASMA_BEAM_HITBOX_PADDING,
                start_offset=24,
            )
        )

    def test_plasma_hitbox_reaches_the_map_edge(self):
        beam = (1600, 1152, 3200, 1152, 1, 0)
        edge_hitbox = pygame.Rect(3188, 1144, 12, 16)

        self.assertTrue(
            plasma_beam_intersects_rect(
                *beam,
                edge_hitbox,
                padding=PLASMA_BEAM_HITBOX_PADDING,
                start_offset=24,
            )
        )


if __name__ == "__main__":
    unittest.main()
