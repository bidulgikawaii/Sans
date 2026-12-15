import unittest
from unittest.mock import patch

import pygame

from MiniMap import MiniMap


class TileGenerator:
    map_width = 4
    map_height = 4
    tile_size = 32
    map_revision = 0
    map_data = {}


class MiniMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.font.init()

    def test_hawk_vision_shows_remote_player_positions_only_while_active(self):
        minimap = MiniMap(
            TileGenerator(),
            size=(80, 80),
            margin=(10, 10),
            font=pygame.font.Font(None, 14),
        )
        surface = pygame.Surface((320, 320))
        players = {
            "local": {"posX": 0, "posY": 0, "hp": 100},
            "remote": {"posX": 64, "posY": 64, "hp": 100},
        }

        with patch.object(pygame.draw, "circle") as draw_circle:
            with patch.object(pygame.draw, "ellipse") as draw_ellipse:
                minimap.draw(
                    surface,
                    (16, 16),
                    players=players,
                    local_player_id="local",
                )
        self.assertEqual(draw_ellipse.call_count, 0)
        inactive_colors = [call.args[1] for call in draw_circle.call_args_list]
        self.assertNotIn((255, 210, 100), inactive_colors)

        with patch.object(pygame.draw, "circle") as draw_circle:
            with patch.object(pygame.draw, "ellipse") as draw_ellipse:
                minimap.draw(
                    surface,
                    (16, 16),
                    players=players,
                    local_player_id="local",
                    reveal_players=True,
                )
        self.assertEqual(draw_ellipse.call_count, 2)

        self.assertTrue(
            any(
                call.args[1] == (255, 210, 100)
                and call.args[2] == (50, 50)
                for call in draw_circle.call_args_list
            )
        )


if __name__ == "__main__":
    unittest.main()
