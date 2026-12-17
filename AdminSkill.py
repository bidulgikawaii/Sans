"""Server-only state. All round operations run under Server.player_lock."""

import math
from dataclasses import dataclass

from Config import (
    BLACK_HOLE_PULL_STRENGTH,
    FPS, GAME_MODE_FLAGDOWN, GRAB_PULL_SPEED, KNIFE_DASH_DURATION_BONUS_MS,
    KNIFE_DASH_SPEED_BONUS, KNIFE_SPEED_BONUS, PLAYER_DASH_COOLDOWN_MS,
    PLAYER_DASH_DURATION_MS, PLAYER_DASH_SPEED, PLAYER_HASTE_SPEED,
    PLAYER_NORMAL_SPEED, PLAYER_SPRINT_SPEED, TELEPORT_COOLDOWN_MS,
    TELEPORT_MAX_DISTANCE, WATER_SPEED_MULTIPLIER,
)
from Weapon import MELEE_WEAPON_IDS
from PlayerClass import Player, black_hole_pull, movement_direction, slide_position

DEFAULT_SETTINGS = {"damage": 100, "speed": 100, "skills": True, "hud": True}
MAX_MOVE_INTERVAL = 0.10


@dataclass
class Session:
    admin: bool = False
    sequence: int = 0
    super_admin: bool = False
    suspended: bool = False
    needs_grant: bool = False

    @property
    def role(self):
        if self.super_admin:
            return "SUPER_ADMIN"
        return "ADMIN" if self.admin else "PLAYER"

    def accept(self, request):
        seq = request.get("seq")
        if type(seq) is not int or not self.sequence < seq < 2**53:
            return False
        self.sequence = seq
        return True


class AdminAccess:
    """One authority across all modes. Server.player_lock covers checks and changes."""

    def __init__(self):
        self.admins = {}
        self.enabled = True
        self.owner = None
        self.revision = 0
        self.require_approval = False

    def login(self, session, pid, elevated, controls):
        if not session.admin:
            session.needs_grant = self.require_approval
        session.admin = True
        if elevated:
            session.super_admin = True
            session.suspended = session.needs_grant = False
        self.admins[pid] = session
        for state in controls:
            state.reset_target(pid)

    def _release(self, controls, *, forced=False):
        old = self.owner
        if old is None:
            return
        if forced and not self.admins[old].super_admin:
            self.admins[old].needs_grant = True
            self.require_approval = True
        for state in controls:
            state.remove_owner(old)
        self.owner = None
        self.revision += 1

    def logout(self, pid, controls):
        if pid == self.owner:
            self._release(controls)
        session = self.admins.pop(pid, None)
        if session:
            session.admin = session.super_admin = False

    def _manage(self, session, action, packet, controls):
        if not session.super_admin:
            return "denied"
        if action == "clear_all":
            for state in controls:
                state.reset_effects()
            self.revision += 1
            return "cleared"
        enabled = packet.get("enabled")
        if action in ("set_global", "set_enabled") and type(enabled) is not bool:
            return "invalid"
        if action == "set_global":
            self.enabled = enabled
            if not enabled:
                self._release(controls)
                for state in controls:
                    state.reset_effects(close=True)
            self.revision += 1
            return "updated"
        target = packet.get("target")
        if not isinstance(target, str) or target not in self.admins:
            return "invalid"
        other = self.admins[target]
        if action == "set_enabled":
            if other.super_admin:
                return "denied"
            other.suspended = not enabled
            if not enabled:
                # There is no persistent account ID. New logins need explicit approval.
                self.require_approval = True
                if self.owner == target:
                    self._release(controls)
                for state in controls:
                    state.remove_owner(target)
            else:
                other.needs_grant = False
            self.revision += 1
            return "updated"
        if action == "withdraw":
            if self.owner != target:
                return "invalid"
            self._release(controls, forced=True)
            return "withdrawn"
        if action == "grant":
            if not self.enabled or other.suspended:
                return "disabled"
            if self.owner != target:
                self._release(controls, forced=True)
                other.needs_grant = False
                self.owner = target
                self.revision += 1
            return "granted"
        return "invalid"

    def request(self, session, pid, packet, controls, mode, lobby, players, now, finished):
        if self.admins.get(pid) is not session or not session.admin:
            return "denied"
        action = packet.get("action")
        if action == "revoke":
            self.logout(pid, controls.values())
            return "revoked"
        if action == "cast" and self.owner not in (None, pid):
            return "occupied"
        # A previously valid packet cannot be used after transfer, even if the
        # same session is later granted the panel again.
        revision = packet.get("revision")
        if type(revision) is not int or revision != self.revision:
            return "stale"
        if action in ("set_global", "set_enabled", "withdraw", "grant", "clear_all"):
            return self._manage(session, action, packet, controls.values())
        if not self.enabled or session.suspended:
            return "disabled"
        if session.needs_grant:
            return "approval_required"
        if action != "cast" and self.owner != pid:
            return "denied"
        if action == "release":
            self._release(controls.values())
            return "released"
        if mode not in controls:
            return "inactive"
        result = controls[mode].control(session, pid, action, mode, lobby, players,
                                        now, finished, packet, self.admins)
        if result == "cast" and self.owner is None:
            self.owner = pid
            self.revision += 1
        return result

    def snapshot(self, state, session, pid, now, mode, lobby, players):
        data = state.snapshot(session, pid, now, mode, lobby, players, self.admins)
        if not session.admin:
            return data
        data.update(role=session.role, revision=self.revision, enabled=self.enabled,
                    suspended=session.suspended, needs_grant=session.needs_grant,
                    owns_panel=self.owner == pid)
        if session.super_admin:
            data["approval_required"] = self.require_approval
            data["admins"] = [
                dict(id=key, name=players.get(key, {}).get("name") or key[:8],
                     role=member.role, suspended=member.suspended,
                     needs_grant=member.needs_grant, owns_panel=self.owner == key, me=key == pid)
                for key, member in self.admins.items()
            ]
        return data


@dataclass
class Movement:
    updated: float
    dash_until: float = 0
    dash_ready: float = 0
    teleport_ready: float = 0
    was_reversed: bool = False

    def validate(self, player, packet, terrain, now, speed_scale, reversed_input=False,
                 holes=(), skills_allowed=True):
        # 이동 제한 또는 반전 중에는 클라이언트가 보고한 좌표로 직접 이동하지 않습니다.
        resolve_input = speed_scale != 1 or reversed_input or self.was_reversed
        self.was_reversed = reversed_input
        elapsed = max(0, min(MAX_MOVE_INTERVAL, now - self.updated))
        self.updated = now
        x, y = player["posX"], player["posY"]
        tx, ty = packet.get("posX"), packet.get("posY")
        if not all(type(v) in (int, float) and -1e7 < v < 1e7 for v in (tx, ty)):
            return x, y, True
        if not (0 <= tx <= terrain.map_width * 32 - 72 and
                0 <= ty <= terrain.map_height * 32 - 72):
            return x, y, True
        distance = math.hypot(tx - x, ty - y)
        pull = player.get("hook_pull")
        if pull and pull["expires_at"] > now:
            rate = GRAB_PULL_SPEED
        elif player.get("stunned_until", 0) > now:
            rate = 0
        else:
            if (skills_allowed and packet.get("teleport") is True and
                    now >= self.teleport_ready and distance <= TELEPORT_MAX_DISTANCE):
                self.teleport_ready = now + TELEPORT_COOLDOWN_MS / 1000
                return tx, ty, False
            weapon = player["weapon_id"]
            if (weapon in MELEE_WEAPON_IDS and packet.get("dash") is True
                    and now >= self.dash_ready):
                self.dash_until = now + (PLAYER_DASH_DURATION_MS + KNIFE_DASH_DURATION_BONUS_MS) / 1000
                self.dash_ready = now + PLAYER_DASH_COOLDOWN_MS / 1000
            if now < self.dash_until:
                speed = PLAYER_DASH_SPEED + KNIFE_DASH_SPEED_BONUS
            else:
                speed = PLAYER_SPRINT_SPEED if packet.get("sprint") is True else PLAYER_NORMAL_SPEED
                if weapon == "knife":
                    speed += KNIFE_SPEED_BONUS
            if player.get("haste_until", 0) > now:
                speed += PLAYER_HASTE_SPEED - PLAYER_NORMAL_SPEED
            if terrain.is_in_water(x + 36, y + 36):
                speed *= WATER_SPEED_MULTIPLIER
            speed *= speed_scale
            rate = speed * FPS
            if resolve_input:
                raw = packet.get("move_input")
                if not (isinstance(raw, (list, tuple)) and len(raw) == 2
                        and all(type(v) is int and v in (-1, 0, 1) for v in raw)):
                    raw = (0, 0)
                dx, dy = movement_direction(*raw, reversed_input)
                vx, vy = dx * speed, dy * speed
                factor = min(1, rate * elapsed / max(math.hypot(vx, vy), 1e-9))
                vx, vy = vx * factor, vy * factor
                # 외력은 이동 배율이나 반전에 영향을 받지 않고 서버 시간으로 제한합니다.
                force_step = min(1, elapsed * FPS)
                for hole in holes:
                    fx, fy = black_hole_pull(x + 36, y + 36, hole["x"], hole["y"], BLACK_HOLE_PULL_STRENGTH)
                    vx += fx * force_step
                    vy += fy * force_step
                nx, ny = slide_position(
                    x, y, vx, vy,
                    lambda px, py: Player.terrain_collision(terrain, px, py),
                )
                return nx, ny, (nx, ny) != (tx, ty)
        limit = rate * elapsed
        if distance <= limit:
            return tx, ty, False
        ratio = limit / distance
        return x + (tx - x) * ratio, y + (ty - y) * ratio, True


class RoundControl:
    """서버가 경기별로 보관하는 플레이어 설정과 관리자 패널 상태."""

    def __init__(self):
        # 대상 -> 항목 -> (마지막으로 변경한 관리자 ID, 값)
        self._overrides = {}
        self._panels = set()
        self._damage_fractions = {}
        self.movement = {}

    def settings(self, pid):
        result = DEFAULT_SETTINGS.copy()
        for key, (_, value) in self._overrides.get(pid, {}).items():
            result[key] = value
        return result

    def outgoing_damage(self, attacker, target, damage):
        """소수 피해를 같은 대상의 다음 타격에 이월한다. 자해 피해는 그대로 유지한다."""
        if attacker == target:
            return damage
        percent = self.settings(attacker)["damage"]
        if percent == 100 or not percent:
            return damage if percent else 0
        fractions = self._damage_fractions.setdefault(attacker, {})
        amount, fractions[target] = divmod(damage * percent + fractions.get(target, 0), 100)
        return amount

    def _cancel(self, owner):
        for target, fields in list(self._overrides.items()):
            for key, (author, _) in list(fields.items()):
                if author == owner:
                    del fields[key]
                    if key == "damage":
                        self._damage_fractions.pop(target, None)
            if not fields:
                del self._overrides[target]

    def prune(self, players, now):
        owners = {owner for fields in self._overrides.values() for owner, _ in fields.values()}
        for pid in (owners | self._overrides.keys()) - players.keys():
            self.leave(pid)
        # 사망하면 패널만 닫고 설정은 해당 라운드 동안 유지합니다.
        for pid in tuple(self._panels):
            if players.get(pid, {}).get("hp", 0) <= 0:
                self._panels.discard(pid)

    def remove_owner(self, pid):
        self._panels.discard(pid)
        self._cancel(pid)

    def reset_target(self, pid):
        self._overrides.pop(pid, None)
        self._damage_fractions.pop(pid, None)

    def leave(self, pid):
        self.remove_owner(pid)
        self.reset_target(pid)
        self.movement.pop(pid, None)

    def reset_effects(self, close=False):
        self._overrides.clear()
        if close:
            self._panels.clear()
        self._damage_fractions.clear()

    def clear(self):
        self.reset_effects(close=True)
        self.movement.clear()

    @staticmethod
    def _targets(pid, mode, lobby, players, protected):
        return {
            other for other in lobby.match_player_ids[mode]
            if other != pid and other in players and other not in protected
            and (mode != GAME_MODE_FLAGDOWN or lobby.team_for(other) != lobby.team_for(pid))
        }

    @staticmethod
    def _valid_changes(changes):
        if not isinstance(changes, dict) or not changes:
            return False
        for key, value in changes.items():
            if key not in DEFAULT_SETTINGS or type(value) is not type(DEFAULT_SETTINGS[key]):
                return False
            if key in ("damage", "speed") and not 0 <= value <= 200:
                return False
        return True

    def control(self, session, pid, action, mode, lobby, players, now, finished, packet, protected=()):
        if not session.admin:
            return "denied"
        if action == "revoke":
            session.admin = False
            self._panels.discard(pid)
            self._cancel(pid)
            return "revoked"
        if action == "cancel":
            self._cancel(pid)
            return "cancelled"
        if action == "close":
            self._panels.discard(pid)
            return "closed"
        if (finished or not lobby.started.get(mode) or pid not in lobby.match_player_ids[mode]
                or players.get(pid, {}).get("hp", 0) <= 0):
            self._panels.discard(pid)
            return "inactive"

        if action == "cast":
            self._panels.add(pid)
            return "cast"

        if pid not in self._panels:
            return "denied"
        if action not in ("apply", "reset"):
            return "invalid"

        # 일부 대상이 퇴장했거나 잘못된 항목이 있으면 전체 요청을 거부합니다.
        eligible = self._targets(pid, mode, lobby, players, protected)
        targets = packet.get("targets")
        if (not isinstance(targets, list) or not 0 < len(targets) <= len(eligible)
                or not all(isinstance(t, str) and t in eligible for t in targets)
                or len(set(targets)) != len(targets)):
            return "invalid"
        if action == "reset":
            for target in targets:
                self.reset_target(target)
            return "reset"

        changes = packet.get("changes")
        if not self._valid_changes(changes):
            return "invalid"
        for target in targets:
            fields = self._overrides.setdefault(target, {})
            if "damage" in changes and self.settings(target)["damage"] != changes["damage"]:
                self._damage_fractions.pop(target, None)
            for key, value in changes.items():
                if value == DEFAULT_SETTINGS[key]:
                    fields.pop(key, None)
                else:
                    fields[key] = (pid, value)
            if not fields:
                del self._overrides[target]
        return "applied"

    def snapshot(self, session, pid, now, mode, lobby, players, protected=()):
        settings = self.settings(pid)
        state = {
            "admin": session.admin,
            "damage": settings["damage"] / 100,
            "speed": settings["speed"] / 100,
            "skills": settings["skills"],
            "hud": settings["hud"],
        }
        if session.admin:
            state["panel_open"] = pid in self._panels
            if state["panel_open"]:
                state["targets"] = [
                    {"id": target, "name": players[target].get("name") or target[:8],
                     **self.settings(target)}
                    for target in sorted(self._targets(pid, mode, lobby, players, protected))
                ]
        return state
