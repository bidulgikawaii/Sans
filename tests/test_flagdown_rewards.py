import random
import unittest

from Config import (
    DEATHMATCH_FLARE_SUPPLY_TYPES,
    DEATHMATCH_SUPPLY_REWARD_TYPES,
    FLAGDOWN_SKILL_NAMES,
    FLAGDOWN_SKILL_REWARD_INTERVAL_MS,
    SUPPLY_REWARD_TYPES,
)
from FlagdownRewards import (
    acknowledge_flagdown_skill_rewards,
    flagdown_round_start_supply_x_bounds,
    flagdown_supply_x_bounds,
    trailing_flagdown_team,
    update_flagdown_skill_rewards,
)

def test_():
    global a


a = 10

class FlagdownRewardTests(unittest.TestCase):
    def test_trailing_team_is_selected_from_server_progress(self):
        self.assertEqual(trailing_flagdown_team({0: 20, 1: 65}), 0)
        self.assertEqual(trailing_flagdown_team({"0": 80, "1": 15}), 1)
        self.assertIsNone(trailing_flagdown_team({0: 20, 1: 20}))
        self.assertIsNone(trailing_flagdown_team({0: "bad", 1: 20}))
        self.assertEqual(flagdown_supply_x_bounds({0: 20, 1: 65}, 96), (50, 93))
        self.assertEqual(flagdown_supply_x_bounds({0: 80, 1: 15}, 96), (2, 46))
        self.assertIsNone(flagdown_supply_x_bounds({0: 20, 1: 20}, 96))

    def test_round_start_supply_is_placed_near_previous_loser(self):
        self.assertEqual(flagdown_round_start_supply_x_bounds(0, 96), (30, 40))
        self.assertEqual(flagdown_round_start_supply_x_bounds(1, 96), (56, 66))
        self.assertEqual(flagdown_round_start_supply_x_bounds(None, 96), (43, 53))

    def test_rewards_are_scheduled_every_fifteen_seconds(self):
        self.assertEqual(FLAGDOWN_SKILL_REWARD_INTERVAL_MS, 15_000)
        self.assertNotIn("skill", SUPPLY_REWARD_TYPES)
        self.assertIn("skill", DEATHMATCH_SUPPLY_REWARD_TYPES)
        self.assertEqual(
            DEATHMATCH_FLARE_SUPPLY_TYPES.count("skill")
            + DEATHMATCH_FLARE_SUPPLY_TYPES.count("flare_ammo"),
            3,
        )
        self.assertNotIn("플레어건", FLAGDOWN_SKILL_NAMES)

    def test_flagdown_reward_schedule_grants_an_unowned_skill(self):
        state = {}
        rewards = update_flagdown_skill_rewards(
            state,
            FLAGDOWN_SKILL_REWARD_INTERVAL_MS,
            (),
            FLAGDOWN_SKILL_NAMES,
            rng=random.Random(1),
        )
        self.assertEqual(len(rewards), 1)
        self.assertEqual(rewards[0]["type"], "skill")
        self.assertIn(rewards[0]["skill"], FLAGDOWN_SKILL_NAMES)

    def test_rewards_are_due_every_interval_without_repeats(self):
        state = {}
        skills = ("스킬 A", "스킬 B")
        rewards = update_flagdown_skill_rewards(
            state, FLAGDOWN_SKILL_REWARD_INTERVAL_MS - 1, (), skills,
            rng=random.Random(1),
        )
        self.assertEqual(rewards, [])

        rewards = update_flagdown_skill_rewards(
            state, FLAGDOWN_SKILL_REWARD_INTERVAL_MS, (), skills,
            rng=random.Random(1),
        )
        self.assertEqual(len(rewards), 1)
        self.assertEqual(rewards[0]["type"], "skill")

        rewards = update_flagdown_skill_rewards(
            state, FLAGDOWN_SKILL_REWARD_INTERVAL_MS * 2, (), skills,
            rng=random.Random(1),
        )
        self.assertEqual(len(rewards), 2)
        self.assertNotEqual(rewards[0]["skill"], rewards[1]["skill"])

    def test_duplicate_owned_skill_is_replaced_with_healing_item(self):
        state = {}
        rewards = update_flagdown_skill_rewards(
            state, FLAGDOWN_SKILL_REWARD_INTERVAL_MS, ("스킬 A",), ("스킬 A",),
            rng=random.Random(1),
        )
        self.assertEqual(rewards, [{"event_id": 1, "type": "heal"}])

    def test_acknowledgement_discards_processed_rewards(self):
        state = {
            "next_flagdown_skill_reward_id": 4,
            "flagdown_skill_rewards": [
                {"event_id": 1, "type": "heal"},
                {"event_id": 2, "type": "heal"},
                {"event_id": 3, "type": "heal"},
            ],
        }
        acknowledge_flagdown_skill_rewards(state, 2)
        self.assertEqual(
            state["flagdown_skill_rewards"],
            [{"event_id": 3, "type": "heal"}],
        )

        acknowledge_flagdown_skill_rewards(state, 100)
        self.assertEqual(state["flagdown_skill_rewards"], [])


if __name__ == "__main__":
    unittest.main()
