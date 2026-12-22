"""플래그다운 라운드의 스킬 선택, 자동 선택, 밴 처리를 담당합니다."""

import random

from Config import (
    FLAGDOWN_PICK_DURATION_MS,
    FLAGDOWN_PICK_REVEAL_DURATION_MS,
    FLAGDOWN_ROUND_DURATION_MS,
    FLAGDOWN_SKILL_NAMES,
)


def begin_flagdown_pick_reveal(series, now):
    """현재 선택 단계를 스킬 공개 단계로 전환합니다."""
    if series.get("phase") != "pick":  # 스킬 선택 단계에서만 공개 단계로 바꿉니다.
        return False  # 다른 단계에서는 상태를 변경하지 않습니다.
    series["phase"] = "reveal"  # 매치 단계를 스킬 공개로 변경합니다.
    series["pick_reveal_started_at"] = now  # 공개 단계의 시작 시각을 기록합니다.
    return True  # 공개 단계로 정상 전환됐음을 반환합니다.


def flagdown_pick_reveal_remaining_ms(series, now):
    """스킬 공개 단계에 남은 시간을 밀리초로 반환합니다."""
    started_at = series.get("pick_reveal_started_at")  # 공개 단계가 시작된 시각을 가져옵니다.
    if series.get("phase") != "reveal" or started_at is None:  # 공개 단계가 아니거나 시작 시각이 없으면
        return 0  # 남은 시간이 없는 것으로 처리합니다.
    elapsed_ms = max(0, round((now - started_at) * 1000))  # 경과한 시간을 밀리초로 변환합니다.
    return max(0, FLAGDOWN_PICK_REVEAL_DURATION_MS - elapsed_ms)  # 제한 시간에서 경과 시간을 빼고 0 미만은 막습니다.


def flagdown_pick_remaining_ms(series, now):
    """스킬 선택 단계에 남은 시간을 밀리초로 반환합니다."""
    if series.get("phase") != "pick":  # 현재 단계가 선택 단계인지 확인합니다.
        return 0  # 선택 단계가 아니면 남은 시간을 0으로 반환합니다.
    started_at = series.get("pick_started_at")  # 선택 단계가 시작된 시각을 가져옵니다.
    if started_at is None:  # 선택 시작 시각이 아직 정해지지 않았다면
        return 0  # 남은 시간이 없는 것으로 처리합니다.
    elapsed_ms = max(0, round((now - started_at) * 1000))  # 경과 시간을 밀리초로 변환합니다.
    return max(0, FLAGDOWN_PICK_DURATION_MS - elapsed_ms)  # 제한 시간에서 경과 시간을 빼고 0 미만은 막습니다.


def accept_flagdown_skill_loadout(raw_loadout, banned_skills):
    """등록되고 아직 금지되지 않은 중복 없는 스킬만 선택 결과로 인정합니다."""
    if not isinstance(raw_loadout, dict):  # 슬롯 데이터가 딕셔너리가 아니면 잘못된 요청으로 처리합니다.
        return {}  # 유효한 선택이 없는 빈 로드아웃을 반환합니다.
    banned_skills = set(banned_skills or ())  # 빠른 포함 여부 검사를 위해 밴 목록을 집합으로 만듭니다.
    accepted = {}  # 검증을 통과한 슬롯과 스킬만 저장합니다.
    for slot_name in ("Q", "E", "T"):  # 지원하는 슬롯을 정해진 순서대로 확인합니다.
        skill_name = raw_loadout.get(slot_name)  # 현재 슬롯에 제출된 스킬을 가져옵니다.
        if (
            skill_name in FLAGDOWN_SKILL_NAMES  # 플래그다운에 등록된 스킬인지 확인합니다.
            and skill_name not in banned_skills  # 이전 라운드에서 밴된 스킬인지 확인합니다.
            and skill_name not in accepted.values()  # 다른 슬롯에서 이미 선택한 스킬인지 확인합니다.
        ):  # 모든 검증 조건을 통과한 경우에만 슬롯을 인정합니다.
            accepted[slot_name] = skill_name  # 검증된 슬롯 선택을 저장합니다.
    return accepted  # 서버에서 검증한 로드아웃을 반환합니다.


def merge_flagdown_local_skill_bans(series, player_id, local_ban_payload):
    """현재 시리즈와 일치하는 클라이언트 밴 목록을 서버 밴 목록에 합칩니다."""
    if not isinstance(local_ban_payload, dict):  # 밴 상태 묶음이 딕셔너리인지 확인합니다.
        return series.setdefault("banned_skills", {}).get(player_id, set())  # 서버가 이미 보유한 목록은 유지합니다.
    current_series_id = series.get("series_id")  # 서버가 관리하는 현재 시리즈 ID를 가져옵니다.
    if not isinstance(current_series_id, str) or not current_series_id:  # 서버 시리즈 ID가 유효한지 확인합니다.
        return series.setdefault("banned_skills", {}).get(player_id, set())  # 식별할 수 없는 시리즈에는 로컬 밴을 적용하지 않습니다.
    if local_ban_payload.get("series_id") != current_series_id:  # 다른 경기의 저장값인지 확인합니다.
        return series.setdefault("banned_skills", {}).get(player_id, set())  # 시리즈가 다르면 오래된 목록을 무시합니다.
    skills = local_ban_payload.get("skills", local_ban_payload.get("excluded_skills", []))  # 전송된 밴 스킬 목록을 읽습니다.
    if not isinstance(skills, list):  # 목록 형식인지 검사합니다.
        return series.setdefault("banned_skills", {}).get(player_id, set())  # 형식이 잘못되면 기존 서버 상태를 유지합니다.
    banned_by_player = series.setdefault("banned_skills", {})  # 서버의 플레이어별 밴 저장소를 가져옵니다.
    banned = banned_by_player.setdefault(player_id, set())  # 이 플레이어의 기존 밴 목록을 가져옵니다.
    banned.update(skill for skill in skills if skill in FLAGDOWN_SKILL_NAMES)  # 등록된 스킬만 서버 밴 목록에 추가합니다.
    return banned  # 갱신한 서버 밴 목록을 반환합니다.


def apply_flagdown_skill_selection(series, player_id, selection_payload):
    """클라이언트 선택 묶음을 검증하고 서버 로드아웃에 적용합니다."""
    if not isinstance(selection_payload, dict):  # 선택 묶음이 올바른 딕셔너리인지 확인합니다.
        return {}  # 잘못된 요청은 빈 결과로 거절합니다.
    merge_flagdown_local_skill_bans(series, player_id, selection_payload)  # 로컬에 저장된 이전 라운드 밴을 먼저 서버에 동기화합니다.
    loadouts = series.setdefault("skill_loadouts", {})  # 서버의 플레이어별 로드아웃 저장소를 가져옵니다.
    if selection_payload.get("reset_skill_values") is True:  # 클라이언트가 슬롯 초기화를 요청했는지 확인합니다.
        loadouts[player_id] = {}  # 이전 선택값을 서버 로드아웃에서 먼저 초기화합니다.
        series.setdefault("pick_ready_players", set()).discard(player_id)  # 초기화된 선택 상태를 준비 완료에서 제외합니다.
    raw_loadout = selection_payload.get("loadout", {})  # 저장된 슬롯별 스킬을 읽습니다.
    banned = series.setdefault("banned_skills", {}).get(player_id, set())  # 밴 목록은 서버의 상태만 사용합니다.
    accepted = accept_flagdown_skill_loadout(raw_loadout, banned)  # 등록 여부·밴·중복 여부를 서버에서 다시 검사합니다.
    loadouts[player_id] = accepted  # 검증을 통과한 선택값만 서버에 적용합니다.
    return accepted  # 적용된 서버 로드아웃을 반환합니다.


def flagdown_skill_selection_snapshot(series, player_id):
    """서버의 선택·제외 스킬 상태를 클라이언트 동기화용으로 구성합니다."""
    loadout = dict(series.get("skill_loadouts", {}).get(player_id, {}))  # 현재 슬롯별 선택을 복사합니다.
    banned = set(series.get("banned_skills", {}).get(player_id, set()))  # 이 플레이어의 서버 밴 목록을 복사합니다.
    return {  # 클라이언트가 한 번에 적용할 선택 상태를 반환합니다.
        "series_id": series.get("series_id"),  # 로컬 저장값을 경기별로 분리할 시리즈 ID를 전달합니다.
        "loadout": loadout,  # 검증된 Q/E/T 슬롯별 스킬을 전달합니다.
        "selected_skills": sorted(set(loadout.values())),  # 현재 선택된 스킬 이름을 전달합니다.
        "excluded_skills": sorted(banned),  # 서버가 제외한 스킬 이름을 전달합니다.
        "reset_skill_values": False,  # 응답은 현재 서버값이 확정된 상태임을 나타냅니다.
    }  # 선택 상태 묶음 구성을 마칩니다.


def _complete_flagdown_player_pick(series, player_id, rng):
    """플레이어의 선택을 검증하고 비어 있는 슬롯을 무작위 스킬로 채웁니다."""
    banned = series.setdefault("banned_skills", {}).get(player_id, set())  # 이번 라운드에 선택할 수 없는 스킬을 가져옵니다.
    loadouts = series.setdefault("skill_loadouts", {})  # 플레이어별 로드아웃 저장소를 가져옵니다.
    loadout = loadouts.setdefault(player_id, {})  # 선택 내역이 없으면 빈 로드아웃을 만듭니다.
    completed = accept_flagdown_skill_loadout(loadout, banned)  # 미등록·밴·중복 스킬을 선택에서 제거합니다.
    manually_selected = set(completed.values())  # 자동 선택과 구분하기 위해 직접 고른 스킬을 저장합니다.
    remaining = [  # 무작위 선택에 사용할 수 있는 스킬 목록을 만듭니다.
        skill_name  # 현재 후보 스킬을 목록에 포함합니다.
        for skill_name in FLAGDOWN_SKILL_NAMES  # 등록된 모든 플래그다운 스킬을 확인합니다.
        if skill_name not in banned and skill_name not in manually_selected  # 밴되었거나 이미 선택된 스킬은 제외합니다.
    ]  # 선택 가능한 스킬 목록 구성을 마칩니다.
    empty_slots = [  # 아직 스킬이 배정되지 않은 Q/E/T 슬롯을 찾습니다.
        slot_name  # 현재 빈 슬롯 이름을 목록에 포함합니다.
        for slot_name in ("Q", "E", "T")  # 사용할 수 있는 각 슬롯을 확인합니다.
        if slot_name not in completed  # 유효한 직접 선택이 없는 슬롯만 포함합니다.
    ]  # 빈 슬롯 목록 구성을 마칩니다.
    auto_picks = rng.sample(remaining, min(len(empty_slots), len(remaining)))  # 빈 슬롯 수만큼 서로 다른 스킬을 무작위로 고릅니다.
    for slot_name, skill_name in zip(empty_slots, auto_picks):  # 빈 슬롯과 무작위 스킬을 차례로 짝짓습니다.
        completed[slot_name] = skill_name  # 무작위 선택 결과를 로드아웃에 저장합니다.
    auto_selected = set(completed.values()) - manually_selected  # 시간 만료로 자동 배정된 스킬을 구합니다.
    if auto_selected:  # 자동 배정된 스킬이 있을 때만 기록합니다.
        series.setdefault("auto_selected_skills", {}).setdefault(player_id, set()).update(auto_selected)  # 다음 라운드 밴 처리를 위해 보존합니다.
    loadouts[player_id] = completed  # 검증과 자동 선택이 끝난 로드아웃을 서버에 저장합니다.
    available_count = min(3, len(set(FLAGDOWN_SKILL_NAMES) - banned))  # 선택 가능한 최대 슬롯 수를 계산합니다.
    if len(completed) >= available_count:  # 선택 가능한 슬롯을 모두 채웠는지 확인합니다.
        series.setdefault("pick_ready_players", set()).add(player_id)  # 모두 채웠다면 준비 완료 목록에 추가합니다.


def expire_flagdown_pick(series, active_ids, now, rng=None):
    """선택 시간이 끝나면 빈 슬롯을 무작위로 채우고 공개 단계로 전환합니다."""
    if flagdown_pick_remaining_ms(series, now) > 0:  # 선택 시간이 남아 있는지 확인합니다.
        return False  # 제한 시간이 끝나기 전에는 자동 선택을 하지 않습니다.
    rng = rng or random.SystemRandom()  # 별도 난수 생성기가 없으면 시스템 난수 생성기를 사용합니다.
    for player_id in active_ids:  # 참여 중인 각 플레이어의 선택을 완료합니다.
        _complete_flagdown_player_pick(series, player_id, rng)  # 선택을 검증하고 빈 슬롯을 무작위로 채웁니다.
    series["pick_started_at"] = None  # 선택이 끝났으므로 선택 타이머를 초기화합니다.
    return begin_flagdown_pick_reveal(series, now)  # 확정된 선택 결과를 공개 단계로 전환합니다.


def begin_next_flagdown_pick(series, now=None):
    """이전 라운드 스킬을 밴하고 다음 라운드 선택 단계를 준비합니다."""
    if series.get("phase") != "result":  # 라운드 결과 단계에서만 다음 선택 단계로 넘어갑니다.
        return False  # 다른 상태에서는 단계를 변경하지 않습니다.
    carry_forward_used_flagdown_skills(series)  # 로드아웃을 비우기 전에 이전 스킬을 밴 목록에 반영합니다.
    tracked_players = (  # 라운드 기록을 초기화할 플레이어 ID를 모읍니다.
        set(series.get("used_skills", {}))  # 이전 라운드에 스킬을 사용한 플레이어를 포함합니다.
        | set(series.get("skill_loadouts", {}))  # 이전 선택 기록이 있는 플레이어를 포함합니다.
        | set(series.get("banned_skills", {}))  # 밴 목록이 유지되는 모든 플레이어를 포함합니다.
    )  # 플레이어 ID 수집을 마칩니다.
    series["used_skills"] = {player_id: set() for player_id in tracked_players}  # 다음 라운드의 사용 스킬 기록을 비웁니다.
    series["round_number"] += 1  # 다음 라운드 번호로 이동합니다.
    series["round_duration_ms"] = FLAGDOWN_ROUND_DURATION_MS  # 라운드 제한 시간을 초기화합니다.
    series["phase"] = "pick"  # 다음 스킬 선택 단계를 시작합니다.
    series["round_started_at"] = None  # 활성 라운드의 시작 시각을 비웁니다.
    series["pick_reveal_started_at"] = None  # 이전 공개 단계의 시작 시각을 초기화합니다.
    series["skill_loadouts"] = {}  # 이전 선택을 밴에 반영한 뒤 로드아웃을 비웁니다.
    series["auto_selected_skills"] = {  # 라운드별 자동 선택 기록을 초기화합니다.
        player_id: set()  # 각 플레이어에게 빈 기록을 새로 지정합니다.
        for player_id in series.get("auto_selected_skills", {})  # 기존 플레이어 목록은 유지합니다.
    }  # 자동 선택 기록 초기화를 마칩니다.
    series["pick_ready_players"].clear()  # 다음 선택 단계의 준비 상태를 새로 집계합니다.
    series["result_ready_players"].clear()  # 이전 결과 화면의 확인 상태를 초기화합니다.
    series["pick_started_at"] = now  # 다음 선택 제한 시간의 시작 시각을 기록합니다.
    return True  # 다음 선택 단계가 정상적으로 시작됐음을 알립니다.


def carry_forward_used_flagdown_skills(series):
    """사용·선택·자동 배정된 스킬을 플레이어별 다음 라운드 밴 목록에 추가합니다."""
    player_ids = set(series.get("used_skills", {}))  # 이번 라운드에 스킬을 사용한 플레이어를 포함합니다.
    player_ids.update(series.get("auto_selected_skills", {}))  # 자동 선택 기록이 있는 플레이어를 포함합니다.
    player_ids.update(series.get("skill_loadouts", {}))  # 선택 기록이 있는 플레이어를 포함합니다.
    used_skills = series.get("used_skills", {})  # 실제 사용한 스킬 기록을 가져옵니다.
    auto_selected_skills = series.get("auto_selected_skills", {})  # 자동 배정한 스킬 기록을 가져옵니다.
    banned_by_player = series.setdefault("banned_skills", {})  # 플레이어별 밴 목록 저장소를 가져옵니다.
    for player_id in player_ids:  # 플레이어마다 밴 목록을 따로 구성합니다.
        loadout = series.get("skill_loadouts", {}).get(player_id, {})  # 해당 플레이어의 이전 슬롯 선택을 읽습니다.
        picked_skills = {skill for skill in loadout.values() if skill in FLAGDOWN_SKILL_NAMES}  # 등록된 스킬만 선택 목록에 남깁니다.
        skills_to_ban = set(used_skills.get(player_id, set()))  # 실제 사용한 스킬을 밴 대상에 포함합니다.
        skills_to_ban.update(picked_skills)  # 사용하지 않았더라도 선택한 스킬을 밴 대상에 추가합니다.
        skills_to_ban.update(auto_selected_skills.get(player_id, set()))  # 자동 선택된 스킬도 밴 대상에 추가합니다.
        banned_by_player.setdefault(player_id, set()).update(skills_to_ban)  # 합친 밴 목록을 다음 선택 단계까지 저장합니다.
