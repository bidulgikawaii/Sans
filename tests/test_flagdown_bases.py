import unittest
from unittest.mock import patch

import Server
from Config import FLAGDOWN_MAP_WIDTH_TILES, GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN
from FlagdownBases import (
    flagdown_base_bounds,
    flagdown_combat_is_protected,
    intersects_enemy_flagdown_base,
    intersects_flagdown_base,
)


class FlagdownBaseTests(unittest.TestCase):
    def test_base_bounds_cover_five_tiles_around_team_spawn_edge(self):
        blue_base = flagdown_base_bounds(0)
        red_base = flagdown_base_bounds(1)

        self.assertEqual(blue_base[0], (FLAGDOWN_MAP_WIDTH_TILES - 5) * 32)
        self.assertEqual(blue_base[2], 5 * 32)
        self.assertEqual(red_base[0], 0)
        self.assertEqual(red_base[2], 5 * 32)
        self.assertEqual(blue_base[1:], red_base[1:])

    def test_players_cannot_overlap_the_opponent_base_but_can_enter_own(self):
        self.assertTrue(intersects_enemy_flagdown_base(0, 40, 300, 72, 72))
        self.assertFalse(intersects_enemy_flagdown_base(0, 1000, 300, 72, 72))
        self.assertTrue(intersects_enemy_flagdown_base(1, 2950, 300, 72, 72))
        self.assertFalse(intersects_enemy_flagdown_base(1, 1000, 300, 72, 72))

    def test_invalid_positions_are_rejected(self):
        self.assertTrue(
            intersects_enemy_flagdown_base(0, float("nan"), 0, 72, 72)
        )

    def test_players_in_either_team_base_are_inside_the_safe_zone(self):
        self.assertTrue(intersects_flagdown_base(0, 95 * 32, 8 * 32, 72, 72))
        self.assertTrue(intersects_flagdown_base(1, 32, 8 * 32, 72, 72))
        self.assertFalse(intersects_flagdown_base(0, 88 * 32, 8 * 32, 72, 72))

    def test_combat_is_blocked_if_either_player_is_inside_their_base(self):
        outside = {"posX": 1400, "posY": 900}
        blue_base = {"posX": 95 * 32, "posY": 8 * 32}
        red_base = {"posX": 32, "posY": 8 * 32}

        self.assertTrue(flagdown_combat_is_protected(0, blue_base, 1, outside))
        self.assertTrue(flagdown_combat_is_protected(0, outside, 1, red_base))
        self.assertFalse(flagdown_combat_is_protected(0, outside, 1, outside))

    def test_server_combat_guard_uses_attacker_and_target_base_positions(self):
        team_ids = {"attacker": 0, "target": 1}

        class TeamAssignments:
            @staticmethod
            def team_for(player_id):
                return team_ids.get(str(player_id))

        players = {
            "attacker": {"posX": 1400, "posY": 900},
            "target": {"posX": 1400, "posY": 900},
        }
        with patch.multiple(
            Server,
            players=players,
            lobby=TeamAssignments(),
            mode_map_dimensions=lambda mode: (96, 72),
        ):
            self.assertFalse(
                Server._flagdown_combat_is_protected(
                    "attacker", "target", GAME_MODE_FLAGDOWN
                )
            )
            self.assertFalse(
                Server._flagdown_combat_is_protected(
                    "attacker", "target", GAME_MODE_DEATHMATCH
                )
            )
            players["attacker"] = {"posX": 95 * 32, "posY": 8 * 32}
            self.assertTrue(
                Server._flagdown_combat_is_protected(
                    "attacker", "target", GAME_MODE_FLAGDOWN
                )
            )
            players["attacker"] = {"posX": 1400, "posY": 900}
            players["target"] = {"posX": 32, "posY": 8 * 32}
            self.assertTrue(
                Server._flagdown_combat_is_protected(
                    "attacker", "target", GAME_MODE_FLAGDOWN
                )
            )

    def test_large_map_bases_follow_the_scaled_spawn_rows(self):
        blue_base = flagdown_base_bounds(0, map_width_tiles=160, map_height_tiles=120)
        red_base = flagdown_base_bounds(1, map_width_tiles=160, map_height_tiles=120)

        self.assertEqual(blue_base[1], 11 * 32)
        self.assertEqual(blue_base[3], 100 * 32)
        self.assertEqual(blue_base[1:], red_base[1:])
        self.assertTrue(
            intersects_flagdown_base(
                0,
                156 * 32,
                107 * 32,
                72,
                72,
                map_width_tiles=160,
                map_height_tiles=120,
            )
        )


if __name__ == "__main__":
    unittest.main()
