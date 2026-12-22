"""Server-side round and set progression for flagdown matches."""

import math
import random
from Config import (
    FLAGDOWN_MAX_ROUNDS,
    FLAGDOWN_PICK_DURATION_MS,
    FLAGDOWN_PICK_REVEAL_DURATION_MS,
    FLAGDOWN_ROUND_DURATION_MS,
    FLAGDOWN_SKILL_NAMES,
    FLAGDOWN_SET_WINS_REQUIRED,
)


def new_flagdown_series(started_at, player_ids=()):
    return {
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


def begin_flagdown_pick_reveal(series, now):
    if series.get("phase") != "pick":
        return False
    series["phase"] = "reveal"
    series["pick_reveal_started_at"] = now
    return True


def flagdown_pick_reveal_remaining_ms(series, now):
    started_at = series.get("pick_reveal_started_at")
    if series.get("phase") != "reveal" or started_at is None:
        return 0
    elapsed_ms = max(0, round((now - started_at) * 1000))
    return max(0, FLAGDOWN_PICK_REVEAL_DURATION_MS - elapsed_ms)


def flagdown_pick_remaining_ms(series, now):
    if series.get("phase") != "pick":
        return 0
    started_at = series.get("pick_started_at")
    if started_at is None:
        return 0
    elapsed_ms = max(0, round((now - started_at) * 1000))
    return max(0, FLAGDOWN_PICK_DURATION_MS - elapsed_ms)


def accept_flagdown_skill_loadout(raw_loadout, banned_skills):
    """Keep only unique, registered skills the player may still pick."""
    if not isinstance(raw_loadout, dict):
        return {}
    banned_skills = set(banned_skills or ())
    accepted = {}
    for slot_name in ("Q", "E", "T"):
        skill_name = raw_loadout.get(slot_name)
        if (
            skill_name in FLAGDOWN_SKILL_NAMES
            and skill_name not in banned_skills
            and skill_name not in accepted.values()
        ):
            accepted[slot_name] = skill_name
    return accepted


def expire_flagdown_pick(series, active_ids, now, rng=None):
    if flagdown_pick_remaining_ms(series, now) > 0:
        return False

    rng = rng or random.SystemRandom()
    for player_id in active_ids:
        banned = series.setdefault("banned_skills", {}).get(player_id, set())
        loadout = series.setdefault("skill_loadouts", {}).setdefault(player_id, {})
        completed = accept_flagdown_skill_loadout(loadout, banned)
        selected = set(completed.values())
        remaining = [
            skill_name
            for skill_name in FLAGDOWN_SKILL_NAMES
            if skill_name not in banned and skill_name not in selected
        ]
        empty_slots = [
            slot_name for slot_name in ("Q", "E", "T")
            if slot_name not in completed
        ]
        auto_picks = rng.sample(remaining, min(len(empty_slots), len(remaining)))
        for slot_name, skill_name in zip(empty_slots, auto_picks):
            completed[slot_name] = skill_name
        automatically_selected = set(completed.values()) - selected
        if automatically_selected:
            series.setdefault("auto_selected_skills", {}).setdefault(
                player_id, set()
            ).update(automatically_selected)
        series["skill_loadouts"][player_id] = completed
        if len(completed) >= min(3, len(set(FLAGDOWN_SKILL_NAMES) - banned)):
            series.setdefault("pick_ready_players", set()).add(player_id)

    series["pick_started_at"] = None
    return begin_flagdown_pick_reveal(series, now)


def begin_next_flagdown_pick(series, now=None):
    if series.get("phase") != "result":
        return False
    carry_forward_used_flagdown_skills(series)
    series["round_number"] += 1
    series["round_duration_ms"] = FLAGDOWN_ROUND_DURATION_MS
    series["phase"] = "pick"
    series["round_started_at"] = None
    series["pick_reveal_started_at"] = None
    series["skill_loadouts"] = {}
    series["auto_selected_skills"] = {
        player_id: set() for player_id in series.get("auto_selected_skills", {})
    }
    series["pick_ready_players"].clear()
    series["result_ready_players"].clear()
    series["pick_started_at"] = now
    return True


def carry_forward_used_flagdown_skills(series):
    player_ids = (
        set(series.get("used_skills", {}))
        | set(series.get("auto_selected_skills", {}))
        | set(series.get("skill_loadouts", {}))
    )
    for player_id in player_ids:
        picked_skills = {
            skill
            for skill in series.get("skill_loadouts", {}).get(player_id, {}).values()
            if skill in FLAGDOWN_SKILL_NAMES
        }
        series.setdefault("banned_skills", {}).setdefault(player_id, set()).update(
            series.get("used_skills", {}).get(player_id, set()) | picked_skills
        )
        series["banned_skills"][player_id].update(
            series.get("auto_selected_skills", {}).get(player_id, set())
        )
