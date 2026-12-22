from functools import lru_cache

import pygame
import time
from Config import *
from ImageLoad import *
import math
from TileGenerator import *
from Bullet import *
import Tool
import random
import NetworkProtocol as protocol
from AdminPanel import AdminPanel
from SpawnTiles import fixed_spawn_tiles
from PlayerClass import Player, black_hole_pull
from ReverseMovement import ReverseRound
from HookMechanics import GrabHook, draw_mana_drain_beam
from Tool_Cordinate import *
from SkillAndSlot import *
from Weapon import (
    MELEE_WEAPON_IDS,
    SPECIAL_CRATE_WEAPONS,
    SpecialWeaponCrate,
    DEFAULT_PRIMARY_WEAPON_ID,
    PRIMARY_WEAPON_IDS,
    WeaponState,
    WEAPONS,
    next_special_weapon_id,
)
from Effects import ParticleSystem
from DamageDirection import DamageIndicators
from MineMechanics import (
    mine_blast_contains,
    mine_is_due_to_detonate,
    mine_visible_to_player,
    trigger_mine,
)
from FontAssets import get_game_font
from MainScreen import MainScreenRenderer, is_space_press, lobby_ready_request
from AchievementView import AchievementView, profile_for
from Settings import (
    MOUSE_SENSITIVITY_MAX,
    MOUSE_SENSITIVITY_MIN,
    rebind_key,
    get_key,
    key_label,
    key_bindings,
    reset_settings,
    save_settings,
    settings,
)
from PracticeView import PracticeView
from MiniMap import MiniMap
from SpectatorMode import SpectatorMode
from GameRendering import (
    WEAPON_DISPLAY_WORLD_SIZE,
    create_bat_launch,
    get_bat_launch_frame,
    held_weapon_display_size,
    draw_ammo_status,
    draw_health_bar,
    draw_animated_countdown,
    draw_game_start_cinematic,
    draw_death_overlay,
    HealthBarAnimation,
    draw_local_aim_ray,
    draw_player_hitboxes,
    draw_damage_numbers,
    draw_supply_drop,
    draw_quick_slot_cooldowns,
    draw_cooldown_indicator,
    draw_visibility_geometry,
    draw_visibility_layers,
    flagdown_gauge_rect,
    flagdown_result_remaining_ms,
    flagdown_result_messages,
    draw_map_boundary_shadows,
    draw_hawk_eye_marker,
    draw_team_marker,
    draw_ward,
    draw_linked_clone,
    draw_kill_feed,
    draw_skill_range,
    draw_stun_bolt,
    draw_reverse_shot,
    draw_reverse_effect,
    draw_reverse_hud,
    draw_stun_effect,
    draw_sound_range_mesh,
    tint_player_image,
    smooth_player_position,
    rotate_then_scale,
)
from GameAudio import (
    WEAPON_FIRE_SOUND_SEQUENCES,
    WEAPON_RELOAD_SOUND_IDS,
    play_spatial_weapon_sound,
    load_effect_sound,
    load_weapon_sounds,
    play_effect_sound,
    play_scheduled_effect_sounds,
    play_weapon_sound,
    schedule_effect_sound,
    update_background_music,
    set_effect_volume,
)
from Zone import MagneticZone
from GameModes import get_game_mode, get_game_modes
from CombatMechanics import (
    plasma_beam_intersects_rect,
    spirit_linked_body_damage,
)
from FlareSupply import (
    select_deathmatch_supply_batch,
    select_flare_supply_reward_types,
)
from FlagdownBases import (
    flagdown_base_bounds,
    intersects_enemy_flagdown_base,
)
from FlagdownRewards import flagdown_supply_x_bounds
from FlagdownSkillBanStore import (
    load_flagdown_skill_bans,
    save_flagdown_skill_bans,
)
from GoldenRevolverEffects import (
    AIM_APPROACH_DISTANCE,
    GOLDEN_BULLET_FIRE_INTERVAL_MS,
    GOLDEN_SEQUENCE_DURATION_MS,
    GOLDEN_SUNSET_DURATION_MS,
    create_golden_sunset_overlay,
    golden_camera_focus,
    golden_bullet_path_intersects_rect,
    golden_revolver_sunset_start_for_event,
    golden_target_timing,
)
from WorldEffects import RainWeather, register_weather, world_effects
from Animation import FrameAnimation
from NetworkClient import (
    OfflineClient,
    default_player_name,
    generate_random_player_name,
    network,
    reconnect_to_server,
)

ION_CANNON_SOURCE_RATIO = 0.20


admin_panel = AdminPanel()


_load_network_dict = protocol.load_game_response


def _sync_remote_animation_deadlines(snapshot, now):
    active_player_ids = {str(player_id) for player_id in snapshot}
    for player_id in tuple(remote_melee_attack_deadlines):
        if player_id not in active_player_ids:
            remote_melee_attack_deadlines.pop(player_id, None)
            remote_melee_swing_sounds_played.discard(player_id)
    for player_id, info in snapshot.items():
        info["reverse_until"] = now + info.get("status_effects", {}).get(REVERSE_MOVEMENT, 0)
        player_key = str(player_id)
        attack_weapon_id = info.get("melee_attack_weapon_id")
        remaining_ms = max(0, int(info.get("melee_attack_ms_remaining", 0)))
        if attack_weapon_id in MELEE_WEAPON_IDS and remaining_ms > 0:
            remote_melee_attack_deadlines[player_key] = now + remaining_ms
            if player_key not in remote_melee_swing_sounds_played:
                remote_melee_swing_sounds_played.add(player_key)
                if attack_weapon_id == "knife":
                    play_weapon_sound(weapon_sounds, "sword_swing")
                elif attack_weapon_id == "bat":
                    play_weapon_sound(weapon_sounds, "bat_swing")
        else:
            remote_melee_attack_deadlines.pop(player_key, None)
            remote_melee_swing_sounds_played.discard(player_key)


def _snapshot_events(snapshot, key):
    events = snapshot.get(key, [])
    if not isinstance(events, list) or not all(
        isinstance(event, dict) for event in events
    ):
        raise ValueError(f"서버 스냅샷의 {key} 항목 형식이 올바르지 않습니다.")
    return events


# 클라이언트는 입력과 화면을 조정하고, 경기의 공유 상태는 서버 응답으로 확정합니다.
pygame.init()
pygame.display.set_caption("TEMU")
# Render at 1280x720 and let SDL scale the window surface. The game layout and
# camera use these logical dimensions, reducing the pixels Pygame must draw.
display = pygame.display.set_mode((ScreenX, ScreenY), pygame.SCALED, 32)
clock = pygame.time.Clock()
ScreenState = "NameInputView"
settings_key_waiting = None
key_conflict_notice_until = 0
KEY_CONFLICT_NOTICE_MS = 2000
settings_overlay_open = False
settings_credits_open = False
settings_dragging = None
spectator_mode = SpectatorMode()
match_completed = False
active_world_weather = None
exit_confirm_return_state = "GameView"
selected_game_mode = GAME_MODE_DEATHMATCH
pending_ready = None
local_match = False
main_weapon_id = DEFAULT_PRIMARY_WEAPON_ID
player_name = generate_random_player_name()


def get_map_tile_dimensions(game_mode=None):
    game_mode = game_mode or selected_game_mode
    lobby_status = network.lobby_status
    dimensions = (
        lobby_status.get("map_dimensions")
        if isinstance(lobby_status, dict) and lobby_status.get("mode") == game_mode
        else None
    )
    if (
        isinstance(dimensions, (list, tuple))
        and len(dimensions) == 2
        and all(type(value) is int and value > 0 for value in dimensions)
    ):
        return dimensions
    if game_mode == GAME_MODE_FLAGDOWN:
        return FLAGDOWN_MAP_WIDTH_TILES, FLAGDOWN_MAP_HEIGHT_TILES
    return MAP_WIDTH_TILES, MAP_HEIGHT_TILES


def get_map_world_size():
    map_width, map_height = get_map_tile_dimensions()
    return map_width * TileGene.tile_size, map_height * TileGene.tile_size


# [커스텀 가능] 게임 전체에서 사용할 기본 폰트입니다. 서체와 크기를 여기서 조정합니다.
GuiFont = get_game_font(30)
KillFeedFont = get_game_font(20)
SystemMessageFont = get_game_font(26)
BannerFont = get_game_font(54)
EndCountdownFont = get_game_font(112)
RuneAlertFont = get_game_font(24)
HealingHudFont = get_game_font(16)
_scaled_surface_cache = {}
_flipped_surface_cache = {}
_rotated_surface_cache = {}
_deathmatch_leaderboard_text_cache = {}
_mine_render_surface = None


def _scale_cached(image, size, smooth=True):
    """애니메이션 자산의 같은 크기 변환을 재사용합니다."""
    key = (id(image), size, smooth)
    scaled = _scaled_surface_cache.get(key)
    if scaled is None:
        scaler = pygame.transform.smoothscale if smooth else pygame.transform.scale
        scaled = scaler(image, size)
        if len(_scaled_surface_cache) >= 96:
            _scaled_surface_cache.clear()
        _scaled_surface_cache[key] = scaled
    return scaled


def _flip_cached(image, horizontal=False, vertical=False):
    key = (id(image), horizontal, vertical)
    flipped = _flipped_surface_cache.get(key)
    if flipped is None:
        flipped = pygame.transform.flip(image, horizontal, vertical)
        if len(_flipped_surface_cache) >= 32:
            _flipped_surface_cache.clear()
        _flipped_surface_cache[key] = flipped
    return flipped


def _rotate_cached(image, angle):
    angle = round(angle) % 360
    key = (id(image), angle)
    rotated = _rotated_surface_cache.get(key)
    if rotated is None:
        if len(_rotated_surface_cache) >= 256:
            _rotated_surface_cache.clear()
        rotated = pygame.transform.rotate(image, angle)
        _rotated_surface_cache[key] = rotated
    return rotated


@lru_cache(maxsize=256)
def _hud_text(font, text, color):
    """같은 글꼴·문구·색상의 HUD 텍스트를 재사용합니다."""
    return font.render(text, True, color)


def _draw_deathmatch_leaderboard(surface, scores, players, local_player_id, font, position):
    ranked_players = sorted(
        (
            (
                player_id,
                int(scores.get(player_id, scores.get(str(player_id), player.get("kill_count", 0)))),
                int(player.get("death_count", 0)),
            )
            for player_id, player in players.items()
        ),
        key=lambda item: (-item[1], item[2], str(item[0])),
    )[:MAX_PLAYERS]
    panel_rect = pygame.Rect(
        position[0],
        position[1],
        HP_FRAME_SIZE[0],
        42 + len(ranked_players) * 22,
    )
    pygame.draw.rect(surface, (12, 20, 32), panel_rect, border_radius=8)
    pygame.draw.rect(surface, (90, 125, 150), panel_rect, 1, border_radius=8)

    title_key = ("title", "kills_deaths")
    title = _deathmatch_leaderboard_text_cache.get(title_key)
    if title is None:
        title = font.render("킬 / 사망 순위", True, (255, 235, 160))
        _deathmatch_leaderboard_text_cache[title_key] = title
    surface.blit(title, (panel_rect.left + 12, panel_rect.top + 6))
    row_y = panel_rect.top + 31
    for rank, (player_id, score, deaths) in enumerate(ranked_players, start=1):
        player = players.get(player_id, {})
        player_name = player.get("name", str(player_id)[:8])
        is_local_player = str(player_id) == str(local_player_id)
        text_color = (
            (255, 235, 160) if is_local_player else (240, 240, 240)
        )
        cache_key = (rank, player_name, score, deaths, is_local_player)
        score_text = _deathmatch_leaderboard_text_cache.get(cache_key)
        if score_text is None:
            score_text = font.render(
                f"{rank}. {player_name}: {score}킬 / {deaths}사망", True, text_color
            )
            score_text = pygame.transform.smoothscale(
                score_text,
                (
                    max(1, round(score_text.get_width() * 0.9)),
                    max(1, round(score_text.get_height() * 0.9)),
                ),
            )
            max_width = panel_rect.width - 24
            if score_text.get_width() > max_width:
                scaled_height = max(
                    1,
                    round(score_text.get_height() * max_width / score_text.get_width()),
                )
                score_text = pygame.transform.smoothscale(
                    score_text, (max_width, scaled_height)
                )
            if len(_deathmatch_leaderboard_text_cache) >= 192:
                _deathmatch_leaderboard_text_cache.clear()
            _deathmatch_leaderboard_text_cache[cache_key] = score_text
        surface.blit(score_text, (panel_rect.left + 12, row_y))
        row_y += 22


def _draw_melee_weapon(surface, image, center, angle, zoom, weapon_id=None):
    source_size = max(image.get_width(), image.get_height())
    enlarged_melee = weapon_id in ("knife", "bat")
    melee_scale = {"bat": 1.9, "knife": 1.5}.get(weapon_id, 1.0)
    display_world_size = WEAPON_DISPLAY_WORLD_SIZE * melee_scale
    max_display_scale = {"bat": 0.95, "knife": 0.75}.get(
        weapon_id, 0.55
    )
    display_scale = min(max_display_scale, display_world_size / max(1, source_size))
    display_size = (
        max(1, round(
            image.get_width()
            * zoom
            * display_scale
            * (1.25 if enlarged_melee else 1.0)
        )),
        max(1, round(
            image.get_height()
            * zoom
            * display_scale
            * (1.25 if enlarged_melee else 1.0)
        )),
    )
    scaled_image = _scale_cached(image, display_size)
    flipped_image = pygame.transform.flip(scaled_image, True, False)
    rotated_image = pygame.transform.rotate(flipped_image, -angle)
    center_x = center[0] - (10 * zoom if enlarged_melee else 0)
    surface.blit(
        rotated_image,
        rotated_image.get_rect(center=(round(center_x), round(center[1]))),
    )


def _draw_golden_fullscreen_effect(surface, now, started_at):
    elapsed = now - started_at
    if (
        started_at <= 0
        or not 0 <= elapsed < GOLDEN_SUNSET_DURATION_MS
    ):
        return

    sunset_overlay = golden_screen_effect_cache.get("sunset_overlay")
    if sunset_overlay is None or sunset_overlay.get_size() != surface.get_size():
        sunset_overlay = create_golden_sunset_overlay(surface.get_size())
        golden_screen_effect_cache["sunset_overlay"] = sunset_overlay
    surface.blit(sunset_overlay, (0, 0))

    if golden_screen_effect_frames:
        frame_index = min(
            len(golden_screen_effect_frames) - 1,
            elapsed * len(golden_screen_effect_frames) // GOLDEN_SUNSET_DURATION_MS,
        )
        if golden_screen_effect_cache["frame_index"] != frame_index:
            frame = golden_screen_effect_frames[frame_index]
            visible_bounds = frame.get_bounding_rect(min_alpha=8)
            if visible_bounds.width and visible_bounds.height:
                visible_frame = frame.subsurface(visible_bounds).copy()
                golden_screen_effect_cache["surface"] = pygame.transform.smoothscale(
                    visible_frame,
                    (1766, 994),
                )
            else:
                golden_screen_effect_cache["surface"] = None
            golden_screen_effect_cache["frame_index"] = frame_index

        fullscreen_frame = golden_screen_effect_cache["surface"]
        if fullscreen_frame is not None:
            surface.blit(
                fullscreen_frame,
                (
                    (surface.get_width() - fullscreen_frame.get_width()) // 2,
                    (surface.get_height() - fullscreen_frame.get_height()) // 2,
                ),
            )

    if golden_sun_frames:
        sun_frame_index = min(
            len(golden_sun_frames) - 1,
            elapsed * len(golden_sun_frames) // GOLDEN_SUNSET_DURATION_MS,
        )
        sun_frame = golden_sun_frames[sun_frame_index]
        sun_rect = sun_frame.get_rect(center=surface.get_rect().center)
        surface.blit(sun_frame, sun_rect)


def get_aim_mouse_position(camera_x=None, camera_y=None):
    """플레이어 화면 중심을 기준으로 감도 배율이 적용된 조준 좌표를 반환합니다."""
    if camera_x is None:
        camera_x = AimCameraPosX
    if camera_y is None:
        camera_y = AimCameraPosY
    mouse_x, mouse_y = pygame.mouse.get_pos()
    player_x, player_y = get_player_screen_center(
        my_player.X,
        my_player.Y,
        IML.Player.get_width(),
        IML.Player.get_height(),
        camera_x,
        camera_y,
        camera_zoom,
    )
    sensitivity = settings["mouse_sensitivity"]
    return (
        round(player_x + (mouse_x - player_x) * sensitivity),
        round(player_y + (mouse_y - player_y) * sensitivity),
    )


def get_mouse_world_position(camera_x=None, camera_y=None):
    """Return the world location under the cursor without aim-sensitivity scaling."""
    if camera_x is None:
        camera_x = CameraPosX
    if camera_y is None:
        camera_y = CameraPosY
    return screen_to_world(
        *pygame.mouse.get_pos(), camera_x, camera_y, camera_zoom
    )


def _stun_shake_offset(now, phase=0):
    tick = now * 0.075 + phase
    return (
        round(math.sin(tick * 3.2) * 9),
        round(math.sin(tick * 5.1) * 3),
    )


def _cached_visibility_polygon(key, center_x, center_y, radius, **options):
    if key[0] == "ward":
        snapped_x, snapped_y = center_x, center_y
        cache_key = (TileGene.map_revision, key, round(center_x / 8), round(center_y / 8))
    else:
        step = 4 if key[0] == "weapon" and key[2] == VISION_CIRCLE else 1
        snapped_x = round(center_x / step) * step
        snapped_y = round(center_y / step) * step
        cache_key = (TileGene.map_revision, key, snapped_x, snapped_y)
    polygon = visibility_polygon_cache.get(cache_key)
    if polygon is None:
        polygon = TileGene.get_visibility_polygon(
            snapped_x,
            snapped_y,
            radius,
            **options,
        )
        if len(visibility_polygon_cache) >= 64:
            visibility_polygon_cache.pop(next(iter(visibility_polygon_cache)))
        visibility_polygon_cache[cache_key] = polygon
    return polygon


def leave_lobby():
    """로비에서 나간 뒤 다음 경기에 사용할 클라이언트 상태를 정리합니다."""
    response = {}
    try:
        network.client.sendall(protocol.dumps({"type": "lobby_leave"}))
        response = _load_network_dict(network.client.recv(NETWORK_BUFFER_SIZE))
        if response.get("type") == "match_cancelled":
            network.lobby_status["message"] = "플레이어가 나가 매치가 취소되었습니다."
    except (
        OSError,
        EOFError,
        TypeError,
        ValueError,
        OverflowError,
    ) as error:
        print(f"로비 나가기 응답 오류: {error}")
        reconnect_to_server()
    if response.get("type") != "match_defeat":
        reset_match_state()
    network.lobby_status = {
        "count": 0,
        "max_players": MAX_PLAYERS,
        "mode": GAME_MODE_NORMAL,
        "started": False,
    }
    network.last_lobby_request_at = 0
    return response


random.seed(network.init_data["seed"])
IML = Imageload()
set_spirit_trial_animations(
    IML.GetSpiritTrialGhostFrames(),
    IML.GetSpiritTrialAuraFrames(),
)
set_black_hole_bullet_frames(IML.GetBlackHoleBulletFrames())
set_golden_revolver_bullet_frames(IML.GetGoldenRevolverBulletFrames())
golden_screen_effect_frames = IML.GetCooldownReadyFrames()
golden_screen_effect_cache = {"frame_index": None, "surface": None}
golden_sun_frames = IML.GetGoldenSunFrames()
marked_for_death_frames = IML.GetMarkedForDeathFrames()
blade_animation = FrameAnimation(
    IML.GetBladeFrames(),
    max(1, MELEE_ATTACK_DURATION_MS // max(1, len(IML.GetBladeFrames()))),
    loop=False,
)
bat_animation = FrameAnimation(
    IML.GetBatFrames(),
    max(1, MELEE_ATTACK_DURATION_MS // max(1, len(IML.GetBatFrames()))),
    loop=False,
)
comet_frames = IML.GetCometFrames()
main_screen = MainScreenRenderer(display, IML.GetTitles(), GuiFont, (ScreenX, ScreenY))
achievement_view = AchievementView()
practice_view = PracticeView(display, GuiFont, ScreenX)
set_ui_assets(IML.SkillWindow, IML.QuickSlot)
set_image_loader(IML)  # SkillAndSlot에 이미지 로더 전달
TileGene = TileGenerator(image_loader=IML)
# [커스텀 가능] 맵 가로/세로 타일 수입니다. 타일 크기와 곱해 전체 월드 크기가 결정됩니다.
TileGene.generate_map(
    *get_map_tile_dimensions(),
    seed_value=network.init_data["seed"],
    game_mode=selected_game_mode,
)
MiniMapFont = get_game_font(18)
MiniMapRenderer = MiniMap(TileGene, MINIMAP_SIZE, MINIMAP_MARGIN, MiniMapFont)
for weather_mode in (GAME_MODE_NORMAL, GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN, GAME_MODE_DEBUG):
    register_weather(weather_mode, RainWeather)
MagneticZoneState = MagneticZone(*get_map_tile_dimensions(), TileGene.tile_size)

# [커스텀 가능] HP 프레임의 화면 표시 크기입니다. 원본 비율을 유지해 한 번만 축소합니다.
HpBarFrame = pygame.transform.smoothscale(IML.HpBar, HP_FRAME_SIZE)

# 🕹️ [Player 클래스 인스턴스 생성 - 랜덤 스폰]
p_w = IML.Player.get_width()
p_h = IML.Player.get_height()

def get_fixed_spawn_tiles():
    return fixed_spawn_tiles(TileGene, selected_game_mode)


spawn_tiles = get_fixed_spawn_tiles()
match_spawn_index = 0
spawn_tile_x, spawn_tile_y = spawn_tiles[match_spawn_index]
spawn_world_x = spawn_tile_x * TileGene.tile_size
spawn_world_y = spawn_tile_y * TileGene.tile_size

my_player = Player(spawn_world_x, spawn_world_y, (p_w, p_h), IML, TileGene)
my_player.image = IML.Player
print(f"플레이어가 ({spawn_tile_x}, {spawn_tile_y}) 타일에 스폰되었습니다.")

training_dummy = None
training_dummy_marked_until = 0
damage_numbers = []
easter_egg_found = False
easter_egg_flash_until = 0


def respawn_training_dummy():
    """연습모드 더미를 플레이어 근처의 이동 가능한 위치에 둡니다."""
    global training_dummy
    practice_reverse.sync_dummy(network.player_id, None, TileGene)
    center_x, center_y = get_player_world_center(
        my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height()
    )
    candidates = ((220, 0), (-220, 0), (0, 220), (0, -220))
    for offset_x, offset_y in candidates:
        dummy_x = center_x + offset_x - IML.Player.get_width() / 2
        dummy_y = center_y + offset_y - IML.Player.get_height() / 2
        dummy_rect = pygame.Rect(round(dummy_x), round(dummy_y), p_w, p_h)
        if not TileGene.check_collision(dummy_rect):
            training_dummy = Player(dummy_x, dummy_y, (p_w, p_h), IML, TileGene)
            training_dummy.image = IML.Player
            training_dummy.MaxHp = TRAINING_DUMMY_MAX_HP
            training_dummy.Hp = TRAINING_DUMMY_MAX_HP
            training_dummy.respawn_at = 0
            training_dummy.stunned_until = 0
            return

CameraPosX = 0
CameraPosY = 0
AimCameraPosX = 0
AimCameraPosY = 0
camera_fov = max(1.0, min(CAMERA_FOV, CAMERA_FOV_MAX))
camera_zoom = 1.0 / camera_fov
lerp = 0.05

Weapon_Angle = 0
vision_angle = 0
Weapon_Pos = (0, 0)
melee_attack_weapon_id = None

running = True
scene_transition_surface = None
scene_transition_started_at = None
SCENE_TRANSITION_DURATION_MS = 260
bullets = []
remote_bullets = []
remote_melee_swing_sounds_played = set()
processed_bullet_events = set()
processed_weapon_effect_event_ids = set()
linked_clones = []
known_linked_clone_ids = set()
pending_spectator_skill_events = []
pending_flagdown_used_skills = []
processed_damage_event_ids = set()
damage_indicators = DamageIndicators()
processed_kill_event_ids = set()
processed_suicide_effect_ids = set()
processed_teleport_effect_ids = set()
bat_launch_animations = {}
teleport_animations = []
skill_cooldowns = {}
practice_reverse = ReverseRound()
reverse_request_id = 0
pending_reverse_shot = None
grab_hook = GrabHook()
grab_hook_id = 0
local_hook_pull_owner_id = None
remote_grab_effects = []
processed_grab_effect_ids = set()
pending_hook_hit_requests = []
pending_hook_launch_requests = []
pending_hook_release_requests = []
grab_last_update_ms = pygame.time.get_ticks()
vision_skill_until = 0
shield_hp = 0
shield_token = 0
shield_until = 0
shield_warning_particle_at = 0
haste_until = 0
stealth_until = 0
stealth_token = 0
wards = []
active_rune_tile = None
rune_alerts = []
heal_token = 0
pending_heal_amount = 0
next_client_bullet_token = 1
debug_mode = False
practice_mode_active = False
active_bombs = []
active_explosions = []
active_black_holes = []
active_plasma_beams = []
active_aim_locks = []
remote_player_render_positions = {}
remote_melee_attack_deadlines = {}
practice_respawn_at = 0
golden_sunset_started_at = 0
active_mines = []
pending_mine_placements = []
pending_mine_removal_requests = []
pending_ward_damage_requests = []
next_mine_request_id = 1
processed_mine_blast_ids = set()
last_processed_flagdown_reward_id = 0
flagdown_round_number = 1
flagdown_phase = "active"
flagdown_series_id = None
flagdown_banned_skills = set()
flagdown_round_used_skills = set()
flagdown_pick_ready = False
flagdown_pick_view_started_at = None
flagdown_pick_drag = None
flagdown_result_view_started_at = None
flagdown_pick_card_hover = {}
flagdown_pick_card_backgrounds = {}
flagdown_pick_scroll_y = 0
flagdown_pick_transition_out_started_at = None
flagdown_pick_fade_surface = None
flagdown_continue_requested = False
flagdown_reward_notice = ""
flagdown_reward_notice_until = 0
flagdown_reward_notice_image = None
flaregun_used = False
knife_attack_until = 0
knife_hitstop_until = 0
knife_hitstop_frame = None
last_hit_sound_at = -HIT_SOUND_COOLDOWN_MS
hurt_flash_started_at = 0
health_bar_animation = HealthBarAnimation()
supply_drops = []
pending_supply_spawn_requests = []
pending_supply_collect_ids = set()
processed_supply_collection_ids = set()
pending_bush_leaf_requests = []
processed_bush_leaf_event_ids = set()
bush_leaf_request_token = 0
next_supply_drop_at = pygame.time.get_ticks() + SUPPLY_DROP_INTERVAL_MS
next_unique_supply_drop_at = pygame.time.get_ticks() + UNIQUE_SUPPLY_INTERVAL_MS
announced_unique_supply_ids = set()
unique_supply_notice = ""
unique_supply_notice_until = 0
bush_entered_at = 0
next_bush_leaf_at = 0
pending_treasure_destroys = []
pending_furniture_destroys = []
pending_hit_events = []
pending_weapon_effect_requests = []
pending_third_weapon_use_requests = []
screen_shake = 0
server_players = {}
kill_feed = []
match_result = None
result_started_at = 0
lobby_notice = ""
lobby_notice_until = 0
game_start_banner_until = 0
game_start_banner_started_at = 0
game_start_banner_duration_ms = 2000
show_hitboxes = True
coordinate_overlay_enabled = False
local_stun_until = 0
zone_elapsed_ms = 0
local_kill_count = 0
match_elapsed_ms = 0
respawn_ms_remaining = 0
particles = ParticleSystem()
last_effect_tick = pygame.time.get_ticks()
# 시야 밖을 검게 덮을 때 재사용하는 투명 레이어입니다.
vision_overlay = pygame.Surface((ScreenX, ScreenY), pygame.SRCALPHA)
base_vision_overlay = pygame.Surface((ScreenX, ScreenY), pygame.SRCALPHA)
result_overlays = {}
result_text_cache = {}
unique_supply_banner_cache = {}
game_start_banner = BannerFont.render("게임 시작!", True, (255, 225, 120))
SUPPLY_COLORS = {
    "heal": (100, 255, 130),
    "haste": (255, 240, 100),
    "shield": (100, 220, 255),
    "skill": (210, 150, 255),
    "special_weapon": (255, 215, 35),
    "flare_ammo": (255, 135, 65),
    "flare_skill": (200, 125, 255),
}
# 픽셀 위치와 정확한 방향이 바뀌면 시야 폴리곤을 다시 계산합니다.
visibility_polygon_cache = {}
mouse_fire_hold = False
aim_lock_until = 0
aim_locked_pos = None
weapon_fire_until = 0
weapon_smoke_until = 0
preserve_magazine_after_chest = False
third_weapon_id = None
special_weapon_crate = SpecialWeaponCrate()
next_local_supply_id = -1
practice_weapon_selection = None
practice_respawn_at = 0


def is_hidden_player(player_info):
    """사망 또는 서버가 숨김 처리한 플레이어를 판별합니다."""
    return player_info.get("hidden", False) or player_info.get("hp", 1) <= 0


def _is_enemy_flagdown_base_position(x, y, width, height):
    if selected_game_mode != GAME_MODE_FLAGDOWN or local_match:
        return False
    own_team = server_players.get(network.player_id, {}).get("team_id")
    return intersects_enemy_flagdown_base(
        own_team,
        x,
        y,
        width,
        height,
        TileGene.tile_size,
        TileGene.map_width,
        TileGene.map_height,
    )


def spawn_supply_drop(now):
    """매치 호스트가 고른 위치와 보상을 서버에 보급품 생성 요청으로 보냅니다."""
    if not server_players or min(server_players, key=str) != str(network.player_id):
        return
    if random.random() > SUPPLY_DROP_CHANCE:
        return
    drop_count = min(
        SUPPLY_DROP_BATCH_COUNT,
        SUPPLY_DROP_MAX - len(supply_drops) - len(pending_supply_spawn_requests),
    )
    if drop_count <= 0:
        return
    if (
        selected_game_mode != GAME_MODE_DEATHMATCH
        and not SUPPLY_REWARD_TYPES
    ):
        return
    reward_types = (
        select_deathmatch_supply_batch(drop_count)
        if selected_game_mode == GAME_MODE_DEATHMATCH
        else tuple(random.choice(SUPPLY_REWARD_TYPES) for _ in range(drop_count))
    )
    # 벽이나 집 안에 생성되면 플레이어가 접근할 수 없으므로
    # TileGenerator가 찾은 이동 가능한 타일의 중앙에 배치합니다.
    for reward_type in reward_types:
        min_x, max_x = 2, TileGene.map_width - 3
        if (
            reward_type == "special_weapon"
            and selected_game_mode == GAME_MODE_FLAGDOWN
        ):
            min_x = max(min_x, FLAGDOWN_BASE_DEPTH_TILES + 1)
            max_x = min(
                max_x,
                TileGene.map_width - FLAGDOWN_BASE_DEPTH_TILES - 2,
            )
        spawn_tile = TileGene.find_safe_spawn(
            min_x,
            max_x,
            2,
            TileGene.map_height - 3,
            rng=random.SystemRandom(),
        )
        if not spawn_tile:
            break
        tile_x, tile_y = spawn_tile
        pending_supply_spawn_requests.append({
            "x": (tile_x + 0.5) * TileGene.tile_size,
            "y": (tile_y + 0.5) * TileGene.tile_size,
            "type": reward_type,
            "warning_ms": SUPPLY_DROP_WARNING_MS,
            "lifetime_ms": SUPPLY_DROP_LIFETIME_MS,
        })


def spawn_unique_supply_drop(now):
    """주기적으로 유니크 보급품의 안전한 위치를 5초 전에 서버에 알립니다."""
    if not server_players or min(server_players, key=str) != str(network.player_id):
        return False
    x_bounds = (2, TileGene.map_width - 3)
    if selected_game_mode == GAME_MODE_FLAGDOWN:
        progress = next(
            (
                player.get("flagdown_progress")
                for player in server_players.values()
                if isinstance(player.get("flagdown_progress"), dict)
            ),
            {},
        )
        x_bounds = (
            flagdown_supply_x_bounds(progress, TileGene.map_width)
            or x_bounds
        )
        x_bounds = (
            max(x_bounds[0], FLAGDOWN_BASE_DEPTH_TILES + 1),
            min(
                x_bounds[1],
                TileGene.map_width - FLAGDOWN_BASE_DEPTH_TILES - 2,
            ),
        )
    spawn_tile = TileGene.find_safe_spawn(
        *x_bounds,
        2,
        TileGene.map_height - 3,
        rng=random.SystemRandom(),
    )
    if not spawn_tile:
        raise RuntimeError("유니크 보급품을 배치할 안전한 위치를 찾지 못했습니다.")
    tile_x, tile_y = spawn_tile
    pending_supply_spawn_requests.append({
        "x": (tile_x + 0.5) * TileGene.tile_size,
        "y": (tile_y + 0.5) * TileGene.tile_size,
        "type": "special_weapon",
        "warning_ms": UNIQUE_SUPPLY_WARNING_MS,
        "lifetime_ms": UNIQUE_SUPPLY_WARNING_MS + SUPPLY_DROP_LIFETIME_MS,
    })
    return True


def get_unique_supply_countdown(now):
    """가장 가까운 유니크 보급의 경고 또는 다음 주기까지 남은 초를 계산합니다."""
    warning_drops = [
        supply for supply in supply_drops
        if supply.get("type") == "special_weapon" and now < supply["warning_until"]
    ]
    if warning_drops:
        remaining_ms = min(supply["warning_until"] - now for supply in warning_drops)
    else:
        remaining_ms = max(0, next_unique_supply_drop_at - now)
    return max(0, (round(remaining_ms) + 999) // 1000)


def launch_flare_supplies(center_x, center_y, now):
    """플레어 발사 지점 주변에 보급품을 생성하거나 서버에 요청합니다."""
    global next_local_supply_id
    offsets = (
        (TileGene.tile_size * 3, 0),
        (-round(TileGene.tile_size * 1.5), round(TileGene.tile_size * 2.6)),
        (-round(TileGene.tile_size * 1.5), -round(TileGene.tile_size * 2.6)),
    )[:FLARE_SUPPLY_DROP_COUNT]
    reward_types = select_flare_supply_reward_types(selected_game_mode)
    placed_rects = []
    map_pixel_width = TileGene.map_width * TileGene.tile_size
    map_pixel_height = TileGene.map_height * TileGene.tile_size

    def find_drop_position(desired_x, desired_y):
        max_x = max(SUPPLY_DROP_RADIUS, map_pixel_width - SUPPLY_DROP_RADIUS)
        max_y = max(SUPPLY_DROP_RADIUS, map_pixel_height - SUPPLY_DROP_RADIUS)
        max_ring = math.ceil(
            math.hypot(map_pixel_width, map_pixel_height)
            / max(1, TileGene.tile_size // 2)
        )
        for ring in range(max_ring + 1):
            radius = ring * TileGene.tile_size // 2
            directions = (
                ((0, 0),)
                if ring == 0
                else (
                    (1, 0), (1, 1), (0, 1), (-1, 1),
                    (-1, 0), (-1, -1), (0, -1), (1, -1),
                )
            )
            for direction_x, direction_y in directions:
                candidate_x = min(
                    max_x,
                    max(SUPPLY_DROP_RADIUS, desired_x + direction_x * radius),
                )
                candidate_y = min(
                    max_y,
                    max(SUPPLY_DROP_RADIUS, desired_y + direction_y * radius),
                )
                drop_rect = pygame.Rect(
                    round(candidate_x - SUPPLY_DROP_RADIUS),
                    round(candidate_y - SUPPLY_DROP_RADIUS),
                    SUPPLY_DROP_RADIUS * 2,
                    SUPPLY_DROP_RADIUS * 2,
                )
                if (
                    not TileGene.check_collision(drop_rect)
                    and not any(drop_rect.colliderect(rect) for rect in placed_rects)
                ):
                    placed_rects.append(drop_rect)
                    return candidate_x, candidate_y
        return None

    drop_positions = []
    for offset_x, offset_y in offsets:
        desired_x = center_x + offset_x
        desired_y = center_y + offset_y
        drop_position = find_drop_position(desired_x, desired_y)
        if drop_position is None:
            return False
        drop_positions.append(drop_position)

    for index, (drop_position, reward_type) in enumerate(
        zip(drop_positions, reward_types)
    ):
        warning_ms = SUPPLY_DROP_WARNING_MS + index * 250
        if practice_mode_active or debug_mode:
            supply_drops.append({
                "id": next_local_supply_id,
                "x": drop_position[0],
                "y": drop_position[1],
                "type": reward_type,
                "fall_started_at": now,
                "warning_until": now + warning_ms,
                "expires_at": now + warning_ms + SUPPLY_DROP_LIFETIME_MS,
            })
            next_local_supply_id -= 1
        else:
            pending_supply_spawn_requests.append({
                "x": drop_position[0],
                "y": drop_position[1],
                "type": reward_type,
                "source": "flare",
                "warning_ms": warning_ms,
                "lifetime_ms": SUPPLY_DROP_LIFETIME_MS,
            })
    particles.ring(
        center_x, center_y, (255, 155, 70),
        count=36, radius=TileGene.tile_size * 2, lifetime=700, size=7,
    )
    particles.ring(
        center_x, center_y, (255, 230, 130),
        count=24, radius=TileGene.tile_size, lifetime=500, size=5,
    )
    return True


def apply_supply_reward(reward_type, server_weapon_id=None):
    """보급품 종류에 따라 회복, 탄약 또는 특수 무기를 지급합니다."""
    # 보급품은 서버에 아이템 자체를 동기화하지 않고,
    # 획득한 클라이언트의 플레이어 상태에만 효과를 적용합니다.
    global healing_item_count, haste_until, shield_hp, third_weapon_id
    center_x, center_y = get_player_world_center(
        my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height()
    )
    if reward_type == "heal":
        message = "HP 보급은 비활성화되어 있습니다."
        color = (180, 190, 200)
   
    elif reward_type == "flare_ammo":
        ammo_weapon_id = (
            weapon_state.weapon_id
            if weapon_state.config.projectile
            else main_weapon_id
        )
        weapon_state.add_reserve_ammo(FLARE_SUPPLY_AMMO_PER_DROP, ammo_weapon_id)
        weapon_state.refill_magazine(ammo_weapon_id)
        message = f"탄약 보급품 획득: 예비 탄약 +{FLARE_SUPPLY_AMMO_PER_DROP}"
        color = (255, 135, 65)
    elif reward_type == "flare_skill":
        ammo_weapon_id = (
            weapon_state.weapon_id
            if weapon_state.config.projectile
            else main_weapon_id
        )
        weapon_state.add_reserve_ammo(FLARE_SUPPLY_AMMO_PER_DROP, ammo_weapon_id)
        weapon_state.refill_magazine(ammo_weapon_id)
        message = f"탄약 보급품 획득: 예비 탄약 +{FLARE_SUPPLY_AMMO_PER_DROP}"
        color = (255, 135, 65)
    elif reward_type == "skill":
        available_skills = [
            name for name in SKILL_BOOK
            if name not in owned_skills and name not in ("플레어건", "텔포")
        ]
        if selected_game_mode == GAME_MODE_DEATHMATCH and available_skills:
            skill_name = random.choice(available_skills)
            add_skill_to_inventory(skill_name)
            message = f"스킬 보급품 획득: [{skill_name}]"
            color = (180, 120, 255)
        else:
            message = "보급 가능한 스킬이 없습니다."
            color = (200, 200, 220)
    elif reward_type == "special_weapon":
        weapon_id = (
            server_weapon_id
            if server_weapon_id in SPECIAL_CRATE_WEAPONS
            else special_weapon_crate.open()
        )
        if weapon_id is None:
            raise RuntimeError("특수상자 무기 목록이 비어 있습니다.")
        third_weapon_id = weapon_id
        weapon_state.reset_weapon_ammo(weapon_id)
        message = f"특수 보급품 획득: [{WEAPONS[weapon_id].name}] 4번 슬롯에 저장"
        color = (255, 215, 35)
    else:
        message = "보급품 획득: 이미 모든 스킬을 보유하고 있습니다."
        color = (200, 200, 220)
    particles.emit(center_x, center_y, color, count=24, speed=80, lifetime=600, size=6)
    return message


def apply_flagdown_skill_reward(reward):
    global healing_item_count, system_message
    global flagdown_reward_notice, flagdown_reward_notice_until
    global flagdown_reward_notice_image
    skill_name = reward.get("skill")
    if reward.get("type") == "skill" and add_skill_to_inventory(skill_name):
        system_message = f"플래그다운 보급: [{skill_name}] 스킬 획득"
        color = (180, 120, 255)
    else:
        system_message = "플래그다운 보급: 획득 가능한 새 스킬이 없습니다."
        color = (200, 200, 220)
    flagdown_reward_notice = system_message
    flagdown_reward_notice_until = pygame.time.get_ticks() + 2600
    flagdown_reward_notice_image = GuiFont.render(
        flagdown_reward_notice,
        True,
        (245, 225, 255),
    )
    center_x, center_y = get_player_world_center(
        my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height()
    )
    particles.emit(center_x, center_y, color, count=36, speed=105, lifetime=850, size=7)
    particles.ring(center_x, center_y, color, count=28, radius=58, lifetime=700, size=5)


def get_healing_cooldown_remaining_ms(now=None):
    if now is None:
        now = pygame.time.get_ticks()
    return max(
        0,
        last_healing_item_used_at + HEAL_ITEM_COOLDOWN_MS - now,
    )


def use_healing_item():
    global healing_item_count, heal_token, pending_heal_amount, system_message
    global last_healing_item_used_at
    now = pygame.time.get_ticks()
    cooldown_remaining = get_healing_cooldown_remaining_ms(now)
    if cooldown_remaining > 0:
        system_message = f"회복 아이템 대기 중: {cooldown_remaining / 1000:.1f}초"
        return
    if my_player.Hp <= 0:
        system_message = "부활할 때까지 회복 아이템을 사용할 수 없습니다."
        return
    if not HEAL_ITEMS_UNLIMITED and healing_item_count <= 0:
        system_message = "보유한 회복 아이템이 없습니다."
        return
    missing_health = my_player.MaxHp - my_player.Hp - pending_heal_amount
    if missing_health <= 0:
        system_message = "회복 대기량을 포함하면 체력이 가득 찹니다."
        return
    heal_amount = min(SUPPLY_HEAL_AMOUNT, missing_health)
    if not HEAL_ITEMS_UNLIMITED:
        healing_item_count -= 1
    last_healing_item_used_at = now
    heal_token += 1
    pending_heal_amount += heal_amount
    system_message = f"회복 아이템 사용: 체력 {heal_amount} 회복"


def collect_treasure(tile_position, from_bullet=False):
    global preserve_magazine_after_chest, system_message
    if not tile_position:
        return False
    if not TileGene.destroy_treasure(*tile_position):
        return False

    pending_treasure_destroys.append(tile_position)
    play_effect_sound(chest_sound, "chest_open.wav")
    available = [
        name for name in SKILL_BOOK
        if name not in owned_skills
        and name != "텔포"
        and not (
            name == "플레어건"
            and (
                selected_game_mode == GAME_MODE_FLAGDOWN
                or flaregun_used
            )
        )
    ]
    chest_label = "보물상자:" if from_bullet else "보물상자 획득:"
    if random.random() < CHEST_SKILL_REWARD_CHANCE and available:
        obtained_skill = random.choice(available)
        add_skill_to_inventory(obtained_skill)
        system_message = f"{chest_label} [{obtained_skill}] 스킬을 얻었습니다."
    else:
        ammo_weapon_id = (
            main_weapon_id
            if weapon_state.weapon_id in MELEE_WEAPON_IDS
            else weapon_state.weapon_id
        )
        weapon_config = WEAPONS[ammo_weapon_id]
        weapon_state.refill_magazine(ammo_weapon_id)
        weapon_state.add_reserve_ammo(
            weapon_config.magazine_size,
            ammo_weapon_id,
        )
        weapon_state.reloading = False
        preserve_magazine_after_chest = True
        system_message = (
            f"{chest_label} 탄창 회복, 예비 탄약 +{weapon_config.magazine_size}"
        )
    return True


skill_bomb_sound = load_effect_sound("skill_bomb.mp3")
hit_effect_sound = load_effect_sound("Hit.wav", 0.3)
skill_sounds = {
    "폭탄받아라!": skill_bomb_sound,
    "자폭": skill_bomb_sound,
}
chest_sound = None
weapon_sounds = load_weapon_sounds()

# 무기 설정을 기본값으로 사용하고, 스킬이 잠시 시야 모양만 덮어씁니다.
vision_shapes = (VISION_CIRCLE, VISION_CONE, VISION_RECTANGLE, VISION_LINE)
vision_shape_index = 0

inventory_open = False
healing_item_count = 0
last_healing_item_used_at = -HEAL_ITEM_COOLDOWN_MS
minimap_visible = True
weapon_state = WeaponState(main_weapon_id)
bat_equip_sound_played = False
vision_shape_override = None


def reset_match_state(regenerate_world=False, independent_world=False, world_seed=None):
    """새 경기에 들어갈 때 이전 경기의 클라이언트 상태를 초기화합니다."""
    global practice_reverse, pending_reverse_shot
    global match_spawn_index
    global match_result, result_started_at, system_message, heal_token, active_rune_tile, last_effect_tick, easter_egg_found, easter_egg_flash_until
    global pending_heal_amount, vision_skill_until, shield_hp, shield_token, shield_until, haste_until
    global shield_warning_particle_at
    global stealth_until, stealth_token, third_weapon_id, special_weapon_crate
    global MagneticZoneState
    global training_dummy, preserve_magazine_after_chest
    global local_stun_until, zone_elapsed_ms, next_supply_drop_at
    global CameraPosX, CameraPosY, AimCameraPosX, AimCameraPosY
    global camera_fov, camera_zoom
    global Weapon_Angle, vision_angle, Weapon_Pos, screen_shake, knife_attack_until
    global knife_hitstop_until, knife_hitstop_frame
    global last_hit_sound_at
    global melee_attack_weapon_id
    global hurt_flash_started_at, shield_hp, shield_token
    global bush_entered_at, next_bush_leaf_at
    global weapon_fire_until, weapon_smoke_until, aim_lock_until, aim_locked_pos
    global game_start_banner_until, game_start_banner_started_at
    global game_start_banner_duration_ms
    global vision_shape_override, vision_shape_index, inventory_open
    global healing_item_count, mouse_fire_hold, last_healing_item_used_at
    global last_processed_flagdown_reward_id
    global flagdown_round_number, flagdown_phase, flagdown_series_id, flagdown_banned_skills
    global third_weapon_id
    global flagdown_round_used_skills, flagdown_pick_scroll_y
    global flagdown_pick_ready, flagdown_continue_requested
    global settings_overlay_open, settings_credits_open, settings_key_waiting, settings_dragging
    global match_completed, active_world_weather
    global announced_unique_supply_ids
    global local_kill_count, match_elapsed_ms, respawn_ms_remaining
    global bush_leaf_request_token
    global next_unique_supply_drop_at, unique_supply_notice, unique_supply_notice_until
    global next_local_supply_id
    global practice_weapon_selection
    global practice_respawn_at
    global bat_equip_sound_played
    global golden_sunset_started_at
    global _mine_render_surface
    global flaregun_used, flagdown_reward_notice, flagdown_reward_notice_until
    global flagdown_reward_notice_image
    global spawn_tiles, spawn_tile_x, spawn_tile_y
    global grab_hook, grab_hook_id, grab_last_update_ms
    global local_hook_pull_owner_id
    if regenerate_world:
        world_seed = (
            random.SystemRandom().getrandbits(32)
            if independent_world
            else (
                world_seed
                if world_seed is not None
                else network.init_data["seed"]
            )
        )
        TileGene.generate_map(
            *get_map_tile_dimensions(),
            seed_value=world_seed,
            game_mode=selected_game_mode,
        )
        MagneticZoneState = MagneticZone(
            *get_map_tile_dimensions(),
            TileGene.tile_size,
        )
        spawn_tiles = get_fixed_spawn_tiles()
    for collection in (
        bullets, remote_bullets, kill_feed, active_bombs, active_explosions,
        active_mines,
        active_black_holes, active_plasma_beams, active_aim_locks,
        supply_drops, pending_treasure_destroys, pending_furniture_destroys,
        pending_hit_events, pending_weapon_effect_requests,
        pending_third_weapon_use_requests,
        pending_hook_hit_requests, pending_hook_launch_requests,
        pending_hook_release_requests,
        wards, rune_alerts, damage_numbers,
    ):
        collection.clear()
    pending_supply_spawn_requests.clear()
    pending_mine_placements.clear()
    pending_mine_removal_requests.clear()
    pending_ward_damage_requests.clear()
    processed_mine_blast_ids.clear()
    pending_supply_collect_ids.clear()
    pending_bush_leaf_requests.clear()
    processed_supply_collection_ids.clear()
    processed_bush_leaf_event_ids.clear()
    bush_leaf_request_token = 0
    processed_bullet_events.clear()
    processed_weapon_effect_event_ids.clear()
    remote_player_render_positions.clear()
    remote_melee_attack_deadlines.clear()
    last_processed_flagdown_reward_id = 0
    flagdown_round_number = 1
    flagdown_phase = "active"
    flagdown_series_id = None
    flagdown_banned_skills.clear()
    flagdown_round_used_skills.clear()
    flagdown_pick_ready = False
    flagdown_pick_scroll_y = 0
    flagdown_continue_requested = False
    linked_clones.clear()
    known_linked_clone_ids.clear()
    pending_spectator_skill_events.clear()
    pending_flagdown_used_skills.clear()
    processed_damage_event_ids.clear()
    damage_indicators.clear()
    processed_kill_event_ids.clear()
    processed_suicide_effect_ids.clear()
    processed_teleport_effect_ids.clear()
    processed_grab_effect_ids.clear()
    remote_grab_effects.clear()
    bat_launch_animations.clear()
    teleport_animations.clear()
    particles.particles.clear()
    server_players.clear()
    skill_cooldowns.clear()
    practice_reverse = ReverseRound()
    pending_reverse_shot = None
    grab_hook = GrabHook()
    grab_hook_id = 0
    local_hook_pull_owner_id = None
    grab_last_update_ms = pygame.time.get_ticks()
    clear_selected_skill()
    owned_skills.clear()
    add_skill_to_inventory("플레어건")
    add_skill_to_inventory(REVERSE_SKILL_NAME)
    for slot in quick_slots:
        slot.assigned_skill = None
    refresh_skill_inventory()
    heal_token = pending_heal_amount = 0
    healing_item_count = 0
    last_healing_item_used_at = -HEAL_ITEM_COOLDOWN_MS
    vision_skill_until = haste_until = stealth_until = 0
    shield_hp = shield_token = 0
    shield_until = 0
    shield_warning_particle_at = 0
    stealth_token = 0
    active_rune_tile = None
    third_weapon_id = None
    next_local_supply_id = -1
    practice_weapon_selection = None
    flaregun_used = False
    flagdown_reward_notice = ""
    flagdown_reward_notice_until = 0
    flagdown_reward_notice_image = None
    special_weapon_crate = SpecialWeaponCrate()
    training_dummy = None
    preserve_magazine_after_chest = False
    local_stun_until = 0
    zone_elapsed_ms = 0
    next_supply_drop_at = pygame.time.get_ticks() + SUPPLY_DROP_INTERVAL_MS
    next_unique_supply_drop_at = pygame.time.get_ticks() + UNIQUE_SUPPLY_INTERVAL_MS
    announced_unique_supply_ids.clear()
    unique_supply_notice = ""
    unique_supply_notice_until = 0
    last_effect_tick = pygame.time.get_ticks()
    match_result = None
    result_started_at = 0
    local_kill_count = 0
    match_elapsed_ms = 0
    respawn_ms_remaining = 0
    game_start_banner_until = 0
    game_start_banner_started_at = 0
    game_start_banner_duration_ms = 2000
    settings_overlay_open = False
    settings_credits_open = False
    settings_key_waiting = None
    settings_dragging = None
    spectator_mode.reset()
    match_completed = False
    active_world_weather = None
    system_message = ""
    weapon_state.reset(main_weapon_id)
    bat_equip_sound_played = False
    CameraPosX = CameraPosY = AimCameraPosX = AimCameraPosY = 0
    camera_fov = CAMERA_FOV
    camera_zoom = 1.0 / camera_fov
    Weapon_Angle = 0
    vision_angle = 0
    Weapon_Pos = (0, 0)
    screen_shake = 0
    knife_attack_until = 0
    knife_hitstop_until = 0
    knife_hitstop_frame = None
    last_hit_sound_at = -HIT_SOUND_COOLDOWN_MS
    melee_attack_weapon_id = None
    hurt_flash_started_at = 0
    bush_entered_at = 0
    next_bush_leaf_at = 0
    weapon_fire_until = 0
    weapon_smoke_until = 0
    aim_lock_until = 0
    aim_locked_pos = None
    golden_sunset_started_at = 0
    easter_egg_found = False
    easter_egg_flash_until = 0
    vision_shape_index = 0
    vision_shape_override = None
    inventory_open = False
    mouse_fire_hold = False
    visibility_polygon_cache.clear()
    my_player.Hp = my_player.MaxHp
    health_bar_animation.reset()
    admin_panel.reset()
    my_player.admin_speed_multiplier = 1.0
    my_player.protected_base_rects = ()
    my_player.is_dashing = False
    if not isinstance(match_spawn_index, int):
        match_spawn_index = 0
    if selected_game_mode == GAME_MODE_FLAGDOWN:
        map_width, map_height = get_map_tile_dimensions()
        team_spawns = flagdown_team_spawn_tiles(map_width, map_height)
        flagdown_spawns = (
            *team_spawns[0],
            *team_spawns[1],
        )
        spawn_tile_x, spawn_tile_y = flagdown_spawns[
            match_spawn_index % len(flagdown_spawns)
        ]
    else:
        spawn_tile_x, spawn_tile_y = spawn_tiles[
            match_spawn_index % len(spawn_tiles)
        ]
    my_player.X = spawn_tile_x * TileGene.tile_size
    my_player.Y = spawn_tile_y * TileGene.tile_size
    my_player.rect.topleft = (round(my_player.X), round(my_player.Y))
    my_player._update_hitboxes()
    my_player.is_dashing = False
    my_player.dash_duration = PLAYER_DASH_DURATION_MS
    my_player.dash_end_time = 0
    my_player.last_dash_time = -my_player.dash_cooldown
    my_player.normal_speed = PLAYER_NORMAL_SPEED
    my_player.sprint_speed = PLAYER_SPRINT_SPEED
    my_player.dash_speed = PLAYER_DASH_SPEED

def MainView():
    global running, ScreenState
    preview_image = IML.GetWeaponPreviewImage(weapon_state.weapon_id)
    button_rects = main_screen.draw_main(weapon_state.config.name, preview_image)

    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                running = False
            elif event.key == pygame.K_F10:
                start_practice_match()
            elif event.key == pygame.K_SPACE:
                ScreenState = "NameInputView"
            elif event.key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4):
                select_weapon(PRIMARY_WEAPON_IDS[event.key - pygame.K_1])
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if button_rects["name"].collidepoint(event.pos):
                ScreenState = "NameInputView"
                continue
            if button_rects["profile"].collidepoint(event.pos):
                ScreenState = "ModeSelectView"
            elif button_rects["settings"].collidepoint(event.pos):
                ScreenState = "SettingsView"
            elif button_rects["achievements"].collidepoint(event.pos):
                achievement_view.open(player_name.strip() or default_player_name())
                ScreenState = "AchievementView"


def show_achievements():
    global running, ScreenState
    achievement_view.update(
        network, reconnect_to_server, isinstance(network.client, OfflineClient), pygame.time.get_ticks()
    )
    back = achievement_view.draw(display)
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif ((event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE)
              or (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                  and back.collidepoint(event.pos))):
            ScreenState = "MainView"


def apply_settings_key(key):
    global settings_key_waiting, key_conflict_notice_until
    if key != pygame.K_ESCAPE:
        if not rebind_key(settings_key_waiting, key):
            key_conflict_notice_until = pygame.time.get_ticks() + KEY_CONFLICT_NOTICE_MS
            return
        save_settings()
    key_conflict_notice_until = 0
    settings_key_waiting = None


def draw_settings_view(overlay=False):
    conflict_notice = (
        "이 키는 지정할 수 없습니다."
        if pygame.time.get_ticks() < key_conflict_notice_until
        else None
    )
    return main_screen.draw_settings(
        settings,
        key_bindings,
        settings_key_waiting,
        overlay=overlay,
        notice=conflict_notice,
        credits_open=settings_credits_open,
    )


def handle_credits_event(event, buttons):
    global ScreenState, settings_credits_open, settings_key_waiting
    global settings_dragging, key_conflict_notice_until
    clicked = event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
    if "credits_back" in buttons:
        if (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE) or (
            clicked and buttons["credits_back"].collidepoint(event.pos)
        ):
            settings_credits_open = False
        return True
    if clicked and buttons["credits"].collidepoint(event.pos):
        settings_key_waiting = None
        settings_dragging = None
        key_conflict_notice_until = 0
        if ScreenState in ("GameView", "PracticeView"):
            request_game_exit(show_confirmation=True)
            return True
        settings_credits_open = True
    return settings_credits_open


def SettingsView():
    global running, ScreenState, settings_key_waiting
    global key_conflict_notice_until
    buttons = draw_settings_view()

    def update_sensitivity(mouse_x):
        track = buttons["sensitivity"]
        progress = min(1.0, max(0.0, (mouse_x - track.left - 12) / (track.width - 24)))
        settings["mouse_sensitivity"] = round(
            MOUSE_SENSITIVITY_MIN
            + progress * (MOUSE_SENSITIVITY_MAX - MOUSE_SENSITIVITY_MIN),
            2,
        )

    def update_volume(mouse_x):
        track = buttons["volume"]
        progress = min(1.0, max(0.0, (mouse_x - track.left - 12) / (track.width - 24)))
        settings["sound_volume"] = round(progress, 2)
        set_effect_volume(settings["sound_volume"])

    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif handle_credits_event(event, buttons):
            continue
        elif (
            event.type == pygame.MOUSEWHEEL
            and buttons["sensitivity"].collidepoint(pygame.mouse.get_pos())
        ):
            settings["mouse_sensitivity"] = round(
                min(
                    MOUSE_SENSITIVITY_MAX,
                    max(
                        MOUSE_SENSITIVITY_MIN,
                        settings["mouse_sensitivity"] + event.y * 0.01,
                    ),
                ),
                2,
            )
            save_settings()
        elif event.type == pygame.KEYDOWN and settings_key_waiting:
            apply_settings_key(event.key)
        elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
            ScreenState = "MainView"
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if buttons["back"].collidepoint(event.pos):
                settings_key_waiting = None
                ScreenState = "MainView"
            elif buttons["reset"].collidepoint(event.pos):
                reset_settings()
                settings_key_waiting = None
                key_conflict_notice_until = 0
                refresh_skill_inventory()
                set_effect_volume(settings["sound_volume"])
                update_background_music(ScreenState)
            elif buttons["sensitivity"].collidepoint(event.pos):
                update_sensitivity(event.pos[0])
                save_settings()
            elif buttons["volume"].collidepoint(event.pos):
                update_volume(event.pos[0])
                save_settings()
            elif buttons["owned_only"].collidepoint(event.pos):
                settings["owned_skills_only"] = not settings["owned_skills_only"]
                refresh_skill_inventory()
                save_settings()
            elif buttons["sound_zones"].collidepoint(event.pos):
                settings["show_sound_zones"] = not settings["show_sound_zones"]
                save_settings()
            elif buttons["aim_ray"].collidepoint(event.pos):
                settings["show_aim_ray"] = not settings["show_aim_ray"]
                save_settings()
            elif buttons["music"].collidepoint(event.pos):
                settings["music_enabled"] = not settings["music_enabled"]
                update_background_music(ScreenState)
                save_settings()
            else:
                settings_key_waiting = next(
                    (
                        action
                        for action, rect in buttons["keys"].items()
                        if rect.collidepoint(event.pos)
                    ),
                    None,
                )
        elif event.type == pygame.MOUSEMOTION and pygame.mouse.get_pressed()[0]:
            if buttons["sensitivity"].collidepoint(event.pos):
                update_sensitivity(event.pos[0])
            elif buttons["volume"].collidepoint(event.pos):
                update_volume(event.pos[0])
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            save_settings()


def _reconnect_lobby():
    global pending_ready
    pending_ready = None
    if not reconnect_to_server():
        network.lobby_status = {
            "disconnected": True,
            "accepted": False,
            "message": "서버 실행 상태를 확인하세요. Esc로 돌아갈 수 있습니다.",
        }


def begin_lobby_join(mode):
    global ScreenState, selected_game_mode, debug_mode, local_match
    global pending_ready, match_spawn_index
    selected_game_mode = mode
    pending_ready = None
    debug_mode = mode == GAME_MODE_DEBUG
    local_match = False
    # 서버가 확정한 맵은 게임 시작 시 한 번만 생성합니다.
    match_spawn_index = 0
    network.lobby_status = {
        "count": 0,
        "max_players": MAX_PLAYERS,
        "mode": mode,
        "started": False,
        "accepted": False,
        "message": "대기실에 접속 중입니다.",
        "confirmed": False,
    }
    network.last_lobby_request_at = 0
    ScreenState = "LoadingView"
    if isinstance(network.client, OfflineClient) and not achievement_view.busy:
        _reconnect_lobby()


def _recover_match_connection():
    admin_panel.reset()
    reset_match_state()
    begin_lobby_join(selected_game_mode)
    if not isinstance(network.client, OfflineClient):
        _reconnect_lobby()


def start_practice_match():
    global ScreenState, selected_game_mode, debug_mode, local_match
    global game_start_banner_until, game_start_banner_started_at
    global game_start_banner_duration_ms, active_world_weather
    selected_game_mode = GAME_MODE_DEBUG
    reset_match_state(regenerate_world=True, independent_world=True)
    debug_mode = True
    local_match = True
    world_effects.activate(
        GAME_MODE_DEBUG,
        get_map_world_size(),
        force=True,
        weather="rain",
    )
    active_world_weather = "rain"
    owned_skills.update(SKILL_BOOK)
    refresh_skill_inventory()
    game_start_banner_started_at = pygame.time.get_ticks()
    game_start_banner_duration_ms = 2000
    game_start_banner_until = game_start_banner_started_at + game_start_banner_duration_ms
    ScreenState = "PracticeView"


def ModeSelectView():
    global running, ScreenState
    button_rects = main_screen.draw_mode_select()
    if pygame.time.get_ticks() < lobby_notice_until:
        notice = GuiFont.render(lobby_notice, True, (255, 220, 140))
        display.blit(notice, notice.get_rect(center=(ScreenX // 2, ScreenY - 142)))

    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                pygame.key.stop_text_input()
                ScreenState = "MainView"
            elif event.key == pygame.K_F10:
                begin_lobby_join(GAME_MODE_DEATHMATCH)
            elif event.key == pygame.K_1:
                begin_lobby_join(GAME_MODE_DEATHMATCH)
            elif event.key == pygame.K_2:
                begin_lobby_join(GAME_MODE_DEBUG)
            elif event.key == pygame.K_3:
                begin_lobby_join(GAME_MODE_NORMAL)
            elif event.key == pygame.K_4:
                begin_lobby_join(GAME_MODE_FLAGDOWN)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            selected_mode = next(
                (
                    mode.mode_id
                    for mode in get_game_modes()
                    if button_rects[mode.mode_id].collidepoint(event.pos)
                ),
                None,
            )
            if selected_mode == GAME_MODE_DEBUG:
                start_practice_match()
            elif selected_mode is not None:
                begin_lobby_join(selected_mode)
            elif button_rects["back"].collidepoint(event.pos):
                ScreenState = "MainView"


def NameInputView():
    global running, ScreenState, player_name
    pygame.key.start_text_input()
    main_screen.draw_name_input(player_name, default_player_name())
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif event.type == pygame.TEXTINPUT:
            printable_text = "".join(
                character for character in event.text if character.isprintable()
            )
            player_name = (player_name + printable_text)[:16]
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                pygame.key.stop_text_input()
                ScreenState = "MainView"
            elif event.key == pygame.K_BACKSPACE:
                player_name = player_name[:-1]
            elif event.key == pygame.K_F2:
                player_name = generate_random_player_name()
            elif event.key == pygame.K_RETURN:
                player_name = player_name.strip() or generate_random_player_name()
                pygame.key.stop_text_input()
                ScreenState = "MainView"


def LoadingView():
    global running, ScreenState, game_start_banner_until, game_start_banner_started_at
    global game_start_banner_duration_ms, debug_mode
    global local_match, selected_game_mode
    global pending_ready, active_world_weather
    global lobby_notice, lobby_notice_until
    global next_unique_supply_drop_at, unique_supply_notice, unique_supply_notice_until
    global match_spawn_index, spawn_tiles
    global flagdown_phase, flagdown_pick_ready, flagdown_continue_requested

    # A menu query may still own the socket if the user left the page immediately.
    if achievement_view.busy:
        main_screen.draw_loading(network.lobby_status, selected_game_mode, MAX_PLAYERS)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                ScreenState = "ModeSelectView"
        return
    debug_mode = selected_game_mode == GAME_MODE_DEBUG
    if debug_mode:
        owned_skills.update(SKILL_BOOK)
        refresh_skill_inventory()
    now = pygame.time.get_ticks()
    if isinstance(network.client, OfflineClient) and not network.lobby_status.get("disconnected"):
        _reconnect_lobby()
    if not network.lobby_status.get("disconnected") and now - network.last_lobby_request_at >= 100:
        try:
            request = {
                "type": "lobby_join",
                "mode": selected_game_mode,
                "debug_enabled": debug_mode,
                "name": player_name.strip() or default_player_name(),
            }
            if network.init_data.get("achievements") and not network.lobby_status.get("accepted"):
                request["achievement_profile"] = profile_for(request["name"])
            network.client.sendall(protocol.dumps(request))
            response = _load_network_dict(network.client.recv(4096))
            if response.get("type") == "lobby_status":
                network.lobby_status = response
                if (
                    not response.get("accepted")
                    and response.get("started") is True
                    and response.get("mode") == selected_game_mode
                ):
                    selected_game_mode = GAME_MODE_NORMAL
                    pending_ready = None
                    reset_match_state()
                    lobby_notice = "매치가 이미 진행 중입니다. 관전으로 참가할 수 없습니다."
                    lobby_notice_until = pygame.time.get_ticks() + 5000
                    ScreenState = "ModeSelectView"
                    return
                if response.get("accepted"):
                    team_id = response.get("team_id")
                    team_spawn_index = response.get("team_spawn_index")
                    team_spawn_tile = response.get("spawn_tile")
                    if (
                        selected_game_mode == GAME_MODE_FLAGDOWN
                        and team_id in (0, 1)
                        and isinstance(team_spawn_index, int)
                        and isinstance(team_spawn_tile, (list, tuple))
                        and len(team_spawn_tile) == 2
                    ):
                        try:
                            map_width, map_height = get_map_tile_dimensions()
                            team_spawns = flagdown_team_spawn_tiles(
                                map_width,
                                map_height,
                            )
                            flagdown_spawns = (
                                *team_spawns[0],
                                *team_spawns[1],
                            )
                            match_spawn_index = flagdown_spawns.index(
                                tuple(team_spawn_tile)
                            )
                        except ValueError:
                            raise ValueError(
                                "서버가 지정한 플래그다운 스폰 위치가 올바르지 않습니다."
                            )
                    else:
                        match_spawn_index = response.get("spawn_index", 0)
                        if not isinstance(match_spawn_index, int):
                            match_spawn_index = 0
            elif response.get("type") == "match_cancelled":
                selected_game_mode = GAME_MODE_NORMAL
                local_match = False
                debug_mode = False
                reset_match_state()
                lobby_notice = "다른 플레이어가 나가 매치가 취소되었습니다."
                lobby_notice_until = pygame.time.get_ticks() + 5000
                ScreenState = "ModeSelectView"
                return
        except (
            OSError,
            EOFError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
        ) as error:
            print(f"로비 응답 오류: {error}")
            _reconnect_lobby()
        network.last_lobby_request_at = now

    lobby_controls = main_screen.draw_loading(
        network.lobby_status,
        selected_game_mode,
        MAX_PLAYERS,
        pending_ready=pending_ready is True,
    )

    if (
        network.lobby_status.get("started")
        and network.lobby_status.get("accepted") is True
        and network.lobby_status.get("mode") == selected_game_mode
        and network.lobby_status.get("count", 0)
        >= get_game_mode(selected_game_mode).min_players
        and network.lobby_status.get("ready_count", 0)
        >= get_game_mode(selected_game_mode).min_players
    ):
        match_seed = network.lobby_status.get("world_seed")
        reset_match_state(regenerate_world=True, world_seed=match_seed)
        if selected_game_mode == GAME_MODE_FLAGDOWN:
            owned_skills.update(FLAGDOWN_SKILL_NAMES)
            remove_skill_from_inventory("플레어건")
            for slot in quick_slots:
                slot.assigned_skill = None
            refresh_skill_inventory()
        world_effects.activate(
            selected_game_mode,
            get_map_world_size(),
            force=True,
            weather=network.lobby_status.get("weather"),
        )
        active_world_weather = network.lobby_status.get("weather")
        if debug_mode:
            owned_skills.update(SKILL_BOOK)
            refresh_skill_inventory()
        if selected_game_mode == GAME_MODE_FLAGDOWN:
            flagdown_phase = "pick"
            flagdown_pick_ready = False
            flagdown_continue_requested = False
            ScreenState = "FlagdownPickView"
        else:
            game_start_banner_started_at = pygame.time.get_ticks()
            game_start_banner_duration_ms = 2000
            game_start_banner_until = (
                game_start_banner_started_at + game_start_banner_duration_ms
            )
            ScreenState = "GameView"
        return
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            request = None
            for map_id, rect in lobby_controls["maps"].items():
                if rect.collidepoint(event.pos):
                    request = {"type": "lobby_map_vote", "map_id": map_id}
                    break
            if request is None:
                for team_id, rect in lobby_controls["teams"].items():
                    if rect.collidepoint(event.pos):
                        request = {
                            "type": "lobby_team",
                            "team_id": (
                                None
                                if network.lobby_status.get("team_id") == team_id
                                else team_id
                            ),
                        }
                        break
            if request is not None and not network.lobby_status.get("started"):
                try:
                    network.client.sendall(protocol.dumps(request))
                    response = _load_network_dict(network.client.recv(NETWORK_BUFFER_SIZE))
                    if response.get("type") == "lobby_status":
                        network.lobby_status = response
                except (
                    OSError,
                    EOFError,
                    TypeError,
                    ValueError,
                    OverflowError,
                ) as error:
                    print(f"로비 선택 응답 오류: {error}")
                    _reconnect_lobby()
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                if not network.lobby_status.get("disconnected"):
                    leave_lobby()
                pending_ready = None
                ScreenState = "ModeSelectView"
                return
            elif (
                event.key in (pygame.K_1, pygame.K_2, pygame.K_3)
                and selected_game_mode != GAME_MODE_DEATHMATCH
            ):
                map_index = event.key - pygame.K_1
                options = network.lobby_status.get("map_options", ())
                if (
                    network.lobby_status.get("is_host")
                    and not network.lobby_status.get("started")
                    and map_index < len(options)
                ):
                    try:
                        network.client.sendall(protocol.dumps({
                            "type": "lobby_map_vote",
                            "map_id": options[map_index]["id"],
                        }))
                        response = _load_network_dict(network.client.recv(NETWORK_BUFFER_SIZE))
                        if response.get("type") == "lobby_status":
                            network.lobby_status = response
                    except (
                        OSError,
                        EOFError,
                        ValueError,
                        KeyError,
                        TypeError,
                        OverflowError,
                    ) as error:
                        print(f"방장 맵 선택 응답 오류: {error}")
                        _reconnect_lobby()
            elif is_space_press(event) and not network.lobby_status.get("started"):
                if network.lobby_status.get("disconnected"):
                    _reconnect_lobby()
                    return
                if pending_ready is not None:
                    pending_ready = None
                else:
                    pending_ready = not network.lobby_status.get("confirmed", False)

    request = lobby_ready_request(network.lobby_status, pending_ready)
    if request is None:
        return
    try:
        network.client.sendall(protocol.dumps(request))
        response = _load_network_dict(network.client.recv(NETWORK_BUFFER_SIZE))
        if response.get("type") != "lobby_status":
            raise ValueError("잘못된 준비 상태 응답")
        network.lobby_status = response
        if response.get("confirmed") == pending_ready or response.get("started"):
            pending_ready = None
    except (OSError, EOFError, TypeError, ValueError, OverflowError) as error:
        print(f"준비 상태 응답 오류: {error}")
        _reconnect_lobby()


def show_victory():
    """승리 결과를 기록하고 승리 화면으로 전환합니다."""
    global match_result, result_started_at, ScreenState
    global match_completed
    match_completed = True
    spectator_mode.stop()
    if match_result != "victory":
        match_result = "victory"
        result_started_at = pygame.time.get_ticks()
    ScreenState = "Victory"


def show_defeat():
    """패배 결과를 기록하고 패배 화면으로 전환합니다."""
    global match_result, result_started_at, ScreenState
    if match_completed:
        spectator_mode.stop()
    if match_result != "defeat":
        match_result = "defeat"
        result_started_at = pygame.time.get_ticks()
    ScreenState = "GameOver"


def show_draw():
    """플래그다운 경기의 동점 결과 화면으로 전환합니다."""
    global match_result, result_started_at, ScreenState, match_completed
    match_completed = True
    spectator_mode.stop()
    if match_result != "draw":
        match_result = "draw"
        result_started_at = pygame.time.get_ticks()
    ScreenState = "Draw"


def GameOverView():
    global result_started_at
    if not result_started_at:
        result_started_at = pygame.time.get_ticks()
    elapsed = pygame.time.get_ticks() - result_started_at
    _draw_result_screen("패배", (220, 50, 50), elapsed)

    for event in pygame.event.get():
        if event.type == pygame.KEYDOWN:
            if is_space_press(event):
                requeue_after_match()
                return
            elif event.key == pygame.K_ESCAPE:
                request_game_exit()


def VictoryView():
    global result_started_at
    if not result_started_at:
        result_started_at = pygame.time.get_ticks()
    _draw_result_screen("승리", (255, 220, 80), pygame.time.get_ticks() - result_started_at)

    for event in pygame.event.get():
        if event.type == pygame.KEYDOWN:
            if is_space_press(event):
                requeue_after_match()
                return
            elif event.key == pygame.K_ESCAPE:
                request_game_exit()


def DrawView():
    global result_started_at
    if not result_started_at:
        result_started_at = pygame.time.get_ticks()
    _draw_result_screen(
        "무승부",
        (125, 185, 210),
        pygame.time.get_ticks() - result_started_at,
    )
    for event in pygame.event.get():
        if event.type == pygame.KEYDOWN:
            if is_space_press(event):
                requeue_after_match()
                return
            elif event.key == pygame.K_ESCAPE:
                request_game_exit()


def _local_snapshot():
    return server_players.get(
        network.player_id,
        server_players.get(str(network.player_id), {}),
    )


def _request_flagdown_series_snapshot(request_fields):
    """서버의 플래그다운 선택·라운드 상태를 요청하고 로컬 스냅샷을 갱신합니다."""
    global server_players
    try:
        # 선택 단계 상태와 현재 로드아웃을 포함해 서버 스냅샷을 요청합니다.
        network.client.sendall(protocol.dumps({
            "type": "spectator_snapshot",
            "shared_snapshot": True,
            **request_fields,
        }))
        # 서버 응답을 딕셔너리로 읽고 참가자별 데이터 구조를 확인합니다.
        response = _load_network_dict(network.client.recv(NETWORK_BUFFER_SIZE))
        if not isinstance(response.get(network.player_id), dict) or not all(
            isinstance(player, dict) for player in response.values()
        ):
            raise ValueError("플래그다운 참가자 정보가 없습니다.")
        # 최신 참가자 스냅샷을 UI와 관리자 패널에서 함께 사용합니다.
        server_players = response
        own = _local_snapshot()
        achievement_view.receive(own)
        admin_panel.sync(own, pygame.time.get_ticks())
        return own
    except (
        OSError,
        EOFError,
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
    ) as error:
        # 통신 실패 시 연결 복구를 시작하고 화면 갱신을 중단합니다.
        print(f"플래그다운 라운드 동기화 오류: {error}")
        _recover_match_connection()
        return None


def _sync_flagdown_skill_bans(snapshot):
    """서버에서 받은 밴 스킬을 로컬 인벤토리와 슬롯에 적용합니다."""
    global flagdown_round_number, flagdown_phase, flagdown_series_id
    global flagdown_banned_skills, flagdown_round_used_skills
    global server_players
    # 새 묶음 응답을 우선 사용하고, 구형 응답에서는 기존 필드를 읽습니다.
    selection_snapshot = snapshot.get("flagdown_skill_selection", {})
    if not isinstance(selection_snapshot, dict):
        selection_snapshot = {}
    # 시리즈가 달라지면 이전 경기의 밴 저장값을 적용하지 않습니다.
    snapshot_series_id = snapshot.get(
        "flagdown_series_id",
        selection_snapshot.get("series_id"),
    )
    valid_series_id = (
        snapshot_series_id
        if isinstance(snapshot_series_id, str) and snapshot_series_id
        else None
    )
    same_series = valid_series_id is not None and valid_series_id == flagdown_series_id
    if valid_series_id is not None and not same_series:
        flagdown_series_id = valid_series_id
        flagdown_banned_skills.clear()
        flagdown_round_used_skills.clear()
    # 라운드 번호와 진행 단계를 서버의 권위 있는 값으로 맞춥니다.
    flagdown_round_number = max(1, int(snapshot.get("flagdown_round_number", 1)))
    flagdown_phase = snapshot.get("flagdown_phase", "active")
    # 서버 밴 목록과 현재 라운드 선택 기록을 각각 유효한 스킬만으로 정리합니다.
    server_bans = selection_snapshot.get(
        "excluded_skills",
        snapshot.get("flagdown_banned_skills", []),
    )
    reported_used = snapshot.get("flagdown_round_used_skills", [])
    if isinstance(reported_used, list):
        flagdown_round_used_skills.clear()
        flagdown_round_used_skills.update(
            skill for skill in reported_used if skill in FLAGDOWN_SKILL_NAMES
        )
    if valid_series_id is not None:
        # 같은 시리즈 파일, 현재 메모리, 서버 목록을 합쳐 어느 쪽에서도 밴이 풀리지 않게 합니다.
        if same_series:
            local_bans = set(flagdown_banned_skills)
        else:
            local_bans = load_flagdown_skill_bans(
                valid_series_id,
                str(network.player_id),
            )
        if isinstance(server_bans, list):
            local_bans.update(
                skill for skill in server_bans if skill in FLAGDOWN_SKILL_NAMES
            )
        bans_changed = local_bans != flagdown_banned_skills
        flagdown_banned_skills.clear()
        flagdown_banned_skills.update(local_bans)
        if not same_series or bans_changed:  # 새 시리즈이거나 밴 목록이 달라졌을 때만 파일을 씁니다.
            save_flagdown_skill_bans(
                valid_series_id,
                str(network.player_id),
                flagdown_banned_skills,
            )
    elif isinstance(server_bans, list):
        # 시리즈 ID가 없는 구형 서버에서는 서버 목록만 사용합니다.
        flagdown_banned_skills.clear()
        flagdown_banned_skills.update(
            skill for skill in server_bans if skill in FLAGDOWN_SKILL_NAMES
        )
    # 밴된 스킬은 보유 인벤토리와 빠른 슬롯, 현재 선택에서 제거합니다.
    for skill_name in flagdown_banned_skills:
        remove_skill_from_inventory(skill_name)
    for slot in quick_slots:
        if slot.assigned_skill in flagdown_banned_skills:
            slot.assigned_skill = None
    if get_selected_skill() in flagdown_banned_skills:
        clear_selected_skill()


def _build_flagdown_skill_selection_payload(loadout, reset_skill_values=False):
    """로컬 선택값, 제외 스킬, 초기화 요청을 서버 전달 구조로 저장합니다."""
    saved_loadout = dict(loadout)  # 현재 슬롯 선택을 요청 중 변경되지 않도록 복사합니다.
    return {  # 서버와 동기화할 선택 상태 묶음을 반환합니다.
        "series_id": flagdown_series_id,  # 다른 시리즈의 로컬 밴 상태와 섞이지 않도록 현재 ID를 보냅니다.
        "loadout": saved_loadout,  # Q/E/T 슬롯별 로컬 선택값을 전달합니다.
        "selected_skills": sorted(set(saved_loadout.values())),  # 선택한 스킬 이름을 함께 전달합니다.
        "excluded_skills": sorted(flagdown_banned_skills),  # 클라이언트가 알고 있는 제외 목록을 전달합니다.
        "reset_skill_values": bool(reset_skill_values),  # 이전 서버 슬롯값 초기화가 필요한지 전달합니다.
    }  # 선택 상태 묶음 구성을 마칩니다.


def _get_flagdown_pick_card_background(size):
    """선택 카드에 사용할 크기별 타일 배경을 캐시해 반환합니다."""
    # 같은 크기의 카드 배경은 캐시를 재사용합니다.
    background = flagdown_pick_card_backgrounds.get(size)
    if background is not None:
        return background

    # 바닥 타일을 반복 배치해 카드 배경을 만들고 둥근 음영을 씌웁니다.
    tile = IML.GetDirtTile()
    if tile is None:
        return None
    background = pygame.Surface(size, pygame.SRCALPHA)
    for tile_y in range(0, size[1], tile.get_height()):
        for tile_x in range(0, size[0], tile.get_width()):
            background.blit(tile, (tile_x, tile_y))

    rounded_mask = pygame.Surface(size, pygame.SRCALPHA)
    pygame.draw.rect(rounded_mask, (255, 255, 255, 255), rounded_mask.get_rect(), border_radius=8)
    background.blit(rounded_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    shade = pygame.Surface(size, pygame.SRCALPHA)
    pygame.draw.rect(shade, (8, 15, 20, 150), shade.get_rect(), border_radius=8)
    background.blit(shade, (0, 0))
    flagdown_pick_card_backgrounds[size] = background
    return background


def _clear_flagdown_round_visuals():
    global grab_hook, local_hook_pull_owner_id, pending_reverse_shot
    grab_hook = GrabHook()
    local_hook_pull_owner_id = None
    pending_reverse_shot = None
    for collection in (
        damage_indicators,
        pending_hook_hit_requests,
        pending_hook_launch_requests,
        pending_hook_release_requests,
        pending_mine_placements,
        pending_mine_removal_requests,
        pending_supply_collect_ids,
        pending_supply_spawn_requests,
        remote_grab_effects,
        bullets,
        remote_bullets,
        active_bombs,
        active_explosions,
        active_black_holes,
        active_plasma_beams,
        active_mines,
        linked_clones,
        wards,
        pending_hit_events,
        pending_spectator_skill_events,
        pending_flagdown_used_skills,
        pending_weapon_effect_requests,
    ):
        collection.clear()
    skill_cooldowns.clear()
    particles.particles.clear()


def _select_flagdown_weapon(weapon_id):
    global flagdown_pick_ready
    if weapon_id not in PRIMARY_WEAPON_IDS:
        return
    previous_selection = (main_weapon_id, weapon_state.weapon_id)
    select_weapon(weapon_id)
    if (main_weapon_id, weapon_state.weapon_id) != previous_selection:
        flagdown_pick_ready = False


def FlagdownPickView():
    """플래그다운 스킬 선택, 서버 동기화, 슬롯 입력과 공개 화면을 처리합니다."""
    global flagdown_pick_drag
    global running, system_message
    global ScreenState, flagdown_pick_ready, flagdown_continue_requested
    global flagdown_pick_view_started_at, flagdown_pick_transition_out_started_at
    global flagdown_pick_fade_surface, flagdown_pick_card_hover, flagdown_pick_scroll_y
    global game_start_banner_until, game_start_banner_started_at
    global game_start_banner_duration_ms, inventory_open
    # 공개 단계와 게임 시작 전환 단계에서 입력을 제한하는 상태값입니다.
    is_transitioning_out = False
    transition_out_elapsed = 0
    if flagdown_pick_view_started_at is None:
        # 선택 화면에 처음 진입하면 드래그, 호버, 스크롤 상태를 초기화합니다.
        flagdown_pick_drag = None
        flagdown_pick_view_started_at = pygame.time.get_ticks()
        flagdown_pick_card_hover.clear()
        flagdown_pick_scroll_y = 0
        select_weapon(main_weapon_id)
    inventory_open = False
    # 현재 Q/E/T 슬롯 선택을 서버에 제출할 로드아웃으로 구성합니다.
    loadout = {
        slot.key_name: slot.assigned_skill
        for slot in quick_slots
        if slot.assigned_skill in FLAGDOWN_SKILL_NAMES
    }
    # 서버가 선택 결과와 금지 목록을 검증하고 최신 상태를 반환합니다.
    selection_payload = _build_flagdown_skill_selection_payload(
        loadout,
        reset_skill_values=(flagdown_phase == "pick" and not loadout),
    )
    own_snapshot = _request_flagdown_series_snapshot({
        "flagdown_skill_bans": {
            "series_id": flagdown_series_id,
            "skills": sorted(flagdown_banned_skills),
        },
        "flagdown_skill_selection": selection_payload,
        "skill_loadout": loadout,
        "flagdown_pick_ready": flagdown_pick_ready,
        "weapon_id": weapon_state.weapon_id,
    })
    if own_snapshot is None:
        return
    if own_snapshot:
        # 서버에서 확정한 밴 상태를 먼저 적용합니다.
        _sync_flagdown_skill_bans(own_snapshot)
        # 선택 단계에서도 서버가 검증한 슬롯값을 적용하고 공개·활성 단계까지 유지합니다.
        selection_snapshot = own_snapshot.get("flagdown_skill_selection", {})
        server_loadout = (
            selection_snapshot.get("loadout", own_snapshot.get("skill_loadout", {}))
            if isinstance(selection_snapshot, dict)
            else own_snapshot.get("skill_loadout", {})
        )
        if isinstance(server_loadout, dict):
            for slot in quick_slots:
                skill_name = server_loadout.get(slot.key_name)
                slot.assigned_skill = (
                    skill_name
                    if skill_name in FLAGDOWN_SKILL_NAMES
                    else None
                )
        # 시리즈가 무승부 또는 종료 상태라면 선택 화면 대신 결과 화면으로 이동합니다.
        if own_snapshot.get("match_draw"):
            flagdown_pick_view_started_at = None
            flagdown_pick_transition_out_started_at = None
            show_draw()
            return
        winners = own_snapshot.get("winner_ids", [])
        if winners:
            flagdown_pick_view_started_at = None
            flagdown_pick_transition_out_started_at = None
            if str(network.player_id) in {str(winner_id) for winner_id in winners}:
                show_victory()
            else:
                show_defeat()
            return
        if flagdown_phase == "active":
            # 라운드 시작 전 짧은 전환을 거쳐 실제 게임 화면으로 이동합니다.
            if flagdown_pick_transition_out_started_at is None:
                flagdown_pick_transition_out_started_at = pygame.time.get_ticks()
            transition_out_elapsed = max(
                0,
                pygame.time.get_ticks() - flagdown_pick_transition_out_started_at,
            )
            is_transitioning_out = True
            if transition_out_elapsed >= 180:
                flagdown_pick_ready = False
                flagdown_continue_requested = False
                inventory_open = False
                _clear_flagdown_round_visuals()
                my_player.X = own_snapshot.get("posX", my_player.X)
                my_player.Y = own_snapshot.get("posY", my_player.Y)
                my_player.rect.topleft = (round(my_player.X), round(my_player.Y))
                my_player._update_hitboxes()
                my_player.Hp = own_snapshot.get("hp", my_player.Hp)
                game_start_banner_started_at = pygame.time.get_ticks()
                game_start_banner_duration_ms = 1500
                game_start_banner_until = (
                    game_start_banner_started_at + game_start_banner_duration_ms
                )
                ScreenState = "GameView"
        if flagdown_phase == "result":
            flagdown_pick_view_started_at = None
            flagdown_pick_transition_out_started_at = None
            flagdown_pick_ready = False
            ScreenState = "FlagdownRoundResult"
            return

    display.fill((10, 17, 26))
    pygame.draw.rect(display, (24, 37, 49), (0, 0, ScreenX, 126))
    is_revealing = flagdown_phase == "reveal"
    if is_revealing or is_transitioning_out:
        flagdown_pick_drag = None
    round_wins = own_snapshot.get("flagdown_round_wins", {})
    if not isinstance(round_wins, dict):
        round_wins = {}
    title = GuiFont.render(
        (
            f"플래그다운  ·  {flagdown_round_number}라운드 준비 중"
            if is_revealing
            else f"플래그다운  ·  {flagdown_round_number}라운드 스킬 선택"
        ),
        True,
        (240, 240, 230),
    )
    display.blit(title, title.get_rect(center=(ScreenX // 2, 38)))
    score = KillFeedFont.render(
        f"라운드 {flagdown_round_number}/{FLAGDOWN_MAX_ROUNDS}  ·  3:30  ·  "
        f"청팀 {round_wins.get(0, 0)} : {round_wins.get(1, 0)} 홍팀",
        True,
        (195, 220, 235),
    )
    display.blit(score, score.get_rect(center=(ScreenX // 2, 82)))
    _sync_flagdown_skill_bans(own_snapshot)
    weapon_button_rects = {}
    if is_revealing:
        reveal_remaining = max(
            0,
            int(own_snapshot.get("flagdown_pick_reveal_remaining_ms", 0)),
        )
        transition = GuiFont.render("다음 라운드를 준비하고 있습니다", True, (150, 220, 255))
        display.blit(transition, transition.get_rect(center=(ScreenX // 2, 132)))
        countdown = max(1, (reveal_remaining + 999) // 1000)
        countdown_text = GuiFont.render(
            f"{countdown}초 후 라운드 시작",
            True,
            (245, 230, 160),
        )
        display.blit(
            countdown_text,
            countdown_text.get_rect(center=(ScreenX // 2, ScreenY - 112)),
        )
    else:
        mouse_pos = pygame.mouse.get_pos()
        weapon_button_rects = flagdown_weapon_button_rects(
            ScreenX,
            PRIMARY_WEAPON_IDS,
        )
        weapon_title = KillFeedFont.render(
            "주무기 선택 (1~4)",
            True,
            (180, 215, 230),
        )
        display.blit(weapon_title, weapon_title.get_rect(center=(ScreenX // 2, 139)))
        for index, weapon_id in enumerate(PRIMARY_WEAPON_IDS):
            button_rect = weapon_button_rects[weapon_id]
            selected = weapon_id == main_weapon_id
            hovered = button_rect.collidepoint(mouse_pos)
            button_color = (
                (52, 105, 113)
                if selected
                else (37, 53, 68)
            )
            if hovered:
                button_color = tuple(
                    min(255, channel + 22) for channel in button_color
                )
            pygame.draw.rect(display, button_color, button_rect, border_radius=8)
            pygame.draw.rect(
                display,
                (120, 235, 220) if selected else (104, 133, 151),
                button_rect,
                2,
                border_radius=8,
            )
            button_text = KillFeedFont.render(
                f"{index + 1}. {WEAPONS[weapon_id].name}",
                True,
                (245, 248, 245),
            )
            display.blit(button_text, button_text.get_rect(center=button_rect.center))
        viewport = flagdown_skill_viewport_rect(ScreenX, ScreenY)
        # 보유 중이고 이전 라운드에서 밴되지 않은 스킬만 카드 목록에 넣습니다.
        selectable_skills = [
            skill_name
            for skill_name in FLAGDOWN_SKILL_NAMES
            if skill_name in owned_skills
            and skill_name not in flagdown_banned_skills
        ]
        card_rects = flagdown_skill_card_rects(
            ScreenX,
            ScreenY,
            selectable_skills,
            flagdown_pick_scroll_y,
        )
        hovered_skill = None
        now = pygame.time.get_ticks()
        display.set_clip(viewport)
        # 선택 가능 여부와 마우스 위치에 따라 카드의 아이콘·이름·슬롯 표시를 그립니다.
        for skill_name, card_rect in card_rects.items():
            is_available = (
                skill_name in owned_skills
                and skill_name not in flagdown_banned_skills
            )
            if not card_rect.colliderect(viewport):
                continue
            is_hovered = is_available and card_rect.collidepoint(mouse_pos)
            progress, updated_at = flagdown_pick_card_hover.get(
                skill_name, (0.0, now)
            )
            elapsed = min(50, max(0, now - updated_at))
            progress += ((1.0 if is_hovered else 0.0) - progress) * min(
                1.0, elapsed / 100
            )
            flagdown_pick_card_hover[skill_name] = (progress, now)
            skill = SKILL_BOOK[skill_name]
            selected = is_available and get_selected_skill() == skill_name
            scale = 1.0 + 0.035 * progress
            draw_rect = card_rect.copy()
            draw_rect.size = (round(card_rect.width * scale), round(card_rect.height * scale))
            draw_rect.center = card_rect.center
            card_background = _get_flagdown_pick_card_background(card_rect.size)
            if card_background is not None:
                if draw_rect.size == card_rect.size:
                    display.blit(card_background, draw_rect)
                else:
                    scaled_background = pygame.transform.smoothscale(
                        card_background, draw_rect.size
                    )
                    display.blit(scaled_background, draw_rect)
            else:
                card_color = (25, 39, 52) if not selected else (42, 57, 55)
                pygame.draw.rect(display, card_color, draw_rect, border_radius=8)
            border_color = skill.color if selected else (
                (95, 125, 140) if is_available else (75, 82, 88)
            )
            if is_hovered:
                border_color = tuple(
                    round(channel + (255 - channel) * progress * 0.45)
                    for channel in border_color
                )
                hovered_skill = skill_name
            pygame.draw.rect(display, border_color, draw_rect, 2, border_radius=8)
            icon = IML.GetSkillIcon(skill_name)
            icon_size = 58
            if icon:
                icon = pygame.transform.smoothscale(icon, (icon_size, icon_size))
                display.blit(icon, (draw_rect.x + 14, draw_rect.y + 16))
            else:
                pygame.draw.circle(
                    display, skill.color, (draw_rect.x + 43, draw_rect.y + 45), 25
                )
                initials = KillFeedFont.render(skill_name[:2], True, (10, 17, 26))
                display.blit(initials, initials.get_rect(center=(draw_rect.x + 43, draw_rect.y + 45)))
            name_text = KillFeedFont.render(skill_name, True, (242, 246, 245))
            display.blit(name_text, (draw_rect.x + 84, draw_rect.y + 19))
            if not is_available:
                slot_label = "사용됨" if skill_name in flagdown_banned_skills else "미보유"
            else:
                slot_label = next(
                    (slot.key_name for slot in quick_slots if slot.assigned_skill == skill_name),
                    "선택",
                )
            slot_text = get_small_font().render(
                slot_label,
                True,
                skill.color if is_available else (150, 158, 164),
            )
            display.blit(slot_text, (draw_rect.right - slot_text.get_width() - 12, draw_rect.bottom - 25))
        display.set_clip(None)

        scroll_limit = flagdown_skill_scroll_limits(
            len(selectable_skills),
            viewport.height,
        )
        if scroll_limit > 0:
            scrollbar_rect = pygame.Rect(viewport.right + 10, viewport.top, 6, viewport.height)
            pygame.draw.rect(display, (45, 62, 74), scrollbar_rect, border_radius=3)
            thumb_height = max(28, round(viewport.height * viewport.height / (
                viewport.height + scroll_limit
            )))
            thumb_y = viewport.top + round(
                (viewport.height - thumb_height) * flagdown_pick_scroll_y / scroll_limit
            )
            pygame.draw.rect(
                display,
                (130, 170, 190),
                pygame.Rect(scrollbar_rect.x, thumb_y, scrollbar_rect.width, thumb_height),
                border_radius=3,
            )
    # 드래그 중인 스킬을 Q/E/T 슬롯에 놓을 수 있도록 슬롯을 그립니다.
    dragging = flagdown_pick_drag and math.dist(mouse_pos, flagdown_pick_drag[1]) >= 5
    for slot in quick_slots:
        slot.update(pygame.mouse.get_pos())
        slot.draw(display)
        if dragging and slot.is_hovering:
            pygame.draw.rect(display, (255, 225, 105), slot.rect.inflate(8, 8), 3, border_radius=8)
    if not is_revealing and not dragging:
        draw_skill_tooltip(
            display,
            pygame.mouse.get_pos(),
            hovered_skill,
            ("슬롯으로 드래그 또는 Q / E / T로 선택",),
        )

    if not is_revealing:
        available_skills = [
            skill_name
            for skill_name in FLAGDOWN_SKILL_NAMES
            if skill_name in owned_skills and skill_name not in flagdown_banned_skills
        ]
        available_count = len(available_skills)
        required_picks = min(3, available_count)
        ready_count = int(own_snapshot.get("flagdown_pick_ready_count", 0))
        player_count = int(own_snapshot.get("flagdown_pick_player_count", 0))
        selected_count = len(loadout)
        _, ready_rect = flagdown_pick_control_rects(ScreenX, ScreenY)
        can_ready = selected_count >= required_picks and required_picks > 0
        # 로컬 화면의 선택 제한 시간을 표시하고, 시간이 끝나면 추가 조작을 막습니다.
        remaining_ms = flagdown_pick_remaining_ms(flagdown_pick_view_started_at, pygame.time.get_ticks())
        countdown_seconds = (remaining_ms + 999) // 1000
        countdown_color = (255, 221, 130) if countdown_seconds > 5 else (255, 130, 115)
        countdown_text = GuiFont.render(f"{countdown_seconds:02d}", True, countdown_color)
        display.blit(countdown_text, countdown_text.get_rect(center=(ScreenX - 112, 48)))
        countdown_caption = KillFeedFont.render("스킬 선택 마감", True, (180, 203, 214))
        display.blit(countdown_caption, countdown_caption.get_rect(center=(ScreenX - 112, 82)))
        if remaining_ms == 0 and not flagdown_pick_ready:
            can_ready = selected_count >= required_picks and required_picks > 0
        ready_color = (45, 130, 105) if can_ready else (65, 72, 78)
        if flagdown_pick_ready:
            ready_color = (55, 105, 145)
        ready_hover = ready_rect.collidepoint(pygame.mouse.get_pos())
        hover_pulse = (
            0.12 + 0.08 * (0.5 + 0.5 * math.sin(pygame.time.get_ticks() / 150))
            if ready_hover
            else 0
        )
        ready_color = tuple(
            round(channel + (255 - channel) * hover_pulse)
            for channel in ready_color
        )
        pygame.draw.rect(display, ready_color, ready_rect, border_radius=6)
        ready_border = (255, 245, 185) if ready_hover else (205, 225, 230)
        pygame.draw.rect(display, ready_border, ready_rect, 2, border_radius=6)
        ready_label = (
            "픽 확정 완료" if flagdown_pick_ready else "이 스킬로 준비"
        )
        ready_text = KillFeedFont.render(ready_label, True, (255, 255, 255))
        display.blit(ready_text, ready_text.get_rect(center=ready_rect.center))
        pick_hint = KillFeedFont.render(
            f"주무기 1~4 선택 · 스킬 카드를 슬롯으로 드래그하거나 Q / E / T로 장착. 준비 {ready_count}/{player_count}",
            True,
            (220, 225, 230),
        )
        display.blit(pick_hint, pick_hint.get_rect(center=(ScreenX // 2, ScreenY - 365)))
        if remaining_ms == 0:
            flagdown_pick_drag = None
        elif dragging:
            name = flagdown_pick_drag[0]
            preview = pygame.Rect(0, 0, 52, 52)
            preview.center = mouse_pos
            pygame.draw.rect(display, (15, 25, 37), preview, border_radius=8)
            pygame.draw.rect(display, SKILL_BOOK[name].color, preview, 2, border_radius=8)
            icon = IML.GetSkillIcon(name)
            image = (pygame.transform.smoothscale(icon, (44, 44)) if icon
                     else get_small_font().render(name[:2], True, SKILL_BOOK[name].color))
            display.blit(image, image.get_rect(center=mouse_pos))

    # 마우스 드래그, 클릭, 키보드 슬롯 지정, 준비 완료 입력을 처리합니다.
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif event.type == pygame.WINDOWFOCUSLOST:
            flagdown_pick_drag = None
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            # 놓은 위치가 슬롯이고 드래그한 카드가 선택 가능하면 해당 슬롯에 배정합니다.
            if flagdown_pick_drag is None:
                continue
            name, origin = flagdown_pick_drag
            flagdown_pick_drag = None
            if math.dist(event.pos, origin) < 5 or name not in selectable_skills:
                continue
            target = next((s for s in quick_slots if s.rect.collidepoint(event.pos)), None)
            if target and assign_skill_to_quick_slot(target, name):
                flagdown_pick_ready = False
            clear_selected_skill()
        elif event.type == pygame.MOUSEWHEEL and not is_revealing and not is_transitioning_out:
            # 선택 화면의 카드 목록을 마우스 휠로 스크롤합니다.
            viewport = flagdown_skill_viewport_rect(ScreenX, ScreenY)
            selectable_count = len([
                skill_name
                for skill_name in FLAGDOWN_SKILL_NAMES
                if skill_name in owned_skills
                and skill_name not in flagdown_banned_skills
            ])
            flagdown_pick_scroll_y = clamp_flagdown_skill_scroll(
                flagdown_pick_scroll_y - event.y * 60,
                selectable_count,
                viewport.height,
            )
        elif event.type == pygame.KEYDOWN:
            # 숫자키로 주무기를, Q/E/T 키로 스킬 슬롯을 선택합니다.
            if event.key == pygame.K_ESCAPE:
                flagdown_pick_drag = None
                request_game_exit()
            elif is_revealing or is_transitioning_out:
                continue
            elif event.key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4):
                _select_flagdown_weapon(
                    PRIMARY_WEAPON_IDS[event.key - pygame.K_1]
                )
            elif event.key == pygame.K_SPACE:
                if can_ready:
                    flagdown_pick_ready = not flagdown_pick_ready
            else:
                slot_names = {
                    get_key("slot_q"): "Q",
                    get_key("slot_e"): "E",
                    get_key("slot_t"): "T",
                }
                slot_name = slot_names.get(event.key)
                if slot_name:
                    flagdown_pick_drag = None
                    skill_name, assigned = bind_selected_skill(slot_name)
                    if assigned:
                        flagdown_pick_ready = False
                    elif skill_name:
                        system_message = "이미 다른 슬롯에 장착한 스킬입니다."
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            # 주무기, 준비 버튼, 슬롯, 스킬 카드 순서로 클릭 대상을 판별합니다.
            if is_revealing or is_transitioning_out:
                continue
            clicked_weapon = next(
                (
                    weapon_id
                    for weapon_id, button_rect in weapon_button_rects.items()
                    if button_rect.collidepoint(event.pos)
                ),
                None,
            )
            if clicked_weapon is not None:
                _select_flagdown_weapon(clicked_weapon)
            elif ready_rect.collidepoint(event.pos):
                if can_ready:
                    flagdown_pick_ready = not flagdown_pick_ready
            elif any(slot.rect.collidepoint(event.pos) for slot in quick_slots):
                slot = next(
                    slot for slot in quick_slots if slot.rect.collidepoint(event.pos)
                )
                _, assigned = bind_selected_skill(slot.key_name)
                if assigned:
                    flagdown_pick_ready = False
            else:
                clicked_skill = next(
                    (
                        skill_name
                        for skill_name, card_rect in card_rects.items()
                        if viewport.collidepoint(event.pos) and card_rect.collidepoint(event.pos)
                    ),
                    None,
                )
                if clicked_skill is not None:
                    if (
                        clicked_skill in owned_skills
                        and clicked_skill not in flagdown_banned_skills
                    ):
                        set_selected_skill(clicked_skill)
                        if remaining_ms > 0:
                            flagdown_pick_drag = (clicked_skill, event.pos)
                        flagdown_pick_ready = False

    fade_elapsed = max(0, pygame.time.get_ticks() - flagdown_pick_view_started_at)
    fade_progress = min(1.0, fade_elapsed / 420)
    fade_progress = fade_progress * fade_progress * (3 - 2 * fade_progress)
    fade_alpha = round(220 * (1 - fade_progress))
    if fade_alpha:
        if (
            flagdown_pick_fade_surface is None
            or flagdown_pick_fade_surface.get_size() != display.get_size()
        ):
            flagdown_pick_fade_surface = pygame.Surface(
                display.get_size(), pygame.SRCALPHA
            )
        flagdown_pick_fade_surface.fill((5, 9, 18, fade_alpha))
        display.blit(flagdown_pick_fade_surface, (0, 0))
    if is_transitioning_out:
        transition_progress = min(1.0, transition_out_elapsed / 180)
        transition_progress = transition_progress * transition_progress * (
            3 - 2 * transition_progress
        )
        transition_alpha = round(255 * transition_progress)
        flagdown_pick_fade_surface.fill((5, 9, 18, transition_alpha))
        display.blit(flagdown_pick_fade_surface, (0, 0))
        if ScreenState == "GameView":
            flagdown_pick_view_started_at = None
            flagdown_pick_transition_out_started_at = None


def FlagdownRoundResultView():
    """라운드 결과와 밴된 스킬을 표시하고 다음 선택 단계로 이동합니다."""
    global running
    global ScreenState, flagdown_continue_requested, flagdown_pick_ready
    global flagdown_pick_view_started_at, flagdown_pick_transition_out_started_at
    global flagdown_result_view_started_at
    # 결과 화면 대기 시간과 서버의 다음 라운드 준비 요청을 갱신합니다.
    now = pygame.time.get_ticks()
    if flagdown_result_view_started_at is None:
        flagdown_result_view_started_at = now
    result_elapsed = max(0, now - flagdown_result_view_started_at)
    auto_remaining = flagdown_result_remaining_ms(flagdown_result_view_started_at, now)
    if auto_remaining == 0:
        flagdown_continue_requested = True
    # 서버에 다음 라운드 진행 의사를 전달하고 시리즈 상태를 동기화합니다.
    own_snapshot = _request_flagdown_series_snapshot({
        "flagdown_continue": flagdown_continue_requested,
    })
    if own_snapshot is None:
        return
    if own_snapshot:
        # 서버 밴 목록을 결과 화면에도 반영해 다음 선택 가능 목록을 정확히 표시합니다.
        _sync_flagdown_skill_bans(own_snapshot)
        if own_snapshot.get("match_draw"):
            show_draw()
            return
        winners = own_snapshot.get("winner_ids", [])
        if winners:
            if str(network.player_id) in {str(winner_id) for winner_id in winners}:
                show_victory()
            else:
                show_defeat()
            return
        if own_snapshot.get("flagdown_phase") == "pick":
            # 다음 선택 단계가 열리면 이전 슬롯 표시와 선택 상태를 초기화합니다.
            flagdown_continue_requested = False
            flagdown_pick_ready = False
            flagdown_pick_view_started_at = None
            flagdown_result_view_started_at = None
            flagdown_pick_transition_out_started_at = None
            _clear_flagdown_round_visuals()
            for slot in quick_slots:
                slot.assigned_skill = None
            clear_selected_skill()
            refresh_skill_inventory()
            ScreenState = "FlagdownPickView"
            return

    display.fill((10, 17, 26))
    round_result = own_snapshot.get("flagdown_round_result", {})
    team_id = own_snapshot.get("team_id")
    winning_team = round_result.get("winner_team") if isinstance(
        round_result, dict
    ) else None
    round_wins = own_snapshot.get("flagdown_round_wins", {})
    if not isinstance(round_wins, dict):
        round_wins = {}
    title_text, outcome_text = flagdown_result_messages(winning_team)
    title_color = (
        (210, 220, 230)
        if winning_team is None
        else (255, 220, 100) if team_id == winning_team else (235, 125, 125)
    )
    result_panel = pygame.Rect(0, 0, min(760, ScreenX - 48), 310)
    result_panel.center = (ScreenX // 2, ScreenY // 2 - 24)
    pygame.draw.rect(display, (17, 27, 39), result_panel, border_radius=16)
    pygame.draw.rect(display, title_color, result_panel, 2, border_radius=16)
    title = GuiFont.render(title_text, True, title_color)
    display.blit(title, title.get_rect(center=(ScreenX // 2, result_panel.top + 44)))
    if outcome_text:
        outcome = KillFeedFont.render(outcome_text, True, (205, 215, 225))
        display.blit(outcome, outcome.get_rect(center=(ScreenX // 2, result_panel.top + 82)))
    round_result = round_result if isinstance(round_result, dict) else {}
    progress = round_result.get("progress", {})
    blue_progress = min(
        100.0, max(0.0, float(progress.get(0, progress.get("0", 0))))
    )
    red_progress = min(
        100.0, max(0.0, float(progress.get(1, progress.get("1", 0))))
    )
    score_y = result_panel.top + 142
    for team_id, x, label, value in (
        (0, result_panel.left + 42, "청팀", blue_progress),
        (1, result_panel.centerx + 12, "홍팀", red_progress),
    ):
        color = FLAGDOWN_TEAM_COLORS[team_id]
        team_label = KillFeedFont.render(f"{label}  {round_wins.get(team_id, 0)}승", True, color)
        display.blit(team_label, (x, score_y - 24))
        bar = pygame.Rect(x, score_y + 8, (result_panel.width - 100) // 2, 18)
        pygame.draw.rect(display, (49, 59, 70), bar, border_radius=8)
        filled = bar.copy()
        filled.width = round(bar.width * value / 100)
        pygame.draw.rect(display, color, filled, border_radius=8)
        value_text = KillFeedFont.render(f"{value:.0f}%", True, (235, 240, 245))
        display.blit(value_text, (x, score_y + 34))
    round_score = KillFeedFont.render(
        f"라운드 {own_snapshot.get('flagdown_round_number', 1)}  ·  시리즈 {round_wins.get(0, 0)} : {round_wins.get(1, 0)}",
        True,
        (240, 240, 235),
    )
    display.blit(round_score, round_score.get_rect(center=(ScreenX // 2, result_panel.bottom - 24)))
    # 이번 라운드에 사용했거나 선택했던 스킬을 결과 화면에 제외 대상으로 표시합니다.
    removed_skills = set(own_snapshot.get("flagdown_round_used_skills", []))
    removed_skills.update(
        skill
        for skill in own_snapshot.get("skill_loadout", {}).values()
        if skill in FLAGDOWN_SKILL_NAMES
    )
    removed_text = "이번 라운드 선택 스킬 제외: " + (
        " · ".join(sorted(removed_skills)) if removed_skills else "선택한 스킬 없음"
    )
    removed_surface = KillFeedFont.render(removed_text[:100], True, (255, 205, 155))
    display.blit(
        removed_surface,
        removed_surface.get_rect(center=(ScreenX // 2, result_panel.bottom + 20)),
    )
    # 다음 라운드에 다시 선택할 수 있는 보유 스킬 목록을 표시합니다.
    remaining = "다음 라운드에 사용할 수 있는 스킬: " + (
        " · ".join(
            skill for skill in FLAGDOWN_SKILL_NAMES
            if skill in owned_skills and skill not in flagdown_banned_skills
        )
        or "없음"
    )
    remaining_surface = KillFeedFont.render(remaining[:100], True, (205, 225, 235))
    display.blit(
        remaining_surface,
        remaining_surface.get_rect(center=(ScreenX // 2, result_panel.bottom + 48)),
    )
    continue_count = int(own_snapshot.get("flagdown_result_ready_count", 0))
    player_count = int(own_snapshot.get("flagdown_pick_player_count", 0))
    prompt = KillFeedFont.render(
        f"{(auto_remaining + 999) // 1000}초 후 다음 라운드 선택  ·  준비 {continue_count}/{player_count}",
        True,
        (235, 240, 240),
    )
    display.blit(prompt, prompt.get_rect(center=(ScreenX // 2, ScreenY - 34)))
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                request_game_exit()
            elif event.key == pygame.K_SPACE:
                flagdown_continue_requested = True


def ExitConfirmView():
    global running, ScreenState
    display.fill((8, 12, 20))
    title = GuiFont.render("정말 나가시겠습니까?", True, (245, 245, 235))
    display.blit(title, title.get_rect(center=(ScreenX // 2, ScreenY // 2 - 70)))
    yes_rect = pygame.Rect(0, 0, 180, 64)
    no_rect = pygame.Rect(0, 0, 180, 64)
    yes_rect.center = (ScreenX // 2 - 105, ScreenY // 2 + 35)
    no_rect.center = (ScreenX // 2 + 105, ScreenY // 2 + 35)
    for rect, label, color in (
        (yes_rect, "나가기", (205, 74, 74)),
        (no_rect, "계속하기", (50, 130, 110)),
    ):
        pygame.draw.rect(display, color, rect, border_radius=6)
        pygame.draw.rect(display, (235, 235, 225), rect, 2, border_radius=6)
        text = GuiFont.render(label, True, (255, 255, 255))
        display.blit(text, text.get_rect(center=rect.center))

    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
        elif event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_y, pygame.K_RETURN, pygame.K_SPACE):
                leave_game_to_main()
            elif event.key in (pygame.K_n, pygame.K_ESCAPE):
                ScreenState = exit_confirm_return_state
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if yes_rect.collidepoint(event.pos):
                leave_game_to_main()
            elif no_rect.collidepoint(event.pos):
                ScreenState = exit_confirm_return_state


def _draw_result_screen(title_text, color, elapsed):
    pulse = 1.0 + 0.06 * math.sin(elapsed * 0.006)
    fade = min(210, 80 + elapsed // 8)
    overlay = result_overlays.get(color)
    if overlay is None:
        overlay = pygame.Surface((ScreenX, ScreenY), pygame.SRCALPHA)
        result_overlays[color] = overlay
    overlay.fill((*color, fade))
    display.blit(overlay, (0, 0))
    pygame.draw.circle(
        display,
        (*color, 80),
        (ScreenX // 2, ScreenY // 2 - 50),
        max(40, round(150 * pulse)),
        5,
    )
    title = result_text_cache.get(title_text)
    if title is None:
        title = GuiFont.render(title_text, True, (255, 255, 255))
        result_text_cache[title_text] = title
    title = pygame.transform.smoothscale(
        title,
        (max(1, round(title.get_width() * pulse)), max(1, round(title.get_height() * pulse))),
    )
    display.blit(title, title.get_rect(center=(ScreenX // 2, ScreenY // 2 - 60)))
    is_deathmatch_result = selected_game_mode == GAME_MODE_DEATHMATCH
    is_flagdown_result = selected_game_mode == GAME_MODE_FLAGDOWN
    if is_flagdown_result and flagdown_round_used_skills and not match_completed:
        removed_skills = "이번 라운드 사용으로 제외: " + " · ".join(
            sorted(flagdown_round_used_skills)
        )
        removed_surface = KillFeedFont.render(
            removed_skills[:100], True, (255, 215, 160)
        )
        display.blit(
            removed_surface,
            removed_surface.get_rect(center=(ScreenX // 2, ScreenY // 2 - 18)),
        )
    if is_deathmatch_result:
        score_table = next(
            (info.get("kill_scores", {}) for info in server_players.values() if info.get("kill_scores") is not None),
            {},
        )
        rows = sorted(
            (
                (player_id, int(score_table.get(player_id, info.get("kill_count", 0))), info.get("name", "플레이어"))
                for player_id, info in server_players.items()
            ),
            key=lambda row: (-row[1], str(row[0])),
        )
        winner_ids = next(
            (info.get("winner_ids", []) for info in server_players.values() if info.get("winner_ids")),
            [],
        )
        table_left = ScreenX // 2 - 360
        header_y = ScreenY // 2 + 16
        for label, x in (("순위", table_left + 34), ("닉네임", table_left + 150), ("킬", table_left + 545)):
            header = KillFeedFont.render(label, True, (255, 235, 160))
            display.blit(header, (x, header_y - header.get_height() // 2))
        death_header = KillFeedFont.render("사망", True, (255, 235, 160))
        display.blit(
            death_header,
            (table_left + 638, header_y - death_header.get_height() // 2),
        )
        previous_score = None
        displayed_rank = 0
        for index, (player_id, score, name) in enumerate(rows[:MAX_PLAYERS]):
            if score != previous_score:
                displayed_rank = index + 1
                previous_score = score
            row_y = ScreenY // 2 + 48 + index * 31
            row_rect = pygame.Rect(table_left, row_y - 13, 720, 28)
            local_row = str(player_id) == str(network.player_id)
            winner_row = str(player_id) in {str(winner_id) for winner_id in winner_ids}
            row_color = (
                (90, 70, 25, 210) if local_row
                else (20, 40, 36, 170) if winner_row
                else (12, 20, 28, 135)
            )
            row_surface = pygame.Surface(row_rect.size, pygame.SRCALPHA)
            pygame.draw.rect(row_surface, row_color, row_surface.get_rect(), border_radius=4)
            display.blit(row_surface, row_rect)
            text_color = (255, 245, 190) if local_row or winner_row else (245, 245, 245)
            rank_text = KillFeedFont.render(f"{displayed_rank:>2}", True, text_color)
            name_text = KillFeedFont.render(str(name), True, text_color)
            score_text = KillFeedFont.render(str(score), True, text_color)
            deaths = int(server_players.get(player_id, {}).get("death_count", 0))
            deaths_text = KillFeedFont.render(str(deaths), True, text_color)
            display.blit(rank_text, (row_rect.left + 34, row_y - rank_text.get_height() // 2))
            display.blit(name_text, (row_rect.left + 150, row_y - name_text.get_height() // 2))
            display.blit(score_text, (row_rect.right - 185, row_y - score_text.get_height() // 2))
            display.blit(deaths_text, (row_rect.right - 82, row_y - deaths_text.get_height() // 2))
    elif is_flagdown_result:
        winner_ids = next(
            (
                info.get("winner_ids", [])
                for info in server_players.values()
                if info.get("winner_ids")
            ),
            [],
        )
        if match_result == "draw":
            final_message = "무승부!"
            final_detail = ""
            final_color = (185, 225, 245)
        else:
            winner_set = {str(winner_id) for winner_id in winner_ids}
            winning_players = [
                (player_id, info)
                for player_id, info in server_players.items()
                if str(player_id) in winner_set
            ]
            winning_team = next(
                (info.get("team_id") for _, info in winning_players if info.get("team_id") in (0, 1)),
                None,
            )
            if winning_team in (0, 1):
                team_candidates = [
                    (player_id, info)
                    for player_id, info in server_players.items()
                    if info.get("team_id") == winning_team
                ]
                score_values = next(
                    (info.get("kill_scores", {}) for info in server_players.values() if isinstance(info.get("kill_scores"), dict)),
                    {},
                )
                representative_id, representative = max(
                    team_candidates,
                    key=lambda entry: int(
                        score_values.get(entry[0], score_values.get(str(entry[0]), entry[1].get("kill_count", 0)))
                    ),
                    default=(None, {}),
                )
                representative_name = str(representative.get("name", "팀원"))
                final_message = f"{'청팀' if winning_team == 0 else '홍팀'} 승리!"
                final_detail = f"대표 선수  ·  {representative_name}"
                final_color = FLAGDOWN_TEAM_COLORS[winning_team]
            else:
                final_message = "승리 팀을 확인하고 있습니다"
                final_detail = ""
                final_color = (235, 240, 245)
        banner_rect = pygame.Rect(0, 0, min(760, ScreenX - 64), 94)
        banner_rect.center = (ScreenX // 2, ScreenY // 2 + 38)
        banner_surface = pygame.Surface(banner_rect.size, pygame.SRCALPHA)
        pygame.draw.rect(
            banner_surface, (10, 18, 29, 235), banner_surface.get_rect(), border_radius=14
        )
        pygame.draw.rect(
            banner_surface, (*final_color, 245), banner_surface.get_rect(), 3, border_radius=14
        )
        display.blit(banner_surface, banner_rect)
        final_surface = get_game_font(44).render(final_message, True, final_color)
        display.blit(
            final_surface,
            final_surface.get_rect(center=(ScreenX // 2, banner_rect.centery - (10 if final_detail else 0))),
        )
        if final_detail:
            detail_surface = KillFeedFont.render(final_detail, True, (235, 240, 248))
            display.blit(
                detail_surface,
                detail_surface.get_rect(center=(ScreenX // 2, banner_rect.centery + 27)),
            )
        score_table = next(
            (
                info.get("kill_scores", {})
                for info in server_players.values()
                if info.get("kill_scores") is not None
            ),
            {},
        )
        rows_by_team = {0: [], 1: []}
        for player_id, player in server_players.items():
            try:
                score = int(
                    score_table.get(
                        player_id,
                        score_table.get(
                            str(player_id), player.get("kill_count", 0)
                        ),
                    )
                )
            except (TypeError, ValueError):
                score = 0
            team_id = player.get("team_id")
            if team_id in rows_by_team:
                rows_by_team[team_id].append(
                    (player_id, str(player.get("name", "플레이어")), score)
                )

        panel_width = 590
        panel_height = 48 + 6 * 34
        panel_gap = 48
        first_panel_x = (ScreenX - panel_width * 2 - panel_gap) // 2
        for team_id, team_name, team_color in (
            (0, "청팀", FLAGDOWN_TEAM_COLORS[0]),
            (1, "홍팀", FLAGDOWN_TEAM_COLORS[1]),
        ):
            rows = sorted(
                rows_by_team[team_id],
                key=lambda row: (-row[2], row[1].casefold(), str(row[0])),
            )[:6]
            score_panel = pygame.Rect(
                first_panel_x + team_id * (panel_width + panel_gap),
                ScreenY // 2 + 115,
                panel_width,
                panel_height,
            )
            pygame.draw.rect(
                display, (12, 20, 32), score_panel, border_radius=8
            )
            pygame.draw.rect(
                display, team_color, score_panel, 2, border_radius=8
            )
            header = KillFeedFont.render(
                f"{team_name} 킬 순위", True, team_color
            )
            display.blit(header, (score_panel.left + 16, score_panel.top + 10))
            stat_header = KillFeedFont.render("처치 / 사망", True, team_color)
            display.blit(
                stat_header,
                (score_panel.right - stat_header.get_width() - 16, score_panel.top + 10),
            )
            for rank, (player_id, name, score) in enumerate(rows, start=1):
                row_y = score_panel.top + 44 + (rank - 1) * 34
                local_row = str(player_id) == str(network.player_id)
                text_color = (255, 245, 190) if local_row else (245, 245, 245)
                rank_text = KillFeedFont.render(
                    f"{rank:>2}.", True, text_color
                )
                name_text = KillFeedFont.render(name, True, text_color)
                score_text = KillFeedFont.render(str(score), True, text_color)
                deaths = int(server_players.get(player_id, {}).get("death_count", 0))
                deaths_text = KillFeedFont.render(str(deaths), True, text_color)
                max_name_width = max(
                    1,
                    score_panel.width
                    - 70
                    - score_text.get_width()
                    - deaths_text.get_width()
                    - 58,
                )
                if name_text.get_width() > max_name_width:
                    name_text = pygame.transform.smoothscale(
                        name_text,
                        (
                            max_name_width,
                            max(
                                1,
                                round(
                                    name_text.get_height()
                                    * max_name_width
                                    / name_text.get_width()
                                ),
                            ),
                        ),
                    )
                display.blit(
                    rank_text,
                    (score_panel.left + 16, row_y),
                )
                display.blit(
                    name_text,
                    (score_panel.left + 70, row_y),
                )
                display.blit(
                    score_text,
                    (
                        score_panel.right
                        - score_text.get_width()
                        - deaths_text.get_width()
                        - 34,
                        row_y,
                    ),
                )
                display.blit(
                    deaths_text,
                    (score_panel.right - deaths_text.get_width() - 18, row_y),
                )

    guide_text = "Space: 다시 대기열 참가   ESC: 메인 메뉴"
    if not is_deathmatch_result and not is_flagdown_result:
        local_stats = server_players.get(network.player_id, {})
        local_kills = int(local_stats.get("kill_count", 0))
        local_deaths = int(local_stats.get("death_count", 0))
        stats_text = GuiFont.render(
            f"처치 {local_kills}  ·  사망 {local_deaths}",
            True,
            (255, 245, 210),
        )
        display.blit(
            stats_text,
            stats_text.get_rect(center=(ScreenX // 2, ScreenY // 2 + 28)),
        )
    guide = result_text_cache.get(guide_text)
    if guide is None:
        guide = GuiFont.render(guide_text, True, (255, 255, 255))
        result_text_cache[guide_text] = guide
    guide_y = ScreenY - 36 if is_deathmatch_result or is_flagdown_result else ScreenY // 2 + 70
    display.blit(guide, guide.get_rect(center=(ScreenX // 2, guide_y)))


def handle_quit(_event, _mouse_pos):
    global running
    if ScreenState == "GameView" and not local_match:
        request_game_exit()
        return
    running = False


def break_stealth_on_attack():
    global stealth_until
    if stealth_until > pygame.time.get_ticks():
        stealth_until = 0


def _start_teleport_visual(x, y, now):
    frames = IML.GetBlinkFrames()
    if not frames:
        return
    animation = FrameAnimation(frames, max(1, 900 // len(frames)), loop=False)
    animation.start(now)
    teleport_animations.append({"x": x, "y": y, "animation": animation})


def activate_quick_slot(key, reinstall=False):
    global reverse_request_id, pending_reverse_shot
    global system_message, vision_shape_override, vision_skill_until, shield_hp, shield_token, shield_until, stealth_until, stealth_token, screen_shake, next_mine_request_id
    global shield_warning_particle_at
    global flaregun_used, grab_hook_id
    slot_name = _quick_slot_name_for_key(key)
    if slot_name is None:
        return
    if my_player.Hp <= 0:
        system_message = "부활할 때까지 스킬을 사용할 수 없습니다."
        return
    slot = next((slot for slot in quick_slots if slot.key_name == slot_name), None)
    if not slot or not slot.assigned_skill:
        system_message = f"[{slot_name}] 슬롯이 비어있습니다."
        return

    skill_name = slot.assigned_skill
    if selected_game_mode == GAME_MODE_FLAGDOWN and not practice_mode_active:
        if flagdown_phase != "active":
            system_message = "라운드 전환 중에는 스킬을 사용할 수 없습니다."
            return
        if skill_name in flagdown_banned_skills:
            system_message = f"이번 세트에서 이미 사용한 스킬입니다: {skill_name}"
            return
    if not local_match and not admin_panel.skills:
        system_message = "관리자가 스킬 사용을 제한했습니다."
        return
    now = pygame.time.get_ticks()
    if now < local_stun_until:
        system_message = "기절 중에는 스킬을 사용할 수 없습니다."
        return
    if skill_name == REVERSE_SKILL_NAME:
        remaining = skill_cooldowns.get(skill_name, 0) - now
        if remaining > 0:
            system_message = f"반전탄 재사용 대기: {remaining / 1000:.1f}초"
            return
        aim_x, aim_y = get_mouse_world_position(CameraPosX, CameraPosY)
        dx, dy = aim_x - my_player.rect.centerx, aim_y - my_player.rect.centery
        if math.hypot(dx, dy) < 1e-8:
            return
        reverse_request_id += 1
        pending_reverse_shot = {"id": reverse_request_id, "dx": dx, "dy": dy}
        skill_cooldowns[skill_name] = now + REVERSE_COOLDOWN_MS
        break_stealth_on_attack()
        system_message = "반전탄 발사!"
        return
    if skill_name == "그랩":
        if now < skill_cooldowns.get(skill_name, 0):
            remain = (skill_cooldowns[skill_name] - now) / 1000
            system_message = f"그랩 재사용 대기: {remain:.1f}초"
            return
        if grab_hook.is_active:
            system_message = "그랩 투사체를 회수할 때까지 기다려 주세요."
            return
        start_x, start_y = my_player.rect.center
        target_x, target_y = get_mouse_world_position(CameraPosX, CameraPosY)
        direction_x = target_x - start_x
        direction_y = target_y - start_y
        if math.hypot(direction_x, direction_y) <= 1e-9:
            direction_x = -1 if my_player.facing_left else 1
            direction_y = 0
        grab_hook_id += 1
        if not grab_hook.launch(
            my_player, (start_x, start_y), (direction_x, direction_y), grab_hook_id
        ):
            system_message = "그랩 방향을 계산하지 못했습니다."
            return
        skill_cooldowns[skill_name] = now + GRAB_COOLDOWN_MS
        direction_length = math.hypot(direction_x, direction_y)
        direction_x /= direction_length
        direction_y /= direction_length
        pending_spectator_skill_events.append({
            "skill": skill_name,
            "x": start_x,
            "y": start_y,
            "target_x": min(
                TileGene.map_width * TileGene.tile_size - 1,
                max(0, start_x + direction_x * GRAB_MAX_RANGE),
            ),
            "target_y": min(
                TileGene.map_height * TileGene.tile_size - 1,
                max(0, start_y + direction_y * GRAB_MAX_RANGE),
            ),
        })
        if not (practice_mode_active or local_match):
            pending_hook_launch_requests.append({"hook_id": grab_hook_id})
        break_stealth_on_attack()
        particles.emit(
            start_x, start_y, (255, 190, 85),
            count=14, speed=85, lifetime=320, size=5,
        )
        system_message = "그랩 발사!"
        return
    if skill_name == "지뢰" and now < skill_cooldowns.get(skill_name, 0):
        remain = (skill_cooldowns[skill_name] - now) / 1000
        system_message = f"지뢰 설치 재사용 대기: {remain:.1f}초"
        return
    if skill_name == "플레어건":
        if my_player.Hp <= 0:
            system_message = "사망 또는 리스폰 중에는 플레어건을 사용할 수 없습니다."
            return
        target_x, target_y = get_mouse_world_position(CameraPosX, CameraPosY)
        if not launch_flare_supplies(target_x, target_y, now):
            system_message = "보급품을 놓을 안전한 위치가 없어 플레어건을 보존했습니다."
            return
        break_stealth_on_attack()
        pending_spectator_skill_events.append({
            "skill": skill_name,
            "x": my_player.X + my_player.rect.width / 2,
            "y": my_player.Y + my_player.rect.height / 2,
        })
        remove_skill_from_inventory(skill_name)
        flaregun_used = True
        system_message = "플레어 발사! 지정 위치에 보급품이 떨어집니다."
        return
    if skill_name == "자폭" and my_player.Hp <= 0:
        system_message = "사망 또는 리스폰 중에는 자폭을 사용할 수 없습니다."
        return
    if skill_name == "영혼탄환":
        if now < skill_cooldowns.get(skill_name, 0):
            remain = (skill_cooldowns[skill_name] - now) / 1000
            system_message = f"영혼탄환 재사용 대기: {remain:.1f}초"
            return
        center_x, center_y = get_player_world_center(
            my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height()
        )
        target_x, target_y = screen_to_world(
            *get_aim_mouse_position(AimCameraPosX, AimCameraPosY),
            AimCameraPosX, AimCameraPosY, camera_zoom,
        )
        angle = math.atan2(target_y - center_y, target_x - center_x)
        spirit_bullet = Bullet(
            12,
            damage=WEAPONS["spirit_trial"].damage,
            owner_id=network.player_id,
            weapon_id="spirit_trial",
        )
        spirit_bullet.launch(
            center_x,
            center_y,
            center_x + math.cos(angle) * BULLET_TARGET_DISTANCE,
            center_y + math.sin(angle) * BULLET_TARGET_DISTANCE,
            speed=WEAPONS["spirit_trial"].bullet_speed,
        )
        _assign_client_bullet_token(spirit_bullet)
        spirit_bullet.just_fired = True
        bullets.append(spirit_bullet)
        skill_cooldowns[skill_name] = now + SPIRIT_TRIAL_COOLDOWN_MS
        break_stealth_on_attack()
        pending_spectator_skill_events.append({
            "skill": skill_name,
            "x": center_x,
            "y": center_y,
            "target_x": target_x,
            "target_y": target_y,
        })
        particles.emit(
            center_x + math.cos(angle) * 38,
            center_y + math.sin(angle) * 38,
            (95, 220, 255),
            count=34,
            speed=150,
            lifetime=750,
            size=7,
            gravity=-18,
        )
        particles.ring(
            center_x, center_y, (170, 240, 255),
            count=28, radius=48, lifetime=550, size=4,
        )
        system_message = "영혼탄환 발사! 적중하면 분신이 소환됩니다."
        return
    direct_teleport = skill_name == "텔포"
    if direct_teleport and now < skill_cooldowns.get(skill_name, 0):
        remain = (skill_cooldowns[skill_name] - now) / 1000
        system_message = f"텔포 재사용 대기: {remain:.1f}초"
        return
    if (
        skill_name not in ("텔포", "지뢰")
        and now < skill_cooldowns.get(skill_name, 0)
    ):
        remain = (skill_cooldowns[skill_name] - now) / 1000
        system_message = f"{skill_name} 재사용 대기: {remain:.1f}초"
        return

    if skill_name not in ("텔포", "지뢰"):
        cooldown = (
            STEALTH_COOLDOWN_MS
            if skill_name == "은신"
            else SKILL_COOLDOWN_MS + 10000
            if skill_name == "매의 눈"
            else SHIELD_COOLDOWN_MS
            if skill_name == "보호막"
            else STUN_COOLDOWN_MS
            if skill_name == "기절탄"
            else SUICIDE_COOLDOWN_MS
            if skill_name == "자폭"
            else SKILL_COOLDOWN_MS
        )
        skill_cooldowns[skill_name] = now + cooldown
    if skill_name not in ("폭탄받아라!", "자폭"):
        play_effect_sound(skill_sounds.get(skill_name), skill_name)
    if skill_name not in ("자폭", "텔포"):
        pending_spectator_skill_events.append({
            "skill": skill_name,
            "x": my_player.X + my_player.rect.width / 2,
            "y": my_player.Y + my_player.rect.height / 2,
        })
    if skill_name == "기절탄":
        if not fire_stun_bullet():
            skill_cooldowns.pop(skill_name, None)
        return
    if skill_name == "폭탄받아라!":
        target_x, target_y = get_mouse_world_position(CameraPosX, CameraPosY)
        player_x, player_y = get_player_world_center(
            my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height()
        )
        vision = weapon_state.config
        weapon_visible = TileGene.is_point_visible_from(
            player_x,
            player_y,
            target_x,
            target_y,
            vision.vision_radius,
            vision_shape=vision_shape_override or vision.vision_shape,
            direction_angle=Weapon_Angle,
            fov_angle=vision.vision_fov,
            vision_width=vision.vision_width,
        )
        base_visible = TileGene.is_point_visible_from(
            player_x, player_y, target_x, target_y,
            PLAYER_BASE_VISION_RADIUS,
            vision_shape=VISION_CIRCLE,
        )
        ward_visible = any(
            TileGene.is_point_visible_from(
                ward_x, ward_y, target_x, target_y, WARD_VISION_RADIUS,
                vision_shape=VISION_CIRCLE,
            )
            for ward_x, ward_y in wards
        )
        if not (weapon_visible or base_visible or ward_visible):
            skill_cooldowns.pop(skill_name, None)
            system_message = "밝은 시야 안에만 폭탄을 던질 수 있습니다."
            return
        break_stealth_on_attack()
        active_bombs.append({
            "x": target_x, "y": target_y, "explode_at": now + BOMB_DELAY_MS,
            "bomb_id": now, "skill_source": skill_name, "just_armed": True,
        })
        schedule_effect_sound(
            skill_sounds.get(skill_name),
            skill_name,
            BOMB_SOUND_DELAY_MS,
            now=now,
        )
        particles.emit(target_x, target_y, (255, 190, 40), count=18, speed=55, lifetime=500, size=6)
        particles.ring(target_x, target_y, (255, 220, 80), radius=35, lifetime=450)
        system_message = "폭탄을 설치했습니다."
    elif skill_name == "지뢰":
        mine_count = sum(
            str(mine.get("owner_id")) == str(network.player_id)
            for mine in active_mines
        ) + len(pending_mine_placements)
        if mine_count >= MINE_MAX_COUNT:
            system_message = f"지뢰 설치 한도에 도달했습니다. ({MINE_MAX_COUNT}/{MINE_MAX_COUNT})"
            return
        target_x, target_y = get_mouse_world_position(CameraPosX, CameraPosY)
        mine_rect = pygame.Rect(0, 0, 16, 16)
        mine_rect.center = (round(target_x), round(target_y))
        if TileGene.check_collision(mine_rect):
            skill_cooldowns.pop(skill_name, None)
            system_message = "벽 안에는 지뢰를 설치할 수 없습니다."
            return
        break_stealth_on_attack()
        if practice_mode_active or debug_mode:
            active_mines.append({
                "x": target_x,
                "y": target_y,
                "owner_id": network.player_id,
                "armed_at": now + MINE_ARM_DELAY_MS,
            })
        else:
            pending_mine_placements.append({
                "request_id": next_mine_request_id,
                "x": target_x,
                "y": target_y,
            })
            next_mine_request_id += 1
        skill_cooldowns[skill_name] = now + MINE_COOLDOWN_MS
        particles.emit(
            target_x, target_y, (230, 175, 85),
            count=26, speed=65, lifetime=650, size=5,
        )
        particles.ring(
            target_x, target_y, (255, 215, 125),
            count=20, radius=30, lifetime=550, size=4,
        )
        mine_count = sum(
            str(mine.get("owner_id")) == str(network.player_id)
            for mine in active_mines
        ) + len(pending_mine_placements)
        system_message = f"지뢰 설치 완료 ({mine_count}/{MINE_MAX_COUNT})"
    elif skill_name == "자폭":
        center_x, center_y = get_player_world_center(
            my_player.X,
            my_player.Y,
            IML.Player.get_width(),
            IML.Player.get_height(),
        )
        active_bombs.append({
            "x": center_x,
            "y": center_y,
            "bomb_id": now, "skill_source": skill_name, "just_armed": True,
            "explode_at": now + SUICIDE_FUSE_MS,
            "fuse_ms": SUICIDE_FUSE_MS,
            "radius": SUICIDE_RADIUS,
            "damage": SUICIDE_DAMAGE,
            "self_destruct": True,
        })
        if selected_game_mode == GAME_MODE_FLAGDOWN and not practice_mode_active:
            pending_flagdown_used_skills.append(skill_name)
        schedule_effect_sound(
            skill_sounds.get(skill_name),
            skill_name,
            SUICIDE_SOUND_DELAY_MS,
            now=now,
        )
        break_stealth_on_attack()
        particles.emit(
            center_x,
            center_y,
            (255, 75, 45),
            count=36,
            speed=95,
            lifetime=SUICIDE_FUSE_MS,
            size=7,
            gravity=-12,
        )
        particles.ring(
            center_x,
            center_y,
            (255, 170, 65),
            count=40,
            radius=SUICIDE_RADIUS,
            lifetime=SUICIDE_FUSE_MS,
            size=5,
        )
        system_message = "자폭 준비! 1초 후 넓은 범위에 큰 피해를 주고 자신도 사망합니다."
    elif skill_name == "매의 눈":
        vision_shape_override = VISION_CIRCLE
        vision_skill_until = now + VISION_DURATION_MS
        vision_center_x, vision_center_y = get_player_world_center(
            my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height()
        )
        particles.ring(
            vision_center_x,
            vision_center_y,
            (120, 220, 255), count=40, radius=140, lifetime=900, size=5,
        )
        particles.ring(
            vision_center_x,
            vision_center_y,
            (190, 245, 255), count=28, radius=80, lifetime=700, size=4,
        )
        particles.emit(
            vision_center_x,
            vision_center_y,
            (150, 225, 255),
            count=26,
            speed=95,
            lifetime=1000,
            size=4,
            gravity=-30,
        )
        system_message = "3초 동안 최대 사거리의 360도 시야를 확보합니다."
    elif skill_name == "보호막":
        shield_token += 1
        shield_hp = SHIELD_HP
        shield_until = now + SHIELD_DURATION_MS
        shield_warning_particle_at = now
        particles.ring(
            my_player.X + my_player.rect.width / 2,
            my_player.Y + my_player.rect.height / 2,
            (100, 220, 255), count=28, radius=55, lifetime=700, size=5,
        )
        particles.ring(
            my_player.X + my_player.rect.width / 2,
            my_player.Y + my_player.rect.height / 2,
            (190, 250, 255), count=36, radius=78, lifetime=900, size=4,
        )
        particles.emit(
            my_player.X + my_player.rect.width / 2,
            my_player.Y + my_player.rect.height / 2,
            (100, 220, 255),
            count=20,
            speed=75,
            lifetime=800,
            size=4,
        )
        system_message = (
            f"보호막 {SHIELD_HP} 생성. {SHIELD_DURATION_MS // 1000}초 동안 유지되며 "
            f"{SHIELD_COOLDOWN_MS // 1000}초 후 다시 사용할 수 있습니다."
        )
    elif skill_name == "은신":
        stealth_until = now + STEALTH_DURATION_MS
        stealth_token += 1
        particles.emit(
            my_player.X + my_player.rect.width / 2,
            my_player.Y + my_player.rect.height / 2,
            (180, 190, 255),
            count=24,
            speed=70,
            lifetime=650,
            size=5,
        )
        particles.ring(
            my_player.X + my_player.rect.width / 2,
            my_player.Y + my_player.rect.height / 2,
            (210, 220, 255), count=32, radius=72, lifetime=800, size=4,
        )
        particles.emit(
            my_player.X + my_player.rect.width / 2,
            my_player.Y + my_player.rect.height / 2,
            (225, 235, 255), count=18, speed=115, lifetime=900, size=3, gravity=-35,
        )
        particles.ring(
            my_player.X + my_player.rect.width / 2,
            my_player.Y + my_player.rect.height / 2,
            (170, 205, 255), count=44, radius=92, lifetime=950, size=4,
        )
        system_message = "4.5초 동안 적에게 완전히 보이지 않습니다."
    elif skill_name == "와드":
        target_x, target_y = get_mouse_world_position(CameraPosX, CameraPosY)
        target_rect = pygame.Rect(0, 0, 16, 16)
        target_rect.center = (round(target_x), round(target_y))
        if TileGene.check_collision(target_rect):
            skill_cooldowns.pop(skill_name, None)
            system_message = "벽 안에는 와드를 설치할 수 없습니다."
            return
        wards.append((target_x, target_y))
        if len(wards) > WARD_MAX_COUNT:
            wards.pop(0)
        particles.ring(target_x, target_y, (120, 240, 255), count=18, radius=28, lifetime=650, size=4)
        system_message = f"와드를 설치했습니다. 현재 {len(wards)}/{WARD_MAX_COUNT}개"
    elif direct_teleport:
        target_x, target_y = get_mouse_world_position(CameraPosX, CameraPosY)
        old_x = my_player.X + my_player.rect.width / 2
        old_y = my_player.Y + my_player.rect.height / 2
        delta_x = target_x - old_x
        delta_y = target_y - old_y
        target_distance = math.hypot(delta_x, delta_y)
        if target_distance > TELEPORT_MAX_DISTANCE:
            scale = TELEPORT_MAX_DISTANCE / target_distance
            target_x = old_x + delta_x * scale
            target_y = old_y + delta_y * scale
            target_distance = TELEPORT_MAX_DISTANCE
        landing = TileGene.find_teleport_landing(
            target_x,
            target_y,
            target_x - old_x,
            target_y - old_y,
            my_player.rect.width,
            my_player.rect.height,
            max_distance=TELEPORT_MAX_DISTANCE - target_distance,
        )
        if landing is not None and math.hypot(
            landing[0] - old_x, landing[1] - old_y
        ) > TELEPORT_MAX_DISTANCE:
            landing = None
        if landing is None:
            system_message = "벽이나 맵 밖을 피해 착지할 위치가 없습니다."
            return
        target_x, target_y = landing
        landing_x = target_x - my_player.rect.width / 2
        landing_y = target_y - my_player.rect.height / 2
        if my_player._position_collides(
            landing_x, landing_y
        ) or _is_enemy_flagdown_base_position(
            landing_x, landing_y, my_player.rect.width, my_player.rect.height
        ):
            system_message = "상대팀 기지 안에는 순간이동할 수 없습니다."
            return
        pending_spectator_skill_events.append({
            "skill": skill_name,
            "x": old_x,
            "y": old_y,
            "target_x": target_x,
            "target_y": target_y,
        })
        _start_teleport_visual(old_x, old_y, now)
        _start_teleport_visual(target_x, target_y, now)
        my_player.X = target_x - my_player.rect.width / 2
        my_player.Y = target_y - my_player.rect.height / 2
        my_player.rect.topleft = (round(my_player.X), round(my_player.Y))
        my_player._update_hitboxes()
        particles.emit(
            old_x, old_y, (180, 255, 180),
            count=30, speed=110, lifetime=650, size=5,
        )
        particles.ring(
            old_x, old_y, (180, 255, 180),
            count=22, radius=42, lifetime=500, size=4,
        )
        particles.emit(
            target_x, target_y, (180, 255, 180),
            count=36, speed=120, lifetime=750, size=5,
        )
        particles.ring(
            target_x, target_y, (210, 255, 210),
            count=28, radius=52, lifetime=650, size=4,
        )
        skill_cooldowns["텔포"] = now + TELEPORT_COOLDOWN_MS
        system_message = (
            f"순간이동: 지정한 위치로 이동했습니다. "
            f"{TELEPORT_COOLDOWN_MS / 1000:g}초 후 다시 사용할 수 있습니다."
        )
def select_weapon(weapon_id):
    global system_message, vision_shape_override, main_weapon_id
    global weapon_fire_until, weapon_smoke_until, knife_attack_until, screen_shake
    global bat_equip_sound_played
    if (
        weapon_state.unlimited_ammo
        and weapon_state.is_reloading_now()
        and weapon_id != weapon_state.weapon_id
    ):
        system_message = "재장전 중에는 무기를 변경할 수 없습니다."
        return
    if ScreenState not in ("GameView", "PracticeView"):
        if weapon_id in PRIMARY_WEAPON_IDS:
            main_weapon_id = weapon_id
    elif not debug_mode and weapon_id not in (
        main_weapon_id,
        "pistol",
        "knife",
        third_weapon_id,
    ):
        system_message = "게임 중에는 선택한 주무기, 권총, 칼, 4번 유니크 무기만 사용할 수 있습니다."
        return
    should_play_bat_equip_sound = (
        weapon_id == "bat"
        and weapon_state.weapon_id != "bat"
        and not bat_equip_sound_played
    )
    if weapon_state.select(weapon_id):
        vision_shape_override = None
        visibility_polygon_cache.clear()
        weapon_fire_until = 0
        weapon_smoke_until = 0
        knife_attack_until = 0
        screen_shake = 0
        system_message = f"무기 변경: {weapon_state.config.name}"
        if should_play_bat_equip_sound:
            bat_equip_sound_played = True
            play_weapon_sound(weapon_sounds, "bat_equip")


def reload_weapon():
    global system_message
    if weapon_state.is_reloading_now():
        system_message = "이미 재장전 중입니다."
        return
    if weapon_state.config.projectile and weapon_state.magazine_ammo >= weapon_state.config.magazine_size:
        system_message = "탄창이 이미 가득 찼습니다."
        return
    if (
        weapon_state.config.projectile
        and not weapon_state.infinite_reserve
        and weapon_state.reserve_ammo <= 0
    ):
        system_message = "예비 탄약이 없습니다."
        return

    if weapon_state.start_reload():
        system_message = f"{weapon_state.config.name} 재장전 중..."
        sound_id = WEAPON_RELOAD_SOUND_IDS.get(weapon_state.weapon_id)
        if sound_id is not None:
            play_weapon_sound(weapon_sounds, sound_id)
    else:
        system_message = "재장전할 탄환이 없습니다."


def activate_skill_or_reload(key):
    slot_name = _quick_slot_name_for_key(key)
    slot = next((slot for slot in quick_slots if slot.key_name == slot_name), None)
    if slot and slot.assigned_skill:
        activate_quick_slot(key)
    elif key == get_key("skill_action"):
        teleport_slot = next(
            (slot for slot in quick_slots if slot.assigned_skill == "텔포"),
            None,
        )
        if teleport_slot is not None:
            teleport_key = get_key(f"slot_{teleport_slot.key_name.lower()}")
            activate_quick_slot(teleport_key)
        else:
            teleport_slot = quick_slots[0]
            previous_skill = teleport_slot.assigned_skill
            teleport_slot.assigned_skill = "텔포"
            try:
                activate_quick_slot(get_key("slot_q"))
            finally:
                teleport_slot.assigned_skill = previous_skill
    else:
        reload_weapon()


def _quick_slot_name_for_key(key):
    """Return a slot label only when the key is bound to an actual skill slot."""
    return next(
        (
            slot.key_name
            for slot in quick_slots
            if get_key(f"slot_{slot.key_name.lower()}") == key
        ),
        None,
    )


def remove_nearest_mine_or_ward():
    """Remove the closest mine or ward within range of the player."""
    global system_message
    target_x, target_y = get_player_world_center(
        my_player.X,
        my_player.Y,
        IML.Player.get_width(),
        IML.Player.get_height(),
    )
    device_interaction_range = TileGene.tile_size * 1.5
    nearest_distance = float("inf")
    nearest_mine = None
    nearest_ward_index = None
    nearest_enemy_ward = None
    local_mine_removal = practice_mode_active or debug_mode
    for mine in active_mines:
        if not isinstance(mine, dict):
            continue
        if str(mine.get("owner_id")) != str(network.player_id):
            continue
        mine_id = mine.get("mine_id")
        if not local_mine_removal and (
            not isinstance(mine_id, int)
            or isinstance(mine_id, bool)
            or mine_id <= 0
        ):
            continue
        try:
            mine_x = float(mine["x"])
            mine_y = float(mine["y"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(mine_x) or not math.isfinite(mine_y):
            continue
        distance = math.hypot(target_x - mine_x, target_y - mine_y)
        if (
            distance <= device_interaction_range
            and distance < nearest_distance
        ):
            nearest_distance = distance
            nearest_mine = mine
            nearest_ward_index = None
    for index, ward in enumerate(wards):
        try:
            ward_x, ward_y = map(float, ward)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(ward_x) or not math.isfinite(ward_y):
            continue
        distance = math.hypot(target_x - ward_x, target_y - ward_y)
        if (
            distance <= device_interaction_range
            and distance < nearest_distance
        ):
            nearest_distance = distance
            nearest_ward_index = index
            nearest_mine = None
    if not local_mine_removal:
        own_team = server_players.get(network.player_id, {}).get("team_id")
        for owner_id, player_info in server_players.items():
            if str(owner_id) == str(network.player_id) or player_info.get("hp", 0) <= 0:
                continue
            if selected_game_mode == GAME_MODE_FLAGDOWN and player_info.get("team_id") == own_team:
                continue
            for ward in player_info.get("wards", []):
                try:
                    ward_x, ward_y = map(float, ward)
                except (TypeError, ValueError, OverflowError):
                    continue
                distance = math.hypot(target_x - ward_x, target_y - ward_y)
                if (
                    distance <= WARD_REMOVE_RANGE
                    and distance < nearest_distance
                ):
                    nearest_distance = distance
                    nearest_enemy_ward = (owner_id, ward_x, ward_y)
                    nearest_ward_index = None
                    nearest_mine = None
    if nearest_mine is not None:
        mine_id = nearest_mine.get("mine_id")
        if local_mine_removal:
            active_mines.remove(nearest_mine)
        elif mine_id not in pending_mine_removal_requests:
            pending_mine_removal_requests.append(mine_id)
            system_message = "지뢰 제거 요청을 보냈습니다."
        else:
            system_message = "지뢰 제거 요청을 이미 보냈습니다."
        if local_mine_removal:
            system_message = "지뢰를 제거했습니다."
        return
    if nearest_ward_index is not None:
        wards.pop(nearest_ward_index)
        system_message = "와드를 제거했습니다."
        return
    if nearest_enemy_ward is not None:
        owner_id, ward_x, ward_y = nearest_enemy_ward
        request = {"owner_id": owner_id, "x": ward_x, "y": ward_y}
        if request not in pending_ward_damage_requests:
            pending_ward_damage_requests.append(request)
            system_message = f"상대 와드 공격 ({WARD_HP}회 필요)"
        else:
            system_message = "와드 공격 요청을 처리 중입니다."
        return
    system_message = "주변에 제거할 지뢰나 와드가 없습니다."


def handle_key_event(event, _mouse_pos):
    global inventory_open, debug_mode, system_message, show_hitboxes
    global coordinate_overlay_enabled, minimap_visible
    global third_weapon_id
    global practice_weapon_selection
    # F3은 연습 모드에서만 더미를 즉시 재소환하며 키 설정 대상에서 제외합니다.
    if (
        event.key == pygame.K_F3
        and ScreenState == "PracticeView"
        and selected_game_mode == GAME_MODE_DEBUG
    ):
        respawn_training_dummy()
        return
    if event.key == get_key("toggle_minimap"):
        minimap_visible = not minimap_visible
        return
    if event.key == pygame.K_F8:
        coordinate_overlay_enabled = not coordinate_overlay_enabled
        return
    if (
        my_player.Hp <= 0
        and selected_game_mode == GAME_MODE_DEATHMATCH
        and event.key != pygame.K_ESCAPE
    ):
        return
    weapon_id = None
    if ScreenState in ("GameView", "PracticeView"):
        if event.key == pygame.K_1:
            weapon_id = main_weapon_id
        elif event.key == pygame.K_2:
            weapon_id = "pistol"
        elif event.key == pygame.K_3:
            weapon_id = "knife"
        elif event.key == pygame.K_4 and ScreenState == "PracticeView":
            practice_weapon_selection = next_special_weapon_id(
                practice_weapon_selection
            )
            third_weapon_id = practice_weapon_selection
            if third_weapon_id is None:
                system_message = "선택할 특수 무기가 없습니다."
                return
            weapon_state.reset_weapon_ammo(third_weapon_id)
            select_weapon(third_weapon_id)
            return
        elif event.key == pygame.K_4:
            if third_weapon_id:
                weapon_id = third_weapon_id
            else:
                system_message = "유니크 보급품을 획득하면 4번 키로 사용할 수 있습니다."
                return
    elif event.key in (pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4):
        weapon_id = PRIMARY_WEAPON_IDS[event.key - pygame.K_1]
    if weapon_id is not None:
        select_weapon(weapon_id)
        return

    if event.key == pygame.K_F10:
        if selected_game_mode == GAME_MODE_NORMAL or selected_game_mode == GAME_MODE_FLAGDOWN:
            debug_mode = False
            system_message = "일반전에서는 디버그 모드를 사용할 수 없습니다."
            return
        debug_mode = not debug_mode
        if debug_mode:
            owned_skills.update(SKILL_BOOK)
            refresh_skill_inventory()
            system_message = "디버그 모드: 모든 스킬 사용 가능"
        else:
            system_message = "디버그 모드 해제"
        return

    if event.key == pygame.K_F9:
        show_hitboxes = not show_hitboxes
        system_message = f"히트박스 표시: {'켜짐' if show_hitboxes else '꺼짐'}"
        return

    slot_key_names = {
        get_key("slot_q"): "Q",
        get_key("slot_e"): "E",
        get_key("slot_t"): "T",
    }
    if inventory_open and event.key in slot_key_names:
        skill_name, assigned = bind_selected_skill(slot_key_names[event.key])
        if skill_name is not None:
            system_message = (
                f"[{skill_name}] 스킬을 [{slot_key_names[event.key]}] 슬롯에 장착했습니다."
                if assigned else f"[{skill_name}]은 이미 다른 퀵슬롯에 장착되어 있습니다."
            )
            return

    key_actions = {
        pygame.K_ESCAPE: lambda _key: request_game_exit(),
        get_key("skill_inventory"): lambda _key: toggle_inventory(),
        get_key("use_healing"): lambda _key: use_healing_item(),
        get_key("vision"): lambda _key: cycle_vision_shape(),
        get_key("slot_q"): lambda _key: activate_quick_slot(
            _key, reinstall=bool(event.mod & pygame.KMOD_SHIFT)
        ),
        get_key("slot_e"): lambda _key: activate_quick_slot(
            _key, reinstall=bool(event.mod & pygame.KMOD_SHIFT)
        ),
        get_key("slot_t"): lambda _key: activate_quick_slot(
            _key, reinstall=bool(event.mod & pygame.KMOD_SHIFT)
        ),
        get_key("reload"): lambda _key: reload_weapon(),
        get_key("skill_action"): lambda _key: activate_skill_or_reload(_key),
        get_key("remove_device"): lambda _key: remove_nearest_mine_or_ward(),
    }
    key_action = key_actions.get(event.key)
    if key_action is not None:
        key_action(event.key)


def leave_game_to_main():
    """현재 게임과 로비 상태를 정리하고 메인 화면으로 돌아갑니다."""
    global ScreenState, local_match, debug_mode, selected_game_mode
    if not local_match:
        response = leave_lobby()
        if response.get("type") == "match_defeat":
            show_defeat()
            return
    else:
        reset_match_state()
    local_match = False
    debug_mode = False
    selected_game_mode = GAME_MODE_NORMAL
    ScreenState = "MainView"


def return_to_normal_lobby():
    global ScreenState, local_match, debug_mode, selected_game_mode
    leave_lobby()
    local_match = False
    debug_mode = False
    selected_game_mode = GAME_MODE_NORMAL
    network.last_lobby_request_at = 0
    ScreenState = "LoadingView"


def requeue_after_match():
    """경기 상태를 초기화하고 같은 모드의 로비 대기열로 다시 보냅니다."""
    if local_match:
        start_practice_match()
        return
    selected_mode = selected_game_mode
    leave_lobby()
    begin_lobby_join(selected_mode)


def request_game_exit(show_confirmation=False):
    global ScreenState, exit_confirm_return_state
    if local_match and not show_confirmation:
        leave_game_to_main()
        return
    exit_confirm_return_state = ScreenState
    ScreenState = "ExitConfirmView"


def toggle_inventory():
    global inventory_open
    if (
        selected_game_mode == GAME_MODE_FLAGDOWN
        and ScreenState == "GameView"
        and flagdown_phase == "active"
    ):
        inventory_open = False
        clear_selected_skill()
        return
    inventory_open = not inventory_open
    if not inventory_open:
        clear_selected_skill()


def cycle_vision_shape():
    """V 키로 현재 시야 모양을 순서대로 변경합니다."""
    global vision_shape_index, vision_shape_override, system_message
    if ScreenState in ("GameView", "PracticeView") and not debug_mode:
        system_message = "시야 변경은 디버그 모드에서만 사용할 수 있습니다."
        return
    vision_shape_index = (vision_shape_index + 1) % len(vision_shapes)
    vision_shape_override = vision_shapes[vision_shape_index]
    shape_name = vision_shape_override
    system_message = f"시야 모양: {shape_name}" 


def _queue_melee_hit_events(center_x, center_y, attack_range, damage, weapon_id, angle=None):
    """Queue authoritative hit events for nearby players and linked clones."""
    player_hit_count = 0
    clone_hit_count = 0
    player_width = IML.Player.get_width()
    player_height = IML.Player.get_height()
    own_team = server_players.get(network.player_id, {}).get("team_id")
    for player_id, player_info in server_players.items():
        if str(player_id) == str(network.player_id) or is_hidden_player(player_info):
            continue
        if (
            selected_game_mode == GAME_MODE_FLAGDOWN
            and own_team in (0, 1)
            and player_info.get("team_id") == own_team
        ):
            continue
        enemy_center_x = player_info["posX"] + player_width / 2
        enemy_center_y = player_info["posY"] + player_height / 2
        dx = enemy_center_x - center_x
        dy = enemy_center_y - center_y
        in_sweep = (
            angle is None
            or dx * math.cos(math.radians(angle))
            + dy * math.sin(math.radians(angle)) >= 0
        )
        if in_sweep and (
            (center_x - enemy_center_x) ** 2 + (center_y - enemy_center_y) ** 2
            <= attack_range ** 2
        ):
            pending_hit_events.append({
                "target_id": player_id,
                "attacker_id": network.player_id,
                "damage": damage,
                "hit_part": "body",
                "weapon_id": weapon_id,
            })
            player_hit_count += 1

    for clone in linked_clones:
        if (
            math.hypot(center_x - clone["x"], center_y - clone["y"])
            <= attack_range + player_width / 2
        ):
            pending_hit_events.append({
                "target_id": f"clone:{clone['clone_id']}",
                "target_kind": "clone",
                "clone_id": clone["clone_id"],
                "attacker_id": network.player_id,
                "damage": damage,
                "hit_part": "body",
                "weapon_id": weapon_id,
            })
            clone_hit_count += 1
    return player_hit_count, clone_hit_count


def _trigger_hit_feedback(hit_x, hit_y, now, weapon_id):
    global screen_shake, knife_hitstop_until, knife_hitstop_frame
    global last_hit_sound_at
    shake = KNIFE_HIT_SHAKE if weapon_id == "knife" else HIT_SHAKE
    screen_shake = min(SCREEN_SHAKE_MAX, screen_shake + shake)
    if weapon_id == "knife" and now >= knife_hitstop_until:
        knife_hitstop_until = now + KNIFE_HITSTOP_MS
        knife_hitstop_frame = None
    particles.emit(
        hit_x,
        hit_y,
        (255, 215, 145) if weapon_id == "knife" else (255, 145, 105),
        count=18 if weapon_id == "knife" else 8,
        speed=120,
        lifetime=360,
        size=4,
        gravity=35,
    )
    if weapon_id == "Revolver_golden":
        particles.emit(
            hit_x,
            hit_y,
            (255, 225, 105),
            count=26,
            speed=175,
            lifetime=420,
            size=6,
            gravity=-16,
        )
        particles.ring(
            hit_x,
            hit_y,
            (255, 248, 200),
            count=22,
            radius=48,
            lifetime=360,
            size=4,
        )
    elif weapon_id == "knife":
        particles.ring(
            hit_x,
            hit_y,
            (255, 245, 205),
            count=14,
            radius=28,
            lifetime=260,
            size=3,
        )
    if now - last_hit_sound_at >= HIT_SOUND_COOLDOWN_MS:
        play_effect_sound(hit_effect_sound, "Hit.wav")
        last_hit_sound_at = now


def fire_knife():
    """칼과 배트로 근거리 범위 내의 적과 보물상자를 공격합니다."""
    global screen_shake, system_message, knife_attack_until
    global melee_attack_weapon_id
    global training_dummy_marked_until
    config = weapon_state.config
    attack_weapon_id = weapon_state.weapon_id
    attack_started_at = pygame.time.get_ticks()
    knife_attack_until = attack_started_at + MELEE_ATTACK_DURATION_MS
    melee_attack_weapon_id = attack_weapon_id
    animation = bat_animation if attack_weapon_id == "bat" else blade_animation
    if attack_weapon_id != "scythe":
        animation.start(attack_started_at)
    if attack_weapon_id == "knife":
        play_weapon_sound(weapon_sounds, "sword_swing")
    elif attack_weapon_id == "bat":
        play_weapon_sound(weapon_sounds, "bat_swing")

    center_x, center_y = get_player_world_center(
        my_player.X,
        my_player.Y,
        IML.Player.get_width(),
        IML.Player.get_height(),
    )

    knife_range = (
        125 if attack_weapon_id == "bat"
        else SCYTHE_RANGE if attack_weapon_id == "scythe"
        else MELEE_RANGE
    )

    treasure_rect = pygame.Rect(
        center_x - knife_range,
        center_y - knife_range,
        knife_range * 2,
        knife_range * 2,
    )
    nearby_treasure = TileGene.treasure_at(treasure_rect)
    if nearby_treasure:
        collect_treasure(nearby_treasure)

    player_hit_count, clone_hit_count = _queue_melee_hit_events(
        center_x,
        center_y,
        knife_range,
        config.damage,
        attack_weapon_id,
        Weapon_Angle if attack_weapon_id == "scythe" else None,
    )
    attacked_count = player_hit_count + clone_hit_count

    start_x = max(0, int((center_x - knife_range) // TileGene.tile_size))
    end_x = min(TileGene.map_width - 1, int((center_x + knife_range) // TileGene.tile_size))
    start_y = max(0, int((center_y - knife_range) // TileGene.tile_size))
    end_y = min(TileGene.map_height - 1, int((center_y + knife_range) // TileGene.tile_size))
    destroyed_furniture_count = 0
    for tile_y in range(start_y, end_y + 1):
        for tile_x in range(start_x, end_x + 1):
            tile_center = (
                (tile_x + 0.5) * TileGene.tile_size,
                (tile_y + 0.5) * TileGene.tile_size,
            )
            if (center_x - tile_center[0]) ** 2 + (center_y - tile_center[1]) ** 2 > knife_range ** 2:
                continue
            if TileGene.destroy_furniture(tile_x, tile_y, rebuild_surface=False):
                pending_furniture_destroys.append((tile_x, tile_y))
                destroyed_furniture_count += 1
    if destroyed_furniture_count:
        TileGene.refresh_world_surface(pending_furniture_destroys)

    dummy_hit = False
    if (practice_mode_active or debug_mode) and training_dummy is not None and training_dummy.Hp > 0:
        dummy_center_x = training_dummy.rect.centerx
        dummy_center_y = training_dummy.rect.centery
        dummy_dx = dummy_center_x - center_x
        dummy_dy = dummy_center_y - center_y
        dummy_in_sweep = (
            attack_weapon_id != "scythe"
            or dummy_dx * math.cos(math.radians(Weapon_Angle))
            + dummy_dy * math.sin(math.radians(Weapon_Angle)) >= 0
        )
        if (
            dummy_in_sweep
            and dummy_dx ** 2 + dummy_dy ** 2 <= knife_range ** 2
        ):
            previous_hp = training_dummy.Hp
            dummy_explosion = attack_weapon_id == "scythe" and attack_started_at < training_dummy_marked_until
            dummy_damage = int(config.damage) + (55 if dummy_explosion else 0)
            training_dummy.Hp = max(0, training_dummy.Hp - dummy_damage)
            if attack_weapon_id == "scythe":
                training_dummy_marked_until = 0 if dummy_explosion else attack_started_at + SCYTHE_MARK_DURATION_MS
                if dummy_explosion:
                    particles.ring(dummy_center_x, dummy_center_y, (255, 100, 35), count=30, radius=60, lifetime=650, size=5)
                    particles.emit(dummy_center_x, dummy_center_y, (255, 180, 55), count=36, speed=150, lifetime=700, size=6)
            dealt_damage = previous_hp - training_dummy.Hp
            damage_numbers.append({
                "x": dummy_center_x,
                "y": training_dummy.rect.top,
                "damage": dealt_damage,
                "color": (255, 255, 255),
                "started_at": pygame.time.get_ticks(),
                "lifetime": DAMAGE_TEXT_LIFETIME_MS,
            })
            if attack_weapon_id == "bat":
                launch = create_bat_launch(
                    {
                        "bat_launch": {
                            "x": dummy_center_x,
                            "y": dummy_center_y,
                            "direction_x": dummy_center_x - center_x,
                            "direction_y": dummy_center_y - center_y,
                        }
                    },
                    TileGene.map_width * TileGene.tile_size,
                    TileGene.map_height * TileGene.tile_size,
                    pygame.time.get_ticks(),
                )
                if launch is not None:
                    training_dummy.Hp = 0
                    play_weapon_sound(weapon_sounds, "bat_kill")
                    training_dummy.respawn_at = (
                        launch["started_at"] + launch["duration"]
                    )
                    bat_launch_animations["training_dummy"] = launch
            elif training_dummy.Hp <= 0:
                training_dummy.respawn_at = pygame.time.get_ticks() + TRAINING_DUMMY_RESPAWN_MS
            attacked_count += 1
            dummy_hit = True
            _trigger_hit_feedback(
                dummy_center_x,
                dummy_center_y,
                attack_started_at,
                attack_weapon_id,
            )

    weapon_state.consume_round()
    screen_shake = min(SCREEN_SHAKE_MAX, screen_shake + MELEE_SHAKE)

    if attacked_count > 0:
        particles.emit(center_x, center_y, (255, 80, 80), count=18, speed=100, lifetime=400, size=5)
        system_message = f"{config.name} 공격! {config.damage} 데미지 × {attacked_count}명"
        if destroyed_furniture_count:
            system_message += f", 가구 {destroyed_furniture_count}개 파괴"
    else:
        system_message = f"{config.name} 휘둘렀습니다. (데미지: {config.damage})"
        if destroyed_furniture_count:
            system_message += f" 가구 {destroyed_furniture_count}개 파괴"
    if attack_weapon_id not in ("bat", "scythe") or attacked_count > 0 or dummy_hit:
        consume_third_weapon(attack_weapon_id)


def _assign_client_bullet_token(bullet):
    global next_client_bullet_token
    bullet.client_bullet_token = next_client_bullet_token
    next_client_bullet_token += 1


def consume_third_weapon(weapon_id):
    """Remove a one-use special weapon and return to the primary weapon."""
    global third_weapon_id, screen_shake, system_message
    global knife_attack_until, melee_attack_weapon_id
    global pending_third_weapon_use_requests
    if weapon_id != third_weapon_id:
        return False
    if (
        weapon_id in ("Revolver_golden", "plasma_cannon", "blackhole_generator")
        and not practice_mode_active
        and not debug_mode
    ):
        pending_third_weapon_use_requests.append(weapon_id)
    attack_message = system_message
    attack_shake = screen_shake
    attack_until = knife_attack_until
    attack_weapon_id = melee_attack_weapon_id
    third_weapon_id = None
    # A one-use gun such as the golden revolver can trigger a virtual
    # Flagdown reload lock on its final shot. Consuming the crate weapon must
    # still let us switch back to the primary weapon immediately.
    if weapon_state.unlimited_ammo and weapon_state.is_reloading_now():
        weapon_state.reloading = False
        weapon_state.reload_started_at = 0.0
        weapon_state.reload_finished_at = 0.0
    select_weapon(main_weapon_id)
    system_message = attack_message
    screen_shake = attack_shake
    knife_attack_until = attack_until
    melee_attack_weapon_id = attack_weapon_id
    return True


def reconcile_third_weapon(server_weapon_id):
    global third_weapon_id
    if (
        not isinstance(server_weapon_id, str)
        or server_weapon_id not in SPECIAL_CRATE_WEAPONS
    ):
        server_weapon_id = None
    previous_weapon_id = third_weapon_id
    third_weapon_id = server_weapon_id
    if (
        weapon_state.weapon_id in SPECIAL_CRATE_WEAPONS
        and weapon_state.weapon_id != server_weapon_id
    ):
        select_weapon(main_weapon_id)
    if server_weapon_id is not None and server_weapon_id != previous_weapon_id:
        weapon_state.reset_weapon_ammo(server_weapon_id)


def _line_rect_intersects(x1, y1, x2, y2, rect):
    return bool(rect.clipline((x1, y1), (x2, y2))) or rect.collidepoint(x1, y1)


def _bullet_path_intersects_rect(bullet, rect):
    bullet_rect = bullet.rect
    expanded_rect = rect.inflate(bullet_rect.width, bullet_rect.height)
    return _line_rect_intersects(
        bullet.previous_x, bullet.previous_y, bullet.x, bullet.y, expanded_rect
    )


def _first_player_hit(bullet, snapshots, local_player=None):
    if bullet.weapon_id == "Revolver_golden" and not bullet.aim_released:
        return None
    start = (bullet.previous_x, bullet.previous_y)
    end = (bullet.x, bullet.y)
    size = bullet.rect.size
    closest = None
    best_distance = math.inf
    for player_id, info in snapshots.items():
        if str(player_id) == str(bullet.owner_id) or is_hidden_player(info):
            continue
        if player_id == network.player_id:
            if local_player is None:
                continue
            boxes = local_player.head_hitbox, local_player.body_hitbox
        else:
            boxes = Player.hitboxes_for_position(
                info["posX"], info["posY"], IML.Player.get_width(), IML.Player.get_height()
            )
        for part, box in zip(("head", "body"), boxes):
            path = box.inflate(*size).clipline(start, end)
            if path:
                distance = math.dist(start, path[0])
            elif box.colliderect(bullet.rect):
                distance = math.dist(start, end)
            else:
                continue
            if distance < best_distance:
                best_distance = distance
                closest = player_id, part
        if (closest is None and bullet.weapon_id == "Revolver_golden"
                and str(bullet.aim_target_id) == str(player_id)):
            closest = player_id, "body"
    return closest


def _plasma_beam_render_width(beam, zoom):
    start = world_to_screen(
        beam["x1"], beam["y1"], CameraPosX, CameraPosY, zoom
    )
    end = world_to_screen(
        beam["x2"], beam["y2"], CameraPosX, CameraPosY, zoom
    )
    ray_x, ray_y = math.cos(beam["angle"]), math.sin(beam["angle"])
    edge_distances = []
    if ray_x > 0:
        edge_distances.append((ScreenX - start[0]) / ray_x)
    elif ray_x < 0:
        edge_distances.append(-start[0] / ray_x)
    if ray_y > 0:
        edge_distances.append((ScreenY - start[1]) / ray_y)
    elif ray_y < 0:
        edge_distances.append(-start[1] / ray_y)
    visible_length = min(
        math.hypot(end[0] - start[0], end[1] - start[1]),
        max(0, min(edge_distances)) if edge_distances else 0,
    )
    source_ratio = min(0.95, max(0.0, ION_CANNON_SOURCE_RATIO))
    return min(
        max(1, round(visible_length / max(0.05, 1.0 - source_ratio))),
        round(math.hypot(ScreenX, ScreenY) * 1.25),
    )


def _prepare_plasma_beam_frames(beam):
    """Keep source frames; render only the frame currently shown."""
    source_frames = IML.GetIonCannonFrames()
    beam["source_frames"] = tuple(source_frames)
    beam["rendered_frame_index"] = None
    beam["rendered_frame"] = None


def _plasma_beam_frame(beam, frame_index):
    if beam.get("rendered_frame_index") == frame_index:
        return beam["rendered_frame"]
    source_frames = beam.get("source_frames", ())
    if not source_frames:
        return None
    source_frame = source_frames[frame_index]
    # Plasma art is a fullscreen effect; avoid the old 4x oversized temporary
    # surfaces, which made every animation frame expensive to rotate.
    width = max(1, beam["rendered_width"])
    height = max(
        1,
        round(width * source_frame.get_height() / source_frame.get_width()),
    )
    source_bounds = source_frame.get_bounding_rect(min_alpha=1)
    if not source_bounds.width or not source_bounds.height:
        beam["rendered_frame_index"] = frame_index
        beam["rendered_frame"] = None
        beam["rendered_frame_offset"] = (0, 0)
        return None
    scaled_width = max(
        1,
        round(width * source_bounds.width / source_frame.get_width()),
    )
    scaled_height = max(
        1,
        round(height * source_bounds.height / source_frame.get_height()),
    )
    beam["rendered_frame"] = rotate_then_scale(
        source_frame.subsurface(source_bounds),
        (scaled_width, scaled_height),
        -math.degrees(beam["angle"]),
    )
    source_center_offset = pygame.Vector2(
        source_bounds.centerx * width / source_frame.get_width() - width / 2,
        source_bounds.centery * height / source_frame.get_height() - height / 2,
    )
    beam["rendered_frame_offset"] = tuple(
        source_center_offset.rotate(math.degrees(beam["angle"]))
    )
    beam["rendered_frame_index"] = frame_index
    return beam["rendered_frame"]


def _golden_revolver_impact(x, y, remaining_ms):
    global screen_shake
    if (
        remaining_ms <= 0
        or not math.isfinite(x)
        or not math.isfinite(y)
    ):
        return
    screen_shake = min(SCREEN_SHAKE_MAX, screen_shake + 10)
    particles.emit(
        x, y, (255, 235, 155), count=36, speed=210,
        lifetime=remaining_ms, size=8, gravity=-20,
    )
    particles.emit(
        x, y, (255, 185, 70), count=22, speed=150,
        lifetime=remaining_ms, size=6, gravity=75,
    )
    particles.ring(
        x, y, (255, 250, 210), count=24, radius=95,
        lifetime=remaining_ms, size=7,
    )
    particles.ring(
        x, y, (255, 190, 65), count=18, radius=145,
        lifetime=remaining_ms, size=5,
    )


def _plasma_beam_hits_any_hitbox(beam, hitboxes):
    return any(
        plasma_beam_intersects_rect(
            beam["x1"],
            beam["y1"],
            beam["x2"],
            beam["y2"],
            beam["direction_x"],
            beam["direction_y"],
            hitbox,
            PLASMA_BEAM_HITBOX_PADDING,
            PLASMA_BEAM_HITBOX_START_OFFSET,
        )
        for hitbox in hitboxes
    )


def _damage_plasma_beam(beam, frame_server_players, now):
    if beam.get("visual_only"):
        return
    own_team = frame_server_players.get(beam["owner_id"], {}).get("team_id")
    for target_id, player_info in frame_server_players.items():
        if (
            str(target_id) == str(beam["owner_id"])
            or is_hidden_player(player_info)
            or (
                selected_game_mode == GAME_MODE_FLAGDOWN
                and own_team in (0, 1)
                and player_info.get("team_id") == own_team
            )
        ):
            continue
        head, body = Player.hitboxes_for_position(
            player_info["posX"],
            player_info["posY"],
            IML.Player.get_width(),
            IML.Player.get_height(),
        )
        if _plasma_beam_hits_any_hitbox(beam, (head, body)):
            pending_hit_events.append({
                "target_id": target_id,
                "attacker_id": beam["owner_id"],
                "damage": PLASMA_DAMAGE,
                "hit_part": "body",
                "weapon_id": "plasma_cannon",
            })

    if (practice_mode_active or debug_mode) and training_dummy is not None and training_dummy.Hp > 0:
        if _plasma_beam_hits_any_hitbox(
            beam,
            (training_dummy.head_hitbox, training_dummy.body_hitbox),
        ):
            previous_hp = training_dummy.Hp
            training_dummy.Hp = max(0, training_dummy.Hp - PLASMA_DAMAGE)
            damage_numbers.append({
                "x": training_dummy.rect.centerx,
                "y": training_dummy.rect.top,
                "damage": previous_hp - training_dummy.Hp,
                "color": (100, 225, 255),
                "started_at": now,
                "lifetime": DAMAGE_TEXT_LIFETIME_MS,
            })
            if training_dummy.Hp <= 0:
                training_dummy.respawn_at = now + TRAINING_DUMMY_RESPAWN_MS


def _ray_endpoint(start_x, start_y, angle, max_distance):
    step = max(4, TileGene.tile_size // 4)
    last_x, last_y = start_x, start_y
    for distance in range(step, round(max_distance) + step, step):
        ray_x = start_x + math.cos(angle) * distance
        ray_y = start_y + math.sin(angle) * distance
        if TileGene.segment_wall_collision(last_x, last_y, ray_x, ray_y):
            return last_x, last_y
        last_x, last_y = ray_x, ray_y
    return last_x, last_y


def fire_golden_revolver():
    global weapon_fire_until, weapon_smoke_until, system_message
    global golden_sunset_started_at
    config = weapon_state.config
    if not weapon_state.can_fire():
        return

    # 황금 리볼버를 발사할 때 효과음을 한 번 재생합니다.
    play_weapon_sound(weapon_sounds, "golden_revolver_fire")

    center_x, center_y = get_player_world_center(
        my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height()
    )
    own_team = server_players.get(network.player_id, {}).get("team_id")
    targets = []
    for player_id, player_info in server_players.items():
        if (
            str(player_id) == str(network.player_id)
            or is_hidden_player(player_info)
            or (
                selected_game_mode == GAME_MODE_FLAGDOWN
                and own_team in (0, 1)
                and player_info.get("team_id") == own_team
            )
        ):
            continue
        try:
            target_x = float(player_info["posX"]) + IML.Player.get_width() / 2
            target_y = float(player_info["posY"]) + IML.Player.get_height() / 2
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(target_x) or not math.isfinite(target_y):
            continue
        if math.hypot(target_x - center_x, target_y - center_y) > BULLET_TARGET_DISTANCE:
            continue
        target_visible = TileGene.is_point_visible_from(
            center_x,
            center_y,
            target_x,
            target_y,
            BULLET_TARGET_DISTANCE,
            vision_shape=VISION_CIRCLE,
        )
        if not target_visible:
            continue
        targets.append((target_x, target_y, player_id))

    if (practice_mode_active or debug_mode) and training_dummy is not None and training_dummy.Hp > 0:
        target_x = training_dummy.rect.centerx
        target_y = training_dummy.rect.centery
        visible = TileGene.is_point_visible_from(
            center_x,
            center_y,
            target_x,
            target_y,
            BULLET_TARGET_DISTANCE,
            vision_shape=VISION_CIRCLE,
        )
        if (
            visible
            and math.hypot(target_x - center_x, target_y - center_y)
            <= BULLET_TARGET_DISTANCE
        ):
            targets.append((target_x, target_y, "training_dummy"))

    targets.sort(
        key=lambda target: math.hypot(
            target[0] - center_x, target[1] - center_y
        )
    )
    targets = targets[:6]
    now = pygame.time.get_ticks()
    golden_sunset_started_at = now
    for target_index, (target_x, target_y, target_id) in enumerate(targets):
        aim_delay_ms, target_aim_ms = golden_target_timing(
            target_index, len(targets)
        )
        target_aim_started_at = now + aim_delay_ms
        target_aim_until = target_aim_started_at + target_aim_ms
        bullet_release_delay = aim_delay_ms + target_aim_ms
        angle = math.atan2(target_y - center_y, target_x - center_x)
        distance = math.hypot(target_x - center_x, target_y - center_y)
        start_distance = max(0, distance - AIM_APPROACH_DISTANCE)
        muzzle_x = center_x + math.cos(angle) * 42
        muzzle_y = center_y + math.sin(angle) * 42
        bullet = Bullet(
            config.bullet_size,
            damage=config.damage,
            owner_id=network.player_id,
            weapon_id="Revolver_golden",
        )
        _assign_client_bullet_token(bullet)
        bullet.launch(
            muzzle_x,
            muzzle_y,
            target_x,
            target_y,
            speed=config.bullet_speed,
            hold_ms=bullet_release_delay,
        )
        bullet.just_fired = False
        bullet.aim_released = False
        bullet.aim_until = now + bullet_release_delay
        bullet.life_time = config.bullet_lifetime
        bullet.golden_sequence_started_at = now
        bullet.aim_target_id = target_id
        bullet.aim_target_x = target_x
        bullet.aim_target_y = target_y
        bullets.append(bullet)
        active_aim_locks.append({
            "owner_id": network.player_id,
            "start_x": center_x + math.cos(angle) * start_distance,
            "start_y": center_y + math.sin(angle) * start_distance,
            "x": target_x,
            "y": target_y,
            "target_id": target_id,
            "started_at": target_aim_started_at,
            "duration_ms": target_aim_ms,
            "until": target_aim_until + GOLDEN_BULLET_FIRE_INTERVAL_MS,
        })
        bullet.aim_lock_start_delay_ms = aim_delay_ms
        bullet.aim_lock_duration_ms = target_aim_ms
        bullet.just_fired = True

    weapon_state.consume_round()
    weapon_fire_until = now + WEAPON_FIRE_ANIMATION_MS
    weapon_smoke_until = now + WEAPON_SMOKE_ANIMATION_MS
    break_stealth_on_attack()
    angle = Weapon_Angle
    muzzle_x = center_x + math.cos(angle) * 44
    muzzle_y = center_y + math.sin(angle) * 44
    particles.emit(
        muzzle_x, muzzle_y, (126, 91, 65), count=150, speed=115,
        lifetime=1050, size=8, gravity=105,
    )
    particles.emit(
        muzzle_x, muzzle_y, (255, 173, 68), count=110, speed=235,
        lifetime=820, size=5, gravity=45,
    )
    particles.emit(
        muzzle_x, muzzle_y, (255, 232, 157), count=64, speed=105,
        lifetime=560, size=7, gravity=-18,
    )
    particles.ring(
        muzzle_x, muzzle_y, (255, 225, 125),
        count=64, radius=145, lifetime=760, size=4,
    )
    if targets:
        system_message = (
            f"황금 리볼버 발사: 사거리 내 적 {len(targets)}명 조준"
        )
    else:
        system_message = "황금 리볼버: 사거리 내 조준 가능한 적이 없습니다."
    consume_third_weapon("Revolver_golden")


def _spawn_black_hole(
    x, y, owner_id, now, source_bullet_token=None, replicate=True, age_ms=0
):
    started_at = now - max(0, age_ms)
    active_black_holes.append({
        "x": x,
        "y": y,
        "owner_id": owner_id,
        "started_at": started_at,
        "until": started_at + BLACK_HOLE_DURATION_MS,
        "next_damage_at": now,
        "last_bullet_pull_at": now,
    })
    local_center = get_player_world_center(
        my_player.X,
        my_player.Y,
        IML.Player.get_width(),
        IML.Player.get_height(),
    )
    play_spatial_weapon_sound(
        weapon_sounds,
        "blackhole_spawn",
        math.hypot(x - local_center[0], y - local_center[1]),
    )
    if (
        replicate
        and owner_id == network.player_id
        and not practice_mode_active
        and not debug_mode
        and isinstance(source_bullet_token, int)
    ):
        pending_weapon_effect_requests.append({
            "type": "blackhole_spawn",
            "source_bullet_token": source_bullet_token,
            "x": x,
            "y": y,
        })


def _deactivate_bullet(bullet, now):
    if bullet.is_active and bullet.weapon_id == "blackhole_generator":
        if bullet.owner_id == network.player_id:
            _spawn_black_hole(
                bullet.x,
                bullet.y,
                bullet.owner_id,
                now,
                getattr(bullet, "client_bullet_token", None),
            )
        bullet.blackhole_spawned = True
    bullet.is_active = False


def _draw_black_holes(surface, now):
    frames = IML.GetBlackHoleEffectFrames()
    for hole in active_black_holes:
        screen_x, screen_y = world_to_screen(hole["x"], hole["y"], CameraPosX, CameraPosY, camera_zoom)
        remaining_ms = max(0, hole["until"] - now)
        collapse_scale = min(
            1.0, remaining_ms / BLACK_HOLE_COLLAPSE_DURATION_MS
        )
        effect_elapsed = max(0, now - hole.get("started_at", now))
        pulse = 1.0 + 0.10 * math.sin(effect_elapsed * 0.018)
        visual_scale = camera_zoom * pulse * collapse_scale
        if frames:
            frame = frames[(effect_elapsed // 45) % len(frames)]
            size = max(1, round(BLACK_HOLE_RADIUS * 2.2 * visual_scale))
            image = _scale_cached(frame, (size, size))
            surface.blit(image, image.get_rect(center=(round(screen_x), round(screen_y))))
        else:
            radius = max(1, round(BLACK_HOLE_RADIUS * visual_scale))
            pygame.draw.circle(surface, (115, 55, 200), (round(screen_x), round(screen_y)), radius, max(1, round(2 * visual_scale)))
            pygame.draw.circle(surface, (20, 10, 30), (round(screen_x), round(screen_y)), max(1, round(radius * 0.34)))


def _apply_pull_to_player(player, hole_x, hole_y, strength):
    center_x = player.X + player.rect.width / 2
    center_y = player.Y + player.rect.height / 2
    dx, dy = black_hole_pull(center_x, center_y, hole_x, hole_y, strength)
    if dx or dy:
        player.Move(dx, dy)


def _update_black_holes(now, frame_server_players, is_practice_mode):
    global active_black_holes
    active_black_holes = [hole for hole in active_black_holes if now < hole["until"]]
    for hole in active_black_holes:
        hole_x, hole_y = hole["x"], hole["y"]
        delta_frames = min(
            2.0,
            max(0.0, (now - hole.get("last_bullet_pull_at", now)) * FPS / 1000),
        )
        for bullet in bullets + remote_bullets:
            if not bullet.is_active:
                continue
            dx = hole_x - bullet.x
            dy = hole_y - bullet.y
            distance = max(1.0, math.hypot(dx, dy))
            if distance <= BLACK_HOLE_RADIUS:
                force = (
                    BLACK_HOLE_PULL_STRENGTH
                    * (1.0 - distance / BLACK_HOLE_RADIUS)
                    * delta_frames
                    * 0.12
                )
                bullet.speed_x += dx / distance * force
                bullet.speed_y += dy / distance * force
                bullet_speed = math.hypot(bullet.speed_x, bullet.speed_y)
                max_speed = max(0.1, getattr(bullet, "base_speed", bullet_speed) * 1.2)
                if bullet_speed > max_speed:
                    speed_scale = max_speed / bullet_speed
                    bullet.speed_x *= speed_scale
                    bullet.speed_y *= speed_scale
        hole["last_bullet_pull_at"] = now
        if str(hole.get("owner_id")) != str(network.player_id) and my_player.Hp > 0:
            _apply_pull_to_player(my_player, hole_x, hole_y, BLACK_HOLE_PULL_STRENGTH)
        if (is_practice_mode or debug_mode) and training_dummy is not None and training_dummy.Hp > 0:
            dummy_dx = hole_x - training_dummy.rect.centerx
            dummy_dy = hole_y - training_dummy.rect.centery
            dummy_distance = max(1.0, math.hypot(dummy_dx, dummy_dy))
            if dummy_distance <= BLACK_HOLE_RADIUS:
                force = BLACK_HOLE_PULL_STRENGTH * (1.0 - dummy_distance / BLACK_HOLE_RADIUS) * 8
                training_dummy.X += dummy_dx / dummy_distance * force
                training_dummy.Y += dummy_dy / dummy_distance * force
                training_dummy.rect.topleft = (round(training_dummy.X), round(training_dummy.Y))
                training_dummy._update_hitboxes()
        if now < hole["next_damage_at"]:
            continue
        hole["next_damage_at"] = now + BLACK_HOLE_DAMAGE_INTERVAL_MS
        if str(hole.get("owner_id")) == str(network.player_id):
            for p_id, p_info in frame_server_players.items():
                if str(p_id) == str(network.player_id) or is_hidden_player(p_info):
                    continue
                target_x = p_info["posX"] + IML.Player.get_width() / 2
                target_y = p_info["posY"] + IML.Player.get_height() / 2
                if math.hypot(target_x - hole_x, target_y - hole_y) <= BLACK_HOLE_RADIUS:
                    pending_hit_events.append({
                        "target_id": p_id,
                        "attacker_id": network.player_id,
                        "damage": BLACK_HOLE_DAMAGE,
                        "hit_part": "body",
                        "weapon_id": "blackhole_generator",
                    })
        if (is_practice_mode or debug_mode) and training_dummy is not None and training_dummy.Hp > 0:
            if math.hypot(training_dummy.rect.centerx - hole_x, training_dummy.rect.centery - hole_y) <= BLACK_HOLE_RADIUS:
                previous_hp = training_dummy.Hp
                training_dummy.Hp = max(0, training_dummy.Hp - BLACK_HOLE_DAMAGE)
                damage_numbers.append({
                    "x": training_dummy.rect.centerx,
                    "y": training_dummy.rect.top,
                    "damage": previous_hp - training_dummy.Hp,
                    "color": (180, 120, 255),
                    "started_at": now,
                    "lifetime": DAMAGE_TEXT_LIFETIME_MS,
                })
                if training_dummy.Hp <= 0:
                    training_dummy.respawn_at = now + TRAINING_DUMMY_RESPAWN_MS


def fire_blackhole_generator():
    global system_message, weapon_fire_until, weapon_smoke_until
    if not weapon_state.can_fire():
        system_message = "블랙홀생성기 재사용 대기 중입니다."
        return
    break_stealth_on_attack()
    center_x, center_y = get_player_world_center(my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height())
    target_x, target_y = screen_to_world(*get_aim_mouse_position(AimCameraPosX, AimCameraPosY), AimCameraPosX, AimCameraPosY, camera_zoom)
    angle = math.atan2(target_y - center_y, target_x - center_x)
    muzzle_x = center_x + math.cos(angle) * 44
    muzzle_y = center_y + math.sin(angle) * 44
    bullet = Bullet(weapon_state.config.bullet_size, damage=0, owner_id=network.player_id, weapon_id="blackhole_generator")
    _assign_client_bullet_token(bullet)
    bullet.launch(muzzle_x, muzzle_y, muzzle_x + math.cos(angle) * BULLET_TARGET_DISTANCE, muzzle_y + math.sin(angle) * BULLET_TARGET_DISTANCE, speed=weapon_state.config.bullet_speed)
    bullet.just_fired = True
    bullet.life_time = weapon_state.config.bullet_lifetime
    bullets.append(bullet)
    weapon_state.consume_round()
    animation_started_at = pygame.time.get_ticks()
    weapon_fire_until = animation_started_at + WEAPON_FIRE_ANIMATION_MS
    weapon_smoke_until = animation_started_at + WEAPON_SMOKE_ANIMATION_MS
    particles.emit(muzzle_x, muzzle_y, (155, 85, 255), count=18, speed=85, lifetime=380, size=5)
    consume_third_weapon("blackhole_generator")


def fire_plasma_cannon():
    global system_message, weapon_fire_until, weapon_smoke_until
    global practice_mode_active, debug_mode
    now = pygame.time.get_ticks()
    if any(
        str(beam.get("owner_id")) == str(network.player_id)
        and now < beam["until"]
        for beam in active_plasma_beams
    ):
        return
    if not weapon_state.can_fire():
        return
    break_stealth_on_attack()
    center_x, center_y = get_player_world_center(my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height())
    target_x, target_y = screen_to_world(*get_aim_mouse_position(AimCameraPosX, AimCameraPosY), AimCameraPosX, AimCameraPosY, camera_zoom)
    angle = math.atan2(target_y - center_y, target_x - center_x)
    # Anchor the beam at the player's center so its source lines up with the
    # center of the character in every aim direction.
    muzzle_x = center_x
    muzzle_y = center_y
    map_width = TileGene.map_width * TileGene.tile_size
    map_height = TileGene.map_height * TileGene.tile_size
    beam_range = math.hypot(map_width, map_height)
    edge_distances = []
    direction_x, direction_y = math.cos(angle), math.sin(angle)
    if direction_x > 0:
        edge_distances.append((map_width - muzzle_x) / direction_x)
    elif direction_x < 0:
        edge_distances.append(-muzzle_x / direction_x)
    if direction_y > 0:
        edge_distances.append((map_height - muzzle_y) / direction_y)
    elif direction_y < 0:
        edge_distances.append(-muzzle_y / direction_y)
    if edge_distances:
        beam_range = min(beam_range, max(0, min(edge_distances)))
    # 레이저는 벽에 막히지 않고 조준 방향의 맵 경계까지 뻗습니다.
    end_x = min(map_width, max(0, muzzle_x + direction_x * beam_range))
    end_y = min(map_height, max(0, muzzle_y + direction_y * beam_range))
    fires_at = now + PLASMA_CHARGE_DURATION_MS
    beam = {
        "x1": muzzle_x,
        "y1": muzzle_y,
        "x2": end_x,
        "y2": end_y,
        "angle": angle,
        "direction_x": math.cos(angle),
        "direction_y": math.sin(angle),
        "owner_id": network.player_id,
        "started_at": now,
        "fires_at": fires_at,
        "charge_frames_remaining": PLASMA_CHARGE_FRAMES,
        "next_damage_at": now,
        "until": fires_at + PLASMA_BEAM_DURATION_MS,
    }
    beam["rendered_width"] = _plasma_beam_render_width(beam, camera_zoom)
    _prepare_plasma_beam_frames(beam)
    active_plasma_beams.append(beam)
    play_weapon_sound(weapon_sounds, "laser_shoot")
    if not practice_mode_active and not debug_mode:
        pending_weapon_effect_requests.append({
            "type": "plasma_beam",
            "x1": muzzle_x,
            "y1": muzzle_y,
            "x2": end_x,
            "y2": end_y,
            "angle": angle,
        })
    weapon_state.consume_round()
    animation_started_at = pygame.time.get_ticks()
    weapon_fire_until = animation_started_at + WEAPON_FIRE_ANIMATION_MS
    weapon_smoke_until = animation_started_at + WEAPON_SMOKE_ANIMATION_MS
    consume_third_weapon("plasma_cannon")


def fire_stun_bullet():
    global system_message
    if not weapon_state.can_fire():
        system_message = "기절탄을 발사할 수 없습니다."
        return False
    break_stealth_on_attack()
    center_x, center_y = get_player_world_center(
        my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height()
    )
    mouse_x, mouse_y = get_aim_mouse_position(AimCameraPosX, AimCameraPosY)
    target_world_x, target_world_y = screen_to_world(
        mouse_x, mouse_y, AimCameraPosX, AimCameraPosY, camera_zoom
    )
    player_screen = get_player_screen_center(
        my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height(),
        CameraPosX, CameraPosY, camera_zoom,
    )
    angle = math.atan2(target_world_y - center_y, target_world_x - center_x)
    bullet = Bullet(4, damage=DEFAULT_BULLET_DAMAGE, owner_id=network.player_id, weapon_id=weapon_state.weapon_id, stun_ms=STUN_DURATION_MS)
    _assign_client_bullet_token(bullet)
    bullet.launch(
        center_x, center_y,
        center_x + math.cos(angle) * BULLET_TARGET_DISTANCE,
        center_y + math.sin(angle) * BULLET_TARGET_DISTANCE,
        speed=STUN_BULLET_SPEED,
        hold_ms=BULLET_MOVE_HOLD_MS if my_player.is_moving else 0,
    )
    bullet.just_fired = True
    bullets.append(bullet)
    muzzle_x = center_x + math.cos(angle) * 38
    muzzle_y = center_y + math.sin(angle) * 38
    particles.emit(
        muzzle_x,
        muzzle_y,
        (110, 225, 255),
        count=28,
        speed=135,
        lifetime=520,
        size=5,
        gravity=-12,
    )
    particles.ring(
        muzzle_x,
        muzzle_y,
        (195, 250, 255),
        count=24,
        radius=42,
        lifetime=480,
        size=4,
    )
    weapon_state.consume_round()
    system_message = "기절탄을 발사했습니다."
    return True


def fire_bullet():
    global system_message
    global weapon_fire_until, weapon_smoke_until
    if (
        selected_game_mode == GAME_MODE_FLAGDOWN
        and not practice_mode_active
        and flagdown_phase != "active"
    ):
        return
    if my_player.Hp <= 0:
        return
    if pygame.time.get_ticks() < local_stun_until:
        system_message = "기절 중에는 총을 사용할 수 없습니다."
        return
    config = weapon_state.config

    if weapon_state.is_reloading_now():
        system_message = "재장전 중입니다."
        return

    if weapon_state.weapon_id == "blackhole_generator":
        fire_blackhole_generator()
        return

    if weapon_state.weapon_id == "Revolver_golden":
        fire_golden_revolver()
        return

    if weapon_state.weapon_id == "plasma_cannon":
        fire_plasma_cannon()
        return

    # 근접 무기는 투사체 발사 대신 공통 공격 처리를 사용합니다.
    if not config.projectile:
        if not weapon_state.can_fire():
            system_message = f"{config.name} 공격은 아직 준비 중입니다."
            return
        break_stealth_on_attack()
        fire_knife()
        return
    
    if not weapon_state.can_fire():
        if config.projectile and weapon_state.magazine_ammo == 0:
            reload_weapon()
        return
    break_stealth_on_attack()

    center_x, center_y = get_player_world_center(
        my_player.X,
        my_player.Y,
        IML.Player.get_width(),
        IML.Player.get_height(),
    )
    current_mouse_pos = get_aim_mouse_position(AimCameraPosX, AimCameraPosY)
    player_screen_center = get_player_screen_center(
        my_player.X,
        my_player.Y,
        IML.Player.get_width(),
        IML.Player.get_height(),
        AimCameraPosX,
        AimCameraPosY,
        camera_zoom,
    )
    target_world_x, target_world_y = screen_to_world(
        current_mouse_pos[0], current_mouse_pos[1], AimCameraPosX, AimCameraPosY, camera_zoom
    )
    base_angle = math.atan2(target_world_y - center_y, target_world_x - center_x)
    muzzle_x = center_x + math.cos(base_angle) * 40
    muzzle_y = center_y + math.sin(base_angle) * 40
    weapon_state.consume_round()
    animation_started_at = pygame.time.get_ticks()
    weapon_fire_until = animation_started_at + WEAPON_FIRE_ANIMATION_MS
    weapon_smoke_until = animation_started_at + WEAPON_SMOKE_ANIMATION_MS
    particles.emit(muzzle_x, muzzle_y, (255, 220, 100), count=10, speed=70, lifetime=220, size=4)
    sound_sequence = WEAPON_FIRE_SOUND_SEQUENCES.get(weapon_state.weapon_id)
    if sound_sequence is not None:
        play_weapon_sound(weapon_sounds, *sound_sequence)

    for _ in range(config.pellets):
        shot_angle = base_angle + math.radians(random.uniform(-config.spread_degrees, config.spread_degrees))
        new_bullet = Bullet(
            config.bullet_size,
            damage=config.damage,
            owner_id=network.player_id,
            weapon_id=weapon_state.weapon_id,
        )
        _assign_client_bullet_token(new_bullet)
        new_bullet.launch(
            muzzle_x,
            muzzle_y,
            muzzle_x + math.cos(shot_angle) * BULLET_TARGET_DISTANCE,
            muzzle_y + math.sin(shot_angle) * BULLET_TARGET_DISTANCE,
            speed=config.bullet_speed,
            hold_ms=BULLET_MOVE_HOLD_MS if my_player.is_moving else 0,
        )
        new_bullet.start_aim_correction(
            target_world_x,
            target_world_y,
            BULLET_AIM_CORRECTION_MS,
        )
        new_bullet.just_fired = True
        new_bullet.life_time = config.bullet_lifetime
        bullets.append(new_bullet)

    if config.projectile and weapon_state.magazine_ammo == 0:
        reload_weapon()



def handle_mouse_down(event, mouse_pos):
    global mouse_fire_hold, system_message
    if event.button != 1:
        return
    if inventory_open:
        skill_name = select_skill_at(mouse_pos)
        if skill_name:
            system_message = f"[{skill_name}] 선택됨. Q, E 또는 T를 눌러 슬롯을 지정하세요."
        else:
            system_message = "보유 스킬 아이콘을 선택하세요."
        return
    mouse_fire_hold = weapon_state.config.automatic
    fire_bullet()


def handle_mouse_up(event, mouse_pos):
    global mouse_fire_hold
    if event.button != 1:
        mouse_fire_hold = False
        return
    mouse_fire_hold = False


def handle_settings_overlay_event(event):
    global running, settings_key_waiting, settings_overlay_open, settings_dragging
    global key_conflict_notice_until
    buttons = draw_settings_view(overlay=True)
    if event.type == pygame.QUIT:
        running = False
    elif handle_credits_event(event, buttons):
        return
    elif event.type == pygame.KEYDOWN:
        if settings_key_waiting:
            apply_settings_key(event.key)
        elif event.key in (pygame.K_ESCAPE, pygame.K_F1):
            settings_overlay_open = False
            save_settings()
    elif event.type == pygame.MOUSEWHEEL:
        if buttons["sensitivity"].collidepoint(pygame.mouse.get_pos()):
            settings["mouse_sensitivity"] = round(
                min(
                    MOUSE_SENSITIVITY_MAX,
                    max(
                        MOUSE_SENSITIVITY_MIN,
                        settings["mouse_sensitivity"] + event.y * 0.01,
                    ),
                ),
                2,
            )
            save_settings()
    elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
        if buttons["back"].collidepoint(event.pos):
            settings_overlay_open = False
            settings_key_waiting = None
            settings_dragging = None
            save_settings()
        elif buttons["reset"].collidepoint(event.pos):
            reset_settings()
            settings_key_waiting = None
            settings_dragging = None
            key_conflict_notice_until = 0
            refresh_skill_inventory()
            set_effect_volume(settings["sound_volume"])
            update_background_music(ScreenState)
        elif buttons["sensitivity"].collidepoint(event.pos):
            settings_dragging = "sensitivity"
            track = buttons["sensitivity"]
            progress = min(
                1.0,
                max(0.0, (event.pos[0] - track.left - 12) / (track.width - 24)),
            )
            settings["mouse_sensitivity"] = round(
                MOUSE_SENSITIVITY_MIN
                + progress * (MOUSE_SENSITIVITY_MAX - MOUSE_SENSITIVITY_MIN),
                2,
            )
        elif buttons["volume"].collidepoint(event.pos):
            settings_dragging = "volume"
            track = buttons["volume"]
            progress = min(
                1.0,
                max(0.0, (event.pos[0] - track.left - 12) / (track.width - 24)),
            )
            settings["sound_volume"] = round(progress, 2)
            set_effect_volume(settings["sound_volume"])
        elif buttons["owned_only"].collidepoint(event.pos):
            settings["owned_skills_only"] = not settings["owned_skills_only"]
            refresh_skill_inventory()
            save_settings()
        elif buttons["sound_zones"].collidepoint(event.pos):
            settings["show_sound_zones"] = not settings["show_sound_zones"]
            save_settings()
        elif buttons["aim_ray"].collidepoint(event.pos):
            settings["show_aim_ray"] = not settings["show_aim_ray"]
            save_settings()
        elif buttons["music"].collidepoint(event.pos):
            settings["music_enabled"] = not settings["music_enabled"]
            update_background_music(ScreenState)
            save_settings()
        else:
            settings_key_waiting = next(
                (
                    action
                    for action, rect in buttons["keys"].items()
                    if rect.collidepoint(event.pos)
                ),
                None,
            )
    elif event.type == pygame.MOUSEMOTION and settings_dragging:
        track = buttons[settings_dragging]
        progress = min(
            1.0,
            max(0.0, (event.pos[0] - track.left - 12) / (track.width - 24)),
        )
        if settings_dragging == "sensitivity":
            settings["mouse_sensitivity"] = round(
                MOUSE_SENSITIVITY_MIN
                + progress * (MOUSE_SENSITIVITY_MAX - MOUSE_SENSITIVITY_MIN),
                2,
            )
        else:
            settings["sound_volume"] = round(progress, 2)
            set_effect_volume(settings["sound_volume"])
    elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
        settings_dragging = None
        save_settings()


def handle_game_events(online):
    global settings_overlay_open, settings_credits_open, settings_key_waiting, mouse_fire_hold
    mouse_pos = pygame.mouse.get_pos()
    event_handlers = {
        pygame.QUIT: handle_quit,
        pygame.KEYDOWN: handle_key_event,
        pygame.MOUSEBUTTONDOWN: handle_mouse_down,
        pygame.MOUSEBUTTONUP: handle_mouse_up,
    }
    available = network.init_data.get("admin_available", False) and getattr(network.client, "secure", False)
    if available and network.init_data.get("admin_version") != protocol.ADMIN_VERSION:
        available = None
    for event in pygame.event.get():
        if online and not settings_overlay_open and admin_panel.handle(event, available):
            mouse_fire_hold = False
            continue
        if event.type == pygame.KEYDOWN and event.key == pygame.K_F1 and not (settings_overlay_open and settings_key_waiting):
            settings_overlay_open = not settings_overlay_open
            settings_credits_open = False
            settings_key_waiting = None
            mouse_fire_hold = False
            continue
        if settings_overlay_open:
            handle_settings_overlay_event(event)
            continue
        if (
            event.type == pygame.KEYDOWN
            and event.key == pygame.K_TAB
            and spectator_mode.active
        ):
            spectator_mode.handle_key(event.key, server_players, match_result)
            continue
        if spectator_mode.active:
            if event.type == pygame.QUIT:
                handle_quit(event, mouse_pos)
            elif event.type == pygame.KEYDOWN:
                spectator_mode.handle_key(event.key, server_players, match_result)
            continue
        handler = event_handlers.get(event.type)
        if handler:
            handler(event, mouse_pos)


def spectator_frame():
    global ScreenState
    global server_players, match_completed, selected_game_mode, local_match, debug_mode

    if local_match:
        spectator_mode.update_snapshot({})
        MiniMapRenderer.draw_spectator(
            display,
            {},
            IML.Player,
            spectator_mode.selected_player_id,
            bullets=spectator_mode.get_bullet_positions(),
            skill_effects=spectator_mode.get_skill_effects(),
            weapon_image_getter=IML.GetWeaponImage,
        )
        return

    spectator_payload = {"type": "spectator_snapshot", "shared_snapshot": True}
    try:
        admin_panel.exchange(network.client)
        network.client.sendall(protocol.dumps(spectator_payload))
        server_raw = network.client.recv(NETWORK_BUFFER_SIZE)
        if not server_raw:
            raise ConnectionError("서버가 관전 스냅샷 연결을 종료했습니다.")
        server_response = _load_network_dict(server_raw)
        if server_response.get("type") == "match_cancelled":
            selected_game_mode = GAME_MODE_NORMAL
            local_match = False
            debug_mode = False
            reset_match_state()
            ScreenState = "ModeSelectView"
            return
        if server_response.get("type") == "lobby_status":
            selected_game_mode = GAME_MODE_NORMAL
            local_match = False
            debug_mode = False
            reset_match_state()
            ScreenState = "ModeSelectView"
            return
        if not all(isinstance(player, dict) for player in server_response.values()):
            raise ValueError("서버 관전 스냅샷의 플레이어 형식이 올바르지 않습니다.")
        server_players = server_response
        _sync_remote_animation_deadlines(server_players, pygame.time.get_ticks())
        spectator_mode.reconcile(server_players, network.player_id)
        spectator_mode.update_snapshot(server_players, network.player_id)
        pending_spectator_skill_events.clear()

        own_snapshot = server_players.get(network.player_id, {})
        achievement_view.receive(own_snapshot)
        admin_panel.sync(own_snapshot, pygame.time.get_ticks())
        winner_ids = own_snapshot.get("winner_ids", [])
        if own_snapshot.get("match_draw"):
            show_draw()
            return
        if winner_ids:
            match_completed = True
            spectator_mode.stop()
            if str(network.player_id) in {str(winner_id) for winner_id in winner_ids}:
                show_victory()
            else:
                show_defeat()
            return
    except (
        OSError,
        EOFError,
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
    ) as error:
        print(f"관전 네트워크 데이터/통신 오류: {error}")
        _recover_match_connection()
        return

    MiniMapRenderer.draw_spectator(
        display,
        server_players,
        IML.Player,
        spectator_mode.selected_player_id,
        show_hud=not admin_panel.blocked(pygame.time.get_ticks()),
        bullets=spectator_mode.get_bullet_positions(),
        skill_effects=spectator_mode.get_skill_effects(),
        weapon_image_getter=IML.GetWeaponImage,
    )
    if settings_overlay_open:
        draw_settings_view(overlay=True)


def _practice_reverse_frame(now, request, dummy_position):
    tick = now / 1000
    owner = network.player_id
    actors = {owner: {"posX": my_player.X, "posY": my_player.Y, "hp": my_player.Hp}}
    practice_reverse.sync_dummy(owner, dummy_position, TileGene)
    if request:
        practice_reverse.launch(owner, actors[owner], request, tick)
    practice_reverse.advance(tick, TileGene, actors, actors, lambda a, b: False)
    practice_reverse.write_snapshot(actors, owner, tick)
    return actors[owner]


def _bullet_packet(bullet):
    data = {
        "x": bullet.x,
        "y": bullet.y,
        "angle": bullet.angle,
        "weapon_id": bullet.weapon_id,
        "damage": bullet.damage,
        "stun_ms": bullet.stun_ms,
        "speed": STUN_BULLET_SPEED if bullet.stun_ms else weapon_state.config.bullet_speed,
        "hold_ms": bullet.launch_hold_ms,
        "client_bullet_token": getattr(bullet, "client_bullet_token", None),
    }
    if (bullet.aim_correction_duration_ms > 0
            and bullet.aim_correction_target_x is not None
            and bullet.aim_correction_target_y is not None):
        data["aim_correction"] = {
            "target_x": bullet.aim_correction_target_x,
            "target_y": bullet.aim_correction_target_y,
            "duration_ms": bullet.aim_correction_duration_ms,
        }
    if bullet.weapon_id == "Revolver_golden" and hasattr(bullet, "aim_target_id"):
        data["golden_aim"] = {
            "target_id": bullet.aim_target_id,
            "target_x": bullet.aim_target_x,
            "target_y": bullet.aim_target_y,
            "start_delay_ms": bullet.aim_lock_start_delay_ms,
            "duration_ms": bullet.aim_lock_duration_ms,
        }
    return data


def GameFrame(practice_mode: bool = False):
    global pending_reverse_shot
    global _mine_render_surface
    global golden_sunset_started_at
    global knife_hitstop_until, knife_hitstop_frame
    global ScreenState, CameraPosX, CameraPosY, AimCameraPosX, AimCameraPosY, Weapon_Angle, vision_angle, Weapon_Pos, match_result, local_stun_until, zone_elapsed_ms
    global screen_shake, server_players, bullets, remote_bullets, system_message, kill_feed
    global vision_shape_override, vision_skill_until, local_match
    global active_bombs, active_explosions, active_black_holes, active_plasma_beams
    global active_mines, healing_item_count
    global supply_drops, next_supply_drop_at, pending_heal_amount, active_rune_tile, rune_alerts
    global last_effect_tick, preserve_magazine_after_chest
    global damage_numbers, easter_egg_found, easter_egg_flash_until
    global local_kill_count, match_elapsed_ms, respawn_ms_remaining
    global hurt_flash_started_at, shield_hp, shield_until
    global shield_warning_particle_at
    global practice_mode_active
    global bush_entered_at, next_bush_leaf_at
    global bush_leaf_request_token
    global next_unique_supply_drop_at
    global selected_game_mode, debug_mode
    global lobby_notice, lobby_notice_until
    global unique_supply_notice, unique_supply_notice_until
    global active_world_weather, match_completed
    global last_processed_flagdown_reward_id
    global flagdown_round_number, flagdown_phase, flagdown_banned_skills
    global third_weapon_id
    global practice_respawn_at
    global shield_token, stealth_token, stealth_until
    global grab_last_update_ms
    global local_hook_pull_owner_id

    now = pygame.time.get_ticks()
    if now < knife_hitstop_until and knife_hitstop_frame is not None:
        display.blit(knife_hitstop_frame, (0, 0))
        pygame.event.pump()
        return
    if now >= knife_hitstop_until:
        knife_hitstop_frame = None
    delta_seconds = min(
        0.1,
        max(0.0, (now - grab_last_update_ms) / 1000.0),
    )
    grab_last_update_ms = now

    is_practice_mode = bool(practice_mode or local_match)
    practice_mode_active = is_practice_mode
    weapon_state.set_unlimited_ammo(False)
    weapon_state.set_infinite_reserve(
        selected_game_mode == GAME_MODE_FLAGDOWN and not is_practice_mode
    )
    MousePos = pygame.mouse.get_pos()
    handle_game_events(not is_practice_mode)
    now = pygame.time.get_ticks()
    if shield_hp > 0 and now >= shield_until:
        shield_hp = 0
        shield_until = 0
        shield_warning_particle_at = 0
    if shield_hp <= 0:
        shield_warning_particle_at = 0
    elif (
        shield_until - now <= SHIELD_WARNING_DURATION_MS
        and now >= shield_warning_particle_at
    ):
        shield_center_x, shield_center_y = get_player_world_center(
            my_player.X,
            my_player.Y,
            IML.Player.get_width(),
            IML.Player.get_height(),
        )
        particles.emit(
            shield_center_x,
            shield_center_y,
            (100, 220, 255),
            count=5,
            speed=42,
            lifetime=420,
            size=4,
        )
        particles.ring(
            shield_center_x,
            shield_center_y,
            (190, 250, 255),
            count=8,
            radius=44,
            lifetime=360,
            size=3,
        )
        shield_warning_particle_at = now + 250
    if spectator_mode.active:
        damage_indicators.clear()
        spectator_frame()
        return
    deathmatch = selected_game_mode == GAME_MODE_DEATHMATCH and not is_practice_mode
    flagdown = selected_game_mode == GAME_MODE_FLAGDOWN and not is_practice_mode
    respawning_mode = deathmatch or flagdown
    if flagdown:
        own_team = server_players.get(network.player_id, {}).get("team_id")
        enemy_base_bounds = flagdown_base_bounds(
            None if own_team is None else 1 - own_team,
            TileGene.tile_size,
            TileGene.map_width,
            TileGene.map_height,
        )
        my_player.protected_base_rects = (
            (pygame.Rect(*enemy_base_bounds),)
            if enemy_base_bounds is not None
            else ()
        )
    else:
        my_player.protected_base_rects = ()
    if is_practice_mode and my_player.Hp <= 0 and practice_respawn_at:
        respawn_ms_remaining = max(0, practice_respawn_at - now)
        if now >= practice_respawn_at:
            my_player.Hp = my_player.MaxHp
            shield_hp = 0
            practice_respawn_at = 0
            respawn_ms_remaining = 0
            system_message = "연습 모드에서 부활했습니다."
    if my_player.Hp <= 0 and not respawning_mode and not (
        is_practice_mode and practice_respawn_at
    ):
        if not spectator_mode.active or match_result != "defeat":
            show_defeat()
            return
    for clone in linked_clones:
        if "created_at_ms" in clone:
            clone["age_ms"] = max(0, now - clone["created_at_ms"])
    linked_clones[:] = [
        clone for clone in linked_clones
        if clone.get("age_ms", 0) < SPIRIT_TRIAL_CLONE_LIFETIME_MS
    ]
    if (is_practice_mode or debug_mode) and training_dummy is None:
        respawn_training_dummy()
    # 연습 프레임은 서버 스냅샷을 읽지 않고 로컬 플레이 상태만 사용합니다.
    frame_server_players = {} if is_practice_mode else server_players
    local_player_dead = my_player.Hp <= 0
    damage_numbers = [
        number for number in damage_numbers
        if now - number["started_at"] < number["lifetime"]
    ]
    if (my_player.Hp > 0 and mouse_fire_hold and not (admin_panel.panel_open or admin_panel.manage_open)
            and weapon_state.config.automatic and weapon_state.can_fire()):
        fire_bullet()

    Weapon_Pos = pygame.mouse.get_pos()

    haste_bonus = (
        PLAYER_HASTE_SPEED - PLAYER_NORMAL_SPEED if now < haste_until else 0
    )
    knife_speed_bonus = (
        KNIFE_SPEED_BONUS if weapon_state.weapon_id == "knife" else 0
    )
    knife_dash_bonus = (
        KNIFE_DASH_SPEED_BONUS
        if weapon_state.weapon_id in MELEE_WEAPON_IDS
        else 0
    )
    my_player.normal_speed = PLAYER_NORMAL_SPEED + haste_bonus + knife_speed_bonus
    my_player.sprint_speed = PLAYER_SPRINT_SPEED + haste_bonus + knife_speed_bonus
    my_player.dash_speed = PLAYER_DASH_SPEED + haste_bonus + knife_dash_bonus
    my_player.admin_speed_multiplier = 1.0 if is_practice_mode else admin_panel.speed
    # 근접 무기 대시는 추가 속도만 적용하며, 지속 시간은 기본 대시와 같습니다.
    self_destruct_arming = any(
        bomb.get("self_destruct", False) for bomb in active_bombs
    )
    local_hook_pull = (
        frame_server_players.get(network.player_id, {}).get("hook_pull")
        if not is_practice_mode
        else None
    )
    if not isinstance(local_hook_pull, dict):
        local_hook_pull_owner_id = None
    move_input = (0, 0)
    reverse_until = frame_server_players.get(network.player_id, {}).get("reverse_until", 0)
    if (
        my_player.Hp > 0
        and (now >= local_stun_until or isinstance(local_hook_pull, dict))
        and not self_destruct_arming
        and (isinstance(local_hook_pull, dict) or not (admin_panel.open or admin_panel.panel_open or admin_panel.manage_open))
    ):
        my_player.dash_duration = PLAYER_DASH_DURATION_MS + (
            KNIFE_DASH_DURATION_BONUS_MS
            if weapon_state.weapon_id in MELEE_WEAPON_IDS
            else 0
        )
        dash_requested = (
            weapon_state.weapon_id in MELEE_WEAPON_IDS
            and pygame.mouse.get_pressed(3)[2]
        )
        if isinstance(local_hook_pull, dict):
            owner_id = local_hook_pull.get("owner_id")
            if owner_id != local_hook_pull_owner_id:
                particles.ring(
                    my_player.rect.centerx,
                    my_player.rect.centery,
                    (255, 205, 110),
                    count=22,
                    radius=28,
                    lifetime=420,
                    size=4,
                )
                local_hook_pull_owner_id = owner_id
            my_player.is_dashing = False
            owner_x = local_hook_pull.get("owner_x")
            owner_y = local_hook_pull.get("owner_y")
            remaining_ms = local_hook_pull.get("remaining_ms", 0)
            if (
                not isinstance(owner_x, (int, float))
                or not isinstance(owner_y, (int, float))
                or remaining_ms <= 0
            ):
                pending_hook_release_requests.append({
                    "owner_id": local_hook_pull.get("owner_id"),
                })
                my_player.is_moving = False
            else:
                target_x, target_y = my_player.rect.center
                delta_x = owner_x + my_player.rect.width / 2 - target_x
                delta_y = owner_y + my_player.rect.height / 2 - target_y
                distance = math.hypot(delta_x, delta_y)
                if distance <= GRAB_STOP_DISTANCE:
                    pending_hook_release_requests.append({
                        "owner_id": local_hook_pull.get("owner_id"),
                    })
                    my_player.is_moving = False
                elif delta_seconds > 0:
                    move_distance = min(
                        GRAB_PULL_SPEED * delta_seconds,
                        distance - GRAB_STOP_DISTANCE,
                    )
                    my_player.is_moving = my_player.Move(
                        delta_x / distance * move_distance,
                        delta_y / distance * move_distance,
                    )
                    if not my_player.is_moving:
                        pending_hook_release_requests.append({
                            "owner_id": local_hook_pull.get("owner_id"),
                        })
        else:
            local_hook_pull_owner_id = None
            move_input = my_player.handle_input(
                dash_requested,
                allow_dash=weapon_state.weapon_id in MELEE_WEAPON_IDS,
                reversed_input=now < reverse_until,
            )
    elif self_destruct_arming:
        my_player.is_dashing = False
        my_player.is_moving = False

    hook_targets = []
    if training_dummy is not None and training_dummy.Hp > 0:
        hook_targets.append(
            ("training_dummy", training_dummy.rect, training_dummy)
        )
    if not is_practice_mode:
        own_team = frame_server_players.get(network.player_id, {}).get("team_id")
        for target_id, target_info in frame_server_players.items():
            if (
                str(target_id) == str(network.player_id)
                or target_info.get("hp", 0) <= 0
                or target_info.get("hidden", False)
            ):
                continue
            if (
                selected_game_mode == GAME_MODE_FLAGDOWN
                and target_info.get("team_id") == own_team
            ):
                continue
            target_rect = pygame.Rect(
                round(target_info.get("posX", 0)),
                round(target_info.get("posY", 0)),
                IML.Player.get_width(),
                IML.Player.get_height(),
            )
            hook_targets.append((target_id, target_rect, target_info))
    hit_target_id = grab_hook.update(
        delta_seconds,
        hook_targets,
        TileGene.segment_wall_collision,
    )
    if hit_target_id is not None and not is_practice_mode:
        pending_hook_hit_requests.append({
            "hook_id": grab_hook.hook_id,
            "target_id": hit_target_id,
        })
        particles.ring(
            grab_hook.x, grab_hook.y, (255, 205, 110),
            count=22, radius=28, lifetime=420, size=4,
        )
    weapon_state.update_reload()

    current_tile = (
        int((my_player.X + my_player.rect.width / 2) // TileGene.tile_size),
        int((my_player.Y + my_player.rect.height / 2) // TileGene.tile_size),
    )
    rune_tile = next(
        (
            (current_tile[0] + offset_x, current_tile[1] + offset_y)
            for offset_x, offset_y in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1))
            if abs(offset_x) + abs(offset_y) <= RUNE_TRIGGER_TILE_RANGE
            and (tile := TileGene.get_tile_at(current_tile[0] + offset_x, current_tile[1] + offset_y))
            and tile.tile_type == 5
        ),
        None,
    )
    rune_ping = None
    if rune_tile is not None:
        if active_rune_tile != rune_tile:
            rune_ping = (
                (rune_tile[0] + 0.5) * TileGene.tile_size,
                (rune_tile[1] + 0.5) * TileGene.tile_size,
            )
            active_rune_tile = rune_tile
    else:
        active_rune_tile = None

    effect_delta = max(0, now - last_effect_tick)
    last_effect_tick = now
    particles.update(effect_delta)
    if my_player.is_dashing:
        particles.emit(
            my_player.X + my_player.rect.width / 2,
            my_player.Y + my_player.rect.height / 2,
            (255, 255, 180), count=2, speed=35, lifetime=180, size=4,
        )
    if vision_skill_until and now >= vision_skill_until:
        vision_skill_until = 0
        vision_shape_override = None
    player_center_x, player_center_y = get_player_world_center(
        my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height()
    )
    if now >= next_supply_drop_at:
        spawn_supply_drop(now)
        next_supply_drop_at = now + SUPPLY_DROP_INTERVAL_MS
    if (
        not is_practice_mode
        and selected_game_mode != GAME_MODE_DEBUG
        and now >= next_unique_supply_drop_at - UNIQUE_SUPPLY_WARNING_MS
    ):
        spawn_unique_supply_drop(now)
        next_unique_supply_drop_at += UNIQUE_SUPPLY_INTERVAL_MS

    player_rect = my_player.rect
    collect_treasure(TileGene.treasure_at(player_rect))
    remaining_supply_drops = []
    for supply in supply_drops:
        if now >= supply["expires_at"]:
            continue
        supply_rect = pygame.Rect(
            round(supply["x"] - SUPPLY_DROP_RADIUS),
            round(supply["y"] - SUPPLY_DROP_RADIUS),
            SUPPLY_DROP_RADIUS * 2,
            SUPPLY_DROP_RADIUS * 2,
        )
        if now < supply["warning_until"]:
            remaining_supply_drops.append(supply)
            continue
        if player_rect.colliderect(supply_rect):
            if is_practice_mode or debug_mode:
                system_message = apply_supply_reward(supply["type"])
            else:
                pending_supply_collect_ids.add(supply["id"])
                remaining_supply_drops.append(supply)
                continue
        else:
            remaining_supply_drops.append(supply)
    supply_drops = remaining_supply_drops

    pending_bombs = []
    bomb_launches = []
    for bomb in active_bombs:
        if bomb.pop("just_armed", False) and not is_practice_mode:
            bomb_launches.append({"id": bomb["bomb_id"], "skill": bomb["skill_source"]})
        if now < bomb["explode_at"]:
            pending_bombs.append(bomb)
            continue
        explosion_radius = bomb.get("radius", BOMB_RADIUS)
        explosion_damage = bomb.get("damage", BOMB_DAMAGE)
        active_explosions.append({
            "x": bomb["x"], "y": bomb["y"],
            "radius": explosion_radius,
            "started_at": now, "until": now + EXPLOSION_DURATION_MS,
            "animation": FrameAnimation(
                IML.GetExplosionFrames(),
                max(1, EXPLOSION_DURATION_MS // max(1, len(IML.GetExplosionFrames()))),
                loop=False,
            ),
        })
        explosion_color = (255, 75, 35) if bomb.get("self_destruct") else (255, 100, 30)
        particles.emit(
            bomb["x"], bomb["y"], explosion_color,
            count=80 if bomb.get("self_destruct") else 45,
            speed=240 if bomb.get("self_destruct") else 180,
            lifetime=950 if bomb.get("self_destruct") else 700,
            size=10 if bomb.get("self_destruct") else 8,
            gravity=90,
        )
        particles.ring(
            bomb["x"], bomb["y"], (255, 210, 85),
            count=40 if bomb.get("self_destruct") else 24,
            radius=explosion_radius,
            lifetime=750 if bomb.get("self_destruct") else 500,
            size=8 if bomb.get("self_destruct") else 6,
        )
        screen_shake = min(
            SCREEN_SHAKE_MAX,
            screen_shake + (SCREEN_SHAKE_MAX if bomb.get("self_destruct") else 8),
        )
        if bomb.get("self_destruct"):
            pending_spectator_skill_events.append({
                "skill": "자폭",
                "x": bomb["x"],
                "y": bomb["y"],
            })
        for p_id, p_info in frame_server_players.items():
            if is_hidden_player(p_info):
                continue
            if bomb.get("self_destruct") and str(p_id) == str(network.player_id):
                continue
            player_center_x = p_info["posX"] + IML.Player.get_width() / 2
            player_center_y = p_info["posY"] + IML.Player.get_height() / 2
            distance = math.hypot(player_center_x - bomb["x"], player_center_y - bomb["y"])
            if distance <= explosion_radius:
                pending_hit_events.append({
                    "target_id": p_id,
                    "damage": explosion_damage,
                    "skill_source": bomb["skill_source"],
                    "bomb_id": bomb["bomb_id"],
                    "hit_part": "body",
                    "attacker_id": network.player_id,
                    "weapon_id": weapon_state.weapon_id,
                })
        for clone in linked_clones:
            if math.hypot(clone["x"] - bomb["x"], clone["y"] - bomb["y"]) <= explosion_radius:
                pending_hit_events.append({
                    "target_id": f"clone:{clone['clone_id']}",
                    "target_kind": "clone",
                    "clone_id": clone["clone_id"],
                    "attacker_id": network.player_id,
                    "damage": explosion_damage,
                    "skill_source": bomb["skill_source"],
                    "bomb_id": bomb["bomb_id"],
                    "hit_part": "body",
                    "weapon_id": weapon_state.weapon_id,
                })
        if bomb.get("self_destruct"):
            if is_practice_mode:
                my_player.Hp = 0
                practice_respawn_at = now + PRACTICE_SUICIDE_RESPAWN_MS
                respawn_ms_remaining = PRACTICE_SUICIDE_RESPAWN_MS
            else:
                pending_hit_events.append({
                    "target_id": network.player_id,
                    "attacker_id": network.player_id,
                    "damage": max(PLAYER_MAX_HP * 2, my_player.Hp),
                    "hit_part": "body",
                    "weapon_id": weapon_state.weapon_id,
                    "skill_source": "자폭",
                    "bomb_id": bomb["bomb_id"],
                })
        if (is_practice_mode or debug_mode) and training_dummy is not None and training_dummy.Hp > 0:
            dummy_center_x = training_dummy.rect.centerx
            dummy_center_y = training_dummy.rect.centery
            if math.hypot(dummy_center_x - bomb["x"], dummy_center_y - bomb["y"]) <= explosion_radius:
                previous_hp = training_dummy.Hp
                training_dummy.Hp = max(0, training_dummy.Hp - explosion_damage)
                damage_numbers.append({
                    "x": dummy_center_x,
                    "y": training_dummy.rect.top,
                    "damage": previous_hp - training_dummy.Hp,
                    "color": (255, 255, 255),
                    "started_at": now,
                    "lifetime": DAMAGE_TEXT_LIFETIME_MS,
                })
                if training_dummy.Hp <= 0:
                    training_dummy.respawn_at = now + TRAINING_DUMMY_RESPAWN_MS
    active_bombs = pending_bombs
    active_explosions = [explosion for explosion in active_explosions if now < explosion["until"]]
    _update_black_holes(now, frame_server_players, is_practice_mode)
    active_plasma_beams[:] = [
        beam for beam in active_plasma_beams if now < beam["until"]
    ]
    active_aim_locks[:] = [
        lock for lock in active_aim_locks if now < lock["until"]
    ]
    for beam in active_plasma_beams:
        if beam.get("visual_only"):
            continue
        if beam.get("charge_frames_remaining", 0) > 0:
            beam["charge_frames_remaining"] -= 1
            if beam["charge_frames_remaining"] > 0:
                continue
        if now >= beam["next_damage_at"]:
            _damage_plasma_beam(beam, frame_server_players, now)
            beam["next_damage_at"] = now + PLASMA_DAMAGE_INTERVAL_MS

    reverse_dummy = (
        (training_dummy.X, training_dummy.Y)
        if (is_practice_mode or debug_mode) and training_dummy is not None and training_dummy.Hp > 0
        else None
    )
    reverse_shot = pending_reverse_shot
    pending_reverse_shot = None
    reverse_view = {}
    if is_practice_mode:
        reverse_view = _practice_reverse_frame(now, reverse_shot, reverse_dummy)
    player_world_x, player_world_y = get_player_world_center(
        my_player.X,
        my_player.Y,
        IML.Player.get_width(),
        IML.Player.get_height(),
    )
    # 스킬 은신과 지형 은폐를 분리해 서버가 각각의 상태를 전달합니다.
    in_bush = TileGene.is_in_bush(player_world_x, player_world_y)
    if in_bush:
        if not bush_entered_at:
            bush_entered_at = now
            next_bush_leaf_at = now + BUSH_LEAF_DELAY_MS
        elif now >= next_bush_leaf_at:
            bush_leaf_request_token += 1
            if is_practice_mode:
                particles.leaves(my_player.rect.centerx, my_player.rect.bottom - 8)
            else:
                pending_bush_leaf_requests.append({
                    "token": bush_leaf_request_token,
                })
            next_bush_leaf_at = now + BUSH_LEAF_INTERVAL_MS
    else:
        bush_entered_at = 0
        next_bush_leaf_at = 0
    local_sound_center = (player_world_x, player_world_y)
    if not is_practice_mode:
        send_data = {
            "shared_snapshot": True,
            "posX": my_player.X,
            "posY": my_player.Y,
            "move_input": move_input,
            "sprint": my_player.sprinting,
            "dash": my_player.is_dashing,
            "teleport": any(event.get("skill") == "텔포" for event in pending_spectator_skill_events),
            "reverse_shot": reverse_shot,
            "reverse_dummy": reverse_dummy,
            "rune_ping": rune_ping,
            "hp": my_player.Hp,
            "kill_count": local_kill_count,
            "angle": Weapon_Angle,
            "weapon_id": weapon_state.weapon_id,
            "melee_attack_weapon_id": (
                melee_attack_weapon_id
                if now < knife_attack_until and melee_attack_weapon_id in MELEE_WEAPON_IDS
                else None
            ),
            "melee_attack_remaining_ms": max(0, min(MELEE_ATTACK_DURATION_MS, knife_attack_until - now)),
            "is_moving": bool(my_player.is_moving),
            "facing_left": bool(my_player.facing_left),
            "magazine_ammo": weapon_state.magazine_ammo,
            "reserve_ammo": weapon_state.reserve_ammo,
            "stealth": now < stealth_until,
            "hawk_vision_remaining_ms": max(0, min(VISION_DURATION_MS, vision_skill_until - now)),
            "in_bush": in_bush,
            "stealth_token": stealth_token,
            "wards": wards,
            "heal_token": heal_token,
            "heal_amount": pending_heal_amount,
            "shield_token": shield_token,
            "shield_active": shield_hp > 0,
        }
        if flagdown:
            # 진행 중에는 로컬 파일과 서버의 시리즈별 밴 목록만 동기화합니다.
            send_data["flagdown_skill_bans"] = {
                "series_id": flagdown_series_id,
                "skills": sorted(flagdown_banned_skills),
            }
            if flagdown_phase == "pick":
                # 로드아웃 전체는 실제 스킬 선택 단계에서만 서버에 제출합니다.
                local_flagdown_loadout = {
                    slot.key_name: slot.assigned_skill for slot in quick_slots
                    if slot.assigned_skill in FLAGDOWN_SKILL_NAMES
                }
                send_data["skill_loadout"] = local_flagdown_loadout
                send_data["flagdown_skill_selection"] = _build_flagdown_skill_selection_payload(
                    local_flagdown_loadout,
                    reset_skill_values=not local_flagdown_loadout,
                )
            send_data["flagdown_skill_reward_ack"] = last_processed_flagdown_reward_id

        # 서버는 생략된 이벤트 목록을 빈 목록으로 처리합니다. 와드 등 지속 상태는 매번 보냅니다.
        for field, requests in (
            ("bomb_launches", bomb_launches),
            ("destroyed_treasures", pending_treasure_destroys),
            ("destroyed_furniture", pending_furniture_destroys),
            ("hit_events", pending_hit_events if my_player.Hp > 0 else ()),
            ("hook_launch_requests", pending_hook_launch_requests),
            ("hook_hit_requests", pending_hook_hit_requests),
            ("hook_release_requests", pending_hook_release_requests),
            ("mine_placement_requests", pending_mine_placements),
            ("mine_removal_requests", pending_mine_removal_requests),
            ("ward_damage_requests", pending_ward_damage_requests),
            ("supply_spawn_requests", pending_supply_spawn_requests),
            ("supply_collect_ids", pending_supply_collect_ids),
            ("bush_leaf_requests", pending_bush_leaf_requests),
            ("spectator_skill_events", pending_spectator_skill_events),
            ("flagdown_used_skills", pending_flagdown_used_skills),
            ("weapon_effect_requests", pending_weapon_effect_requests),
            ("third_weapon_use_requests", pending_third_weapon_use_requests),
        ):
            if requests:
                send_data[field] = list(requests) if isinstance(requests, set) else requests

    for bullet in bullets:
        if getattr(bullet, "just_fired", False):
            if not is_practice_mode:
                send_data.setdefault("bullets", []).append(_bullet_packet(bullet))
            bullet.just_fired = False
    try:
        server_raw = None
        own_snapshot = None
        if not is_practice_mode:
            admin_panel.exchange(network.client)
            network.client.sendall(protocol.dumps(send_data))
            server_raw = network.client.recv(NETWORK_BUFFER_SIZE)
            if not server_raw:
                raise ConnectionError("서버가 동기화 연결을 종료했습니다.")
        if server_raw:
            server_response = _load_network_dict(server_raw)
            if server_response.get("type") == "match_cancelled":
                selected_game_mode = GAME_MODE_NORMAL
                local_match = False
                debug_mode = False
                reset_match_state()
                lobby_notice = "다른 플레이어가 나가 매치가 취소되었습니다."
                lobby_notice_until = pygame.time.get_ticks() + 5000
                ScreenState = "ModeSelectView"
                return
            if server_response.get("type") == "lobby_status":
                selected_game_mode = GAME_MODE_NORMAL
                local_match = False
                debug_mode = False
                network.lobby_status = server_response
                reset_match_state()
                ScreenState = "ModeSelectView"
                return
            if not all(isinstance(player, dict) for player in server_response.values()):
                raise ValueError("서버 게임 스냅샷의 플레이어 형식이 올바르지 않습니다.")
            server_players = server_response
            snapshot_received_at = pygame.time.get_ticks()
            _sync_remote_animation_deadlines(server_players, snapshot_received_at)
            pending_spectator_skill_events.clear()
            pending_flagdown_used_skills.clear()
            pending_hook_launch_requests.clear()
            pending_hook_hit_requests.clear()
            pending_hook_release_requests.clear()
            spectator_mode.update_snapshot(server_players, network.player_id)
            pending_bush_leaf_requests.clear()
            own_snapshot = server_players.get(network.player_id)
            achievement_view.receive(own_snapshot)
            admin_panel.sync(own_snapshot, pygame.time.get_ticks())
            reverse_view = own_snapshot or {}
            if not admin_panel.skills:
                # 차단과 겹쳐 거부된 설치 요청은 나중에 허용되어도 재전송하지 않는다.
                pending_mine_placements.clear()
                wards[:] = [tuple(ward) for ward in reverse_view.get("wards", wards)]
                if stealth_token != reverse_view.get("stealth_token", stealth_token):
                    stealth_token = reverse_view["stealth_token"]
                    stealth_until = 0
            local_player_dead = (
                own_snapshot is not None
                and own_snapshot.get("hp", 0) <= 0
            )
            if local_player_dead:
                remote_bullets.clear()
                active_aim_locks.clear()
                active_black_holes[:] = [
                    hole for hole in active_black_holes
                    if str(hole.get("owner_id")) == str(network.player_id)
                ]
                active_plasma_beams[:] = [
                    beam for beam in active_plasma_beams
                    if str(beam.get("owner_id")) == str(network.player_id)
                ]
            spectator_mode.reconcile(server_players, network.player_id)
            if own_snapshot:
                server_weather = own_snapshot.get("weather")
                if (
                    server_weather in ("rain", "snow")
                    and server_weather != active_world_weather
                ):
                    world_effects.activate(
                        selected_game_mode,
                        (
                            TileGene.map_width * TileGene.tile_size,
                            TileGene.map_height * TileGene.tile_size,
                        ),
                        force=True,
                        weather=server_weather,
                    )
                    active_world_weather = server_weather
            event_snapshot = own_snapshot or {}
            for effect_event in _snapshot_events(
                event_snapshot, "weapon_effect_events"
            ):
                event_id = effect_event.get("event_id")
                if event_id is None or event_id in processed_weapon_effect_event_ids:
                    continue
                processed_weapon_effect_event_ids.add(event_id)
                if local_player_dead:
                    continue
                if str(effect_event.get("owner_id")) == str(network.player_id):
                    continue
                effect_age_ms = max(0, int(effect_event.get("age_ms", 0)))
                if effect_event.get("type") == "blackhole_spawn":
                    _spawn_black_hole(
                        effect_event["x"],
                        effect_event["y"],
                        effect_event.get("owner_id"),
                        now,
                        replicate=False,
                        age_ms=effect_age_ms,
                    )
                elif effect_event.get("type") == "plasma_beam":
                    started_at = now - effect_age_ms
                    charge_ms = max(0, int(effect_event.get("charge_ms", PLASMA_CHARGE_DURATION_MS)))
                    duration_ms = max(1, int(effect_event.get("duration_ms", PLASMA_BEAM_DURATION_MS)))
                    fires_at = started_at + charge_ms
                    until = fires_at + duration_ms
                    if now < until:
                        owner_info = server_players.get(effect_event.get("owner_id"))
                        source_x = (
                            float(owner_info.get("posX", effect_event["x1"]))
                            if owner_info is not None
                            else effect_event["x1"]
                        )
                        source_y = (
                            float(owner_info.get("posY", effect_event["y1"]))
                            if owner_info is not None
                            else effect_event["y1"]
                        )
                        distance = math.hypot(
                            source_x - local_sound_center[0],
                            source_y - local_sound_center[1],
                        )
                        play_spatial_weapon_sound(
                            weapon_sounds, "laser_shoot", distance
                        )
                        beam = {
                            "x1": effect_event["x1"],
                            "y1": effect_event["y1"],
                            "x2": effect_event["x2"],
                            "y2": effect_event["y2"],
                            "angle": effect_event["angle"],
                            "direction_x": math.cos(effect_event["angle"]),
                            "direction_y": math.sin(effect_event["angle"]),
                            "owner_id": effect_event.get("owner_id"),
                            "started_at": started_at,
                            "fires_at": fires_at,
                            "next_damage_at": until,
                            "until": until,
                            "visual_only": True,
                        }
                        beam["rendered_width"] = _plasma_beam_render_width(
                            beam, camera_zoom
                        )
                        _prepare_plasma_beam_frames(beam)
                        active_plasma_beams.append(beam)
            if own_snapshot:
                active_mines[:] = [
                    {
                        **mine,
                        "armed_at": now + int(mine.get("armed_in_ms", 0)),
                        **(
                            {
                                "detonates_at": now + int(
                                    mine["detonates_in_ms"]
                                )
                            }
                            if mine.get("detonates_in_ms") is not None
                            else {}
                        ),
                    }
                    for mine in _snapshot_events(event_snapshot, "active_mines")
                ]
                mine_ack_id = own_snapshot.get("mine_ack_id", 0)
                if isinstance(mine_ack_id, int) and not isinstance(mine_ack_id, bool):
                    pending_mine_placements[:] = [
                        request
                        for request in pending_mine_placements
                        if request["request_id"] > mine_ack_id
                    ]
                for blast in _snapshot_events(
                    event_snapshot, "mine_blast_events"
                ):
                    mine_id = blast.get("mine_id")
                    if mine_id is None or mine_id in processed_mine_blast_ids:
                        continue
                    processed_mine_blast_ids.add(mine_id)
                    blast_x = blast.get("x", 0)
                    blast_y = blast.get("y", 0)
                    active_explosions.append({
                        "x": blast_x,
                        "y": blast_y,
                        "radius": blast.get("radius", MINE_BLAST_RADIUS),
                        "started_at": now,
                        "until": now + EXPLOSION_DURATION_MS,
                        "animation": FrameAnimation(
                            IML.GetExplosionFrames(),
                            max(
                                1,
                                EXPLOSION_DURATION_MS
                                // max(1, len(IML.GetExplosionFrames())),
                            ),
                            loop=False,
                        ),
                    })
                    particles.emit(
                        blast_x, blast_y, (255, 115, 40),
                        count=90, speed=210, lifetime=900, size=9, gravity=60,
                    )
                    particles.ring(
                        blast_x, blast_y, (255, 225, 125),
                        count=48, radius=blast.get("radius", MINE_BLAST_RADIUS),
                        lifetime=700, size=6,
                    )
                    particles.emit(
                        blast_x, blast_y, (245, 245, 220),
                        count=30, speed=110, lifetime=520, size=5,
                    )
                    screen_shake = min(SCREEN_SHAKE_MAX, screen_shake + 7)
            for reward in _snapshot_events(
                event_snapshot, "flagdown_skill_rewards"
            ):
                reward_id = reward.get("event_id")
                if (
                    not isinstance(reward_id, int)
                    or isinstance(reward_id, bool)
                    or reward_id <= last_processed_flagdown_reward_id
                ):
                    continue
                apply_flagdown_skill_reward(reward)
                last_processed_flagdown_reward_id = reward_id
            linked_clones[:] = event_snapshot.get("linked_clones", [])
            current_clone_ids = {
                clone["clone_id"] for clone in linked_clones
            }
            for clone in linked_clones:
                if clone["clone_id"] in known_linked_clone_ids:
                    continue
                particles.ring(
                    clone["x"], clone["y"], (115, 225, 255),
                    count=36, radius=52, lifetime=800, size=5,
                )
                particles.emit(
                    clone["x"], clone["y"], (190, 250, 255),
                    count=28, speed=100, lifetime=650, size=5,
                    gravity=-18,
                )
            known_linked_clone_ids.clear()
            known_linked_clone_ids.update(current_clone_ids)
            for effect_event in _snapshot_events(
                event_snapshot, "spectator_skill_events"
            ):
                event_id = effect_event.get("event_id")
                if event_id is None:
                    continue
                skill_name = effect_event.get("skill")
                if skill_name == "\ud154\ud3ec":
                    if event_id in processed_teleport_effect_ids:
                        continue
                    processed_teleport_effect_ids.add(event_id)
                    if str(effect_event.get("player_id")) == str(network.player_id):
                        continue
                    effect_age_ms = max(0, int(effect_event.get("age_ms", 0)))
                    if effect_age_ms < 900:
                        effect_started_at = now - effect_age_ms
                        _start_teleport_visual(
                            effect_event.get("x", 0), effect_event.get("y", 0),
                            effect_started_at,
                        )
                        if "target_x" in effect_event and "target_y" in effect_event:
                            _start_teleport_visual(
                                effect_event["target_x"], effect_event["target_y"],
                                effect_started_at,
                            )
                    continue
                if skill_name == "그랩":
                    if (
                        event_id in processed_grab_effect_ids
                        or str(effect_event.get("player_id"))
                        == str(network.player_id)
                    ):
                        continue
                    processed_grab_effect_ids.add(event_id)
                    age_ms = max(0, int(effect_event.get("age_ms", 0)))
                    remote_grab_effects.append({
                        "x": effect_event.get("x", 0),
                        "y": effect_event.get("y", 0),
                        "target_x": effect_event.get("target_x", effect_event.get("x", 0)),
                        "target_y": effect_event.get("target_y", effect_event.get("y", 0)),
                        "started_at": now - age_ms,
                    })
                    continue
                if skill_name != "\uc790\ud3ed" or event_id in processed_suicide_effect_ids:
                    continue
                processed_suicide_effect_ids.add(event_id)
                if str(effect_event.get("player_id")) == str(network.player_id):
                    continue
                effect_x = effect_event.get("x", 0)
                effect_y = effect_event.get("y", 0)
                effect_age_ms = max(0, int(effect_event.get("age_ms", 0)))
                if effect_age_ms >= EXPLOSION_DURATION_MS:
                    continue
                effect_started_at = now - effect_age_ms
                active_explosions.append({
                    "x": effect_x,
                    "y": effect_y,
                    "radius": SUICIDE_RADIUS,
                    "started_at": effect_started_at,
                    "until": effect_started_at + EXPLOSION_DURATION_MS,
                    "animation": FrameAnimation(
                        IML.GetExplosionFrames(),
                        max(
                            1,
                            EXPLOSION_DURATION_MS
                            // max(1, len(IML.GetExplosionFrames())),
                        ),
                        loop=False,
                    ),
                })
                particles.emit(
                    effect_x,
                    effect_y,
                    (255, 75, 35),
                    count=80,
                    speed=240,
                    lifetime=950,
                    size=10,
                    gravity=90,
                )
                particles.ring(
                    effect_x,
                    effect_y,
                    (255, 210, 85),
                    count=40,
                    radius=SUICIDE_RADIUS,
                    lifetime=750,
                    size=8,
                )
                screen_shake = min(SCREEN_SHAKE_MAX, screen_shake + SCREEN_SHAKE_MAX)
            for leaf_event in _snapshot_events(event_snapshot, "bush_leaf_events"):
                event_id = leaf_event.get("event_id")
                if event_id is None or event_id in processed_bush_leaf_event_ids:
                    continue
                processed_bush_leaf_event_ids.add(event_id)
                particles.leaves(
                    leaf_event.get("x", 0),
                    leaf_event.get("y", 0),
                    count=12,
                    seed=leaf_event.get("seed"),
                )
            for kill_event in _snapshot_events(event_snapshot, "kill_events"):
                event_id = kill_event.get("event_id")
                if event_id is None or event_id in processed_kill_event_ids:
                    continue
                processed_kill_event_ids.add(event_id)
                event_age_ms = max(0, int(kill_event.get("age_ms", 0)))
                kill_feed.append({
                    **kill_event,
                    "started_at": now - event_age_ms,
                })
                if kill_event.get("cause") == "bat":
                    play_weapon_sound(weapon_sounds, "bat_kill")
                    launch = create_bat_launch(
                        kill_event,
                        TileGene.map_width * TileGene.tile_size,
                        TileGene.map_height * TileGene.tile_size,
                        now - event_age_ms,
                    )
                    if launch is not None:
                        bat_launch_animations[str(kill_event.get("target_id"))] = launch
            kill_feed = [event for event in kill_feed if now - event["started_at"] < 5000][-5:]
            for damage_event in _snapshot_events(event_snapshot, "damage_events"):
                event_id = damage_event.get("event_id")
                if event_id in processed_damage_event_ids:
                    continue
                processed_damage_event_ids.add(event_id)
                target_id = damage_event.get("target_id")
                if target_id == network.player_id:
                    damage_indicators.on_damage(damage_event, network.player_id, snapshot_received_at)
                if (
                    local_player_dead
                    and str(target_id) == str(network.player_id)
                ):
                    continue
                target = server_players.get(target_id)
                if target is None and str(target_id) == str(network.player_id):
                    target = {
                        "posX": my_player.X,
                        "posY": my_player.Y,
                    }
                damage_age_ms = max(0, int(damage_event.get("age_ms", 0)))
                if damage_age_ms >= DAMAGE_TEXT_LIFETIME_MS:
                    continue
                hit_damage = damage_event.get("damage", 0)
                hit_weapon_id = damage_event.get("weapon_id")
                if (
                    (
                        str(damage_event.get("attacker_id"))
                        == str(network.player_id)
                        or str(target_id) == str(network.player_id)
                    )
                    and isinstance(hit_damage, int)
                    and not isinstance(hit_damage, bool)
                    and hit_damage > 0
                ):
                    fallback_x = my_player.X + my_player.rect.width / 2
                    fallback_y = my_player.Y + my_player.rect.height / 2
                    _trigger_hit_feedback(
                        damage_event.get(
                            "clone_x", damage_event.get("hit_x", fallback_x)
                        ),
                        damage_event.get(
                            "clone_y", damage_event.get("hit_y", fallback_y)
                        ),
                        now,
                        hit_weapon_id,
                    )
                if target is not None:
                    damage_x = target.get("posX", my_player.X) + my_player.rect.width / 2
                    damage_y = target.get("posY", my_player.Y) + my_player.rect.height / 2
                    if (
                        str(damage_event.get("attacker_id"))
                        == str(network.player_id)
                        and hit_weapon_id == "Revolver_golden"
                        and isinstance(hit_damage, int)
                        and not isinstance(hit_damage, bool)
                        and hit_damage > 0
                    ):
                        system_message = (
                            f"황금 리볼버 명중! {hit_damage} 피해"
                        )
                    damage_numbers.append({
                        "x": damage_x,
                        "y": target.get("posY", my_player.Y),
                        "damage": damage_event.get("damage", 0),
                        "color": (
                            (105, 220, 255)
                            if damage_event.get("weapon_id") == "spirit_trial"
                            else (255, 235, 100)
                            if damage_event.get("hit_part") == "head"
                            else (255, 255, 255)
                        ),
                        "started_at": now - damage_age_ms,
                        "lifetime": DAMAGE_TEXT_LIFETIME_MS,
                    })
                    if damage_event.get("weapon_id") == "spirit_trial":
                        particles.emit(
                            damage_x,
                            damage_y,
                            (105, 220, 255),
                            count=32,
                            speed=140,
                            lifetime=700,
                            size=6,
                            gravity=-24,
                        )
                        particles.ring(
                            damage_x,
                            damage_y,
                            (205, 250, 255),
                            count=28,
                            radius=52,
                            lifetime=650,
                            size=4,
                        )
                    if damage_event.get("scythe_explosion"):
                        particles.emit(
                            damage_x, damage_y, (255, 115, 35),
                            count=42, speed=175, lifetime=720, size=7,
                        )
                        particles.ring(
                            damage_x, damage_y, (255, 220, 95),
                            count=36, radius=64, lifetime=680, size=5,
                        )
                    if damage_event.get("clone_id") is not None:
                        clone_x = damage_event.get("clone_x", damage_x)
                        clone_y = damage_event.get("clone_y", damage_y)
                        particles.emit(
                            clone_x,
                            clone_y,
                            (105, 220, 255),
                            count=24,
                            speed=115,
                            lifetime=600,
                            size=5,
                        )
                        particles.ring(
                            clone_x,
                            clone_y,
                            (190, 245, 255),
                            count=24,
                            radius=42,
                            lifetime=600,
                            size=4,
                        )
                        if damage_event.get("clone_damage", 0) > 0:
                            damage_numbers.append({
                                "x": clone_x,
                                "y": clone_y,
                                "damage": damage_event["clone_damage"],
                                "color": (125, 225, 255),
                                "started_at": now,
                                "lifetime": DAMAGE_TEXT_LIFETIME_MS,
                            })
                    if damage_event.get("stun_ms", 0) > 0:
                        particles.emit(
                            damage_x,
                            damage_y,
                            (90, 210, 255),
                            count=36,
                            speed=125,
                            lifetime=760,
                            size=5,
                            gravity=-20,
                        )
                        particles.emit(
                            damage_x,
                            damage_y,
                            (230, 255, 255),
                            count=18,
                            speed=85,
                            lifetime=420,
                            size=3,
                        )
                        particles.ring(
                            damage_x,
                            damage_y,
                            (180, 245, 255),
                            count=32,
                            radius=55,
                            lifetime=800,
                            size=4,
                        )
                if str(target_id) == str(network.player_id):
                    hurt_flash_started_at = now
                    screen_shake = min(SCREEN_SHAKE_MAX, screen_shake + 7)
                    particles.emit(
                        my_player.rect.centerx,
                        my_player.rect.centery,
                        (255, 75, 75),
                        count=16,
                        speed=100,
                        lifetime=420,
                        size=5,
                    )
            synchronized_treasures = {
                tuple(treasure) for treasure in event_snapshot.get("destroyed_treasures", [])
            }
            synchronized_furniture = {
                tuple(furniture) for furniture in event_snapshot.get("destroyed_furniture", [])
            }
            synchronized_rune_alerts = []
            if own_snapshot:
                synchronized_rune_alerts = own_snapshot.get("rune_alerts", [])
                synchronized_supply_drops = []
                for supply in _snapshot_events(own_snapshot, "supply_drops"):
                    warning_remaining_ms = supply.get("warning_remaining_ms", 0)
                    if (
                        supply.get("type") == "special_weapon"
                        and warning_remaining_ms <= 0
                        and supply.get("id") not in announced_unique_supply_ids
                    ):
                        announced_unique_supply_ids.add(supply.get("id"))
                        unique_supply_notice = "유니크 보급품이 맵에 떨어졌습니다!"
                        unique_supply_notice_until = now + 3500
                    synchronized_supply_drops.append({
                        **supply,
                        "fall_started_at": now - (
                            supply.get("warning_duration_ms", SUPPLY_DROP_WARNING_MS)
                            - warning_remaining_ms
                        ),
                        "warning_until": now + warning_remaining_ms,
                        "expires_at": now + supply.get("expires_remaining_ms", 0),
                    })
                supply_drops = synchronized_supply_drops
                pending_supply_spawn_requests.clear()
                pending_supply_collect_ids.clear()
                pending_mine_removal_requests.clear()
                pending_ward_damage_requests.clear()
                reported_wards = own_snapshot.get("wards", [])
                if isinstance(reported_wards, list):
                    wards[:] = [
                        (float(ward[0]), float(ward[1]))
                        for ward in reported_wards
                        if isinstance(ward, (list, tuple)) and len(ward) == 2
                    ]
                for collection_event in _snapshot_events(
                    own_snapshot, "supply_collection_events"
                ):
                    event_id = collection_event.get("event_id")
                    if event_id in processed_supply_collection_ids:
                        continue
                    processed_supply_collection_ids.add(event_id)
                    if str(collection_event.get("player_id")) == str(network.player_id):
                        system_message = apply_supply_reward(
                            collection_event.get("type"),
                            collection_event.get("weapon_id"),
                        )
                reconcile_third_weapon(own_snapshot.get("third_weapon_id"))
            for tile_x, tile_y in synchronized_treasures:
                TileGene.destroy_treasure(tile_x, tile_y)
            synchronized_furniture_changes = []
            for tile_x, tile_y in synchronized_furniture:
                if TileGene.destroy_furniture(tile_x, tile_y, rebuild_surface=False):
                    synchronized_furniture_changes.append((tile_x, tile_y))
            if synchronized_furniture_changes:
                TileGene.refresh_world_surface(synchronized_furniture_changes)
            rune_alerts = synchronized_rune_alerts
            pending_treasure_destroys.clear()
            pending_furniture_destroys.clear()
            pending_hit_events.clear()
            pending_weapon_effect_requests.clear()
            pending_third_weapon_use_requests.clear()
            pending_heal_amount = 0
            zone_elapsed_ms = max(
                zone_elapsed_ms,
                max(0, int(server_players.get(network.player_id, {}).get("zone_elapsed_ms", 0))),
            )
            if own_snapshot:
                score_snapshot = own_snapshot.get("kill_scores", {})
                local_kill_count = int(
                    own_snapshot.get(
                        "kill_count",
                        score_snapshot.get(network.player_id, local_kill_count),
                    )
                )
                match_elapsed_ms = int(own_snapshot.get("match_elapsed_ms", match_elapsed_ms))
                if selected_game_mode == GAME_MODE_FLAGDOWN and not is_practice_mode:
                    # 서버 밴 목록을 로컬 파일에 저장하고 인벤토리와 슬롯에도 적용합니다.
                    previous_round_number = flagdown_round_number
                    _sync_flagdown_skill_bans(own_snapshot)
                    if flagdown_round_number != previous_round_number:
                        # 새 라운드 시작 시 이전 라운드의 전투 상태를 초기화합니다.
                        third_weapon_id = None
                        for crate_weapon_id in SPECIAL_CRATE_WEAPONS:
                            weapon_state.reset_weapon_ammo(crate_weapon_id)
                        if weapon_state.weapon_id in SPECIAL_CRATE_WEAPONS:
                            select_weapon(main_weapon_id)
                            weapon_state.reset_weapon_ammo(main_weapon_id)
                        skill_cooldowns.clear()
                        for collection in (
                            damage_indicators,
                            bullets,
                            active_bombs,
                            active_explosions,
                            active_black_holes,
                            active_plasma_beams,
                            active_mines,
                            pending_hit_events,
                            pending_spectator_skill_events,
                            pending_weapon_effect_requests,
                            wards,
                        ):
                            collection.clear()
                respawn_ms_remaining = int(own_snapshot.get("respawn_ms_remaining", 0))
                if own_snapshot.get("position_rejected"):
                    my_player.X = own_snapshot.get("posX", my_player.X)
                    my_player.Y = own_snapshot.get("posY", my_player.Y)
                    my_player.rect.topleft = (round(my_player.X), round(my_player.Y))
                    my_player._update_hitboxes()
                was_dead = my_player.Hp <= 0
                my_player.Hp = own_snapshot.get("hp", my_player.Hp)
                shield_hp = int(own_snapshot.get("shield_hp", shield_hp))
                shield_token = int(own_snapshot.get("shield_token", shield_token))
                if shield_hp > 0:
                    shield_remaining_ms = max(
                        0, int(own_snapshot.get("shield_remaining_ms", 0))
                    )
                    server_shield_until = now + shield_remaining_ms
                    shield_until = (
                        min(shield_until, server_shield_until)
                        if shield_until > now
                        else server_shield_until
                    )
                else:
                    shield_until = 0
                if respawning_mode and was_dead and my_player.Hp > 0:
                    damage_indicators.clear()
                    my_player.X = own_snapshot.get("posX", my_player.X)
                    my_player.Y = own_snapshot.get("posY", my_player.Y)
                    my_player.rect.topleft = (round(my_player.X), round(my_player.Y))
                    my_player._update_hitboxes()
                    for respawn_weapon_id in (
                        main_weapon_id,
                        "pistol",
                        "knife",
                        third_weapon_id,
                    ):
                        if respawn_weapon_id:
                            weapon_state.refill_magazine(respawn_weapon_id)
                local_stun_until = now + own_snapshot.get("stun_ms_remaining", 0)
                weapon_id = own_snapshot.get("weapon_id", weapon_state.weapon_id)
                if weapon_id == weapon_state.weapon_id:
                    if preserve_magazine_after_chest:
                        preserve_magazine_after_chest = False
                    elif not weapon_state.is_reloading_now():
                        weapon_state.magazine_ammo = own_snapshot.get(
                            "magazine_ammo", weapon_state.magazine_ammo
                        )
                        weapon_state.reserve_ammo = own_snapshot.get(
                            "reserve_ammo", weapon_state.reserve_ammo
                        )
            own_winner_ids = own_snapshot.get("winner_ids", []) if own_snapshot else []
            if (
                own_snapshot
                and own_snapshot.get("match_draw")
            ):
                show_draw()
                return
            if own_winner_ids:
                match_completed = True
                spectator_mode.stop()
                if str(network.player_id) in {str(winner_id) for winner_id in own_winner_ids}:
                    show_victory()
                else:
                    show_defeat()
                return
            if (
                selected_game_mode == GAME_MODE_FLAGDOWN
                and own_snapshot
                and own_snapshot.get("flagdown_phase") == "result"
            ):
                ScreenState = "FlagdownRoundResult"
                return
    except (
        OSError,
        EOFError,
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
    ) as e:
        print(f"네트워크 데이터/통신 오류: {type(e).__name__}")
        _recover_match_connection()
        return

    sync_now = pygame.time.get_ticks()
    if shield_hp > 0 and sync_now >= shield_until:
        shield_hp = 0
        shield_until = 0
    skill_cooldowns[REVERSE_SKILL_NAME] = sync_now + reverse_view.get("reverse_cooldown_ms", 0)
    hud_visible = is_practice_mode or not admin_panel.blocked(sync_now)
    # 온라인은 이번 프레임의 서버 스냅샷, 연습은 빈 원격 상태만 사용합니다.
    frame_server_players = {} if is_practice_mode else server_players

    # 카메라 이동
    player_center_x, player_center_y = get_player_world_center(my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height())
    camera_focus = golden_camera_focus(active_aim_locks, now, network.player_id)
    camera_target_x, camera_target_y = (
        camera_focus
        if camera_focus is not None
        else (player_center_x, player_center_y)
    )
    target_camera_x, target_camera_y = get_camera_target(camera_target_x, camera_target_y, ScreenX, ScreenY, camera_zoom)
    camera_lerp = max(lerp, 0.32) if camera_focus is not None else lerp
    CameraPosX += (target_camera_x - CameraPosX) * camera_lerp
    CameraPosY += (target_camera_y - CameraPosY) * camera_lerp
    AimCameraPosX, AimCameraPosY = CameraPosX, CameraPosY

    if screen_shake > 0:
        CameraPosX += random.randint(-screen_shake, screen_shake)
        CameraPosY += random.randint(-screen_shake, screen_shake)
        screen_shake -= 1

    CameraPosX, CameraPosY = TileGene.clamp_camera(
        CameraPosX, CameraPosY, ScreenX, ScreenY, camera_zoom
    )

    player_screen_x, player_screen_y = world_to_screen(my_player.X, my_player.Y, CameraPosX, CameraPosY, camera_zoom)
    player_center_screen_x, player_center_screen_y = get_player_screen_center(my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height(), CameraPosX, CameraPosY, camera_zoom)

    aim_player_center = get_player_screen_center(
        my_player.X,
        my_player.Y,
        IML.Player.get_width(),
        IML.Player.get_height(),
        AimCameraPosX,
        AimCameraPosY,
        camera_zoom,
    )
    # Match the aim point used by projectile launch; raw cursor coordinates
    # made the held weapon point somewhere else at non-1.0 sensitivity.
    aim_screen_pos = get_aim_mouse_position(AimCameraPosX, AimCameraPosY)
    Weapon_Angle = Tool.GetAtn2Angle_Degrees(aim_player_center, aim_screen_pos)
    angle_delta = (Weapon_Angle - vision_angle + 180) % 360 - 180
    vision_alpha = max(0.015, min(0.85, 0.14 * settings["mouse_sensitivity"]))
    vision_angle = (vision_angle + angle_delta * vision_alpha) % 360
    if weapon_state.weapon_id == "pistol" and now < weapon_fire_until and IML.GetPistolFire():
        weapon_image = IML.GetPistolFire()
    elif weapon_state.weapon_id == "pistol" and now < weapon_smoke_until and IML.GetPistolSmoke():
        weapon_image = IML.GetPistolSmoke()
    else:
        weapon_image = IML.GetWeaponImage(weapon_state.weapon_id)
    weapon_image = weapon_image or IML.GetShotGun()
    if weapon_state.weapon_id == "pistol":
        weapon_image = _flip_cached(weapon_image, True, False)
    held_weapon_size = held_weapon_display_size(
        weapon_state.weapon_id, camera_zoom
    )
    weapon_display_zoom = held_weapon_size / max(
        1, weapon_image.get_width(), weapon_image.get_height()
    )
    shotgun_image = _scale_cached(
        weapon_image,
        (
            max(1, round(weapon_image.get_width() * weapon_display_zoom)),
            max(1, round(weapon_image.get_height() * weapon_display_zoom)),
        ),
    )
    rotated_shotgun = _rotate_cached(shotgun_image, -Weapon_Angle)
    Shotgun_rect = rotated_shotgun.get_rect()
    Shotgun_rect.center = (player_center_screen_x, player_center_screen_y)
    # 무기의 시야 설정과 일시적인 스킬 오버라이드를 합칩니다.
    current_vision = weapon_state.config
    current_vision_shape = vision_shape_override or current_vision.vision_shape
    current_vision_radius = (
        VISION_SKILL_RADIUS
        if vision_shape_override == VISION_CIRCLE
        else current_vision.vision_radius
    )
    current_vision_width = current_vision.vision_width
    if current_vision_shape == VISION_RECTANGLE:
        current_vision_radius = max(current_vision_radius, 900)
        current_vision_width = max(current_vision_width, 420)
    own_team = frame_server_players.get(network.player_id, {}).get("team_id")
    friendly_base_bounds = (
        flagdown_base_bounds(
            own_team,
            TileGene.tile_size,
            TileGene.map_width,
            TileGene.map_height,
        )
        if flagdown
        else None
    )
    friendly_base_rect = (
        pygame.Rect(*friendly_base_bounds)
        if friendly_base_bounds is not None
        else None
    )
    enemy_base_bounds = (
        flagdown_base_bounds(
            1 - own_team,
            TileGene.tile_size,
            TileGene.map_width,
            TileGene.map_height,
        )
        if flagdown and own_team in (0, 1)
        else None
    )
    enemy_base_rect = (
        pygame.Rect(*enemy_base_bounds)
        if enemy_base_bounds is not None
        else None
    )
    # 같은 프레임에서 같은 대상은 한 번만 벽 가림을 계산합니다.
    skip_weapon_shadows = (
        weapon_state.weapon_id == "plasma_cannon"
        or weapon_state.weapon_id in SPECIAL_CRATE_WEAPONS
    )
    visibility_cache = {}
    inside_friendly_base = (
        friendly_base_rect is not None
        and friendly_base_rect.collidepoint(player_world_x, player_world_y)
    )

    def is_visible(point_x, point_y, fov_bonus=0):
        if skip_weapon_shadows or inside_friendly_base:
            return True
        point = (point_x, point_y, fov_bonus)
        if point not in visibility_cache:
            visibility_cache[point] = (
                TileGene.is_point_visible_from(
                    player_world_x, player_world_y, point_x, point_y,
                    current_vision_radius, vision_shape=current_vision_shape,
                    direction_angle=vision_angle,
                    fov_angle=current_vision.vision_fov + fov_bonus,
                    vision_width=current_vision_width,
                )
                or TileGene.is_point_visible_from(
                    player_world_x, player_world_y, point_x, point_y, PLAYER_BASE_VISION_RADIUS
                )
                or any(
                    TileGene.is_point_visible_from(ward_x, ward_y, point_x, point_y, WARD_VISION_RADIUS)
                    for ward_x, ward_y in wards
                )
            )
        return visibility_cache[point]

    # ------------------ [게임 월드 그리기] ------------------
    display.fill((0, 0, 200))
    TileGene.draw(display, CameraPosX, CameraPosY, camera_zoom)
    if selected_game_mode == GAME_MODE_FLAGDOWN and not is_practice_mode:
        own_player = frame_server_players.get(network.player_id, {})
        capture_progress = own_player.get("flagdown_progress", {})
        if not isinstance(capture_progress, dict):
            capture_progress = {}
        blue_progress = float(capture_progress.get(0, 0) or 0)
        red_progress = float(capture_progress.get(1, 0) or 0)
        capture_owner = (
            0 if blue_progress > red_progress
            else 1 if red_progress > blue_progress
            else None
        )
        TileGene.draw_flagdown_capture_zone(
            display,
            CameraPosX,
            CameraPosY,
            camera_zoom,
            capture_owner,
        )
    zone_enabled = (
        not is_practice_mode
        and selected_game_mode != GAME_MODE_FLAGDOWN
        and get_game_mode(selected_game_mode).zone_enabled
    )
    if zone_enabled:
        MagneticZoneState.draw(display, CameraPosX, CameraPosY, camera_zoom, zone_elapsed_ms)
    world_effects.update(effect_delta, (TileGene.map_width * TileGene.tile_size, TileGene.map_height * TileGene.tile_size))
    world_effects.draw(display, CameraPosX, CameraPosY, camera_zoom)
    remote_grab_effects[:] = [
        effect for effect in remote_grab_effects
        if now - effect["started_at"]
        <= math.hypot(
            effect["target_x"] - effect["x"],
            effect["target_y"] - effect["y"],
        ) * (1 / GRAB_PROJECTILE_SPEED + 1 / GRAB_RETRACT_SPEED) * 1000
    ]
    for effect in remote_grab_effects:
        start_x, start_y = effect["x"], effect["y"]
        end_x, end_y = effect["target_x"], effect["target_y"]
        delta_x, delta_y = end_x - start_x, end_y - start_y
        distance = math.hypot(delta_x, delta_y)
        travel_ms = distance / GRAB_PROJECTILE_SPEED * 1000
        age_ms = max(0, now - effect["started_at"])
        if age_ms <= travel_ms:
            progress = age_ms / max(1.0, travel_ms)
        else:
            progress = max(
                0.0,
                1.0 - (age_ms - travel_ms) * GRAB_RETRACT_SPEED
                / max(1.0, distance * 1000),
            )
        projectile_x = start_x + delta_x * progress
        projectile_y = start_y + delta_y * progress
        rope_start = tuple(round(value) for value in world_to_screen(
            start_x, start_y, CameraPosX, CameraPosY, camera_zoom
        ))
        rope_end = tuple(round(value) for value in world_to_screen(
            projectile_x, projectile_y, CameraPosX, CameraPosY, camera_zoom
        ))
        mana_drain_frames = getattr(IML, "ManaDrain", None)
        mana_beam_drawn = draw_mana_drain_beam(
            display, rope_start, rope_end, mana_drain_frames, now, camera_zoom
        )
        if not mana_beam_drawn:
            pygame.draw.line(
                display, (45, 37, 32), rope_start, rope_end,
                max(3, round(7 * camera_zoom)),
            )
            pygame.draw.line(
                display, (221, 177, 101), rope_start, rope_end,
                max(2, round(3 * camera_zoom)),
            )
            pygame.draw.circle(
                display, (255, 190, 85), rope_end,
                max(3, round(GRAB_COLLISION_RADIUS * camera_zoom)),
            )
    grab_hook.draw(
        display, CameraPosX, CameraPosY, camera_zoom,
        getattr(IML, "ManaDrain", None), now,
    )
    for beam in active_plasma_beams:
        start = world_to_screen(beam["x1"], beam["y1"], CameraPosX, CameraPosY, camera_zoom)
        end = world_to_screen(beam["x2"], beam["y2"], CameraPosX, CameraPosY, camera_zoom)
        screen_shake = min(SCREEN_SHAKE_MAX, screen_shake + 3)
        charging = now < beam["fires_at"]
        ion_frames = beam.get("source_frames", ())
        if ion_frames:
            charge_frame_count = min(len(ion_frames), max(1, PLASMA_CHARGE_FRAMES - 1))
            if charging:
                animation_elapsed = max(0, now - beam["started_at"])
                charge_duration = max(1, beam["fires_at"] - beam["started_at"])
                frame_index = min(
                    charge_frame_count - 1,
                    animation_elapsed * charge_frame_count // charge_duration,
                )
            else:
                animation_elapsed = max(0, now - beam["fires_at"])
                effect_frame_count = len(ion_frames) - charge_frame_count
                if effect_frame_count > 0:
                    effect_duration = max(1, beam["until"] - beam["fires_at"])
                    effect_frame_index = min(
                        effect_frame_count - 1,
                        animation_elapsed * effect_frame_count // effect_duration,
                    )
                    frame_index = charge_frame_count + effect_frame_index
                else:
                    frame_index = len(ion_frames) - 1
            frame = _plasma_beam_frame(beam, frame_index)
            if frame is None:
                continue
            source_offset = beam["rendered_width"] * (
                0.5 - min(0.95, max(0.0, ION_CANNON_SOURCE_RATIO))
            )
            cannon_center = (
                start[0] + math.cos(beam["angle"]) * source_offset,
                start[1] + math.sin(beam["angle"]) * source_offset,
            )
            frame_offset = beam.get("rendered_frame_offset", (0, 0))
            display.blit(
                frame,
                frame.get_rect(center=(
                    round(cannon_center[0] + frame_offset[0]),
                    round(cannon_center[1] + frame_offset[1]),
                )),
            )
    player_world_x, player_world_y = get_player_world_center(my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height())
    if hud_visible and vision_skill_until > now:
        vision_screen_x, vision_screen_y = world_to_screen(
            player_world_x, player_world_y, CameraPosX, CameraPosY, camera_zoom
        )
        vision_screen_radius = max(1, round(VISION_SKILL_RADIUS * camera_zoom))
        pygame.draw.circle(
            display,
            (100, 210, 255),
            (round(vision_screen_x), round(vision_screen_y)),
            vision_screen_radius,
            max(1, round(2 * camera_zoom)),
        )
    if (is_practice_mode or debug_mode) and not easter_egg_found:
        map_center_x = TileGene.map_width * TileGene.tile_size / 2
        map_center_y = TileGene.map_height * TileGene.tile_size / 2
        if math.hypot(player_world_x - map_center_x, player_world_y - map_center_y) <= EASTER_EGG_DISTANCE:
            easter_egg_found = True
            easter_egg_flash_until = now + 3500
            system_message = "이스터에그 발견: 숨겨진 샌즈의 안식처"
            particles.ring(map_center_x, map_center_y, (100, 220, 255), count=36, radius=80, lifetime=1200, size=5)

    for bullet in bullets:
        if (
            bullet.is_active
            and bullet.weapon_id == "Revolver_golden"
            and not getattr(bullet, "aim_released", True)
        ):
            target_id = getattr(bullet, "aim_target_id", None)
            if target_id == "training_dummy":
                target = (
                    training_dummy
                    if training_dummy is not None and training_dummy.Hp > 0
                    else None
                )
                target_x = target.rect.centerx if target else None
                target_y = target.rect.centery if target else None
            else:
                target = frame_server_players.get(target_id)
                if target is None or is_hidden_player(target):
                    target_x = target_y = None
                else:
                    try:
                        target_x = (
                            float(target["posX"]) + IML.Player.get_width() / 2
                        )
                        target_y = (
                            float(target["posY"]) + IML.Player.get_height() / 2
                        )
                    except (KeyError, TypeError, ValueError, OverflowError):
                        target_x = target_y = None

            if (
                target_x is None
                or target_y is None
                or not math.isfinite(target_x)
                or not math.isfinite(target_y)
            ):
                bullet.is_active = False
                continue

            bullet.aim_target_x = target_x
            bullet.aim_target_y = target_y
            for lock in active_aim_locks:
                if lock["target_id"] == target_id:
                    lock["x"] = target_x
                    lock["y"] = target_y

            if now < getattr(bullet, "aim_until", now):
                continue

            speed = math.hypot(bullet.speed_x, bullet.speed_y)
            bullet.launch(
                bullet.x,
                bullet.y,
                target_x,
                target_y,
                speed=speed,
            )
            bullet.life_time = WEAPONS[bullet.weapon_id].bullet_lifetime
            bullet.aim_released = True
            bullet.just_fired = True
            continue
        if (
            bullet.owner_id == network.player_id
            and bullet.aim_correction_remaining_ms > 0
        ):
            correction_mouse = get_aim_mouse_position(
                AimCameraPosX, AimCameraPosY
            )
            (
                bullet.aim_correction_target_x,
                bullet.aim_correction_target_y,
            ) = screen_to_world(
                correction_mouse[0],
                correction_mouse[1],
                AimCameraPosX,
                AimCameraPosY,
                camera_zoom,
            )
        bullet.update()
        if not bullet.is_active:
            if (
                bullet.weapon_id == "blackhole_generator"
                and bullet.owner_id == network.player_id
                and not getattr(bullet, "blackhole_spawned", False)
            ):
                _spawn_black_hole(
                    bullet.x,
                    bullet.y,
                    bullet.owner_id,
                    now,
                    getattr(bullet, "client_bullet_token", None),
                )
                bullet.blackhole_spawned = True
            continue

        if bullet.is_active:
            if not bullet.pierces_walls:
                destructible = TileGene.destructible_collision(bullet.collision_rect)
                if destructible:
                    tile_x, tile_y, tile_type = destructible
                    if TileGene.destroy_furniture(tile_x, tile_y):
                        pending_furniture_destroys.append((tile_x, tile_y))
                        particles.emit(bullet.x, bullet.y, (180, 135, 90), count=20, speed=90, lifetime=500, size=5)
                    _deactivate_bullet(bullet, now)
                    continue
                if TileGene.segment_wall_collision(
                    bullet.previous_x, bullet.previous_y, bullet.x, bullet.y
                ):
                    _deactivate_bullet(bullet, now)
                    continue
            treasure_position = TileGene.treasure_at(bullet.rect)
            if treasure_position:
                collect_treasure(treasure_position, from_bullet=True)
                _deactivate_bullet(bullet, now)
                continue
            for clone in linked_clones:
                clone_rect = pygame.Rect(
                    round(clone["x"] - IML.Player.get_width() / 2),
                    round(clone["y"] - IML.Player.get_height() / 2),
                    IML.Player.get_width(),
                    IML.Player.get_height(),
                )
                if clone_rect.colliderect(bullet.rect):
                    if bullet.weapon_id == "Revolver_golden":
                        _golden_revolver_impact(
                            bullet.x,
                            bullet.y,
                            GOLDEN_SEQUENCE_DURATION_MS
                            - (now - bullet.golden_sequence_started_at),
                        )
                    if (
                        is_practice_mode
                        and clone.get("linked_player_id") == "training_dummy"
                        and training_dummy is not None
                        and training_dummy.Hp > 0
                    ):
                        clone_damage = min(
                            clone["hp"], max(0, int(bullet.damage))
                        )
                        clone["hp"] -= clone_damage
                        linked_damage, clone["linked_damage_remainder"] = (
                            spirit_linked_body_damage(
                                clone_damage,
                                clone.get("linked_damage_remainder", 0),
                            )
                        )
                        if linked_damage:
                            previous_hp = training_dummy.Hp
                            training_dummy.Hp = max(
                                0, training_dummy.Hp - linked_damage
                            )
                            damage_numbers.append({
                                "x": training_dummy.rect.centerx,
                                "y": training_dummy.rect.top,
                                "damage": previous_hp - training_dummy.Hp,
                                "color": (255, 255, 255),
                                "started_at": now,
                                "lifetime": DAMAGE_TEXT_LIFETIME_MS,
                            })
                            if training_dummy.Hp <= 0:
                                training_dummy.respawn_at = (
                                    now + TRAINING_DUMMY_RESPAWN_MS
                                )
                        if clone["hp"] <= 0:
                            linked_clones.remove(clone)
                            known_linked_clone_ids.discard(clone["clone_id"])
                    else:
                        pending_hit_events.append({
                            "target_id": f"clone:{clone['clone_id']}",
                            "target_kind": "clone",
                            "clone_id": clone["clone_id"],
                            "attacker_id": bullet.owner_id,
                            "damage": bullet.damage,
                            "hit_part": "body",
                            "weapon_id": bullet.weapon_id,
                            "client_bullet_token": getattr(
                                bullet, "client_bullet_token", None
                            ),
                            "impact_x": bullet.x,
                            "impact_y": bullet.y,
                        })
                    _deactivate_bullet(bullet, now)
                    break
            if not bullet.is_active:
                continue
            player_hit = _first_player_hit(bullet, frame_server_players)
            if player_hit:
                p_id, hit_part = player_hit
                pending_hit_events.append({
                    "target_id": p_id,
                    "attacker_id": bullet.owner_id,
                    "damage": 0 if bullet.weapon_id == "spirit_trial" else bullet.damage,
                    "hit_part": hit_part,
                    "stun_ms": bullet.stun_ms,
                    "weapon_id": bullet.weapon_id,
                    "client_bullet_token": getattr(
                        bullet, "client_bullet_token", None
                    ),
                    "impact_x": bullet.x,
                    "impact_y": bullet.y,
                })
                _deactivate_bullet(bullet, now)
                if bullet.weapon_id == "Revolver_golden":
                    _golden_revolver_impact(
                        bullet.x,
                        bullet.y,
                        GOLDEN_SEQUENCE_DURATION_MS
                        - (now - bullet.golden_sequence_started_at),
                    )
                else:
                    impact_color = (
                        (100, 225, 255)
                        if bullet.stun_ms or bullet.weapon_id == "spirit_trial"
                        else (255, 70, 70)
                    )
                    particles.emit(
                        bullet.x, bullet.y, impact_color,
                        count=24 if bullet.weapon_id == "spirit_trial" else 12,
                        speed=95 if bullet.weapon_id == "spirit_trial" else 65,
                        lifetime=500 if bullet.weapon_id == "spirit_trial" else 350,
                        size=5 if bullet.weapon_id == "spirit_trial" else 4,
                    )
                if bullet.weapon_id == "spirit_trial":
                    particles.ring(
                        bullet.x, bullet.y, (150, 240, 255),
                        count=24, radius=44, lifetime=550, size=4,
                    )
                elif bullet.stun_ms:
                    particles.ring(
                        bullet.x, bullet.y, (160, 240, 255),
                        count=20, radius=38, lifetime=650, size=4,
                    )
            if bullet.is_active and (is_practice_mode or debug_mode) and training_dummy is not None:
                previous_hp = training_dummy.Hp
                if bullet.weapon_id == "spirit_trial":
                    if (
                        training_dummy.head_hitbox.colliderect(bullet.rect)
                        or _bullet_path_intersects_rect(bullet, training_dummy.head_hitbox)
                    ):
                        hit_part = "head"
                    elif (
                        training_dummy.body_hitbox.colliderect(bullet.rect)
                        or _bullet_path_intersects_rect(bullet, training_dummy.body_hitbox)
                    ):
                        hit_part = "body"
                    else:
                        hit_part = None
                elif bullet.weapon_id == "Revolver_golden":
                    bullet_rect = bullet.rect
                    if (
                        training_dummy.head_hitbox.colliderect(bullet_rect)
                        or golden_bullet_path_intersects_rect(
                            bullet.previous_x,
                            bullet.previous_y,
                            bullet.x,
                            bullet.y,
                            bullet_rect.width,
                            bullet_rect.height,
                            training_dummy.head_hitbox,
                        )
                    ):
                        hit_part = "head"
                    elif (
                        training_dummy.body_hitbox.colliderect(bullet_rect)
                        or golden_bullet_path_intersects_rect(
                            bullet.previous_x,
                            bullet.previous_y,
                            bullet.x,
                            bullet.y,
                            bullet_rect.width,
                            bullet_rect.height,
                            training_dummy.body_hitbox,
                        )
                    ):
                        hit_part = "body"
                    else:
                        hit_part = None
                    if hit_part:
                        training_dummy.Hp = max(
                            0, training_dummy.Hp - bullet.damage
                        )
                else:
                    if (
                        training_dummy.head_hitbox.colliderect(bullet.rect)
                        or _bullet_path_intersects_rect(bullet, training_dummy.head_hitbox)
                    ):
                        hit_part = training_dummy.check_bullet_hit(
                            bullet.rect, bullet.damage, hit_part="head"
                        )
                    elif (
                        training_dummy.body_hitbox.colliderect(bullet.rect)
                        or _bullet_path_intersects_rect(bullet, training_dummy.body_hitbox)
                    ):
                        hit_part = training_dummy.check_bullet_hit(
                            bullet.rect, bullet.damage, hit_part="body"
                        )
                    else:
                        hit_part = None
                if hit_part:
                    _trigger_hit_feedback(
                        training_dummy.rect.centerx,
                        training_dummy.rect.centery,
                        now,
                        bullet.weapon_id,
                    )
                    if bullet.stun_ms:
                        training_dummy.stunned_until = now + bullet.stun_ms
                    if bullet.weapon_id == "Revolver_golden":
                        _golden_revolver_impact(
                            bullet.x,
                            bullet.y,
                            GOLDEN_SEQUENCE_DURATION_MS
                            - (now - bullet.golden_sequence_started_at),
                        )
                    if bullet.weapon_id == "spirit_trial":
                        spirit_damage = max(
                            1,
                            math.ceil(
                                training_dummy.Hp
                                * SPIRIT_TRIAL_DAMAGE_RATIO
                            ),
                        )
                        training_dummy.Hp = max(
                            0, training_dummy.Hp - spirit_damage
                        )
                        damage_numbers.append({
                            "x": training_dummy.rect.centerx,
                            "y": training_dummy.rect.top,
                            "damage": previous_hp - training_dummy.Hp,
                            "color": (105, 220, 255),
                            "started_at": now,
                            "lifetime": DAMAGE_TEXT_LIFETIME_MS,
                        })
                        practice_clones = [
                            clone for clone in linked_clones
                            if clone.get("linked_player_id") == "training_dummy"
                        ]
                        if len(practice_clones) >= 3:
                            oldest_clone = practice_clones[0]
                            linked_clones.remove(oldest_clone)
                            known_linked_clone_ids.discard(
                                oldest_clone["clone_id"]
                            )
                        clone_id = -int(
                            getattr(bullet, "client_bullet_token", 1)
                        )
                        linked_clones.append({
                            "clone_id": clone_id,
                            "owner_id": network.player_id,
                            "linked_player_id": "training_dummy",
                            "x": bullet.x,
                            "y": bullet.y,
                            "hp": SPIRIT_TRIAL_CLONE_HP,
                            "max_hp": SPIRIT_TRIAL_CLONE_HP,
                            "linked_damage_remainder": 0,
                            "age_ms": 0,
                            "created_at_ms": now,
                        })
                        known_linked_clone_ids.add(clone_id)
                        particles.ring(
                            bullet.x, bullet.y, (150, 240, 255),
                            count=24, radius=44, lifetime=550, size=4,
                        )
                        system_message = (
                            "영혼탄환 명중! 더미에게 연결된 분신을 소환했습니다."
                        )
                    else:
                        dealt_damage = previous_hp - training_dummy.Hp
                        damage_numbers.append({
                            "x": training_dummy.rect.centerx,
                            "y": training_dummy.rect.top,
                            "damage": dealt_damage,
                            "color": (255, 235, 100) if hit_part == "head" else (255, 255, 255),
                            "started_at": now,
                            "lifetime": DAMAGE_TEXT_LIFETIME_MS,
                        })
                    particles.emit(
                        bullet.x,
                        bullet.y,
                        (105, 220, 255) if bullet.weapon_id == "spirit_trial" else (255, 210, 70),
                        count=20 if bullet.weapon_id == "spirit_trial" else 12,
                        speed=90 if bullet.weapon_id == "spirit_trial" else 65,
                        lifetime=500 if bullet.weapon_id == "spirit_trial" else 350,
                        size=5 if bullet.weapon_id == "spirit_trial" else 4,
                    )
                    _deactivate_bullet(bullet, now)
                    if training_dummy.Hp <= 0:
                        training_dummy.respawn_at = now + TRAINING_DUMMY_RESPAWN_MS
                    break
    bullets = [b for b in bullets if b.is_active]
    if (
        (is_practice_mode or debug_mode)
        and training_dummy is not None
        and training_dummy.Hp <= 0
        and now >= training_dummy.respawn_at
        and "training_dummy" not in bat_launch_animations
    ):
        respawn_training_dummy()

    heard_remote_shooters = set()
    # 모든 참가자의 발사 이벤트가 한 목록에 들어 있으므로 한 번만 순회합니다.
    incoming_bullets = frame_server_players.get(network.player_id, {}).get("bullets", ())
    if local_player_dead:
        processed_bullet_events.update(
            event["event_id"] for event in incoming_bullets if event.get("event_id") is not None
        )
    else:
        for bullet_info in incoming_bullets:
            event_id = bullet_info.get("event_id")
            if event_id in processed_bullet_events:
                continue
            processed_bullet_events.add(event_id)
            owner_id = bullet_info.get("owner_id")
            if owner_id == network.player_id:
                continue
            owner_info = frame_server_players.get(owner_id)
            if owner_info and (
                is_hidden_player(owner_info)
                or owner_info.get("stealth", False)
                or owner_info.get("in_bush", False)
            ):
                continue
            weapon_id = bullet_info.get("weapon_id", DEFAULT_WEAPON_ID)
            sound_sequence = WEAPON_FIRE_SOUND_SEQUENCES.get(weapon_id)
            owner_key = str(bullet_info.get("owner_id"))
            if sound_sequence and owner_key not in heard_remote_shooters:
                distance = math.hypot(
                    bullet_info["x"] - local_sound_center[0],
                    bullet_info["y"] - local_sound_center[1],
                )
                play_spatial_weapon_sound(
                    weapon_sounds, sound_sequence[0], distance
                )
                heard_remote_shooters.add(owner_key)
            config = WEAPONS.get(weapon_id, WEAPONS[DEFAULT_WEAPON_ID])
            enemy_bullet = Bullet(
                config.bullet_size,
                damage=bullet_info.get("damage", config.damage),
                owner_id=bullet_info.get("owner_id"),
                weapon_id=weapon_id,
                stun_ms=bullet_info.get("stun_ms", 0),
            )
            enemy_bullet.client_bullet_token = bullet_info.get(
                "client_bullet_token"
            )
            angle = math.radians(bullet_info.get("angle", 0.0))
            enemy_bullet.launch(
                bullet_info["x"], bullet_info["y"],
                bullet_info["x"] + math.cos(angle) * BULLET_TARGET_DISTANCE,
                bullet_info["y"] + math.sin(angle) * BULLET_TARGET_DISTANCE,
                speed=bullet_info.get("speed", config.bullet_speed),
                hold_ms=bullet_info.get("hold_ms", 45),
            )
            enemy_bullet.life_time = config.bullet_lifetime
            bullet_age_ms = max(0, int(bullet_info.get("age_ms", 0)))
            bullet_age_seconds = remote_bullet_age_seconds(
                bullet_age_ms, enemy_bullet.life_time
            )
            if bullet_age_seconds is None:
                continue
            enemy_bullet.spawn_time -= bullet_age_seconds
            enemy_bullet.flight_start_time = (
                enemy_bullet.spawn_time + enemy_bullet.launch_hold_ms / 1000
            )
            aim_correction = bullet_info.get("aim_correction")
            if isinstance(aim_correction, dict):
                try:
                    correction_target_x = float(aim_correction["target_x"])
                    correction_target_y = float(aim_correction["target_y"])
                    correction_duration_ms = max(
                        0, min(500, int(aim_correction["duration_ms"]))
                    )
                except (KeyError, TypeError, ValueError, OverflowError):
                    pass
                else:
                    enemy_bullet.start_aim_correction(
                        correction_target_x,
                        correction_target_y,
                        correction_duration_ms,
                        elapsed_ms=max(
                            0,
                            bullet_age_ms - enemy_bullet.launch_hold_ms,
                        ),
                    )
            enemy_bullet.last_update_time = min(
                time.monotonic(),
                max(
                    enemy_bullet.flight_start_time,
                    time.monotonic() - bullet_age_seconds
                    + enemy_bullet.launch_hold_ms / 1000,
                ),
            )
            enemy_bullet.source_bullet_event_id = event_id
            golden_aim = bullet_info.get("golden_aim")
            if weapon_id == "Revolver_golden" and isinstance(golden_aim, dict):
                golden_sunset_started_at = golden_revolver_sunset_start_for_event(
                    now, bullet_age_ms
                )
                try:
                    aim_target_x = float(golden_aim["target_x"])
                    aim_target_y = float(golden_aim["target_y"])
                    aim_duration = max(1, min(1000, int(golden_aim["duration_ms"])))
                    aim_delay = max(0, min(1000, int(golden_aim["start_delay_ms"])))
                except (KeyError, TypeError, ValueError, OverflowError):
                    pass
                else:
                    if (
                        math.isfinite(aim_target_x)
                        and math.isfinite(aim_target_y)
                        and 0 <= aim_target_x < TileGene.map_width * TileGene.tile_size
                        and 0 <= aim_target_y < TileGene.map_height * TileGene.tile_size
                    ):
                        aim_started_at = now + aim_delay
                        enemy_bullet.aim_released = False
                        enemy_bullet.aim_until = aim_started_at + aim_duration
                        aim_target_id = golden_aim.get("target_id")
                        enemy_bullet.aim_target_id = (
                            aim_target_id
                            if isinstance(aim_target_id, (str, int))
                            and not isinstance(aim_target_id, bool)
                            else None
                        )
                        enemy_bullet.aim_target_x = aim_target_x
                        enemy_bullet.aim_target_y = aim_target_y
                        active_aim_locks.append({
                            "owner_id": bullet_info.get("owner_id"),
                            "start_x": enemy_bullet.x,
                            "start_y": enemy_bullet.y,
                            "x": aim_target_x,
                            "y": aim_target_y,
                            "target_id": enemy_bullet.aim_target_id,
                            "started_at": aim_started_at,
                            "duration_ms": aim_duration,
                            "until": enemy_bullet.aim_until + GOLDEN_BULLET_FIRE_INTERVAL_MS,
                        })
            remote_bullets.append(enemy_bullet)

    for bullet in remote_bullets:
        if (
            bullet.weapon_id == "Revolver_golden"
            and not bullet.aim_released
            and now >= bullet.aim_until
        ):
            target = frame_server_players.get(bullet.aim_target_id)
            if target is not None and not is_hidden_player(target):
                try:
                    bullet.aim_target_x = float(target["posX"]) + IML.Player.get_width() / 2
                    bullet.aim_target_y = float(target["posY"]) + IML.Player.get_height() / 2
                except (KeyError, TypeError, ValueError, OverflowError):
                    pass
            target_x = bullet.aim_target_x
            target_y = bullet.aim_target_y
            if target_x is not None and target_y is not None:
                bullet.launch(
                    bullet.x,
                    bullet.y,
                    target_x,
                    target_y,
                    speed=WEAPONS["Revolver_golden"].bullet_speed,
                )
                bullet.aim_released = True
        bullet.update()
        if not bullet.is_active:
            continue
        if bullet.is_active:
            destructible = TileGene.destructible_collision(bullet.collision_rect)
            if destructible:
                tile_x, tile_y, tile_type = destructible
                if TileGene.destroy_furniture(tile_x, tile_y):
                    pending_furniture_destroys.append((tile_x, tile_y))
                    particles.emit(bullet.x, bullet.y, (180, 135, 90), count=20, speed=90, lifetime=500, size=5)
                    _deactivate_bullet(bullet, now)
        if (
            bullet.is_active
            and not bullet.pierces_walls
            and TileGene.segment_wall_collision(
                bullet.previous_x, bullet.previous_y, bullet.x, bullet.y
            )
        ):
            _deactivate_bullet(bullet, now)
        if bullet.is_active:
            for clone in linked_clones:
                clone_rect = pygame.Rect(
                    round(clone["x"] - IML.Player.get_width() / 2),
                    round(clone["y"] - IML.Player.get_height() / 2),
                    IML.Player.get_width(),
                    IML.Player.get_height(),
                )
                if clone_rect.colliderect(bullet.rect):
                    pending_hit_events.append({
                        "target_id": f"clone:{clone['clone_id']}",
                        "target_kind": "clone",
                        "clone_id": clone["clone_id"],
                        "attacker_id": bullet.owner_id,
                        "damage": bullet.damage,
                        "hit_part": "body",
                        "weapon_id": bullet.weapon_id,
                        "source_bullet_event_id": getattr(
                            bullet, "source_bullet_event_id", None
                        ),
                        "client_bullet_token": getattr(
                            bullet, "client_bullet_token", None
                        ),
                        "impact_x": bullet.x,
                        "impact_y": bullet.y,
                    })
                    _deactivate_bullet(bullet, now)
                    break
        if bullet.is_active:
            player_hit = _first_player_hit(bullet, frame_server_players, my_player)
            if player_hit:
                p_id, hit_part = player_hit
                if p_id != network.player_id:
                    _deactivate_bullet(bullet, now)
                    continue
                pending_hit_events.append({
                    "target_id": network.player_id,
                    "attacker_id": bullet.owner_id,
                    "damage": bullet.damage,
                    "hit_part": hit_part,
                    "stun_ms": bullet.stun_ms,
                    "weapon_id": bullet.weapon_id,
                    "source_bullet_event_id": getattr(
                        bullet, "source_bullet_event_id", None
                    ),
                    "client_bullet_token": getattr(
                        bullet, "client_bullet_token", None
                    ),
                    "impact_x": bullet.x,
                    "impact_y": bullet.y,
                })
                _deactivate_bullet(bullet, now)
    remote_bullets = [b for b in remote_bullets if b.is_active]

    remaining_mines = []
    own_team = frame_server_players.get(network.player_id, {}).get("team_id")
    mine_trigger_distance = MINE_TRIGGER_RADIUS + IML.Player.get_width() / 2
    mine_trigger_distance_squared = mine_trigger_distance ** 2
    for mine in active_mines:
        if not (is_practice_mode or debug_mode):
            remaining_mines.append(mine)
            continue
        if now < mine["armed_at"]:
            remaining_mines.append(mine)
            continue
        if "detonates_at" in mine:
            if not mine_is_due_to_detonate(mine, now):
                remaining_mines.append(mine)
                continue
            for target_id, target in frame_server_players.items():
                if (
                    str(target_id) == str(network.player_id)
                    or target.get("hp", 0) <= 0
                    or (
                        flagdown
                        and own_team in (0, 1)
                        and target.get("team_id") == own_team
                    )
                ):
                    continue
                target_x = target["posX"] + IML.Player.get_width() / 2
                target_y = target["posY"] + IML.Player.get_height() / 2
                if mine_blast_contains(mine, target_x, target_y):
                    pending_hit_events.append({
                        "target_id": target_id,
                        "attacker_id": network.player_id,
                        "damage": MINE_DAMAGE,
                        "hit_part": "body",
                        "weapon_id": weapon_state.weapon_id,
                        "skill_source": "지뢰",
                    })
            if (
                (is_practice_mode or debug_mode)
                and training_dummy is not None
                and training_dummy.Hp > 0
                and mine_blast_contains(
                    mine,
                    training_dummy.rect.centerx,
                    training_dummy.rect.centery,
                )
            ):
                previous_hp = training_dummy.Hp
                training_dummy.Hp = max(0, training_dummy.Hp - MINE_DAMAGE)
                damage_numbers.append({
                    "x": training_dummy.rect.centerx,
                    "y": training_dummy.rect.top,
                    "damage": previous_hp - training_dummy.Hp,
                    "color": (255, 195, 95),
                    "started_at": now,
                    "lifetime": DAMAGE_TEXT_LIFETIME_MS,
                })
                if training_dummy.Hp <= 0:
                    training_dummy.respawn_at = now + TRAINING_DUMMY_RESPAWN_MS
            active_explosions.append({
                "x": mine["x"],
                "y": mine["y"],
                "radius": MINE_BLAST_RADIUS,
                "started_at": now,
                "until": now + EXPLOSION_DURATION_MS,
                "animation": FrameAnimation(
                    IML.GetExplosionFrames(),
                    max(
                        1,
                        EXPLOSION_DURATION_MS
                        // max(1, len(IML.GetExplosionFrames())),
                    ),
                    loop=False,
                ),
            })
            particles.emit(
                mine["x"], mine["y"], (255, 115, 40),
                count=90, speed=210, lifetime=900, size=9, gravity=60,
            )
            particles.ring(
                mine["x"], mine["y"], (255, 225, 125),
                count=48, radius=MINE_BLAST_RADIUS,
                lifetime=700, size=6,
            )
            particles.emit(
                mine["x"], mine["y"], (245, 245, 220),
                count=30, speed=110, lifetime=520, size=5,
            )
            screen_shake = min(SCREEN_SHAKE_MAX, screen_shake + 7)
            continue
        triggered = False
        for target_id, target in frame_server_players.items():
            if (
                str(target_id) == str(network.player_id)
                or is_hidden_player(target)
                or (
                    flagdown
                    and own_team in (0, 1)
                    and target.get("team_id") == own_team
                )
            ):
                continue
            target_x = target["posX"] + IML.Player.get_width() / 2
            target_y = target["posY"] + IML.Player.get_height() / 2
            if (
                (target_x - mine["x"]) ** 2 + (target_y - mine["y"]) ** 2
                > mine_trigger_distance_squared
            ):
                continue
            triggered = trigger_mine(mine, now)
            break
        if (
            not triggered
            and (is_practice_mode or debug_mode)
            and training_dummy is not None
            and training_dummy.Hp > 0
        ):
            target_x = training_dummy.rect.centerx
            target_y = training_dummy.rect.centery
            if (
                (target_x - mine["x"]) ** 2 + (target_y - mine["y"]) ** 2
                <= mine_trigger_distance_squared
            ):
                triggered = trigger_mine(mine, now)
        if triggered:
            particles.emit(
                mine["x"], mine["y"], (255, 75, 45),
                count=14, speed=65, lifetime=260, size=5,
            )
            particles.ring(
                mine["x"], mine["y"], (255, 110, 50),
                count=16, radius=26, lifetime=360, size=4,
            )
        remaining_mines.append(mine)
    active_mines[:] = remaining_mines

    if my_player.Hp <= 0 and not respawning_mode and not (
        is_practice_mode and practice_respawn_at
    ):
        if not spectator_mode.active or match_result != "defeat":
            show_defeat()
            return

    visible_player_ids = set()
    mine_owner_ids = {
        str(mine["owner_id"])
        for mine in active_mines
        if mine.get("owner_id") is not None
    }
    local_is_mine_placer = str(network.player_id) in mine_owner_ids
    # 다른 플레이어 그리기
    remote_players = {} if is_practice_mode else frame_server_players
    active_remote_ids = {str(player_id) for player_id in remote_players}
    for cached_id in tuple(remote_player_render_positions):
        if cached_id not in active_remote_ids:
            remote_player_render_positions.pop(cached_id, None)
    hawk_vision_active = vision_skill_until > now
    local_hawk_eye_targeted = bool(
        own_snapshot and own_snapshot.get("hawk_eye_targeted", False)
    )
    hawk_eye_markers = []
    for p_id, p_info in remote_players.items():
        other_render_x, other_render_y = smooth_player_position(
            remote_player_render_positions,
            p_id,
            p_info["posX"],
            p_info["posY"],
        )
        if str(p_id) == str(network.player_id) or is_hidden_player(p_info):
            continue

        other_world_x, other_world_y = get_player_world_center(
            other_render_x,
            other_render_y,
            IML.Player.get_width(),
            IML.Player.get_height(),
        )
        target_in_bush = p_info.get("in_bush", False)
        close_to_bush = math.hypot(
            other_world_x - player_world_x,
            other_world_y - player_world_y,
        ) <= MAP_BUSH_VISIBLE_DISTANCE
        # 스킬 은신은 관찰자의 위치와 무관하게 유지합니다.
        if p_info.get("stealth", False):
            continue
        same_team = (
            flagdown
            and own_team in (0, 1)
            and p_info.get("team_id") == own_team
        )
        # 부쉬 은폐는 관찰자도 부쉬 안에 있을 때만 해제됩니다.
        if (
            target_in_bush
            and not in_bush
            and not same_team
            and not hawk_vision_active
        ):
            continue

        bush_fov_bonus = (
            BUSH_VISION_FOV_BONUS
            if target_in_bush and close_to_bush
            else 0
        )
        if not is_visible(other_world_x, other_world_y, bush_fov_bonus):
            continue
        visible_player_ids.add(p_id)

        other_screen_x, other_screen_y = world_to_screen(other_render_x, other_render_y, CameraPosX, CameraPosY, camera_zoom)
        stun_offset_x, stun_offset_y = (
            _stun_shake_offset(now, sum(map(ord, str(p_id))) % 100)
            if p_info.get("stun_ms_remaining", 0) > 0
            else (0, 0)
        )
        team_color = (
            FLAGDOWN_TEAM_COLORS.get(p_info.get("team_id"))
            if flagdown else None
        )
        is_mine_placer = str(p_id) in mine_owner_ids
        remote_walk_frames = IML.GetPlayerWalkFrames()
        if p_info.get("is_moving") and remote_walk_frames:
            walk_elapsed_ms = max(0, int(p_info.get("walk_animation_elapsed_ms", 0)))
            walk_frame = remote_walk_frames[(walk_elapsed_ms // 120) % len(remote_walk_frames)]
            other_image = (
                _flip_cached(walk_frame, True, False)
                if p_info.get("facing_left")
                else walk_frame
            )
        else:
            other_image = IML.Player
        other_image = tint_player_image(other_image, team_color)
        if camera_zoom != 1.0:
            other_image = _scale_cached(
                other_image,
                (
                    max(1, round(other_image.get_width() * camera_zoom)),
                    max(1, round(other_image.get_height() * camera_zoom)),
                ),
                smooth=False,
            )
        if is_mine_placer:
            other_image = other_image.copy()
            other_image.set_alpha(145)
        other_player_bounds = other_image.get_rect(
            topleft=(
                other_screen_x + stun_offset_x,
                other_screen_y + stun_offset_y,
            )
        )
        display.blit(other_image, other_player_bounds)

        other_center_x, other_center_y = get_player_screen_center(other_render_x, other_render_y, IML.Player.get_width(), IML.Player.get_height(), CameraPosX, CameraPosY, camera_zoom)
        other_center_x += stun_offset_x
        other_center_y += stun_offset_y
        equipped_weapon_id = p_info.get("weapon_id", DEFAULT_WEAPON_ID)
        remote_attack_deadline = remote_melee_attack_deadlines.get(str(p_id))
        remote_attack_remaining = max(
            0,
            remote_attack_deadline - now
            if remote_attack_deadline is not None
            else int(p_info.get("melee_attack_ms_remaining", 0)),
        )
        server_weapon_id = (
            p_info.get("melee_attack_weapon_id")
            if remote_attack_remaining > 0
            else equipped_weapon_id
        )
        if server_weapon_id not in WEAPONS:
            server_weapon_id = equipped_weapon_id
        if server_weapon_id in MELEE_WEAPON_IDS:
            is_scythe = server_weapon_id == "scythe"
            melee_frames = IML.GetScytheFrames() if is_scythe else (
                IML.GetBatFrames()
                if server_weapon_id == "bat"
                else IML.GetBladeFrames()
            )
            remote_sweep_progress = 1 - remote_attack_remaining / max(1, MELEE_ATTACK_DURATION_MS)
            other_weapon_image = (
                melee_frames[min(len(melee_frames) - 1, int(remote_sweep_progress * len(melee_frames)))]
                if remote_attack_remaining > 0 and melee_frames
                else melee_frames[0]
                if melee_frames
                else IML.GetWeaponImage(server_weapon_id)
            )
            if other_weapon_image is not None:
                _draw_melee_weapon(
                    display,
                    other_weapon_image,
                    (other_center_x, other_center_y),
                    p_info["angle"] + (
                        -SCYTHE_SWEEP_DEGREES / 2
                        + SCYTHE_SWEEP_DEGREES * remote_sweep_progress
                        if is_scythe and remote_attack_remaining > 0
                        else 0
                    ),
                    camera_zoom,
                    weapon_id=server_weapon_id,
                )
        else:
            other_weapon_image = IML.GetWeaponImage(server_weapon_id)
            if other_weapon_image is not None:
                if server_weapon_id == "pistol":
                    other_weapon_image = _flip_cached(other_weapon_image, True, False)
                held_weapon_size = held_weapon_display_size(
                    server_weapon_id, camera_zoom
                )
                weapon_display_zoom = held_weapon_size / max(
                    1, other_weapon_image.get_width(), other_weapon_image.get_height()
                )
                other_gun = _scale_cached(
                    other_weapon_image,
                    (
                        max(1, round(other_weapon_image.get_width() * weapon_display_zoom)),
                        max(1, round(other_weapon_image.get_height() * weapon_display_zoom)),
                    ),
                )
                other_rotated_gun = _rotate_cached(other_gun, -p_info["angle"])
                other_gun_rect = other_rotated_gun.get_rect()
                other_gun_rect.center = (other_center_x, other_center_y)
                display.blit(other_rotated_gun, other_gun_rect)
        if hud_visible and display.get_rect().contains(other_player_bounds):
            other_name = _hud_text(
                GuiFont, str(p_info.get("name", f"P{p_id}")),
                team_color or (255, 230, 160),
            )
            other_name_rect = other_name.get_rect(
                midbottom=(other_player_bounds.centerx, other_player_bounds.top)
            )
            if hawk_vision_active:
                eye_center = (other_player_bounds.centerx, other_player_bounds.top - 8)
                eye_rect = pygame.Rect(0, 0, 24, 16)
                eye_rect.center = eye_center
                other_name_rect.midbottom = (other_player_bounds.centerx, eye_rect.top - 2)
                hawk_eye_markers.append(eye_center)
            display.blit(other_name, other_name_rect)

    for clone in linked_clones:
        if not is_visible(clone["x"], clone["y"]):
            continue
        linked_player = frame_server_players.get(clone["linked_player_id"])
        if (
            str(clone["linked_player_id"]) != str(network.player_id)
            and clone["linked_player_id"] not in visible_player_ids
        ):
            linked_player = None
        draw_linked_clone(
            display,
            clone,
            IML.Player,
            CameraPosX,
            CameraPosY,
            camera_zoom,
            now,
            linked_player,
            show_hud=hud_visible,
        )

    if debug_mode or practice_mode_active:
        practice_view.draw_training_dummy(
            training_dummy, CameraPosX, CameraPosY, camera_zoom, now
        )

    own_team = server_players.get(network.player_id, {}).get("team_id")
    local_team_color = (
        FLAGDOWN_TEAM_COLORS.get(own_team) if flagdown else None
    )
    # 내 캐릭터 및 무기 그리기
    local_stun_offset_x, local_stun_offset_y = (
        _stun_shake_offset(now)
        if now < local_stun_until
        else (0, 0)
    )
    if hud_visible and settings["show_sound_zones"]:
        draw_sound_range_mesh(
            display,
            (
                player_center_screen_x + local_stun_offset_x,
                player_center_screen_y + local_stun_offset_y,
            ),
            camera_zoom,
        )
    for marked_id, marked_player in frame_server_players.items() if hud_visible else ():
        if marked_player.get("scythe_mark_ms_remaining", 0) <= 0:
            continue
        if str(marked_id) != str(network.player_id) and marked_id not in visible_player_ids:
            continue
        marked_center = get_player_screen_center(
            marked_player["posX"], marked_player["posY"],
            IML.Player.get_width(), IML.Player.get_height(),
            CameraPosX, CameraPosY, camera_zoom,
        )
        mark_radius = max(8, round(16 * camera_zoom))
        mark_y = round(marked_center[1] - 38 * camera_zoom)
        mark_center = (round(marked_center[0]), mark_y)
        mark_width = max(2, round(3 * camera_zoom))
        pygame.draw.circle(
            display, (255, 90, 40), mark_center, mark_radius, mark_width
        )
        pygame.draw.line(
            display,
            (255, 225, 95),
            (mark_center[0] - mark_radius // 2, mark_y),
            (mark_center[0] + mark_radius // 2, mark_y),
            mark_width,
        )

    if my_player.Hp > 0 and (now < stealth_until or in_bush):
        stealth_image = tint_player_image(
            my_player.get_display_image(), local_team_color
        ).copy()
        stealth_image.set_alpha(75 if now < stealth_until else 145)
        display.blit(
            stealth_image,
            ((my_player.rect.x - CameraPosX) * camera_zoom + local_stun_offset_x,
             (my_player.rect.y - CameraPosY) * camera_zoom + local_stun_offset_y),
        )
    elif my_player.Hp > 0:
        my_player.draw(
            display,
            CameraPosX,
            CameraPosY,
            camera_zoom,
            local_stun_offset_x,
            local_stun_offset_y,
            alpha=145 if local_is_mine_placer else 255,
            color_tint=local_team_color,
        )
        active_melee_weapon_id = (
            melee_attack_weapon_id
            if now < knife_attack_until and melee_attack_weapon_id
            else weapon_state.weapon_id
            if weapon_state.weapon_id in MELEE_WEAPON_IDS
            else None
        )
        if active_melee_weapon_id in MELEE_WEAPON_IDS:
            is_bat = active_melee_weapon_id == "bat"
            is_scythe = active_melee_weapon_id == "scythe"
            melee_frames = (
                IML.GetScytheFrames() if is_scythe
                else IML.GetBatFrames() if is_bat
                else IML.GetBladeFrames()
            )
            melee_animation = bat_animation if is_bat else blade_animation
            attack_progress = min(
                1.0,
                max(
                    0.0,
                    (MELEE_ATTACK_DURATION_MS - max(0, knife_attack_until - now))
                    / max(1, MELEE_ATTACK_DURATION_MS),
                ),
            )
            melee_image = (
                melee_frames[min(len(melee_frames) - 1, int(attack_progress * len(melee_frames)))]
                if is_scythe and knife_attack_until > now and melee_frames
                else
                melee_animation.frame_at(now)
                if knife_attack_until > now and melee_frames
                else (
                    melee_frames[0]
                    if melee_frames
                    else IML.GetWeaponImage(active_melee_weapon_id)
                )
            )
            if melee_image is not None:
                _draw_melee_weapon(
                    display,
                    melee_image,
                    (
                        player_center_screen_x + local_stun_offset_x,
                        player_center_screen_y + local_stun_offset_y,
                    ),
                    Weapon_Angle + (
                        -SCYTHE_SWEEP_DEGREES / 2
                        + SCYTHE_SWEEP_DEGREES * attack_progress
                        if is_scythe and knife_attack_until > now else 0
                    ),
                    camera_zoom,
                    weapon_id=active_melee_weapon_id,
                )
        else:
            display.blit(
                rotated_shotgun,
                Shotgun_rect.move(local_stun_offset_x, local_stun_offset_y),
            )

    base_overlay = base_vision_overlay
    show_highlights = not skip_weapon_shadows or friendly_base_rect is not None or enemy_base_rect is not None
    if show_highlights:
        base_overlay.fill((0, 0, 0, 0))
    base_vision_polygon = (
        []
        if skip_weapon_shadows
        else _cached_visibility_polygon(
            ("base", PLAYER_BASE_VISION_RADIUS),
            player_world_x,
            player_world_y,
            PLAYER_BASE_VISION_RADIUS,
            vision_shape=VISION_CIRCLE,
        )
    )
    # 화면 전체를 어둡게 한 뒤, 아래에서 무기 시야 폴리곤만 투명하게 뚫습니다.
    dark_overlay = vision_overlay
    # 완전한 검정이 아니라 뒤의 맵이 살짝 보이는 반투명 검정입니다.
    if not skip_weapon_shadows:
        dark_overlay.fill((0, 0, 0, VISION_OVERLAY_ALPHA))

    # 맵 바깥은 월드 타일이 없으므로 항상 검게 처리합니다.
    map_screen_left = -CameraPosX * camera_zoom
    map_screen_top = -CameraPosY * camera_zoom
    map_screen_right = (TileGene.map_width * TileGene.tile_size - CameraPosX) * camera_zoom
    map_screen_bottom = (TileGene.map_height * TileGene.tile_size - CameraPosY) * camera_zoom
    if not skip_weapon_shadows:
        draw_map_boundary_shadows(
            dark_overlay,
            map_screen_left,
            map_screen_top,
            map_screen_right,
            map_screen_bottom,
            ScreenX,
            ScreenY,
        )

    # 기본 시야는 무기 시야 밖에서도 밝은 원형 영역으로 유지합니다.
    highlight_color = (135, 205, 255, 36)
    if base_vision_polygon:
        draw_visibility_layers(
            dark_overlay,
            base_overlay,
            base_vision_polygon,
            CameraPosX,
            CameraPosY,
            camera_zoom,
            highlight_color,
        )

    # 픽셀 위치와 정확한 조준 방향을 사용해 그림자가 움직임을 따라가게 합니다.
    polygon_vision_angle = (
        None
        if current_vision_shape == VISION_CIRCLE
        else round(vision_angle)
    )
    polygon_cache_key = (
        "weapon",
        polygon_vision_angle,
        current_vision_shape,
        current_vision_radius,
        current_vision.vision_fov,
        current_vision_width,
    )
    visibility_polygon = (
        []
        if skip_weapon_shadows
        else _cached_visibility_polygon(
            polygon_cache_key,
            player_world_x,
            player_world_y,
            current_vision_radius,
            vision_shape=current_vision_shape,
            direction_angle=polygon_vision_angle or 0,
            fov_angle=current_vision.vision_fov,
            vision_width=current_vision_width,
            ray_samples=24 if current_vision_shape == VISION_CIRCLE else None,
        )
    )
    if visibility_polygon:
        draw_visibility_layers(
            dark_overlay,
            base_overlay,
            visibility_polygon,
            CameraPosX,
            CameraPosY,
            camera_zoom,
            highlight_color,
        )

    for ward_x, ward_y in (() if skip_weapon_shadows else wards):
        ward_polygon = _cached_visibility_polygon(
            ("ward", WARD_VISION_RADIUS), ward_x, ward_y, WARD_VISION_RADIUS,
            vision_shape=VISION_CIRCLE,
        )
        draw_visibility_geometry(
            dark_overlay,
            ward_polygon,
            CameraPosX,
            CameraPosY,
            camera_zoom,
        )
    base_screen_rect = None
    if friendly_base_rect is not None:
        base_screen_rect = pygame.Rect(
            round((friendly_base_rect.x - CameraPosX) * camera_zoom),
            round((friendly_base_rect.y - CameraPosY) * camera_zoom),
            max(1, round(friendly_base_rect.width * camera_zoom)),
            max(1, round(friendly_base_rect.height * camera_zoom)),
        )
        pygame.draw.rect(dark_overlay, (0, 0, 0, 0), base_screen_rect)

    if not skip_weapon_shadows:
        display.blit(dark_overlay, (0, 0))
    if base_screen_rect is not None:
        base_color = FLAGDOWN_TEAM_COLORS.get(own_team, (135, 205, 255))
        pygame.draw.rect(
            base_overlay,
            (*base_color, 34),
            base_screen_rect,
        )
        pygame.draw.rect(
            base_overlay,
            (*base_color, 165),
            base_screen_rect,
            max(1, round(2 * camera_zoom)),
        )
    if enemy_base_rect is not None:
        enemy_base_screen_rect = pygame.Rect(
            round((enemy_base_rect.x - CameraPosX) * camera_zoom),
            round((enemy_base_rect.y - CameraPosY) * camera_zoom),
            max(1, round(enemy_base_rect.width * camera_zoom)),
            max(1, round(enemy_base_rect.height * camera_zoom)),
        )
        enemy_color = FLAGDOWN_TEAM_COLORS.get(1 - own_team, (255, 105, 115))
        pygame.draw.rect(
            base_overlay,
            (*enemy_color, 55),
            enemy_base_screen_rect,
        )
        pygame.draw.rect(
            base_overlay,
            (*enemy_color, 220),
            enemy_base_screen_rect,
            max(1, round(3 * camera_zoom)),
        )
    if show_highlights:
        display.blit(base_overlay, (0, 0))
    if hud_visible:
        if hawk_vision_active:
            for eye_center in hawk_eye_markers:
                draw_hawk_eye_marker(display, eye_center)
        if my_player.Hp > 0 and (
            hawk_vision_active or local_hawk_eye_targeted
        ):
            local_eye_center = (
                player_center_screen_x + local_stun_offset_x,
                player_center_screen_y
                - IML.Player.get_height() * camera_zoom / 2
                + local_stun_offset_y
                - 6,
            )
            draw_hawk_eye_marker(display, local_eye_center)
    if hud_visible and flagdown:
        for player_id, player_info in server_players.items():
            if (
                str(player_id) == str(network.player_id)
                or player_id not in visible_player_ids
            ):
                continue
            team_color = FLAGDOWN_TEAM_COLORS.get(player_info.get("team_id"))
            if team_color is None:
                continue
            player_screen_x, player_screen_y = world_to_screen(
                player_info["posX"],
                player_info["posY"],
                CameraPosX,
                CameraPosY,
                camera_zoom,
            )
            draw_team_marker(
                display,
                player_screen_x + IML.Player.get_width() * camera_zoom / 2,
                player_screen_y + IML.Player.get_height() * camera_zoom,
                camera_zoom,
                team_color,
            )
        if (
            local_team_color is not None
            and my_player.Hp > 0
            and now >= stealth_until
            and not in_bush
        ):
            local_screen_x, local_screen_y = world_to_screen(
                my_player.X, my_player.Y, CameraPosX, CameraPosY, camera_zoom
            )
            draw_team_marker(
                display,
                local_screen_x + IML.Player.get_width() * camera_zoom / 2,
                local_screen_y + IML.Player.get_height() * camera_zoom,
                camera_zoom,
                local_team_color,
            )

    for target_id, launch in list(bat_launch_animations.items()):
        center_x, center_y, rotation, alpha, finished = get_bat_launch_frame(launch, now)
        if finished:
            bat_launch_animations.pop(target_id, None)
            continue
        screen_x, screen_y = world_to_screen(center_x, center_y, CameraPosX, CameraPosY, camera_zoom)
        sprite = IML.Player
        if camera_zoom != 1.0:
            sprite = _scale_cached(
                sprite,
                (
                    max(1, round(sprite.get_width() * camera_zoom)),
                    max(1, round(sprite.get_height() * camera_zoom)),
                ),
                smooth=False,
            )
        sprite = sprite.copy()
        sprite.set_alpha(alpha)
        sprite = pygame.transform.rotate(sprite, rotation)
        sprite_rect = sprite.get_rect(center=(round(screen_x), round(screen_y)))
        if sprite_rect.colliderect(display.get_rect()):
            display.blit(sprite, sprite_rect)

    for effect in list(teleport_animations):
        animation = effect["animation"]
        if now - animation.started_at >= animation.duration_ms:
            teleport_animations.remove(effect)
            continue
        frame = animation.frame_at(now)
        screen_x, screen_y = world_to_screen(
            effect["x"], effect["y"], CameraPosX, CameraPosY, camera_zoom
        )
        if camera_zoom != 1.0:
            frame = _scale_cached(
                frame,
                (
                    max(1, round(frame.get_width() * camera_zoom)),
                    max(1, round(frame.get_height() * camera_zoom)),
                ),
            )
        frame_rect = frame.get_rect(center=(round(screen_x), round(screen_y)))
        if frame_rect.colliderect(display.get_rect()):
            display.blit(frame, frame_rect)

    for p_id, p_info in frame_server_players.items() if hud_visible else ():
        if p_id not in visible_player_ids or p_info.get("stun_ms_remaining", 0) <= 0:
            continue
        stunned_center = get_player_screen_center(
            p_info["posX"], p_info["posY"],
            IML.Player.get_width(), IML.Player.get_height(),
            CameraPosX, CameraPosY, camera_zoom,
        )
        stun_offset_x, stun_offset_y = _stun_shake_offset(
            now, sum(map(ord, str(p_id))) % 100
        )
        draw_stun_effect(
            display,
            stunned_center[0] + stun_offset_x,
            stunned_center[1] + stun_offset_y,
            camera_zoom,
            now,
        )

    # 시야 오버레이 위에 로컬 플레이어를 다시 그려 기본 시야에서도 항상 보이게 합니다.
    if my_player.Hp > 0 and (now < stealth_until or in_bush):
        visible_player_image = tint_player_image(
            my_player.get_display_image(), local_team_color
        )
        if camera_zoom != 1.0:
            visible_player_image = _scale_cached(
                visible_player_image,
                (
                    max(1, round(visible_player_image.get_width() * camera_zoom)),
                    max(1, round(visible_player_image.get_height() * camera_zoom)),
                ),
                smooth=False,
            )
        visible_player_image = visible_player_image.copy()
        visible_player_image.set_alpha(75 if now < stealth_until else 145)
        display.blit(
            visible_player_image,
            (
                round((my_player.rect.x - CameraPosX) * camera_zoom + local_stun_offset_x),
                round((my_player.rect.y - CameraPosY) * camera_zoom + local_stun_offset_y),
            ),
        )
    elif my_player.Hp > 0:
        my_player.draw(
            display,
            CameraPosX,
            CameraPosY,
            camera_zoom,
            local_stun_offset_x,
            local_stun_offset_y,
            alpha=145 if local_is_mine_placer else 255,
            color_tint=local_team_color,
        )

    if my_player.Hp > 0 and weapon_state.weapon_id not in MELEE_WEAPON_IDS:
        display.blit(
            rotated_shotgun,
            Shotgun_rect.move(local_stun_offset_x, local_stun_offset_y),
        )
    effect_now = pygame.time.get_ticks()
    reverse_ms = max(0, reverse_view.get("reverse_until", 0) - effect_now)
    if hud_visible and my_player.Hp > 0 and reverse_ms:
        draw_reverse_effect(display, (player_center_screen_x, player_center_screen_y),
                            camera_zoom, effect_now, reverse_ms)
    for pid in visible_player_ids if hud_visible else ():
        info = frame_server_players[pid]
        remaining = info.get("reverse_until", 0) - effect_now
        if remaining > 0:
            px, py = remote_player_render_positions.get(pid, (info["posX"], info["posY"]))
            center = world_to_screen(px + 36, py + 36, CameraPosX, CameraPosY, camera_zoom)
            draw_reverse_effect(display, center, camera_zoom, effect_now, remaining)
    if (is_practice_mode or debug_mode) and training_dummy is not None and training_dummy.Hp > 0:
        remaining = reverse_view.get("reverse_dummy_ms", 0) - (effect_now - sync_now)
        center = world_to_screen(*training_dummy.rect.center, CameraPosX, CameraPosY, camera_zoom)
        draw_reverse_effect(display, center, camera_zoom, effect_now, remaining)
    if hud_visible and my_player.Hp > 0:
        local_name = _hud_text(GuiFont, player_name or "플레이어", (255, 230, 160))
        local_player_screen_rect = pygame.Rect(
            round((my_player.rect.x - CameraPosX) * camera_zoom + local_stun_offset_x),
            round((my_player.rect.y - CameraPosY) * camera_zoom + local_stun_offset_y),
            max(1, round(my_player.rect.width * camera_zoom)),
            max(1, round(my_player.rect.height * camera_zoom)),
        )
        display.blit(
            local_name,
            local_name.get_rect(
                midbottom=(
                    local_player_screen_rect.centerx,
                    local_player_screen_rect.top,
                )
            ),
        )
    if hud_visible and now < local_stun_until:
        draw_stun_effect(
            display,
            player_center_screen_x + local_stun_offset_x,
            player_center_screen_y + local_stun_offset_y,
            camera_zoom,
            now,
        )

    for alert_x, alert_y, remaining_ms in rune_alerts if hud_visible else ():
        alert_screen_x, alert_screen_y = world_to_screen(
            alert_x, alert_y, CameraPosX, CameraPosY, camera_zoom
        )
        pulse = 28 + round(8 * math.sin(now * 0.02))
        pygame.draw.circle(
            display,
            (255, 225, 100),
            (round(alert_screen_x), round(alert_screen_y)),
            max(10, round(pulse * camera_zoom)),
            3,
        )
        pygame.draw.line(
            display,
            (255, 235, 130),
            (round(alert_screen_x), max(0, round(alert_screen_y - 150 * camera_zoom))),
            (round(alert_screen_x), round(alert_screen_y)),
            2,
        )
        alert_text = RuneAlertFont.render("발광 룬", True, (255, 235, 130))
        display.blit(
            alert_text,
            alert_text.get_rect(
                center=(round(alert_screen_x), max(16, round(alert_screen_y - 165 * camera_zoom)))
            ),
        )

    # 조준선은 로컬 화면에만 그리므로 다른 플레이어에게 동기화되지 않습니다.
    if hud_visible and settings["show_aim_ray"]:
        draw_local_aim_ray(
            display,
            player_center_screen_x,
            player_center_screen_y,
            Weapon_Angle,
            CameraPosX,
            CameraPosY,
            camera_zoom,
            TileGene,
            AIM_RAY_DISTANCE,
        )

    for aim_lock in active_aim_locks if hud_visible else ():
        if now < aim_lock["started_at"]:
            continue
        lock_x, lock_y = aim_lock["x"], aim_lock["y"]
        lock_screen = world_to_screen(
            lock_x,
            lock_y,
            CameraPosX,
            CameraPosY,
            camera_zoom,
        )
        elapsed = max(0, now - aim_lock["started_at"])
        frame_index = min(
            len(marked_for_death_frames) - 1,
            elapsed * len(marked_for_death_frames)
            // max(1, aim_lock["duration_ms"]),
        ) if marked_for_death_frames else None
        if frame_index is not None:
            frame = marked_for_death_frames[frame_index]
            mark_size = (
                max(1, round(frame.get_width() * camera_zoom)),
                max(1, round(frame.get_height() * camera_zoom)),
            )
            mark = _scale_cached(frame, mark_size)
            display.blit(mark, mark.get_rect(center=tuple(map(round, lock_screen))))
        if str(aim_lock.get("owner_id")) == str(network.player_id):
            marker_center = tuple(map(round, lock_screen))
            marker_radius = max(14, round(28 * camera_zoom))
            pygame.draw.circle(
                display,
                (255, 205, 76),
                marker_center,
                marker_radius,
                max(2, round(3 * camera_zoom)),
            )
            range_text = KillFeedFont.render(
                "사거리 내", True, (255, 234, 170)
            )
            range_rect = range_text.get_rect(
                midbottom=(
                    marker_center[0],
                    marker_center[1] - marker_radius - 7,
                )
            )
            range_panel = range_rect.inflate(12, 6)
            pygame.draw.rect(
                display, (30, 22, 10), range_panel, border_radius=5
            )
            pygame.draw.rect(
                display,
                (255, 190, 60),
                range_panel,
                1,
                border_radius=5,
            )
            display.blit(range_text, range_rect)

    # 시야 밖에 있어도 총알은 항상 보이도록 최종 레이어에서 다시 그립니다.
    for shot in reverse_view.get("reverse_shots", ()):
        center = world_to_screen(shot["x"], shot["y"], CameraPosX, CameraPosY, camera_zoom)
        draw_reverse_shot(display, center, shot["dx"], shot["dy"], camera_zoom)
    for bullet in bullets:
        bullet.draw(display, CameraPosX, CameraPosY, camera_zoom, force_visible=True)
        if bullet.is_active and bullet.stun_ms:
            bolt_screen = world_to_screen(
                bullet.x + bullet.rect.width / 2,
                bullet.y + bullet.rect.height / 2,
                CameraPosX,
                CameraPosY,
                camera_zoom,
            )
            draw_stun_bolt(
                display, *bolt_screen, bullet.angle, camera_zoom, now,
                comet_frames,
            )

    for bullet in remote_bullets:
        bullet.draw(display, CameraPosX, CameraPosY, camera_zoom, force_visible=True)
        if bullet.is_active and bullet.stun_ms:
            bolt_screen = world_to_screen(
                bullet.x + bullet.rect.width / 2,
                bullet.y + bullet.rect.height / 2,
                CameraPosX,
                CameraPosY,
                camera_zoom,
            )
            draw_stun_bolt(
                display, *bolt_screen, bullet.angle, camera_zoom, now,
                comet_frames,
            )

    if hud_visible and show_hitboxes:
        draw_player_hitboxes(
            display,
            my_player.head_hitbox,
            my_player.body_hitbox,
            CameraPosX,
            CameraPosY,
            camera_zoom,
        )
        for p_id in visible_player_ids:
            p_info = frame_server_players.get(p_id)
            if not p_info:
                continue
            head, body = Player.hitboxes_for_position(
                p_info["posX"],
                p_info["posY"],
                IML.Player.get_width(),
                IML.Player.get_height(),
            )
            draw_player_hitboxes(
                display,
                head,
                body,
                CameraPosX,
                CameraPosY,
                camera_zoom,
            )
        if is_practice_mode or debug_mode:
            practice_view.draw_training_dummy_hitboxes(
                training_dummy, CameraPosX, CameraPosY, camera_zoom
            )

    # 폭탄과 폭발 범위는 시야 효과 위에 표시합니다.
    for supply in supply_drops:
        draw_supply_drop(display, supply, CameraPosX, CameraPosY, camera_zoom, SUPPLY_COLORS, now, show_hud=hud_visible)

    for bomb in active_bombs:
        bomb_screen = world_to_screen(bomb["x"], bomb["y"], CameraPosX, CameraPosY, camera_zoom)
        fuse_ms = bomb.get("fuse_ms", BOMB_DELAY_MS)
        bomb_radius = bomb.get("radius", BOMB_RADIUS)
        bomb_color = (255, 75, 55) if bomb.get("self_destruct") else (255, 150, 35)
        remaining_ratio = max(0.0, (bomb["explode_at"] - now) / fuse_ms)
        pulse = 1.0 + 0.06 * math.sin(now * 0.025)
        draw_skill_range(
            display,
            bomb["x"],
            bomb["y"],
            bomb_radius,
            CameraPosX,
            CameraPosY,
            camera_zoom,
            bomb_color,
            pulse,
        )
        pygame.draw.arc(
            display,
            (255, 225, 190) if bomb.get("self_destruct") else (255, 245, 180),
            pygame.Rect(
                round(bomb_screen[0] - 20 * camera_zoom),
                round(bomb_screen[1] - 20 * camera_zoom),
                max(1, round(40 * camera_zoom)),
                max(1, round(40 * camera_zoom)),
            ),
            -math.pi / 2,
            -math.pi / 2 + math.tau * (1 - remaining_ratio),
            max(2, round(3 * camera_zoom)),
        )
        pygame.draw.circle(display, bomb_color, (round(bomb_screen[0]), round(bomb_screen[1])),
                           max(5, round(12 * camera_zoom)), 3)
    for mine in active_mines:
        if not mine_visible_to_player(mine, network.player_id):
            continue
        mine_screen = world_to_screen(
            mine["x"], mine["y"], CameraPosX, CameraPosY, camera_zoom
        )
        if "detonates_at" not in mine:
            marker_size = max(1, round(32 * camera_zoom))
            mine_marker = pygame.Surface(
                (marker_size, marker_size), pygame.SRCALPHA
            )
            marker_center = (marker_size // 2, marker_size // 2)
            pygame.draw.circle(
                mine_marker, (145, 105, 55, 180), marker_center,
                max(4, round(10 * camera_zoom)),
            )
            pygame.draw.circle(
                mine_marker, (255, 215, 125, 190), marker_center,
                max(3, round(8 * camera_zoom)), max(1, round(2 * camera_zoom)),
            )
            pygame.draw.circle(
                mine_marker, (80, 55, 35, 175), marker_center,
                max(2, round(3 * camera_zoom)),
            )
            display.blit(
                mine_marker,
                mine_marker.get_rect(
                    center=(round(mine_screen[0]), round(mine_screen[1]))
                ),
            )
            continue
        flash_on = int(now / 70) % 2 == 0
        time_left = max(0, mine["detonates_at"] - now)
        pulse = 1.0 + 0.25 * math.sin(now * 0.04)
        blast_size = max(1, round(MINE_BLAST_RADIUS * 2 * camera_zoom))
        if (
            _mine_render_surface is None
            or _mine_render_surface.get_size() != (blast_size, blast_size)
        ):
            _mine_render_surface = pygame.Surface(
                (blast_size, blast_size), pygame.SRCALPHA
            )
        mine_effect = _mine_render_surface
        mine_effect.fill((0, 0, 0, 0))
        center = (blast_size // 2, blast_size // 2)
        radius = max(4, round(9 * camera_zoom))
        mine_color = (255, 45, 35) if flash_on else (65, 20, 20)
        pygame.draw.circle(
            mine_effect,
            (*((255, 70, 45) if flash_on else (90, 25, 20)), 180),
            center,
            max(4, round(MINE_BLAST_RADIUS * camera_zoom)),
            max(1, round(2 * camera_zoom)),
        )
        pygame.draw.circle(
            mine_effect,
            (35, 20, 20, 180),
            center,
            max(6, round(14 * camera_zoom * pulse)),
        )
        pygame.draw.circle(
            mine_effect,
            (*mine_color, 180),
            center,
            radius,
            max(2, round(3 * camera_zoom)),
        )
        pygame.draw.circle(
            mine_effect,
            (*((255, 245, 225) if flash_on else (85, 30, 25)), 180),
            center,
            max(2, round(radius * 0.35)),
        )
        pygame.draw.circle(
            mine_effect,
            (255, 95, 55, 180),
            center,
            max(7, round(15 * camera_zoom * pulse)),
            1,
        )
        if time_left <= MINE_TRIGGER_DELAY_MS * 0.45:
            pygame.draw.circle(
                mine_effect,
                (*((255, 225, 180) if flash_on else (90, 25, 20)), 180),
                center,
                max(2, round(radius * 0.2)),
            )
        display.blit(
            mine_effect,
            mine_effect.get_rect(
                center=(round(mine_screen[0]), round(mine_screen[1]))
            ),
        )
    for explosion in active_explosions:
        explosion_screen = world_to_screen(
            explosion["x"], explosion["y"], CameraPosX, CameraPosY, camera_zoom
        )
        progress = (now - explosion["started_at"]) / EXPLOSION_DURATION_MS
        draw_skill_range(
            display,
            explosion["x"],
            explosion["y"],
            explosion.get("radius", BOMB_RADIUS) * min(1.0, max(0.15, progress)),
            CameraPosX,
            CameraPosY,
            camera_zoom,
            (255, 105, 35),
        )
        if IML.GetExplosionFrames():
            explosion["animation"].start(explosion["started_at"])
            explosion_image = explosion["animation"].frame_at(now)
            explosion_image = _scale_cached(
                explosion_image,
                (max(1, round(explosion_image.get_width() * camera_zoom)), max(1, round(explosion_image.get_height() * camera_zoom))),
            )
            display.blit(explosion_image, explosion_image.get_rect(center=(round(explosion_screen[0]), round(explosion_screen[1]))))
        else:
            pygame.draw.circle(
                display, (255, 80, 20),
                (round(explosion_screen[0]), round(explosion_screen[1])),
                max(10, round(120 * camera_zoom)), 5,
            )

    particles.draw(display, CameraPosX, CameraPosY, camera_zoom)
    if hud_visible:
        draw_damage_numbers(display, damage_numbers, CameraPosX, CameraPosY, camera_zoom, GuiFont, now)
    _draw_black_holes(display, now)
    for bullet in bullets + remote_bullets:
        if bullet.is_active and bullet.weapon_id == "blackhole_generator":
            bullet.draw(display, CameraPosX, CameraPosY, camera_zoom, force_visible=True)

    if hud_visible and easter_egg_found and now < easter_egg_flash_until:
        egg_text = GuiFont.render("THE SECRET IS WATCHING", True, (120, 230, 255))
        display.blit(egg_text, egg_text.get_rect(center=(ScreenX // 2, 120)))

    for ward_x, ward_y in wards:
        if hud_visible:
            draw_skill_range(
                display,
                ward_x,
                ward_y,
                WARD_VISION_RADIUS,
                CameraPosX,
                CameraPosY,
                camera_zoom,
                (80, 220, 255),
            )
        draw_ward(
            display, ward_x, ward_y, CameraPosX, CameraPosY, camera_zoom,
            IML.GetWardImage(),
        )
    for player_id, player_info in frame_server_players.items():
        if str(player_id) == str(network.player_id) or is_hidden_player(player_info):
            continue
        enemy_wards = player_info.get("wards", [])
        enemy_ward_hp = player_info.get("ward_hp", [])
        for ward_index, (ward_x, ward_y) in enumerate(enemy_wards):
            if TileGene.is_point_visible_from(
                player_world_x,
                player_world_y,
                ward_x,
                ward_y,
                current_vision_radius,
                vision_shape=current_vision_shape,
                direction_angle=Weapon_Angle,
                fov_angle=current_vision.vision_fov,
                vision_width=current_vision_width,
            ):
                draw_ward(
                    display, ward_x, ward_y, CameraPosX, CameraPosY, camera_zoom,
                    IML.GetWardImage(),
                )
                ward_health = (
                    enemy_ward_hp[ward_index]
                    if ward_index < len(enemy_ward_hp)
                    else WARD_HP
                )
                ward_screen = world_to_screen(
                    ward_x, ward_y, CameraPosX, CameraPosY, camera_zoom
                )
                ward_bar = pygame.Rect(
                    round(ward_screen[0] - 18), round(ward_screen[1] - 25), 36, 5
                )
                pygame.draw.rect(display, (24, 30, 38), ward_bar)
                pygame.draw.rect(
                    display, (255, 100, 115),
                    (ward_bar.x, ward_bar.y, round(ward_bar.width * max(0, ward_health) / WARD_HP), ward_bar.height),
                )

    if my_player.Hp > 0 and shield_hp > 0:
        shield_center = get_player_screen_center(
            my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height(),
            CameraPosX, CameraPosY, camera_zoom
        )
        shield_warning = shield_until - now <= SHIELD_WARNING_DURATION_MS
        shield_blink_on = (now // 180) % 2 == 0
        shield_pulse = (
            1 if shield_blink_on else 0.2
        ) if shield_warning else 1
        shield_alpha = (
            (
                SHIELD_ALPHA
                if shield_blink_on
                else max(30, SHIELD_ALPHA // 3)
            )
            if shield_warning
            else SHIELD_ALPHA
        )
        # Protect.png 이미지가 있으면 반투명으로 표시
        if IML.Protect:
            protect_size = max(50, int(90 * camera_zoom))
            protect_scaled = _scale_cached(
                IML.Protect, (protect_size, protect_size), smooth=False
            ).copy()
            protect_scaled.set_alpha(shield_alpha)
            protect_rect = protect_scaled.get_rect(center=shield_center)
            display.blit(protect_scaled, protect_rect)
        else:
            # Protect.png가 없으면 파란 원으로 표시
            pygame.draw.circle(display, (100, 220, 255),
                               (round(shield_center[0]), round(shield_center[1])),
                               max(
                                   20,
                                   round((45 + 5 * shield_pulse) * camera_zoom),
                               ),
                               max(2, round(2 + 3 * shield_pulse)))

    # =================================================================
    # 📊 고정 UI 그리기 영역 (시야 레이어보다 위에 그려야 선명하게 보입니다)
    # =================================================================
    kill_feed = [
        event for event in kill_feed
        if now - event.get("started_at", now) < 5000
    ][-5:]
    displayed_hp, hp_damage_flash = health_bar_animation.update(my_player.Hp, now)
    for slot in quick_slots:
        slot.update(MousePos)
    if not hud_visible:
        draw_game_overlays(now, frame_server_players, respawning_mode, is_practice_mode)
        return
    if minimap_visible:
        MiniMapRenderer.draw(
            display,
            (
                my_player.X + my_player.rect.width / 2,
                my_player.Y + my_player.rect.height / 2,
            ),
            frame_server_players,
            network.player_id,
            training_dummy if is_practice_mode or debug_mode else None,
            rune_alerts,
            MagneticZoneState if zone_enabled else None,
            zone_elapsed_ms,
            supply_drops,
            (
                get_unique_supply_countdown(now)
                if not is_practice_mode
                and selected_game_mode != GAME_MODE_DEBUG
                else None
            ),
            (
                server_players.get(network.player_id, {}).get("team_id")
                if selected_game_mode == GAME_MODE_FLAGDOWN and not is_practice_mode
                else None
            ),
            reveal_players=hawk_vision_active,
        )
    draw_kill_feed(
        display,
        kill_feed,
        KillFeedFont,
        IML.GetKillLog(),
        IML.GetWeaponImage,
        network.player_id,
        player_name,
    )
    if deathmatch:
        remaining_ms = max(0, DEATHMATCH_DURATION_MS - match_elapsed_ms)
        timer_text = _hud_text(
            KillFeedFont, f"데스매치  {remaining_ms // 60000:02d}:{(remaining_ms // 1000) % 60:02d}",
            (255, 235, 160),
        )
        display.blit(timer_text, timer_text.get_rect(midtop=(ScreenX // 2, 20)))
        score_text = _hud_text(KillFeedFont, f"내 킬 수: {local_kill_count}", (255, 255, 255))
        display.blit(score_text, score_text.get_rect(midtop=(ScreenX // 2, 48)))
        if my_player.Hp <= 0:
            respawn_panel = pygame.Surface((340, 112), pygame.SRCALPHA)
            pygame.draw.rect(
                respawn_panel,
                (12, 20, 32, 215),
                respawn_panel.get_rect(),
                border_radius=14,
            )
            pygame.draw.rect(
                respawn_panel,
                (255, 120, 120, 220),
                respawn_panel.get_rect(),
                width=2,
                border_radius=14,
            )
            display.blit(
                respawn_panel,
                respawn_panel.get_rect(center=(ScreenX // 2, ScreenY // 2)),
            )
            respawn_title = GuiFont.render("부활 중", True, (255, 225, 225))
            display.blit(
                respawn_title,
                respawn_title.get_rect(center=(ScreenX // 2, ScreenY // 2 - 20)),
            )
            respawn_timer = KillFeedFont.render(
                f"부활까지 {respawn_ms_remaining / 1000:.1f}초",
                True, (255, 170, 170),
            )
            display.blit(
                respawn_timer,
                respawn_timer.get_rect(center=(ScreenX // 2, ScreenY // 2 + 23)),
            )
    if selected_game_mode == GAME_MODE_FLAGDOWN and not is_practice_mode:
        own_player = server_players.get(network.player_id, {})
        progress = own_player.get("flagdown_progress", {})
        if not isinstance(progress, dict):
            progress = {}
        team_id = own_player.get("team_id")
        panel = pygame.Rect(0, 0, 620, 128)
        panel.midtop = (ScreenX // 2, 18)
        panel_surface = pygame.Surface(panel.size, pygame.SRCALPHA)
        pygame.draw.rect(
            panel_surface,
            (12, 20, 32, 205),
            panel_surface.get_rect(),
            border_radius=8,
        )
        display.blit(panel_surface, panel)
        pygame.draw.rect(display, (230, 205, 125), panel, 2, border_radius=8)
        remaining_ms = max(
            0,
            int(
                own_player.get(
                    "flagdown_remaining_ms",
                    FLAGDOWN_DURATION_MS - match_elapsed_ms,
                )
            ),
        )
        team_label = (
            f"플래그다운  ·  내 팀: {'청팀' if team_id == 0 else '홍팀'}"
            if team_id in (0, 1)
            else "플래그다운"
        )
        team_text = KillFeedFont.render(team_label, True, (255, 240, 190))
        display.blit(team_text, team_text.get_rect(midtop=(panel.centerx, panel.top + 4)))
        round_number = int(own_player.get("flagdown_round_number", 1))
        round_wins = own_player.get("flagdown_round_wins", {})
        if not isinstance(round_wins, dict):
            round_wins = {}
        score_text = KillFeedFont.render(
            f"라운드 {round_number}  ·  청팀 {round_wins.get(0, 0)} : {round_wins.get(1, 0)} 홍팀",
            True,
            (235, 235, 245),
        )
        display.blit(score_text, score_text.get_rect(midtop=(panel.centerx, panel.top + 23)))
        for index, (label, color) in enumerate((
            ("청팀", (85, 180, 255)),
            ("홍팀", (255, 105, 115)),
        )):
            value = max(0.0, min(FLAGDOWN_CAPTURE_GOAL, float(progress.get(index, 0))))
            bar = flagdown_gauge_rect(panel, index)
            pygame.draw.rect(display, (45, 50, 62), bar, border_radius=5)
            fill = bar.copy()
            fill.width = round(bar.width * value / FLAGDOWN_CAPTURE_GOAL)
            if fill.width:
                pygame.draw.rect(display, color, fill, border_radius=5)
            label_text = KillFeedFont.render(f"{label} {value:.0f}%", True, (245, 245, 245))
            display.blit(
                label_text,
                label_text.get_rect(midtop=(bar.centerx, panel.top + 45)),
            )
        timer_text = KillFeedFont.render(
            f"남은 시간  {remaining_ms // 60000:02d}:{(remaining_ms // 1000) % 60:02d}",
            True,
            (255, 240, 190),
        )
        display.blit(timer_text, timer_text.get_rect(midtop=(panel.centerx, panel.top + 96)))
        if my_player.Hp <= 0:
            respawn_text = KillFeedFont.render(
                f"부활까지 {respawn_ms_remaining / 1000:.1f}초",
                True,
                (255, 190, 190),
            )
            respawn_panel = pygame.Surface(
                (respawn_text.get_width() + 40, respawn_text.get_height() + 22),
                pygame.SRCALPHA,
            )
            pygame.draw.rect(
                respawn_panel,
                (12, 20, 32, 215),
                respawn_panel.get_rect(),
                border_radius=10,
            )
            respawn_panel_rect = respawn_panel.get_rect(
                center=(ScreenX // 2, ScreenY // 2)
            )
            display.blit(respawn_panel, respawn_panel_rect)
            display.blit(
                respawn_text,
                respawn_text.get_rect(center=respawn_panel_rect.center),
            )
    if game_start_banner_until > now:
        draw_game_start_cinematic(
            display,
            game_start_banner,
            now - game_start_banner_started_at,
            game_start_banner_duration_ms,
        )
    unique_warning = next(
        (
            supply for supply in supply_drops
            if supply.get("type") == "special_weapon" and now < supply["warning_until"]
        ),
        None,
    )
    end_countdown_remaining_ms = None
    if not is_practice_mode:
        if selected_game_mode == GAME_MODE_DEATHMATCH:
            end_countdown_remaining_ms = max(
                0, DEATHMATCH_DURATION_MS - match_elapsed_ms
            )
        elif selected_game_mode == GAME_MODE_FLAGDOWN:
            end_countdown_remaining_ms = max(
                0,
                int(
                    server_players.get(network.player_id, {}).get(
                        "flagdown_remaining_ms",
                        FLAGDOWN_DURATION_MS - match_elapsed_ms,
                    )
                ),
            )
    if end_countdown_remaining_ms is not None and end_countdown_remaining_ms <= 10_000:
        seconds_left = (end_countdown_remaining_ms + 999) // 1000
        countdown_color = (
            (255, 225, 165) if seconds_left <= 3 else (255, 185, 175)
        )
        countdown_progress = max(
            0.0,
            min(
                1.0,
                (seconds_left * 1000 - end_countdown_remaining_ms) / 1000,
            ),
        )
        draw_animated_countdown(
            display,
            str(seconds_left),
            EndCountdownFont,
            countdown_color,
            (ScreenX // 2, ScreenY // 2),
            countdown_progress,
        )

    unique_message = ""
    if unique_warning is not None:
        remaining_seconds = max(
            1,
            (round(unique_warning["warning_until"] - now) + 999) // 1000,
        )
        unique_message = f"유니크 보급품이 곧 도착합니다 · {remaining_seconds}초"
    elif now < unique_supply_notice_until:
        unique_message = unique_supply_notice
    if unique_message:
        cached_banners = unique_supply_banner_cache.get(unique_message)
        if cached_banners is None:
            unique_banner = KillFeedFont.render(
                unique_message, True, (255, 230, 125)
            )
            shadow = KillFeedFont.render(unique_message, True, (20, 20, 15))
            if len(unique_supply_banner_cache) >= 8:
                unique_supply_banner_cache.clear()
            unique_supply_banner_cache[unique_message] = (unique_banner, shadow)
        else:
            unique_banner, shadow = cached_banners
        unique_banner_rect = unique_banner.get_rect(
            center=(ScreenX // 2, ScreenY // 2 - 120)
        )
        for offset in ((-2, 0), (2, 0), (0, -2), (0, 2)):
            display.blit(shadow, unique_banner_rect.move(*offset))
        display.blit(unique_banner, unique_banner_rect)
    ui_x = 30
    ui_y = 80  
    draw_health_bar(
        display,
        ui_x,
        ui_y,
        my_player.Hp,
        my_player.MaxHp,
        HpBarFrame,
        HP_FRAME_SIZE,
        (HEALTH_GREEN_THRESHOLD, HEALTH_YELLOW_THRESHOLD),
        display_value=displayed_hp,
        flash=hp_damage_flash,
    )
    own_player_stats = server_players.get(
        network.player_id,
        server_players.get(str(network.player_id), {}),
    )
    death_count_text = _hud_text(
        GuiFont, f"처치 {own_player_stats.get('kill_count', local_kill_count)}  ·  사망 {own_player_stats.get('death_count', 0)}",
        (235, 235, 235),
    )
    display.blit(
        death_count_text,
        (ui_x + HP_FRAME_SIZE[0] + 15, ui_y + 84),
    )
    if deathmatch:
        _draw_deathmatch_leaderboard(
            display,
            own_player_stats.get("kill_scores", {}),
            server_players,
            network.player_id,
            KillFeedFont,
            (ui_x, ui_y + HP_FRAME_SIZE[1] + 12),
        )
    
    # [커스텀 가능] HP 텍스트 표시 폰트 (GuiFont 사용)
    hp_text = _hud_text(GuiFont, f"HP: {my_player.Hp} / {my_player.MaxHp}", (255, 255, 255))
    display.blit(hp_text, (ui_x + HP_FRAME_SIZE[0] + 15, ui_y + 30))
    if shield_hp > 0:
        shield_bar = pygame.Rect(ui_x + HP_FRAME_SIZE[0] + 15, ui_y + 62, 180, 14)
        pygame.draw.rect(display, (18, 34, 46), shield_bar, border_radius=5)
        shield_fill = shield_bar.copy()
        shield_fill.width = round(shield_bar.width * max(0, min(SHIELD_HP, shield_hp)) / max(1, SHIELD_HP))
        if shield_fill.width > 0:
            pygame.draw.rect(display, (90, 215, 255), shield_fill, border_radius=5)
        pygame.draw.rect(display, (165, 235, 255), shield_bar, 1, border_radius=5)
        shield_text = _hud_text(KillFeedFont, f"Shield: {shield_hp} / {SHIELD_HP}", (185, 240, 255))
        display.blit(shield_text, (shield_bar.right + 10, shield_bar.y - 5))

    # [커스텀 가능] 플레이어 ID 표시 폰트 (GuiFont 사용)
    id_text = _hud_text(GuiFont, f"ID: {network.player_id}", (255, 255, 255))
    display.blit(id_text, (20, 20))

    healing_panel_rect = pygame.Rect(
        SKILL_PANEL_X + SKILL_PANEL_SIZE[0] + 20,
        SKILL_PANEL_Y + 36,
        240,
        SKILL_PANEL_SIZE[1],
    )
    healing_count_text = _hud_text(
        KillFeedFont, f"{'∞' if HEAL_ITEMS_UNLIMITED else f'x {healing_item_count}'}",
        (175, 255, 190),
    )
    healing_key_text = _hud_text(
        HealingHudFont, f"[{key_label('use_healing')}] \uc0ac\uc6a9", (225, 240, 225)
    )
    heal_cooldown_remaining = get_healing_cooldown_remaining_ms()
    healing_cooldown_label = (
        f"쿨타임 {heal_cooldown_remaining / 1000:.1f}초"
        if heal_cooldown_remaining > 0
        else "사용 가능"
    )
    healing_cooldown_text = _hud_text(
        HealingHudFont, healing_cooldown_label,
        (255, 190, 150) if heal_cooldown_remaining > 0 else (150, 255, 170),
    )
    healing_icon = IML.HealIcon
    icon_rect = pygame.Rect(0, 0, 80, 80)
    icon_rect.center = (
        healing_panel_rect.left + 48,
        healing_panel_rect.top + 42,
    )
    if healing_icon is not None:
        healing_icon = _scale_cached(healing_icon, (80, 80))
        icon_rect = healing_icon.get_rect(
            center=icon_rect.center
        )
        display.blit(healing_icon, icon_rect)
        if heal_cooldown_remaining > 0:
            draw_cooldown_indicator(
                display,
                icon_rect,
                heal_cooldown_remaining,
                HEAL_ITEM_COOLDOWN_MS,
                KillFeedFont,
                (150, 255, 170),
                dim=False,
            )
    healing_text_x = icon_rect.right + 10
    healing_text_rows = (
        healing_count_text,
        healing_cooldown_text,
        healing_key_text,
    )
    healing_line_spacing = 24
    for row_index, healing_text in enumerate(healing_text_rows):
        healing_text_rect = healing_text.get_rect(
            midleft=(
                healing_text_x,
                icon_rect.centery + (row_index - 1) * healing_line_spacing,
            )
        )
        display.blit(healing_text, healing_text_rect)

    if coordinate_overlay_enabled:
        player_world_x, player_world_y = get_player_world_center(
            my_player.X,
            my_player.Y,
            IML.Player.get_width(),
            IML.Player.get_height(),
        )
        mouse_world_x, mouse_world_y = screen_to_world(
            *pygame.mouse.get_pos(),
            CameraPosX,
            CameraPosY,
            camera_zoom,
        )
        coordinate_lines = (
            f"플레이어 월드: {round(player_world_x)}, {round(player_world_y)} px",
            f"플레이어 타일: {int(player_world_x // TileGene.tile_size)}, {int(player_world_y // TileGene.tile_size)}",
            f"마우스 타일: {int(mouse_world_x // TileGene.tile_size)}, {int(mouse_world_y // TileGene.tile_size)}",
        )
        coordinate_panel = pygame.Rect(ScreenX - 350, 20, 330, 88)
        pygame.draw.rect(display, (12, 20, 32), coordinate_panel, border_radius=6)
        pygame.draw.rect(display, (100, 190, 220), coordinate_panel, 1, border_radius=6)
        for line_index, line in enumerate(coordinate_lines):
            coordinate_text = KillFeedFont.render(line, True, (220, 240, 245))
            display.blit(
                coordinate_text,
                (coordinate_panel.left + 12, coordinate_panel.top + 8 + line_index * 24),
            )
    
    # --- [퀵슬롯 배경과 스킬 소스창] ---
    draw_skill_panel(display)
    if my_player.Hp > 0:
        draw_reverse_hud(display, KillFeedFont, reverse_ms, SKILL_PANEL_Y - 10)
    hovered_skill = draw_skill_inventory(display, MousePos, inventory_open)

    # 하단 퀵슬롯 (�익슬롯은 항상 보임)
    for slot in quick_slots:
        slot.draw(display)

    teleport_panel_rect = pygame.Rect(
        SKILL_PANEL_X - SKILL_PANEL_SIZE[1] - 20,
        SKILL_PANEL_Y - 16,
        SKILL_PANEL_SIZE[1],
        SKILL_PANEL_SIZE[1],
    )
    teleport_cooldown_rect = (
        IML.TpStatue.get_rect(center=teleport_panel_rect.center)
        if IML.TpStatue is not None
        else teleport_panel_rect
    )
    if IML.TpStatue is not None:
        display.blit(IML.TpStatue, teleport_cooldown_rect)
    teleport_hint = _hud_text(
        HealingHudFont, f"{key_label('skill_action')}키로 사용",
        (225, 240, 225),
    )
    teleport_hint_rect = teleport_hint.get_rect(
        midtop=(teleport_panel_rect.centerx, teleport_panel_rect.bottom + 3)
    )
    teleport_hint_shadow = _hud_text(
        HealingHudFont, f"{key_label('skill_action')}키로 사용",
        (20, 24, 28),
    )
    display.blit(teleport_hint_shadow, teleport_hint_rect.move(2, 2))
    display.blit(teleport_hint, teleport_hint_rect)
    draw_quick_slot_cooldowns(
        display,
        quick_slots,
        skill_cooldowns,
        GuiFont,
        teleport_cooldown_rect,
        teleport_font=KillFeedFont,
    )
    draw_ammo_status(
        display,
        weapon_state,
        GuiFont,
        ScreenX,
        ScreenY,
        AMMO_PANEL_SIZE,
        AMMO_PANEL_MARGIN,
    )
    
    # ★ [추가] 스킬 툴팁 그리기 (마우스 raycast 무시 - 드래그 중이 아닐 때만)
    if hovered_skill:
        draw_skill_tooltip(display, MousePos, hovered_skill)

    player_name_text = _hud_text(
        GuiFont, player_name or "플레이어",
        local_team_color or (255, 230, 160),
    )
    display.blit(player_name_text, (30, ScreenY - 108))

    # 시스템 메시지
    if system_message:
        message_text = SystemMessageFont.render(system_message, True, (245, 249, 255))
        message_rect = message_text.get_rect(topleft=(44, ScreenY - 48))
        message_panel = message_rect.inflate(32, 18)
        message_panel.topleft = (30, message_panel.top)
        pygame.draw.rect(
            display,
            (5, 10, 18),
            message_panel.move(0, 3),
            border_radius=8,
        )
        pygame.draw.rect(display, (15, 24, 38), message_panel, border_radius=8)
        pygame.draw.rect(
            display, (90, 180, 220), message_panel, 1, border_radius=8
        )
        pygame.draw.rect(
            display,
            (100, 220, 235),
            pygame.Rect(message_panel.left, message_panel.top + 7, 3, message_panel.height - 14),
            border_radius=2,
        )
        display.blit(message_text, message_rect)
    if now < flagdown_reward_notice_until and flagdown_reward_notice_image:
        notice_text = flagdown_reward_notice_image
        notice_rect = notice_text.get_rect(
            center=(ScreenX // 2, ScreenY // 2 - 180)
        )
        notice_panel = pygame.Rect(0, 0, notice_rect.width + 40, notice_rect.height + 24)
        notice_panel.center = notice_rect.center
        pygame.draw.rect(display, (24, 16, 38), notice_panel, border_radius=8)
        pygame.draw.rect(display, (190, 135, 255), notice_panel, 2, border_radius=8)
        display.blit(notice_text, notice_rect)
    
    if is_practice_mode or debug_mode: # 스킬 창 상태 표시 (우측 상단)
        if zone_enabled:
            zone_center_x, zone_center_y = get_player_world_center(
                my_player.X, my_player.Y, IML.Player.get_width(), IML.Player.get_height()
            )
            zone_status = MagneticZoneState.stage_text(zone_elapsed_ms)
            if not MagneticZoneState.is_inside(zone_center_x, zone_center_y, zone_elapsed_ms):
                zone_status = "자기장 밖: 3초 후 피해 증가"
                zone_color = (255, 100, 100)
            else:
                zone_color = (255, 180, 180)
        else:
            zone_status = "훈련장: 자기장 비활성화"
            zone_color = (180, 220, 255)
        practice_view.draw_training_status(
            current_vision_shape,
            camera_fov,
            CAMERA_FOV_MAX,
            zone_status,
            zone_color,
        )
    draw_game_overlays(now, frame_server_players, respawning_mode, is_practice_mode)


def draw_game_overlays(now, frame_server_players, respawning_mode, is_practice_mode):
    if hurt_flash_started_at:
        elapsed = now - hurt_flash_started_at
        hurt_image = IML.GetHurtImage()
        if 0 <= elapsed < HURT_FLASH_DURATION_MS and hurt_image is not None:
            hurt_image = hurt_image.copy()
            hurt_image.set_alpha(round(
                HURT_FLASH_MAX_ALPHA * (1 - elapsed / HURT_FLASH_DURATION_MS)
            ))
            display.blit(hurt_image, (0, 0))
    if is_practice_mode or spectator_mode.active or admin_panel.blocked(now):
        damage_indicators.clear()
    else:
        # 현재 카메라는 이동과 줌만 사용합니다. 무기 조준각은 카메라 회전과 별개입니다.
        damage_indicators.draw(display, pygame.time.get_ticks())
    if spectator_mode.active and not settings_overlay_open and not admin_panel.blocked(now):
        MiniMapRenderer.draw_spectator(
            display,
            frame_server_players,
            IML.Player,
            spectator_mode.selected_player_id,
            bullets=spectator_mode.get_bullet_positions(),
            skill_effects=spectator_mode.get_skill_effects(),
            weapon_image_getter=IML.GetWeaponImage,
        )
    if settings_overlay_open:
        draw_settings_view(overlay=True)
    # ------------------ [그리기 끝] ------------------
    _draw_golden_fullscreen_effect(display, now, golden_sunset_started_at)
    if my_player.Hp <= 0 and (
        respawning_mode or (is_practice_mode and practice_respawn_at > 0)
    ):
        draw_death_overlay(display, BannerFont, now)


def GameView():
    GameFrame(practice_mode=False)


def PracticeGameView():
    GameFrame(practice_mode=True)


cursor_before_block = None
while running:
    update_background_music(ScreenState)
    scene_state_before = ScreenState
    display.fill((0,0,0))
    if ScreenState == "MainView":
        MainView()
    elif ScreenState == "AchievementView":
        show_achievements()
    elif ScreenState == "ModeSelectView":
        ModeSelectView()
    elif ScreenState == "NameInputView":
        NameInputView()
    elif ScreenState == "SettingsView":
        SettingsView()
    elif ScreenState == "LoadingView":
        LoadingView()
    elif ScreenState == "FlagdownPickView":
        FlagdownPickView()
    elif ScreenState == "FlagdownRoundResult":
        FlagdownRoundResultView()
    elif ScreenState == "GameView":
        GameView()
    elif ScreenState == "PracticeView":
        PracticeGameView()
    elif ScreenState == "ExitConfirmView":
        ExitConfirmView()
    elif ScreenState == "Victory":
        VictoryView()
    elif ScreenState == "Draw":
        DrawView()
    elif ScreenState == "GameOver":
        GameOverView()
    if ScreenState != scene_state_before:
        scene_transition_surface = display.copy()
        scene_transition_started_at = pygame.time.get_ticks()
    if scene_transition_surface is not None and scene_transition_started_at is not None:
        transition_elapsed = pygame.time.get_ticks() - scene_transition_started_at
        transition_progress = min(
            1.0, max(0.0, transition_elapsed / SCENE_TRANSITION_DURATION_MS)
        )
        scene_transition_surface.set_alpha(round(255 * (1.0 - transition_progress)))
        display.blit(scene_transition_surface, (0, 0))
        if transition_progress >= 1.0:
            scene_transition_surface = None
            scene_transition_started_at = None
    if (
        knife_hitstop_until > pygame.time.get_ticks()
        and knife_hitstop_frame is None
    ):
        knife_hitstop_frame = display.copy()
    online_view = ScreenState == "GameView" and not local_match and not settings_overlay_open
    hide_cursor = (online_view and admin_panel.blocked(pygame.time.get_ticks())
                   and not (admin_panel.open or admin_panel.panel_open or admin_panel.manage_open))
    if hide_cursor and cursor_before_block is None:
        cursor_before_block = pygame.mouse.set_visible(False)
    elif not hide_cursor and cursor_before_block is not None:
        pygame.mouse.set_visible(cursor_before_block)
        cursor_before_block = None
    if online_view:
        admin_panel.draw(display, KillFeedFont, pygame.time.get_ticks())
    if (not local_match and not settings_overlay_open
            and (ScreenState in ("Victory", "GameOver", "Draw", "FlagdownRoundResult", "FlagdownPickView")
                 or (online_view and not admin_panel.blocked(pygame.time.get_ticks())))):
        achievement_view.draw_notice(display, pygame.time.get_ticks())
    elif ScreenState == "MainView" and scene_state_before != "MainView":
        achievement_view.notices.clear()
        achievement_view.toast = None
    play_scheduled_effect_sounds()
    pygame.display.update() 
    clock.tick(FPS)

pygame.quit()
