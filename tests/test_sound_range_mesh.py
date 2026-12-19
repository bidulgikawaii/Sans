import unittest

import pygame

from GameRendering import draw_sound_range_mesh


class SoundRangeMeshTests(unittest.TestCase):
    def test_draws_colored_mesh_segments_for_all_three_zones(self):
        surface = pygame.Surface((2400, 2400))
        center = (1200, 1200)
        draw_sound_range_mesh(surface, center, 1.0)

        self.assertEqual(surface.get_at((1200, 1020))[:3], (80, 220, 150))
        self.assertEqual(surface.get_at((1650, 1200))[:3], (245, 205, 85))
        self.assertEqual(surface.get_at((1820, 1200))[:3], (235, 115, 95))
        self.assertEqual(surface.get_at((2100, 1200))[:3], (0, 0, 0))


if __name__ == "__main__":
    unittest.main()