"""Flagdown team base geometry and entry protection."""

import math

from Config import (
    FLAGDOWN_BASE_DEPTH_TILES,
    FLAGDOWN_MAP_HEIGHT_TILES,
    FLAGDOWN_MAP_WIDTH_TILES,
    flagdown_team_spawn_tiles,
)


def flagdown_base_bounds(
    team_id,
    tile_size=32,
    map_width_tiles=FLAGDOWN_MAP_WIDTH_TILES,
    map_height_tiles=FLAGDOWN_MAP_HEIGHT_TILES,
):
    if team_id not in (0, 1):
        return None
    spawn_rows = tuple(
        y for _x, y in flagdown_team_spawn_tiles(
            map_width_tiles,
            map_height_tiles,
        )[0]
    )
    base_start_y = min(spawn_rows) - 2
    base_end_y = max(spawn_rows) + 4
    left_tile = (
        map_width_tiles - FLAGDOWN_BASE_DEPTH_TILES
        if team_id == 0
        else 0
    )
    return (
        left_tile * tile_size,
        base_start_y * tile_size,
        FLAGDOWN_BASE_DEPTH_TILES * tile_size,
        (base_end_y - base_start_y) * tile_size,
    )


def intersects_flagdown_base(
    team_id,
    x,
    y,
    width,
    height,
    tile_size=32,
    map_width_tiles=FLAGDOWN_MAP_WIDTH_TILES,
    map_height_tiles=FLAGDOWN_MAP_HEIGHT_TILES,
):
    if team_id not in (0, 1):
        return False
    try:
        values = tuple(float(value) for value in (x, y, width, height))
    except (TypeError, ValueError, OverflowError):
        return True
    if not all(math.isfinite(value) for value in values):
        return True
    x, y, width, height = values
    if width <= 0 or height <= 0:
        return True
    bounds = flagdown_base_bounds(
        team_id,
        tile_size,
        map_width_tiles,
        map_height_tiles,
    )
    if bounds is None:
        return False
    base_x, base_y, base_width, base_height = bounds
    return (
        x < base_x + base_width
        and x + width > base_x
        and y < base_y + base_height
        and y + height > base_y
    )


def intersects_enemy_flagdown_base(
    team_id,
    x,
    y,
    width,
    height,
    tile_size=32,
    map_width_tiles=FLAGDOWN_MAP_WIDTH_TILES,
    map_height_tiles=FLAGDOWN_MAP_HEIGHT_TILES,
):
    if team_id not in (0, 1):
        return False
    return intersects_flagdown_base(
        1 - team_id,
        x,
        y,
        width,
        height,
        tile_size,
        map_width_tiles,
        map_height_tiles,
    )


def flagdown_combat_is_protected(
    attacker_team_id,
    attacker,
    target_team_id=None,
    target=None,
    tile_size=32,
    map_width_tiles=FLAGDOWN_MAP_WIDTH_TILES,
    map_height_tiles=FLAGDOWN_MAP_HEIGHT_TILES,
):
    if attacker is None or intersects_flagdown_base(
        attacker_team_id,
        attacker.get("posX"),
        attacker.get("posY"),
        72,
        72,
        tile_size,
        map_width_tiles,
        map_height_tiles,
    ):
        return True
    return target is not None and intersects_flagdown_base(
        target_team_id,
        target.get("posX"),
        target.get("posY"),
        72,
        72,
        tile_size,
        map_width_tiles,
        map_height_tiles,
    )
