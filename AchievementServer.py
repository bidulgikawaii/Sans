"""Server-only achievement events and durable, ordered unlocks."""

from dataclasses import dataclass, field
import sqlite3
import threading
import time
import uuid

from Achievements import BY_ID, CATALOG, DATA_DIR


def profile_key(value):
    # A profile is private to this feature. Never accept a connection ID as a target.
    if isinstance(value, str) and len(value) == 32:
        try:
            return uuid.UUID(hex=value).hex
        except ValueError:
            pass
    return None


class AchievementStore:
    """One game server owns the ledger. Only committed rows are visible."""

    def __init__(self, path=DATA_DIR / "achievements.sqlite3"):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._state = threading.Lock()
        self._writer = threading.Lock()
        self._pending = {}
        self._known = set()
        self._first = {}
        self._counts = dict.fromkeys(BY_ID, 0)
        self._retry_at = 0
        self._db = sqlite3.connect(path, timeout=0.1, check_same_thread=False)
        try:
            self._db.execute("""
                CREATE TABLE IF NOT EXISTS unlocks (
                    seq INTEGER PRIMARY KEY,
                    profile TEXT NOT NULL,
                    achievement TEXT NOT NULL,
                    nickname TEXT NOT NULL,
                    UNIQUE (profile, achievement)
                )
            """)
            for row in self._db.execute(
                "SELECT profile, achievement, nickname FROM unlocks ORDER BY seq"
            ):
                self._remember(*row)
        except sqlite3.Error:
            self._db.close()
            raise

    def _remember(self, key, code, name):
        if code in BY_ID and (key, code) not in self._known:
            self._known.add((key, code))
            self._first.setdefault(code, name)
            self._counts[code] += 1

    def offer(self, member, code):
        if not member.key or code not in BY_ID:
            return
        pair = (member.key, code)
        with self._state:
            if pair not in self._known:
                self._pending.setdefault(pair, member)

    def flush(self):
        # Never hold the game lock during SQLite I/O. Dict order is the order
        # in which the server accepted the events, even across match threads.
        if not self._pending or time.monotonic() < self._retry_at:
            return
        with self._writer:
            with self._state:
                if not self._pending or time.monotonic() < self._retry_at:
                    return
                batch = list(self._pending.items())
            try:
                inserted = []
                with self._db:
                    for (key, code), member in batch:
                        row = self._db.execute(
                            "INSERT INTO unlocks(profile, achievement, nickname) VALUES(?, ?, ?) "
                            "ON CONFLICT(profile, achievement) DO NOTHING",
                            (key, code, member.name),
                        )
                        if row.rowcount:
                            inserted.append((code, member))
            except sqlite3.Error as error:
                self._retry_at = time.monotonic() + 5
                print(f"[도전과제] 저장 실패, 5초 뒤 재시도합니다. {error}")
                return
            with self._state:
                self._retry_at = 0
                for pair, member in batch:
                    del self._pending[pair]
                    self._remember(*pair, member.name)
                for code, member in inserted:
                    member.notices.append(code)

    def deliver(self, member, own_snapshot):
        self.flush()
        if member and member.notices and own_snapshot is not None:
            with self._state:
                own_snapshot["achievement_unlocks"] = member.notices
                member.notices = []

    def snapshot(self, key=None, revision=None):
        with self._state:
            current = len(self._known)
            data = {"revision": current, "saving": not self._retry_at}
            if revision != current:
                data["achievements"] = [
                    {"id": item.id, "name": item.name,
                     "first": self._first.get(item.id), "count": self._counts[item.id]}
                    for item in CATALOG
                ]
                if key:
                    data["earned"] = [code for code in BY_ID if (key, code) in self._known]
            return data

    def close(self):
        self._retry_at = 0
        self.flush()
        with self._writer:
            self._db.close()


@dataclass
class Member:
    key: str | None
    name: str
    notices: list = field(default_factory=list)
    streak: int = 0
    last_kill: float | None = None
    rival: str | None = None

    def reset_round(self):
        self.streak = 0
        self.last_kill = None
        self.rival = None


class MatchAchievements:
    """Called only for accepted events, under the server's player lock."""

    def __init__(self, store):
        self.store = store
        self.members = {}

    def join(self, pid, key, name):
        clean = "".join(c for c in name[:16] if c.isprintable()).strip()
        self.members[pid] = Member(profile_key(key), clean or "플레이어")

    def award(self, pid, code):
        member = self.members.get(pid)
        if self.store and member:
            self.store.offer(member, code)

    def damage(self, event, skill, target_hp):
        attacker, target = event["attacker_id"], event["target_id"]
        if attacker == target or not (event.get("damage", 0) > 0 or event.get("shield_damage", 0) > 0):
            return
        self.award(attacker, "hit")
        if event.get("shield_damage", 0) > 0:
            self.award(target, "shield")
        if skill in ("지뢰", "폭탄받아라!"):
            self.award(attacker, "blast")
        if event.get("stun_ms", 0) > 0 and target_hp > 0:
            self.award(attacker, "stun")

    def kill(self, attacker, target, hp, now):
        victim = self.members.get(target)
        if victim:
            victim.streak = 0
            victim.rival = attacker if attacker != target else None
        member = self.members.get(attacker)
        if not member or attacker == target:
            return
        self.award(attacker, "kill")
        if member.rival == target:
            self.award(attacker, "revenge")
        member.rival = None
        if member.last_kill is not None and 0 <= now - member.last_kill <= 12:
            self.award(attacker, "double")
        member.last_kill = now
        if hp > 0:
            if hp <= 30:
                self.award(attacker, "clutch")
            member.streak += 1
            if member.streak == 3:
                self.award(attacker, "streak")

    def deathmatch_end(self, winners, scores):
        if len(scores) >= 2:
            for pid in winners:
                if scores.get(pid, 0) > 0:
                    self.award(pid, "top")

    def flagdown_end(self, series, teams):
        result = series["round_results"][-1]
        winner = result["winner_team"]
        for pid, member in self.members.items():
            member.reset_round()
            team = teams.get(pid)
            if team not in (0, 1):
                continue
            if team == winner:
                self.award(pid, "round")
                if result["progress"][1 - team] == 0:
                    self.award(pid, "shutout")
            if team == series.get("winner_team"):
                self.award(pid, "set")
