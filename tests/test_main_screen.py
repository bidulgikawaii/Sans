import unittest
from collections import defaultdict
from unittest.mock import patch

import pygame

from Config import GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN
from FontAssets import get_game_font
from MainScreen import MainScreenRenderer, is_space_press, lobby_confirm_prompt, lobby_ready_request
from Lobby import LobbyState
from Settings import DEFAULT_KEY_BINDINGS, DEFAULT_SETTINGS


class MainScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()

    @classmethod
    def tearDownClass(cls):
        pygame.quit()

    def test_credits_button_and_return_fit_both_settings_views(self):
        for size in ((1920, 1080), (1280, 720)):
            surface = pygame.Surface(size)
            renderer = MainScreenRenderer(surface, {}, get_game_font(30), size)
            for overlay in (False, True):
                with self.subTest(size=size, overlay=overlay):
                    controls = renderer.draw_settings(
                        DEFAULT_SETTINGS, DEFAULT_KEY_BINDINGS, overlay=overlay
                    )
                    credits = controls.pop("credits")
                    keys = controls.pop("keys")
                    self.assertTrue(surface.get_rect().contains(credits))
                    for rect in (*keys.values(), *controls.values()):
                        self.assertFalse(credits.colliderect(rect))

                    controls = renderer.draw_settings(
                        DEFAULT_SETTINGS, DEFAULT_KEY_BINDINGS, overlay=overlay, credits_open=True
                    )
                    self.assertEqual(set(controls), {"credits_back"})
                    self.assertTrue(surface.get_rect().contains(controls["credits_back"]))

    def test_space_recognizes_physical_key_and_ignores_repeat_or_held_alt(self):
        def space(**attrs):
            return pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_SPACE, **attrs})

        self.assertTrue(is_space_press(space()))
        self.assertTrue(is_space_press(space(key=pygame.K_UNKNOWN, scancode=pygame.KSCAN_SPACE)))
        self.assertFalse(is_space_press(space(repeat=True)))
        self.assertFalse(is_space_press(space(key=pygame.K_RETURN)))
        self.assertFalse(is_space_press(pygame.event.Event(pygame.KEYUP, key=pygame.K_SPACE)))
        keys = defaultdict(bool)
        with patch("pygame.key.get_pressed", return_value=keys):
            self.assertTrue(is_space_press(space(mod=pygame.KMOD_RALT)))
            keys[pygame.K_LALT] = True
            self.assertFalse(is_space_press(space(mod=pygame.KMOD_LALT)))

    def test_wait_for_teams_then_confirm_and_cancel_after_player_leaves(self):
        lobby = LobbyState()
        def status():
            return dict(lobby.status("a"), accepted=True)

        lobby.join("a", GAME_MODE_FLAGDOWN)
        self.assertIsNone(lobby_ready_request(status(), True))
        self.assertIn("예약", lobby_confirm_prompt(status(), True))
        lobby.join("b", GAME_MODE_FLAGDOWN)
        lobby.set_team("a", 0)
        self.assertIsNone(lobby_ready_request(status(), True))
        lobby.set_team("b", 1)
        self.assertIsNone(lobby_ready_request(status(), None))
        self.assertEqual(lobby_ready_request(status(), True), {"type": "lobby_ready", "ready": True})
        self.assertTrue(lobby.set_ready("a", True))
        lobby.leave("b")
        self.assertFalse(status()["can_confirm"])
        self.assertEqual(lobby_ready_request(status(), False), {"type": "lobby_ready", "ready": False})

    def test_ready_request_requires_active_membership(self):
        status = {"can_confirm": True, "accepted": False}
        self.assertIsNone(lobby_ready_request(status, True))
        self.assertIsNone(lobby_ready_request(dict(status, started=True, accepted=True), False))
        self.assertIn("다시 연결", lobby_confirm_prompt({"disconnected": True}, False))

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
