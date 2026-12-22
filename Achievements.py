"""Stable achievement IDs and wording shared by the game and the server."""

from dataclasses import dataclass
import os
from pathlib import Path


DATA_DIR = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Sans"


@dataclass(frozen=True)
class Achievement:
    id: str
    name: str
    condition: str
    difficulty: str


CATALOG = (
    Achievement("hit", "명중!", "적의 체력이나 보호막에 피해를 주세요.", "쉬움"),
    Achievement("kill", "첫 처치", "적을 한 번 처치하세요.", "쉬움"),
    Achievement("supply", "택배 왔습니다", "보급품을 하나 획득하세요.", "쉬움"),
    Achievement("shield", "딱 맞춰 막기", "보호막으로 적의 피해를 흡수하세요.", "쉬움"),
    Achievement("round", "깃발은 우리 것", "플래그다운에서 한 라운드를 이기세요.", "쉬움"),
    Achievement("blast", "깜짝 선물", "지뢰나 ‘폭탄받아라!’로 적에게 피해를 주세요.", "보통"),
    Achievement("stun", "잠깐만요", "기절탄으로 적을 기절시키세요.", "보통"),
    Achievement("revenge", "반품 완료", "같은 라운드에서 나를 직전에 처치한 적을 다음 킬로 잡으세요.", "보통"),
    Achievement("top", "정상 등극", "데스매치 시간 종료 시 1킬 이상으로 1위를 하세요. 공동 1위도 인정됩니다.", "보통"),
    Achievement("set", "승리의 깃발", "플래그다운에서 최종 승리하세요.", "보통"),
    Achievement("clutch", "한 끗 차이", "체력이 1~30일 때 적을 처치하세요.", "어려움"),
    Achievement("double", "눈 깜짝할 새", "같은 라운드에서 12초 안에 2킬을 기록하세요.", "어려움"),
    Achievement("streak", "무풍지대", "한 라운드에서 죽지 않고 연속 3킬을 기록하세요.", "어려움"),
    Achievement("shutout", "출입 금지", "플래그다운에서 상대 점령 점수를 0으로 막고 라운드를 이기세요.", "어려움"),
)
BY_ID = {item.id: item for item in CATALOG}


def valid_rows(rows):
    if not isinstance(rows, list) or not rows or len(rows) > 100:
        return False
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            return False
        code, name = row.get("id"), row.get("name")
        first, count = row.get("first"), row.get("count")
        if (not isinstance(code, str) or not code or code in seen
                or not isinstance(name, str) or not name.isprintable() or not 0 < len(name) <= 32
                or "first" not in row or type(count) is not int or count < 0
                or (count == 0 and first is not None)
                or (count > 0 and (not isinstance(first, str) or not first.isprintable()
                                   or not 0 < len(first) <= 16))):
            return False
        seen.add(code)
    return True
