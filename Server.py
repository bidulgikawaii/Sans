from collections import deque
import math
import os
import socket
import sqlite3
import threading
from AchievementServer import AchievementStore, MatchAchievements, profile_key
import NetworkProtocol as protocol
from AdminAuth import AdminAuth, load_security
from AdminSkill import AdminAccess, Movement, RoundControl, Session
from ReverseMovement import ReverseRound
from SpawnTiles import fixed_spawn_tiles
from TileGenerator import TileGenerator
import random
import time
import uuid
from DamageDirection import damage_sector
from Config import (
    DEFAULT_WEAPON_ID,
    DEFAULT_BULLET_DAMAGE,
    BOMB_DAMAGE,
    SUICIDE_DAMAGE,
    STUN_DURATION_MS,
    BLACK_HOLE_DAMAGE,
    HEAL_ITEM_COOLDOWN_MS,
    DEATHMATCH_DURATION_MS,
    DEATHMATCH_RESPAWN_MS,
    DEATHMATCH_RESPAWN_SAFE_DISTANCE_TILES,
    FLAGDOWN_DURATION_MS,
    FLAGDOWN_PICK_DURATION_MS,
    FLAGDOWN_PICK_REVEAL_DURATION_MS,
    FLAGDOWN_SKILL_NAMES,
    FLAGDOWN_SKILL_REWARD_INTERVAL_MS,
    FLAGDOWN_RESPAWN_MS,
    MINE_ARM_DELAY_MS,
    MINE_BLAST_RADIUS,
    MINE_DAMAGE,
    MINE_MAX_COUNT,
    MINE_TRIGGER_DELAY_MS,
    MINE_TRIGGER_RADIUS,
    MELEE_ATTACK_DURATION_MS,
    SUPPLY_DROP_RADIUS,
    SUPPLY_DROP_LIFETIME_MS,
    BUSH_LEAF_INTERVAL_MS,
    GAME_MODE_DEBUG,
    GAME_MODE_DEATHMATCH,
    GAME_MODE_FLAGDOWN,
    GAME_MODE_NORMAL,
    FLAGDOWN_CAPTURE_GOAL,
    FLAGDOWN_CAPTURE_RADIUS,
    FLAGDOWN_CAPTURE_RATE,
    NETWORK_BUFFER_SIZE,
    LEADERBOARD_PORT,
    LOCAL_TLS_DIR,
    ONLINE_PROFILE,
    PLAYER_MAX_HP,
    SERVER_IP,
    SERVER_PORT,
    SERVER_SEED,
    STEALTH_DURATION_MS,
    VISION_DURATION_MS,
    VISION_SKILL_RADIUS,
    HEADSHOT_DAMAGE_MULTIPLIER,
    MAP_HEIGHT_TILES,
    MAP_WIDTH_TILES,
    MAX_PLAYERS,
    RUNE_ALERT_DURATION_MS,
    SPIRIT_TRIAL_CLONE_HP,
    SPIRIT_TRIAL_CLONE_LIFETIME_MS,
    SPIRIT_TRIAL_DAMAGE_RATIO,
    SCYTHE_MARK_DURATION_MS,
    SHIELD_HP,
    SHIELD_DURATION_MS,
    WARD_HP,
    WARD_REMOVE_RANGE,
    STUN_BULLET_SPEED,
    SUICIDE_RESPAWN_PENALTY_MS,
    BLACK_HOLE_DURATION_MS,
    PLASMA_BEAM_DURATION_MS,
    PLASMA_CHARGE_FRAMES,
    PLASMA_CHARGE_DURATION_MS,
    GRAB_COOLDOWN_MS,
    GRAB_MAX_PULL_DURATION_MS,
    GRAB_MAX_RANGE,
)
from CombatMechanics import (
    apply_shield_activation,
    expire_shield,
    is_suicide_hit,
    resolve_hit_weapon_id,
    spirit_linked_body_damage,
)
from Weapon import MELEE_WEAPON_IDS, SPECIAL_CRATE_WEAPONS, WEAPONS
from Lobby import LobbyState
from Zone import MagneticZone
from GameModes import get_game_mode, get_game_modes, is_game_mode_registered
from FlareSupply import supply_spawn_requires_leader
from FlagdownRewards import flagdown_round_start_supply_x_bounds
from FlagdownBases import (
    flagdown_combat_is_protected,
    intersects_enemy_flagdown_base,
    intersects_flagdown_base,
)
from NetworkProtocol import FramedSocket
from NetworkValues import parse_network_float, parse_network_int
from FlagdownRounds import (
    new_flagdown_series,
    resolve_flagdown_round,
    start_next_flagdown_round,
)
from FlagdownSkillSelection import (
    accept_flagdown_skill_loadout,
    apply_flagdown_skill_selection,
    begin_flagdown_pick_reveal,
    begin_next_flagdown_pick,
    carry_forward_used_flagdown_skills,
    expire_flagdown_pick,
    flagdown_pick_reveal_remaining_ms,
    flagdown_skill_selection_snapshot,
    merge_flagdown_local_skill_bans,
)
from MineAuthority import (
    advance_mines,
    register_mine_placements,
    remove_owned_mines,
    serialize_mines,
)
from LeaderboardAPI import (
    LeaderboardHTTPServer,
    build_leaderboard_snapshot,
)


auth = AdminAuth()
admin_access = AdminAccess()
tls_context = None
achievement_store = None

# 서버가 총괄하는 플레이어들의 실시간 딕셔너리
# 클라이언트 이벤트를 검증해 HP와 승리 상태를 갱신하고, 결과를 스냅샷으로 돌려줍니다.
players = {}
player_lock = threading.Lock()


def _expire_player_shields(now):
    for player in players.values():
        player["shield_hp"], player["shield_expires_at"] = expire_shield(
            player.get("shield_hp", 0),
            player.get("shield_expires_at", 0.0),
            now,
        )
        player["shield_active"] = player["shield_hp"] > 0


def new_match_events():
    return {
        "achievements": MatchAchievements(achievement_store),
        "control": RoundControl(),
        "reverse": ReverseRound(),
        "armed_bombs": {},
        "terrain": None,
        "sent_event_ids": {},
        "bullet_events": deque(),
        "next_bullet_event_id": 1,
        "weapon_effect_events": deque(maxlen=128),
        "next_weapon_effect_event_id": 1,
        "spectator_skill_events": deque(maxlen=128),
        "next_bullet_cleanup": 0.0,
        "next_spectator_skill_event_id": 1,
        "verified_bullet_events": {},
        "client_bullet_tokens": {},
        "consumed_spirit_shots": set(),
        "processed_clone_hits": set(),
        "linked_clones": [],
        "next_clone_id": 1,
        "destroyed_treasures": set(),
        "destroyed_furniture": set(),
        "rune_alerts": [],
        "kill_events": deque(maxlen=12),
        "next_kill_event_id": 1,
        "kill_scores": {},
        "damage_events": deque(maxlen=32),
        "scythe_marks": {},
        "next_damage_event_id": 1,
        "supply_drops": {},
        "next_supply_drop_id": 1,
        "supply_collection_events": deque(maxlen=64),
        "next_supply_collection_id": 1,
        "last_special_weapon_id": None,
        "bush_leaf_events": deque(maxlen=64),
        "next_bush_leaf_event_id": 1,
        "mines": [],
        "next_mine_id": 1,
        "mine_hit_authorizations": {},
        "mine_blast_events": [],
        "flagdown_progress": {0: 0.0, 1: 0.0},
        "flagdown_updated_at": None,
        "flagdown_series": None,
    }


def append_kill_event(
    events, killer_id, target_id, killer_name, target_name, weapon_id, cause,
    bat_launch=None, *, mode=None,
):
    event = {
        "event_id": events["next_kill_event_id"],
        "created_at": time.monotonic(),
        "killer_id": killer_id,
        "target_id": target_id,
        "killer_name": killer_name,
        "target_name": target_name,
        "weapon_id": weapon_id,
        "cause": cause,
    }
    if bat_launch is not None:
        event["bat_launch"] = bat_launch
    events["kill_events"].append(event)
    events["next_kill_event_id"] += 1
    if achievement_store and mode is not None:
        with player_lock:
            if _achievement_combat(events, mode, killer_id, target_id, event["created_at"]):
                events["achievements"].kill(
                    killer_id, target_id, players[killer_id]["hp"], event["created_at"]
                )


def serialize_linked_clones(clones, now):
    return [
        {
            **clone,
            "age_ms": max(0, round((now - clone["created_at"]) * 1000)),
        }
        for clone in clones
    ]


match_events = {mode.mode_id: new_match_events() for mode in get_game_modes()}
completed_match_winner_ids = {}
result_pending_player_ids = {}
cancelled_match_notices = {}
player_count = 0
lobby = LobbyState()
magnetic_zone = MagneticZone(MAP_WIDTH_TILES, MAP_HEIGHT_TILES, 32)


def reset_match_events(mode):
    match_events[mode] = new_match_events()


def reset_flagdown_round(events, series, now):
    events["control"].clear()
    events["reverse"] = ReverseRound()
    events["armed_bombs"].clear()
    events["scythe_marks"].clear()
    events["flagdown_progress"] = {0: 0.0, 1: 0.0}
    events["flagdown_updated_at"] = now
    for collection_name in (
        "mines",
        "mine_blast_events",
        "bullet_events",
        "linked_clones",
        "weapon_effect_events",
        "spectator_skill_events",
        "damage_events",
        "kill_events",
    ):
        events[collection_name].clear()
    for mapping_name in (
        "mine_hit_authorizations",
        "verified_bullet_events",
        "client_bullet_tokens",
        "supply_drops",
    ):
        events[mapping_name].clear()

    for player_id in lobby.match_player_ids[GAME_MODE_FLAGDOWN]:
        player = players.get(player_id)
        if player is None:
            continue
        player["hook_pull"] = None
        player["active_grab_hook_id"] = None
        player["grab_hook_cooldown_until"] = 0.0
        player["third_weapon_id"] = None
        player["wards"] = []
        player["ward_health"] = {}
        player["shield_hp"] = 0
        player["shield_active"] = False
        player["shield_expires_at"] = 0.0
        if player.get("weapon_id") in SPECIAL_CRATE_WEAPONS:
            player["weapon_id"] = DEFAULT_WEAPON_ID
            player["weapon_name"] = WEAPONS[DEFAULT_WEAPON_ID].name
            player["magazine_ammo"] = WEAPONS[DEFAULT_WEAPON_ID].magazine_size
            player["reserve_ammo"] = WEAPONS[DEFAULT_WEAPON_ID].reserve_ammo
        spawn_tile = lobby.team_spawn_tile(player_id)
        if (
            isinstance(spawn_tile, (list, tuple))
            and len(spawn_tile) == 2
        ):
            spawn_x, spawn_y = spawn_tile
            player["posX"] = spawn_x * 32
            player["posY"] = spawn_y * 32
        player["hp"] = PLAYER_MAX_HP
        player["magazine_ammo"] = WEAPONS[player["weapon_id"]].magazine_size
        player["shield_hp"] = 0
        player["shield_active"] = False
        player["shield_expires_at"] = 0.0
        player["stunned_until"] = 0.0
        player["stealth_until"] = 0.0
        player["deathmatch_respawn_at"] = None
        player["bullets"] = []
        player["wards"] = []
        player["is_moving"] = False
        player["position_rejected"] = True

    if series.get("round_number", 1) >= 2:
        previous_result = (series.get("round_results") or [{}])[-1]
        previous_winner = previous_result.get("winner_team")
        map_width, map_height = mode_map_dimensions(GAME_MODE_FLAGDOWN)
        min_x, max_x = flagdown_round_start_supply_x_bounds(
            previous_winner, map_width
        )
        if previous_winner in (0, 1):
            losing_team = 1 - previous_winner
        spawn_tile = match_terrain(GAME_MODE_FLAGDOWN).find_safe_spawn(
            min_x, max_x, 2, map_height - 3, rng=random.SystemRandom()
        )
        if spawn_tile is None:
            spawn_tile = match_terrain(GAME_MODE_FLAGDOWN).find_safe_spawn(
                2, map_width - 3, 2, map_height - 3, rng=random.SystemRandom()
            )
        if spawn_tile:
            tile_x, tile_y = spawn_tile
            drop_id = events["next_supply_drop_id"]
            events["next_supply_drop_id"] += 1
            drop = {
                "id": drop_id,
                "x": (tile_x + 0.5) * 32,
                "y": (tile_y + 0.5) * 32,
                "type": "special_weapon",
                "warning_duration_ms": 0,
                "warning_until": now,
                "expires_at": now + SUPPLY_DROP_LIFETIME_MS / 1000,
            }
            if previous_winner in (0, 1):
                drop["team_id"] = losing_team
            events["supply_drops"][drop_id] = drop

    return start_next_flagdown_round(series, now)


def skip_game_phase(mode, now):
    """관리자 요청에 따라 현재 모드의 게임 페이즈를 한 단계 진행합니다."""
    if mode == GAME_MODE_DEATHMATCH:  # 데스매치에는 진행 시간과 결과 페이즈가 있습니다.
        if not lobby.started.get(mode) or lobby.started_at.get(mode) is None:  # 데스매치가 진행 중인지 확인합니다.
            return "no_phase"  # 시작 전이면 이동할 페이즈가 없습니다.
        lobby.started_at[mode] = now - DEATHMATCH_DURATION_MS / 1000  # 경기 시간을 끝내 결과 페이즈로 넘깁니다.
        return "phase_skipped"  # 데스매치 종료 단계로 이동했음을 알립니다.
    if mode != GAME_MODE_FLAGDOWN:  # 다른 모드가 별도 페이즈를 지원하는지 확인합니다.
        return "no_phase"  # 현재 구현에 페이즈가 없는 모드는 변경하지 않습니다.
    events = match_events[mode]  # 플래그다운 경기 이벤트 상태를 가져옵니다.
    series = events.get("flagdown_series")  # 현재 라운드 시리즈 상태를 가져옵니다.
    if not isinstance(series, dict):  # 시리즈가 아직 생성되지 않았는지 확인합니다.
        return "no_phase"  # 이동할 페이즈가 없으면 요청을 거절합니다.
    phase = series.get("phase")  # 현재 페이즈에 따라 알맞은 전환을 선택합니다.
    active_ids = (  # 현재 경기에서 실제로 진행 중인 플레이어만 선택 처리에 포함합니다.
        set(lobby.match_player_ids[mode])  # 이 시리즈의 참가자를 가져옵니다.
        & lobby.active_player_ids(mode)  # 이 모드에서 활성 상태인 참가자만 남깁니다.
        & players.keys()  # 서버에 연결된 플레이어만 남깁니다.
    )  # 활성 플레이어 집합 구성을 마칩니다.
    if phase == "pick":  # 스킬 선택 페이즈라면
        series["pick_started_at"] = now - FLAGDOWN_PICK_DURATION_MS / 1000  # 선택 제한 시간을 끝난 상태로 조정합니다.
        return (  # 일반 타임아웃 처리와 같은 자동 선택 경로를 호출합니다.
            "phase_skipped"  # 페이즈 이동 성공 결과를 준비합니다.
            if expire_flagdown_pick(series, active_ids, now)  # 선택을 마감하고 공개 단계로 전환합니다.
            else "no_phase"  # 전환에 실패하면 진행할 페이즈가 없다고 알립니다.
        )  # 선택 페이즈 스킵 결과를 반환합니다.
    if phase == "reveal":  # 스킬 공개 페이즈라면
        series["pick_reveal_started_at"] = now - FLAGDOWN_PICK_REVEAL_DURATION_MS / 1000  # 공개 시간을 끝난 상태로 조정합니다.
        return (  # 기존 라운드 시작 초기화 함수를 이용합니다.
            "phase_skipped"  # 라운드 시작 성공 결과를 준비합니다.
            if reset_flagdown_round(events, series, now)  # 플레이어와 경기 상태를 초기화하고 라운드를 시작합니다.
            else "no_phase"  # 전환에 실패하면 진행할 페이즈가 없다고 알립니다.
        )  # 공개 페이즈 스킵 결과를 반환합니다.
    if phase == "active":  # 라운드 진행 페이즈라면
        outcome = resolve_flagdown_round(  # 현재 점수로 라운드 결과를 즉시 확정합니다.
            series, events.get("flagdown_progress", {}), now  # 시리즈, 팀 점수, 현재 시각을 전달합니다.
        )  # 라운드 승패 또는 시리즈 종료 결과를 받습니다.
        if outcome is None:  # 활성 라운드가 아니어서 결과를 만들지 못했는지 확인합니다.
            return "no_phase"  # 잘못된 상태에서는 페이즈를 변경하지 않습니다.
        events["achievements"].flagdown_end(series, lobby.team_assignments)
        carry_forward_used_flagdown_skills(series)  # 다음 선택에서 이전 스킬이 다시 나오지 않도록 밴 목록에 반영합니다.
        if outcome == "result":  # 시리즈가 계속되면 결과 페이즈에 필요한 임시 상태를 정리합니다.
            events["control"].clear()  # 관리자 경기 제어 효과를 초기화합니다.
            events["reverse"] = ReverseRound()  # 반전 사격 상태를 초기화합니다.
            events["armed_bombs"].clear()  # 설치된 폭탄을 정리합니다.
            events["flagdown_progress"] = {0: 0.0, 1: 0.0}  # 다음 라운드를 위해 캡처 진행도를 초기화합니다.
            events["flagdown_updated_at"] = None  # 캡처 진행도 갱신 시각을 초기화합니다.
            for collection_name in (  # 라운드 사이에 유지되면 안 되는 이벤트 목록을 정리합니다.
                "damage_events", "kill_events", "mines", "mine_hit_authorizations",
                "mine_blast_events", "bullet_events", "verified_bullet_events",
                "client_bullet_tokens", "linked_clones", "weapon_effect_events",
                "spectator_skill_events", "supply_drops",
            ):  # 모든 라운드 임시 이벤트를 순서대로 처리합니다.
                events[collection_name].clear()  # 해당 이벤트 목록을 비웁니다.
        elif outcome in ("complete", "draw"):  # 시리즈가 끝났으면 우승자 목록을 확정합니다.
            winning_team = series.get("winner_team")  # 우승 팀 번호를 가져옵니다.
            winner_ids = (  # 우승 팀 플레이어를 최종 우승자로 변환합니다.
                [  # 우승 팀 플레이어 ID 목록을 만듭니다.
                    player_id  # 현재 플레이어 ID를 결과에 포함합니다.
                    for player_id in lobby.match_player_ids[mode]  # 경기 참가자를 확인합니다.
                    if lobby.team_for(player_id) == winning_team  # 우승 팀 소속 플레이어만 선택합니다.
                ]  # 우승자 목록 구성을 마칩니다.
                if winning_team in (0, 1)  # 실제 우승 팀이 있는 경우에만 목록을 만듭니다.
                else []  # 무승부면 우승자를 비워 둡니다.
            )  # 최종 우승자 목록을 저장합니다.
            completed_match_winner_ids[mode] = winner_ids  # 결과 화면이 참조할 우승자 목록을 저장합니다.
            result_pending_player_ids[mode] = active_ids  # 참가자들이 최종 결과를 확인하도록 표시합니다.
        return "phase_skipped"  # 라운드 결과 단계로 이동했음을 알립니다.
    if phase == "result":  # 라운드 결과 페이즈라면
        return (  # 다음 라운드 스킬 선택 단계를 시작합니다.
            "phase_skipped"  # 전환 성공 결과를 준비합니다.
            if begin_next_flagdown_pick(series, now)  # 이전 스킬을 밴하고 다음 선택 상태를 준비합니다.
            else "no_phase"  # 전환에 실패하면 진행할 페이즈가 없다고 알립니다.
        )  # 결과 페이즈 스킵 결과를 반환합니다.
    return "no_phase"  # 완료 등 다음 페이즈가 없는 상태를 처리합니다.


def update_player_count(delta):
    global player_count
    with player_lock:
        player_count += delta
        return player_count

def generate_player_id():
    return str(uuid.uuid4())


def mode_map_dimensions(mode):
    return lobby.map_dimensions(mode)


def _player_in_flagdown_base(player_id, player, mode):
    if mode != GAME_MODE_FLAGDOWN or player is None:
        return False
    return intersects_flagdown_base(
        lobby.team_for(str(player_id)),
        player.get("posX"),
        player.get("posY"),
        72,
        72,
        32,
        *mode_map_dimensions(mode),
    )


def _flagdown_combat_is_protected(attacker_id, target_id, mode):
    if mode != GAME_MODE_FLAGDOWN:
        return False
    attacker_id = str(attacker_id)
    attacker = players.get(attacker_id)
    if attacker is None:
        return True
    target_key = str(target_id) if isinstance(target_id, (str, int)) else None
    target = players.get(target_key) if target_key is not None else None
    target_team_id = lobby.team_for(target_key) if target is not None else None
    return flagdown_combat_is_protected(
        lobby.team_for(attacker_id),
        attacker,
        target_team_id,
        target,
        32,
        *mode_map_dimensions(mode),
    )


def _consume_special_weapon(player, weapon_id):
    if player.get("third_weapon_id") != weapon_id:
        return False
    player["third_weapon_id"] = None
    return True


def _consume_requested_special_weapon(player, weapon_id):
    if weapon_id not in (
        "Revolver_golden",
        "plasma_cannon",
        "blackhole_generator",
    ):
        return False
    return _consume_special_weapon(player, weapon_id)


def _is_valid_bat_hit(player, attacker_id, player_id, now):
    return (
        attacker_id == player_id
        and player.get("third_weapon_id") == "bat"
        and player.get("melee_attack_weapon_id") == "bat"
        and player.get("melee_attack_until", 0.0) > now
    )


def _has_active_weapon_effect(events, owner_id, effect_type, now):
    for effect in reversed(events["weapon_effect_events"]):
        if effect.get("owner_id") != owner_id or effect.get("type") != effect_type:
            continue
        lifetime_ms = effect.get("duration_ms", 0) + effect.get("charge_ms", 0)
        if effect.get("created_at", now) + lifetime_ms / 1000 > now:
            return True
    return False


def _valid_plasma_beam_segment(x1, y1, x2, y2, map_width, map_height):
    max_x = map_width * 32
    max_y = map_height * 32
    return (
        all(math.isfinite(value) for value in (x1, y1, x2, y2))
        and 0 <= x1 < max_x
        and 0 <= y1 < max_y
        and 0 <= x2 <= max_x
        and 0 <= y2 <= max_y
    )


def match_terrain(mode):
    events = match_events[mode]
    seed = lobby.world_seeds[mode]
    if events["terrain"] is None or events.get("terrain_seed") != seed:
        terrain = TileGenerator(headless=True)
        terrain.generate_map(*mode_map_dimensions(mode), seed_value=seed, game_mode=mode)
        events["terrain"] = terrain
        events["terrain_seed"] = seed
        events["spawns"] = fixed_spawn_tiles(terrain, mode)
    return events["terrain"]


def mark_hawk_eye_target(snapshot, target_id, terrain, now):
    target = snapshot.get(target_id)
    if target is None:
        return
    target["hawk_eye_targeted"] = False
    if target.get("hp", 0) <= 0 or target.get("stealth", False):
        return

    hunters = [
        (str(player_id), player)
        for player_id, player in snapshot.items()
        if player.get("hp", 0) > 0
        and player.get("hawk_vision_until", 0.0) > now
    ]
    target_x = target["posX"] + 36
    target_y = target["posY"] + 36
    for hunter_id, hunter in hunters:
        if hunter_id == str(target_id):
            continue
        if terrain.is_point_visible_from(
            hunter["posX"] + 36,
            hunter["posY"] + 36,
            target_x,
            target_y,
            VISION_SKILL_RADIUS,
        ):
            target["hawk_eye_targeted"] = True
            break


def update_position(pid, mode, packet, now):
    player = players[pid]
    if not lobby.started[mode] or mode in completed_match_winner_ids:
        player["position_rejected"] = True
        return
    events = match_events[mode]
    control = events["control"]
    terrain = match_terrain(mode)
    control.prune(players, now)
    if pid not in control.movement:
        spawns = events["spawns"]
        tile = (lobby.team_spawn_tile(pid) if mode == GAME_MODE_FLAGDOWN
                else spawns[(player["spawn_index"] or 0) % len(spawns)])
        player["posX"], player["posY"] = tile[0] * 32, tile[1] * 32
        player["recent_spawn_points"] = [tile]
        control.movement[pid] = Movement(now)
    motion = control.movement[pid]
    # Never let dead or pre-respawn packets overwrite the server spawn.
    if player["hp"] <= 0 or parse_network_int(packet.get("hp", player["hp"]), 0, "hp") <= 0:
        motion.updated = now
        player["position_rejected"] = True
        return
    in_safe_base = _player_in_flagdown_base(pid, player, mode)
    if in_safe_base:
        player["hook_pull"] = None
        events["reverse"].until.pop(pid, None)
    else:
        hook_pull = player.get("hook_pull")
        if isinstance(hook_pull, dict):
            hook_owner_id = str(hook_pull.get("owner_id", ""))
            if _player_in_flagdown_base(
                hook_owner_id,
                players.get(hook_owner_id),
                mode,
            ):
                player["hook_pull"] = None
    reversed_input = events["reverse"].until.get(pid, 0) > now
    holes = () if in_safe_base else (
        event for event in events["weapon_effect_events"]
        if event["type"] == "blackhole_spawn" and event["owner_id"] != pid
        and now < event["created_at"] + BLACK_HOLE_DURATION_MS / 1000
    )
    settings = control.settings(pid)
    x, y, corrected = motion.validate(
        player, packet, terrain, now, settings["speed"] / 100,
        reversed_input, holes, skills_allowed=settings["skills"],
    )
    if mode == GAME_MODE_FLAGDOWN and intersects_enemy_flagdown_base(
        lobby.team_for(pid),
        x,
        y,
        72,
        72,
        32,
        *mode_map_dimensions(mode),
    ):
        player["position_rejected"] = True
        return
    player["posX"], player["posY"] = x, y
    player["position_rejected"] = corrected


def match_time_expired(mode, now):
    if mode == GAME_MODE_FLAGDOWN:
        series = match_events[mode]["flagdown_series"]
        if not series or series["phase"] != "active":
            return True
        return (now - series["round_started_at"]) * 1000 >= series["round_duration_ms"]
    start = lobby.started_at[mode]
    return mode == GAME_MODE_DEATHMATCH and start is not None and (now - start) * 1000 >= DEATHMATCH_DURATION_MS


def update_reverse_shots(mode, now, pid=None, request=None, previous=None):
    """player_lock 안에서만 호출합니다. 요청자는 연결의 ID로 고정합니다."""
    events = match_events[mode]
    reverse = events["reverse"]
    if not lobby.started[mode] or mode in completed_match_winner_ids:
        return
    if match_time_expired(mode, now):
        return
    # 첫 위치 동기화 전의 (0, 0) 임시 좌표는 판정에서 제외합니다.
    participants = lobby.match_player_ids[mode] & events["control"].movement.keys()
    if (
        request is not None
        and pid in participants
        and events["control"].settings(pid)["skills"]
        and not _player_in_flagdown_base(pid, players.get(pid), mode)
    ):
        reverse.launch(pid, players[pid], request, now)
    if reverse.shots or reverse.until:
        def reverse_is_friendly(owner_id, target_id):
            return (
                is_friendly_fire(mode, owner_id, target_id, lobby)
                or _flagdown_combat_is_protected(owner_id, target_id, mode)
            )

        reverse.advance(now, events["terrain"], players, participants,
                        reverse_is_friendly, previous)


def filter_new_skills(packet, player):
    """차단 중인 연결의 새 시전만 제외한다. 기존 투사체, 그랩 적중, 지뢰는 계속 처리한다."""
    for field in ("reverse_shot", "teleport", "hook_launch_requests", "mine_placement_requests",
                  "ward_damage_requests", "bomb_launches", "spectator_skill_events"):
        packet.pop(field, None)
    packet["shield_token"] = player["shield_token"]
    packet["stealth_token"] = player["stealth_token"]
    packet["stealth"] = player["stealth"] and packet.get("stealth", True)
    if "wards" in packet:
        requested = packet["wards"] if isinstance(packet["wards"], list) else []
        packet["wards"] = [ward for ward in player["wards"] if list(ward) in requested]
    else:
        packet["wards"] = player["wards"]
    supplies = packet.get("supply_spawn_requests", [])
    packet["supply_spawn_requests"] = [
        drop for drop in supplies if isinstance(drop, dict)
        and drop.get("source") != "flare" and drop.get("type") not in ("flare_ammo", "flare_skill")
    ] if isinstance(supplies, list) else []
    bullets = packet.get("bullets", [])
    packet["bullets"] = [
        bullet for bullet in bullets if isinstance(bullet, dict)
        and bullet.get("weapon_id") != "spirit_trial" and not bullet.get("stun_ms")
    ] if isinstance(bullets, list) else []


def admit_bombs(events, pid, packet, now):
    """시전 때 승인한 폭탄만 이후 한 번의 폭발 패킷에서 여러 대상에게 피해를 준다."""
    armed = events["armed_bombs"]
    launches = packet.get("bomb_launches")
    if isinstance(launches, list) and players[pid]["hp"] > 0 and players[pid]["stunned_until"] <= now:
        for launch in launches[:2]:
            if not isinstance(launch, dict):
                continue
            skill, token = launch.get("skill"), launch.get("id")
            if skill in ("자폭", "폭탄받아라!") and type(token) is int and 0 < token < 2**53:
                armed[pid, skill] = (token, now + 5)
    detonations = {}
    hits = packet.get("hit_events")
    if isinstance(hits, list):
        for hit in hits:
            if not isinstance(hit, dict):
                continue
            skill = hit.get("skill_source")
            if skill not in ("자폭", "폭탄받아라!") or type(hit.get("bomb_id")) is not int:
                continue
            key = (pid, skill)
            if key in armed and armed[key][0] == hit["bomb_id"] and armed[key][1] > now:
                detonations[skill] = armed.pop(key)[0]
    return detonations


def claim_bullet_hit(bullet):
    # Both the shooter token and the receiver event ID reference this record.
    if bullet is None:
        return True
    with player_lock:
        if bullet.get("hit"):
            return False
        bullet["hit"] = True
        return True


def attack_damage(weapon_id, bullet, skill, self_hit):
    """클라이언트가 보낸 피해량과 배율은 사용하지 않는다."""
    if skill == "지뢰":
        return MINE_DAMAGE
    if skill == "폭탄받아라!":
        return BOMB_DAMAGE
    if skill == "자폭":
        return PLAYER_MAX_HP + SHIELD_HP if self_hit else SUICIDE_DAMAGE
    if bullet and bullet["stun_ms"]:
        return DEFAULT_BULLET_DAMAGE
    if weapon_id == "blackhole_generator" and not bullet:
        return BLACK_HOLE_DAMAGE
    return int(WEAPONS[weapon_id].damage)


def outgoing_damage(events, attacker, target, damage):
    """보호막/체력 차감 전에 공격자에게 지정된 관리자 배율을 한 번만 적용한다."""
    with player_lock:
        return events["control"].outgoing_damage(attacker, target, damage)


def admin_request(session, pid, packet, ip, secure):
    if not secure:
        return "disabled"
    if not session.accept(packet):
        return "duplicate"
    action = packet.get("action")
    if action == "login":
        if packet.get("version") != protocol.ADMIN_VERSION:
            return "update_required"
        # Hashing is intentionally outside the shared gameplay lock.
        result = auth.verify(ip, packet.get("code"), secure)
        if result in ("authenticated", "super_authenticated"):
            with player_lock:
                admin_access.login(session, pid, result == "super_authenticated")
        print(f"[관리자] {pid} login {result}")
        return result
    with player_lock:
        mode = lobby.mode_for(pid)
        now = time.monotonic()
        finished = True
        if mode is not None:
            if packet.get("action") == "skip_phase" and mode == GAME_MODE_FLAGDOWN:
                # 플래그다운 스킵은 선택·공개·라운드·결과 단계에서 허용합니다.
                current_series = match_events[mode].get("flagdown_series")
                finished = mode in completed_match_winner_ids or not current_series or current_series.get("phase") == "complete"
            elif packet.get("action") == "skip_phase" and mode == GAME_MODE_DEATHMATCH:
                # 데스매치는 시간이 다 되어도 결과 계산 전이면 종료 단계 스킵을 허용합니다.
                finished = mode in completed_match_winner_ids or not lobby.started.get(mode)
            else:
                finished = mode in completed_match_winner_ids or match_time_expired(mode, now)
        controls = {key: events["control"] for key, events in match_events.items()}
        result = admin_access.request(session, pid, packet, controls, mode, lobby, players, now, finished)
        if result == "skip_phase":
            # 관리자 권한 검증이 끝난 요청만 현재 경기 단계 전환 함수로 전달합니다.
            result = skip_game_phase(mode, now)
    if result in ("applied", "reset"):
        changes = packet["changes"] if result == "applied" else "기본값"
        print(f"[관리자] {pid} {result} 대상={packet['targets']} 설정={changes}")
    else:
        print(f"[관리자] {pid} {result}")
    return result


def select_respawn_spawn(mode, player_id, spawn_tiles, match_player_ids, players, lobby):
    """Choose the player's fixed team slot or the safest deathmatch spawn."""
    if mode == GAME_MODE_FLAGDOWN:
        return lobby.team_spawn_tile(player_id)

    if mode == GAME_MODE_DEATHMATCH:
        enemy_positions = [
            (other_player["posX"] / 32, other_player["posY"] / 32)
            for active_id in match_player_ids
            if active_id != player_id
            and (other_player := players.get(active_id)) is not None
            and other_player["hp"] > 0
        ]
        player = players.get(player_id, {})
        return choose_respawn(
            spawn_tiles,
            enemy_positions,
            safe_radius=DEATHMATCH_RESPAWN_SAFE_DISTANCE_TILES,
            recent_spawns=player.get("recent_spawn_points", ()),
            weighted=True,
        )

    return random.choice(spawn_tiles) if spawn_tiles else None


def choose_respawn(
    spawn_points,
    enemies,
    safe_radius=DEATHMATCH_RESPAWN_SAFE_DISTANCE_TILES,
    recent_spawns=(),
    weighted=False,
):
    """Choose a safe spawn, preferring locations not used in recent respawns."""
    if safe_radius <= 0:
        raise ValueError("safe_radius must be positive")
    radius_squared = safe_radius ** 2
    candidates = [
        point
        for point in spawn_points
        if all(
            (point[0] - enemy[0]) ** 2 + (point[1] - enemy[1]) ** 2
            >= radius_squared
            for enemy in enemies
        )
    ]
    if not candidates:
        return None

    recent = set(recent_spawns)
    fresh_candidates = [point for point in candidates if point not in recent]
    pool = fresh_candidates or candidates
    if not weighted or not enemies:
        return random.choice(pool)

    weights = [
        min(math.dist(point, enemy) for enemy in enemies)
        for point in pool
    ]
    return random.choices(pool, weights=weights, k=1)[0]


def is_friendly_fire(mode, attacker_id, target_id, lobby):
    return (
        mode == GAME_MODE_FLAGDOWN
        and attacker_id != target_id
        and lobby.team_for(attacker_id) == lobby.team_for(target_id)
    )


def _achievement_active(events, mode, pid, now):
    return (
        mode in (GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN)
        and match_events[mode] is events and lobby.started[mode]
        and mode not in completed_match_winner_ids
        and pid in lobby.match_player_ids[mode] and pid in players
        and not match_time_expired(mode, now)
    )


def _achievement_combat(events, mode, attacker, target, now):
    return (
        _achievement_active(events, mode, attacker, now)
        and target in lobby.match_player_ids[mode] and target in players
        and not is_friendly_fire(mode, attacker, target, lobby)
    )


def _append_damage_event(events, mode, event, *, skill=None):
    """실제 피해가 발생한 순간의 방향만 기록하고 공격자 좌표는 전송하지 않습니다."""
    attacker_id = event.get("attacker_id")
    target_id = event.get("target_id")
    if (attacker_id and target_id and attacker_id != target_id
            and (event.get("damage", 0) > 0 or event.get("shield_damage", 0) > 0)
            and not is_friendly_fire(mode, attacker_id, target_id, lobby)):
        sector = damage_sector(players.get(target_id), players.get(attacker_id))
        if sector is not None:
            event["damage_direction"] = sector
    event["event_id"] = events["next_damage_event_id"]
    events["damage_events"].append(event)
    events["next_damage_event_id"] += 1
    if achievement_store:
        with player_lock:
            if _achievement_combat(events, mode, attacker_id, target_id, event["created_at"]):
                events["achievements"].damage(event, skill, players[target_id]["hp"])


def get_last_match_player(mode, match_started, active_match_player_ids):
    if mode == GAME_MODE_DEBUG or not match_started or len(active_match_player_ids) != 1:
        return None
    return next(iter(active_match_player_ids))


_EVENT_STREAMS = (
    ("bullets", "bullet_events", "next_bullet_event_id"),
    ("spectator_skill_events", "spectator_skill_events", "next_spectator_skill_event_id"),
    ("weapon_effect_events", "weapon_effect_events", "next_weapon_effect_event_id"),
)


def _start_event_streams(events, player_id):
    # 입장 전에 발생한 이벤트는 보내지 않습니다.
    events["sent_event_ids"][player_id] = {
        name: events[counter] - 1 for name, _, counter in _EVENT_STREAMS
    }


def _with_age(event, now):
    return {**event, "age_ms": max(0, round((now - event["created_at"]) * 1000))}


def _pending_events(events, viewer, visible_ids, now):
    """마지막으로 보낸 이벤트까지만 역순 탐색하고 전송 순서를 복구합니다."""
    cursors = events["sent_event_ids"]
    sent = cursors.setdefault(viewer, {})
    pending = {}
    for name, field, _ in _EVENT_STREAMS:
        last_id = sent.get(name, 0)
        batch = []
        for event in reversed(events[field]):
            if event["event_id"] <= last_id:
                break
            batch.append(_with_age(event, now))
        if batch:
            sent[name] = batch[0]["event_id"]
            batch.reverse()
        pending[name] = batch

    # 느린 관전자도 받아야 하므로 모든 참가자에게 보낸 총알만 폐기합니다.
    bullets = events["bullet_events"]
    if bullets and visible_ids:
        delivered = min(cursors.get(pid, {}).get("bullets", 0) for pid in visible_ids)
        while bullets and bullets[0]["event_id"] <= delivered:
            bullets.popleft()
    return pending


def _round_snapshot(series, now, player_count, spectator):
    elapsed = (
        max(0, round((now - series["round_started_at"]) * 1000))
        if series["phase"] == "active" else 0
    )
    data = {
        "flagdown_series_id": series.get("series_id"),
        "flagdown_round_number": series["round_number"],
        "flagdown_phase": series["phase"],
        "flagdown_pick_reveal_remaining_ms": flagdown_pick_reveal_remaining_ms(series, now),
        "flagdown_remaining_ms": max(0, series["round_duration_ms"] - elapsed),
        "flagdown_round_wins": dict(series["round_wins"]),
        "flagdown_round_result": dict(series.get("round_result", {})),
        "flagdown_skill_loadouts": {
            str(pid): dict(loadout) for pid, loadout in series["skill_loadouts"].items()
        },
        "flagdown_pick_ready_count": len(series["pick_ready_players"]),
        "flagdown_pick_player_count": player_count,
    }
    if spectator:
        data["flagdown_result_ready_count"] = len(series["result_ready_players"])
    else:
        data.update(
            flagdown_round_elapsed_ms=elapsed,
            flagdown_round_duration_ms=series["round_duration_ms"],
            flagdown_round_results=list(series["round_results"]),
        )
    return data


def _game_events(events, now, sent, viewer):
    data = {
        "destroyed_treasures": list(events["destroyed_treasures"]),
        "destroyed_furniture": list(events["destroyed_furniture"]),
        "rune_alerts": [
            (x, y, max(0, round((expires - now) * 1000)))
            for x, y, expires in events["rune_alerts"]
        ],
        "supply_drops": [
            {
                **drop,
                "warning_remaining_ms": max(0, round((drop["warning_until"] - now) * 1000)),
                "expires_remaining_ms": max(0, round((drop["expires_at"] - now) * 1000)),
            }
            for drop in events["supply_drops"].values()
        ],
    }
    # 관전 중에는 아래 기록을 소비하지 않습니다. 복귀 시 마지막으로 본 이벤트부터 이어집니다.
    for field in ("kill_events", "damage_events", "supply_collection_events",
                  "bush_leaf_events", "mine_blast_events"):
        history = list(events[field])
        if sent is not None and history:
            # 지뢰는 설치 순서와 폭발 순서가 다르므로 ID의 크기가 아닌 위치로 구분합니다.
            key = "mine_id" if field == "mine_blast_events" else "event_id"
            last_id = sent.get(field)
            sent[field] = history[-1][key]
            for index in range(len(history) - 1, -1, -1):
                if history[index][key] == last_id:
                    history = history[index + 1:]
                    break
        if field in ("kill_events", "damage_events"):
            history = [_with_age(event, now) for event in history]
        if field == "damage_events":
            # _with_age가 만든 수신자별 복사본에서만 방향을 제거합니다.
            for event in history:
                if event.get("target_id") != viewer:
                    event.pop("damage_direction", None)
        data[field] = history
    return data


def _game_player_snapshot(player, pid, events, mode, now):
    player["ward_hp"] = [
        player.get("ward_health", {}).get(f"{round(x)}:{round(y)}", WARD_HP)
        for x, y in player.get("wards", ())
    ]
    respawn_at = player.get("deathmatch_respawn_at")
    player["respawn_ms_remaining"] = (
        max(0, round((respawn_at - now) * 1000)) if respawn_at is not None else 0
    )
    mark = events["scythe_marks"].get(pid)
    if mark and mark["expires_at"] <= now:
        events["scythe_marks"].pop(pid, None)
        mark = None
    player["scythe_mark_ms_remaining"] = (
        max(0, round((mark["expires_at"] - now) * 1000)) if mark else 0
    )
    pull = player.get("hook_pull")
    if isinstance(pull, dict):
        owner_id = str(pull.get("owner_id"))
        owner = players.get(owner_id)
        expires = pull.get("expires_at", 0)
        if (owner and owner.get("hp", 0) > 0 and player["hp"] > 0
                and lobby.mode_for(owner_id) == mode and expires > now
                and not _flagdown_combat_is_protected(owner_id, pid, mode)):
            player["hook_pull"] = {
                "owner_id": pull.get("owner_id"),
                "owner_x": owner.get("posX", 0),
                "owner_y": owner.get("posY", 0),
                "remaining_ms": max(0, round((expires - now) * 1000)),
            }
        else:
            player.pop("hook_pull", None)
    shield_expires = player.pop("shield_expires_at", 0.0)
    player["shield_token"] = player.get("shield_token", 0)
    player["shield_remaining_ms"] = (
        max(0, round((shield_expires - now) * 1000)) if player.get("shield_hp", 0) > 0 else 0
    )


def _match_snapshot(mode, events, viewer, session, lobby_state, now, *, spectator, compact):
    """player_lock 안에서 상태를 고정하고 JSON 인코딩과 소켓 전송은 잠금 밖에서 합니다."""
    visible_ids = lobby.visible_player_ids(viewer)
    match_ids = lobby.match_player_ids[mode]
    winners = list(completed_match_winner_ids.get(mode, ()))
    scores = (
        dict(events["kill_scores"]) if spectator
        else {pid: events["kill_scores"].get(pid, 0) for pid in match_ids}
    )
    elapsed = lobby_state.get("elapsed_ms", 0)
    shared = _pending_events(events, viewer, visible_ids, now)
    shared.update(
        linked_clones=serialize_linked_clones(events["linked_clones"], now),
        active_mines=serialize_mines(events, now),
        winner_id=winners[0] if len(winners) == 1 else None,
        winner_ids=winners,
        match_draw=mode == GAME_MODE_FLAGDOWN and mode in completed_match_winner_ids and not winners,
        kill_scores=scores,
        match_elapsed_ms=elapsed,
        zone_elapsed_ms=elapsed,
        weather=lobby_state.get("weather"),
        flagdown_progress=dict(events["flagdown_progress"]),
        flagdown_remaining_ms=max(0, FLAGDOWN_DURATION_MS - elapsed),
    )
    if spectator:
        shared["mine_blast_events"] = list(events["mine_blast_events"])
    else:
        sent = events["sent_event_ids"][viewer] if compact else None
        shared.update(_game_events(events, now, sent, viewer))
    series = events.get("flagdown_series") if mode == GAME_MODE_FLAGDOWN else None
    if series is not None:
        count = len(set(match_ids) & visible_ids & players.keys())
        shared.update(_round_snapshot(series, now, count, spectator))
    elif not spectator:
        shared.update(
            flagdown_round_number=1, flagdown_phase="active",
            flagdown_round_elapsed_ms=0, flagdown_round_duration_ms=FLAGDOWN_DURATION_MS,
        )

    snapshot = {}
    for pid in visible_ids:
        if pid not in players:
            continue
        # 좌표 튜플과 발급된 보상은 변경하지 않으므로 가변 컨테이너만 복사합니다.
        player = players[pid].copy()
        for field in (
            "wards", "ward_health", "recent_spawn_points", "flagdown_awarded_skills",
            "status_effects", "hook_pull",
        ):
            value = player.get(field)
            if value is not None:
                player[field] = value.copy()
        player.pop("bullets", None)
        if not spectator:
            player.pop("rune_alerts", None)
            _game_player_snapshot(player, pid, events, mode, now)
        player["flagdown_skill_rewards"] = (
            list(player.get("flagdown_skill_rewards", ())) if pid == viewer and not spectator else []
        )
        player["mine_ack_id"] = player.get("mine_ack_id", 0) if pid == viewer else 0
        player["melee_attack_ms_remaining"] = max(
            0, round((player.get("melee_attack_until", 0.0) - now) * 1000)
        )
        player["walk_animation_elapsed_ms"] = (
            max(0, round((now - player.get("walk_animation_started_at", now)) * 1000))
            if player.get("is_moving") else 0
        )
        player["hidden"] = player["hp"] <= 0
        player["stun_ms_remaining"] = (
            0 if player["hidden"] else max(0, round((player.get("stunned_until", 0.0) - now) * 1000))
        )
        player["kill_count"] = scores.get(pid, 0)
        player["team_id"] = lobby.team_for(pid)
        player["team_spawn_index"] = lobby.team_spawn_index(pid)
        if series is not None:
            player["flagdown_round_used_skills"] = sorted(series["used_skills"].get(pid, ()))
            selection = flagdown_skill_selection_snapshot(series, pid)
            player["flagdown_skill_selection"] = selection
            player["flagdown_banned_skills"] = selection["excluded_skills"]
            player["skill_loadout"] = selection["loadout"]
        snapshot[pid] = player

    mark_hawk_eye_target(snapshot, viewer, match_terrain(mode), now)
    control = events["control"]
    if spectator and viewer in snapshot:
        update_reverse_shots(mode, now)
        control.prune(players, now)
    events["reverse"].write_snapshot(snapshot, viewer, now)
    if viewer in snapshot:
        snapshot[viewer]["control"] = admin_access.snapshot(
            control, session, viewer, now, mode, lobby, players
        )
    if compact:
        return {"type": "match_snapshot", "shared": shared, "players": snapshot}
    # 기존 클라이언트는 각 플레이어 항목에서 공통 필드를 읽습니다.
    for player in snapshot.values():
        player.update(shared)
    return snapshot


def _deliver_achievements(events, viewer, snapshot):
    # Keep disk access outside player_lock, including on the final result packet.
    if achievement_store:
        member = events["achievements"].members.get(viewer)
        achievement_store.deliver(member, snapshot.get("players", snapshot).get(viewer))


def _finish_result_delivery(mode, player_id):
    with player_lock:
        pending_ids = result_pending_player_ids.get(mode, set())
        pending_ids.discard(player_id)
        if not pending_ids:
            lobby.finish_match(mode)
            completed_match_winner_ids.pop(mode, None)
            result_pending_player_ids.pop(mode, None)
            reset_match_events(mode)


def handle_client(conn, player_id):
    session = Session()
    try:
        ip = conn.getpeername()[0]
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if tls_context:
            conn.settimeout(5)
            conn = tls_context.wrap_socket(conn, server_side=True)
        conn.settimeout(None)
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        conn = FramedSocket(conn)
        conn.send(protocol.dumps({
            "init_id": player_id, "seed": SERVER_SEED,
            "admin_available": auth.enabled and conn.secure,
            "admin_version": protocol.ADMIN_VERSION,
            "achievements": achievement_store is not None,
        }))
    except OSError as error:
        print(f"[접속 초기화 실패] {player_id}: {type(error).__name__} {error}")
        conn.close()
        update_player_count(-1)
        return
    initial_player = {
        "posX": 0,
        "posY": 0,
        "angle": 0.0,
        "hp": PLAYER_MAX_HP,
        "name": f"유저_{player_id}",
        "weapon_id": DEFAULT_WEAPON_ID,
        "melee_attack_weapon_id": None,
        "melee_attack_until": 0.0,
        "melee_attack_ms_remaining": 0,
        "is_moving": False,
        "facing_left": False,
        "walk_animation_started_at": 0.0,
        "weapon_name": WEAPONS[DEFAULT_WEAPON_ID].name,
        "third_weapon_id": None,
        "magazine_ammo": WEAPONS[DEFAULT_WEAPON_ID].magazine_size,
        "reserve_ammo": WEAPONS[DEFAULT_WEAPON_ID].reserve_ammo,
        "stealth": False,
        "hawk_vision_until": 0.0,
        "in_bush": False,
        "last_bush_leaf_token": 0,
        "last_bush_leaf_at": 0.0,
        "stealth_token": 0,
        "stealth_until": 0.0,
        "wards": [],
        "ward_health": {},
        "heal_token": 0,
        "last_heal_at": 0.0,
        "shield_active": False,
        "shield_hp": 0,
        "shield_token": 0,
        "shield_expires_at": 0.0,
        "rune_alerts": [],
        "stunned_until": 0.0,
        "plasma_charge_until": 0.0,
        "zone_outside_since": None,
        "zone_damage_credit": 0.0,
        "zone_last_tick": time.monotonic(),
        "bullets": [],
        "deathmatch_respawn_at": None,
        "spawn_index": None,
        "spawn_tiles": [],
        "recent_spawn_points": [],
        "kill_count": 0,
        "death_count": 0,
        "flagdown_skill_rewards": [],
        "flagdown_awarded_skills": [],
        "next_flagdown_skill_reward_id": 1,
        "next_flagdown_skill_reward_ms": FLAGDOWN_SKILL_REWARD_INTERVAL_MS,
        "last_mine_request_id": 0,
        "mine_ack_id": 0,
        "grab_hook_cooldown_until": 0.0,
        "active_grab_hook_id": None,
        "hook_pull": None,
    }
    with player_lock:
        players[player_id] = initial_player

    try:
        while True:
            # 2. 클라이언트가 보낸 데이터(posX, posY, angle) 수신
            data = conn.recv(NETWORK_BUFFER_SIZE)
            if not data:
                break

            client_data = protocol.loads(data)
            if client_data.get("type") == "achievements":
                key = profile_key(client_data.get("profile"))
                response = {"type": "achievements"}
                if achievement_store and key:
                    achievement_store.flush()
                    response.update(achievement_store.snapshot(key, client_data.get("revision")))
                conn.sendall(protocol.dumps(response))
                continue

            if client_data.get("type") == "admin":
                result = admin_request(session, player_id, client_data, ip, conn.secure)
                if achievement_store and result == "phase_skipped":
                    achievement_store.flush()
                del client_data, data
                conn.sendall(protocol.dumps({"type": "admin", "result": result,
                                             "revision": admin_access.revision}))
                continue

            if client_data.get("type") == "spectator_snapshot":
                with player_lock:
                    snapshot_now = time.monotonic()
                    mode = lobby.mode_for(player_id)
                    if mode is None:
                        snapshot = lobby.status(player_id)
                    else:
                        events = match_events[mode]
                        flagdown_series = None
                        if mode == GAME_MODE_FLAGDOWN and lobby.started[mode]:
                            if events.get("flagdown_series") is None:
                                events["flagdown_series"] = new_flagdown_series(
                                    snapshot_now,
                                    lobby.match_player_ids[mode],
                                )
                            flagdown_series = events["flagdown_series"]
                            # 같은 시리즈에서 클라이언트가 저장한 밴 목록을 서버 상태에 합칩니다.
                            merge_flagdown_local_skill_bans(
                                flagdown_series,
                                player_id,
                                client_data.get("flagdown_skill_bans"),
                            )
                            active_ids = (
                                set(lobby.match_player_ids[mode])
                                & lobby.active_player_ids(mode)
                                & players.keys()
                            )
                            last_player = get_last_match_player(mode, True, active_ids)
                            if last_player is not None and mode not in completed_match_winner_ids:
                                completed_match_winner_ids[mode] = [last_player]
                                result_pending_player_ids[mode] = {last_player}
                                flagdown_series["phase"] = "complete"
                            if (
                                flagdown_series["phase"] == "reveal"
                                and flagdown_pick_reveal_remaining_ms(
                                    flagdown_series,
                                    time.monotonic(),
                                ) == 0
                            ):
                                reset_flagdown_round(
                                    events,
                                    flagdown_series,
                                    time.monotonic(),
                                )
                            if (
                                flagdown_series["phase"] == "result"
                                and client_data.get("flagdown_continue") is True
                            ):
                                flagdown_series["result_ready_players"].add(player_id)
                                if active_ids.issubset(
                                    flagdown_series["result_ready_players"]
                                ):
                                    begin_next_flagdown_pick(
                                        flagdown_series,
                                        time.monotonic(),
                                    )
                            if flagdown_series["phase"] == "pick":
                                selection_payload = client_data.get(
                                    "flagdown_skill_selection"
                                )
                                if isinstance(selection_payload, dict):
                                    # 초기화 요청을 먼저 반영한 뒤 서버 밴 목록 기준으로 선택값을 검증합니다.
                                    apply_flagdown_skill_selection(
                                        flagdown_series,
                                        player_id,
                                        selection_payload,
                                    )
                                else:
                                    raw_loadout = client_data.get("skill_loadout")
                                    if isinstance(raw_loadout, dict):
                                        flagdown_series["skill_loadouts"][player_id] = (
                                            accept_flagdown_skill_loadout(
                                                raw_loadout,
                                                flagdown_series["banned_skills"].get(
                                                    player_id, set()
                                                ),
                                            )
                                        )
                                pick_expired = expire_flagdown_pick(
                                    flagdown_series,
                                    active_ids,
                                    snapshot_now,
                                )
                                if (
                                    not pick_expired
                                    and client_data.get("flagdown_pick_ready") is True
                                ):
                                    loadout = flagdown_series["skill_loadouts"].get(
                                        player_id, {}
                                    )
                                    available_count = len(
                                        set(FLAGDOWN_SKILL_NAMES)
                                        - flagdown_series["banned_skills"].get(
                                            player_id, set()
                                        )
                                    )
                                    if len(loadout) >= min(3, available_count):
                                        flagdown_series[
                                            "pick_ready_players"
                                        ].add(player_id)
                                    else:
                                        flagdown_series[
                                            "pick_ready_players"
                                        ].discard(player_id)
                                elif not pick_expired:
                                    flagdown_series[
                                        "pick_ready_players"
                                    ].discard(player_id)
                                if (
                                    not pick_expired
                                    and active_ids
                                    and active_ids.issubset(
                                        flagdown_series["pick_ready_players"]
                                    )
                                ):
                                    if flagdown_series["round_number"] == 1:
                                        reset_flagdown_round(
                                            events,
                                            flagdown_series,
                                            time.monotonic(),
                                        )
                                    else:
                                        begin_flagdown_pick_reveal(
                                            flagdown_series,
                                            time.monotonic(),
                                        )
                        snapshot = _match_snapshot(
                            mode, events, player_id, session, lobby.match_status(mode),
                            time.monotonic(), spectator=True,
                            compact=client_data.get("shared_snapshot") is True,
                        )
                    completed = mode in completed_match_winner_ids
                if mode is not None:
                    _deliver_achievements(events, player_id, snapshot)
                conn.sendall(protocol.dumps(snapshot))
                if completed:
                    _finish_result_delivery(mode, player_id)
                continue

            if client_data.get("type") == "lobby_join":
                with player_lock:
                    cancelled_mode = cancelled_match_notices.pop(player_id, None)
                if cancelled_mode is not None:
                    conn.sendall(protocol.dumps({"type": "match_cancelled", "mode": cancelled_mode}))
                    continue
                with player_lock:
                    requested_mode = client_data.get("mode")
                    if client_data.get("debug_enabled", False):
                        requested_mode = GAME_MODE_DEBUG
                    if not is_game_mode_registered(requested_mode):
                        requested_mode = GAME_MODE_NORMAL
                    previous_mode = lobby.mode_for(player_id)
                    requested_name = str(client_data.get("name", "")).strip()
                    accepted = lobby.join(
                        player_id,
                        requested_mode,
                        debug_enabled=bool(client_data.get("debug_enabled", False)),
                        player_name=requested_name,
                    )
                    if accepted:
                        _start_event_streams(match_events[requested_mode], player_id)
                        player = players[player_id]
                        player["name"] = (
                            requested_name or f"유저_{player_id}"
                        )[:16]
                        if previous_mode is not None and previous_mode != requested_mode:
                            match_events[previous_mode]["achievements"].members.pop(player_id, None)
                            match_events[previous_mode]["sent_event_ids"].pop(player_id, None)
                            match_events[previous_mode]["control"].leave(player_id)
                            match_events[previous_mode]["reverse"].leave(player_id)
                        if previous_mode != requested_mode:
                            player.update({
                                "hp": PLAYER_MAX_HP,
                                "weapon_id": DEFAULT_WEAPON_ID,
                                "melee_attack_weapon_id": None,
                                "melee_attack_until": 0.0,
                                "melee_attack_ms_remaining": 0,
                                "is_moving": False,
                                "facing_left": False,
                                "walk_animation_started_at": 0.0,
                                "weapon_name": WEAPONS[DEFAULT_WEAPON_ID].name,
                                "third_weapon_id": None,
                                "magazine_ammo": WEAPONS[DEFAULT_WEAPON_ID].magazine_size,
                                "reserve_ammo": WEAPONS[DEFAULT_WEAPON_ID].reserve_ammo,
                                "stealth": False,
                                "hawk_vision_until": 0.0,
                                "in_bush": False,
                                "last_bush_leaf_token": 0,
                                "last_bush_leaf_at": 0.0,
                                "stealth_token": 0,
                                "stealth_until": 0.0,
                                "wards": [],
                                "heal_token": 0,
                                "shield_active": False,
                                "shield_hp": 0,
                                "shield_token": 0,
                                "shield_expires_at": 0.0,
                                "rune_alerts": [],
                                "stunned_until": 0.0,
                                "plasma_charge_until": 0.0,
                                "zone_outside_since": None,
                                "zone_damage_credit": 0.0,
                                "zone_last_tick": time.monotonic(),
                                "bullets": [],
                                "deathmatch_respawn_at": None,
                                "recent_spawn_points": [],
                                "kill_count": 0,
                                "death_count": 0,
                                "flagdown_skill_rewards": [],
                                "flagdown_awarded_skills": [],
                                "next_flagdown_skill_reward_id": 1,
                                "next_flagdown_skill_reward_ms": FLAGDOWN_SKILL_REWARD_INTERVAL_MS,
                                "grab_hook_cooldown_until": 0.0,
                                "active_grab_hook_id": None,
                                "hook_pull": None,
                            })
                        if requested_mode in (GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN):
                            match_terrain(requested_mode)
                            spawn_candidates = match_events[requested_mode]["spawns"]
                            if not spawn_candidates:
                                accepted = False
                                lobby.leave(player_id)
                            else:
                                if previous_mode != requested_mode:
                                    player["spawn_index"] = None
                                player["spawn_tiles"] = spawn_candidates
                                if requested_mode == GAME_MODE_DEATHMATCH:
                                    occupied_indices = {
                                        players[active_id].get("spawn_index")
                                        for active_id in lobby.active_player_ids(requested_mode)
                                        if active_id != player_id and active_id in players
                                    }
                                    spawn_index = player.get("spawn_index")
                                    if (
                                        spawn_index is None
                                        or spawn_index >= len(spawn_candidates)
                                        or spawn_index in occupied_indices
                                    ):
                                        available_indices = [
                                            index for index in range(len(spawn_candidates))
                                            if index not in occupied_indices
                                        ]
                                        if not available_indices:
                                            accepted = False
                                            lobby.leave(player_id)
                                        else:
                                            player["spawn_index"] = random.choice(available_indices)
                    if accepted and client_data.get("ready_on_join", False):
                        accepted = lobby.set_ready(player_id, True)
                    lobby_status = lobby.status(player_id, mode=requested_mode)
                    lobby_status["accepted"] = accepted
                    if accepted:
                        if previous_mode != requested_mode:
                            match_events[requested_mode]["achievements"].join(
                                player_id, client_data.get("achievement_profile"), player["name"]
                            )
                        if requested_mode == GAME_MODE_DEATHMATCH:
                            lobby_status["spawn_index"] = players[player_id]["spawn_index"]
                        elif requested_mode == GAME_MODE_FLAGDOWN:
                            lobby_status["team_id"] = lobby.team_for(player_id)
                            lobby_status["team_spawn_index"] = lobby.team_spawn_index(player_id)
                            spawn_tile = lobby.team_spawn_tile(player_id)
                            lobby_status["spawn_tile"] = spawn_tile
                            lobby_status["spawn_index"] = (
                                spawn_candidates.index(spawn_tile)
                                if spawn_tile in spawn_candidates
                                else None
                            )
                        else:
                            lobby_status["spawn_index"] = sorted(
                                lobby.active_player_ids(requested_mode)
                            ).index(player_id)
                    elif requested_mode in completed_match_winner_ids:
                        # 다른 참가자가 아직 결과를 받는 중이면 다음 로비가 열릴 때까지 기다립니다.
                        lobby_status = {
                            "type": "lobby_status", "mode": requested_mode, "accepted": False,
                            "message": "이전 경기 결과를 전송 중입니다. 잠시 후 대기실에 입장합니다.",
                        }
                    else:
                        lobby_status["message"] = (
                            "게임이 진행 중이라 참가할 수 없습니다."
                            if lobby.started[requested_mode]
                            or lobby.start_at[requested_mode] is not None
                            else (
                                "안전한 스폰 위치를 확보하지 못했습니다."
                                if requested_mode in (GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN)
                                else f"로비가 가득 찼습니다. 최대 {MAX_PLAYERS}명까지 참가할 수 있습니다."
                            )
                        )
                conn.sendall(protocol.dumps(lobby_status))
                continue

            if client_data.get("type") == "lobby_leave":
                with player_lock:
                    mode = lobby.mode_for(player_id)
                    if mode is not None:
                        match_events[mode]["achievements"].members.pop(player_id, None)
                        match_events[mode]["sent_event_ids"].pop(player_id, None)
                        match_events[mode]["control"].leave(player_id)
                        match_events[mode]["reverse"].leave(player_id)
                    if (
                        mode is not None
                        and lobby.started[mode]
                        and player_id in lobby.match_player_ids[mode]
                        and mode != GAME_MODE_DEBUG
                    ):
                        if mode in completed_match_winner_ids:
                            lobby.leave(player_id)
                            pending_ids = result_pending_player_ids.get(mode)
                            if pending_ids is not None:
                                pending_ids.discard(player_id)
                                if not pending_ids:
                                    lobby.finish_match(mode)
                                    completed_match_winner_ids.pop(mode, None)
                                    result_pending_player_ids.pop(mode, None)
                                    reset_match_events(mode)
                            response = {"type": "match_result_complete", "mode": mode}
                        else:
                            players[player_id]["hp"] = 0
                            players[player_id]["deathmatch_respawn_at"] = None
                            lobby.leave(player_id)
                            response = {"type": "match_defeat", "mode": mode}
                    else:
                        # 경기 결과가 전송되면서 이미 퇴장 처리된 경우에도 연결을 유지합니다.
                        if mode is not None:
                            lobby.leave(player_id)
                        response = {"type": "lobby_left", "mode": mode}
                    for pending_mode, pending_ids in tuple(result_pending_player_ids.items()):
                        pending_ids.discard(player_id)
                        if not pending_ids and pending_mode in completed_match_winner_ids:
                            lobby.finish_match(pending_mode)
                            completed_match_winner_ids.pop(pending_mode, None)
                            result_pending_player_ids.pop(pending_mode, None)
                            reset_match_events(pending_mode)
                    if mode is not None and not lobby.active_player_ids(mode):
                        completed_match_winner_ids.pop(mode, None)
                        result_pending_player_ids.pop(mode, None)
                        reset_match_events(mode)
                conn.sendall(protocol.dumps(response))
                continue

            if client_data.get("type") == "lobby_ready":
                with player_lock:
                    ready = bool(client_data.get("ready", False))
                    accepted = lobby.set_ready(player_id, ready)
                    lobby_status = lobby.status(player_id)
                    lobby_status["accepted"] = accepted
                    if not accepted:
                        lobby_status["message"] = "로비에 참여하지 않은 플레이어입니다."
                conn.sendall(protocol.dumps(lobby_status))
                continue

            if client_data.get("type") in ("lobby_map_vote", "lobby_team"):
                with player_lock:
                    if client_data.get("type") == "lobby_map_vote":
                        accepted = lobby.vote_map(player_id, client_data.get("map_id"))
                    else:
                        accepted = lobby.set_team(player_id, client_data.get("team_id"))
                    lobby_status = lobby.status(player_id)
                    lobby_status["accepted"] = accepted
                    if not accepted:
                        lobby_status["message"] = (
                            "방장만 전장을 선택할 수 있습니다."
                            if client_data.get("type") == "lobby_map_vote"
                            else "팀 변경을 적용할 수 없습니다."
                        )
                conn.sendall(protocol.dumps(lobby_status))
                continue

            with player_lock:
                mode = lobby.mode_for(player_id)
                if mode is None:
                    cancelled_mode = cancelled_match_notices.pop(player_id, None)
                else:
                    events = match_events[mode]
                    if mode == GAME_MODE_FLAGDOWN and lobby.started[mode]:
                        if events.get("flagdown_series") is None:
                            events["flagdown_series"] = new_flagdown_series(
                                time.monotonic(),
                                lobby.match_player_ids[mode],
                            )
                        flagdown_series = events["flagdown_series"]
                    else:
                        flagdown_series = None
                    if (
                        flagdown_series is not None
                        and flagdown_series.get("phase") != "active"
                    ):
                        filter_new_skills(client_data, players[player_id])
                        for request_field in (
                            "bullets",
                            "hit_events",
                            "mine_placement_requests",
                            "mine_removal_requests",
                            "supply_spawn_requests",
                            "supply_collect_ids",
                            "spectator_skill_events",
                            "flagdown_used_skills",
                            "weapon_effect_requests",
                            "third_weapon_use_requests",
                            "destroyed_treasures",
                            "destroyed_furniture",
                        ):
                            client_data[request_field] = []
            if mode is None:
                conn.sendall(protocol.dumps(
                    {"type": "match_cancelled", "mode": cancelled_mode}
                    if cancelled_mode is not None else {}
                ))
                continue

            with player_lock:
                now_monotonic = time.monotonic()
                _expire_player_shields(now_monotonic)
                if not events["control"].settings(player_id)["skills"]:
                    filter_new_skills(client_data, players[player_id])
                detonations = admit_bombs(events, player_id, client_data, now_monotonic)
                weapon_id = client_data.get("weapon_id", DEFAULT_WEAPON_ID)
                if weapon_id not in WEAPONS or weapon_id == "spirit_trial":
                    weapon_id = DEFAULT_WEAPON_ID
                if (
                    weapon_id in SPECIAL_CRATE_WEAPONS
                    and weapon_id != players[player_id].get("third_weapon_id")
                ):
                    weapon_id = DEFAULT_WEAPON_ID
                players[player_id]["weapon_id"] = weapon_id
                players[player_id]["weapon_name"] = WEAPONS[weapon_id].name
                previous = None
                if (events["reverse"].shots and player_id in events["control"].movement
                        and not client_data.get("teleport")):
                    previous = {player_id: (players[player_id]["posX"], players[player_id]["posY"])}
                update_position(player_id, mode, client_data, now_monotonic)
                if mode in (GAME_MODE_DEBUG, GAME_MODE_DEATHMATCH) and events["terrain"] is not None:
                    # 온라인 연습과 데스매치 디버그 모드의 개인 더미만 자신의 탄에 반응한다.
                    events["reverse"].sync_dummy(player_id, client_data.get("reverse_dummy"), events["terrain"])
                update_reverse_shots(mode, now_monotonic, player_id, client_data.get("reverse_shot"), previous)
                client_x = players[player_id]["posX"]
                client_y = players[player_id]["posY"]
                events["supply_drops"] = {
                    drop_id: drop
                    for drop_id, drop in events["supply_drops"].items()
                    if drop["expires_at"] > now_monotonic
                }
                spawn_requests = client_data.get("supply_spawn_requests", [])
                if isinstance(spawn_requests, list):
                    for request in spawn_requests:
                        if not isinstance(request, dict):
                            continue
                        drop_type = request.get("type")
                        if drop_type not in (
                            "skill", "special_weapon",
                            "flare_ammo", "flare_skill",
                        ):
                            continue
                        if drop_type == "skill" and mode != GAME_MODE_DEATHMATCH:
                            continue
                        try:
                            drop_x = float(request["x"])
                            drop_y = float(request["y"])
                            warning_ms = int(request.get("warning_ms", 2200))
                            lifetime_ms = int(request.get("lifetime_ms", 30_000))
                        except (KeyError, TypeError, ValueError, OverflowError):
                            continue
                        map_width, map_height = mode_map_dimensions(mode)
                        if not (0 <= drop_x < map_width * 32 and 0 <= drop_y < map_height * 32):
                            continue
                        if drop_type == "special_weapon" and mode == GAME_MODE_FLAGDOWN:
                            if any(
                                intersects_flagdown_base(
                                    team_id,
                                    drop_x - SUPPLY_DROP_RADIUS,
                                    drop_y - SUPPLY_DROP_RADIUS,
                                    SUPPLY_DROP_RADIUS * 2,
                                    SUPPLY_DROP_RADIUS * 2,
                                    32,
                                    map_width,
                                    map_height,
                                )
                                for team_id in (0, 1)
                            ):
                                continue
                        if len(events["supply_drops"]) >= 64:
                            continue
                        if supply_spawn_requires_leader(
                            drop_type, request.get("source")
                        ):
                            active_ids = sorted(lobby.active_player_ids(mode))
                            if not active_ids or player_id != active_ids[0]:
                                continue
                        drop_id = events["next_supply_drop_id"]
                        events["next_supply_drop_id"] += 1
                        warning_ms = max(0, min(10_000, warning_ms))
                        lifetime_ms = max(warning_ms + 1000, min(120_000, lifetime_ms))
                        events["supply_drops"][drop_id] = {
                            "id": drop_id,
                            "x": drop_x,
                            "y": drop_y,
                            "type": drop_type,
                            "warning_duration_ms": warning_ms,
                            "warning_until": now_monotonic + warning_ms / 1000,
                            "expires_at": now_monotonic + lifetime_ms / 1000,
                        }
                collect_ids = client_data.get("supply_collect_ids", [])
                if isinstance(collect_ids, list):
                    for requested_drop_id in collect_ids:
                        drop_id = parse_network_int(
                            requested_drop_id, None, "supply_collect_ids"
                        )
                        player_x, player_y = client_x, client_y
                        if drop_id is None:
                            continue
                        player_center_x = player_x + 36
                        player_center_y = player_y + 36
                        drop = events["supply_drops"].get(drop_id)
                        if drop is None or drop["warning_until"] > now_monotonic:
                            continue
                        if (
                            drop.get("team_id") in (0, 1)
                            and lobby.team_for(player_id) != drop["team_id"]
                        ):
                            continue
                        if (
                            abs(player_center_x - drop["x"]) > 36 + 18
                            or abs(player_center_y - drop["y"]) > 36 + 18
                        ):
                            continue
                        collection_event = {
                            "event_id": events["next_supply_collection_id"],
                            "drop_id": drop_id,
                            "player_id": player_id,
                            "type": drop["type"],
                        }
                        if drop["type"] == "special_weapon":
                            available_weapons = [
                                weapon_id for weapon_id in SPECIAL_CRATE_WEAPONS
                                if weapon_id != events["last_special_weapon_id"]
                            ] or list(SPECIAL_CRATE_WEAPONS)
                            weapon_id = random.choice(available_weapons)
                            events["last_special_weapon_id"] = weapon_id
                            collection_event["weapon_id"] = weapon_id
                            players[player_id]["third_weapon_id"] = weapon_id
                        events["supply_collection_events"].append(collection_event)
                        events["next_supply_collection_id"] += 1
                        events["supply_drops"].pop(drop_id, None)
                        if (achievement_store and players[player_id]["hp"] > 0
                                and _achievement_active(events, mode, player_id, now_monotonic)):
                            events["achievements"].award(player_id, "supply")

            map_width, map_height = mode_map_dimensions(mode)
            for field, event_name in (
                ("destroyed_treasures", "destroyed_treasures"),
                ("destroyed_furniture", "destroyed_furniture"),
            ):
                entries = client_data.get(field, [])
                if not isinstance(entries, list):
                    print(f"[네트워크 형식 오류] {field}: 목록이 아닙니다.")
                    continue
                for entry in entries:
                    if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                        print(f"[네트워크 형식 오류] {field}: 좌표 형식이 올바르지 않습니다.")
                        continue
                    tile_x = parse_network_int(entry[0], None, f"{field}.x")
                    tile_y = parse_network_int(entry[1], None, f"{field}.y")
                    if (
                        tile_x is not None
                        and tile_y is not None
                        and 0 <= tile_x < map_width
                        and 0 <= tile_y < map_height
                    ):
                        with player_lock:
                            events[event_name].add((tile_x, tile_y))
                            if field == "destroyed_furniture" and events["terrain"] is not None:
                                events["terrain"].destroy_furniture(tile_x, tile_y, rebuild_surface=False)

            players[player_id]["angle"] = parse_network_float(
                client_data.get("angle"), players[player_id]["angle"], "angle"
            )
            with player_lock:
                launch_requests = client_data.get("hook_launch_requests", [])
                if isinstance(launch_requests, list):
                    for request in launch_requests[:4]:
                        if not isinstance(request, dict):
                            continue
                        hook_id = parse_network_int(
                            request.get("hook_id"), None, "hook_launch_requests"
                        )
                        if (
                            hook_id is None
                            or hook_id <= 0
                            or players[player_id]["hp"] <= 0
                            or _player_in_flagdown_base(
                                player_id,
                                players[player_id],
                                mode,
                            )
                            or now_monotonic
                            < players[player_id]["grab_hook_cooldown_until"]
                        ):
                            continue
                        players[player_id]["active_grab_hook_id"] = hook_id
                        players[player_id]["grab_hook_cooldown_until"] = (
                            now_monotonic + GRAB_COOLDOWN_MS / 1000
                        )

                hit_requests = client_data.get("hook_hit_requests", [])
                if isinstance(hit_requests, list):
                    for request in hit_requests[:4]:
                        if not isinstance(request, dict):
                            continue
                        hook_id = parse_network_int(
                            request.get("hook_id"), None, "hook_hit_requests"
                        )
                        target_id = request.get("target_id")
                        if (
                            hook_id is None
                            or hook_id != players[player_id]["active_grab_hook_id"]
                            or players[player_id]["hp"] <= 0
                            or not isinstance(target_id, (str, int))
                        ):
                            continue
                        target_key = str(target_id)
                        target = players.get(target_key)
                        if (
                            target is None
                            or target_key == str(player_id)
                            or target["hp"] <= 0
                            or lobby.mode_for(target_key) != mode
                            or target_key not in lobby.visible_player_ids(player_id)
                            or _flagdown_combat_is_protected(
                                player_id,
                                target_key,
                                mode,
                            )
                        ):
                            continue
                        if (
                            mode == GAME_MODE_FLAGDOWN
                            and lobby.team_for(target_key) == lobby.team_for(player_id)
                        ):
                            continue
                        distance = math.hypot(
                            target["posX"] + 36 - (players[player_id]["posX"] + 36),
                            target["posY"] + 36 - (players[player_id]["posY"] + 36),
                        )
                        if distance > GRAB_MAX_RANGE + 72:
                            continue
                        active_pull = target.get("hook_pull")
                        if (
                            isinstance(active_pull, dict)
                            and active_pull.get("expires_at", 0) > now_monotonic
                        ):
                            continue
                        players[player_id]["active_grab_hook_id"] = None
                        target["hook_pull"] = {
                            "owner_id": player_id,
                            "expires_at": (
                                now_monotonic
                                + GRAB_MAX_PULL_DURATION_MS / 1000
                            ),
                        }

                release_requests = client_data.get(
                    "hook_release_requests", []
                )
                if isinstance(release_requests, list):
                    for request in release_requests[:4]:
                        if not isinstance(request, dict):
                            continue
                        active_pull = players[player_id].get("hook_pull")
                        owner_id = request.get("owner_id")
                        if (
                            isinstance(active_pull, dict)
                            and str(active_pull.get("owner_id")) == str(owner_id)
                        ):
                            players[player_id]["hook_pull"] = None
            attack_weapon_id = client_data.get("melee_attack_weapon_id")
            if (
                attack_weapon_id not in MELEE_WEAPON_IDS
                or attack_weapon_id not in (
                    players[player_id].get("weapon_id"),
                    players[player_id].get("third_weapon_id"),
                )
            ):
                attack_weapon_id = None
            try:
                attack_remaining = max(
                    0,
                    min(MELEE_ATTACK_DURATION_MS, int(client_data.get("melee_attack_remaining_ms", 0))),
                )
            except (TypeError, ValueError):
                attack_remaining = 0
            if attack_weapon_id is None or attack_remaining <= 0:
                players[player_id]["melee_attack_weapon_id"] = None
                players[player_id]["melee_attack_until"] = 0.0
            else:
                players[player_id]["melee_attack_weapon_id"] = attack_weapon_id
                players[player_id]["melee_attack_until"] = now_monotonic + attack_remaining / 1000
            moving = bool(client_data.get("is_moving", False))
            if moving and not players[player_id].get("is_moving", False):
                players[player_id]["walk_animation_started_at"] = now_monotonic
            players[player_id]["is_moving"] = moving
            players[player_id]["facing_left"] = bool(client_data.get("facing_left", False))
            players[player_id]["magazine_ammo"] = max(
                0,
                parse_network_int(
                    client_data.get("magazine_ammo", players[player_id]["magazine_ammo"]),
                    players[player_id]["magazine_ammo"],
                    "magazine_ammo",
                ),
            )
            players[player_id]["reserve_ammo"] = max(
                0,
                parse_network_int(
                    client_data.get("reserve_ammo", players[player_id]["reserve_ammo"]),
                    players[player_id]["reserve_ammo"],
                    "reserve_ammo",
                ),
            )
            try:
                reported_kill_count = max(0, int(client_data.get("kill_count", 0)))
            except (TypeError, ValueError, OverflowError):
                reported_kill_count = 0
            verified_kill_count = events["kill_scores"].get(player_id, 0)
            players[player_id]["kill_count"] = min(reported_kill_count, verified_kill_count)
            players[player_id]["in_bush"] = bool(client_data.get("in_bush", False))
            hawk_vision_remaining_ms = max(
                0,
                min(
                    VISION_DURATION_MS,
                    parse_network_int(
                        client_data.get("hawk_vision_remaining_ms", 0),
                        0,
                        "hawk_vision_remaining_ms",
                    ),
                ),
            )
            players[player_id]["hawk_vision_until"] = (
                now_monotonic + hawk_vision_remaining_ms / 1000
            )
            if players[player_id]["in_bush"]:
                leaf_requests = client_data.get("bush_leaf_requests", [])
                if isinstance(leaf_requests, list):
                    for request in leaf_requests[:4]:
                        if not isinstance(request, dict):
                            continue
                        try:
                            leaf_token = int(request.get("token", 0))
                        except (TypeError, ValueError, OverflowError):
                            continue
                        if (
                            leaf_token <= players[player_id]["last_bush_leaf_token"]
                            or now_monotonic - players[player_id]["last_bush_leaf_at"]
                            < BUSH_LEAF_INTERVAL_MS / 1000
                        ):
                            continue
                        try:
                            player_x = client_x + 36
                            player_y = client_y + 60
                        except (KeyError, TypeError, ValueError, OverflowError):
                            continue
                        map_width, map_height = mode_map_dimensions(mode)
                        if not (
                            0 <= player_x < map_width * 32
                            and 0 <= player_y < map_height * 32
                        ):
                            continue
                        events["bush_leaf_events"].append({
                            "event_id": events["next_bush_leaf_event_id"],
                            "player_id": player_id,
                            "x": player_x,
                            "y": player_y,
                            "seed": random.getrandbits(32),
                        })
                        events["next_bush_leaf_event_id"] += 1
                        players[player_id]["last_bush_leaf_token"] = leaf_token
                        players[player_id]["last_bush_leaf_at"] = now_monotonic
            normalized_wards = []
            raw_wards = client_data.get("wards", [])
            if isinstance(raw_wards, list):
                for ward in raw_wards:
                    if not isinstance(ward, (list, tuple)) or len(ward) != 2:
                        print("[네트워크 형식 오류] wards: 좌표 형식이 올바르지 않습니다.")
                        continue
                    ward_x = parse_network_float(ward[0], None, "wards.x")
                    ward_y = parse_network_float(ward[1], None, "wards.y")
                    if (
                        ward_x is not None
                        and ward_y is not None
                        and 0 <= ward_x < map_width * 32
                        and 0 <= ward_y < map_height * 32
                    ):
                        normalized_wards.append((ward_x, ward_y))
            else:
                print("[네트워크 형식 오류] wards: 목록이 아닙니다.")
            ward_health = players[player_id].setdefault("ward_health", {})
            for ward_x, ward_y in normalized_wards:
                ward_key = f"{round(ward_x)}:{round(ward_y)}"
                ward_health.setdefault(ward_key, WARD_HP)
            normalized_wards = [
                ward for ward in normalized_wards
                if ward_health.get(f"{round(ward[0])}:{round(ward[1])}", WARD_HP) > 0
            ]
            players[player_id]["wards"] = normalized_wards
            damage_requests = client_data.get("ward_damage_requests", [])
            if isinstance(damage_requests, list):
                for request in damage_requests[:4]:
                    if not isinstance(request, dict):
                        continue
                    owner_id = str(request.get("owner_id", ""))
                    owner = players.get(owner_id)
                    if (
                        owner is None
                        or owner_id == str(player_id)
                        or lobby.mode_for(owner_id) != mode
                    ):
                        continue
                    if mode == GAME_MODE_FLAGDOWN and lobby.team_for(owner_id) == lobby.team_for(player_id):
                        continue
                    try:
                        request_x = float(request["x"])
                        request_y = float(request["y"])
                    except (KeyError, TypeError, ValueError, OverflowError):
                        continue
                    if not (math.isfinite(request_x) and math.isfinite(request_y)):
                        continue
                    player_center = (players[player_id]["posX"] + 36, players[player_id]["posY"] + 36)
                    if math.hypot(player_center[0] - request_x, player_center[1] - request_y) > WARD_REMOVE_RANGE:
                        continue
                    ward_index = next((
                        index for index, ward in enumerate(owner.get("wards", []))
                        if math.hypot(ward[0] - request_x, ward[1] - request_y) <= 32
                    ), None)
                    if ward_index is None:
                        continue
                    ward_x, ward_y = owner["wards"][ward_index]
                    ward_key = f"{round(ward_x)}:{round(ward_y)}"
                    health = owner.setdefault("ward_health", {}).get(ward_key, WARD_HP) - 1
                    owner["ward_health"][ward_key] = health
                    if health <= 0:
                        owner["wards"].pop(ward_index)
            reported_shield_token = max(
                0,
                parse_network_int(
                    client_data.get("shield_token", 0),
                    players[player_id]["shield_token"],
                    "shield_token",
                ),
            )
            previous_shield_token = players[player_id]["shield_token"]
            (
                players[player_id]["shield_token"],
                players[player_id]["shield_hp"],
            ) = apply_shield_activation(
                players[player_id]["shield_token"],
                players[player_id]["shield_hp"],
                reported_shield_token,
                players[player_id]["hp"],
                SHIELD_HP,
            )
            if (
                players[player_id]["shield_token"] > previous_shield_token
                and players[player_id]["shield_hp"] > 0
            ):
                players[player_id]["shield_expires_at"] = (
                    time.monotonic() + SHIELD_DURATION_MS / 1000
                )
            players[player_id]["last_reported_shield_token"] = max(
                players[player_id].get("last_reported_shield_token", 0),
                reported_shield_token,
            )
            players[player_id]["shield_active"] = players[player_id]["shield_hp"] > 0
            heal_token = max(
                0,
                parse_network_int(
                    client_data.get("heal_token", 0),
                    players[player_id]["heal_token"],
                    "heal_token",
                ),
            )
            if (
                heal_token > players[player_id]["heal_token"]
                and players[player_id]["hp"] > 0
                and time.monotonic() - players[player_id]["last_heal_at"]
                >= HEAL_ITEM_COOLDOWN_MS / 1000
            ):
                players[player_id]["heal_token"] = heal_token
                players[player_id]["last_heal_at"] = time.monotonic()
                if players[player_id]["hp"] > 0:
                    heal_amount = max(
                        0,
                        parse_network_int(
                            client_data.get("heal_amount", 0),
                            0,
                            "heal_amount",
                        ),
                    )
                    players[player_id]["hp"] = min(
                        PLAYER_MAX_HP,
                        players[player_id]["hp"] + heal_amount,
                    )
            rune_ping = client_data.get("rune_ping")
            if isinstance(rune_ping, (list, tuple)) and len(rune_ping) == 2:
                rune_x = parse_network_float(rune_ping[0], None, "rune_ping.x")
                rune_y = parse_network_float(rune_ping[1], None, "rune_ping.y")
                if (
                    rune_x is not None
                    and rune_y is not None
                    and 0 <= rune_x < map_width * 32
                    and 0 <= rune_y < map_height * 32
                ):
                    events["rune_alerts"].append((
                        rune_x,
                        rune_y,
                        time.monotonic() + RUNE_ALERT_DURATION_MS / 1000,
                    ))
            now_monotonic = time.monotonic()
            effect_requests = client_data.get("weapon_effect_requests", [])
            if (
                players[player_id].get("third_weapon_id") == "plasma_cannon"
                and isinstance(effect_requests, list)
                and any(
                    isinstance(request, dict)
                    and request.get("type") == "plasma_beam"
                    for request in effect_requests
                )
            ):
                # Gate hit events in this packet as well as later packets.
                players[player_id]["plasma_charge_until"] = (
                    now_monotonic + PLASMA_CHARGE_DURATION_MS / 1000
                )
            events["rune_alerts"][:] = [
                alert for alert in events["rune_alerts"] if alert[2] > now_monotonic
            ]
            stealth_token = max(
                0,
                parse_network_int(
                    client_data.get("stealth_token", 0),
                    players[player_id]["stealth_token"],
                    "stealth_token",
                ),
            )
            if stealth_token != players[player_id]["stealth_token"]:
                players[player_id]["stealth_token"] = stealth_token
                players[player_id]["stealth_until"] = (
                    time.monotonic() + STEALTH_DURATION_MS / 1000
                    if client_data.get("stealth", False)
                    else 0.0
                )
            elif not client_data.get("stealth", False):
                players[player_id]["stealth_until"] = 0.0
            # stealth는 스킬 은신만 나타내며, 부쉬 은폐는 in_bush로 별도 전달합니다.
            players[player_id]["stealth"] = (
                bool(client_data.get("stealth", False))
                and time.monotonic() < players[player_id]["stealth_until"]
                and players[player_id]["stealth_token"] == stealth_token
            )

            lobby_state = lobby.match_status(mode)
            if (
                mode == GAME_MODE_FLAGDOWN
                and lobby.started[mode]
                and flagdown_series is not None
            ):
                # 게임 프레임에서는 로컬 파일의 시리즈별 밴 목록만 별도로 동기화합니다.
                merge_flagdown_local_skill_bans(
                    flagdown_series,
                    player_id,
                    client_data.get("flagdown_skill_bans"),
                )
                if flagdown_series.get("phase") == "pick":
                    selection_payload = client_data.get("flagdown_skill_selection")
                    if isinstance(selection_payload, dict):
                        # 선택 화면에서는 슬롯 로드아웃을 서버에서 다시 검증해 적용합니다.
                        apply_flagdown_skill_selection(
                            flagdown_series,
                            player_id,
                            selection_payload,
                        )
                    else:
                        raw_loadout = client_data.get("skill_loadout", {})
                        if isinstance(raw_loadout, dict):
                            flagdown_series["skill_loadouts"][player_id] = (
                                accept_flagdown_skill_loadout(
                                    raw_loadout,
                                    flagdown_series["banned_skills"].get(
                                        player_id, set()
                                    ),
                                )
                            )
            zone_elapsed_ms = (
                lobby_state.get("elapsed_ms", 0)
                if lobby.zone_enabled_for(player_id)
                else 0
            )
            zone_now = time.monotonic()
            player_center_x = players[player_id]["posX"] + 36
            player_center_y = players[player_id]["posY"] + 36
            in_safe_base = _player_in_flagdown_base(
                player_id,
                players[player_id],
                mode,
            )
            if (
                zone_elapsed_ms
                and not in_safe_base
                and not magnetic_zone.is_inside(
                    player_center_x,
                    player_center_y,
                    zone_elapsed_ms,
                )
            ):
                if players[player_id]["zone_outside_since"] is None:
                    players[player_id]["zone_outside_since"] = zone_now
                outside_ms = (zone_now - players[player_id]["zone_outside_since"]) * 1000
                tick_seconds = max(0.0, zone_now - players[player_id]["zone_last_tick"])
                players[player_id]["zone_damage_credit"] += (
                    magnetic_zone.damage_per_second(outside_ms) * tick_seconds
                )
                damage = int(players[player_id]["zone_damage_credit"])
                if damage:
                    previous_hp = players[player_id]["hp"]
                    players[player_id]["hp"] = max(0, players[player_id]["hp"] - damage)
                    players[player_id]["zone_damage_credit"] -= damage
                    if previous_hp > 0 and players[player_id]["hp"] <= 0:
                        players[player_id]["death_count"] = (
                            players[player_id].get("death_count", 0) + 1
                        )
                        append_kill_event(
                            events,
                            None,
                            player_id,
                            "자기장",
                            players[player_id].get("name", "플레이어"),
                            None,
                            "magnetic_zone",
                        )
            else:
                players[player_id]["zone_outside_since"] = None
                players[player_id]["zone_damage_credit"] = 0.0
            players[player_id]["zone_last_tick"] = zone_now

            mine_hits = []
            if mode is not None and lobby.started.get(mode, False):
                map_width, map_height = mode_map_dimensions(mode)
                with player_lock:
                    if players[player_id]["hp"] > 0:
                        first_unused_mine_id = events["next_mine_id"]
                        players[player_id]["mine_ack_id"] = register_mine_placements(
                            events,
                            players[player_id],
                            player_id,
                            client_data.get("mine_placement_requests", []),
                            now_monotonic,
                            map_width * 32,
                            map_height * 32,
                            lobby.team_for(player_id),
                            MINE_ARM_DELAY_MS,
                            MINE_MAX_COUNT,
                        )
                        if (flagdown_series and events["next_mine_id"] != first_unused_mine_id
                                and "지뢰" in flagdown_series["skill_loadouts"].get(player_id, {}).values()):
                            flagdown_series["used_skills"].setdefault(player_id, set()).add("지뢰")
                    remove_owned_mines(
                        events,
                        player_id,
                        client_data.get("mine_removal_requests", []),
                    )
                    mine_hits = advance_mines(
                        events,
                        players,
                        lobby.active_player_ids(mode),
                        lobby.team_for,
                        mode,
                        now_monotonic,
                        MINE_TRIGGER_RADIUS + 18,
                        MINE_BLAST_RADIUS,
                        MINE_TRIGGER_DELAY_MS,
                        MINE_DAMAGE,
                    )

            suicide_detonated = False
            events["linked_clones"][:] = [
                clone for clone in events["linked_clones"]
                if now_monotonic - clone["created_at"]
                < SPIRIT_TRIAL_CLONE_LIFETIME_MS / 1000
            ]
            with player_lock:
                now_monotonic = time.monotonic()
                _expire_player_shields(now_monotonic)
            reported_hit_events = client_data.get("hit_events", [])
            if not isinstance(reported_hit_events, list):
                reported_hit_events = []
            if (
                mode == GAME_MODE_FLAGDOWN
                and flagdown_series is not None
                and flagdown_series.get("phase") != "active"
            ):
                reported_hit_events = []
            bomb_victims = set()
            for hit_event, server_mine_event in (
                [(event, True) for event in mine_hits]
                + [(event, False) for event in reported_hit_events]
            ):
                if not isinstance(hit_event, dict):
                    continue
                authorized_mine = False
                if server_mine_event:
                    auth_key = (
                        hit_event.get("_mine_authorization_id"),
                        hit_event.get("target_id"),
                    )
                    with player_lock:
                        authorized_owner = events["mine_hit_authorizations"].pop(
                            auth_key, None
                        )
                    authorized_mine = (
                        authorized_owner == hit_event.get("attacker_id")
                        and hit_event.get("skill_source") == "지뢰"
                    )
                    if not authorized_mine:
                        continue
                if (
                    mode in (GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN)
                    and players[player_id]["hp"] <= 0
                    and not authorized_mine
                ):
                    break
                attacker_id = hit_event.get("attacker_id", player_id)
                if (
                    not isinstance(attacker_id, str)
                    or (
                        attacker_id not in lobby.visible_player_ids(player_id)
                        and not (
                            authorized_mine
                            and attacker_id in players
                            and lobby.mode_for(attacker_id) == mode
                        )
                    )
                ):
                    continue
                if _flagdown_combat_is_protected(
                    attacker_id,
                    hit_event.get("target_id"),
                    mode,
                ):
                    continue
                skill = hit_event.get("skill_source")
                if skill is not None and not authorized_mine:
                    if (skill not in ("자폭", "폭탄받아라!") or attacker_id != player_id
                            or type(hit_event.get("bomb_id")) is not int
                            or detonations.get(skill) != hit_event["bomb_id"]):
                        continue
                    victim = hit_event.get("target_id")
                    if not isinstance(victim, str) or (skill, victim) in bomb_victims:
                        continue
                    bomb_victims.add((skill, victim))
                source_bullet = None
                client_bullet_token = hit_event.get("client_bullet_token")
                token_bullet = None
                if isinstance(client_bullet_token, int) and not isinstance(
                    client_bullet_token, bool
                ):
                    token_bullet = events["client_bullet_tokens"].get(
                        (attacker_id, client_bullet_token)
                    )
                    if token_bullet is not None and now_monotonic - token_bullet["created_at"] > 5:
                        token_bullet = None
                source_bullet_event_id = hit_event.get("source_bullet_event_id")
                if attacker_id != player_id and not authorized_mine:
                    if type(source_bullet_event_id) is not int:
                        continue
                    source_bullet = events["verified_bullet_events"].get(source_bullet_event_id)
                    if (not source_bullet or source_bullet["owner_id"] != attacker_id
                            or now_monotonic - source_bullet["created_at"] > 5):
                        continue
                bullet = source_bullet or token_bullet
                if client_bullet_token is not None and not token_bullet:
                    continue
                if source_bullet and source_bullet["token"] != client_bullet_token:
                    continue
                if skill and bullet:
                    continue
                hit_weapon_id = resolve_hit_weapon_id(
                    hit_event.get("weapon_id"), bullet["weapon_id"] if bullet else None,
                    players[attacker_id].get("weapon_id"), WEAPONS, DEFAULT_WEAPON_ID,
                )
                is_bat_hit = hit_weapon_id == "bat" and _is_valid_bat_hit(
                    players[player_id], attacker_id, player_id, now_monotonic
                )
                if hit_weapon_id == "bat" and not is_bat_hit:
                    continue
                if (
                    hit_weapon_id == "Revolver_golden"
                    and (bullet is None or bullet.get("weapon_id") != hit_weapon_id)
                ):
                    continue
                if (
                    hit_weapon_id == "blackhole_generator"
                    and (bullet is None or bullet.get("weapon_id") != hit_weapon_id)
                    and not _has_active_weapon_effect(
                        events, attacker_id, "blackhole_spawn", now_monotonic
                    )
                ):
                    continue
                if (
                    hit_weapon_id == "plasma_cannon"
                    and not _has_active_weapon_effect(
                        events, attacker_id, "plasma_beam", now_monotonic
                    )
                ):
                    continue
                stun_ms = bullet["stun_ms"] if bullet else 0
                if hit_event.get("stun_ms") and not stun_ms:
                    continue
                target_id = hit_event.get("target_id")
                damage = attack_damage(hit_weapon_id, bullet, skill, attacker_id == target_id)
                if hit_weapon_id == "spirit_trial":
                    if not token_bullet or token_bullet["weapon_id"] != "spirit_trial":
                        continue
                    spirit_shot_key = (attacker_id, client_bullet_token)
                    if spirit_shot_key in events["consumed_spirit_shots"]:
                        continue
                    target_id = hit_event.get("target_id")
                    if (
                        not isinstance(target_id, str)
                        or target_id not in lobby.visible_player_ids(player_id)
                        or is_friendly_fire(mode, attacker_id, target_id, lobby)
                        or target_id == attacker_id
                    ):
                        continue
                    target = players.get(target_id)
                    if target is None or target["hp"] <= 0:
                        continue
                    try:
                        clone_x = float(hit_event["impact_x"])
                        clone_y = float(hit_event["impact_y"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    map_width, map_height = mode_map_dimensions(mode)
                    if (
                        not math.isfinite(clone_x)
                        or not math.isfinite(clone_y)
                        or not 0 <= clone_x < map_width * 32
                        or not 0 <= clone_y < map_height * 32
                        or math.hypot(
                            clone_x - (target["posX"] + 36),
                            clone_y - (target["posY"] + 36),
                        ) > 100
                    ):
                        continue
                    if not claim_bullet_hit(bullet):
                        continue
                    events["consumed_spirit_shots"].add(spirit_shot_key)
                    owner_clones = [
                        clone for clone in events["linked_clones"]
                        if clone["owner_id"] == attacker_id
                    ]
                    if len(owner_clones) >= 3:
                        oldest_clone = owner_clones[0]
                        events["linked_clones"].remove(oldest_clone)
                    events["linked_clones"].append({
                        "clone_id": events["next_clone_id"],
                        "owner_id": attacker_id,
                        "linked_player_id": target_id,
                        "x": clone_x,
                        "y": clone_y,
                        "hp": SPIRIT_TRIAL_CLONE_HP,
                        "max_hp": SPIRIT_TRIAL_CLONE_HP,
                        "created_at": now_monotonic,
                    })
                    events["next_clone_id"] += 1

                if hit_event.get("target_kind") == "clone":
                    try:
                        clone_id = int(hit_event.get("clone_id"))
                    except (TypeError, ValueError):
                        continue
                    clone = next(
                        (
                            item for item in events["linked_clones"]
                            if item["clone_id"] == clone_id
                        ),
                        None,
                    )
                    if clone is None:
                        continue
                    if not claim_bullet_hit(bullet):
                        continue
                    hit_identity = (
                        source_bullet_event_id
                        if source_bullet_event_id is not None
                        else client_bullet_token
                    )
                    if hit_identity is not None:
                        clone_hit_key = (clone_id, attacker_id, hit_identity)
                        if clone_hit_key in events["processed_clone_hits"]:
                            continue
                        events["processed_clone_hits"].add(clone_hit_key)
                    clone_damage = damage
                    if hit_event.get("hit_part") == "head":
                        clone_damage *= HEADSHOT_DAMAGE_MULTIPLIER
                    clone_damage = min(clone["hp"], outgoing_damage(
                        events, attacker_id, ("clone", clone_id), clone_damage
                    ))
                    if clone_damage <= 0:
                        continue
                    clone["hp"] -= clone_damage
                    if is_bat_hit:
                        _consume_special_weapon(players[player_id], "bat")
                    linked_target_id = clone["linked_player_id"]
                    linked_target = players.get(linked_target_id)
                    previous_linked_hp = (
                        linked_target["hp"] if linked_target is not None else 0
                    )
                    linked_damage = 0
                    linked_shield_damage = 0
                    linked_target_is_safe = (
                        mode == GAME_MODE_FLAGDOWN
                        and linked_target is not None
                        and intersects_flagdown_base(
                            linked_target.get("team_id"),
                            linked_target.get("posX"),
                            linked_target.get("posY"),
                            72,
                            72,
                            32,
                            *mode_map_dimensions(mode),
                        )
                    )
                    if (
                        linked_target is not None
                        and linked_target["hp"] > 0
                        and not linked_target_is_safe
                    ):
                        body_damage, clone["linked_damage_remainder"] = (
                            spirit_linked_body_damage(
                                clone_damage,
                                clone.get("linked_damage_remainder", 0.0),
                            )
                        )
                        linked_shield_damage = min(
                            linked_target.get("shield_hp", 0), body_damage
                        )
                        linked_target["shield_hp"] -= linked_shield_damage
                        linked_target["shield_active"] = linked_target["shield_hp"] > 0
                        linked_damage = min(
                            body_damage - linked_shield_damage,
                            linked_target["hp"],
                        )
                        linked_target["hp"] -= linked_damage
                    _append_damage_event(events, mode, {
                        "created_at": now_monotonic,
                        "attacker_id": attacker_id,
                        "target_id": linked_target_id,
                        "damage": linked_damage,
                        "shield_damage": linked_shield_damage,
                        "hit_part": "body",
                        "stun_ms": 0,
                        "weapon_id": hit_weapon_id,
                        "clone_id": clone_id,
                        "clone_x": clone["x"],
                        "clone_y": clone["y"],
                        "clone_damage": clone_damage,
                        "clone_hp": clone["hp"],
                    })
                    if (
                        linked_target is not None
                        and previous_linked_hp > 0
                        and linked_target["hp"] <= 0
                    ):
                        linked_target["death_count"] = (
                            linked_target.get("death_count", 0) + 1
                        )
                        if mode in (GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN):
                            linked_target["deathmatch_respawn_at"] = (
                                now_monotonic
                                + (
                                    FLAGDOWN_RESPAWN_MS
                                    if mode == GAME_MODE_FLAGDOWN
                                    else DEATHMATCH_RESPAWN_MS
                                ) / 1000
                            )
                        if (
                            mode in (
                                GAME_MODE_NORMAL,
                                GAME_MODE_DEATHMATCH,
                                GAME_MODE_FLAGDOWN,
                            )
                            and attacker_id != linked_target_id
                        ):
                            events["kill_scores"][attacker_id] = (
                                events["kill_scores"].get(attacker_id, 0) + 1
                            )
                        append_kill_event(
                            events,
                            attacker_id,
                            linked_target_id,
                            players[attacker_id].get("name", "플레이어"),
                            linked_target.get("name", "플레이어"),
                            hit_weapon_id,
                            "spirit_clone",
                            mode=mode,
                        )
                    if clone["hp"] <= 0:
                        events["linked_clones"].remove(clone)
                    continue

                target_id = hit_event.get("target_id")
                if not isinstance(target_id, str) or target_id not in lobby.visible_player_ids(player_id):
                    continue
                target = players.get(target_id)
                if (
                    not target
                    or target["hp"] <= 0
                ):
                    continue
                attacker_id = hit_event.get("attacker_id", player_id)
                if (
                    not isinstance(attacker_id, str)
                    or attacker_id not in lobby.visible_player_ids(player_id)
                ):
                    continue
                if is_friendly_fire(mode, attacker_id, target_id, lobby):
                    continue
                if (
                    hit_weapon_id == "plasma_cannon"
                    and now_monotonic
                    < players[attacker_id].get("plasma_charge_until", 0.0)
                ):
                    continue
                if hit_weapon_id == "scythe" and not (
                    (
                        players.get(attacker_id, {}).get("weapon_id") == "scythe"
                        and players.get(attacker_id, {}).get("third_weapon_id") == "scythe"
                    )
                    or (
                        players.get(attacker_id, {}).get("melee_attack_weapon_id") == "scythe"
                        and players.get(attacker_id, {}).get("melee_attack_until", 0.0) > now_monotonic
                    )
                ):
                    continue
                if hit_weapon_id != "spirit_trial" and not claim_bullet_hit(bullet):
                    continue
                scythe_explosion = False
                existing_mark = events["scythe_marks"].get(target_id)
                if existing_mark and existing_mark["expires_at"] <= now_monotonic:
                    events["scythe_marks"].pop(target_id, None)
                    existing_mark = None
                if existing_mark:
                    damage += 55
                    events["scythe_marks"].pop(target_id, None)
                    scythe_explosion = True
                elif hit_weapon_id == "scythe":
                    events["scythe_marks"][target_id] = {
                        "owner_id": attacker_id,
                        "expires_at": now_monotonic + SCYTHE_MARK_DURATION_MS / 1000,
                    }
                if hit_weapon_id == "spirit_trial":
                    damage = max(
                        1,
                        math.ceil(
                            max(0, target.get("hp", 0))
                            * SPIRIT_TRIAL_DAMAGE_RATIO
                        ),
                    )
                elif (
                    hit_event.get("hit_part") == "head"
                    and hit_weapon_id != "Revolver_golden"
                ):
                    damage *= HEADSHOT_DAMAGE_MULTIPLIER
                previous_hp = target["hp"]
                if is_bat_hit:
                    damage = previous_hp + target.get("shield_hp", 0)
                damage = outgoing_damage(events, attacker_id, target_id, damage)
                damage = min(damage, previous_hp + target.get("shield_hp", 0))
                shield_damage = min(target.get("shield_hp", 0), damage)
                target["shield_hp"] -= shield_damage
                target["shield_active"] = target["shield_hp"] > 0
                health_damage = min(damage - shield_damage, previous_hp)
                target["hp"] = previous_hp - health_damage
                damage = shield_damage + health_damage
                is_suicide = is_suicide_hit(
                    attacker_id,
                    target_id,
                    hit_event.get("skill_source"),
                )
                if is_suicide and previous_hp > 0:
                    suicide_detonated = True
                _append_damage_event(events, mode, {
                    "created_at": now_monotonic,
                    "attacker_id": attacker_id,
                    "target_id": target_id,
                    "damage": damage,
                    "shield_damage": shield_damage,
                    "hit_part": hit_event.get("hit_part", "body"),
                    "hit_x": target["posX"] + 36,
                    "hit_y": target["posY"] + 36,
                    "stun_ms": stun_ms,
                    "weapon_id": hit_weapon_id,
                    "scythe_explosion": scythe_explosion,
                }, skill=skill)
                if is_bat_hit:
                    _consume_special_weapon(players[player_id], "bat")
                if (
                    previous_hp > 0
                    and target["hp"] <= 0
                ):
                    target["stunned_until"] = 0.0
                    target["death_count"] = target.get("death_count", 0) + 1
                    target["shield_token"] = max(
                        target.get("shield_token", 0),
                        int(target.get("last_reported_shield_token", 0)),
                    ) + 1
                    if mode in (GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN):
                        target["deathmatch_respawn_at"] = (
                            now_monotonic
                            + (
                                FLAGDOWN_RESPAWN_MS
                                if mode == GAME_MODE_FLAGDOWN
                                else DEATHMATCH_RESPAWN_MS
                            ) / 1000
                            + (
                                SUICIDE_RESPAWN_PENALTY_MS / 1000
                                if is_suicide
                                else 0
                            )
                        )
                    if (
                        mode in (
                            GAME_MODE_NORMAL,
                            GAME_MODE_DEATHMATCH,
                            GAME_MODE_FLAGDOWN,
                        )
                        and attacker_id != target_id
                    ):
                        with player_lock:
                            events["kill_scores"][attacker_id] = (
                                events["kill_scores"].get(attacker_id, 0) + 1
                            )
                    append_kill_event(
                        events,
                        attacker_id,
                        target_id,
                        players[attacker_id].get("name", "플레이어"),
                        target.get("name", "플레이어"),
                        source_bullet["weapon_id"] if source_bullet else hit_weapon_id,
                        "bat" if is_bat_hit else (
                            "self_inflicted" if is_suicide else "player"
                        ),
                        {
                            "x": target.get("posX", 0) + 36,
                            "y": target.get("posY", 0) + 36,
                            "direction_x": (
                                (target.get("posX", 0) - players[attacker_id].get("posX", 0))
                                if (target.get("posX", 0) != players[attacker_id].get("posX", 0))
                                or (target.get("posY", 0) != players[attacker_id].get("posY", 0))
                                else 1
                            ),
                            "direction_y": target.get("posY", 0) - players[attacker_id].get("posY", 0),
                        }
                        if is_bat_hit else None,
                        mode=mode,
                    )
                if stun_ms and target["hp"] > 0:
                    target["stunned_until"] = max(
                        target.get("stunned_until", 0.0),
                        time.monotonic() + stun_ms / 1000,
                    )

            with player_lock:
                packet_third_weapon_id = players[player_id].get("third_weapon_id")
                accepted_third_weapon_shot = None
                for bullet in (
                    client_data.get("bullets", [])
                    if (
                        players[player_id]["hp"] > 0
                        and time.monotonic() >= players[player_id].get("stunned_until", 0.0)
                    )
                    else ()
                ):
                    if not isinstance(bullet, dict):
                        continue
                    bullet_event = dict(bullet)
                    bullet_event["owner_id"] = player_id
                    bullet_event["event_id"] = events["next_bullet_event_id"]
                    bullet_event["created_at"] = now_monotonic
                    if (
                        not isinstance(bullet_event.get("weapon_id"), str)
                        or bullet_event["weapon_id"] not in WEAPONS
                    ):
                        bullet_event["weapon_id"] = players[player_id].get(
                            "weapon_id", DEFAULT_WEAPON_ID
                        )
                    if bullet_event["weapon_id"] in SPECIAL_CRATE_WEAPONS:
                        if (
                            bullet_event["weapon_id"]
                            not in ("blackhole_generator", "Revolver_golden")
                            or packet_third_weapon_id != bullet_event["weapon_id"]
                        ):
                            continue
                    bullet_event["stun_ms"] = STUN_DURATION_MS if bullet_event.get("stun_ms") else 0
                    bullet_event["damage"] = attack_damage(bullet_event["weapon_id"], bullet_event, None, False)
                    if bullet_event["stun_ms"]:
                        try:
                            bullet_event["speed"] = min(
                                STUN_BULLET_SPEED,
                                max(1.0, float(bullet_event.get("speed", STUN_BULLET_SPEED))),
                            )
                        except (TypeError, ValueError, OverflowError):
                            bullet_event["speed"] = STUN_BULLET_SPEED
                    else:
                        bullet_event.pop("speed", None)
                    verified = {
                        "owner_id": player_id,
                        "token": bullet_event.get("client_bullet_token"),
                        "weapon_id": bullet_event["weapon_id"],
                        "stun_ms": bullet_event["stun_ms"],
                        "created_at": now_monotonic,
                    }
                    events["verified_bullet_events"][bullet_event["event_id"]] = verified
                    client_bullet_token = bullet_event.get("client_bullet_token")
                    if (
                        isinstance(client_bullet_token, int)
                        and not isinstance(client_bullet_token, bool)
                    ):
                        events["client_bullet_tokens"][player_id, client_bullet_token] = verified
                    events["next_bullet_event_id"] += 1
                    events["bullet_events"].append(bullet_event)
                    if bullet_event["weapon_id"] in (
                        "blackhole_generator",
                        "Revolver_golden",
                    ):
                        accepted_third_weapon_shot = bullet_event["weapon_id"]
                if accepted_third_weapon_shot is not None:
                    _consume_special_weapon(
                        players[player_id], accepted_third_weapon_shot
                    )
                effect_requests = client_data.get("weapon_effect_requests", [])
                if (
                    effect_requests and isinstance(effect_requests, list)
                    and players[player_id]["hp"] > 0
                    and time.monotonic() >= players[player_id].get("stunned_until", 0.0)
                    and not _player_in_flagdown_base(
                        player_id,
                        players[player_id],
                        mode,
                    )
                ):
                    map_width, map_height = mode_map_dimensions(mode)
                    for request in effect_requests[:8]:
                        if not isinstance(request, dict):
                            continue
                        effect_type = request.get("type")
                        effect = None
                        if effect_type == "blackhole_spawn":
                            token = request.get("source_bullet_token")
                            verified_bullet = events["client_bullet_tokens"].get(
                                (player_id, token)
                            ) if isinstance(token, int) and not isinstance(token, bool) else None
                            try:
                                effect_x = float(request.get("x"))
                                effect_y = float(request.get("y"))
                            except (TypeError, ValueError, OverflowError):
                                continue
                            if (
                                verified_bullet is None
                                or now_monotonic - verified_bullet["created_at"] > 5
                                or verified_bullet.get("weapon_id") != "blackhole_generator"
                                or not math.isfinite(effect_x)
                                or not math.isfinite(effect_y)
                                or not 0 <= effect_x < map_width * 32
                                or not 0 <= effect_y < map_height * 32
                            ):
                                continue
                            effect = {
                                "type": effect_type,
                                "x": effect_x,
                                "y": effect_y,
                                "duration_ms": BLACK_HOLE_DURATION_MS,
                            }
                        elif (
                            effect_type == "plasma_beam"
                            and players[player_id].get("third_weapon_id") == "plasma_cannon"
                        ):
                            try:
                                x1, y1, x2, y2 = (
                                    float(request[key]) for key in ("x1", "y1", "x2", "y2")
                                )
                                angle = float(request["angle"])
                            except (KeyError, TypeError, ValueError, OverflowError):
                                continue
                            if not math.isfinite(angle) or not _valid_plasma_beam_segment(
                                x1,
                                y1,
                                x2,
                                y2,
                                map_width,
                                map_height,
                            ):
                                continue
                            effect = {
                                "type": effect_type,
                                "x1": x1,
                                "y1": y1,
                                "x2": x2,
                                "y2": y2,
                                "angle": angle,
                                "charge_frames": PLASMA_CHARGE_FRAMES,
                                "charge_ms": PLASMA_CHARGE_DURATION_MS,
                                "duration_ms": PLASMA_BEAM_DURATION_MS,
                            }
                        if effect is None:
                            continue
                        effect.update({
                            "event_id": events["next_weapon_effect_event_id"],
                            "owner_id": player_id,
                            "created_at": now_monotonic,
                        })
                        events["weapon_effect_events"].append(effect)
                        events["next_weapon_effect_event_id"] += 1
                        if effect_type == "plasma_beam":
                            _consume_special_weapon(
                                players[player_id], "plasma_cannon"
                            )
                third_weapon_use_requests = client_data.get(
                    "third_weapon_use_requests", []
                )
                if (
                    isinstance(third_weapon_use_requests, list)
                    and players[player_id]["hp"] > 0
                    and time.monotonic() >= players[player_id].get("stunned_until", 0.0)
                    and not _player_in_flagdown_base(
                        player_id,
                        players[player_id],
                        mode,
                    )
                ):
                    for weapon_id in third_weapon_use_requests[:3]:
                        _consume_requested_special_weapon(
                            players[player_id], weapon_id
                        )
                skill_events = client_data.get("spectator_skill_events", [])
                if skill_events and isinstance(skill_events, list) and (
                    (players[player_id]["hp"] > 0 or suicide_detonated)
                    and time.monotonic() >= players[player_id].get("stunned_until", 0.0)
                    and not (
                        mode == GAME_MODE_FLAGDOWN
                        and flagdown_series is not None
                        and flagdown_series.get("phase") != "active"
                    )
                ):
                    allowed_skills = {
                        "폭탄받아라!", "자폭", "매의 눈", "와드", "영혼탄환",
                        "그랩", "보호막", "은신", "텔포", "기절탄", "플레어건",
                    }
                    for skill_event in skill_events[:8]:
                        if not isinstance(skill_event, dict):
                            continue
                        skill_name = skill_event.get("skill")
                        try:
                            skill_x = float(skill_event.get("x"))
                            skill_y = float(skill_event.get("y"))
                        except (TypeError, ValueError):
                            continue
                        if (
                            skill_name not in allowed_skills
                            or not math.isfinite(skill_x)
                            or not math.isfinite(skill_y)
                            or not 0 <= skill_x < mode_map_dimensions(mode)[0] * 32
                            or not 0 <= skill_y < mode_map_dimensions(mode)[1] * 32
                        ):
                            continue
                        if mode == GAME_MODE_FLAGDOWN and flagdown_series is not None:
                            selected_skills = set(
                                flagdown_series["skill_loadouts"].get(
                                    player_id, {}
                                ).values()
                            )
                            if skill_name not in selected_skills:
                                continue
                            if skill_name in flagdown_series["banned_skills"].get(
                                player_id, set()
                            ):
                                continue
                            flagdown_series["used_skills"].setdefault(
                                player_id, set()
                            ).add(skill_name)
                        skill_event_request = skill_event
                        skill_event = {
                            "event_id": events["next_spectator_skill_event_id"],
                            "created_at": now_monotonic,
                            "player_id": player_id,
                            "skill": skill_name,
                            "x": skill_x,
                            "y": skill_y,
                        }
                        target_x = skill_event_request.get("target_x")
                        target_y = skill_event_request.get("target_y")
                        if (
                            isinstance(target_x, (int, float))
                            and isinstance(target_y, (int, float))
                            and math.isfinite(target_x)
                            and math.isfinite(target_y)
                            and 0 <= target_x < mode_map_dimensions(mode)[0] * 32
                            and 0 <= target_y < mode_map_dimensions(mode)[1] * 32
                        ):
                            skill_event["target_x"] = target_x
                            skill_event["target_y"] = target_y
                        events["spectator_skill_events"].append(skill_event)
                        events["next_spectator_skill_event_id"] += 1
                reported_used_skills = client_data.get(
                    "flagdown_used_skills", []
                )
                if (
                    mode == GAME_MODE_FLAGDOWN
                    and flagdown_series is not None
                    and flagdown_series.get("phase") == "active"
                    and reported_used_skills
                    and isinstance(reported_used_skills, list)
                ):
                    selected_skills = set(
                        flagdown_series["skill_loadouts"].get(
                            player_id, {}
                        ).values()
                    )
                    banned_skills = flagdown_series["banned_skills"].get(
                        player_id, set()
                    )
                    for skill_name in reported_used_skills[:8]:
                        if (
                            skill_name in selected_skills
                            and skill_name not in banned_skills
                        ):
                            flagdown_series["used_skills"].setdefault(
                                player_id, set()
                            ).add(skill_name)
                # 명중 판정은 개별 탄의 5초 제한을 검사하므로 정리는 주기적으로만 합니다.
                if now_monotonic >= events["next_bullet_cleanup"]:
                    events["next_bullet_cleanup"] = now_monotonic + 0.25
                    for field in ("verified_bullet_events", "client_bullet_tokens"):
                        events[field] = {
                            key: info for key, info in events[field].items()
                            if now_monotonic - info["created_at"] <= 5
                        }

            # 부활과 승패를 처리한 뒤 같은 시각을 기준으로 응답을 만듭니다.
            with player_lock:
                now_monotonic = time.monotonic()
                _expire_player_shields(now_monotonic)
                control = events["control"]
                control.prune(players, now_monotonic)
                if mode in (GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN):
                    for respawn_id in lobby.match_player_ids[mode]:
                        respawning_player = players.get(respawn_id)
                        respawn_at = (
                            respawning_player.get("deathmatch_respawn_at")
                            if respawning_player else None
                        )
                        if (
                            respawning_player
                            and respawning_player["hp"] <= 0
                            and respawn_at is not None
                            and now_monotonic >= respawn_at
                        ):
                            spawn_position = select_respawn_spawn(
                                mode,
                                respawn_id,
                                respawning_player.get("spawn_tiles", ()),
                                lobby.match_player_ids[mode],
                                players,
                                lobby,
                            )
                            if spawn_position is not None:
                                spawn_x, spawn_y = spawn_position
                                events["reverse"].until.pop(respawn_id, None)
                                control.movement[respawn_id] = Movement(now_monotonic)
                                respawning_player["posX"] = spawn_x * 32
                                respawning_player["posY"] = spawn_y * 32
                                if mode == GAME_MODE_DEATHMATCH:
                                    recent_spawns = respawning_player[
                                        "recent_spawn_points"
                                    ]
                                    recent_spawns.append((spawn_x, spawn_y))
                                    del recent_spawns[:-3]
                                respawning_player["magazine_ammo"] = WEAPONS[
                                    respawning_player["weapon_id"]
                                ].magazine_size
                                respawning_player["hp"] = PLAYER_MAX_HP
                                respawning_player["stunned_until"] = 0.0
                                respawning_player["shield_hp"] = 0
                                respawning_player["shield_active"] = False
                                respawning_player["shield_expires_at"] = 0.0
                                respawning_player["shield_token"] = max(
                                    respawning_player.get("shield_token", 0),
                                    respawning_player.get("last_reported_shield_token", 0),
                                ) + 1
                                respawning_player["deathmatch_respawn_at"] = None

                match_player_ids = lobby.match_player_ids[mode]
                alive_ids = [
                    active_id for active_id in match_player_ids
                    if active_id in players and players[active_id]["hp"] > 0
                ]
                winner_ids = completed_match_winner_ids.get(mode)
                if (
                    winner_ids is None
                    and mode == GAME_MODE_FLAGDOWN
                    and lobby.started[mode]
                ):
                    flagdown_series = events["flagdown_series"]
                    if flagdown_series["phase"] == "active":
                        previous_update = events["flagdown_updated_at"]
                        events["flagdown_updated_at"] = now_monotonic
                        capture_elapsed = (
                            min(0.25, max(0.0, now_monotonic - previous_update))
                            if previous_update is not None
                            else 0.0
                        )
                        map_width, map_height = mode_map_dimensions(mode)
                        center_x = map_width * 32 / 2
                        center_y = map_height * 32 / 2
                        present_teams = set()
                        active_match_ids = (
                            set(match_player_ids)
                            & lobby.active_player_ids(mode)
                        )
                        for active_id in active_match_ids:
                            candidate = players.get(active_id)
                            team_id = lobby.team_for(active_id)
                            if (
                                candidate is None
                                or candidate["hp"] <= 0
                                or team_id not in events["flagdown_progress"]
                            ):
                                continue
                            try:
                                player_x = float(candidate.get("posX", 0)) + 36
                                player_y = float(candidate.get("posY", 0)) + 36
                            except (TypeError, ValueError):
                                continue
                            if (
                                math.isfinite(player_x)
                                and math.isfinite(player_y)
                                and (player_x - center_x) ** 2 + (player_y - center_y) ** 2
                                <= FLAGDOWN_CAPTURE_RADIUS ** 2
                            ):
                                present_teams.add(team_id)
                        if len(present_teams) == 1 and capture_elapsed:
                            capturing_team = next(iter(present_teams))
                            events["flagdown_progress"][capturing_team] = min(
                                FLAGDOWN_CAPTURE_GOAL,
                                events["flagdown_progress"][capturing_team]
                                + capture_elapsed * FLAGDOWN_CAPTURE_RATE,
                            )
                        winning_team = next(
                            (
                                team_id
                                for team_id, progress in events["flagdown_progress"].items()
                                if progress >= FLAGDOWN_CAPTURE_GOAL
                            ),
                            None,
                        )
                        round_elapsed_ms = max(
                            0,
                            round((now_monotonic - flagdown_series["round_started_at"]) * 1000),
                        )
                        round_finished = (
                            winning_team is not None
                            or round_elapsed_ms >= flagdown_series["round_duration_ms"]
                        )
                        if round_finished:
                            outcome = resolve_flagdown_round(
                                flagdown_series,
                                events["flagdown_progress"],
                                now_monotonic,
                            )
                            if outcome:
                                events["achievements"].flagdown_end(flagdown_series, lobby.team_assignments)
                            carry_forward_used_flagdown_skills(flagdown_series)
                            if outcome == "result":
                                events["control"].clear()
                                events["reverse"] = ReverseRound()
                                events["armed_bombs"].clear()
                                events["flagdown_progress"] = {0: 0.0, 1: 0.0}
                                events["flagdown_updated_at"] = None
                                events["damage_events"].clear()
                                events["kill_events"].clear()
                                events["mines"].clear()
                                events["mine_hit_authorizations"].clear()
                                events["mine_blast_events"].clear()
                                events["bullet_events"].clear()
                                events["verified_bullet_events"].clear()
                                events["client_bullet_tokens"].clear()
                                events["linked_clones"].clear()
                                events["weapon_effect_events"].clear()
                                events["spectator_skill_events"].clear()
                                events["supply_drops"].clear()
                            elif outcome in ("complete", "draw"):
                                winning_team = flagdown_series.get("winner_team")
                                winner_ids = (
                                    [
                                        match_id
                                        for match_id in match_player_ids
                                        if lobby.team_for(match_id) == winning_team
                                    ]
                                    if winning_team is not None
                                    else []
                                )
                                completed_match_winner_ids[mode] = winner_ids
                                result_pending_player_ids[mode] = (
                                    set(match_player_ids)
                                    & lobby.active_player_ids(mode)
                                    & players.keys()
                                )
                if (
                    winner_ids is None
                    and mode == GAME_MODE_DEATHMATCH
                    and lobby.started[mode]
                    and lobby.status(player_id, mode).get("elapsed_ms", 0)
                    >= DEATHMATCH_DURATION_MS
                ):
                    active_match_ids = (
                        set(match_player_ids)
                        & lobby.active_player_ids(mode)
                        & players.keys()
                    )
                    scores = {
                        match_id: events["kill_scores"].get(match_id, 0)
                        for match_id in active_match_ids
                    }
                    highest_score = max(scores.values(), default=0)
                    winner_ids = [
                        match_id for match_id, score in scores.items()
                        if score == highest_score
                    ]
                    completed_match_winner_ids[mode] = winner_ids
                    result_pending_player_ids[mode] = active_match_ids
                    events["achievements"].deathmatch_end(winner_ids, scores)
                active_match_player_ids = (
                    set(match_player_ids)
                    & lobby.active_player_ids(mode)
                    & players.keys()
                )
                last_match_player = get_last_match_player(
                    mode,
                    lobby.started[mode],
                    active_match_player_ids,
                )
                if winner_ids is None and last_match_player is not None:
                    winner_ids = [last_match_player]
                    completed_match_winner_ids[mode] = winner_ids
                    result_pending_player_ids[mode] = set(active_match_player_ids)
                if winner_ids is None and get_game_mode(mode).elimination and (
                    lobby.started[mode]
                        and len(match_player_ids) >= get_game_mode(mode).min_players
                        and len(alive_ids) == 1
                ):
                    winner_ids = [alive_ids[0]]
                    completed_match_winner_ids[mode] = winner_ids
                    result_pending_player_ids[mode] = (
                        set(match_player_ids)
                        & lobby.active_player_ids(mode)
                        & players.keys()
                    )
                if winner_ids is not None:
                    control.clear()
                    events["armed_bombs"].clear()
                    events["reverse"] = ReverseRound()
                snapshot = _match_snapshot(
                    mode, events, player_id, session, lobby_state, now_monotonic,
                    spectator=False, compact=client_data.get("shared_snapshot") is True,
                )
            _deliver_achievements(events, player_id, snapshot)
            conn.sendall(protocol.dumps(snapshot))
            if winner_ids is not None:
                _finish_result_delivery(mode, player_id)
    except Exception as e:
        import traceback
        location = traceback.extract_tb(e.__traceback__)[-1]
        print(f"[네트워크 오류] 플레이어 {player_id}번: {type(e).__name__} "
              f"{location.name} ({location.filename}:{location.lineno})")
    finally:
        print(f"[퇴장] 플레이어 {player_id}번 접속 종료")

        if achievement_store:
            achievement_store.flush()
        with player_lock:
            mode = lobby.mode_for(player_id)
            if mode is not None:
                match_events[mode]["achievements"].members.pop(player_id, None)
                match_events[mode]["sent_event_ids"].pop(player_id, None)
                match_events[mode]["control"].leave(player_id)
                match_events[mode]["reverse"].leave(player_id)
            if session.admin:
                admin_access.logout(player_id, (e["control"] for e in match_events.values()))
                print(f"[관리자] {player_id} disconnected")
            players.pop(player_id, None)
            lobby.leave(player_id)
            if mode is not None and not lobby.active_player_ids(mode):
                reset_match_events(mode)
            for pending_mode, pending_ids in tuple(result_pending_player_ids.items()):
                pending_ids.discard(player_id)
                if not pending_ids and pending_mode in completed_match_winner_ids:
                    lobby.finish_match(pending_mode)
                    completed_match_winner_ids.pop(pending_mode, None)
                    result_pending_player_ids.pop(pending_mode, None)
                    reset_match_events(pending_mode)

        current_count = update_player_count(-1)
        print(f"[카운트] 현재 접속 인원: {current_count}")
        conn.close()


def get_leaderboard_snapshot():
    with player_lock:
        game_modes = get_game_modes()
        started_modes = {
            mode for mode, started in lobby.started.items() if started
        }
        active_player_ids = {
            definition.mode_id: (
                lobby.active_player_ids(definition.mode_id)
                & lobby.match_player_ids[definition.mode_id]
            )
            for definition in game_modes
            if definition.mode_id in started_modes
        }
        snapshot = build_leaderboard_snapshot(
            game_modes,
            started_modes,
            active_player_ids,
            players,
            match_events,
            team_assignments=lobby.team_assignments,
        )
    if achievement_store:
        achievement_store.flush()
        snapshot["achievements"] = achievement_store.snapshot()["achievements"]
    return snapshot

def main():
    global auth, tls_context, achievement_store
    profile = ONLINE_PROFILE or {}
    local_bind = "127.0.0.1" if LOCAL_TLS_DIR is not None else "0.0.0.0"
    bind_ip = os.getenv("SANS_BIND") or profile.get("host", local_bind)
    port = int(os.getenv("SANS_PORT", profile.get("port", SERVER_PORT)))
    # A public game profile must never start a plaintext or localhost-TLS server.
    online = bool(profile) or (LOCAL_TLS_DIR is not None and bind_ip != local_bind)
    tls_context, auth = load_security(LOCAL_TLS_DIR, online=online)
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind((bind_ip, port))
    server.listen()
    try:
        achievement_store = AchievementStore()
        for events in match_events.values():
            events["achievements"].store = achievement_store
    except (sqlite3.Error, OSError) as error:
        print(f"[도전과제] 저장소를 열지 못해 도전과제만 비활성화합니다. {error}")
    advertised_ip = profile.get("host", bind_ip if bind_ip != "0.0.0.0" else SERVER_IP)
    print(f"서버 시작: {advertised_ip}:{port} (수신 주소 {bind_ip})")
    print(f"TLS={bool(tls_context)} / 관리자 인증={auth.enabled}")
    if not auth.normal:
        print("일반 관리자 인증이 꺼져 있습니다. 서버에서 python AdminAuth.py로 admin.private.json을 생성하세요.")
    if not auth.superuser:
        print("최상위 관리자 인증이 꺼져 있습니다. 서버에서 python AdminAuth.py --super로 설정하세요.")
    if bind_ip == "127.0.0.1":
        print("로컬 전용 서버입니다. 다른 PC에서 접속하려면 README.md의 LAN 설정을 확인하세요.")

    print("[서버 켜짐] 클라이언트 연결을 기다리는 중...")

    try:
        leaderboard_api = LeaderboardHTTPServer(
            (local_bind, LEADERBOARD_PORT),
            None,
            get_leaderboard_snapshot,
        )
    except OSError as error:
        print(f"[랭킹 API 시작 실패] {local_bind}:{LEADERBOARD_PORT}: {error}")
    else:
        threading.Thread(
            target=leaderboard_api.serve_forever,
            daemon=True,
        ).start()
        leaderboard_host = local_bind if LOCAL_TLS_DIR is not None else advertised_ip
        print(
            f"[랭킹 API] 읽기 전용 주소: "
            f"http://{leaderboard_host}:{LEADERBOARD_PORT}/api/leaderboard"
        )

    try:
        while True:
            conn, addr = server.accept()
            player_id = generate_player_id()
            current_count = update_player_count(1)
            print(f"[접속] 새로운 플레이어 (ID: {player_id})")
            print(f"[카운트] 현재 접속 인원: {current_count}")
            threading.Thread(target=handle_client, args=(conn, player_id), daemon=True).start()
    finally:
        if achievement_store:
            achievement_store.close()


if __name__ == "__main__":
    main()
