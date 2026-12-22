"""피격 지점에서 공격자를 향하는 8방향과 피해자 전용 HUD 표시."""

import math

import pygame


DURATION_MS = 800
RADIUS = 140
LINE_LENGTH = 64
LINE_WIDTH = 6
SECTORS = 8
_STEP = math.tau / SECTORS
_UNIT_VECTORS = tuple((math.cos(i * _STEP), math.sin(i * _STEP)) for i in range(SECTORS))


def damage_sector(target, attacker):
    """서버에서 피격 순간에만 계산합니다. 오른쪽이 0이고 화면의 아래쪽이 양의 Y입니다."""
    if not target or not attacker:
        return None
    # 두 플레이어의 크기가 같으므로 중심 좌표의 차이는 좌상단 좌표의 차이와 같습니다.
    try:
        dx = attacker["posX"] - target["posX"]
        dy = attacker["posY"] - target["posY"]
        if not math.isfinite(dx) or not math.isfinite(dy) or (dx == 0 and dy == 0):
            return None
    except (KeyError, TypeError, OverflowError):
        return None
    return math.floor(math.atan2(dy, dx) / _STEP + 0.5) % SECTORS


class DamageIndicators:
    def __init__(self):
        self._expires = {}
        self._marker = None

    def clear(self):
        self._expires.clear()

    def on_damage(self, event, local_id, now):
        """방향별 만료 시각만 보관하며 늦게 도착한 이벤트의 경과 시간을 반영합니다."""
        sector = event.get("damage_direction")
        attacker = event.get("attacker_id")
        if (event.get("target_id") != local_id or not attacker or attacker == local_id
                or type(sector) is not int or not 0 <= sector < SECTORS):
            return
        age = event.get("age_ms", 0)
        if type(age) is not int or not 0 <= age < DURATION_MS:
            return
        deadline = now + DURATION_MS - age
        self._expires[sector] = max(deadline, self._expires.get(sector, 0))

    def draw(self, surface, now, camera_rotation_deg=0.0):
        if not self._expires:
            return

        # world_to_screen의 평행 이동과 양의 균일 줌은 정규화된 방향에 영향을 주지 않습니다.
        # 월드 카메라가 시계 방향으로 돌면 화면 방향은 그만큼 반대로 회전합니다.
        if camera_rotation_deg:
            angle = math.radians(camera_rotation_deg)
            cos_a, sin_a = math.cos(angle), math.sin(angle)
        cx, cy = surface.get_rect().center
        half = LINE_LENGTH // 2
        pad = half + LINE_WIDTH
        for sector in tuple(self._expires):
            remaining = self._expires[sector] - now
            if remaining <= 0:
                del self._expires[sector]
                continue
            dx, dy = _UNIT_VECTORS[sector]
            if camera_rotation_deg:
                dx, dy = dx * cos_a + dy * sin_a, dy * cos_a - dx * sin_a

            # 원의 접선 방향으로 짧은 선을 그리고 작은 투명 버퍼 하나를 재사용합니다.
            if self._marker is None:
                self._marker = pygame.Surface((2 * pad, 2 * pad), pygame.SRCALPHA)
            marker = self._marker
            marker.fill((0, 0, 0, 0))
            tx, ty = round(-dy * half), round(dx * half)
            start, end = (pad - tx, pad - ty), (pad + tx, pad + ty)
            pygame.draw.line(marker, (75, 5, 9, 205), start, end, LINE_WIDTH + 4)
            pygame.draw.line(marker, (255, 40, 40), start, end, LINE_WIDTH)
            marker.set_alpha(round(255 * remaining / DURATION_MS))
            surface.blit(marker, (cx + round(dx * RADIUS) - pad, cy + round(dy * RADIUS) - pad))
