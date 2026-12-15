import unittest
from unittest.mock import patch

import pygame

import GameRendering


class GameRenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.font.init()

    def test_teleport_cooldown_draws_without_a_quick_slot_assignment(self):
        surface = pygame.Surface((160, 160))
        teleport_rect = pygame.Rect(20, 20, 100, 120)
        font = pygame.font.Font(None, 16)
        teleport_font = pygame.font.Font(None, 14)

        with patch.object(GameRendering.pygame.time, "get_ticks", return_value=100):
            with patch.object(GameRendering, "draw_cooldown_indicator") as draw:
                GameRendering.draw_quick_slot_cooldowns(
                    surface,
                    [],
                    {"텔포": 1100},
                    font,
                    teleport_rect,
                    teleport_font,
                )

        draw.assert_called_once()
        self.assertEqual(draw.call_args.args[1], teleport_rect)
        self.assertIs(draw.call_args.args[4], teleport_font)
        self.assertEqual(draw.call_args.args[5], (150, 255, 170))
        self.assertFalse(draw.call_args.kwargs["dim"])

    def test_cooldown_indicator_can_leave_icon_background_undimmed(self):
        surface = pygame.Surface((60, 60))
        surface.fill((100, 100, 100))
        font = pygame.font.Font(None, 14)

        GameRendering.draw_cooldown_indicator(
            surface,
            pygame.Rect(10, 10, 40, 40),
            500,
            1000,
            font,
            dim=False,
        )

        self.assertEqual(surface.get_at((11, 30))[:3], (100, 100, 100))


if __name__ == "__main__":
    unittest.main()
