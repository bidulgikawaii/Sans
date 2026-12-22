"""Regression checks for shared match updates, event delivery and wall shadows."""

from unittest import TestCase
from unittest.mock import patch

import NetworkProtocol as protocol
import Server
from Config import GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN
from Lobby import LobbyState
from SpawnTiles import fixed_spawn_tiles
from TileGenerator import Tile, TileGenerator, VISION_CIRCLE, VISION_CONE, VISION_LINE, VISION_RECTANGLE


class MatchUpdateTests(TestCase):
    def setUp(self):
        self.events = Server.new_match_events()
        self.mode = GAME_MODE_DEATHMATCH
        self.players = {
            pid: dict(hp=100, posX=128, posY=160, wards=[(40, 60)], ward_health={"40:60": 2},
                      mine_ack_id=9, flagdown_skill_rewards=[{"event_id": 3}], bullets=[])
            for pid in ("fast", "slow")
        }
        lobby = LobbyState()
        for pid in self.players:
            lobby.join(pid, self.mode)
            Server._start_event_streams(self.events, pid)
        lobby.match_player_ids[self.mode] = set(self.players)
        state = patch.multiple(
            Server, lobby=lobby, players=self.players, match_events={self.mode: self.events},
            completed_match_winner_ids={}, match_terrain=lambda mode: None,
        )
        state.start()
        self.addCleanup(state.stop)

    def snapshot(self, viewer="fast", compact=True, spectator=False):
        message = Server._match_snapshot(
            self.mode, self.events, viewer, Server.Session(), {"elapsed_ms": 5000}, 10.0,
            compact=compact, spectator=spectator,
        )
        return protocol.dumps(message)

    def test_wire_formats_preserve_player_fields_and_personal_state(self):
        for spectator in (False, True):
            with self.subTest(spectator=spectator):
                full = self.snapshot(compact=False, spectator=spectator)
                small = self.snapshot(spectator=spectator)
                self.assertLess(len(small), len(full))
                restored = protocol.load_game_response(small)
                self.assertEqual(restored, protocol.loads(full))
                self.assertEqual(restored["fast"]["flagdown_progress"], {0: 0, 1: 0})
                self.assertIn("control", restored["fast"])
                self.assertNotIn("control", restored["slow"])
                self.assertEqual(restored["fast"]["mine_ack_id"], 9)
                self.assertEqual(restored["slow"]["mine_ack_id"], 0)
                self.assertEqual(restored["slow"]["flagdown_skill_rewards"], [])
                self.assertNotIn("control", self.players["fast"])
                if not spectator:
                    self.assertEqual(restored["fast"]["ward_hp"], [2])
                    self.assertEqual(restored["fast"]["flagdown_skill_rewards"], [{"event_id": 3}])

    def test_bullets_wait_for_slow_spectator_and_are_sent_once_in_order(self):
        bullets = self.events["bullet_events"]
        for index in (1, 2):
            bullets.append(dict(event_id=index, created_at=9.5))
        first = protocol.load_game_response(self.snapshot())
        self.assertEqual([b["event_id"] for b in first["fast"]["bullets"]], [1, 2])
        self.assertEqual(first["fast"]["bullets"][0]["age_ms"], 500)
        self.assertEqual(protocol.load_game_response(self.snapshot())["fast"]["bullets"], [])
        self.assertEqual(len(bullets), 2)
        late = protocol.loads(self.snapshot("slow", compact=False, spectator=True))
        self.assertEqual(late["slow"]["bullets"], first["fast"]["bullets"])
        self.assertFalse(bullets)

    def test_history_is_per_viewer_and_mines_can_explode_out_of_order(self):
        events = self.events
        events["mine_blast_events"].append({"mine_id": 6})
        events["damage_events"].append({"event_id": 1, "created_at": 9.0})
        protocol.load_game_response(self.snapshot(spectator=True))
        first = protocol.load_game_response(self.snapshot())["fast"]
        self.assertEqual(first["damage_events"][0]["age_ms"], 1000)
        self.assertEqual(first["mine_blast_events"], [{"mine_id": 6}])
        events["mine_blast_events"].append({"mine_id": 2})
        second = protocol.load_game_response(self.snapshot())["fast"]
        self.assertEqual(second["damage_events"], [])
        self.assertEqual(second["mine_blast_events"], [{"mine_id": 2}])
        late = protocol.load_game_response(self.snapshot("slow"))["slow"]
        self.assertEqual(late["damage_events"], first["damage_events"])
        self.assertEqual(late["mine_blast_events"], events["mine_blast_events"])
        legacy = protocol.loads(self.snapshot(compact=False))["fast"]
        self.assertEqual(legacy["mine_blast_events"], late["mine_blast_events"])
        self.assertEqual(legacy["damage_events"], late["damage_events"])

    def test_lobby_and_invalid_snapshots(self):
        message = {"type": "lobby_status", "team_counts": {0: 3, 1: 2}}
        self.assertEqual(protocol.load_game_response(protocol.dumps(message)), message)
        for players, shared in ((None, {}), ({"p": 42}, {}), ({}, [])):
            with self.assertRaises(ValueError):
                protocol.load_game_response(protocol.dumps(
                    {"type": "match_snapshot", "players": players, "shared": shared}
                ))


class SpawnTests(TestCase):
    def test_spawn_order_prefers_distance_then_center_then_row_and_column(self):
        world = TileGenerator(headless=True)
        world.map_width = world.map_height = 80
        for left, top in ((40, 40), (41, 40), (28, 28), (52, 28), (28, 52), (52, 52)):
            for x in range(left, left + 3):
                for y in range(top, top + 3):
                    world.map_data[x, y] = Tile(0, True)
        world.map_data[53, 53] = Tile(1, False)
        self.assertEqual(
            fixed_spawn_tiles(world, GAME_MODE_DEATHMATCH),
            [(40, 40), (28, 28), (52, 28), (28, 52)],
        )


class WallShadowTests(TestCase):
    def test_merged_shadows_match_individual_tiles(self):
        world = TileGenerator(headless=True)
        world.map_width = world.map_height = 40
        world.map_data = {(x, 12): Tile(1, False) for x in range(4, 30)}
        world.map_data.update({(25, y): Tile(7, False) for y in range(10, 22)})

        def single_tiles(px, py, radius, bounds):
            for x, y in world.map_data:
                if abs(x * 32 + 16 - px) <= radius and abs(y * 32 + 16 - py) <= radius:
                    yield x * 32, y * 32, (x + 1) * 32, (y + 1) * 32

        for shape in (VISION_CIRCLE, VISION_CONE, VISION_RECTANGLE, VISION_LINE):
            for x, y, angle in ((510, 180, 72), (440, 380, 90), (320, 384, 0), (701, 621, 273)):
                with self.subTest(shape=shape, pos=(x, y)):
                    args = (x, y, 600, shape, angle, 125, 420)
                    actual = world.get_visibility_polygon(*args)
                    with patch.object(world, "_shadow_walls", single_tiles):
                        reference = world.get_visibility_polygon(*args)
                    self.assertLess(actual.symmetric_difference(reference).area, 1e-5)

    def test_destroyed_wall_and_map_reset_invalidate_cached_visibility(self):
        world = TileGenerator(headless=True)
        world.map_width = world.map_height = 32
        world.map_data[5, 5] = Tile(7, False)
        before = world.get_visibility_polygon(100, 176, 200)
        self.assertFalse(world.is_point_visible_from(100, 176, 224, 176))
        self.assertTrue(world.destroy_furniture(5, 5))
        self.assertTrue(world.is_point_visible_from(100, 176, 224, 176))
        self.assertGreater(world.get_visibility_polygon(100, 176, 200).area, before.area)
        world.generate_map(96, 72, seed_value=3, game_mode=GAME_MODE_FLAGDOWN)
        self.assertFalse(world._visibility_cache)
        self.assertFalse(world._vision_wall_buckets)
