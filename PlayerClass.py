import math

import pygame
from Config import *
from ImageLoad import *
from GameRendering import tint_player_image
from Settings import get_key, is_key_in_use


def movement_direction(dx, dy, reversed_input):
    return (-dx, -dy) if reversed_input else (dx, dy)


def black_hole_pull(center_x, center_y, hole_x, hole_y, strength):
    dx, dy = hole_x - center_x, hole_y - center_y
    distance = max(1.0, math.hypot(dx, dy))
    force = strength * max(0, 1 - distance / BLACK_HOLE_RADIUS) * 10
    return dx / distance * force, dy / distance * force


def slide_position(x, y, dx, dy, collides):
    """서버와 클라이언트에서 같은 축 순서와 간격으로 이동합니다."""
    for delta_x, delta_y in ((dx, 0), (0, dy)):
        distance = delta_x or delta_y
        if not distance:
            continue
        steps = max(1, math.ceil(abs(distance) / 4))
        for _ in range(steps):
            next_x, next_y = x + delta_x / steps, y + delta_y / steps
            if collides(next_x, next_y):
                break
            x, y = next_x, next_y
    return x, y

# 이동을 축별로 충돌 검사하면 벽에 대각선으로 닿아도 벽을 따라 미끄러질 수 있습니다.
class Player:
    admin_speed_multiplier = 1.0

    def __init__(self, x, y, size, IML: Imageload,tile_Gene = None):
        self.image = IML.GetPlayer()
        self.walk_frames = IML.GetPlayerWalkFrames()
        self._flipped_image_cache = {}
        self.is_moving = False
        self.facing_left = False
        self.X = x
        self.Y = y
        self.size = size
       
        self.Hp = PLAYER_MAX_HP
        self.MaxHp = PLAYER_MAX_HP
        self.rect = self.image.get_rect(topleft=(x, y))

        self.tile_generator = tile_Gene
        self.protected_base_rects = ()

        self.normal_speed = PLAYER_NORMAL_SPEED
        self.sprint_speed = PLAYER_SPRINT_SPEED
        self.sprinting = False
        self.dash_speed = PLAYER_DASH_SPEED
        
        # --- 대쉬 관련 변수 세팅 ---
        self.dash_duration = PLAYER_DASH_DURATION_MS
        self.dash_cooldown = PLAYER_DASH_COOLDOWN_MS
        
        self.last_dash_time = -PLAYER_DASH_COOLDOWN_MS
        self.is_dashing = False    # 현재 대쉬 중인지 상태를 저장
        self.dash_end_time = 0     # 대쉬가 끝나는 시각을 기록할 변수

        # 대쉬 방향을 기억할 변수
        self.dash_dir_x = 0
        self.dash_dir_y = 0

        self._update_hitboxes()

    @staticmethod
    def hitboxes_for_position(x, y, width, height):
        """플레이어의 월드 좌표에서 머리/몸통 히트박스를 계산합니다."""
        head_width = round(width * HEAD_HITBOX_WIDTH_RATIO)
        head_height = round(height * HEAD_HITBOX_HEIGHT_RATIO)
        head = pygame.Rect(x + (width - head_width) // 2, y, head_width, head_height)
        inset = round(width * BODY_HITBOX_INSET_RATIO)
        body = pygame.Rect(
            x + inset,
            y + head_height,
            width - inset * 2,
            height - head_height,
        )
        return head, body

    def _update_hitboxes(self):
        self.head_hitbox, self.body_hitbox = self.hitboxes_for_position(
            self.X, self.Y, self.rect.width, self.rect.height
        )

    def check_bullet_hit(self, bullet_rect, damage, hit_part=None):
        """총알이 머리 또는 몸통에 닿으면 HP를 감소시키고 맞은 부위를 반환합니다."""
        if hit_part not in ("head", "body"):
            if self.head_hitbox.colliderect(bullet_rect):
                hit_part = "head"
            elif self.body_hitbox.colliderect(bullet_rect):
                hit_part = "body"
            else:
                return None

        if hit_part == "head":

            self.Hp = max(0, self.Hp - max(0, int(damage)) * HEADSHOT_DAMAGE_MULTIPLIER)
        elif hit_part == "body":
            self.Hp = max(0,self.Hp - max(0,int(damage)))
        return hit_part

    def handle_input(self, dash_requested=False, allow_dash=True, reversed_input=False):
        keys = pygame.key.get_pressed()
        current_time = pygame.time.get_ticks()

        # 1. 일반적인 이동 방향 계산 (방향키 입력)
        dx = 0
        dy = 0
        def held(action, arrow):
            return keys[get_key(action)] or (keys[arrow] and not is_key_in_use(action, arrow))

        if held("move_left", pygame.K_LEFT): dx = -1
        if held("move_right", pygame.K_RIGHT): dx = 1
        if held("move_up", pygame.K_UP): dy = -1
        if held("move_down", pygame.K_DOWN): dy = 1

        # 2. 달리기/대쉬 키(G) 입력 확인 및 대쉬 시작 조건
        dash_requested = dash_requested or (allow_dash and keys[get_key("dash")])
        if dash_requested and not self.is_dashing:
            # 쿨타임이 지났고, 멈춰있지 않고 움직이는 중일 때만 대쉬 발동
            if current_time - self.last_dash_time >= self.dash_cooldown and (dx != 0 or dy != 0):
                self.is_dashing = True
                self.last_dash_time = current_time
                self.dash_end_time = current_time + self.dash_duration # 0.2초 뒤 종료 예약
                
                # 대쉬를 시작한 시점의 이동 방향을 고정 (대쉬 중 방향 전환 방지)
                self.dash_dir_x = dx
                self.dash_dir_y = dy
                print("대쉬 시작!")

        # 3. 속도 결정 및 대쉬 종료 체크
        if self.is_dashing:
            if current_time > self.dash_end_time:
                self.is_dashing = False # 0.2초가 지나면 대쉬 강제 종료
                print("대쉬 종료, 일반 속도로 전환")
                speed = self.normal_speed
            else:
                speed = self.dash_speed # 0.2초 안에는 대쉬 속도 유지
                # 대쉬 중에는 처음에 고정된 방향으로만 이동
                dx = self.dash_dir_x
                dy = self.dash_dir_y
        else:
            sprinting = keys[get_key("sprint")] or (
                get_key("sprint") == pygame.K_LSHIFT and keys[pygame.K_RSHIFT]
            )
            self.sprinting = bool(sprinting)
            speed = self.sprint_speed if sprinting else self.normal_speed

        if self.tile_generator:
            center_x = self.X + self.rect.width / 2
            center_y = self.Y + self.rect.height / 2
            if self.tile_generator.is_in_water(center_x, center_y):
                speed *= WATER_SPEED_MULTIPLIER

        # 서버에는 예측 이동 전의 방향을 보냅니다. 외력은 Move를 직접 호출합니다.
        raw_input = (dx, dy)
        dx, dy = movement_direction(dx, dy, reversed_input)
        speed *= self.admin_speed_multiplier
        final_dx = dx * speed
        final_dy = dy * speed
        
        if final_dx != 0 or final_dy != 0:
            self.is_moving = self.Move(final_dx, final_dy)
            if dx:
                self.facing_left = dx < 0
        else:
            self.is_moving = False
        return raw_input

    def _position_collides(self, x, y):
        candidate_rect = pygame.Rect(
            round(x), round(y), self.rect.width, self.rect.height
        )
        if any(
            candidate_rect.colliderect(protected_rect)
            for protected_rect in getattr(self, "protected_base_rects", ())
        ):
            return True
        if not self.tile_generator:
            return False
        return self.terrain_collision(self.tile_generator, x, y, self.rect.width, self.rect.height)

    @staticmethod
    def terrain_collision(terrain, x, y, width=72, height=72):
        next_head_hitbox, next_body_hitbox = Player.hitboxes_for_position(
            x, y, width - 0.5, height - 0.5
        )
        margin = PLAYER_COLLISION_MARGIN
        next_head_hitbox = next_head_hitbox.inflate(-margin * 2, -margin * 2)
        next_body_hitbox = next_body_hitbox.inflate(-margin * 2, -margin * 2)
        return (
            terrain.check_collision(next_head_hitbox)
            or terrain.check_collision(next_body_hitbox)
        )

    def _eject_from_wall(self):
        if not self.tile_generator or not self._position_collides(self.X, self.Y):
            return False

        directions = (
            (-1, 0), (1, 0), (0, -1), (0, 1),
            (-math.sqrt(0.5), -math.sqrt(0.5)),
            (math.sqrt(0.5), -math.sqrt(0.5)),
            (-math.sqrt(0.5), math.sqrt(0.5)),
            (math.sqrt(0.5), math.sqrt(0.5)),
        )
        step = max(4, self.tile_generator.tile_size // 8)
        max_distance = self.tile_generator.tile_size * 2
        for distance in range(step, max_distance + step, step):
            for direction_x, direction_y in directions:
                candidate_x = self.X + direction_x * distance
                candidate_y = self.Y + direction_y * distance
                if self._position_collides(candidate_x, candidate_y):
                    continue
                self.X = candidate_x
                self.Y = candidate_y
                self.rect.topleft = (round(self.X), round(self.Y))
                self._update_hitboxes()
                return True
        return False

    def Move(self, dx, dy):
        """이동 시 벽 충돌 감지를 수행합니다."""
        moved = self._eject_from_wall()
        x, y = slide_position(self.X, self.Y, dx, dy, self._position_collides)
        if (x, y) != (self.X, self.Y):
            self.X, self.Y = x, y
            self.rect.topleft = (round(x), round(y))
            self._update_hitboxes()
            moved = True
        return moved

    def get_display_image(self):
        """Return the idle or walking frame while preserving a stable collision size."""
        image = self.image
        if self.is_moving and self.walk_frames:
            frame_index = (pygame.time.get_ticks() // 120) % len(self.walk_frames)
            image = self.walk_frames[frame_index]
        if not self.facing_left:
            return image
        flipped = self._flipped_image_cache.get(id(image))
        if flipped is None:
            flipped = pygame.transform.flip(image, True, False)
            self._flipped_image_cache[id(image)] = flipped
        return flipped

    def draw(
        self, surface, camera_x=0, camera_y=0, zoom=1.0,
        offset_x=0, offset_y=0, alpha=255, color_tint=None,
    ):
        # 카메라 위치를 차감하여 화면용 상대 좌표 계산
        screen_x = (self.rect.x - camera_x) * zoom + offset_x
        screen_y = (self.rect.y - camera_y) * zoom + offset_y
        
        # 화면 좌표 기준 캐릭터 렌더링
        source_image = tint_player_image(self.get_display_image(), color_tint)
        image = source_image if zoom == 1.0 else pygame.transform.scale(
            source_image, (max(1, round(source_image.get_width() * zoom)), max(1, round(source_image.get_height() * zoom)))
        )
        if alpha < 255:
            image = image.copy()
            image.set_alpha(alpha)
        surface.blit(image, (screen_x, screen_y))
        
