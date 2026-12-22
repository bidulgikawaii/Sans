import time
import random

from Config import (
    GAME_MODE_DEBUG,
    GAME_MODE_DEATHMATCH,
    GAME_MODE_FLAGDOWN,
    GAME_MODE_NORMAL,
    FLAGDOWN_TEAM_SPAWN_TILES,
    FLAGDOWN_MAP_HEIGHT_TILES,
    FLAGDOWN_MAP_WIDTH_TILES,
    FLAGDOWN_LARGE_MAP_HEIGHT_TILES,
    FLAGDOWN_LARGE_MAP_WIDTH_TILES,
    flagdown_team_spawn_tiles,
    LOBBY_START_DELAY_MS,
    MAP_HEIGHT_TILES,
    MAP_SIZE_OPTIONS,
    MAP_WIDTH_TILES,
    MAX_PLAYERS,
)
from GameModes import get_game_mode, get_game_modes, is_game_mode_registered


class LobbyState:
    """접속 중인 사용자와 실제 게임 대기열을 분리해 관리합니다."""

    def __init__(self):
        self.modes = {}
        self.ready_players = set()
        mode_ids = (mode.mode_id for mode in get_game_modes())
        self.started = {mode_id: False for mode_id in mode_ids}
        self.start_at = {mode_id: None for mode_id in self.started}
        self.started_at = {mode_id: None for mode_id in self.started}
        self.match_player_ids = {mode_id: set() for mode_id in self.started}
        self.world_seeds = {mode_id: None for mode_id in self.started}
        self.world_weather = {mode_id: None for mode_id in self.started}
        self.map_options = {mode_id: [] for mode_id in self.started}
        self.map_votes = {mode_id: {} for mode_id in self.started}
        self.host_ids = {mode_id: None for mode_id in self.started}
        # Player ID is the key so team lookup stays direct and stable for the match.
        self.team_assignments = {}
        self.team_preferences = {}
        self.player_names = {}

    def _player_ids(self, mode):
        return {player_id for player_id, player_mode in self.modes.items() if player_mode == mode}

    def _can_start(self, mode):
        player_ids = self._player_ids(mode)
        return (
            len(player_ids) >= get_game_mode(mode).min_players
            and bool(player_ids)
            and player_ids.issubset(self.ready_players)
            and self._teams_ready(mode)
        )

    def _teams_ready(self, mode):
        if mode != GAME_MODE_FLAGDOWN:
            return True
        player_ids = self._player_ids(mode)
        if not player_ids or not player_ids.issubset(self.team_preferences):
            return False
        teams = {self.team_preferences[player_id] for player_id in player_ids}
        return teams == {0, 1}

    def _refresh_start_countdown(self, mode):
        if self.started[mode]:
            return
        if self._can_start(mode):
            if self.start_at[mode] is None:
                self.start_at[mode] = time.monotonic() + LOBBY_START_DELAY_MS / 1000
        else:
            self.start_at[mode] = None

    def _update_start_state(self, mode):
        start_at = self.start_at[mode]
        if start_at is not None and time.monotonic() >= start_at:
            if not self._can_start(mode):
                self.start_at[mode] = None
                return
            self.started[mode] = True
            self.started_at[mode] = time.monotonic()
            self.start_at[mode] = None
            # 시작 시점의 인원만 경기 참가자로 고정해 이후 접속자가 진행 중인 경기에 끼지 못하게 합니다.
            self.match_player_ids[mode] = self._player_ids(mode)
            if mode == GAME_MODE_FLAGDOWN:
                assignments = {
                    player_id: team_id
                    for player_id, team_id in self.team_preferences.items()
                    if player_id in self.match_player_ids[mode]
                }
                self.team_assignments = assignments

    def join(self, player_id, mode, debug_enabled=False, player_name=None):
        if not is_game_mode_registered(mode):
            mode = GAME_MODE_NORMAL
        if debug_enabled:
            mode = GAME_MODE_DEBUG
        self._update_start_state(mode)
        current_mode = self.modes.get(player_id)
        if current_mode != mode and len(self._player_ids(mode)) >= MAX_PLAYERS:
            return False
        if self.started[mode] and (
            current_mode != mode or player_id not in self.match_player_ids[mode]
        ):
            return False
        if current_mode != mode and self.start_at[mode] is not None:
            return False
        if current_mode is not None and current_mode != mode:
            self.ready_players.discard(player_id)
            self.match_player_ids[current_mode].discard(player_id)
            self.map_votes[current_mode].pop(player_id, None)
            self.team_preferences.pop(player_id, None)
            self._refresh_host(current_mode)
        self.modes[player_id] = mode
        if current_mode != mode:
            self._refresh_host(mode)
        if player_name:
            self.player_names[player_id] = str(player_name)[:16]
        if self.world_seeds[mode] is None:
            randomizer = random.SystemRandom()
            first_seed = randomizer.getrandbits(32)
            size_options = (
                (
                    tuple(
                        {
                            "size": "small",
                            "label": f"소형 맵 {index + 1}",
                            "width": FLAGDOWN_MAP_WIDTH_TILES,
                            "height": FLAGDOWN_MAP_HEIGHT_TILES,
                        }
                        for index in range(2)
                    )
                    + (
                        {
                            "size": "large",
                            "label": "대형 맵",
                            "width": FLAGDOWN_LARGE_MAP_WIDTH_TILES,
                            "height": FLAGDOWN_LARGE_MAP_HEIGHT_TILES,
                        },
                    )
                )
                if mode == GAME_MODE_FLAGDOWN
                else MAP_SIZE_OPTIONS
            )
            self.map_options[mode] = [
                {
                    "id": f"map_{index + 1}",
                    **size_option,
                    "seed": first_seed + index,
                }
                for index, size_option in enumerate(size_options)
            ]
            if mode == GAME_MODE_DEATHMATCH:
                selected_option = randomizer.choice(self.map_options[mode])
            else:
                default_index = 0 if mode == GAME_MODE_FLAGDOWN else 1
                selected_option = self.map_options[mode][default_index]
            self.world_seeds[mode] = selected_option["seed"]
            self.world_weather[mode] = random.SystemRandom().choice(("rain", "snow"))
        return True

    def vote_map(self, player_id, map_id):
        mode = self.mode_for(player_id)
        if (
            mode is None
            or mode == GAME_MODE_DEATHMATCH
            or self.started[mode]
            or self.start_at[mode] is not None
        ):
            return False
        if not isinstance(map_id, str):
            return False
        if map_id not in {option["id"] for option in self.map_options[mode]}:
            return False
        if mode == GAME_MODE_FLAGDOWN:
            if player_id != self.host_ids[mode]:
                return False
            selected = next(
                (
                    option
                    for option in self.map_options[mode]
                    if option["id"] == map_id
                ),
                None,
            )
            if selected is None:
                return False
            self.world_seeds[mode] = selected["seed"]
            return True
        self.map_votes[mode][player_id] = map_id
        self._refresh_world_seed(mode)
        return True

    def set_map(self, player_id, map_id):
        """방장 전용으로 플래그다운 전장을 선택합니다."""
        return self.vote_map(player_id, map_id)

    def set_team(self, player_id, team_id):
        mode = self.mode_for(player_id)
        if (
            mode != GAME_MODE_FLAGDOWN
            or self.started[mode]
            or self.start_at[mode] is not None
            or (
                team_id is not None
                and (
                    isinstance(team_id, bool)
                    or team_id not in (0, 1)
                )
            )
        ):
            return False
        if team_id is None:
            self.team_preferences.pop(player_id, None)
            self.ready_players.discard(player_id)
            self._refresh_start_countdown(mode)
            return True
        selected_count = sum(
            selected_team == team_id and selected_id != player_id
            for selected_id, selected_team in self.team_preferences.items()
        )
        if selected_count >= len(FLAGDOWN_TEAM_SPAWN_TILES[team_id]):
            return False
        self.team_preferences[player_id] = team_id
        self.ready_players.discard(player_id)
        self._refresh_start_countdown(mode)
        return True

    def _refresh_host(self, mode):
        player_ids = sorted(self._player_ids(mode))
        if not player_ids:
            self.host_ids[mode] = None
        else:
            self.host_ids[mode] = random.choice(player_ids)

    def _refresh_world_seed(self, mode):
        options = self.map_options[mode]
        if not options or self.started[mode]:
            return
        if mode in (GAME_MODE_FLAGDOWN, GAME_MODE_DEATHMATCH):
            return
        vote_counts = {
            option["id"]: sum(vote == option["id"] for vote in self.map_votes[mode].values())
            for option in options
        }
        max_votes = max(vote_counts.values(), default=0)
        winners = [
            option for option in options if vote_counts[option["id"]] == max_votes
        ]
        host_vote = self.map_votes[mode].get(self.host_ids[mode])
        selected = next(
            (option for option in winners if option["id"] == host_vote),
            None,
        )
        if selected is None:
            selected = next(
                (option for option in winners if option["seed"] == self.world_seeds[mode]),
                winners[0],
            )
        self.world_seeds[mode] = selected["seed"]

    def map_dimensions(self, mode):
        selected = next(
            (
                option for option in self.map_options[mode]
                if option["seed"] == self.world_seeds[mode]
            ),
            None,
        )
        if selected is None:
            if mode == GAME_MODE_FLAGDOWN:
                return FLAGDOWN_MAP_WIDTH_TILES, FLAGDOWN_MAP_HEIGHT_TILES
            return MAP_WIDTH_TILES, MAP_HEIGHT_TILES
        return selected["width"], selected["height"]

    def set_ready(self, player_id, ready):
        mode = self.mode_for(player_id)
        if mode is None or self.started[mode]:
            return False
        self._update_start_state(mode)
        if self.started[mode]:
            return False
        if ready and (
            len(self._player_ids(mode)) < get_game_mode(mode).min_players
            or not self._teams_ready(mode)
        ):
            return False
        if ready:
            self.ready_players.add(player_id)
        else:
            self.ready_players.discard(player_id)

        self._refresh_start_countdown(mode)
        return True

    def leave(self, player_id):
        mode = self.modes.pop(player_id, None)
        self.ready_players.discard(player_id)
        self.player_names.pop(player_id, None)
        self.team_preferences.pop(player_id, None)
        self.team_assignments.pop(player_id, None)
        if mode is None:
            return
        self.match_player_ids[mode].discard(player_id)
        self.map_votes[mode].pop(player_id, None)
        self._refresh_host(mode)
        if not self.started[mode]:
            self._refresh_world_seed(mode)
        self._refresh_start_countdown(mode)
        if not self._player_ids(mode):
            self.started[mode] = False
            self.start_at[mode] = None
            self.started_at[mode] = None
            self.match_player_ids[mode].clear()
            self.world_seeds[mode] = None
            self.world_weather[mode] = None
            self.map_options[mode] = []
            self.map_votes[mode].clear()
            self.host_ids[mode] = None
            if mode == GAME_MODE_FLAGDOWN:
                self.team_assignments.clear()

    def cancel(self, mode):
        """해당 모드의 대기열과 진행 중 매치를 전체 참가자 대상으로 취소합니다."""
        player_ids = self._player_ids(mode)
        for player_id in player_ids:
            self.modes.pop(player_id, None)
            self.ready_players.discard(player_id)
            self.player_names.pop(player_id, None)
            self.team_preferences.pop(player_id, None)
            self.team_assignments.pop(player_id, None)
        self.started[mode] = False
        self.start_at[mode] = None
        self.started_at[mode] = None
        self.match_player_ids[mode].clear()
        self.world_seeds[mode] = None
        self.world_weather[mode] = None
        self.map_options[mode] = []
        self.map_votes[mode].clear()
        self.host_ids[mode] = None
        if mode == GAME_MODE_FLAGDOWN:
            self.team_assignments.clear()
            self.team_preferences.clear()
        return player_ids

    def finish_match(self, mode=GAME_MODE_NORMAL):
        """경기 결과가 확정되면 다음 대기열을 위한 상태를 비웁니다."""
        for player_id in self._player_ids(mode):
            self.modes.pop(player_id, None)
            self.ready_players.discard(player_id)
            self.player_names.pop(player_id, None)
            self.team_preferences.pop(player_id, None)
            self.team_assignments.pop(player_id, None)
        self.started[mode] = False
        self.start_at[mode] = None
        self.started_at[mode] = None
        self.match_player_ids[mode].clear()
        self.world_seeds[mode] = None
        self.world_weather[mode] = None
        self.map_options[mode] = []
        self.map_votes[mode].clear()
        self.host_ids[mode] = None
        if mode == GAME_MODE_FLAGDOWN:
            self.team_assignments.clear()
            self.team_preferences.clear()

    def mode_for(self, player_id):
        return self.modes.get(player_id)

    def team_for(self, player_id):
        """대기 중 선택한 팀을 보여주고, 시작 시 확정한 팀을 유지합니다."""
        mode = self.mode_for(player_id)
        if mode != GAME_MODE_FLAGDOWN:
            return None
        if self.started[mode]:
            return self.team_assignments.get(player_id)
        return self.team_preferences.get(player_id)

    def team_spawn_index(self, player_id):
        """팀 내부의 고정 순번을 반환해 같은 팀 스폰 지점을 유지합니다."""
        team_id = self.team_for(player_id)
        if team_id is None:
            return None
        members = sorted(
            player_id
            for player_id, assigned_team in self.team_assignments.items()
            if assigned_team == team_id
        )
        if not self.started[GAME_MODE_FLAGDOWN]:
            members = sorted(
                player_id
                for player_id in self._player_ids(GAME_MODE_FLAGDOWN)
                if self.team_for(player_id) == team_id
            )
        try:
            return members.index(player_id)
        except ValueError:
            return None

    def team_spawn_tile(self, player_id):
        team_id = self.team_for(player_id)
        spawn_index = self.team_spawn_index(player_id)
        map_width, map_height = self.map_dimensions(GAME_MODE_FLAGDOWN)
        team_spawns = flagdown_team_spawn_tiles(
            map_width,
            map_height,
        ).get(team_id)
        if team_spawns is None or spawn_index is None or spawn_index >= len(team_spawns):
            return None
        return team_spawns[spawn_index]

    def active_player_ids(self, mode=None):
        return self._player_ids(mode) if mode is not None else set(self.modes)

    def visible_player_ids(self, player_id):
        """훈련장 플레이어는 일반전 스냅샷과 서로 섞이지 않게 합니다."""
        mode = self.mode_for(player_id)
        return self._player_ids(mode) if mode is not None else set()

    def zone_enabled_for(self, player_id):
        mode_id = self.mode_for(player_id)
        return bool(mode_id and get_game_mode(mode_id).zone_enabled)

    def match_status(self, mode):
        """게임 중에는 로비 명단, 투표 결과와 팀별 인원을 다시 만들지 않습니다."""
        self._update_start_state(mode)
        if not self.started[mode]:
            self._refresh_world_seed(mode)
        started_at = self.started_at[mode]
        return {
            "elapsed_ms": max(0, round((time.monotonic() - started_at) * 1000)) if started_at else 0,
            "weather": self.world_weather[mode],
        }

    def status(self, player_id=None, mode=None):
        if mode is None:
            mode = self.mode_for(player_id) if player_id is not None else GAME_MODE_NORMAL
        mode = mode if is_game_mode_registered(mode) else GAME_MODE_NORMAL
        match = self.match_status(mode)
        start_at = self.start_at[mode]
        countdown_ms = max(0, round((start_at - time.monotonic()) * 1000)) if start_at else 0
        player_ids = self._player_ids(mode)
        ready_count = len(player_ids & self.ready_players)
        total_players = len(player_ids)
        vote_counts = {
            option["id"]: (
                sum(vote == option["id"] for vote in self.map_votes[mode].values())
                if mode != GAME_MODE_FLAGDOWN
                else 0
            )
            for option in self.map_options[mode]
        }
        selected_option = next(
            (
                option
                for option in self.map_options[mode]
                if option["seed"] == self.world_seeds[mode]
            ),
            None,
        )
        selected_map = selected_option["id"] if selected_option else None
        min_required = get_game_mode(mode).min_players
        can_confirm = (
            total_players >= min_required
            and self._teams_ready(mode)
            and not self.started[mode]
        )
        all_ready = (
            bool(total_players)
            and ready_count == total_players
            and total_players >= min_required
            and self._teams_ready(mode)
        )
        return {
            "type": "lobby_status",
            "count": total_players,
            "max_players": MAX_PLAYERS,
            "min_players": min_required,
            "mode": mode,
            "started": self.started[mode],
            "world_seed": self.world_seeds[mode],
            **match,
            "map_size": selected_option["size"] if selected_option else "medium",
            "map_dimensions": self.map_dimensions(mode),
            "map_options": [
                {
                    "id": option["id"],
                    "label": option["label"],
                    "votes": vote_counts[option["id"]],
                }
                for option in self.map_options[mode]
            ],
            "selected_map": selected_map,
            "map_vote": (
                None
                if mode == GAME_MODE_FLAGDOWN
                else self.map_votes[mode].get(player_id) if player_id is not None else None
            ),
            "host_id": self.host_ids[mode],
            "is_host": player_id is not None and player_id == self.host_ids[mode],
            "player_id": player_id,
            "players": [
                {
                    "id": active_id,
                    "name": self.player_names.get(active_id, f"유저_{active_id}"),
                    "team_id": self.team_for(active_id),
                    "confirmed": active_id in self.ready_players,
                }
                for active_id in sorted(player_ids)
            ],
            "team_counts": {
                team_id: sum(self.team_for(active_id) == team_id for active_id in player_ids)
                for team_id in (0, 1)
            },
            "accepting_players": not self.started[mode] and start_at is None,
            "countdown_ms": countdown_ms,
            "ready_count": ready_count,
            "all_ready": all_ready,
            "can_confirm": can_confirm,
            "confirmed": player_id in self.ready_players if player_id is not None else False,
            "team_id": self.team_for(player_id) if player_id is not None else None,
            "team_spawn_index": (
                self.team_spawn_index(player_id) if player_id is not None else None
            ),
            "spawn_tile": (
                self.team_spawn_tile(player_id)
                if mode == GAME_MODE_FLAGDOWN and player_id is not None
                else None
            ),
        }
