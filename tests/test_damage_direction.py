"""피격 순간의 방향, 수신자별 전송과 HUD 표시를 검증합니다."""

import unittest
from unittest.mock import patch

import pygame

import NetworkProtocol as protocol
import Server
from Config import GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN
from DamageDirection import DamageIndicators, RADIUS, damage_sector
from Lobby import LobbyState


class HitDirectionTests(unittest.TestCase):
    def setUp(self):
        self.events = Server.new_match_events()
        self.players = {
            "victim": dict(posX=100, posY=200, hp=100),
            "attacker": dict(posX=180, posY=200, hp=100),
            "other": dict(posX=140, posY=120, hp=100),
        }
        lobby = LobbyState()
        for pid in self.players:
            lobby.join(pid, GAME_MODE_DEATHMATCH)
            Server._start_event_streams(self.events, pid)
        lobby.match_player_ids[GAME_MODE_DEATHMATCH] = set(self.players)
        state = patch.multiple(
            Server, players=self.players, lobby=lobby, match_terrain=lambda mode: None,
            completed_match_winner_ids={},
        )
        state.start()
        self.addCleanup(state.stop)

    def hit(self, mode=GAME_MODE_DEATHMATCH, **changes):
        event = dict(target_id="victim", attacker_id="attacker", damage=5, created_at=1.0)
        event.update(changes)
        Server._append_damage_event(self.events, mode, event)
        return self.events["damage_events"][-1]

    def received(self, viewer, compact):
        snapshot = Server._match_snapshot(
            GAME_MODE_DEATHMATCH, self.events, viewer, Server.Session(), {}, 1.1,
            spectator=False, compact=compact,
        )
        wire = protocol.dumps(snapshot)
        if viewer != "victim":
            self.assertNotIn(b"damage_direction", wire)
        return protocol.load_game_response(wire)[viewer]["damage_events"]

    def test_only_victim_receives_frozen_direction_in_both_formats(self):
        self.hit()
        self.players["attacker"]["posX"] = 30
        self.players["victim"]["posY"] = 400
        for compact in (True, False):
            self.received("attacker", compact)
            self.received("other", compact)
            event, = self.received("victim", compact)
            self.assertEqual(event["damage_direction"], 0)
            self.assertEqual(event["age_ms"], 100)
            self.assertNotIn("attacker_x", event)
            self.assertNotIn("attacker_y", event)
        self.assertEqual(self.received("victim", True), [])

    def test_ignores_self_friendly_missing_and_zero_damage(self):
        for changes in (dict(attacker_id="victim"), dict(attacker_id="unknown"),
                        dict(attacker_id=None), dict(damage=0, shield_damage=0)):
            self.assertNotIn("damage_direction", self.hit(**changes))
        with patch.object(Server.lobby, "team_for", return_value=1):
            self.assertNotIn("damage_direction", self.hit(GAME_MODE_FLAGDOWN))
        self.assertEqual(self.hit(damage=0, shield_damage=3)["damage_direction"], 0)

    def test_eight_sectors_ignore_distance_and_handle_invalid_coordinates(self):
        target = self.players["victim"]
        for index, (x, y) in enumerate(((1, 0), (1, 1), (0, 1), (-1, 1),
                                        (-1, 0), (-1, -1), (0, -1), (1, -1))):
            for scale in (1, 900):
                attacker = dict(posX=100 + x * scale, posY=200 + y * scale)
                self.assertEqual(damage_sector(target, attacker), index)
        for attacker in (None, {}, target, dict(posX=None, posY=8), dict(posX=float("nan"), posY=7)):
            self.assertIsNone(damage_sector(target, attacker))


class DamageHudTests(unittest.TestCase):
    def setUp(self):
        self.hud = DamageIndicators()
        self.screen = pygame.Surface((640, 400))
        self.right = (320 + RADIUS, 200)
        self.up = (320, 200 - RADIUS)

    def hit(self, sector, now=1000, **changes):
        event = dict(target_id="local", attacker_id="enemy", damage=10, damage_direction=sector)
        event.update(changes)
        self.hud.on_damage(event, "local", now)

    def render(self, now, rotation=0):
        self.screen.fill((0, 0, 0))
        self.hud.draw(self.screen, now, camera_rotation_deg=rotation)

    def test_tangent_line_fades_and_expires_at_800_ms(self):
        self.hit(0)
        self.render(1000)
        self.assertEqual(self.screen.get_at(self.right).r, 255)
        self.assertEqual(self.screen.get_at((self.right[0], 220)).r, 255)
        self.assertEqual(self.screen.get_at((320, 200)).r, 0)
        self.render(1400)
        self.assertAlmostEqual(self.screen.get_at(self.right).r, 128, delta=1)
        self.render(1800)
        self.assertEqual(self.screen.get_at(self.right).r, 0)
        self.assertFalse(self.hud._expires)

    def test_same_sector_refreshes_and_other_sector_expires_independently(self):
        self.hit(0)
        self.hit(6)
        self.render(1000)
        self.assertEqual(self.screen.get_at(self.up).r, 255)
        self.hit(0, now=1500)
        self.hit(0, now=1550, age_ms=700)
        self.assertEqual(len(self.hud._expires), 2)
        self.render(1800)
        self.assertGreater(self.screen.get_at(self.right).r, 0)
        self.assertEqual(self.screen.get_at(self.up).r, 0)
        self.render(2300)
        self.assertFalse(self.hud._expires)

    def test_rotation_and_network_age(self):
        self.hit(0, age_ms=400)
        self.render(1000, rotation=90)
        self.assertEqual(self.screen.get_at(self.right).r, 0)
        self.assertAlmostEqual(self.screen.get_at(self.up).r, 128, delta=1)
        self.render(1400, rotation=90)
        self.assertFalse(self.hud._expires)

    def test_invalid_events_and_nonlocal_hits_do_not_allocate_marker(self):
        for sector in (None, True, -1, 8, "0"):
            self.hit(sector)
        self.hit(0, target_id="other")
        self.hit(0, attacker_id="local")
        self.hit(0, attacker_id=None)
        self.hit(0, age_ms=800)
        self.render(1000)
        self.assertFalse(self.hud._expires)
        self.assertIsNone(self.hud._marker)

    def test_maximum_eight_and_single_reusable_surface(self):
        for i in range(40):
            self.hit(i % 8)
        self.render(1000)
        self.assertEqual(len(self.hud._expires), 8)
        marker = self.hud._marker
        self.render(1250, rotation=35)
        self.assertIs(self.hud._marker, marker)
        self.hud.clear()
        self.render(1300)
        self.assertFalse(self.hud._expires)
