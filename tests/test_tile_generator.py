import random
import unittest
from types import SimpleNamespace

import pygame

from Config import (
    FLAGDOWN_CAPTURE_RADIUS,
    FLAGDOWN_MAP_HEIGHT_TILES,
    FLAGDOWN_MAP_WIDTH_TILES,
    GAME_MODE_DEATHMATCH,
    GAME_MODE_FLAGDOWN,
)
from TileGenerator import Tile, TileGenerator
from TileRendering import TileRenderingMixin


def _generator_without_rendering():
    generator = TileGenerator.__new__(TileGenerator)
    generator.tile_size = 32
    generator.map_data = {}
    generator.map_width = 0
    generator.map_height = 0
    generator.map_revision = 0
    generator.house_rects = []
    generator._visibility_cache = {}
    generator._vision_wall_rects = None
    generator._vision_wall_buckets = None
    generator._build_world_surface = lambda: setattr(
        generator,
        "world_surface",
        pygame.Surface((1, 1)),
    )
    return generator


def _tile_signature(generator):
    return tuple(
        (position, tile.tile_type, tile.is_walkable)
        for position, tile in sorted(generator.map_data.items())
    )


class TileGeneratorTests(unittest.TestCase):
    def test_map_uses_grass_water_and_unbreakable_tile_images(self):
        dirt_tile = pygame.Surface((64, 64))
        grass_tile = pygame.Surface((64, 64))
        water_tile = pygame.Surface((64, 64))
        unbreakable_tile = pygame.Surface((64, 64))
        wall_tile = pygame.Surface((64, 64))
        renderer = TileRenderingMixin()
        renderer.tile_size = 32
        renderer.tile_images = {}
        renderer.IML = SimpleNamespace(
            GetGrassTile=lambda: grass_tile,
            GetDirtTile=lambda: dirt_tile,
            GetWaterTile=lambda: water_tile,
            GetUnbreakableTile=lambda: unbreakable_tile,
            GetTileTest=lambda: wall_tile,
        )

        renderer._load_placeholder_images()

        self.assertEqual(renderer.tile_images[0].get_size(), (32, 32))
        self.assertEqual(renderer.tile_images[0].get_at((16, 16)), dirt_tile.get_at((32, 32)))
        self.assertEqual(renderer.tile_images[1].get_size(), (32, 32))
        self.assertEqual(renderer.tile_images[1].get_at((16, 16)), unbreakable_tile.get_at((32, 32)))
        self.assertEqual(renderer.tile_images[4].get_size(), (32, 32))
        self.assertEqual(renderer.tile_images[4].get_at((16, 16)), grass_tile.get_at((32, 32)))
        self.assertEqual(renderer.tile_images[6].get_size(), (32, 32))
        self.assertEqual(renderer.tile_images[6].get_at((16, 16)), water_tile.get_at((32, 32)))

        renderer.IML.GetDirtTile = lambda: None
        renderer.IML.GetUnbreakableTile = lambda: None
        renderer.IML.GetWaterTile = lambda: None
        renderer.tile_images.clear()
        renderer._load_placeholder_images()

        self.assertEqual(renderer.tile_images[0].get_size(), (32, 32))
        self.assertEqual(renderer.tile_images[0].get_at((16, 16)), grass_tile.get_at((32, 32)))
        self.assertEqual(renderer.tile_images[1].get_size(), (32, 32))
        self.assertEqual(renderer.tile_images[4].get_size(), (32, 32))
        self.assertEqual(renderer.tile_images[6].get_size(), (32, 32))

    def test_teleport_landing_accepts_fractional_remaining_distance(self):
        generator = _generator_without_rendering()
        generator.map_width = 4
        generator.map_height = 4
        generator.map_data = {
            (x, y): Tile(0, (x, y) != (1, 1))
            for y in range(generator.map_height)
            for x in range(generator.map_width)
        }

        landing = generator.find_teleport_landing(
            64,
            64,
            1,
            0,
            10,
            10,
            max_distance=15.5,
        )

        self.assertEqual(landing, (72.0, 64.0))

    def test_teleport_search_respects_fractional_distance_limit(self):
        terrain = _generator_without_rendering()
        terrain.map_width = terrain.map_height = 10
        terrain.check_collision = lambda rect: rect.centerx < 176

        def landing(limit):
            return terrain.find_teleport_landing(160, 160, 1, 0, 72, 72, max_distance=limit)

        self.assertIsNone(landing(15.9))
        self.assertEqual(landing(16.0), (176, 160))
        self.assertEqual(landing(16.5), (176, 160))

    def test_deathmatch_maps_are_seeded_and_do_not_change_global_random_state(self):
        random.seed(19)
        random_state = random.getstate()
        first_map = _generator_without_rendering()
        first_map.generate_map(128, 128, seed_value=731, game_mode=GAME_MODE_DEATHMATCH)
        self.assertEqual(random.getstate(), random_state)

        same_seed_map = _generator_without_rendering()
        same_seed_map.generate_map(128, 128, seed_value=731, game_mode=GAME_MODE_DEATHMATCH)
        different_seed_map = _generator_without_rendering()
        different_seed_map.generate_map(128, 128, seed_value=732, game_mode=GAME_MODE_DEATHMATCH)

        self.assertEqual(_tile_signature(first_map), _tile_signature(same_seed_map))
        self.assertNotEqual(_tile_signature(first_map), _tile_signature(different_seed_map))
        self.assertGreater(
            sum(tile.tile_type == 6 for tile in first_map.map_data.values()),
            0,
        )

    def test_flagdown_seed_varies_symmetric_cover_and_water_without_flooding_capture(self):
        signatures = set()
        center_x = FLAGDOWN_MAP_WIDTH_TILES // 2
        center_y = FLAGDOWN_MAP_HEIGHT_TILES // 2

        for seed in range(8):
            generator = _generator_without_rendering()
            generator.generate_flagdown_map(
                FLAGDOWN_MAP_WIDTH_TILES,
                FLAGDOWN_MAP_HEIGHT_TILES,
                seed_value=seed,
            )
            signatures.add(_tile_signature(generator))
            water_tiles = [
                (x, y)
                for (x, y), tile in generator.map_data.items()
                if tile.tile_type == 6
            ]
            self.assertTrue(water_tiles)
            for x, y in water_tiles:
                self.assertGreater(
                    ((x - center_x) ** 2 + (y - center_y) ** 2) ** 0.5 * 32,
                    FLAGDOWN_CAPTURE_RADIUS,
                )

            for (x, y), tile in generator.map_data.items():
                if tile.tile_type not in (1, 6):
                    continue
                mirrored_tile = generator.map_data[
                    (FLAGDOWN_MAP_WIDTH_TILES - 1 - x, y)
                ]
                self.assertEqual(mirrored_tile.tile_type, tile.tile_type)

        self.assertGreater(len(signatures), 1)


if __name__ == "__main__":
    unittest.main()
