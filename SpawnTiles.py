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

    map_width, map_height = terrain.map_width, terrain.map_height
    spawn_max_x = min(SPAWN_MAX_X, map_width - 1)
    spawn_max_y = min(SPAWN_MAX_Y, map_height - 1)
    center_x, center_y = map_width // 2, map_height // 2

    # 3칸 연속으로 비어 있는 열이 3개 모이면 3×3 스폰 영역입니다.
    heights = [0] * spawn_max_x
    candidates = []
    for y in range(SPAWN_MIN_Y, spawn_max_y):
        run = 0
        for x in range(SPAWN_MIN_X, spawn_max_x):
            tile = terrain.get_tile_at(x, y)
            heights[x] = heights[x] + 1 if tile is not None and tile.tile_type == 0 else 0
            run = run + 1 if heights[x] >= 3 else 0
            if run >= 3:
                left, top = x - 2, y - 2
                center_distance = (left - center_x) ** 2 + (top - center_y) ** 2
                candidates.append((left, top, center_distance))

    if not candidates:
        return []
    # 후보를 y, x 순으로 유지하면 중심 거리까지 같을 때 기존 순서로 결정됩니다.
    choice = min(candidates, key=lambda point: point[2])
    nearest = [float("inf")] * len(candidates)
    selected = []
    while choice is not None and len(selected) < MAX_PLAYERS:
        sx, sy, _ = choice
        selected.append((sx, sy))
        if len(selected) == MAX_PLAYERS:
            break
        choice = None
        best_score = None
        for index, (x, y, center_distance) in enumerate(candidates):
            # 기존 스폰까지의 최소 거리는 새로 추가한 지점에 대해서만 갱신합니다.
            distance = (x - sx) ** 2 + (y - sy) ** 2
            if distance < nearest[index]:
                nearest[index] = distance
            if nearest[index] < 4 ** 2:
                continue
            score = (nearest[index], -center_distance)
            if best_score is None or score > best_score:
                choice = candidates[index]
                best_score = score
    return selected
