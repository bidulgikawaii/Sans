import unittest

import pygame

from Config import FPS, STUN_BULLET_SPEED
from HookMechanics import GrabHook
from SkillAndSlot import SKILL_BOOK


class MockPlayer:
    def __init__(self, x, y, size=20):
        self.rect = pygame.Rect(x, y, size, size)
        self.Hp = 100

    def Move(self, dx, dy):
        self.rect.x += round(dx)
        self.rect.y += round(dy)
        return bool(dx or dy)


class GrabHookTests(unittest.TestCase):
    def test_grab_is_registered_as_a_skill(self):
        self.assertIn("그랩", SKILL_BOOK)

    def test_swept_collision_hits_first_target_only(self):
        owner = MockPlayer(0, 0)
        first = {"hp": 100}
        second = {"hp": 100}
        hook = GrabHook()
        hook.launch(owner, (10, 10), (1, 0), 1)

        hit_id = hook.update(
            0.1,
            [
                ("first", pygame.Rect(50, 0, 20, 20), first),
                ("second", pygame.Rect(100, 0, 20, 20), second),
            ],
            None,
        )

        self.assertEqual(hit_id, "first")
        self.assertEqual(hook.state, "hit")
        self.assertEqual(hook.target_id, "first")

    def test_wall_stops_projectile_before_target(self):
        owner = MockPlayer(-100, 0)
        hook = GrabHook()
        hook.launch(owner, (10, 10), (1, 0), 2)

        def wall_collision(*segment):
            return segment[0] < 42 <= segment[2]

        hit_id = hook.update(
            0.1,
            [("target", pygame.Rect(60, 0, 20, 20), {"hp": 100})],
            wall_collision,
        )

        self.assertIsNone(hit_id)
        self.assertEqual(hook.state, "retracting")
        self.assertLess(hook.x, 42)

    def test_projectile_distance_uses_elapsed_seconds(self):
        owner = MockPlayer(0, 0)
        hook = GrabHook()
        hook.launch(owner, (10, 10), (1, 0))

        hook.update(0.05, [], None)

        self.assertAlmostEqual(hook.travelled, STUN_BULLET_SPEED * FPS * 0.9 * 0.05)

    def test_draw_renders_the_rope_and_projectile(self):
        owner = MockPlayer(0, 20)
        hook = GrabHook()
        hook.launch(owner, owner.rect.center, (1, 0))
        hook.update(0.05, [], None)
        surface = pygame.Surface((160, 64), pygame.SRCALPHA)

        hook.draw(surface)

        self.assertGreater(surface.get_bounding_rect().width, 0)

    def test_hit_target_is_pulled_smoothly_toward_owner(self):
        owner = MockPlayer(0, 0)
        target = MockPlayer(200, 0)
        hook = GrabHook()
        hook.launch(owner, (10, 10), (1, 0))
        hook.state = "pulling"
        hook.target_id = "target"

        hook.update(0.1, [("target", target.rect, target)], None)

        self.assertLess(target.rect.centerx, 210)
        self.assertGreater(target.rect.centerx, 120)
        self.assertEqual(hook.state, "pulling")


if __name__ == "__main__":
    unittest.main()
