import unittest

import Server
from Config import VISION_SKILL_RADIUS


class _Terrain:
    def __init__(self, visible):
        self.visible = visible
        self.calls = []

    def is_point_visible_from(self, source_x, source_y, target_x, target_y, radius):
        self.calls.append((source_x, source_y, target_x, target_y, radius))
        return self.visible


class HawkEyeVisibilityTests(unittest.TestCase):
    def test_marks_only_living_non_stealthed_targets_in_sight(self):
        snapshot = {
            "hunter": {
                "hp": 100,
                "hawk_vision_until": 10.0,
                "posX": 20,
                "posY": 40,
            },
            "target": {"hp": 100, "posX": 80, "posY": 100},
            "stealthed": {
                "hp": 100,
                "stealth": True,
                "posX": 120,
                "posY": 140,
            },
            "dead": {"hp": 0, "posX": 160, "posY": 180},
        }
        terrain = _Terrain(visible=True)

        Server.mark_hawk_eye_target(snapshot, "target", terrain, now=9.0)

        self.assertTrue(snapshot["target"]["hawk_eye_targeted"])
        self.assertEqual(
            terrain.calls,
            [(56, 76, 116, 136, VISION_SKILL_RADIUS)],
        )

        Server.mark_hawk_eye_target(snapshot, "stealthed", terrain, now=9.0)
        Server.mark_hawk_eye_target(snapshot, "dead", terrain, now=9.0)
        Server.mark_hawk_eye_target(snapshot, "hunter", terrain, now=9.0)

        self.assertFalse(snapshot["stealthed"]["hawk_eye_targeted"])
        self.assertFalse(snapshot["dead"]["hawk_eye_targeted"])
        self.assertFalse(snapshot["hunter"]["hawk_eye_targeted"])

    def test_does_not_mark_target_when_line_of_sight_is_blocked(self):
        snapshot = {
            "hunter": {
                "hp": 100,
                "hawk_vision_until": 10.0,
                "posX": 20,
                "posY": 40,
            },
            "target": {"hp": 100, "posX": 80, "posY": 100},
        }
        terrain = _Terrain(visible=False)

        Server.mark_hawk_eye_target(snapshot, "target", terrain, now=9.0)

        self.assertFalse(snapshot["target"]["hawk_eye_targeted"])

    def test_expired_hawk_vision_does_not_mark_target(self):
        snapshot = {
            "hunter": {
                "hp": 100,
                "hawk_vision_until": 8.0,
                "posX": 20,
                "posY": 40,
            },
            "target": {"hp": 100, "posX": 80, "posY": 100},
        }
        terrain = _Terrain(visible=True)

        Server.mark_hawk_eye_target(snapshot, "target", terrain, now=9.0)

        self.assertFalse(snapshot["target"]["hawk_eye_targeted"])
        self.assertEqual(terrain.calls, [])


if __name__ == "__main__":
    unittest.main()
