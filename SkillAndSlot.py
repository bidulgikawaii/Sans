import math
import random

import pygame
from FontAssets import get_game_font
from Settings import key_label, settings
from Config import (
    SHIELD_HP, SHIELD_DURATION_MS, STUN_COOLDOWN_MS, STUN_DURATION_MS,
    REVERSE_SKILL_NAME, REVERSE_DURATION_MS, REVERSE_COOLDOWN_MS,
    BOMB_DAMAGE, BOMB_RADIUS, MINE_DAMAGE, MINE_BLAST_RADIUS,
    MINE_TRIGGER_DELAY_MS,
    QUICK_SLOT_SIZE,
    QUICK_SLOT_GAP_X,
    QUICK_SLOT_START_X,
    QUICK_SLOT_Y,
    FLAGDOWN_PICK_DURATION_MS,
    FLAGDOWN_SKILL_NAMES,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
    SKILL_ICON_SIZE,
    INVENTORY_ITEM_COLUMNS,
    INVENTORY_SIZE,
    INVENTORY_X,
    INVENTORY_Y,
    INVENTORY_ITEM_ALPHA,
    SKILL_PANEL_SIZE,
    SKILL_PANEL_X,
    SKILL_PANEL_Y,
    SKILL_ICON_START_X,
    SKILL_ICON_START_Y,
    SKILL_ICON_GAP_X,
    SKILL_ICON_GAP_Y,
)

# 보유 스킬 목록과 실제 사용 슬롯을 별도로 관리해, 인벤토리 보유만으로 스킬이 발동하지 않게 합니다.

class SkillUIState:
    """스킬 UI가 공유하는 선택 상태와 렌더링 자산을 보관합니다."""

    def __init__(self):
        self.image_loader = None
        self.font = None
        self.small_font = None
        self.quick_slot_image = None
        self.skill_slot_image = None
        self.skill_panel_image = None
        self.selected_skill = None


_ui_state = SkillUIState()

def set_image_loader(loader):
    _ui_state.image_loader = loader

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
DARK_GRAY = (70, 70, 70)
RED = (255, 100, 100)
BLUE = (100, 100, 255)
YELLOW = (255, 255, 100)
def get_font():
    if _ui_state.font is None:
        _ui_state.font = get_game_font(14)
    return _ui_state.font


def get_small_font():
    if _ui_state.small_font is None:
        _ui_state.small_font = get_game_font(12)
    return _ui_state.small_font


def set_ui_assets(skill_window_image, quick_slot_image):
    _ui_state.skill_panel_image = pygame.transform.smoothscale(skill_window_image, SKILL_PANEL_SIZE)
    _ui_state.quick_slot_image = pygame.transform.smoothscale(quick_slot_image, (QUICK_SLOT_SIZE, QUICK_SLOT_SIZE))
    _ui_state.skill_slot_image = pygame.transform.smoothscale(quick_slot_image, (SKILL_ICON_SIZE, SKILL_ICON_SIZE))


class Skill:
    def __init__(self, name, color, msg, power=10, ability=""):
        self.name = name
        self.color = color
        self.Power = power
        self.Ability = ability
        self.msg = msg

    def Atk(self):
        return self.msg

    def get_info(self):
        return f"{self.name} | 공격력: {self.Power} | 능력: {self.Ability}"


SKILL_BOOK = {
    "폭탄받아라!": Skill("폭탄받아라!", RED, "폭탄을 던졌습니다!", BOMB_DAMAGE, f"폭발 반경 {BOMB_RADIUS}, 피해 {BOMB_DAMAGE}"),
    "매의 눈": Skill("매의 눈", (120, 220, 255), "최대 거리까지 시야가 넓어집니다!", 0, "3초간 360도 최대 사거리 시야로 플레이어 확인"),
    "와드": Skill("와드", (120, 240, 255), "와드를 설치했습니다!", 0, "설치한 위치의 시야를 밝힘"),
    "영혼탄환": Skill("영혼탄환", (125, 225, 255), "조준한 방향으로 영혼탄환을 발사합니다. 적중 위치에 분신을 소환합니다.", 25, "영혼탄환 적중 위치에 체력 100 분신을 소환. 분신 피격 피해를 30% 연결된 적에게 전달"),
    "그랩": Skill("그랩", (255, 190, 85), "조준한 방향으로 갈고리를 발사해 처음 맞은 적을 끌어옵니다.", 0, "투사체 적중 시 적을 시전자 앞으로 끌어옴. 재사용 대기시간 20초"),
    REVERSE_SKILL_NAME: Skill(
        REVERSE_SKILL_NAME, (255, 112, 213), "반전탄 발사!", 0,
        f"처음 맞은 적의 이동 방향을 {REVERSE_DURATION_MS / 1000:g}초간 반전. 재사용 {REVERSE_COOLDOWN_MS / 1000:g}초",
    ),
   
    "보호막": Skill(
        "보호막",
        (100, 255, 180),
        "쉴드 발동!",
        0,
        f"체력 {SHIELD_HP}의 보호막을 {SHIELD_DURATION_MS / 1000:g}초 동안 생성",
    ),
    "은신": Skill("은신", (190, 190, 220), "몸을 숨깁니다!", 0, "4.5초간 적에게 완전히 보이지 않음, 공격시 효과 해제"),
    "텔포": Skill("텔포", (180, 255, 180), "일반전: 석상을 설치해 이동합니다. 데스매치: 벽을 통과해 조준 지점으로 즉시 이동합니다.", 0, "일반전은 설치/재사용, 데스매치는 벽을 통과하는 지정 위치 순간이동"),
    "기절탄": Skill("기절탄", (255, 245, 180), f"맞은 플레이어를 {STUN_DURATION_MS / 1000:g}초 동안 기절시킵니다.", 10, f"청록색 전기 탄환, 적중 시 {STUN_DURATION_MS / 1000:g}초 스턴. 재사용 {STUN_COOLDOWN_MS / 1000:g}초"),
    "자폭": Skill("자폭", (255, 105, 75), "짧은 신관 후 넓은 범위에 큰 피해를 주고 자신도 사망합니다.", 180, "1초 후 반경 420 범위에 180 피해를 주며 자신은 반드시 사망"),
    "지뢰": Skill("지뢰", (235, 190, 105), f"작은 지뢰를 설치합니다. 적이 밟으면 {MINE_TRIGGER_DELAY_MS / 1000:g}초 후 폭발해 주변 반경 {MINE_BLAST_RADIUS} 안에 피해를 줍니다.", MINE_DAMAGE, f"폭발 반경 {MINE_BLAST_RADIUS}, 피해 {MINE_DAMAGE}"),
    "플레어건": Skill("플레어건", (255, 155, 75), "지정한 위치에 보급품을 부르는 플레어를 한 번 발사합니다.", 0, "사용하면 사라지는 일회성 보급 호출"),
}

# 현재 보유 중인 스킬입니다. 도감(SKILL_BOOK)과 달리 실제 획득 목록만 표시합니다.
owned_skills = set()


class SkillWindowItem:
    def __init__(self, x, y, skill_name, is_owned=False):
        self.rect = pygame.Rect(x, y, SKILL_ICON_SIZE, SKILL_ICON_SIZE)
        self.skill_name = skill_name
        self.is_owned = is_owned
        self.is_hovering = False
        self.is_selected = False
        self._icon_surface = None
        self._hover_progress = 0.0
        self._hover_updated_at = pygame.time.get_ticks()
        self._selection_progress = 0.0
        self._selection_glow = pygame.Surface(
            (self.rect.width + 16, self.rect.height + 16), pygame.SRCALPHA
        )

    def update(self, mouse_pos):
        self.is_hovering = self.rect.collidepoint(mouse_pos)
        now = pygame.time.get_ticks()
        elapsed = min(50, max(0, now - self._hover_updated_at))
        self._hover_updated_at = now
        target = 1.0 if self.is_hovering and self.is_owned else 0.0
        self._hover_progress += (target - self._hover_progress) * min(
            1.0, elapsed / 90
        )
        selected = self.skill_name == _ui_state.selected_skill
        selection_target = 1.0 if selected else 0.0
        self._selection_progress += (
            selection_target - self._selection_progress
        ) * min(1.0, elapsed / 110)

    def draw(self, surface):
        skill = SKILL_BOOK[self.skill_name]
        self.is_selected = self.skill_name == _ui_state.selected_skill
        hover = self._hover_progress
        selected = self._selection_progress
        if selected > 0.01:
            pulse = 0.72 + 0.28 * (
                0.5 + 0.5 * math.sin(pygame.time.get_ticks() / 170)
            )
            glow_alpha = round(95 * selected * pulse)
            self._selection_glow.fill((0, 0, 0, 0))
            glow_rect = self._selection_glow.get_rect()
            pygame.draw.circle(
                self._selection_glow,
                (255, 190, 65, glow_alpha // 2),
                glow_rect.center,
                min(glow_rect.width, glow_rect.height) // 2 - 1,
                width=5,
            )
            surface.blit(
                self._selection_glow,
                self._selection_glow.get_rect(center=self.rect.center),
            )
        border_color = (
            (255, 220, 100)
            if self.is_selected
            else tuple(round(channel * hover) for channel in (255, 235, 125))
            if hover
            else BLACK
        )
        border_width = 2 + round(2 * hover) if hover else 2
        if self._icon_surface is None:
            icon_surface = pygame.Surface(self.rect.size, pygame.SRCALPHA)
            if _ui_state.skill_slot_image:
                icon_surface.blit(_ui_state.skill_slot_image, (0, 0))
            else:
                pygame.draw.rect(icon_surface, skill.color, icon_surface.get_rect(), border_radius=5)
            skill_icon = (
                _ui_state.image_loader.GetSkillIcon(self.skill_name)
                if _ui_state.image_loader
                else None
            )
            if skill_icon:
                icon_surface.blit(skill_icon, (0, 0))
            else:
                pygame.draw.rect(icon_surface, skill.color, icon_surface.get_rect().inflate(-12, -12), border_radius=4)
                text = get_font().render(skill.name[:2], True, BLACK)
                icon_surface.blit(text, text.get_rect(center=icon_surface.get_rect().center))
            self._icon_surface = icon_surface
        self._icon_surface.set_alpha(255 if self.is_owned else INVENTORY_ITEM_ALPHA)
        if selected > 0.01:
            icon_size = round(self.rect.width * (1 + 0.1 * selected))
            selected_icon = pygame.transform.smoothscale(
                self._icon_surface, (icon_size, icon_size)
            )
            surface.blit(selected_icon, selected_icon.get_rect(center=self.rect.center))
        else:
            surface.blit(self._icon_surface, self.rect)

        selected_border_width = border_width + round(2 * selected)
        pygame.draw.rect(
            surface,
            border_color,
            self.rect.inflate(round(4 * selected), round(4 * selected)),
            selected_border_width,
            border_radius=5,
        )


class QuickSlot:
    def __init__(self, x, y, key_name):
        self.rect = pygame.Rect(x, y, QUICK_SLOT_SIZE, QUICK_SLOT_SIZE)
        self.key_name = key_name
        self.assigned_skill = None
        self.is_hovering = False
        self._hover_progress = 0.0
        self._hover_updated_at = pygame.time.get_ticks()
        self.equip_particles = []

    def update(self, mouse_pos):
        self.is_hovering = self.rect.collidepoint(mouse_pos)
        now = pygame.time.get_ticks()
        elapsed = min(50, max(0, now - self._hover_updated_at))
        self._hover_updated_at = now
        target = 1.0 if self.is_hovering else 0.0
        self._hover_progress += (target - self._hover_progress) * min(
            1.0, elapsed / 90
        )

    def draw(self, surface):
        hover = self._hover_progress
        border_color = tuple(
            round(base + (highlight - base) * hover)
            for base, highlight in zip(WHITE, (255, 240, 130))
        )
        border_width = 2 + round(2 * hover)
        if _ui_state.quick_slot_image:
            surface.blit(_ui_state.quick_slot_image, self.rect)
        else:
            pygame.draw.rect(surface, DARK_GRAY, self.rect, border_radius=5)

        content_rect = self.rect.inflate(-12, -12)
        if self.assigned_skill:
            skill = SKILL_BOOK[self.assigned_skill]
            
            # 스킬 아이콘 이미지가 있으면 표시
            if _ui_state.image_loader:
                skill_icon = _ui_state.image_loader.GetSkillIcon(self.assigned_skill)
                if skill_icon:
                    # 스킬 아이콘을 퀵슬롯의 정중앙에 배치합니다.
                    icon_rect = skill_icon.get_rect(center=self.rect.center)
                    surface.blit(skill_icon, icon_rect)
                else:
                    pygame.draw.rect(surface, skill.color, content_rect, border_radius=4)
                    text = get_font().render(skill.name[:2], True, BLACK)
                    surface.blit(text, text.get_rect(center=(self.rect.centerx, self.rect.centery + 5)))
                    power_text = get_small_font().render(f"P:{skill.Power}", True, BLACK)
                    surface.blit(power_text, (self.rect.x + 5, self.rect.bottom - 20))
            else:
                pygame.draw.rect(surface, skill.color, content_rect, border_radius=4)
                text = get_font().render(skill.name[:2], True, BLACK)
                surface.blit(text, text.get_rect(center=(self.rect.centerx, self.rect.centery + 5)))
                power_text = get_small_font().render(f"P:{skill.Power}", True, BLACK)
                surface.blit(power_text, (self.rect.x + 5, self.rect.bottom - 20))
        else:
            text = get_font().render("EMPTY", True, (150, 150, 150))
            surface.blit(text, text.get_rect(center=self.rect.center))

        pygame.draw.rect(surface, border_color, self.rect, border_width, border_radius=5)
        key_text = get_font().render(key_label(f"slot_{self.key_name.lower()}"), True, border_color)
        surface.blit(key_text, (self.rect.x + 8, self.rect.y + 5))
        self._draw_equip_particles(surface)

    def emit_equip_particles(self, color):
        """장착 순간 슬롯 중심에서 UI 공간 파티클을 방사합니다."""
        now = pygame.time.get_ticks()
        center_x, center_y = self.rect.center
        self.equip_particles = []
        for _ in range(20):
            angle = random.uniform(0, math.tau)
            speed = random.uniform(45, 115)
            self.equip_particles.append({
                "x": center_x,
                "y": center_y,
                "vx": math.cos(angle) * speed,
                "vy": math.sin(angle) * speed,
                "started_at": now,
                "lifetime": random.randint(420, 720),
                "size": random.randint(2, 5),
                "color": color,
            })

    def _draw_equip_particles(self, surface):
        now = pygame.time.get_ticks()
        alive_particles = []
        for particle in self.equip_particles:
            age = now - particle["started_at"]
            if age >= particle["lifetime"]:
                continue
            progress = age / particle["lifetime"]
            x = particle["x"] + particle["vx"] * age / 1000
            y = particle["y"] + particle["vy"] * age / 1000
            radius = max(1, round(particle["size"] * (1 - progress)))
            pygame.draw.circle(surface, particle["color"][:3], (round(x), round(y)), radius)
            alive_particles.append(particle)
        self.equip_particles = alive_particles


def add_skill_to_inventory(skill_name):
    """새 스킬을 중복 없이 인벤토리에 추가하고 추가 여부를 반환합니다."""
    if skill_name not in SKILL_BOOK or skill_name == "텔포" or skill_name in owned_skills:
        return False
    owned_skills.add(skill_name)
    refresh_skill_inventory()
    return True


def remove_skill_from_inventory(skill_name):
    """소모형 스킬을 보유 목록과 장착 슬롯에서 함께 제거합니다."""
    if skill_name not in owned_skills:
        return False
    owned_skills.remove(skill_name)
    for slot in quick_slots:
        if slot.assigned_skill == skill_name:
            slot.assigned_skill = None
    refresh_skill_inventory()
    return True


def refresh_skill_inventory():
    """보유 스킬 목록을 화면에 표시할 아이콘으로 다시 만듭니다."""
    if _ui_state.selected_skill not in owned_skills:
        _ui_state.selected_skill = None
    inventory_items.clear()
    item_width = SKILL_ICON_SIZE + SKILL_ICON_GAP_X
    item_height = SKILL_ICON_SIZE + SKILL_ICON_GAP_Y

    visible_skills = (
        [name for name in SKILL_BOOK if name in owned_skills and name != "텔포"]
        if settings["owned_skills_only"]
        else [name for name in SKILL_BOOK if name != "텔포"]
    )
    for index, skill_name in enumerate(visible_skills):
        row, column = divmod(index, INVENTORY_ITEM_COLUMNS)
        inventory_items.append(
            SkillWindowItem(
                SKILL_ICON_START_X + column * item_width,
                SKILL_ICON_START_Y + row * item_height,
                skill_name,
                skill_name in owned_skills,
            )
        )


inventory_items = []
refresh_skill_inventory()
quick_slots = [
    QuickSlot(
        QUICK_SLOT_START_X + index * (QUICK_SLOT_SIZE + QUICK_SLOT_GAP_X),
        QUICK_SLOT_Y,
        key_name,
    )
    for index, key_name in enumerate(("Q", "E", "T"))
]


def assign_skill_to_quick_slot(slot, skill_name):
    """보유 스킬을 지정한 퀵슬롯에 중복 없이 장착합니다."""
    if skill_name not in SKILL_BOOK or skill_name not in owned_skills:
        return False

    duplicate_slot = next(
        (
            other_slot
            for other_slot in quick_slots
            if other_slot is not slot and other_slot.assigned_skill == skill_name
        ),
        None,
    )
    if duplicate_slot:
        previous_skill = slot.assigned_skill
        slot.assigned_skill = skill_name
        duplicate_slot.assigned_skill = previous_skill
        slot.emit_equip_particles(SKILL_BOOK[skill_name].color)
        if previous_skill in SKILL_BOOK:
            duplicate_slot.emit_equip_particles(SKILL_BOOK[previous_skill].color)
        return True

    # 실제 스킬 장착 상태를 바꾸는 지점입니다.
    slot.assigned_skill = skill_name
    slot.emit_equip_particles(SKILL_BOOK[skill_name].color)
    return True


def select_skill_at(position):
    """클릭한 보유 스킬을 키 지정 대상으로 선택합니다."""
    _ui_state.selected_skill = next(
        (
            item.skill_name
            for item in inventory_items
            if item.is_owned and item.rect.collidepoint(position)
        ),
        None,
    )
    return _ui_state.selected_skill


def bind_selected_skill(key_name):
    """선택한 스킬을 Q/E/T 슬롯에 지정합니다."""
    if _ui_state.selected_skill is None:
        return None, False
    slot = next((item for item in quick_slots if item.key_name == key_name), None)
    if slot is None:
        return _ui_state.selected_skill, False
    skill_name = _ui_state.selected_skill
    if assign_skill_to_quick_slot(slot, skill_name):
        _ui_state.selected_skill = None
        return skill_name, True
    return skill_name, False


def clear_selected_skill():
    _ui_state.selected_skill = None


def get_selected_skill():
    return _ui_state.selected_skill


def set_selected_skill(skill_name):
    _ui_state.selected_skill = (
        skill_name
        if skill_name in owned_skills and skill_name in FLAGDOWN_SKILL_NAMES
        else None
    )

mouse_pos = (0, 0)
system_message = "I를 눌러 인벤토리를 열고, 보유 스킬을 선택한 뒤 Q/E/T로 장착하세요."

SKILL_PANEL_RECT = pygame.Rect(SKILL_PANEL_X, SKILL_PANEL_Y, *SKILL_PANEL_SIZE)
def draw_skill_panel(surface):
    if _ui_state.skill_panel_image:
        surface.blit(_ui_state.skill_panel_image, SKILL_PANEL_RECT)
    else:
        pygame.draw.rect(surface, (30, 30, 50), SKILL_PANEL_RECT, border_radius=10)


def flagdown_pick_control_rects(screen_width, screen_height):
    hint_rect = pygame.Rect(0, 0, 1000, 28)
    hint_rect.center = (screen_width // 2, screen_height - 365)
    ready_rect = pygame.Rect(0, 0, 300, 64)
    ready_rect.center = (screen_width // 2, screen_height - 302)
    return hint_rect, ready_rect


def flagdown_weapon_button_rects(screen_width, weapon_ids):
    weapon_ids = tuple(weapon_ids)
    if not weapon_ids:
        return {}
    gap = 12
    button_width = min(
        220,
        max(
            100,
            (screen_width - 96 - gap * (len(weapon_ids) - 1)) // len(weapon_ids),
        ),
    )
    row_width = len(weapon_ids) * button_width + (len(weapon_ids) - 1) * gap
    row_x = (screen_width - row_width) // 2
    return {
        weapon_id: pygame.Rect(
            row_x + index * (button_width + gap),
            158,
            button_width,
            56,
        )
        for index, weapon_id in enumerate(weapon_ids)
    }


def flagdown_skill_card_rects(screen_width, screen_height, skill_names, scroll_y=None):
    columns = min(3, len(skill_names))
    if columns == 0:
        return {}
    card_width, card_height = 220, 118
    gap_x, gap_y = 18, 16
    rows = (len(skill_names) + columns - 1) // columns
    grid_width = columns * card_width + (columns - 1) * gap_x
    left = (screen_width - grid_width) // 2
    viewport = flagdown_skill_viewport_rect(screen_width, screen_height)
    if scroll_y is None:
        scroll_y = getattr(_ui_state, "flagdown_pick_scroll_y", 0)
    top = viewport.top - scroll_y
    return {
        skill_name: pygame.Rect(
            left + (index % columns) * (card_width + gap_x),
            top + (index // columns) * (card_height + gap_y),
            card_width,
            card_height,
        )
        for index, skill_name in enumerate(skill_names)
    }


def flagdown_skill_viewport_rect(screen_width, screen_height):
    viewport_width = 696
    viewport_height = max(300, min(420, screen_height - 660))
    return pygame.Rect(
        (screen_width - viewport_width) // 2,
        240,
        viewport_width,
        viewport_height,
    )


def flagdown_skill_scroll_limits(skill_count, viewport_height):
    card_width, card_height = 220, 118
    gap_y = 16
    rows = (skill_count + 2) // 3
    content_height = rows * card_height + max(0, rows - 1) * gap_y
    return max(0, content_height - viewport_height)


def clamp_flagdown_skill_scroll(scroll_y, skill_count, viewport_height):
    return max(
        0,
        min(max(0, scroll_y), flagdown_skill_scroll_limits(skill_count, viewport_height)),
    )


def flagdown_pick_remaining_ms(started_at, now):
    return max(0, FLAGDOWN_PICK_DURATION_MS - max(0, now - started_at))


def complete_flagdown_loadout(loadout, banned_skills):
    completed = {
        slot_name: skill_name
        for slot_name, skill_name in loadout.items()
        if slot_name in ("Q", "E", "T")
        and skill_name in FLAGDOWN_SKILL_NAMES
        and skill_name not in banned_skills
    }
    if not completed:
        available = [
            skill_name
            for skill_name in FLAGDOWN_SKILL_NAMES
            if skill_name not in banned_skills
        ]
        for slot_name, skill_name in zip(
            ("Q", "E", "T"), random.sample(available, min(3, len(available)))
        ):
            completed[slot_name] = skill_name
        return completed

    remaining = [
        skill_name
        for skill_name in FLAGDOWN_SKILL_NAMES
        if skill_name not in banned_skills and skill_name not in completed.values()
    ]
    for slot_name in ("Q", "E", "T"):
        if slot_name not in completed and remaining:
            completed[slot_name] = remaining.pop(0)
    return completed


def draw_skill_inventory(surface, mouse_pos, is_open):
    # 인벤토리는 I 키로 열었을 때만 화면과 입력을 활성화합니다.
    if not is_open:
        return None
    inventory_rect = pygame.Rect(INVENTORY_X, INVENTORY_Y, *INVENTORY_SIZE)
    pygame.draw.rect(surface, (18, 22, 42), inventory_rect, border_radius=12)
    pygame.draw.rect(surface, (110, 180, 255), inventory_rect, 2, border_radius=12)
    title = get_font().render(
        f"스킬 인벤토리  {len(owned_skills)}/{len(SKILL_BOOK)}",
        True,
        (180, 225, 255),
    )
    surface.blit(title, (inventory_rect.x + 20, inventory_rect.y + 18))
    guide = get_small_font().render("아이콘 선택 후 Q / E / T 키로 장착", True, (190, 205, 225))
    surface.blit(guide, (inventory_rect.x + 20, inventory_rect.y + 42))

    hovered_skill = None
    for item in inventory_items:
        item.update(mouse_pos)
        item.draw(surface)
        if item.is_hovering and item.is_owned:
            hovered_skill = item.skill_name

    return hovered_skill


def draw_skill_tooltip(surface, mouse_pos, skill_name, extra_lines=()):
    if skill_name is None:
        return
    skill = SKILL_BOOK[skill_name]
    font = get_small_font()
    max_text_width = min(340, SCREEN_WIDTH - 40)
    lines = [skill.name, f"공격력  {skill.Power}", skill.Ability, *extra_lines]
    wrapped_lines = []
    for line in lines:
        words = str(line).split()
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if current and font.size(candidate)[0] > max_text_width:
                wrapped_lines.append(current)
                current = word
            else:
                current = candidate
        wrapped_lines.append(current)
    rendered = [
        font.render(line, True, (248, 250, 255) if index == 0 else (202, 215, 230))
        for index, line in enumerate(wrapped_lines)
    ]
    padding = 12
    width = max(text.get_width() for text in rendered) + padding * 2
    height = sum(text.get_height() for text in rendered) + padding * 2 + 4 * max(0, len(rendered) - 1)
    x = min(mouse_pos[0] + 18, SCREEN_WIDTH - width - 10)
    y = min(mouse_pos[1] + 18, SCREEN_HEIGHT - height - 10)
    y = max(10, y)
    rect = pygame.Rect(x, y, width, height)
    shadow = rect.move(3, 4)
    pygame.draw.rect(surface, (0, 0, 0, 150), shadow, border_radius=9)
    pygame.draw.rect(surface, (17, 24, 38), rect, border_radius=9)
    pygame.draw.rect(surface, (*skill.color[:3], 70), rect.inflate(-4, -4), 1, border_radius=7)
    pygame.draw.rect(surface, skill.color, rect, 2, border_radius=9)
    offset = y + padding
    for text in rendered:
        text_rect = text.get_rect(midleft=(x + padding, offset + text.get_height() // 2))
        surface.blit(text, text_rect)
        offset += text.get_height() + 4
