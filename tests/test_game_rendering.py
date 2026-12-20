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

    def test_rotate_then_scale_preserves_the_original_output_dimensions(self):
        source = pygame.Surface((61, 35), pygame.SRCALPHA)

        for angle in (0, 15, 37, 45, 90, 135, 270):
            with self.subTest(angle=angle):
                expected = pygame.transform.rotate(
                    pygame.transform.scale(source, (640, 360)),
                    angle,
                )

                actual = GameRendering.rotate_then_scale(
                    source,
                    (640, 360),
                    angle,
                )

                self.assertEqual(actual.get_size(), expected.get_size())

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

    def test_end_countdown_starts_large_and_shrinks_toward_center(self):
        surface = pygame.Surface((320, 240), pygame.SRCALPHA)
        font = pygame.font.Font(None, 112)

        large_rect = GameRendering.draw_animated_countdown(
            surface, "10", font, (255, 185, 175), (160, 120), 0
        )
        small_rect = GameRendering.draw_animated_countdown(
            surface, "9", font, (255, 225, 165), (160, 120), 1
        )

        self.assertGreater(large_rect.width, small_rect.width)
        self.assertEqual(large_rect.center, (160, 120))
        self.assertEqual(small_rect.center, (160, 120))

    def test_game_start_cinematic_draws_expanding_intro(self):
        surface = pygame.Surface((320, 240), pygame.SRCALPHA)
        surface.fill((60, 70, 80, 255))
        title = pygame.font.Font(None, 48).render("START", True, (255, 225, 120))

        GameRendering.draw_game_start_cinematic(surface, title, 180, 1500)

        self.assertNotEqual(surface.get_at((8, 8)), pygame.Color(60, 70, 80, 255))
        self.assertNotEqual(surface.get_at((160, 90)), pygame.Color(60, 70, 80, 255))

    def test_flagdown_result_messages_name_both_teams(self):
        self.assertEqual(
            GameRendering.flagdown_result_messages(0),
            ("청팀 승리", "홍팀 패배"),
        )
        self.assertEqual(
            GameRendering.flagdown_result_messages(1),
            ("홍팀 승리", "청팀 패배"),
        )
        self.assertEqual(
            GameRendering.flagdown_result_messages(None),
            ("라운드 무승부", ""),
        )

    def test_flagdown_result_auto_continue_timer_expires_after_two_seconds(self):
        self.assertEqual(GameRendering.flagdown_result_remaining_ms(1000, 1000), 2000)
        self.assertEqual(GameRendering.flagdown_result_remaining_ms(1000, 2999), 1)
        self.assertEqual(GameRendering.flagdown_result_remaining_ms(1000, 3000), 0)

    def test_flagdown_gauge_positions_are_swapped_by_team(self):
        panel = pygame.Rect(100, 50, 620, 128)

        blue_gauge = GameRendering.flagdown_gauge_rect(panel, 0)
        red_gauge = GameRendering.flagdown_gauge_rect(panel, 1)

        self.assertGreater(blue_gauge.left, red_gauge.left)
        self.assertEqual(red_gauge.left, panel.left + 24)
        self.assertEqual(blue_gauge.left, panel.left + 324)

    def test_death_overlay_tints_scene_red_and_draws_header(self):
        surface = pygame.Surface((320, 260), pygame.SRCALPHA)
        surface.fill((100, 100, 100, 255))

        GameRendering.draw_death_overlay(
            surface, pygame.font.Font(None, 42), 400
        )

        tinted_pixel = surface.get_at((8, 8))
        self.assertGreater(tinted_pixel.r, tinted_pixel.g)
        self.assertEqual(surface.get_at((160, 170)).a, 255)

    def test_black_hole_weapon_uses_a_larger_held_display_size(self):
        self.assertGreater(
            GameRendering.held_weapon_display_size("blackhole_generator", 1),
            GameRendering.held_weapon_display_size("rifle", 1),
        )

    def test_smg_and_sniper_have_larger_held_display_sizes(self):
        rifle_size = GameRendering.held_weapon_display_size("rifle", 1)

        self.assertGreater(
            GameRendering.held_weapon_display_size("smg", 1), rifle_size
        )
        self.assertGreater(
            GameRendering.held_weapon_display_size("sniper", 1), rifle_size
        )

    def test_map_boundary_shadows_leave_the_playable_area_untouched(self):
        surface = pygame.Surface((100, 100), pygame.SRCALPHA)
        surface.fill((30, 40, 50, 255))

        GameRendering.draw_map_boundary_shadows(
            surface, 20, 20, 80, 80, 100, 100
        )

        self.assertEqual(surface.get_at((10, 50)), pygame.Color(0, 0, 0, 255))
        self.assertEqual(surface.get_at((50, 50)), pygame.Color(30, 40, 50, 255))

    def test_visibility_layers_reuse_geometry_without_changing_their_output(self):
        class Geometry:
            is_empty = False
            geom_type = "Polygon"
            exterior = type(
                "Exterior",
                (),
                {"coords": ((10, 10), (50, 10), (50, 50), (10, 50), (10, 10))},
            )()

        geometry = Geometry()
        shadow = pygame.Surface((64, 64), pygame.SRCALPHA)
        shadow.fill((0, 0, 0, 128))
        highlight = pygame.Surface((64, 64), pygame.SRCALPHA)

        GameRendering.draw_visibility_layers(
            shadow, highlight, geometry, 0, 0, 1, (100, 150, 200, 36)
        )

        self.assertEqual(shadow.get_at((20, 20)).a, 0)
        self.assertEqual(shadow.get_at((5, 5)).a, 128)
        self.assertEqual(
            highlight.get_at((20, 20)), pygame.Color(100, 150, 200, 36)
        )

    def test_hawk_vision_marker_draws_an_eye(self):
        surface = pygame.Surface((40, 30), pygame.SRCALPHA)

        GameRendering.draw_hawk_eye_marker(surface, (20, 15))

        self.assertEqual(surface.get_at((20, 15)), pygame.Color(255, 255, 255))

    def test_health_loss_flashes_then_eases_to_the_new_value(self):
        animation = GameRendering.HealthBarAnimation()
        self.assertEqual(animation.update(100, 0), (100, False))
        self.assertEqual(animation.update(60, 100), (100, True))

        self.assertEqual(animation.update(60, 200), (100, True))
        self.assertEqual(animation.update(60, 210), (100, False))

        displayed_hp, flash = animation.update(60, 300)
        self.assertFalse(flash)
        self.assertGreater(displayed_hp, 60)
        self.assertLess(displayed_hp, 100)
        self.assertEqual(animation.update(60, 570), (60, False))

    def test_health_gain_cancels_the_damage_animation(self):
        animation = GameRendering.HealthBarAnimation()
        animation.update(50, 0)
        animation.update(20, 100)

        self.assertEqual(animation.update(40, 120), (40, False))

    def test_health_bar_uses_white_only_during_damage_flash(self):
        surface = pygame.Surface((120, 60), pygame.SRCALPHA)
        frame = pygame.Surface((100, 40), pygame.SRCALPHA)
        args = (surface, 0, 0, 30, 100, frame, (100, 40), (0.8, 0.4))

        GameRendering.draw_health_bar(*args, display_value=60, flash=True)
        self.assertEqual(surface.get_at((11, 13)), pygame.Color("white"))

        surface.fill((0, 0, 0, 0))
        GameRendering.draw_health_bar(*args, display_value=60, flash=False)
        self.assertEqual(surface.get_at((11, 13)), pygame.Color("red"))


if __name__ == "__main__":
    unittest.main()
