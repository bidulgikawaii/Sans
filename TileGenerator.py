import pygame
import random
import math
from Config import (
    MAP_HOUSE_COUNT,
    MAP_HOUSE_PADDING,
    MAP_HOUSE_MAX_SIZE,
    MAP_HOUSE_MIN_SIZE,
    MAP_HEIGHT_TILES,
    MAP_WIDTH_TILES,
    MAP_SAFE_ZONE_MAX,
    MAP_SAFE_ZONE_MIN,
    MAP_BUSH_COUNT,
    MAP_BUSH_CLUSTER_COUNT,
    MAP_BUSH_CLUSTER_RADIUS_MIN,
    MAP_BUSH_CLUSTER_RADIUS_MAX,
    MAP_TREASURE_CHANCE,
    MAP_RUNE_COUNT,
    MAP_FURNITURE_CHANCE,
    MAP_WATER_RADIUS,
    FLAGDOWN_CAPTURE_RADIUS,
    FLAGDOWN_MAP_HEIGHT_TILES,
    FLAGDOWN_MAP_WIDTH_TILES,
    GAME_MODE_FLAGDOWN,
    HEAD_HITBOX_WIDTH_RATIO,
    HEAD_HITBOX_HEIGHT_RATIO,
    BODY_HITBOX_INSET_RATIO,
    PLAYER_COLLISION_MARGIN,
)
from shapely.geometry import Polygon
from shapely.ops import unary_union
from ImageLoad import Imageload
from TileRendering import TileRenderingMixin

VISION_CIRCLE = "circle"       # 360도 원형 시야
VISION_CONE = "cone"            # 지정한 각도의 부채꼴 시야
VISION_RECTANGLE = "rectangle"  # 전방 직사각형 시야
VISION_LINE = "line"            # 전방의 얇은 직선 시야
# [커스텀 가능] 타일 한 칸의 픽셀 크기입니다. 맵 해상도와 렌더링 비용에 영향을 줍니다.
DEFAULT_TILE_SIZE = 32

# 지형 생성 결과를 충돌·시야 판정에도 공유해 화면과 게임 규칙이 같은 맵을 참조하게 합니다.
class Tile:
    __slots__ = ("tile_type", "is_walkable")

    def __init__(self, tile_type, is_walkable):
        # [커스텀 가능] 새 타일 종류의 번호와 이동 가능 여부를 설정합니다.
        self.tile_type = tile_type
        self.is_walkable = is_walkable

class TileGenerator(TileRenderingMixin):
    def __init__(self, tile_size=DEFAULT_TILE_SIZE, *, headless=False, image_loader=None):
        self.headless = headless
        self.IML = None if headless else (image_loader if image_loader is not None else Imageload())
        self.tile_size = tile_size
        # [커스텀 가능] 타일 번호별 Surface를 등록하는 딕셔너리입니다.
        self.tile_images = {}
        # [커스텀 가능] (타일 x, 타일 y): Tile 객체 형태의 맵 데이터입니다.
        self.map_data = {}
        self.map_width = 0
        self.map_height = 0
        self.map_revision = 0
        self.house_rects = []
        self._rng = random.Random()
        self.world_surface = None
        self._scaled_world_surface = None
        self._scaled_world_zoom = None
        self._floor_variant_by_position = {}
        # 플레이어와 목표 지점의 타일 단위 시야 판정 캐시입니다.
        self._visibility_cache = {}
        self._vision_wall_buckets = {}
        
        # 이미지 풀링 생성
        if not headless:
            self._load_placeholder_images()
        
        # ⚠️ [멀티플레이 최적화 수정] 
        # 서버에서 시드(Seed)를 받아오기 전에 생성자가 먼저 작동하므로,
        # 인스턴스 초기화 단계에서의 임의 맵 생성(generate_map) 구문은 제거했습니다.

    def generate_map(self, width_tiles, height_tiles, seed_value=None, game_mode=None):
        """시드로 맵을 재현하고 게임 전체 난수 상태는 변경하지 않습니다."""
        if game_mode == GAME_MODE_FLAGDOWN:
            self.generate_flagdown_map(
                width_tiles,
                height_tiles,
                seed_value=seed_value,
            )
            return

        self._rng = random.Random(seed_value)

        self.game_mode = game_mode
        self.map_data.clear() # 기존 데이터 초기화
        self._floor_variant_by_position = {}
        self.map_width = width_tiles
        self.map_height = height_tiles
        self.map_revision += 1

        # 바닥과 외곽 벽을 한 번에 만들어 경계 타일 객체를 덮어쓰지 않습니다.
        for y in range(height_tiles):
            for x in range(width_tiles):
                is_border = x == 0 or x == width_tiles - 1 or y == 0 or y == height_tiles - 1
                self.map_data[(x, y)] = Tile(
                    tile_type=1 if is_border else 0,
                    is_walkable=not is_border,
                )

        # 3. 맵 중간중간 무작위 위치에 '집' 형태 구조물 빌드
        # ★ [개선] 집의 윤곽선만 벽으로 생성 (내부는 비워 플레이어가 드나들 수 있음)
        # ★ [추가] 문과 보물상자 추가
        map_area_ratio = width_tiles * height_tiles / (MAP_WIDTH_TILES * MAP_HEIGHT_TILES)
        num_houses = max(1, round(MAP_HOUSE_COUNT * map_area_ratio))
        self.house_rects = []
        safe_zone = pygame.Rect(
            MAP_SAFE_ZONE_MIN,
            MAP_SAFE_ZONE_MIN,
            MAP_SAFE_ZONE_MAX - MAP_SAFE_ZONE_MIN,
            MAP_SAFE_ZONE_MAX - MAP_SAFE_ZONE_MIN,
        )
        attempts = 0
        while len(self.house_rects) < num_houses and attempts < num_houses * 10:
            attempts += 1
            # 맵 중앙 안쪽 안전한 좌표를 선택합니다.
            house_w = self._rng.randint(MAP_HOUSE_MIN_SIZE, MAP_HOUSE_MAX_SIZE)
            house_h = self._rng.randint(MAP_HOUSE_MIN_SIZE, MAP_HOUSE_MAX_SIZE)
            house_x = self._rng.randint(12, max(12, width_tiles - house_w - 12))
            house_y = self._rng.randint(12, max(12, height_tiles - house_h - 12))

            candidate = pygame.Rect(
                house_x - MAP_HOUSE_PADDING,
                house_y - MAP_HOUSE_PADDING,
                house_w + MAP_HOUSE_PADDING * 2,
                house_h + MAP_HOUSE_PADDING * 2,
            )
            if candidate.colliderect(safe_zone) or any(
                candidate.colliderect(existing) for existing in self.house_rects
            ):
                continue

            self.house_rects.append(candidate)
            
            # 집의 윤곽선만 벽으로 생성 (테두리만 1, 내부는 바닥 0)
            for hy in range(house_y, house_y + house_h):
                for hx in range(house_x, house_x + house_w):
                    # 집의 테두리(위, 아래, 좌, 우)만 벽으로 설정
                    is_border = (hy == house_y or hy == house_y + house_h - 1 or 
                                 hx == house_x or hx == house_x + house_w - 1)
                    
                    if is_border:
                        self.map_data[(hx, hy)] = Tile(tile_type=1, is_walkable=False)
                    else:
                        # 내부는 바닥으로 유지 (집 내부는 이동 가능)
                        self.map_data[(hx, hy)] = Tile(tile_type=0, is_walkable=True)
            
            # ★ [추가] 집에 문 배치 (테두리 중 랜덤한 위치, 4개 방향 중 선택)
            door_x = self._rng.randint(house_x + 1, house_x + house_w - 4)
            door_y = self._rng.randint(house_y + 1, house_y + house_h - 4)
            door_sides = [
                # 각 방향으로 세 칸을 열어 넓은 출입구를 만듭니다.
                ((door_x, house_y), (door_x + 1, house_y), (door_x + 2, house_y)),  # 위쪽
                ((door_x, house_y + house_h - 1), (door_x + 1, house_y + house_h - 1), (door_x + 2, house_y + house_h - 1)),  # 아래쪽
                ((house_x, door_y), (house_x, door_y + 1), (house_x, door_y + 2)),  # 좌측
                ((house_x + house_w - 1, door_y), (house_x + house_w - 1, door_y + 1), (house_x + house_w - 1, door_y + 2)),  # 우측
            ]
            door_positions = self._rng.choice(door_sides)
            for door_pos in door_positions:
                self.map_data[door_pos] = Tile(tile_type=2, is_walkable=True)  # 문은 통과 가능
            
            # 집마다 설정된 확률로 보물상자를 하나 배치합니다.
            # 확률은 Config.py의 MAP_TREASURE_CHANCE에서 조정합니다.
            if self._rng.random() < MAP_TREASURE_CHANCE and house_w > 2 and house_h > 2:
                treasure_x = self._rng.randint(house_x + 1, house_x + house_w - 2)
                treasure_y = self._rng.randint(house_y + 1, house_y + house_h - 2)
                self.map_data[(treasure_x, treasure_y)] = Tile(tile_type=3, is_walkable=True)  # 보물상자

        self._place_bushes()
        self._place_runes()
        self._place_furniture()
        self._place_central_water()
        self._place_water_ponds()

        self._reset_visibility()
        if not getattr(self, "headless", False):
            self._build_world_surface()

    def generate_flagdown_map(self, width_tiles, height_tiles, seed_value=None):
        """중앙 점령 구역과 좌우 대칭 엄폐물이 있는 플래그다운 전용 맵을 만듭니다."""
        self._rng = random.Random(seed_value)
        self.game_mode = GAME_MODE_FLAGDOWN
        self.map_data.clear()
        self._floor_variant_by_position = {}
        self.map_width = width_tiles
        self.map_height = height_tiles
        self.map_revision += 1
        self.house_rects = []
        center_x = width_tiles // 2
        center_y = height_tiles // 2

        for y in range(height_tiles):
            for x in range(width_tiles):
                is_border = x == 0 or x == width_tiles - 1 or y == 0 or y == height_tiles - 1
                self.map_data[(x, y)] = Tile(
                    tile_type=1 if is_border else 0,
                    is_walkable=not is_border,
                )

        clear_radius = math.ceil(FLAGDOWN_CAPTURE_RADIUS / self.tile_size) + 2
        barrier_layouts = (
            (
                (center_x - 15, center_y - 4, 3, 10),
                (center_x + 12, center_y - 4, 3, 10),
                (center_x - 28, center_y - 16, 8, 3),
                (center_x + 20, center_y - 16, 8, 3),
                (center_x - 28, center_y + 13, 8, 3),
                (center_x + 20, center_y + 13, 8, 3),
            ),
            (
                (center_x - 18, center_y - 7, 4, 14),
                (center_x + 14, center_y - 7, 4, 14),
                (center_x - 31, center_y - 19, 10, 3),
                (center_x + 21, center_y - 19, 10, 3),
                (center_x - 31, center_y + 16, 10, 3),
                (center_x + 21, center_y + 16, 10, 3),
            ),
            (
                (center_x - 13, center_y - 10, 3, 12),
                (center_x + 10, center_y - 10, 3, 12),
                (center_x - 34, center_y - 13, 12, 3),
                (center_x + 22, center_y - 13, 12, 3),
                (center_x - 34, center_y + 10, 12, 3),
                (center_x + 22, center_y + 10, 12, 3),
            ),
            (
                (center_x - 24, center_y - 15, 3, 12),
                (center_x + 21, center_y - 15, 3, 12),
                (center_x - 38, center_y - 24, 13, 3),
                (center_x + 25, center_y - 24, 13, 3),
                (center_x - 38, center_y + 21, 13, 3),
                (center_x + 25, center_y + 21, 13, 3),
            ),
            (
                (center_x - 32, center_y - 12, 10, 3),
                (center_x + 22, center_y - 12, 10, 3),
                (center_x - 25, center_y - 26, 3, 12),
                (center_x + 22, center_y - 26, 3, 12),
                (center_x - 32, center_y + 10, 10, 3),
                (center_x + 22, center_y + 10, 10, 3),
            ),
            (
                (center_x - 20, center_y - 24, 3, 12),
                (center_x + 17, center_y - 24, 3, 12),
                (center_x - 38, center_y - 17, 12, 3),
                (center_x + 26, center_y - 17, 12, 3),
                (center_x - 38, center_y + 14, 12, 3),
                (center_x + 26, center_y + 14, 12, 3),
            ),
        )
        layout_index = (
            0 if seed_value is None else seed_value % len(barrier_layouts)
        )
        barriers = barrier_layouts[layout_index]
        for block_x, block_y, block_width, block_height in barriers:
            if math.hypot(
                block_x + block_width / 2 - center_x,
                block_y + block_height / 2 - center_y,
            ) <= clear_radius:
                continue
            for y in range(block_y, block_y + block_height):
                for x in range(block_x, block_x + block_width):
                    if 0 < x < width_tiles - 1 and 0 < y < height_tiles - 1:
                        self.map_data[(x, y)] = Tile(
                            tile_type=1,
                            is_walkable=False,
                        )

        water_layouts = (
            ((center_x - 32, center_y - 21, 3), (center_x + 31, center_y - 21, 3)),
            ((center_x - 35, center_y + 19, 4), (center_x + 34, center_y + 19, 4)),
            ((center_x - 27, center_y + 22, 3), (center_x + 26, center_y + 22, 3)),
            ((center_x - 34, center_y - 13, 3), (center_x + 33, center_y - 13, 3)),
            ((center_x - 25, center_y - 25, 4), (center_x + 24, center_y - 25, 4)),
            ((center_x - 36, center_y + 8, 3), (center_x + 35, center_y + 8, 3)),
        )
        selected_water_layout = (
            water_layouts[0]
            if seed_value is None
            else water_layouts[seed_value % len(water_layouts)]
        )
        for pool_x, pool_y, radius in selected_water_layout:
            for tile_y in range(pool_y - radius, pool_y + radius + 1):
                for tile_x in range(pool_x - radius, pool_x + radius + 1):
                    if (
                        (tile_x - pool_x) ** 2 + (tile_y - pool_y) ** 2
                        > radius ** 2
                        or math.hypot(
                            tile_x - center_x,
                            tile_y - center_y,
                        ) <= clear_radius
                        or not 0 < tile_x < width_tiles - 1
                        or not 0 < tile_y < height_tiles - 1
                    ):
                        continue
                    tile = self.map_data[(tile_x, tile_y)]
                    if tile.tile_type == 0:
                        self.map_data[(tile_x, tile_y)] = Tile(
                            tile_type=6,
                            is_walkable=True,
                        )

        if (
            width_tiles > FLAGDOWN_MAP_WIDTH_TILES
            or height_tiles > FLAGDOWN_MAP_HEIGHT_TILES
        ):
            self._place_large_flagdown_cover(center_x, center_y)

        self._reset_visibility()
        if getattr(self, "headless", False):
            return
        self._build_world_surface()
        pygame.draw.circle(
            self.world_surface,
            (235, 250, 255),
            (center_x * self.tile_size, center_y * self.tile_size),
            12,
        )
        flag_x = center_x * self.tile_size
        flag_top = center_y * self.tile_size - 48
        flag_bottom = center_y * self.tile_size + 30
        pygame.draw.line(
            self.world_surface,
            (35, 45, 58),
            (flag_x + 2, flag_top - 2),
            (flag_x + 2, flag_bottom + 2),
            7,
        )
        pygame.draw.line(
            self.world_surface,
            (225, 235, 245),
            (flag_x, flag_top),
            (flag_x, flag_bottom),
            4,
        )
        pygame.draw.circle(
            self.world_surface,
            (255, 215, 105),
            (flag_x, flag_top),
            6,
        )
        pygame.draw.polygon(
            self.world_surface,
            (35, 105, 175),
            (
                (flag_x + 3, flag_top + 5),
                (flag_x + 44, flag_top + 12),
                (flag_x + 3, flag_top + 25),
            ),
        )
        pygame.draw.polygon(
            self.world_surface,
            (210, 65, 75),
            (
                (flag_x + 3, flag_top + 25),
                (flag_x + 44, flag_top + 34),
                (flag_x + 3, flag_top + 43),
            ),
        )
        self._scaled_world_surface = None
        self._scaled_world_zoom = None

    def _place_large_flagdown_cover(self, center_x, center_y):
        def place(tile_type, x, y):
            if 0 < x < self.map_width - 1 and 0 < y < self.map_height - 1:
                self.map_data[(x, y)] = Tile(
                    tile_type=tile_type,
                    is_walkable=tile_type != 1,
                )

        def rectangle(tile_type, x, y, width, height):
            for tile_y in range(y, y + height):
                for tile_x in range(x, x + width):
                    place(tile_type, tile_x, tile_y)

        def pond(x, y, width=9, height=6):
            rectangle(6, x, y, width, height)

        # Build one upper/right approach and mirror it across both map axes.
        # This keeps the red/blue routes and cover symmetric for either team.
        features = (
            ("pond", center_x + 46, center_y - 35, 9, 6),
            ("bush", center_x + 39, center_y - 35, 3, 14),
            ("wall", center_x + 32, center_y + 25, 4, 12),
            ("bush", center_x + 50, center_y + 20, 12, 3),
        )
        for kind, x, y, width, height in features:
            for reflect_x, reflect_y in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                mirrored_x = center_x + reflect_x * (x - center_x)
                mirrored_y = center_y + reflect_y * (y - center_y)
                left = mirrored_x if reflect_x > 0 else mirrored_x - width + 1
                top = mirrored_y if reflect_y > 0 else mirrored_y - height + 1
                if kind == "pond":
                    pond(left, top, width, height)
                else:
                    rectangle({"wall": 1, "bush": 4}[kind], left, top, width, height)

        # Rectangular cover and brush are arranged at the four sides of the
        # enlarged central capture zone, with open lanes through the middle.
        rectangle(1, center_x - 18, center_y - 17, 3, 8)
        rectangle(1, center_x + 16, center_y - 17, 3, 8)
        rectangle(1, center_x - 18, center_y + 10, 3, 8)
        rectangle(1, center_x + 16, center_y + 10, 3, 8)
        rectangle(4, center_x - 13, center_y - 18, 8, 3)
        rectangle(4, center_x + 6, center_y - 18, 8, 3)
        rectangle(4, center_x - 13, center_y + 15, 8, 3)
        rectangle(4, center_x + 6, center_y + 15, 8, 3)

    def _place_bushes(self):
        """집과 외곽 벽을 피해 여러 클러스터로 은신용 덤불을 배치합니다."""
        house_tiles = {
            (x, y)
            for house in self.house_rects
            for y in range(house.top, house.bottom)
            for x in range(house.left, house.right)
        }
        available = {
            (x, y)
            for y in range(1, self.map_height - 1)
            for x in range(1, self.map_width - 1)
            if self.map_data[(x, y)].tile_type == 0 and (x, y) not in house_tiles
        }
        centers = list(available)
        # 지역 탐색 후 원래의 순서대로 섞어 같은 시드의 배치를 유지합니다.
        order = {position: index for index, position in enumerate(centers)}
        self._rng.shuffle(centers)
        placed = 0

        for center_x, center_y in centers[:MAP_BUSH_CLUSTER_COUNT]:
            if placed >= MAP_BUSH_COUNT or (center_x, center_y) not in available:
                continue
            radius = self._rng.randint(MAP_BUSH_CLUSTER_RADIUS_MIN, MAP_BUSH_CLUSTER_RADIUS_MAX)
            cluster = [
                (x, y)
                for y in range(center_y - radius, center_y + radius + 1)
                for x in range(center_x - radius, center_x + radius + 1)
                if (x, y) in available and (x - center_x) ** 2 + (y - center_y) ** 2 <= radius ** 2
            ]
            cluster.sort(key=order.__getitem__)
            self._rng.shuffle(cluster)
            for tile_x, tile_y in cluster:
                if placed >= MAP_BUSH_COUNT:
                    break
                self.map_data[(tile_x, tile_y)] = Tile(tile_type=4, is_walkable=True)
                available.remove((tile_x, tile_y))
                placed += 1

    def _place_runes(self):
        """맵마다 같은 씨앗으로 탐험 지점을 만드는 발광 룬을 배치합니다."""
        available = [
            position
            for position, tile in self.map_data.items()
            if tile.tile_type == 0
        ]
        self._rng.shuffle(available)
        for tile_x, tile_y in available[:MAP_RUNE_COUNT]:
            self.map_data[(tile_x, tile_y)] = Tile(tile_type=5, is_walkable=True)

    def _place_furniture(self):
        """집 내부에 시야와 이동을 막는 파괴 가능한 가구를 배치합니다."""
        for house in self.house_rects:
            house_left = house.left + MAP_HOUSE_PADDING + 1
            house_top = house.top + MAP_HOUSE_PADDING + 1
            house_right = house.right - MAP_HOUSE_PADDING - 2
            house_bottom = house.bottom - MAP_HOUSE_PADDING - 2
            if house_right - house_left < 4 or house_bottom - house_top < 3:
                continue
            if self._rng.random() > MAP_FURNITURE_CHANCE:
                continue

            bed_x = self._rng.randint(house_left, house_right - 1)
            bed_y = self._rng.randint(house_top, house_bottom)
            for tile_x in (bed_x, bed_x + 1):
                self.map_data[(tile_x, bed_y)] = Tile(tile_type=7, is_walkable=False)

            chair_x = self._rng.randint(house_left, house_right)
            chair_y = self._rng.randint(house_top, house_bottom)
            if self.map_data[(chair_x, chair_y)].tile_type == 0:
                self.map_data[(chair_x, chair_y)] = Tile(tile_type=8, is_walkable=False)

    def _place_central_water(self):
        center_x = self.map_width // 2
        center_y = self.map_height // 2
        for tile_y in range(center_y - MAP_WATER_RADIUS, center_y + MAP_WATER_RADIUS + 1):
            for tile_x in range(center_x - MAP_WATER_RADIUS, center_x + MAP_WATER_RADIUS + 1):
                if (tile_x - center_x) ** 2 + (tile_y - center_y) ** 2 <= MAP_WATER_RADIUS ** 2:
                    tile = self.map_data.get((tile_x, tile_y))
                    if tile and tile.tile_type in (0, 5):
                        self.map_data[(tile_x, tile_y)] = Tile(tile_type=6, is_walkable=True)

    def _place_water_ponds(self):
        """시드에 따라 중앙 안전 구역과 구조물을 피해 작은 연못을 배치합니다."""
        center_x = self.map_width // 2
        center_y = self.map_height // 2
        spawn_clearance = pygame.Rect(center_x - 18, center_y - 18, 37, 37)
        pond_count = self._rng.randint(2, 4)
        placed = 0

        for _ in range(pond_count * 30):
            if placed >= pond_count:
                break
            radius = self._rng.randint(2, 4)
            pond_x = self._rng.randint(radius + 2, self.map_width - radius - 3)
            pond_y = self._rng.randint(radius + 2, self.map_height - radius - 3)
            pond_bounds = pygame.Rect(
                pond_x - radius,
                pond_y - radius,
                radius * 2 + 1,
                radius * 2 + 1,
            )
            if spawn_clearance.colliderect(pond_bounds) or any(
                pond_bounds.colliderect(house) for house in self.house_rects
            ):
                continue

            for tile_y in range(pond_y - radius, pond_y + radius + 1):
                for tile_x in range(pond_x - radius, pond_x + radius + 1):
                    if (tile_x - pond_x) ** 2 + (tile_y - pond_y) ** 2 > radius ** 2:
                        continue
                    tile = self.map_data[(tile_x, tile_y)]
                    if tile.tile_type in (0, 5):
                        self.map_data[(tile_x, tile_y)] = Tile(
                            tile_type=6,
                            is_walkable=True,
                        )
            placed += 1

    def is_in_bush(self, world_x, world_y):
        """월드 좌표가 덤불 안에 있는지 확인합니다."""
        tile_x = int(world_x // self.tile_size)
        tile_y = int(world_y // self.tile_size)
        tile = self.map_data.get((tile_x, tile_y))
        return bool(tile and tile.tile_type == 4)

    def is_in_water(self, world_x, world_y):
        tile_x = int(world_x // self.tile_size)
        tile_y = int(world_y // self.tile_size)
        tile = self.map_data.get((tile_x, tile_y))
        return bool(tile and tile.tile_type == 6)

    def get_tile_at(self, tile_x, tile_y):
        return self.map_data.get((tile_x, tile_y))

    def find_safe_spawn(self, min_x=1, max_x=None, min_y=1, max_y=None, rng=None):
        """플레이어 크기(2x2 타일)가 완전히 바닥인 스폰 위치를 찾습니다."""
        max_x = max_x or self.map_width - 2
        max_y = max_y or self.map_height - 2
        rng = rng or random

        def is_safe(x, y):
            return all(
                self.map_data.get((x + offset_x, y + offset_y))
                and self.map_data[(x + offset_x, y + offset_y)].tile_type == 0
                for offset_y in (0, 1)
                for offset_x in (0, 1)
            )

        for _ in range(200):
            spawn = (rng.randint(min_x, max_x), rng.randint(min_y, max_y))
            if is_safe(*spawn):
                return spawn

        for y in range(min_y, max_y + 1):
            for x in range(min_x, max_x + 1):
                if is_safe(x, y):
                    return x, y
        return None

    def _is_wall_between(self, start_x, start_y, end_x, end_y):
        """두 점을 잇는 타일 경로에서 벽을 빠르게 찾습니다."""
        start_tile_x = int(start_x // self.tile_size)
        start_tile_y = int(start_y // self.tile_size)
        end_tile_x = int(end_x // self.tile_size)
        end_tile_y = int(end_y // self.tile_size)

        delta_x = abs(end_tile_x - start_tile_x)
        delta_y = abs(end_tile_y - start_tile_y)
        step_x = 1 if start_tile_x < end_tile_x else -1
        step_y = 1 if start_tile_y < end_tile_y else -1
        error = delta_x - delta_y
        tile_x, tile_y = start_tile_x, start_tile_y

        while (tile_x, tile_y) != (end_tile_x, end_tile_y):
            if (tile_x, tile_y) != (start_tile_x, start_tile_y):
                tile = self.map_data.get((tile_x, tile_y))
                if tile and tile.tile_type in (1, 7, 8):
                    return True

            double_error = error * 2
            if double_error > -delta_y:
                error -= delta_y
                tile_x += step_x
            if double_error < delta_x:
                error += delta_x
                tile_y += step_y

        target_tile = self.map_data.get((end_tile_x, end_tile_y))
        return bool(target_tile and target_tile.tile_type in (1, 7, 8))

    def is_point_visible_from(
        self,
        player_x,
        player_y,
        point_x,
        point_y,
        max_radius=250,
        vision_shape=VISION_CIRCLE,
        direction_angle=0,
        fov_angle=90,
        vision_width=None,
    ):
        """거리, 시야 모양, 벽 가림을 순서대로 판정합니다."""
        # 같은 타일 사이의 판정은 방향을 10도 단위로 묶어 재사용합니다.
        cache_key = (
            int(player_x // self.tile_size),
            int(player_y // self.tile_size),
            int(point_x // self.tile_size),
            int(point_y // self.tile_size),
            max_radius,
            vision_shape,
            int(direction_angle // 10) if vision_shape != VISION_CIRCLE else 0,
            fov_angle,
            vision_width,
        )
        cached = self._visibility_cache.get(cache_key)
        if cached is not None:
            return cached
        if len(self._visibility_cache) >= 20000:
            self._visibility_cache.clear()

        if not self._is_point_in_vision_shape(
            player_x,
            player_y,
            point_x,
            point_y,
            max_radius,
            vision_shape,
            direction_angle,
            fov_angle,
            vision_width,
        ):
            self._visibility_cache[cache_key] = False
            return False

        # 모양 안에 있어도 벽이 사이에 있으면 보이지 않습니다.
        is_visible = not self._is_wall_between(player_x, player_y, point_x, point_y)
        self._visibility_cache[cache_key] = is_visible
        return is_visible

    def _is_point_in_vision_shape(
        self,
        player_x,
        player_y,
        point_x,
        point_y,
        max_radius,
        vision_shape,
        direction_angle,
        fov_angle,
        vision_width,
    ):
        """벽 계산을 하기 전에 점이 시야 모양 안에 있는지 확인합니다."""
        delta_x = point_x - player_x
        delta_y = point_y - player_y
        if delta_x * delta_x + delta_y * delta_y > max_radius * max_radius:
            return False
        if vision_shape == VISION_CIRCLE:
            return True

        direction = math.radians(direction_angle)
        forward = delta_x * math.cos(direction) + delta_y * math.sin(direction)
        side = -delta_x * math.sin(direction) + delta_y * math.cos(direction)
        width = vision_width or max_radius * 0.5
        if vision_shape == VISION_LINE:
            width = min(width, 48)
        if vision_shape == VISION_CONE:
            return forward >= 0 and abs(math.degrees(math.atan2(side, forward))) <= fov_angle / 2
        if vision_shape in (VISION_RECTANGLE, VISION_LINE):
            return 0 <= forward <= max_radius and abs(side) <= width / 2
        return True

    def is_tile_visible_from(self, player_x, player_y, tile_world_x, tile_world_y, max_radius=250, **vision_options):
        """타일의 중심에서 플레이어까지 직선으로 보이는지 확인. 벽이 있으면 가려짐."""
        center_x = tile_world_x + (self.tile_size // 2)
        center_y = tile_world_y + (self.tile_size // 2)
        return self.is_point_visible_from(
            player_x,
            player_y,
            center_x,
            center_y,
            max_radius,
            **vision_options,
        )

    def _reset_visibility(self):
        self._visibility_cache.clear()
        self._vision_wall_buckets = {}

    def _wall_runs(self, bucket_x, bucket_y):
        """8×8 구역 안에서 빈틈 없이 이어진 가로·세로 벽만 묶습니다."""
        key = (bucket_x, bucket_y)
        cached = self._vision_wall_buckets.get(key)
        if cached is not None:
            return cached
        walls = {
            (x, y)
            for y in range(bucket_y * 8, bucket_y * 8 + 8)
            for x in range(bucket_x * 8, bucket_x * 8 + 8)
            if (tile := self.map_data.get((x, y))) and tile.tile_type in (1, 7, 8)
        }
        runs = []
        for x, y in sorted(walls):
            if (x, y) not in walls:
                continue
            walls.remove((x, y))
            end_x, end_y = x + 1, y + 1
            while (end_x, y) in walls:
                walls.remove((end_x, y))
                end_x += 1
            if end_x == x + 1:
                while (x, end_y) in walls:
                    walls.remove((x, end_y))
                    end_y += 1
            runs.append((x, y, end_x, end_y))
        self._vision_wall_buckets[key] = runs
        return runs

    def _shadow_walls(self, px, py, search_radius, bounds):
        size = self.tile_size
        # 기존 타일 중심 거리 조건과 시야 도형의 외접 사각형을 함께 적용합니다.
        left, top, right, bottom = bounds
        x0 = max(0, math.floor(left / size), math.ceil((px - search_radius) / size - 0.5))
        y0 = max(0, math.floor(top / size), math.ceil((py - search_radius) / size - 0.5))
        x1 = min(self.map_width, math.ceil(right / size), math.floor((px + search_radius) / size + 0.5))
        y1 = min(self.map_height, math.ceil(bottom / size), math.floor((py + search_radius) / size + 0.5))
        for by in range(y0 // 8, (y1 + 7) // 8):
            for bx in range(x0 // 8, (x1 + 7) // 8):
                for x, y, end_x, end_y in self._wall_runs(bx, by):
                    if x >= x1 or y >= y1 or end_x <= x0 or end_y <= y0:
                        continue
                    left, top = max(x, x0) * size, max(y, y0) * size
                    right, bottom = min(end_x, x1) * size, min(end_y, y1) * size
                    width, height = right - left, bottom - top
                    # 가까이 붙어 벽 양 끝이 넓게 벌어지면 기존 타일별 투영을 유지합니다.
                    if (
                        left <= px <= right and top - width <= py <= bottom + width
                        or top <= py <= bottom and left - height <= px <= right + height
                    ):
                        for tx in range(left, right, size):
                            for ty in range(top, bottom, size):
                                yield tx, ty, tx + size, ty + size
                    else:
                        yield left, top, right, bottom

    def get_visibility_polygon(
        self,
        player_x,
        player_y,
        max_radius=250,
        vision_shape=VISION_CIRCLE,
        direction_angle=0,
        fov_angle=90,
        vision_width=None,
        ray_samples=None,
    ):
        """시야 모양을 만들고 벽 그림자를 제거합니다. (최적화: 저격총 직선은 ray 8개, 기타는 12개)"""
        # 기본값 설정: 저격총(직선)은 8개, 나머지는 12개로 크게 줄임
        if ray_samples is None:
            ray_samples = 8 if vision_shape == VISION_LINE else 12
        
        # 1. 원형, 원뿔, 사각형, 직선 중 하나의 기본 모양을 만듭니다.
        direction = math.radians(direction_angle)
        width = vision_width or max_radius / 2
        if vision_shape == VISION_LINE:
            width = min(width, 48)

        if vision_shape == VISION_CIRCLE:
            count = max(8, ray_samples * 2)
            points = [
                (player_x + max_radius * math.cos(2 * math.pi * i / count),
                 player_y + max_radius * math.sin(2 * math.pi * i / count))
                for i in range(count)
            ]
        elif vision_shape == VISION_CONE:
            half_angle = math.radians(fov_angle) / 2
            points = [(player_x, player_y)]
            for i in range(ray_samples + 1):
                angle = direction - half_angle + 2 * half_angle * i / ray_samples
                points.append((player_x + max_radius * math.cos(angle),
                               player_y + max_radius * math.sin(angle)))
        else:
            forward = pygame.Vector2(math.cos(direction), math.sin(direction)) * max_radius
            side = pygame.Vector2(-math.sin(direction), math.cos(direction)) * width / 2
            center = pygame.Vector2(player_x, player_y)
            points = [center, center + side, center + forward + side,
                      center + forward - side, center - side]

        visible_shape = Polygon(points)

        search_radius = (
            max(max_radius * 0.3, width)
            if vision_shape == VISION_LINE else max_radius + self.tile_size
        )
        shadows = []
        for left, top, right, bottom in self._shadow_walls(
            player_x, player_y, search_radius, visible_shape.bounds
        ):
            corners = [(left, top), (right, top), (right, bottom), (left, bottom)]
            far_corners = []
            for corner_x, corner_y in corners:
                ray = pygame.Vector2(corner_x - player_x, corner_y - player_y)
                if ray.length_squared() == 0:
                    continue
                far = pygame.Vector2(corner_x, corner_y) + ray.normalize() * (max_radius * 4)
                far_corners.append((far.x, far.y))
            if len(far_corners) == 4:
                shadows.append(Polygon([*corners, *far_corners]).convex_hull)

        # 그림자를 한 번에 합치고 시야에서 뺍니다.
        if shadows:
            visible_shape = visible_shape.difference(unary_union(shadows))
        return visible_shape
    
    def get_wall_rects(self, surface, camera_x, camera_y):
        """현재 화면 범위 안에 있는 집 벽 타일들의 '절대 좌표 Rect'를 추출 (시야 차단 연산 연동용)"""
        screen_width, screen_height = surface.get_size()
        wall_rects = []

        start_x = max(0, int(camera_x // self.tile_size))
        end_x = int((camera_x + screen_width) // self.tile_size) + 1
        
        start_y = max(0, int(camera_y // self.tile_size))
        end_y = int((camera_y + screen_height) // self.tile_size) + 1

        for y in range(start_y, end_y):
            for x in range(start_x, end_x):
                tile = self.map_data.get((x, y))
                if tile and tile.tile_type in (1, 7, 8):
                    world_x = x * self.tile_size
                    world_y = y * self.tile_size
                    rect = pygame.Rect(world_x, world_y, self.tile_size, self.tile_size)
                    wall_rects.append(rect)

        return wall_rects

    def is_walkable(self, world_x, world_y):
        """월드 좌표가 이동 가능한 지형인지 확인"""
        tile_x = int(world_x // self.tile_size)
        tile_y = int(world_y // self.tile_size)
        tile = self.map_data.get((tile_x, tile_y))
        
        if tile is None:
            return False  # 맵 범위 밖
        
        return tile.is_walkable
    
    def check_collision(self, rect):
        """Rect와 벽이 충돌하는지 확인 (rect의 중심을 기준)"""
        # Rect의 4개 모서리와 중심을 체크
        points_to_check = [
            (rect.left, rect.top),      # 좌상단
            (rect.right - 1, rect.top),     # 우상단
            (rect.left, rect.bottom - 1),   # 좌하단
            (rect.right - 1, rect.bottom - 1),  # 우하단
            (rect.centerx, rect.centery) # 중심
        ]
        
        for x, y in points_to_check:
            if not self.is_walkable(x, y):
                return True  # 충돌 감지
        return False  # 충돌 없음

    def find_teleport_landing(
        self,
        target_x,
        target_y,
        direction_x,
        direction_y,
        width,
        height,
        max_distance=None,
    ):
        """조준점을 우선 사용하고, 벽에 겹치면 조준 방향 너머의 안전 지점을 찾습니다."""
        if not (
            math.isfinite(target_x)
            and math.isfinite(target_y)
            and 0 <= target_x < self.map_width * self.tile_size
            and 0 <= target_y < self.map_height * self.tile_size
        ):
            return None

        def is_clear(center_x, center_y):
            player_x = center_x - width / 2
            player_y = center_y - height / 2
            head_width = round(width * HEAD_HITBOX_WIDTH_RATIO)
            head_height = round(height * HEAD_HITBOX_HEIGHT_RATIO)
            head = pygame.Rect(
                player_x + (width - head_width) // 2,
                player_y,
                head_width,
                head_height,
            )
            inset = round(width * BODY_HITBOX_INSET_RATIO)
            body = pygame.Rect(
                player_x + inset,
                player_y + head_height,
                width - inset * 2,
                height - head_height,
            )
            margin = PLAYER_COLLISION_MARGIN
            head = head.inflate(-margin * 2, -margin * 2)
            body = body.inflate(-margin * 2, -margin * 2)
            return not (
                self.check_collision(head) or self.check_collision(body)
            )

        if is_clear(target_x, target_y):
            return target_x, target_y

        direction_length = math.hypot(direction_x, direction_y)
        if direction_length <= 0.001:
            return None
        direction_x /= direction_length
        direction_y /= direction_length
        step = max(4, self.tile_size // 4)
        search_distance = (
            self.tile_size * 8
            if max_distance is None
            else math.floor(max(0, max_distance))
        )
        for distance in range(step, search_distance + 1, step):
            landing_x = target_x + direction_x * distance
            landing_y = target_y + direction_y * distance
            if not (
                0 <= landing_x < self.map_width * self.tile_size
                and 0 <= landing_y < self.map_height * self.tile_size
            ):
                break
            if is_clear(landing_x, landing_y):
                return landing_x, landing_y
        return None

    def check_wall_collision(self, rect):
        """Rect가 벽 타일에 닿았는지 확인합니다. 문과 바닥은 통과합니다."""
        points_to_check = [
            (rect.left, rect.top),
            (rect.right, rect.top),
            (rect.left, rect.bottom),
            (rect.right, rect.bottom),
            rect.center,
        ]

        for x, y in points_to_check:
            tile_x = int(x // self.tile_size)
            tile_y = int(y // self.tile_size)
            tile = self.map_data.get((tile_x, tile_y))
            if tile is None or tile.tile_type == 1:
                return True
        return False

    def segment_wall_collision(self, start_x, start_y, end_x, end_y, radius=2):
        """빠른 총알이 벽을 통과하지 않도록 이동 구간을 작은 점으로 검사합니다."""
        distance = math.hypot(end_x - start_x, end_y - start_y)
        steps = max(1, math.ceil(distance / max(1, self.tile_size / 4)))
        point_rect = pygame.Rect(0, 0, radius * 2, radius * 2)
        for step in range(steps + 1):
            progress = step / steps
            point_rect.center = (
                round(start_x + (end_x - start_x) * progress),
                round(start_y + (end_y - start_y) * progress),
            )
            if self.check_wall_collision(point_rect):
                return True
        return False

    def destructible_collision(self, rect):
        """총알과 파괴 가능한 가구의 충돌 타일을 반환합니다."""
        start_x = max(0, int(rect.left // self.tile_size))
        end_x = min(self.map_width - 1, int(rect.right // self.tile_size))
        start_y = max(0, int(rect.top // self.tile_size))
        end_y = min(self.map_height - 1, int(rect.bottom // self.tile_size))
        for tile_y in range(start_y, end_y + 1):
            for tile_x in range(start_x, end_x + 1):
                tile = self.map_data.get((tile_x, tile_y))
                if tile and tile.tile_type in (7, 8):
                    return tile_x, tile_y, tile.tile_type
        return None

    def destroy_furniture(self, tile_x, tile_y, rebuild_surface=True):
        tile = self.map_data.get((tile_x, tile_y))
        if not tile or tile.tile_type not in (7, 8):
            return False
        self.map_data[(tile_x, tile_y)] = Tile(tile_type=0, is_walkable=True)
        if rebuild_surface:
            self.refresh_world_surface(((tile_x, tile_y),))
        return True

    def refresh_world_surface(self, changed_tiles=None):
        """변경 타일만 다시 그린 뒤 시야 캐시를 비웁니다."""
        self.map_revision += 1
        if changed_tiles is None:
            self._reset_visibility()
        else:
            changed_tiles = tuple(changed_tiles)
            self._visibility_cache.clear()
            for tile_x, tile_y in changed_tiles:
                self._vision_wall_buckets.pop((tile_x // 8, tile_y // 8), None)
        if getattr(self, "headless", False):
            return
        if changed_tiles is None or self.world_surface is None:
            self._build_world_surface()
        else:
            for tile_x, tile_y in changed_tiles:
                tile = self.map_data.get((tile_x, tile_y))
                if tile is not None:
                    self._draw_world_tile(tile_x, tile_y, tile)
            self._scaled_world_surface = None
            self._scaled_world_zoom = None

    def destroy_treasure_at(self, rect):
        """총알이 맞은 보물상자를 제거하고 맵을 다시 합성합니다."""
        start_x = max(0, int(rect.left // self.tile_size))
        end_x = min(self.map_width - 1, int(rect.right // self.tile_size))
        start_y = max(0, int(rect.top // self.tile_size))
        end_y = min(self.map_height - 1, int(rect.bottom // self.tile_size))

        for tile_y in range(start_y, end_y + 1):
            for tile_x in range(start_x, end_x + 1):
                tile = self.map_data.get((tile_x, tile_y))
                if tile and tile.tile_type == 3:
                    self.destroy_treasure(tile_x, tile_y)
                    return tile_x, tile_y
        return None

    def treasure_at(self, rect):
        start_x = max(0, int(rect.left // self.tile_size))
        end_x = min(self.map_width - 1, int(rect.right // self.tile_size))
        start_y = max(0, int(rect.top // self.tile_size))
        end_y = min(self.map_height - 1, int(rect.bottom // self.tile_size))
        for tile_y in range(start_y, end_y + 1):
            for tile_x in range(start_x, end_x + 1):
                tile = self.map_data.get((tile_x, tile_y))
                if tile and tile.tile_type == 3:
                    return tile_x, tile_y
        return None

    def destroy_treasure(self, tile_x, tile_y):
        """지정한 좌표의 보물상자를 제거합니다."""
        tile = self.map_data.get((tile_x, tile_y))
        if not tile or tile.tile_type != 3:
            return False

        self.map_data[(tile_x, tile_y)] = Tile(tile_type=0, is_walkable=True)
        self.refresh_world_surface(((tile_x, tile_y),))
        return True
