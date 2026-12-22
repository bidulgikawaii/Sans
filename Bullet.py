import pygame
import math
import os
import time
from functools import lru_cache
from Config import (
    BULLET_IMAGE_FILE,
    DEFAULT_BULLET_DAMAGE,
    DEFAULT_BULLET_SIZE,
    DEFAULT_WEAPON_ID,
    BULLET_MAX_TRAVEL_DISTANCE,
    BULLET_AIM_CORRECTION_RATE_DEGREES,
    FPS,
)
from GoldenRevolverEffects import (
    GOLDEN_BULLET_MAX_SPEED_MULTIPLIER,
    golden_bullet_speed,
)


def remote_bullet_age_seconds(age_ms, lifetime_seconds):
    age_seconds = max(0, int(age_ms)) / 1000
    if age_seconds >= lifetime_seconds:
        return None
    return age_seconds


_BULLET_IMAGE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "Image", BULLET_IMAGE_FILE
)
_SPIRIT_TRIAL_GHOST_FRAMES = ()
_SPIRIT_TRIAL_AURA_FRAMES = ()
_BLACK_HOLE_BULLET_FRAMES = ()
_GOLDEN_REVOLVER_BULLET_FRAMES = ()


def set_spirit_trial_animations(ghost_frames, aura_frames):
    global _SPIRIT_TRIAL_GHOST_FRAMES, _SPIRIT_TRIAL_AURA_FRAMES
    _SPIRIT_TRIAL_GHOST_FRAMES = tuple(ghost_frames)
    _SPIRIT_TRIAL_AURA_FRAMES = tuple(aura_frames)


def set_black_hole_bullet_frames(frames):
    global _BLACK_HOLE_BULLET_FRAMES
    _BLACK_HOLE_BULLET_FRAMES = tuple(frames)


def set_golden_revolver_bullet_frames(frames):
    global _GOLDEN_REVOLVER_BULLET_FRAMES
    _GOLDEN_REVOLVER_BULLET_FRAMES = tuple(frames)


# 크기별 총알 Surface를 재사용해 발사 때마다 같은 이미지 변환을 반복하지 않습니다.

@lru_cache(maxsize=16)
def _get_bullet_surface(size):
    """재사용 가능한 크기별 총알 이미지를 한 번만 생성합니다."""
    source = _get_bullet_image()
    image_width = max(8, round(size * 8))
    image_height = max(1, round(source.get_height() * image_width / source.get_width()))
    surface = pygame.transform.smoothscale(source, (image_width, image_height))
    return surface


@lru_cache(maxsize=16)
def _get_shotgun_pellet_surface(size):
    """Create a round, shaded pellet rather than reusing the casing-shaped sprite."""
    diameter = max(6, round(size * 3))
    surface = pygame.Surface((diameter, diameter), pygame.SRCALPHA)
    center = diameter // 2
    radius = max(2, diameter // 2 - 1)
    pygame.draw.circle(surface, (105, 88, 52), (center, center), radius)
    pygame.draw.circle(
        surface,
        (238, 210, 135),
        (center - max(1, radius // 3), center - max(1, radius // 3)),
        max(1, radius // 2),
    )
    pygame.draw.circle(surface, (255, 242, 195), (center, center), radius, 1)
    return surface


@lru_cache(maxsize=1)
def _get_bullet_image():
    image = pygame.image.load(_BULLET_IMAGE_PATH).convert_alpha()
    visible_bounds = image.get_bounding_rect(min_alpha=8)
    if visible_bounds.width == 0 or visible_bounds.height == 0:
        raise ValueError(f"총알 이미지에 표시할 픽셀이 없습니다: {_BULLET_IMAGE_PATH}")
    return image.subsurface(visible_bounds).copy()

# 발사 시점의 원점과 조준 방향으로 궤적을 고정해, 이후 플레이어 이동과 분리합니다.
class Bullet:
    def __init__(
        self,
        size=DEFAULT_BULLET_SIZE,
        damage=DEFAULT_BULLET_DAMAGE,
        owner_id=None,
        weapon_id=DEFAULT_WEAPON_ID,
        stun_ms=0,
    ):
        if weapon_id == "spirit_trial":
            self.surface = (
                _SPIRIT_TRIAL_GHOST_FRAMES[0]
                if _SPIRIT_TRIAL_GHOST_FRAMES
                else pygame.Surface((34, 16), pygame.SRCALPHA)
            )
        elif weapon_id == "blackhole_generator":
            self.surface = (
                _BLACK_HOLE_BULLET_FRAMES[0]
                if _BLACK_HOLE_BULLET_FRAMES
                else pygame.Surface((32, 32), pygame.SRCALPHA)
            )
        elif weapon_id == "Revolver_golden":
            self.surface = (
                _GOLDEN_REVOLVER_BULLET_FRAMES[0]
                if _GOLDEN_REVOLVER_BULLET_FRAMES
                else pygame.Surface((56, 32), pygame.SRCALPHA)
            )
        elif weapon_id == "shotgun":
            self.surface = _get_shotgun_pellet_surface(size)
        else:
            self.surface = _get_bullet_surface(size)
        
        # 좌표 및 속도 초기화
        self.x = 0
        self.y = 0
        self.previous_x = 0
        self.previous_y = 0
        self.trail_positions = []
        self.speed_x = 0
        self.speed_y = 0

        # 현재 이 총알이 화면에서 움직이고 있는 상태인가?
        self.is_active = False
        self.damage = damage
        self.owner_id = owner_id
        self.weapon_id = weapon_id
        self.stun_ms = stun_ms
        self.angle = 0.0
        self.life_time = 1.8
        self.spawn_time = 0.0
        self.flight_start_time = 0.0
        self.launch_hold_ms = 0
        self.reflect_until = 0
        self.golden_base_speed = 0.0
        self.golden_sequence_started_at = 0
        self.aim_target_id = None
        self.aim_target_x = None
        self.aim_target_y = None
        self.aim_until = 0
        self.aim_released = True
        self.aim_correction_target_x = None
        self.aim_correction_target_y = None
        self.aim_correction_duration_ms = 0
        self.aim_correction_remaining_ms = 0

    def start_aim_correction(
        self, target_x, target_y, duration_ms, elapsed_ms=0
    ):
        self.aim_correction_target_x = float(target_x)
        self.aim_correction_target_y = float(target_y)
        self.aim_correction_duration_ms = max(0, round(duration_ms))
        self.aim_correction_remaining_ms = max(
            0, self.aim_correction_duration_ms - round(elapsed_ms)
        )

    @property
    def rect(self):
        rect = (
            pygame.Rect(0, 0, 30, 30)
            if self.weapon_id == "spirit_trial"
            else pygame.Rect(0, 0, 30, 18)
            if self.weapon_id == "Revolver_golden"
            else self.surface.get_rect()
        )
        rect.center = (round(self.x), round(self.y))
        return rect

    @property
    def collision_rect(self):
        rect = pygame.Rect(0, 0, 4, 4)
        rect.center = self.rect.center
        return rect

    @property
    def pierces_walls(self):
        return False

    def launch(self, start_x, start_y, target_x, target_y, speed=15, hold_ms=0):
        # 발사 위치 설정 (보통 플레이어의 화면 중심 좌표)
        self.x = start_x
        self.y = start_y
        self.previous_x = start_x
        self.previous_y = start_y
        self.trail_positions = [(start_x, start_y)]

        # 🌟 3. 목표물과의 거리 차이(dx, dy) 계산
        dx = target_x - start_x
        dy = target_y - start_y

        # 🌟 4. atan2를 이용해 목표물까지의 정확한 각도(라디안) 계산
        angle_rad = math.atan2(dy, dx)
        self.angle = math.degrees(angle_rad)

        # 🌟 5. 삼각함수를 이용해 매 프레임 이동할 X축, Y축 속도 분할 분배
        self.speed_x = math.cos(angle_rad) * speed
        self.speed_y = math.sin(angle_rad) * speed
        self.base_speed = max(0.0, float(speed))
        if self.weapon_id == "Revolver_golden":
            self.golden_base_speed = speed

        # 총알 활성화
        self.is_active = True
        self.spawn_time = time.monotonic()
        self.launch_hold_ms = max(0, round(hold_ms))
        self.flight_start_time = self.spawn_time + self.launch_hold_ms / 1000
        self.last_update_time = self.flight_start_time

    def update(self):
        # 활성화 상태일 때만 매 프레임 위치 이동
        if self.is_active and (
            self.weapon_id != "Revolver_golden"
            or getattr(self, "aim_released", True)
        ):
            now = time.monotonic()
            if now < self.flight_start_time:
                return
            elapsed_frames = max(
                0.0,
                now - max(self.last_update_time, self.flight_start_time),
            ) * FPS
            self.last_update_time = now
            correction_ms = getattr(self, "aim_correction_remaining_ms", 0)
            target_x = getattr(self, "aim_correction_target_x", None)
            target_y = getattr(self, "aim_correction_target_y", None)
            if (
                correction_ms > 0
                and target_x is not None
                and target_y is not None
                and elapsed_frames > 0
            ):
                target_angle = math.atan2(target_y - self.y, target_x - self.x)
                current_angle = math.radians(self.angle)
                angle_delta = (target_angle - current_angle + math.pi) % (
                    2 * math.pi
                ) - math.pi
                max_turn = math.radians(
                    BULLET_AIM_CORRECTION_RATE_DEGREES
                ) * elapsed_frames / FPS
                angle_delta = max(-max_turn, min(max_turn, angle_delta))
                current_angle += angle_delta
                self.angle = math.degrees(current_angle)
                speed = getattr(self, "base_speed", math.hypot(self.speed_x, self.speed_y))
                self.speed_x = math.cos(current_angle) * speed
                self.speed_y = math.sin(current_angle) * speed
                self.aim_correction_remaining_ms = max(
                    0, correction_ms - round(elapsed_frames * 1000 / FPS)
                )
            if self.weapon_id == "Revolver_golden":
                speed = golden_bullet_speed(
                    self.golden_base_speed,
                    (now - self.flight_start_time) * 1000,
                )
                angle_rad = math.radians(self.angle)
                self.speed_x = math.cos(angle_rad) * speed
                self.speed_y = math.sin(angle_rad) * speed
            self.previous_x = self.x
            self.previous_y = self.y
            self.x += self.speed_x * elapsed_frames
            self.y += self.speed_y * elapsed_frames
            if self.weapon_id == "sniper":
                self.trail_positions.append((self.x, self.y))
                if len(self.trail_positions) > 14:
                    del self.trail_positions[:-14]

            maximum_speed = (
                self.golden_base_speed * GOLDEN_BULLET_MAX_SPEED_MULTIPLIER
                if self.weapon_id == "Revolver_golden"
                else math.hypot(self.speed_x, self.speed_y)
            )
            maximum_lifetime = (
                BULLET_MAX_TRAVEL_DISTANCE / (maximum_speed * FPS)
                if maximum_speed > 0
                else self.life_time
            )
            if now - self.spawn_time > min(self.life_time, maximum_lifetime):
                self.is_active = False

    def reflect(self, horizontal=False, vertical=False):
        if horizontal:
            self.speed_x *= -1
        if vertical:
            self.speed_y *= -1
        self.angle = math.degrees(math.atan2(self.speed_y, self.speed_x))
        self.x += self.speed_x * 2
        self.y += self.speed_y * 2
        self.reflect_until = pygame.time.get_ticks() + 80

    def draw(self, display, camera_x=0, camera_y=0, zoom=1.0, force_visible=False):
        # 활성화 상태일 때만 메인 화면(display)에 총알 그리기
        if self.is_active:
            animation_elapsed_ms = max(
                0, round((time.monotonic() - self.spawn_time) * 1000)
            )
            if (
                self.weapon_id == "spirit_trial"
                and _SPIRIT_TRIAL_GHOST_FRAMES
            ):
                frame_index = (animation_elapsed_ms // 70) % len(
                    _SPIRIT_TRIAL_GHOST_FRAMES
                )
                source_image = _SPIRIT_TRIAL_GHOST_FRAMES[frame_index]
            elif (
                self.weapon_id == "blackhole_generator"
                and _BLACK_HOLE_BULLET_FRAMES
            ):
                frame_index = (animation_elapsed_ms // 45) % len(
                    _BLACK_HOLE_BULLET_FRAMES
                )
                source_image = _BLACK_HOLE_BULLET_FRAMES[frame_index]
            elif (
                self.weapon_id == "Revolver_golden"
                and _GOLDEN_REVOLVER_BULLET_FRAMES
            ):
                frame_index = (animation_elapsed_ms // 45) % len(
                    _GOLDEN_REVOLVER_BULLET_FRAMES
                )
                source_image = _GOLDEN_REVOLVER_BULLET_FRAMES[frame_index]
            else:
                source_image = self.surface
            image = pygame.transform.rotate(source_image, -self.angle)
            if zoom != 1.0:
                image = pygame.transform.smoothscale(
                    image,
                    (
                        max(1, round(image.get_width() * zoom)),
                        max(1, round(image.get_height() * zoom)),
                    ),
                )

            center_x = (self.x - camera_x) * zoom
            center_y = (self.y - camera_y) * zoom
            if self.weapon_id == "Revolver_golden":
                direction = math.radians(self.angle)
                center = (round(center_x), round(center_y))
                trail_start = (
                    round(center_x - math.cos(direction) * 44 * zoom),
                    round(center_y - math.sin(direction) * 44 * zoom),
                )
                pygame.draw.line(
                    display,
                    (255, 151, 34),
                    trail_start,
                    center,
                    max(3, round(12 * zoom)),
                )
                pygame.draw.line(
                    display,
                    (255, 235, 137),
                    trail_start,
                    center,
                    max(1, round(3 * zoom)),
                )
                pulse = 1.0 + 0.12 * math.sin(pygame.time.get_ticks() * 0.03)
                pygame.draw.circle(
                    display,
                    (255, 216, 92),
                    center,
                    max(7, round(12 * zoom * pulse)),
                    max(1, round(2 * zoom)),
                )
            if self.weapon_id == "sniper" and len(self.trail_positions) > 1:
                trail_points = [
                    (round((x - camera_x) * zoom), round((y - camera_y) * zoom))
                    for x, y in self.trail_positions
                ]
                pygame.draw.lines(
                    display, (255, 205, 105), False, trail_points,
                    max(2, round(5 * zoom)),
                )
                pygame.draw.lines(
                    display, (255, 245, 210), False, trail_points,
                    max(1, round(2 * zoom)),
                )
            if self.weapon_id == "blackhole_generator" and not _BLACK_HOLE_BULLET_FRAMES:
                pulse = 1.0 + 0.22 * math.sin(pygame.time.get_ticks() * 0.03)
                pygame.draw.circle(
                    display,
                    (145, 80, 230),
                    (round(center_x), round(center_y)),
                    max(8, round(18 * zoom * pulse)),
                    max(1, round(2 * zoom)),
                )
                pygame.draw.circle(
                    display,
                    (30, 15, 45),
                    (round(center_x), round(center_y)),
                    max(5, round(9 * zoom)),
                )
            elif self.weapon_id == "spirit_trial":
                previous_x = (self.previous_x - camera_x) * zoom
                previous_y = (self.previous_y - camera_y) * zoom
                now = pygame.time.get_ticks()
                pulse = 1.0 + 0.08 * math.sin(now * 0.025)
                if _SPIRIT_TRIAL_AURA_FRAMES:
                    aura_index = (now // 65) % len(_SPIRIT_TRIAL_AURA_FRAMES)
                    aura = _SPIRIT_TRIAL_AURA_FRAMES[aura_index]
                    aura_size = max(1, round(aura.get_width() * zoom * pulse))
                    if aura_size != aura.get_width():
                        aura = pygame.transform.smoothscale(
                            aura, (aura_size, aura_size)
                        )
                    display.blit(
                        aura,
                        aura.get_rect(center=(round(center_x), round(center_y))),
                    )
                pygame.draw.line(
                    display,
                    (60, 190, 255),
                    (round(previous_x), round(previous_y)),
                    (round(center_x), round(center_y)),
                    max(2, round(4 * zoom * pulse)),
                )
            elif self.stun_ms:
                pulse = 1.0 + 0.15 * math.sin(pygame.time.get_ticks() * 0.025)
                glow_radius = max(4, round(7 * zoom * pulse))
                pygame.draw.circle(
                    display,
                    (120, 225, 255),
                    (round(center_x), round(center_y)),
                    glow_radius,
                    max(1, round(2 * zoom)),
                )
            display.blit(image, image.get_rect(center=(round(center_x), round(center_y))))
            if self.stun_ms:
                angle = math.radians(self.angle)
                direction = (math.cos(angle), math.sin(angle))
                perpendicular = (-direction[1], direction[0])
                bolt_points = []
                for along, across in (
                    (-5, -4),
                    (-1, -1),
                    (-3, 2),
                    (2, 4),
                    (1, 0),
                    (5, -3),
                ):
                    bolt_points.append(
                        (
                            round(center_x + (direction[0] * along + perpendicular[0] * across) * zoom),
                            round(center_y + (direction[1] * along + perpendicular[1] * across) * zoom),
                        )
                    )
                pygame.draw.lines(
                    display, (70, 195, 255), False, bolt_points,
                    max(1, round(2 * zoom)),
                )
                pygame.draw.lines(
                    display, (220, 250, 255), False, bolt_points,
                    max(1, round(zoom)),
                )
            return

        # 총알은 시야 레이어에서 가려지지 않도록 최종 렌더 단계에서 강제로 다시 그린다.
        # 이 함수는 기존 호출 호환성을 위해 유지하며, force_visible=True가 들어오면
        # 시야 검사를 우회해 최종 레이어에 그린다.
