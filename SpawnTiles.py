from Config import (
    GAME_MODE_FLAGDOWN, MAX_PLAYERS, flagdown_team_spawn_tiles,
    SPAWN_MIN_X, SPAWN_MIN_Y, SPAWN_MAX_X, SPAWN_MAX_Y,
)


def fixed_spawn_tiles(terrain, mode):
    """맵 전역의 안전 지점에서 서로 멀리 떨어진 스폰 좌표를 고릅니다."""
    if mode == GAME_MODE_FLAGDOWN:
        team_spawns = flagdown_team_spawn_tiles(
            terrain.map_width,
            terrain.map_height,
        )
        return [*team_spawns[0], *team_spawns[1]]

    def is_clear(x, y):
        return all(
            (tile := terrain.get_tile_at(x + offset_x, y + offset_y)) is not None
            and tile.tile_type == 0
            for offset_y in range(3)
            for offset_x in range(3)
        )

    map_width, map_height = terrain.map_width, terrain.map_height
    spawn_max_x = min(SPAWN_MAX_X, map_width - 1)
    spawn_max_y = min(SPAWN_MAX_Y, map_height - 1)
    candidates = [
        (x, y)
        for y in range(SPAWN_MIN_Y, spawn_max_y - 2)
        for x in range(SPAWN_MIN_X, spawn_max_x - 2)
        if is_clear(x, y)
    ]
    selected = []

    center_x, center_y = map_width // 2, map_height // 2
    while candidates and len(selected) < MAX_PLAYERS:
        if not selected:
            choice = min(
                candidates,
                key=lambda point: ((point[0] - center_x) ** 2 + (point[1] - center_y) ** 2, point[1], point[0]),
            )
        else:
            choice = max(
                candidates,
                key=lambda point: (
                    min((point[0] - sx) ** 2 + (point[1] - sy) ** 2 for sx, sy in selected),
                    -((point[0] - center_x) ** 2 + (point[1] - center_y) ** 2),
                    -point[1],
                    -point[0],
                ),
            )
            if min((choice[0] - sx) ** 2 + (choice[1] - sy) ** 2 for sx, sy in selected) < 16:
                break
        selected.append(choice)
        candidates = [
            point for point in candidates
            if (point[0] - choice[0]) ** 2 + (point[1] - choice[1]) ** 2 >= 16
        ]
    return selected
