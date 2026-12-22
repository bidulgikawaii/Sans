import unittest

from Config import (
    FLAGDOWN_PICK_DURATION_MS,
    FLAGDOWN_PICK_REVEAL_DURATION_MS,
    FLAGDOWN_ROUND_DURATION_MS,
    FLAGDOWN_SKILL_NAMES,
)
from FlagdownRounds import (
    accept_flagdown_skill_loadout,
    begin_flagdown_pick_reveal,
    begin_next_flagdown_pick,
    carry_forward_used_flagdown_skills,
    expire_flagdown_pick,
    flagdown_pick_reveal_remaining_ms,
    new_flagdown_series,
    resolve_flagdown_round,
    start_next_flagdown_round,
)


class FlagdownRoundTests(unittest.TestCase):
    def test_server_loadout_filter_rejects_banned_and_duplicate_skills(self):
        banned_skill = FLAGDOWN_SKILL_NAMES[0]
        available_skill = FLAGDOWN_SKILL_NAMES[1]
        self.assertEqual(
            accept_flagdown_skill_loadout(
                {
                    "Q": banned_skill,
                    "E": available_skill,
                    "T": available_skill,
                    "X": FLAGDOWN_SKILL_NAMES[2],
                },
                {banned_skill},
            ),
            {"E": available_skill},
        )

    def test_round_duration_and_loading_pick_flow(self):
        series = new_flagdown_series(10.0, ("blue", "red"))
        self.assertEqual(series["round_duration_ms"], FLAGDOWN_ROUND_DURATION_MS)
        self.assertEqual(series["phase"], "pick")
        self.assertTrue(start_next_flagdown_round(series, 10.0))
        self.assertEqual(
            resolve_flagdown_round(series, {0: 100, 1: 0}, 220.0),
            "result",
        )
        self.assertEqual(series["round_number"], 1)
        self.assertTrue(begin_next_flagdown_pick(series))
        self.assertEqual(series["phase"], "pick")
        self.assertEqual(series["round_number"], 2)
        self.assertTrue(start_next_flagdown_round(series, 230.0))
        self.assertEqual(series["phase"], "active")

    def test_round_time_limit_matches_the_legacy_flagdown_duration(self):
        from Config import FLAGDOWN_DURATION_MS

        self.assertEqual(FLAGDOWN_DURATION_MS, FLAGDOWN_ROUND_DURATION_MS)

    def test_next_round_waits_for_public_pick_reveal(self):
        series = new_flagdown_series(0.0, ("blue", "red"))
        start_next_flagdown_round(series, 0.0)
        self.assertEqual(resolve_flagdown_round(series, {0: 100, 1: 0}, 1.0), "result")
        begin_next_flagdown_pick(series)
        series["skill_loadouts"] = {
            "blue": {"Q": "와드", "E": "보호막", "T": "기절탄"},
            "red": {"Q": "은신", "E": "지뢰", "T": "매의 눈"},
        }

        self.assertTrue(begin_flagdown_pick_reveal(series, 2.0))
        self.assertEqual(series["phase"], "reveal")
        self.assertEqual(
            flagdown_pick_reveal_remaining_ms(series, 2.0),
            FLAGDOWN_PICK_REVEAL_DURATION_MS,
        )
        self.assertFalse(start_next_flagdown_round(series, 4.999))
        self.assertEqual(series["phase"], "reveal")
        self.assertTrue(start_next_flagdown_round(series, 5.0))
        self.assertEqual(series["phase"], "active")
        self.assertEqual(
            series["used_skills"],
            {"blue": {"와드", "보호막", "기절탄"}, "red": {"은신", "지뢰", "매의 눈"}},
        )
        self.assertEqual(
            series["skill_loadouts"]["blue"],
            {"Q": "와드", "E": "보호막", "T": "기절탄"},
        )

    def test_two_round_wins_complete_the_set(self):
        series = new_flagdown_series(0.0)
        start_next_flagdown_round(series, 0)
        self.assertEqual(resolve_flagdown_round(series, {0: 1, 1: 0}, 10), "result")
        begin_next_flagdown_pick(series)
        start_next_flagdown_round(series, 20)
        self.assertEqual(resolve_flagdown_round(series, {0: 0, 1: 1}, 30), "result")
        begin_next_flagdown_pick(series)
        start_next_flagdown_round(series, 40)
        self.assertEqual(resolve_flagdown_round(series, {0: 1, 1: 0}, 50), "complete")
        self.assertEqual(series["round_wins"], {0: 2, 1: 1})
        self.assertEqual(series["winner_team"], 0)

    def test_three_round_tie_is_a_draw_without_overtime(self):
        series = new_flagdown_series(0.0)
        start_next_flagdown_round(series, 0)
        for result, now in (
            ({0: 1, 1: 0}, 10),
            ({0: 0, 1: 1}, 20),
        ):
            self.assertEqual(resolve_flagdown_round(series, result, now), "result")
            begin_next_flagdown_pick(series)
            start_next_flagdown_round(series, now + 1)
        self.assertEqual(resolve_flagdown_round(series, {0: 0, 1: 0}, 50), "draw")
        self.assertEqual(series["round_number"], 3)
        self.assertEqual(series["phase"], "complete")

    def test_nearly_equal_capture_progress_is_a_draw(self):
        series = new_flagdown_series(0.0)
        start_next_flagdown_round(series, 0.0)
        self.assertEqual(
            resolve_flagdown_round(series, {0: 20.0, 1: 20.0000001}, 10),
            "result",
        )
        self.assertIsNone(series["round_results"][0]["winner_team"])

    def test_used_skills_are_banned_for_later_rounds_per_player(self):
        series = new_flagdown_series(0.0, ("blue", "red"))
        series["used_skills"]["blue"].update(("와드", "보호막"))
        series["used_skills"]["red"].add("기절탄")

        carry_forward_used_flagdown_skills(series)

        self.assertEqual(series["banned_skills"]["blue"], {"와드", "보호막"})
        self.assertEqual(series["banned_skills"]["red"], {"기절탄"})

    def test_pick_timeout_auto_completes_and_starts_reveal(self):
        series = new_flagdown_series(0.0, ("blue", "red"))
        now = FLAGDOWN_PICK_DURATION_MS / 1000

        self.assertTrue(expire_flagdown_pick(series, {"blue", "red"}, now))
        self.assertEqual(series["phase"], "reveal")
        self.assertEqual(
            series["pick_ready_players"],
            {"blue", "red"},
        )
        for loadout in series["skill_loadouts"].values():
            self.assertEqual(len(loadout), 3)
            self.assertEqual(len(set(loadout.values())), 3)

    def test_auto_selected_skills_are_banned_and_rejected_next_round(self):
        import random

        series = new_flagdown_series(0.0, ("blue", "red"))
        timeout = FLAGDOWN_PICK_DURATION_MS / 1000
        self.assertTrue(
            expire_flagdown_pick(
                series, {"blue", "red"}, timeout, rng=random.Random(7)
            )
        )
        first_round_picks = {
            player_id: set(loadout.values())
            for player_id, loadout in series["skill_loadouts"].items()
        }
        self.assertTrue(
            start_next_flagdown_round(
                series,
                timeout + FLAGDOWN_PICK_REVEAL_DURATION_MS / 1000,
            )
        )
        self.assertEqual(series["used_skills"], first_round_picks)
        self.assertEqual(resolve_flagdown_round(series, {0: 100, 1: 0}, 30), "result")
        carry_forward_used_flagdown_skills(series)
        self.assertTrue(begin_next_flagdown_pick(series, 31))

        for player_id in ("blue", "red"):
            self.assertTrue(first_round_picks[player_id].issubset(
                series["banned_skills"][player_id]
            ))
            series["skill_loadouts"][player_id] = {
                "Q": next(iter(first_round_picks[player_id]))
            }

        self.assertTrue(
            expire_flagdown_pick(
                series, {"blue", "red"}, 31 + timeout, rng=random.Random(11)
            )
        )
        for player_id, loadout in series["skill_loadouts"].items():
            self.assertTrue(first_round_picks[player_id].isdisjoint(loadout.values()))
            self.assertTrue(
                set(loadout.values()).isdisjoint(series["banned_skills"][player_id])
            )
            self.assertTrue(set(loadout.values()).issubset(set(FLAGDOWN_SKILL_NAMES)))


if __name__ == "__main__":
    unittest.main()
