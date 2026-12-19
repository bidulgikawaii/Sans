import unittest
from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pygame

import Settings
from AdminSkill import Movement
from Bullet import Bullet
from Config import (
    FPS, PLAYER_HASTE_SPEED, REVERSE_MAX_RANGE, REVERSE_MOVEMENT,
    REVERSE_PROJECTILE_RADIUS, REVERSE_PROJECTILE_SPEED, STUN_BULLET_SPEED,
)
from PlayerClass import Player
from ReverseMovement import ReverseRound


def actor(x, y=124):
    return dict(posX=x, posY=y, hp=100, weapon_id="shotgun")


class ReverseMovementTests(unittest.TestCase):
    def setUp(self):
        self.walls = set()
        self.arena = SimpleNamespace(
            tile_size=32, map_width=100, map_height=100,
            get_tile_at=lambda x, y: SimpleNamespace(tile_type=int((x, y) in self.walls)),
            is_in_water=lambda x, y: False, check_collision=lambda rect: False,
        )
        self.players = {"caster": actor(124), "far": actor(520),
                        "friend": actor(220), "enemy": actor(360)}
        self.game = ReverseRound()
        self.aim = dict(id=1, dx=10, dy=0)

    def shoot(self, when=0, owner="caster"):
        self.assertTrue(self.game.launch(owner, self.players[owner], self.aim, when))

    def tick(self, now, previous=None):
        self.game.advance(now, self.arena, self.players, self.players,
                          lambda a, b: b == "friend", previous)

    def test_first_enemy_before_wall_only_and_exact_expiry(self):
        self.walls.add((15, 5))
        self.shoot()
        self.tick(0.05)
        self.assertFalse(self.game.until)
        self.assertAlmostEqual(self.game.shots[0].distance, STUN_BULLET_SPEED * FPS * 0.05)
        shot = self.game.shots[0]
        self.tick(1)
        self.assertEqual(list(self.game.until), ["enemy"])
        self.assertFalse(self.game.shots)
        body = Player.hitboxes_for_position(360, 124, 72, 72)[1]
        self.assertAlmostEqual(shot.position(shot.distance)[0], body.left - REVERSE_PROJECTILE_RADIUS)
        impact = (body.left - REVERSE_PROJECTILE_RADIUS - 160) / REVERSE_PROJECTILE_SPEED
        self.assertAlmostEqual(self.game.until["enemy"], impact + 5)
        self.tick(impact + 4.999)
        self.assertIn("enemy", self.game.until)
        self.tick(impact + 5)
        self.assertFalse(self.game.until)

    def test_first_hit_consumes_shot_for_all_viewers(self):
        self.shoot()
        self.tick(0.4)
        for viewer in self.players:
            view = {pid: dict(player) for pid, player in self.players.items()}
            self.game.write_snapshot(view, viewer, 0.4)
            self.assertEqual(view[viewer]["reverse_shots"], [])
            self.assertIn(REVERSE_MOVEMENT, view["enemy"]["status_effects"])
        self.tick(1.2)
        self.assertEqual(set(self.game.until), {"enemy"})

    def test_own_dummy_blocks_shot_and_does_not_block_other_players(self):
        self.game.sync_dummy("caster", [270, 124], self.arena)
        self.shoot()
        self.tick(1)
        self.assertFalse(self.game.shots)
        self.assertNotIn("enemy", self.game.until)
        self.game.write_snapshot(self.players, "caster", 1)
        self.assertGreater(self.players["caster"]["reverse_dummy_ms"], 0)
        self.game.write_snapshot(self.players, "friend", 1)
        self.assertNotIn("reverse_dummy_ms", self.players["friend"])
        self.shoot(1, "friend")
        self.tick(2)
        self.assertIn("enemy", self.game.until)
        self.game.sync_dummy("caster", None, self.arena)
        self.game.write_snapshot(self.players, "caster", 2)
        self.assertNotIn("reverse_dummy_ms", self.players["caster"])

    def test_overlapping_enemy_hit_on_launch_frame(self):
        self.players["enemy"] = actor(125)
        self.shoot()
        self.tick(0)
        self.assertFalse(self.game.shots)
        self.assertEqual(self.game.until, {"enemy": 5})

    def test_wall_blocks_even_in_one_long_frame_and_miss_costs_cooldown(self):
        self.walls.add((9, 4))
        self.shoot()
        self.tick(2)
        self.assertFalse(self.game.shots)
        self.assertFalse(self.game.until)
        launch = lambda seq, now: self.game.launch(
            "caster", self.players["caster"], dict(self.aim, id=seq), now)
        self.assertFalse(launch(2, 24.999))
        self.assertTrue(launch(3, 25))
        self.assertFalse(launch(3, 50))

    def test_range_and_fixed_direction(self):
        self.players["enemy"] = actor(160 + REVERSE_MAX_RANGE + 40)
        self.players["far"]["posY"] = 250
        self.shoot()
        self.players["caster"]["posY"] = 500
        self.aim.update(dx=0, dy=1)
        flight_time = REVERSE_MAX_RANGE / REVERSE_PROJECTILE_SPEED
        self.tick(flight_time / 2)
        shot = self.game.shots[0]
        self.assertEqual(shot.position(shot.distance), (160 + REVERSE_MAX_RANGE / 2, 160))
        self.tick(flight_time)
        self.assertEqual(shot.distance, REVERSE_MAX_RANGE)
        self.assertFalse(self.game.shots)
        self.assertFalse(self.game.until)

    def test_target_crossing_path_and_fps_independence(self):
        # 표적이 이동 도중 정확히 중간 지점에서 탄의 경로를 가로지릅니다.
        self.players["enemy"]["posY"] = 248
        self.shoot()
        time_to_enemy = (360 - 124) / REVERSE_PROJECTILE_SPEED
        self.tick(2 * time_to_enemy, {"enemy": (360, 0)})
        self.assertIn("enemy", self.game.until)
        self.players["enemy"]["posY"] = 124
        deadlines = []
        for fps in (1, 30, 144):
            self.game = ReverseRound()
            self.shoot()
            for i in range(1, fps + 1):
                self.tick(i / fps)
            deadlines.append(self.game.until["enemy"])
        for deadline in deadlines:
            self.assertAlmostEqual(deadline, deadlines[0])

    def test_refresh_death_leave_and_round_isolation(self):
        self.shoot()
        self.tick(1)
        deadline = self.game.until["enemy"]
        self.players["caster"]["posY"] = 400
        self.players["second"] = actor(124)
        self.shoot(3, "second")
        self.tick(4)
        self.assertAlmostEqual(self.game.until["enemy"], deadline + 3)
        self.tick(deadline)
        view = {"enemy": dict(actor(360), status_effects={"other": 10})}
        self.game.write_snapshot(view, "enemy", deadline)
        self.assertAlmostEqual(view["enemy"]["status_effects"][REVERSE_MOVEMENT], 3000, delta=1)
        self.assertEqual(view["enemy"]["status_effects"]["other"], 10)
        self.players["enemy"]["hp"] = 0
        view["enemy"]["hp"] = 0
        self.game.write_snapshot(view, "enemy", 6)
        self.assertEqual(view["enemy"]["status_effects"], {"other": 10})
        self.tick(6)
        self.players["enemy"]["hp"] = 100
        self.tick(6.1)
        self.assertFalse(self.game.until)
        self.game.leave("second")
        self.assertNotIn("second", self.game.ready)
        self.assertFalse(ReverseRound().ready)

    def test_dead_stun_or_invalid_aim(self):
        for i, data in enumerate((dict(hp=0), dict(stunned_until=2), {}, {}, {}), 1):
            aim = dict(self.aim, id=i, dx=[1, 1, 0, float("nan"), "1"][i-1])
            self.assertFalse(self.game.launch("caster", dict(actor(124), **data), aim, 1))
        self.assertFalse(self.game.ready)

    def test_eight_directions_and_arrows_send_original_input(self):
        loader = Mock()
        loader.GetPlayer.return_value = pygame.Surface((72, 72))
        player = Player(360, 124, 72, loader)
        with patch.dict(Settings.key_bindings, Settings.DEFAULT_KEY_BINDINGS, clear=True):
            for left, right, up, down in ((pygame.K_a, pygame.K_d, pygame.K_w, pygame.K_s),
                                          (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_UP, pygame.K_DOWN)):
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        keys = defaultdict(bool, {left: dx < 0, right: dx > 0, up: dy < 0, down: dy > 0})
                        with patch("pygame.key.get_pressed", return_value=keys):
                            player.handle_input()
                            self.assertAlmostEqual(player.X, 360 + dx * player.normal_speed)
                            self.assertAlmostEqual(player.Y, 124 + dy * player.normal_speed)
                            self.assertEqual(player.handle_input(reversed_input=True), (dx, dy))
                            self.assertAlmostEqual(player.X, 360)
                            self.assertAlmostEqual(player.Y, 124)
            self.assertEqual(Settings.key_bindings, Settings.DEFAULT_KEY_BINDINGS)
        player.Move(12, -7)
        self.assertAlmostEqual(player.X, 372)
        self.assertAlmostEqual(player.Y, 117)
        with patch("Bullet._get_bullet_surface", return_value=pygame.Surface((8, 8))):
            bullet = Bullet()
        bullet.launch(*player.rect.center, player.rect.centerx + 100, player.rect.centery)
        self.assertGreater(bullet.speed_x, 0)
        self.assertEqual(bullet.angle, 0)

    def test_server_ignores_spoofed_position_and_restores_input(self):
        motion = Movement(0)
        player = self.players["enemy"]
        packet = dict(posX=600, posY=124, move_input=[1, -1])
        x, y, corrected = motion.validate(player, packet, self.arena, 1, 1, True)
        self.assertTrue(corrected)
        self.assertLess(x, 360)
        self.assertGreater(y, 124)
        normal = motion.validate(player, packet, self.arena, 2, 1, False)
        self.assertAlmostEqual(normal[0] - 360, 360 - x)
        self.assertAlmostEqual(normal[1] - 124, 124 - y)
        for raw in ([50, 0], None, "10", [True, 0]):
            result = Movement(0).validate(player, dict(packet, move_input=raw), self.arena, 1, 1, True)
            self.assertEqual(result[:2], (360, 124))

    def test_admin_speed_haste_stun_grab_and_external_pull(self):
        player = self.players["enemy"]
        packet = dict(posX=364, posY=124, move_input=[1, 0])
        def move(scale=1, holes=()):
            return Movement(0).validate(player, packet, self.arena, 1, scale, True, holes)[:2]
        player["haste_until"] = 2
        for scale in (0, 0.05, 1, 1.5, 2):
            self.assertAlmostEqual(move(scale)[0], 360 - PLAYER_HASTE_SPEED * scale)
        player["stunned_until"] = 2
        self.assertEqual(move(), (360, 124))
        player["hook_pull"] = dict(expires_at=2)
        for scale in (0, 1, 2):
            self.assertEqual(move(scale), (364, 124))
        del player["hook_pull"], player["stunned_until"]
        packet["move_input"] = [0, 0]
        holes = [dict(x=410, y=160)]
        self.assertGreater(move(0, holes)[0], 360)
        self.assertEqual(move(0, holes), move(1, holes))
        self.assertEqual(move(1, holes), move(2, holes))
        self.arena.check_collision = lambda rect: True
        packet["move_input"] = [1, 0]
        self.assertEqual(move(), (360, 124))

    def test_client_speed_only_affects_direct_input(self):
        loader = Mock()
        loader.GetPlayer.return_value = pygame.Surface((72, 72))
        for scale in (0, 0.5, 1, 2):
            player = Player(360, 124, 72, loader)
            player.admin_speed_multiplier = scale
            keys = defaultdict(bool, {Settings.get_key("move_right"): True})
            with patch("pygame.key.get_pressed", return_value=keys):
                self.assertEqual(player.handle_input(reversed_input=True), (1, 0))
            self.assertAlmostEqual(player.X, 360 - scale * player.normal_speed)
            player.Move(12, -7)
            self.assertAlmostEqual(player.X, 372 - scale * player.normal_speed)
            self.assertAlmostEqual(player.Y, 117)
