"""클라이언트의 플래그다운 시리즈별 밴 스킬을 로컬 파일에 보관합니다."""

import json
import os
import tempfile
from pathlib import Path

from Config import FLAGDOWN_SKILL_NAMES


STATE_DIRECTORY = Path(
    os.getenv("LOCALAPPDATA") or Path.home() / ".local" / "share"
) / "Sans"  # 사용자별 게임 상태를 저장할 폴더를 지정합니다.
STATE_FILE = STATE_DIRECTORY / "flagdown_skill_bans.json"  # 밴 스킬 상태 파일 경로를 지정합니다.


def load_flagdown_skill_bans(series_id, player_id):
    """시리즈와 플레이어가 일치하는 로컬 밴 목록을 불러옵니다."""
    if not isinstance(series_id, str) or not series_id:  # 유효한 시리즈 ID인지 확인합니다.
        return set()  # 시리즈를 식별할 수 없으면 저장 상태를 사용하지 않습니다.
    if not isinstance(player_id, str) or not player_id:  # 유효한 플레이어 ID인지 확인합니다.
        return set()  # 플레이어를 식별할 수 없으면 저장 상태를 사용하지 않습니다.
    try:  # 파일이 없거나 손상된 경우에도 게임 선택 화면이 계속 열리게 합니다.
        saved = json.loads(STATE_FILE.read_text(encoding="utf-8"))  # JSON 파일에서 저장 상태를 읽습니다.
    except (OSError, ValueError, UnicodeError):  # 읽기 및 JSON 파싱 오류를 처리합니다.
        return set()  # 사용할 수 있는 로컬 밴 목록이 없으면 빈 집합을 반환합니다.
    if not isinstance(saved, dict):  # 최상위 JSON 값이 객체인지 확인합니다.
        return set()  # 예상하지 못한 파일 형식이면 빈 목록을 반환합니다.
    if saved.get("series_id") != series_id or saved.get("player_id") != player_id:  # 다른 경기나 플레이어의 데이터인지 확인합니다.
        return set()  # 이전 경기 밴이 새 경기로 넘어가지 않게 초기화합니다.
    skills = saved.get("banned_skills", [])  # 저장된 밴 스킬 목록을 가져옵니다.
    if not isinstance(skills, list):  # 목록 데이터인지 검사합니다.
        return set()  # 형식이 다르면 안전하게 빈 목록으로 시작합니다.
    return {skill for skill in skills if skill in FLAGDOWN_SKILL_NAMES}  # 등록된 스킬만 반환합니다.


def save_flagdown_skill_bans(series_id, player_id, banned_skills):
    """유효한 시리즈별 밴 목록을 임시 파일을 거쳐 안전하게 저장합니다."""
    if not isinstance(series_id, str) or not series_id:  # 시리즈 ID가 없으면 파일을 덮어쓰지 않습니다.
        return False  # 저장하지 못했음을 반환합니다.
    if not isinstance(player_id, str) or not player_id:  # 플레이어 ID가 없으면 파일을 덮어쓰지 않습니다.
        return False  # 저장하지 못했음을 반환합니다.
    skills = sorted(  # 파일에는 등록된 밴 스킬만 정렬해 기록합니다.
        skill for skill in set(banned_skills or ()) if skill in FLAGDOWN_SKILL_NAMES  # 알 수 없는 스킬은 제거합니다.
    )  # 저장할 밴 목록 구성을 마칩니다.
    try:  # 사용자 데이터 폴더와 파일을 생성합니다.
        STATE_DIRECTORY.mkdir(parents=True, exist_ok=True)  # 폴더가 없으면 필요한 상위 경로와 함께 만듭니다.
        with tempfile.NamedTemporaryFile(  # 쓰기 도중 중단되어도 기존 파일이 깨지지 않도록 임시 파일을 사용합니다.
            mode="w",  # 임시 파일을 텍스트 쓰기 모드로 엽니다.
            dir=STATE_DIRECTORY,  # 교체가 원자적으로 되도록 같은 폴더에 만듭니다.
            prefix="flagdown_skill_bans.",  # 임시 파일 이름에 앱 상태를 표시합니다.
            suffix=".tmp",  # 임시 파일임을 이름에 표시합니다.
            delete=False,  # os.replace가 실행될 때까지 임시 파일을 유지합니다.
            encoding="utf-8",  # JSON을 UTF-8로 저장합니다.
        ) as output:  # 임시 파일 핸들을 관리합니다.
            json.dump(  # 한 시리즈와 플레이어의 밴 목록을 파일에 기록합니다.
                {"series_id": series_id, "player_id": player_id, "banned_skills": skills},  # 파일에 저장할 데이터입니다.
                output,  # JSON 데이터를 임시 파일에 씁니다.
                ensure_ascii=False,  # 한글 스킬 이름을 읽을 수 있게 보존합니다.
            )  # JSON 기록을 마칩니다.
        os.replace(output.name, STATE_FILE)  # 임시 파일을 최종 상태 파일로 원자적으로 교체합니다.
    except OSError:  # 폴더나 파일 접근이 불가능한 경우를 처리합니다.
        try:  # 저장 실패 후 남을 수 있는 임시 파일을 정리합니다.
            if "output" in locals() and os.path.exists(output.name):  # 임시 파일 경로가 있고 파일이 남아 있는지 확인합니다.
                os.unlink(output.name)  # 실패한 임시 파일을 삭제합니다.
        except OSError:  # 임시 파일 정리 실패는 게임 진행을 막지 않습니다.
            pass  # 다음 실행에서 새 임시 파일로 다시 저장할 수 있게 둡니다.
        return False  # 저장에 실패했음을 반환합니다.
    return True  # 밴 목록을 파일에 저장했음을 반환합니다.
