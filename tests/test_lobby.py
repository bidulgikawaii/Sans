import time
import unittest
from unittest.mock import patch

from Config import GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN
from Lobby import LobbyState


class LobbyTests(unittest.TestCase):
    def setUp(self):
        self.lobby = LobbyState()

    def join_players(self, player_ids):
        for player_id in player_ids:
            self.assertTrue(
                self.lobby.join(
                    player_id,
                    GAME_MODE_FLAGDOWN,
                    player_name=f"이름_{player_id}",
                )
            )

    def test_flagdown_map_is_selected_only_by_host(self):
        self.join_players(("alpha", "bravo"))
        initial_status = self.lobby.status("alpha")
        options = initial_status["map_options"]
        host_id = initial_status["host_id"]
        guest_id = "bravo" if host_id == "alpha" else "alpha"

        self.assertEqual(len(options), 2)
        self.assertEqual(len({option["id"] for option in options}), 2)
        self.assertEqual(len({option["seed"] for option in self.lobby.map_options[GAME_MODE_FLAGDOWN]}), 2)
        self.assertEqual(
            [option["size"] for option in self.lobby.map_options[GAME_MODE_FLAGDOWN]],
            ["small", "large"],
        )
        self.assertEqual(
            [option["label"] for option in self.lobby.map_options[GAME_MODE_FLAGDOWN]],
            ["소형 맵 1", "대형 맵 1"],
        )
        self.assertIn(initial_status["host_id"], {"alpha", "bravo"})
        self.assertFalse(self.lobby.vote_map("alpha", []))
        self.assertFalse(self.lobby.vote_map(guest_id, "map_2"))
        self.assertTrue(self.lobby.set_map(host_id, "map_2"))

        status = self.lobby.status("bravo")
        self.assertEqual(status["selected_map"], "map_2")
        self.assertEqual(status["world_seed"], self.lobby.map_options[GAME_MODE_FLAGDOWN][1]["seed"])
        self.assertEqual(status["map_options"][1]["votes"], 0)
        self.assertEqual(status["map_vote"], None)
        self.assertEqual(status["map_size"], "large")
        self.assertEqual(status["map_dimensions"], (160, 120))
        self.assertTrue(self.lobby.set_team("alpha", 0))
        self.assertEqual(self.lobby.team_spawn_tile("alpha"), (156, 13))

    def test_deathmatch_picks_random_map_without_votes(self):
        with patch("Lobby.random.SystemRandom") as system_random:
            randomizer = system_random.return_value
            randomizer.getrandbits.return_value = 12345
            randomizer.choice.side_effect = lambda options: (
                options[2] if isinstance(options[0], dict) else options[1]
            )
            self.assertTrue(
                self.lobby.join(
                    "alpha",
                    GAME_MODE_DEATHMATCH,
                    player_name="이름_alpha",
                )
            )
        self.assertTrue(
            self.lobby.join(
                "bravo",
                GAME_MODE_DEATHMATCH,
                player_name="이름_bravo",
            )
        )

        status = self.lobby.status("alpha")
        self.assertEqual(status["selected_map"], "map_3")
        self.assertEqual(status["map_size"], "small")
        self.assertEqual(status["map_dimensions"], (128, 128))
        self.assertEqual(self.lobby.map_votes[GAME_MODE_DEATHMATCH], {})
        self.assertFalse(self.lobby.vote_map("alpha", "map_1"))
        self.assertEqual(self.lobby.status("alpha")["selected_map"], "map_3")

    def test_team_choices_are_kept_and_unassigned_players_wait(self):
        self.join_players(("alpha", "bravo", "charlie"))
        self.assertTrue(self.lobby.set_team("alpha", 0))
        self.assertTrue(self.lobby.set_team("bravo", 0))
        self.assertIsNone(self.lobby.team_for("charlie"))
        self.assertEqual(self.lobby.status("alpha")["team_counts"], {0: 2, 1: 0})
        self.assertTrue(self.lobby.set_team("charlie", 1))

        for player_id in ("alpha", "bravo", "charlie"):
            self.assertTrue(self.lobby.set_ready(player_id, True))
        self.lobby.start_at[GAME_MODE_FLAGDOWN] = time.monotonic() - 1
        status = self.lobby.status("alpha")

        self.assertTrue(status["started"])
        self.assertEqual(self.lobby.team_assignments, {"alpha": 0, "bravo": 0, "charlie": 1})
        self.assertFalse(self.lobby.set_team("alpha", 1))

    def test_flagdown_ready_requires_both_teams_and_all_players_assigned(self):
        self.join_players(("alpha", "bravo"))
        self.assertFalse(self.lobby.set_ready("alpha", True))
        self.assertTrue(self.lobby.set_team("alpha", 0))
        self.assertTrue(self.lobby.set_team("bravo", 0))
        self.assertFalse(self.lobby.set_ready("alpha", True))
        self.assertTrue(self.lobby.set_team("bravo", 1))
        self.assertTrue(self.lobby.set_ready("alpha", True))
        self.assertTrue(self.lobby.set_ready("bravo", True))
        self.assertTrue(self.lobby.status("alpha")["all_ready"])

    def test_player_can_return_to_waiting_and_choose_an_uneven_team(self):
        self.join_players(("alpha", "bravo", "charlie"))
        self.assertIsNone(self.lobby.status("alpha")["spawn_tile"])
        self.assertTrue(self.lobby.set_team("alpha", 0))
        self.assertTrue(self.lobby.set_team("bravo", 0))
        self.assertTrue(self.lobby.set_team("charlie", 1))
        self.assertTrue(self.lobby.set_team("bravo", None))
        self.assertIsNone(self.lobby.team_for("bravo"))
        self.assertFalse(self.lobby.status("alpha")["can_confirm"])

    def test_roster_contains_names_team_and_ready_state(self):
        self.join_players(("alpha", "bravo"))
        self.lobby.set_team("alpha", 1)
        self.lobby.set_team("bravo", 0)
        self.lobby.set_ready("alpha", True)

        status = self.lobby.status("bravo")
        roster = status["players"]
        self.assertEqual(status["player_id"], "bravo")
        self.assertEqual(roster[0]["name"], "이름_alpha")
        self.assertEqual(roster[0]["team_id"], 1)
        self.assertTrue(roster[0]["confirmed"])

    def test_team_choice_cannot_exceed_available_spawn_slots(self):
        player_ids = tuple(f"player_{index}" for index in range(7))
        self.join_players(player_ids)

        for player_id in player_ids[:6]:
            self.assertTrue(self.lobby.set_team(player_id, 0))
        self.assertFalse(self.lobby.set_team(player_ids[6], 0))


if __name__ == "__main__":
    unittest.main()