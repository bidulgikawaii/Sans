import unittest

import pygame

from Config import GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN
from FontAssets import get_game_font
from MainScreen import MainScreenRenderer


class MainScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()

    @classmethod
    def tearDownClass(cls):
        pygame.quit()

    def make_lobby_status(self):
        return {
            "count": 12,
            "max_players": 12,
            "ready_count": 4,
            "confirmed": False,
            "can_confirm": False,
            "started": False,
            "all_ready": False,
            "host_id": "player-0",
            "team_id": 0,
            "player_id": "player-0",
            "is_host": True,
            "players": [
                {
                    "id": f"player-{index}",
                    "name": f"긴닉네임_{index}",
                    "team_id": None,
                    "confirmed": index % 2 == 0,
                }
                for index in range(12)
            ],
            "map_options": [
                {"id": f"map_{index}", "label": f"맵 {index}", "votes": index - 1}
                for index in range(1, 4)
            ],
            "selected_map": "map_2",
            "map_vote": "map_1",
        }

    def test_flagdown_team_and_map_controls_fit_common_screen_sizes(self):
        for size in ((1920, 1080), (1280, 720)):
            with self.subTest(size=size):
                surface = pygame.Surface(size)
                renderer = MainScreenRenderer(
                    surface,
                    {"GameStart": pygame.Surface((300, 90))},
                    get_game_font(30),
                    size,
                )

                controls = renderer.draw_loading(
                    self.make_lobby_status(),
                    GAME_MODE_FLAGDOWN,
                    12,
                )

                self.assertEqual(set(controls["teams"]), {0, None, 1})
                self.assertEqual(len(controls["maps"]), 3)
                for rect in (*controls["teams"].values(), *controls["maps"].values()):
                    self.assertTrue(surface.get_rect().contains(rect))
                team_rects = list(controls["teams"].values())
                self.assertFalse(team_rects[0].colliderect(team_rects[1]))
                self.assertFalse(team_rects[1].colliderect(team_rects[2]))

    def test_flagdown_lobby_ignores_malformed_player_entries(self):
        status = self.make_lobby_status()
        status["players"] = [None, "invalid", {"name": "이름", "team_id": None}]
        surface = pygame.Surface((1280, 720))
        renderer = MainScreenRenderer(
            surface,
            {"GameStart": pygame.Surface((300, 90))},
            get_game_font(30),
            surface.get_size(),
        )

        controls = renderer.draw_loading(status, GAME_MODE_FLAGDOWN, 12)

        self.assertIn(None, controls["teams"])

    def test_deathmatch_lobby_has_no_map_selection_controls(self):
        surface = pygame.Surface((1280, 720))
        renderer = MainScreenRenderer(
            surface,
            {"GameStart": pygame.Surface((300, 90))},
            get_game_font(30),
            surface.get_size(),
        )

        controls = renderer.draw_loading(
            self.make_lobby_status(),
            GAME_MODE_DEATHMATCH,
            12,
        )

        self.assertEqual(controls["maps"], {})

    def test_main_weapon_preview_preserves_image_aspect_ratio(self):
        surface = pygame.Surface((1280, 720))
        weapon_image = pygame.Surface((600, 120))
        renderer = MainScreenRenderer(
            surface,
            {
                "TitleText": pygame.Surface((300, 80)),
                "MainProfile": pygame.Surface((200, 60)),
            },
            get_game_font(30),
            surface.get_size(),
        )

        renderer.draw_main("기관단총", weapon_image)
        preview = renderer._weapon_previews[id(weapon_image)]
        fitted_rect = preview.get_bounding_rect()

        self.assertEqual(preview.get_size(), (240, 120))
        self.assertAlmostEqual(fitted_rect.width / fitted_rect.height, 5.0, places=1)


if __name__ == "__main__":
    unittest.main()
