import unittest

from Config import (
    FLAGDOWN_ROUND_DURATION_MS,
)
from FlagdownRounds import (
    begin_next_flagdown_pick,
    carry_forward_used_flagdown_skills,
    new_flagdown_series,
    resolve_flagdown_round,
    start_next_flagdown_round,
)


class FlagdownRoundTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()