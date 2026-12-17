"""반전탄 판정. 온라인은 서버만, 오프라인 훈련은 동일한 규칙을 로컬에서 실행합니다."""

from dataclasses import dataclass
import math

import pygame

from Config import (
    REVERSE_COOLDOWN_MS, REVERSE_DURATION_MS, REVERSE_MAX_RANGE, REVERSE_MOVEMENT,
    REVERSE_PROJECTILE_RADIUS, REVERSE_PROJECTILE_SPEED,
)
from HookMechanics import segment_rect_entry
from PlayerClass import Player


@dataclass
class ReverseShot:
    owner: str
    start: tuple
    direction: tuple
    fired_at: float
    distance: float = 0.0

    def position(self, distance):
        return tuple(p + v * distance for p, v in zip(self.start, self.direction))


def wall_entry(terrain, start, end):
    """확장한 벽 타일과 선분이 처음 만나는 비율. 문과 바닥은 통과합니다."""
    size = terrain.tile_size
    r = REVERSE_PROJECTILE_RADIUS
    x0, y0 = start
    x1, y1 = end
    first = math.inf
    def tiles(a, b):
        return range(math.floor((min(a, b) - r) / size), math.floor((max(a, b) + r) / size) + 1)

    for col in tiles(x0, x1):
        for row in tiles(y0, y1):
            tile = terrain.get_tile_at(col, row)
            if tile is not None and tile.tile_type != 1:
                continue
            bounds = pygame.Rect(col * size - r, row * size - r, size + 2 * r, size + 2 * r)
            entry = segment_rect_entry(start, end, bounds)
            if entry is not None:
                first = min(first, entry)
    return first


class ReverseRound:
    def __init__(self):
        self.shots = []
        self.until = {}
        self.ready = {}
        self.last_request = {}
        self.dummies = {}

    def sync_dummy(self, owner, position, terrain):
        """훈련 더미는 시전자마다 따로 존재한다. 실제 플레이어 ID와 분리한다."""
        key = ("dummy", owner)
        if (isinstance(position, (list, tuple)) and len(position) == 2
                and all(type(v) in (float, int) for v in position)
                and 0 <= position[0] <= terrain.map_width * terrain.tile_size - 72
                and 0 <= position[1] <= terrain.map_height * terrain.tile_size - 72):
            self.dummies[key] = {"posX": position[0], "posY": position[1], "hp": 1}
        else:
            self.dummies.pop(key, None)
            self.until.pop(key, None)

    def _targets(self, owner, players, participants, friendly):
        for pid in participants:
            player = players.get(pid)
            if pid != owner and player and player["hp"] > 0 and not friendly(owner, pid):
                yield pid, player
        key = ("dummy", owner)
        if key in self.dummies:
            yield key, self.dummies[key]

    def launch(self, owner, player, request, now):
        """모든 참가자에게 기본 지급. 발사 위치와 시간은 서버에서 결정합니다."""
        if not isinstance(request, dict):
            return False
        seq = request.get("id")
        if type(seq) is not int or not self.last_request.get(owner, 0) < seq < 2**53:
            return False
        self.last_request[owner] = seq
        if (player["hp"] <= 0 or player.get("stunned_until", 0) > now
                or self.ready.get(owner, 0) > now):
            return False
        dx, dy = request.get("dx"), request.get("dy")
        if not all(type(v) in (float, int) and -1e6 < v < 1e6 for v in (dx, dy)):
            return False
        length = math.hypot(dx, dy)
        if length < 1e-8:
            return False
        start = (player["posX"] + 36, player["posY"] + 36)
        self.shots.append(ReverseShot(owner, start, (dx / length, dy / length), now))
        self.ready[owner] = now + REVERSE_COOLDOWN_MS / 1000
        return True

    def advance(self, now, terrain, players, participants, friendly, previous=None):
        """서버 시각의 누적 거리로 진행하고, 이동하는 표적은 상대 좌표로 검사합니다."""
        for pid, deadline in list(self.until.items()):
            if deadline <= now or (pid not in self.dummies and players.get(pid, {}).get("hp", 0) <= 0):
                del self.until[pid]
        previous = previous or {}
        margin = REVERSE_PROJECTILE_RADIUS * 2
        for shot in self.shots[:]:
            travel = max(shot.distance, (now - shot.fired_at) * REVERSE_PROJECTILE_SPEED)
            distance = min(REVERSE_MAX_RANGE, travel)
            start, end = shot.position(shot.distance), shot.position(distance)
            # 사거리 끝을 포함하는 틱은 표적의 이동 구간도 같은 비율로 자릅니다.
            fraction = 1.0
            if travel > distance:
                fraction = (distance - shot.distance) / (travel - shot.distance)
            first = wall_entry(terrain, start, end)
            hit = None
            for pid, player in self._targets(shot.owner, players, participants, friendly):
                x, y = player["posX"], player["posY"]
                before_x, before_y = previous.get(pid, (x, y))
                relative_end = (end[0] - (x - before_x) * fraction, end[1] - (y - before_y) * fraction)
                for box in Player.hitboxes_for_position(before_x, before_y, 72, 72):
                    entry = segment_rect_entry(start, relative_end, box.inflate(margin, margin))
                    if entry is not None and entry < first:
                        first, hit = entry, pid
            if first != math.inf:
                impact = shot.distance + (distance - shot.distance) * first
                shot.distance = impact
                self.shots.remove(shot)
                if hit is None:
                    continue
                expiry = shot.fired_at + impact / REVERSE_PROJECTILE_SPEED + REVERSE_DURATION_MS / 1000
                if expiry > now:
                    self.until[hit] = max(expiry, self.until.get(hit, 0))
                continue
            shot.distance = distance
            if distance >= REVERSE_MAX_RANGE:
                self.shots.remove(shot)

    def write_snapshot(self, snapshot, viewer, now):
        for pid, info in snapshot.items():
            remaining = self.until.get(pid, 0) - now
            if info["hp"] > 0 and remaining > 0:
                info.setdefault("status_effects", {})[REVERSE_MOVEMENT] = math.ceil(remaining * 1000)
            elif pid in self.until or "status_effects" in info:
                self.until.pop(pid, None)
                info.get("status_effects", {}).pop(REVERSE_MOVEMENT, None)
        if viewer in snapshot:
            dummy_remaining = self.until.get(("dummy", viewer), 0) - now
            if dummy_remaining > 0:
                snapshot[viewer]["reverse_dummy_ms"] = math.ceil(dummy_remaining * 1000)
            else:
                snapshot[viewer].pop("reverse_dummy_ms", None)
            snapshot[viewer]["reverse_cooldown_ms"] = max(0, math.ceil((self.ready.get(viewer, 0) - now) * 1000))
            snapshot[viewer]["reverse_shots"] = [
                {"x": x, "y": y, "dx": shot.direction[0], "dy": shot.direction[1]}
                for shot in self.shots
                for x, y in [shot.position(shot.distance)]
            ]

    def leave(self, pid):
        self.dummies.pop(("dummy", pid), None)
        self.until.pop(("dummy", pid), None)
        self.until.pop(pid, None)
        self.ready.pop(pid, None)
        self.last_request.pop(pid, None)
        self.shots[:] = [shot for shot in self.shots if shot.owner != pid]
