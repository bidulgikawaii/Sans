import pygame
from Config import (
    GAME_MODE_DEATHMATCH,
    GAME_MODE_FLAGDOWN,
    FLAGDOWN_TEAM_SPAWN_TILES,
    MAIN_SCREEN_BACKGROUND_COLOR,
)
from FontAssets import get_game_font
from Settings import MOUSE_SENSITIVITY_MAX, MOUSE_SENSITIVITY_MIN
from GameModes import get_game_mode, get_game_modes
from Settings import KEY_ACTION_LABELS


CREDIT_MEMBERS = (
    ("디렉터 및 기획자", "노현민"),
    ("메인 프로그래머", "정진욱"),
    ("QA 및 아트", "원준혁"),
    ("QA 및 농땡이", "김도현"),
    ("코드 제공 및 테스트", "유현선")
)
CREDIT_THANKS = ("박민우", "송혁규", "홍진원")


def is_space_press(event):
    """대기실과 결과 화면에서 한 번 누른 Space만 처리합니다."""
    if event.type != pygame.KEYDOWN or getattr(event, "repeat", False):
        return False
    if event.key != pygame.K_SPACE and getattr(event, "scancode", None) != pygame.KSCAN_SPACE:
        return False
    if getattr(event, "mod", 0) & pygame.KMOD_ALT:
        # 한/영 전환 등으로 Alt 플래그만 남아 있는 경우를 구분합니다.
        keys = pygame.key.get_pressed()
        return not (keys[pygame.K_LALT] or keys[pygame.K_RALT])
    return True


def lobby_ready_request(status, pending):
    """준비는 인원과 팀 조건이 맞을 때, 취소는 조건이 바뀌어도 전송합니다."""
    if pending is None or status.get("started") or not status.get("accepted"):
        return None
    if pending and not status.get("can_confirm"):
        return None
    return {"type": "lobby_ready", "ready": pending}


def lobby_confirm_prompt(status, pending):
    if status.get("disconnected"):
        return "서버 연결 끊김 · Space로 다시 연결"
    if status.get("started"):
        return "게임 시작 중..."
    if status.get("confirmed"):
        return "확인됨 · Space를 눌러 취소"
    if pending:
        return "준비 예약됨 · Space를 눌러 취소"
    if status.get("can_confirm"):
        return "Space를 눌러 시작 확인"
    return "Space를 눌러 준비 예약"


class MainScreenRenderer:
    """메인 메뉴와 로비 화면의 배치와 그리기를 담당합니다."""

    # 화면 표현과 입력 처리를 분리해, 버튼 영역을 호출부가 상태 전환에 사용합니다.
    def __init__(self, surface, titles, font, screen_size):
        self.surface = surface
        self.titles = titles
        self.font = font
        self.screen_width, self.screen_height = screen_size
        self.background = titles.get("TeamMutant", titles.get("BackG"))
        self._background_scaled = (
            pygame.transform.smoothscale(self.background, screen_size)
            if self.background is not None else None
        )
        self._weapon_previews = {}
        self._credit_text = get_game_font(30).render(
            "By PGM.", True, (190, 200, 220)
        )

    def _draw_background(self, image=False):
        self.surface.fill(MAIN_SCREEN_BACKGROUND_COLOR)
        if image and self._background_scaled is not None:
            self.surface.blit(self._background_scaled, (0, 0))

    def _center_rect(self, image_name, center_y):
        image = self.titles[image_name]
        return image, image.get_rect(center=(self.screen_width // 2, center_y))

    def draw_main(self, weapon_name=None, weapon_image=None):
        self._draw_background(image=True)
        if "TeamMutant" not in self.titles:
            title, title_rect = self._center_rect("TitleText", 210)
            self.surface.blit(title, title_rect)
        menu_y = self.screen_height - 120
        profile, profile_rect = self._center_rect("MainProfile", menu_y)
        self.surface.blit(profile, profile_rect)
        if weapon_name:
            weapon_text = self.font.render(
                f"주무기: {weapon_name}  [1~4 선택]", True, (220, 235, 255)
            )
            max_width = min(520, self.screen_width - 40)
            if weapon_text.get_width() > max_width:
                scaled_height = max(
                    1,
                    round(weapon_text.get_height() * max_width / weapon_text.get_width()),
                )
                weapon_text = pygame.transform.smoothscale(
                    weapon_text, (max_width, scaled_height)
                )
            self.surface.blit(weapon_text, weapon_text.get_rect(center=(310, self.screen_height - 30)))
        if weapon_image is not None:
            cache_key = id(weapon_image)
            preview = self._weapon_previews.get(cache_key)
            if preview is None:
                max_width, max_height = 240, 120
                scale = min(
                    max_width / weapon_image.get_width(),
                    max_height / weapon_image.get_height(),
                )
                preview_size = (
                    max(1, round(weapon_image.get_width() * scale)),
                    max(1, round(weapon_image.get_height() * scale)),
                )
                fitted_image = pygame.transform.smoothscale(
                    weapon_image, preview_size
                )
                preview = pygame.Surface(
                    (max_width, max_height), pygame.SRCALPHA
                )
                preview.blit(
                    fitted_image,
                    fitted_image.get_rect(center=preview.get_rect().center),
                )
                self._weapon_previews[cache_key] = preview
            preview_rect = preview.get_rect(center=(310, menu_y))
            pygame.draw.rect(self.surface, (20, 28, 46), preview_rect.inflate(34, 24), border_radius=10)
            pygame.draw.rect(self.surface, (255, 220, 120), preview_rect.inflate(34, 24), 2, border_radius=10)
            self.surface.blit(preview, preview_rect)
        self.surface.blit(
            self._credit_text,
            self._credit_text.get_rect(center=(self.screen_width // 2, self.screen_height - 24)),
        )
        settings_image = self.titles.get("Setting")
        if settings_image is not None:
            settings_rect = settings_image.get_rect(
                center=(self.screen_width - 220, self.screen_height - 100)
            )
            self.surface.blit(settings_image, settings_rect)
        else:
            settings_rect = pygame.Rect(self.screen_width - 340, self.screen_height - 140, 240, 64)
            pygame.draw.rect(self.surface, (20, 30, 48), settings_rect, border_radius=8)
            pygame.draw.rect(self.surface, (255, 220, 120), settings_rect, 2, border_radius=8)
            settings_text = self.font.render("설정", True, (255, 235, 160))
            self.surface.blit(settings_text, settings_text.get_rect(center=settings_rect.center))
        name_button = pygame.Rect(self.screen_width - 670, self.screen_height - 132, 250, 64)
        pygame.draw.rect(self.surface, (20, 30, 48), name_button, border_radius=8)
        pygame.draw.rect(self.surface, (255, 220, 120), name_button, 2, border_radius=8)
        name_text = self.font.render("이름 바꾸기", True, (255, 235, 160))
        self.surface.blit(name_text, name_text.get_rect(center=name_button.center))
        achievements = self._settings_button(
            "도전과제", (self.screen_width - 165, 70), 250, primary=True
        )
        return {"profile": profile_rect, "name": name_button, "settings": settings_rect,
                "achievements": achievements}

    def _settings_button(self, label, center, width, primary=False):
        rect = pygame.Rect(0, 0, width, 60)
        rect.center = center
        border = (255, 220, 120) if primary else (160, 185, 205)
        color = (255, 235, 160) if primary else (220, 230, 240)
        pygame.draw.rect(self.surface, (20, 30, 48), rect, border_radius=6)
        pygame.draw.rect(self.surface, border, rect, 2, border_radius=6)
        text = self.font.render(label, True, color)
        self.surface.blit(text, text.get_rect(center=rect.center))
        return rect

    def _draw_credits(self):
        scale = min(1.0, (self.screen_height - 48) / 780, (self.screen_width - 48) / 840)
        panel = pygame.Rect(0, 0, round(840 * scale), round(780 * scale))
        panel.center = (self.screen_width // 2, self.screen_height // 2)
        pygame.draw.rect(self.surface, (20, 30, 48), panel, border_radius=12)
        pygame.draw.rect(self.surface, (90, 120, 150), panel, 2, border_radius=12)
        gold = (255, 220, 120)
        white = (240, 245, 255)
        muted = (190, 208, 230)

        def centered(label, size, offset, color, ornament=False):
            text = get_game_font(round(size * scale)).render(label, True, color)
            rect = text.get_rect(center=(panel.centerx, panel.top + round(offset * scale)))
            self.surface.blit(text, rect)
            if ornament:
                for side in (-1, 1):
                    x = panel.centerx + side * (rect.width // 2 + 24)
                    y = rect.centery
                    end = panel.centerx + side * round(310 * scale)
                    pygame.draw.line(self.surface, (150, 130, 85), (x, y), (end, y))
                    pygame.draw.polygon(self.surface, gold, (
                        (x - 5, y), (x, y - 5), (x + 5, y), (x, y + 5),
                    ))

        centered("크레딧", 52, 82, white)
        centered("동아리: PGM", 32, 155, gold, ornament=True)
        role_font = get_game_font(round(30 * scale))
        name_font = get_game_font(round(36 * scale))
        for index, (role, name) in enumerate(CREDIT_MEMBERS):
            y = panel.top + round((245 + index * 70) * scale)
            role_text = role_font.render(role, True, muted)
            name_text = name_font.render(name, True, white)
            self.surface.blit(role_text, role_text.get_rect(midright=(panel.centerx + 20, y)))
            self.surface.blit(name_text, name_text.get_rect(midleft=(panel.centerx + 76, y)))

        centered("Special Thanks to:", 32, 548, gold, ornament=True)
        centered(", ".join(CREDIT_THANKS), 34, 610, white)
        return self._settings_button(
            "돌아가기  [Esc]", (panel.centerx, panel.top + round(706 * scale)), 260, primary=True
        )

    def draw_settings(
        self, settings, key_bindings, waiting_action=None, overlay=False, notice=None,
        credits_open=False,
    ):
        if overlay:
            veil = pygame.Surface(self.surface.get_size(), pygame.SRCALPHA)
            veil.fill((8, 12, 20, 230))
            self.surface.blit(veil, (0, 0))
        elif credits_open:
            self.surface.fill((8, 12, 20))
        else:
            self._draw_background()
        if credits_open:
            return {"credits_back": self._draw_credits()}
        compact = self.screen_height < 1000
        title = self.font.render("설정", True, (255, 235, 150))
        self.surface.blit(title, title.get_rect(center=(self.screen_width // 2, 30 if compact else 105)))
        buttons = {"keys": {}}
        actions = list(key_bindings)
        column_width = min(620, (self.screen_width - 120) // 2)
        column_gap = 36
        total_width = column_width * 2 + column_gap
        first_x = (self.screen_width - total_width) // 2
        first_y = 60 if compact else 165
        row_count = (len(actions) + 1) // 2
        # 하단 옵션과 버튼 공간을 남기고 키 목록의 행 높이를 맞춥니다.
        row_height = min(55, (self.screen_height - first_y - 360) // max(1, row_count))
        key_font = get_game_font(24) if row_height < 46 else self.font
        for index, action in enumerate(actions):
            column, row = divmod(index, row_count)
            rect = pygame.Rect(
                first_x + column * (column_width + column_gap),
                first_y + row * row_height,
                column_width,
                row_height - 1,
            )
            pygame.draw.rect(self.surface, (20, 30, 48), rect, border_radius=6)
            active = action == waiting_action
            border = (255, 220, 120) if active else (90, 120, 150)
            pygame.draw.rect(self.surface, border, rect, 2, border_radius=6)
            label = key_font.render(
                KEY_ACTION_LABELS[action], True, (235, 240, 250)
            )
            key_text = key_font.render(
                "키 입력 대기" if active else pygame.key.name(key_bindings[action]).upper(),
                True,
                (255, 220, 120),
            )
            self.surface.blit(label, label.get_rect(midleft=(rect.x + 18, rect.centery)))
            self.surface.blit(key_text, key_text.get_rect(midright=(rect.right - 18, rect.centery)))
            buttons["keys"][action] = rect

        option_y = first_y + row_count * row_height + 12
        sensitivity_rect = pygame.Rect(first_x, option_y, total_width, 62)
        pygame.draw.rect(self.surface, (20, 30, 48), sensitivity_rect, border_radius=6)
        pygame.draw.rect(self.surface, (90, 120, 150), sensitivity_rect, 2, border_radius=6)
        sensitivity_label = self.font.render(
            f"마우스/시야각 감도  {settings['mouse_sensitivity']:.2f}",
            True,
            (235, 240, 250),
        )
        self.surface.blit(
            sensitivity_label,
            sensitivity_label.get_rect(
                midleft=(sensitivity_rect.x + 18, sensitivity_rect.centery)
            ),
        )
        slider = pygame.Rect(sensitivity_rect.right - 540, sensitivity_rect.y + 27, 500, 8)
        pygame.draw.rect(self.surface, (70, 85, 105), slider, border_radius=4)
        progress = (
            (settings["mouse_sensitivity"] - MOUSE_SENSITIVITY_MIN)
            / (MOUSE_SENSITIVITY_MAX - MOUSE_SENSITIVITY_MIN)
        )
        knob_x = slider.x + round(slider.width * progress)
        pygame.draw.line(self.surface, (255, 220, 120), slider.topleft, (knob_x, slider.centery), 8)
        pygame.draw.circle(self.surface, (255, 235, 170), (knob_x, slider.centery), 12)
        buttons["sensitivity"] = slider.inflate(24, 34)

        option_step = 72 if compact else 82
        volume_rect = pygame.Rect(first_x, option_y + option_step, total_width, 62)
        pygame.draw.rect(self.surface, (20, 30, 48), volume_rect, border_radius=6)
        pygame.draw.rect(self.surface, (90, 120, 150), volume_rect, 2, border_radius=6)
        volume_label = self.font.render(
            f"효과음 음량  {round(settings['sound_volume'] * 100)}%", True, (235, 240, 250)
        )
        self.surface.blit(
            volume_label,
            volume_label.get_rect(midleft=(volume_rect.x + 18, volume_rect.centery)),
        )
        volume_slider = pygame.Rect(volume_rect.right - 420, volume_rect.y + 27, 380, 8)
        pygame.draw.rect(self.surface, (70, 85, 105), volume_slider, border_radius=4)
        volume_knob_x = volume_slider.x + round(volume_slider.width * settings["sound_volume"])
        pygame.draw.line(
            self.surface, (255, 220, 120), volume_slider.topleft,
            (volume_knob_x, volume_slider.centery), 8,
        )
        pygame.draw.circle(self.surface, (255, 235, 170), (volume_knob_x, volume_slider.centery), 12)
        buttons["volume"] = volume_slider.inflate(24, 34)

        toggle_width = (total_width - 42) // 4
        toggle_rect = pygame.Rect(first_x, option_y + 2 * option_step, toggle_width, 62)
        pygame.draw.rect(self.surface, (20, 30, 48), toggle_rect, border_radius=6)
        pygame.draw.rect(self.surface, (90, 120, 150), toggle_rect, 2, border_radius=6)
        toggle_label = self.font.render("보유 스킬만", True, (235, 240, 250))
        self.surface.blit(
            toggle_label,
            toggle_label.get_rect(midleft=(toggle_rect.x + 18, toggle_rect.centery)),
        )
        toggle_value = "켜짐" if settings["owned_skills_only"] else "꺼짐"
        toggle_text = self.font.render(toggle_value, True, (255, 220, 120))
        toggle_button = pygame.Rect(toggle_rect.right - 92, toggle_rect.y + 9, 68, 44)
        pygame.draw.rect(self.surface, (50, 65, 82), toggle_button, border_radius=5)
        self.surface.blit(toggle_text, toggle_text.get_rect(center=toggle_button.center))
        buttons["owned_only"] = toggle_rect

        sound_zones_rect = pygame.Rect(
            first_x + toggle_width + 14, toggle_rect.y, toggle_width, 62
        )
        pygame.draw.rect(self.surface, (20, 30, 48), sound_zones_rect, border_radius=6)
        pygame.draw.rect(self.surface, (90, 120, 150), sound_zones_rect, 2, border_radius=6)
        sound_zones_label = self.font.render("소리 범위", True, (235, 240, 250))
        self.surface.blit(
            sound_zones_label,
            sound_zones_label.get_rect(
                midleft=(sound_zones_rect.x + 18, sound_zones_rect.centery)
            ),
        )
        sound_zones_value = "켜짐" if settings["show_sound_zones"] else "꺼짐"
        sound_zones_text = self.font.render(sound_zones_value, True, (255, 220, 120))
        sound_zones_button = pygame.Rect(
            sound_zones_rect.right - 92, sound_zones_rect.y + 9, 68, 44
        )
        pygame.draw.rect(self.surface, (50, 65, 82), sound_zones_button, border_radius=5)
        self.surface.blit(
            sound_zones_text,
            sound_zones_text.get_rect(center=sound_zones_button.center),
        )
        buttons["sound_zones"] = sound_zones_rect

        aim_ray_rect = pygame.Rect(
            first_x + (toggle_width + 14) * 2, toggle_rect.y, toggle_width, 62
        )
        pygame.draw.rect(self.surface, (20, 30, 48), aim_ray_rect, border_radius=6)
        pygame.draw.rect(self.surface, (90, 120, 150), aim_ray_rect, 2, border_radius=6)
        aim_ray_label = self.font.render("조준선", True, (235, 240, 250))
        self.surface.blit(
            aim_ray_label,
            aim_ray_label.get_rect(
                midleft=(aim_ray_rect.x + 18, aim_ray_rect.centery)
            ),
        )
        aim_ray_value = "켜짐" if settings["show_aim_ray"] else "꺼짐"
        aim_ray_text = self.font.render(aim_ray_value, True, (255, 220, 120))
        aim_ray_button = pygame.Rect(
            aim_ray_rect.right - 92, aim_ray_rect.y + 9, 68, 44
        )
        pygame.draw.rect(self.surface, (50, 65, 82), aim_ray_button, border_radius=5)
        self.surface.blit(aim_ray_text, aim_ray_text.get_rect(center=aim_ray_button.center))
        buttons["aim_ray"] = aim_ray_rect

        music_rect = pygame.Rect(
            first_x + (toggle_width + 14) * 3, toggle_rect.y, toggle_width, 62
        )
        pygame.draw.rect(self.surface, (20, 30, 48), music_rect, border_radius=6)
        pygame.draw.rect(self.surface, (90, 120, 150), music_rect, 2, border_radius=6)
        music_label = self.font.render("배경 음악", True, (235, 240, 250))
        self.surface.blit(
            music_label,
            music_label.get_rect(midleft=(music_rect.x + 18, music_rect.centery)),
        )
        music_value = "켜짐" if settings["music_enabled"] else "꺼짐"
        music_text = self.font.render(music_value, True, (255, 220, 120))
        music_button = pygame.Rect(
            music_rect.right - 92, music_rect.y + 9, 68, 44
        )
        pygame.draw.rect(self.surface, (50, 65, 82), music_button, border_radius=5)
        self.surface.blit(music_text, music_text.get_rect(center=music_button.center))
        buttons["music"] = music_rect

        if waiting_action:
            guide_text = "사용 중인 키는 서로 교환됩니다 · Esc 취소"
        else:
            guide_text = "키 변경 · 감도는 슬라이더/휠 조절 · 효과음 음량 조절"
        guide = self.font.render(guide_text, True, (180, 195, 215))
        self.surface.blit(
            guide,
            guide.get_rect(center=(self.screen_width // 2, toggle_rect.bottom + 34)),
        )
        center_x = self.screen_width // 2
        button_y = self.screen_height - (42 if compact else 70)
        buttons["back"] = self._settings_button(
            "게임으로 돌아가기" if overlay else "돌아가기",
            (center_x, button_y), 290 if overlay else 220, primary=True,
        )
        buttons["reset"] = self._settings_button("기본값 복원", (center_x - 330, button_y), 190)
        buttons["credits"] = self._settings_button("크레딧", (center_x + 330, button_y), 190)
        if notice:
            notice_rect = pygame.Rect(
                0, 0, min(560, self.screen_width - 40), 76
            )
            notice_rect.center = (
                self.screen_width // 2,
                self.screen_height // 2,
            )
            pygame.draw.rect(
                self.surface, (12, 18, 28), notice_rect, border_radius=8
            )
            pygame.draw.rect(
                self.surface, (255, 190, 100), notice_rect, 2, border_radius=8
            )
            notice_text = self.font.render(notice, True, (255, 225, 175))
            self.surface.blit(notice_text, notice_text.get_rect(center=notice_rect.center))
        return buttons

    def draw_mode_select(self):
        self._draw_background()
        modes = get_game_modes()
        button_height = 88
        button_gap = 22
        total_height = len(modes) * button_height + max(0, len(modes) - 1) * button_gap
        first_y = (self.screen_height - total_height) // 2
        buttons = {}
        for index, mode in enumerate(modes):
            button_rect = pygame.Rect(0, 0, min(620, self.screen_width - 80), button_height)
            button_rect.center = (
                self.screen_width // 2,
                first_y + index * (button_height + button_gap) + button_height // 2,
            )
            pygame.draw.rect(self.surface, (22, 34, 52), button_rect, border_radius=8)
            pygame.draw.rect(self.surface, (255, 220, 120), button_rect, 2, border_radius=8)
            mode_text = self.font.render(mode.label, True, (255, 235, 170))
            self.surface.blit(mode_text, mode_text.get_rect(center=button_rect.center))
            buttons[mode.mode_id] = button_rect

        back_image, back_rect = self._center_rect("Exit", self.screen_height - 72)
        self.surface.blit(back_image, back_rect)
        buttons["back"] = back_rect
        return buttons

    def draw_name_input(self, nickname, default_name="플레이어"):
        self._draw_background()
        title = self.font.render("닉네임을 입력하세요", True, (255, 235, 150))
        value = self.font.render(nickname or default_name, True, (240, 245, 255) if nickname else (140, 155, 180))
        guide = self.font.render("Enter: 확인   F2: 랜덤 이름   Esc: 뒤로", True, (190, 205, 225))
        self.surface.blit(title, title.get_rect(center=(self.screen_width // 2, 330)))
        box = pygame.Rect(0, 0, 520, 70)
        box.center = (self.screen_width // 2, 450)
        pygame.draw.rect(self.surface, (20, 30, 48), box, border_radius=8)
        pygame.draw.rect(self.surface, (255, 220, 120), box, 2, border_radius=8)
        self.surface.blit(value, value.get_rect(center=box.center))
        self.surface.blit(guide, guide.get_rect(center=(self.screen_width // 2, 540)))

    def draw_loading(self, lobby_status, selected_game_mode, max_players, pending_ready=False):
        self._draw_background()
        if not isinstance(lobby_status, dict):
            lobby_status = {}
        compact = self.screen_height < 850
        layout = (
            {
                "profile": 58,
                "title": 132,
                "count": 174,
                "ready": 207,
                "confirm": 238,
                "mode": 272,
                "status": 303,
                "host": 333,
                "map_title": 365,
                "map_buttons": 386,
                "team_title": 461,
                "team_top": 484,
            }
            if compact
            else {
                "profile": 150,
                "title": 280,
                "count": 390,
                "ready": 440,
                "confirm": 480,
                "mode": 530,
                "status": 570,
                "host": 605,
                "map_title": 638,
                "map_buttons": 660,
                "team_title": self.screen_height - 343,
                "team_top": self.screen_height - 320,
            }
        )
        profile, profile_rect = self._center_rect("GameStart", layout["profile"])
        self.surface.blit(profile, profile_rect)
        lobby_font = get_game_font(24) if compact else self.font
        title = lobby_font.render("게임 로딩", True, (255, 255, 255))
        self.surface.blit(
            title, title.get_rect(center=(self.screen_width // 2, layout["title"]))
        )
        player_count = lobby_status.get("count", 0)
        player_limit = lobby_status.get("max_players", max_players)
        count_text = lobby_font.render(
            f"플레이어 {player_count} / {player_limit}",
            True,
            (255, 255, 255),
        )
        self.surface.blit(
            count_text,
            count_text.get_rect(center=(self.screen_width // 2, layout["count"])),
        )
        ready_count = lobby_status.get("ready_count", 0)
        ready_text = lobby_font.render(
            f"확인 인원: {ready_count} / {max(1, player_count)}",
            True,
            (180, 235, 255),
        )
        self.surface.blit(
            ready_text,
            ready_text.get_rect(center=(self.screen_width // 2, layout["ready"])),
        )
        confirm_text = lobby_font.render(
            lobby_confirm_prompt(lobby_status, pending_ready),
            True,
            (120, 255, 160) if lobby_status.get("confirmed") or pending_ready else (220, 220, 220),
        )
        self.surface.blit(
            confirm_text,
            confirm_text.get_rect(center=(self.screen_width // 2, layout["confirm"])),
        )
        mode_name = get_game_mode(selected_game_mode).label
        countdown_ms = lobby_status.get("countdown_ms", 0)
        if lobby_status.get("accepted") is False:
            status_name = lobby_status.get("message", "게임이 진행 중이라 참가할 수 없습니다.")
        elif lobby_status.get("started"):
            status_name = "게임 시작 중..."
        elif countdown_ms > 0:
            status_name = f"게임 시작까지 {max(1, (countdown_ms + 999) // 1000)}"
        elif lobby_status.get("all_ready"):
            status_name = "모든 인원이 확인했습니다. 3초 후 시작"
        elif not lobby_status.get("can_confirm"):
            status_name = (
                "모두 팀을 선택하고 양 팀에 한 명 이상 있어야 합니다."
                if selected_game_mode == GAME_MODE_FLAGDOWN
                else f"최소 {get_game_mode(selected_game_mode).min_players}명이 모이면 준비할 수 있습니다."
            )
        elif lobby_status.get("confirmed"):
            status_name = "다른 플레이어의 확인을 기다리는 중입니다."
        else:
            status_name = "모두 확인하면 게임이 시작됩니다."
        mode_text = lobby_font.render(mode_name, True, (255, 220, 120))
        status_text = lobby_font.render(status_name, True, (220, 220, 220))
        self.surface.blit(
            mode_text,
            mode_text.get_rect(center=(self.screen_width // 2, layout["mode"])),
        )
        self.surface.blit(
            status_text,
            status_text.get_rect(center=(self.screen_width // 2, layout["status"])),
        )

        controls = {"maps": {}, "teams": {}}
        host_id = lobby_status.get("host_id")
        players = lobby_status.get("players", ())
        if not isinstance(players, (list, tuple)):
            players = ()
        players = [player for player in players if isinstance(player, dict)]
        host = next(
            (
                player for player in players
                if player.get("id") is not None
                and host_id is not None
                and str(player.get("id")) == str(host_id)
            ),
            None,
        )
        host_name = host.get("name", "미정") if host else "미정"
        if selected_game_mode == GAME_MODE_DEATHMATCH:
            host_label = "데스매치 전장은 무작위로 결정됩니다"
        else:
            host_label = f"방장: {host_name}" + (
                " · 전장 선택 권한 있음"
                if lobby_status.get("is_host")
                else " · 방장이 전장을 선택합니다"
            )
        host_text = lobby_font.render(host_label, True, (255, 220, 120))
        self.surface.blit(
            host_text,
            host_text.get_rect(center=(self.screen_width // 2, layout["host"])),
        )
        if selected_game_mode == GAME_MODE_DEATHMATCH:
            map_title_label = "데스매치 · 무작위 전장"
        elif selected_game_mode == GAME_MODE_FLAGDOWN and lobby_status.get("is_host"):
            map_title_label = "전장 선택 · 방장 전용 1 / 2 / 3 키"
        elif selected_game_mode == GAME_MODE_FLAGDOWN:
            map_title_label = "방장이 전장을 선택합니다"
        else:
            map_title_label = "맵 크기 투표 · 마우스로 선택"
        map_title = get_game_font(22).render(
            map_title_label,
            True,
            (235, 240, 250),
        )
        self.surface.blit(
            map_title,
            map_title.get_rect(center=(self.screen_width // 2, layout["map_title"])),
        )
        options = (
            ()
            if selected_game_mode == GAME_MODE_DEATHMATCH
            else lobby_status.get("map_options", ())
        )
        if not isinstance(options, (list, tuple)):
            options = ()
        options = [option for option in options if isinstance(option, dict)]
        button_gap = 18
        button_width = min(
            260,
            max(1, (self.screen_width - 80 - button_gap * max(0, len(options) - 1))
                // max(1, len(options))),
        )
        total_width = len(options) * button_width + max(0, len(options) - 1) * button_gap
        first_x = (self.screen_width - total_width) // 2
        map_button_height = 54 if compact else 58
        map_font = get_game_font(22 if compact else 26)
        for index, option in enumerate(options):
            rect = pygame.Rect(
                first_x + index * (button_width + button_gap),
                layout["map_buttons"],
                button_width,
                map_button_height,
            )
            selected = option.get("id") == lobby_status.get("selected_map")
            border = (255, 220, 120) if selected else (90, 120, 150)
            card_background = (24, 38, 58) if selected else (20, 32, 50)
            pygame.draw.rect(self.surface, card_background, rect, border_radius=10)
            pygame.draw.rect(self.surface, border, rect, 2, border_radius=10)
            if selected_game_mode == GAME_MODE_FLAGDOWN:
                key_badge = pygame.Rect(rect.x + 10, rect.y + 10, 34, 34)
                pygame.draw.rect(
                    self.surface,
                    (255, 220, 120) if selected else (75, 95, 118),
                    key_badge,
                    border_radius=8,
                )
                key_text = get_game_font(20).render(
                    str(index + 1),
                    True,
                    (25, 35, 48) if selected else (225, 235, 245),
                )
                self.surface.blit(
                    key_text,
                    key_text.get_rect(center=key_badge.center),
                )
                status_text = "선택됨" if selected else "대기"
                label = map_font.render(
                    f"{option.get('label', '맵')}  ·  {status_text}",
                    True,
                    (255, 235, 170) if selected else (225, 235, 245),
                )
            else:
                vote_marker = " · 내 투표" if option.get("id") == lobby_status.get("map_vote") else ""
                label = map_font.render(
                    f"{index + 1}. {option.get('label', '맵')}  {option.get('votes', 0)}표{vote_marker}",
                    True,
                    (255, 235, 170) if selected else (225, 235, 245),
                )
            self.surface.blit(label, label.get_rect(center=rect.center))
            if (
                selected_game_mode != GAME_MODE_FLAGDOWN
                or lobby_status.get("is_host", False)
            ):
                controls["maps"][option.get("id")] = rect

        if selected_game_mode == GAME_MODE_FLAGDOWN:
            own_team = lobby_status.get("team_id")
            team_title = get_game_font(20 if compact else 24).render(
                "팀 선택 · 버튼을 눌러 참가, 현재 팀 재클릭 시 대기열 이동",
                True,
                (235, 240, 250),
            )
            self.surface.blit(
                team_title,
                team_title.get_rect(center=(self.screen_width // 2, layout["team_title"])),
            )
            team_gap = 16
            side_margin = min(80, max(24, self.screen_width // 12))
            team_width = min(
                460,
                max(1, (self.screen_width - side_margin * 2 - team_gap * 2) // 3),
            )
            team_total = team_width * 3 + team_gap * 2
            team_start_x = (self.screen_width - team_total) // 2
            team_top = layout["team_top"]
            team_bottom_margin = 18 if compact else 22
            team_height = max(120, self.screen_height - team_top - team_bottom_margin)
            heading_font = get_game_font(22 if compact else 28)
            action_font = get_game_font(18 if compact else 22)
            roster_font = get_game_font(16 if compact else 21)
            action_height = 32 if compact else 40
            roster_top = team_top + (76 if compact else 92)
            row_step = 21 if compact else 28
            roster_columns = (
                (1, "홍팀", (255, 110, 125)),
                (None, "대기 인원", (205, 215, 230)),
                (0, "청팀", (90, 180, 255)),
            )
            team_players = {
                team_id: [
                    player for player in players
                    if player.get("team_id") == team_id
                ]
                for team_id, _, _ in roster_columns
            }
            own_player_id = lobby_status.get("player_id")
            panel_background = (14, 24, 39)
            row_background = (22, 34, 51)
            for column, (team_id, heading, color) in enumerate(roster_columns):
                panel = pygame.Rect(
                    team_start_x + column * (team_width + team_gap),
                    team_top,
                    team_width,
                    team_height,
                )
                selected = own_team == team_id
                border_color = color if selected else (55, 75, 99)
                pygame.draw.rect(
                    self.surface, panel_background, panel, border_radius=12
                )
                pygame.draw.rect(
                    self.surface,
                    border_color,
                    panel,
                    3 if selected else 1,
                    border_radius=12,
                )
                accent = pygame.Rect(panel.x + 1, panel.y + 1, panel.width - 2, 5)
                pygame.draw.rect(
                    self.surface, color, accent, border_top_left_radius=10,
                    border_top_right_radius=10,
                )
                group = team_players[team_id]
                heading_surface = heading_font.render(heading, True, color)
                self.surface.blit(
                    heading_surface,
                    heading_surface.get_rect(
                        midleft=(panel.x + 16, panel.y + (25 if compact else 30))
                    ),
                )
                capacity = (
                    len(FLAGDOWN_TEAM_SPAWN_TILES[team_id])
                    if team_id in FLAGDOWN_TEAM_SPAWN_TILES
                    else None
                )
                count_label = (
                    f"{len(group)}명" if capacity is None
                    else f"{len(group)} / {capacity}명"
                )
                count_surface = get_game_font(18).render(
                    count_label, True, (175, 190, 210)
                )
                self.surface.blit(
                    count_surface,
                    count_surface.get_rect(
                        midright=(panel.right - 14, panel.y + (25 if compact else 30))
                    ),
                )
                action_rect = pygame.Rect(
                    panel.x + 12,
                    panel.y + (39 if compact else 46),
                    panel.width - 24,
                    action_height,
                )
                is_current_team = own_team == team_id
                is_full = (
                    team_id in FLAGDOWN_TEAM_SPAWN_TILES
                    and len(group) >= capacity
                    and not is_current_team
                )
                if team_id is None:
                    action_label = "현재 대기 중" if is_current_team else "대기열로 이동"
                elif is_full:
                    action_label = "정원 초과"
                elif is_current_team:
                    action_label = "현재 팀 · 클릭해 대기열로 이동"
                else:
                    action_label = "참가하기"
                hovered = action_rect.collidepoint(pygame.mouse.get_pos())
                button_color = (
                    (34, 50, 70) if is_full else
                    (48, 76, 104) if hovered else (29, 45, 64)
                )
                pygame.draw.rect(
                    self.surface, button_color, action_rect, border_radius=7
                )
                pygame.draw.rect(
                    self.surface,
                    color if not is_full else (75, 88, 104),
                    action_rect,
                    2,
                    border_radius=7,
                )
                action_surface = action_font.render(
                    action_label,
                    True,
                    (135, 150, 170) if is_full else (235, 242, 250),
                )
                self.surface.blit(
                    action_surface, action_surface.get_rect(center=action_rect.center)
                )
                controls["teams"][team_id] = action_rect
                visible_players = group[:12] if team_id is None else group[:6]
                for row, player in enumerate(visible_players):
                    if team_id is None:
                        player_column, row_index = divmod(row, 6)
                        row_width = (panel.width - 30) // 2
                        row_x = (
                            panel.x + 10 + player_column * (row_width + 10)
                        )
                    else:
                        row_index = row
                        row_width = panel.width - 20
                        row_x = panel.x + 10
                    row_rect = pygame.Rect(
                        row_x,
                        roster_top + row_index * row_step,
                        row_width,
                        row_step - 2,
                    )
                    if row % 2 == 0:
                        pygame.draw.rect(
                            self.surface,
                            row_background,
                            row_rect,
                            border_radius=4,
                        )
                    player_id = player.get("id")
                    is_self = (
                        own_player_id is not None
                        and player_id is not None
                        and str(own_player_id) == str(player_id)
                    )
                    player_name = str(player.get("name") or "플레이어").strip()
                    is_host = (
                        host_id is not None
                        and player_id is not None
                        and str(host_id) == str(player_id)
                    )
                    prefix = "★ " if is_host else "▶ " if is_self else ""
                    suffix = " (나)" if is_self else ""
                    name_text = prefix + player_name + suffix
                    name_max_width = max(20, row_rect.width - 76)
                    while player_name and roster_font.size(name_text)[0] > name_max_width:
                        player_name = player_name[:-1]
                        name_text = prefix + player_name.rstrip() + "…" + suffix
                    if roster_font.size(name_text)[0] > name_max_width:
                        name_text = "…"
                    name_surface = roster_font.render(
                        name_text, True, (255, 235, 175) if is_self else color
                    )
                    self.surface.blit(
                        name_surface,
                        name_surface.get_rect(midleft=(row_rect.x + 7, row_rect.centery)),
                    )
                    ready = bool(player.get("confirmed", False))
                    status_color = (100, 235, 150) if ready else (145, 160, 180)
                    pygame.draw.circle(
                        self.surface,
                        status_color,
                        (row_rect.right - 48, row_rect.centery),
                        4,
                    )
                    status_surface = get_game_font(15).render(
                        "확정" if ready else "대기", True, status_color
                    )
                    self.surface.blit(
                        status_surface,
                        status_surface.get_rect(midright=(row_rect.right - 7, row_rect.centery)),
                    )
                if not group:
                    empty_surface = get_game_font(18).render(
                        "아직 인원이 없습니다",
                        True,
                        (125, 145, 170),
                    )
                    self.surface.blit(
                        empty_surface,
                        empty_surface.get_rect(
                            center=(panel.centerx, roster_top + row_step // 2)
                        ),
                    )
        return controls
