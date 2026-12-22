"""Server-side round and set progression for flagdown matches."""

import math
import uuid
from Config import (
    FLAGDOWN_MAX_ROUNDS,
    FLAGDOWN_ROUND_DURATION_MS,
    FLAGDOWN_SKILL_NAMES,
    FLAGDOWN_SET_WINS_REQUIRED,
)
from FlagdownSkillSelection import (
    accept_flagdown_skill_loadout,
    begin_flagdown_pick_reveal,
    begin_next_flagdown_pick,
    carry_forward_used_flagdown_skills,
    expire_flagdown_pick,
    flagdown_pick_remaining_ms,
    flagdown_pick_reveal_remaining_ms,
)

def new_flagdown_series(started_at, player_ids=()):
    return {
        "series_id": uuid.uuid4().hex,
        "round_number": 1,
        "phase": "pick",
        "round_started_at": None,
        "round_duration_ms": FLAGDOWN_ROUND_DURATION_MS,
        "pick_reveal_started_at": None,
        "pick_started_at": started_at,
        "round_wins": {0: 0, 1: 0},
        "round_results": [],
        "used_skills": {player_id: set() for player_id in player_ids},
        "auto_selected_skills": {player_id: set() for player_id in player_ids},
        "banned_skills": {player_id: set() for player_id in player_ids},
        "skill_loadouts": {},
        "pick_ready_players": set(),
        "result_ready_players": set(),
    }


def resolve_flagdown_round(series, progress, now):
    """Record the current round and decide whether the set continues."""
    if series.get("phase") != "active":
        return None

    blue_score = float(progress.get(0, progress.get("0", 0)))
    red_score = float(progress.get(1, progress.get("1", 0)))
    if math.isclose(blue_score, red_score, abs_tol=1e-6):
        winner_team = None
    else:
        winner_team = 0 if blue_score > red_score else 1

    round_number = series["round_number"]
    series["round_results"].append({
        "round": round_number,
        "winner_team": winner_team,
        "progress": {0: blue_score, 1: red_score},
    })
    if winner_team is not None:
        series["round_wins"][winner_team] += 1

    if (
        winner_team is not None
        and series["round_wins"][winner_team] >= FLAGDOWN_SET_WINS_REQUIRED
    ):
        series["phase"] = "complete"
        series["winner_team"] = winner_team
        series["match_draw"] = False
        return "complete"

    if round_number >= FLAGDOWN_MAX_ROUNDS:
        if series["round_wins"][0] == series["round_wins"][1]:
            series["phase"] = "complete"
            series["winner_team"] = None
            series["match_draw"] = True
            return "draw"
        series["winner_team"] = max(
            series["round_wins"], key=series["round_wins"].get
        )
        series["phase"] = "complete"
        series["match_draw"] = False
        return "complete"

    series["phase"] = "result"
    series["round_result"] = series["round_results"][-1]
    series["result_ready_players"].clear()
    return "result"


def start_next_flagdown_round(series, now):
    phase = series.get("phase")
    if phase == "reveal":
        if flagdown_pick_reveal_remaining_ms(series, now) > 0:
            return False
    elif phase != "pick":
        return False
    series["phase"] = "active"
    series["round_started_at"] = now
    series["pick_reveal_started_at"] = None
    series["pick_ready_players"].clear()
    selected_skills = {
        player_id: {
            skill
            for skill in series.get("skill_loadouts", {}).get(player_id, {}).values()
            if skill in FLAGDOWN_SKILL_NAMES
        }
        for player_id in (
            set(series.get("used_skills", {}))
            | set(series.get("skill_loadouts", {}))
        )
    }
    series["used_skills"] = selected_skills
    return True

