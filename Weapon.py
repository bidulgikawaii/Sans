from dataclasses import dataclass
import random
import time
from Config import (
    BLACK_HOLE_COOLDOWN_MS,
    DEFAULT_WEAPON_ID,
    PLASMA_DAMAGE,
    PLASMA_FIRE_INTERVAL,
    PLASMA_RANGE,
    PLAYER_MAX_HP,
    SHIELD_HP,
    SCYTHE_RANGE,
    WEAPON_VISION_RADIUS,
)


@dataclass(frozen=True)
class WeaponConfig:
    name: str
    damage: int
    magazine_size: int
    reserve_ammo: int
    fire_interval: float
    automatic: bool = False
    reload_time: float = 1.2
    bullet_size: int = 5
    bullet_speed: float = 15.0
    pellets: int = 1
    spread_degrees: float = 0.0
    recoil: float = 1.0
    bullet_lifetime: float = 2.5
    projectile: bool = True
    vision_shape: str = "cone"
    vision_radius: float = WEAPON_VISION_RADIUS
    vision_fov: float = 90.0
    vision_width: float = 220.0
    bullet_color: tuple = (255, 255, 0)


# 무기 제원은 불변 설정으로 두고, 탄약·재장전 시각은 경기 중 상태 객체에서 따로 관리합니다.
WEAPONS = {
    "pistol": WeaponConfig(
        "권총", damage=12, magazine_size=14, reserve_ammo=120, fire_interval=0.22,
        reload_time=1.3, bullet_size=5, bullet_speed=20.0, recoil=2.0,
        bullet_lifetime=1.3, vision_radius=WEAPON_VISION_RADIUS, vision_fov=100.0, vision_width=240,
    ),
    "rifle": WeaponConfig(
        "라이플", damage=20, magazine_size=24, reserve_ammo=200, fire_interval=0.16,
        automatic=True,
        reload_time=2.1, bullet_size=4, bullet_speed=35.0, recoil=1.6,
        bullet_lifetime=1.3, vision_radius=WEAPON_VISION_RADIUS, vision_fov=125.0, vision_width=180,
    ),
    "shotgun": WeaponConfig(
        "샷건", damage=7.0, magazine_size=5, reserve_ammo=45,
        fire_interval=0.85, reload_time=3, bullet_size=4, bullet_speed=26.0,
        pellets=10, spread_degrees=40.0, recoil=6.0, bullet_lifetime=0.8,
        vision_radius=WEAPON_VISION_RADIUS, vision_fov=120, vision_width=300,
    ),
    "sniper": WeaponConfig(
    "저격총", damage=80, magazine_size=10, reserve_ammo=45, fire_interval=1.0,
        reload_time=3.1, bullet_size=12, bullet_speed=75.0, recoil=8.0,
        bullet_lifetime=2.0, vision_shape="cone", vision_radius=WEAPON_VISION_RADIUS, vision_fov=180.0, vision_width=420.0,
    ),
    "smg": WeaponConfig(
        "기관단총", damage=5.5, magazine_size=45, reserve_ammo=250, fire_interval=0.08,
        automatic=True,
        reload_time=1.8, bullet_size=4, bullet_speed=40.0, recoil=1.2,
        bullet_lifetime=1.0, vision_radius=WEAPON_VISION_RADIUS, vision_fov=130, vision_width=260,
    ),
    "knife": WeaponConfig(
        "칼", damage=25, magazine_size=0, reserve_ammo=0, fire_interval=0.5,
        reload_time=0.0, projectile=False, recoil=0.0, bullet_lifetime=0.2,
        vision_radius=WEAPON_VISION_RADIUS, vision_fov=180, vision_width=420,
    ),
}

# 노란 특수상자에서 지급할 무기를 여기에 추가하면 일반 무기 목록에도 등록됩니다.
SPECIAL_CRATE_WEAPONS = {
    "bat": WeaponConfig(
        "배트", damage=990, magazine_size=0, reserve_ammo=0,
        fire_interval=0.5, reload_time=0.0, projectile=False, recoil=0.0,
        bullet_lifetime=0.2, vision_radius=WEAPON_VISION_RADIUS,
        vision_fov=180, vision_width=420,
    ),
    "blackhole_generator": WeaponConfig(
        "블랙홀생성기", damage=0, magazine_size=0, reserve_ammo=0,
        fire_interval=BLACK_HOLE_COOLDOWN_MS / 1000, reload_time=0.0,
        projectile=False, recoil=0.0, bullet_size=5, bullet_speed=14.0,
        bullet_lifetime=1.1, vision_radius=WEAPON_VISION_RADIUS,
        vision_fov=180, vision_width=420,
    ),
    "plasma_cannon": WeaponConfig(
        "찌리찌리짜라짜라", damage=PLASMA_DAMAGE,
        magazine_size=0, reserve_ammo=0,
        fire_interval=PLASMA_FIRE_INTERVAL, automatic=False,
        reload_time=0.0, projectile=False, recoil=0.0,
        bullet_lifetime=0.12, vision_radius=PLASMA_RANGE,
        vision_fov=360, vision_width=200,
    ),
    "Revolver_golden": WeaponConfig(
        "밀랍칠한 도금벗긴 약간 깍인 도금 리볼버",
        damage=PLAYER_MAX_HP + SHIELD_HP, magazine_size=1, reserve_ammo=0,
        fire_interval=0.4, reload_time=0.0, bullet_size=7, bullet_speed=32.0,
        recoil=0.0, bullet_lifetime=0.22, vision_radius=WEAPON_VISION_RADIUS,
        vision_fov=180, vision_width=420,
    ),
    # "scythe": WeaponConfig(
    #     "낫", damage=PLAYER_MAX_HP + SHIELD_HP, magazine_size=0, reserve_ammo=0,
    #     fire_interval=0.5, reload_time=0.0, projectile=False, recoil=0.0,
    #     bullet_lifetime=0.2, vision_radius=SCYTHE_RANGE,
}
WEAPONS.update(SPECIAL_CRATE_WEAPONS)
WEAPONS["spirit_trial"] = WeaponConfig(
    "영혼탄환", damage=25, magazine_size=0, reserve_ammo=0,
    fire_interval=0.0, bullet_size=10, bullet_speed=20.0,
    projectile=True, recoil=0.0, bullet_lifetime=1.5,
    vision_radius=WEAPON_VISION_RADIUS, vision_fov=180, vision_width=420,
)

WEAPON_KEYS = ("pistol", "rifle", "shotgun", "sniper", "smg", "knife")
PRIMARY_WEAPON_IDS = ("rifle", "shotgun", "sniper", "smg")
DEFAULT_PRIMARY_WEAPON_ID = PRIMARY_WEAPON_IDS[0]
MELEE_WEAPON_IDS = frozenset(("knife", "bat", "scythe"))


class SpecialWeaponCrate:
    """특수상자를 열 때마다 등록된 무기 중 하나를 선택합니다."""

    def __init__(self):
        self.last_weapon_id = None

    def open(self):
        weapon_ids = tuple(SPECIAL_CRATE_WEAPONS)
        if not weapon_ids:
            return None
        if len(weapon_ids) > 1:
            weapon_ids = tuple(
                weapon_id for weapon_id in weapon_ids
                if weapon_id != self.last_weapon_id
            )
        self.last_weapon_id = random.choice(weapon_ids)
        return self.last_weapon_id


def next_special_weapon_id(current_weapon_id):
    """Return the next crate weapon in stable order for practice-mode selection."""
    weapon_ids = tuple(SPECIAL_CRATE_WEAPONS)
    if not weapon_ids:
        return None
    try:
        current_index = weapon_ids.index(current_weapon_id)
    except ValueError:
        return weapon_ids[0]
    return weapon_ids[(current_index + 1) % len(weapon_ids)]


class WeaponState:
    def __init__(self, weapon_id=DEFAULT_WEAPON_ID):
        self.weapon_id = weapon_id
        self.magazine_ammo = WEAPONS[weapon_id].magazine_size
        self.reserve_ammo = WEAPONS[weapon_id].reserve_ammo
        self.unlimited_ammo = False
        self.infinite_reserve = False
        self._ammo_by_weapon = {
            weapon_id: (self.magazine_ammo, self.reserve_ammo),
        }
        self.last_fired_at = 0.0
        self.reloading = False
        self.reload_started_at = 0.0
        self.reload_finished_at = 0.0
        self._unlimited_rounds_fired = {}

    @property
    def config(self):
        return WEAPONS[self.weapon_id]

    def select(self, weapon_id):
        if weapon_id not in WEAPONS:
            return False
        if weapon_id == self.weapon_id:
            return True
        self._ammo_by_weapon[self.weapon_id] = (self.magazine_ammo, self.reserve_ammo)
        self.weapon_id = weapon_id
        config = self.config
        self.magazine_ammo, self.reserve_ammo = self._ammo_by_weapon.setdefault(
            weapon_id,
            (config.magazine_size, config.reserve_ammo),
        )
        self.last_fired_at = 0.0
        self.reloading = False
        self.reload_started_at = 0.0
        self.reload_finished_at = 0.0
        self._unlimited_rounds_fired.clear()
        return True

    def reset(self, weapon_id=None):
        if weapon_id in WEAPONS:
            self.weapon_id = weapon_id
        config = self.config
        self.unlimited_ammo = False
        self.infinite_reserve = False
        self.magazine_ammo = config.magazine_size
        self.reserve_ammo = config.reserve_ammo
        self._ammo_by_weapon = {
            self.weapon_id: (self.magazine_ammo, self.reserve_ammo),
        }
        self.last_fired_at = 0.0
        self.reloading = False
        self.reload_started_at = 0.0
        self.reload_finished_at = 0.0
        self._unlimited_rounds_fired.clear()

    def set_unlimited_ammo(self, enabled):
        enabled = bool(enabled)
        if enabled == self.unlimited_ammo:
            return
        self.unlimited_ammo = enabled
        self._unlimited_rounds_fired.clear()
        self.reloading = False
        self.reload_started_at = 0.0
        self.reload_finished_at = 0.0

    def set_infinite_reserve(self, enabled):
        self.infinite_reserve = bool(enabled)

    def reset_weapon_ammo(self, weapon_id):
        if weapon_id not in WEAPONS:
            return False
        config = WEAPONS[weapon_id]
        self._ammo_by_weapon[weapon_id] = (
            config.magazine_size,
            config.reserve_ammo,
        )
        if self.weapon_id == weapon_id:
            self.magazine_ammo, self.reserve_ammo = self._ammo_by_weapon[weapon_id]
        return True

    def add_reserve_ammo(self, amount, weapon_id=None):
        weapon_id = weapon_id or self.weapon_id
        if weapon_id not in WEAPONS or amount <= 0:
            return False
        config = WEAPONS[weapon_id]
        if weapon_id == self.weapon_id:
            magazine_ammo, reserve_ammo = self.magazine_ammo, self.reserve_ammo
        else:
            magazine_ammo, reserve_ammo = self._ammo_by_weapon.get(
                weapon_id,
                (config.magazine_size, config.reserve_ammo),
            )
        self._ammo_by_weapon[weapon_id] = (
            magazine_ammo,
            reserve_ammo + amount,
        )
        if self.weapon_id == weapon_id:
            self.magazine_ammo, self.reserve_ammo = self._ammo_by_weapon[weapon_id]
        return True

    def refill_magazine(self, weapon_id=None):
        weapon_id = weapon_id or self.weapon_id
        if weapon_id not in WEAPONS:
            return False
        config = WEAPONS[weapon_id]
        if weapon_id == self.weapon_id:
            reserve_ammo = self.reserve_ammo
        else:
            _, reserve_ammo = self._ammo_by_weapon.get(
                weapon_id,
                (config.magazine_size, config.reserve_ammo),
            )
        self._ammo_by_weapon[weapon_id] = (config.magazine_size, reserve_ammo)
        if self.weapon_id == weapon_id:
            self.magazine_ammo = config.magazine_size
        return True

    def can_fire(self):
        now = time.monotonic()
        return (
            not self.reloading
            and (
                not self.config.projectile
                or self.unlimited_ammo
                or self.magazine_ammo > 0
            )
            and now - self.last_fired_at >= self.config.fire_interval
        )

    def consume_round(self):
        if self.config.projectile:
            if self.unlimited_ammo:
                magazine_size = self.config.magazine_size
                if magazine_size > 0:
                    rounds_fired = self._unlimited_rounds_fired.get(
                        self.weapon_id, 0
                    ) + 1
                    if rounds_fired >= magazine_size:
                        self._unlimited_rounds_fired[self.weapon_id] = 0
                        now = time.monotonic()
                        self.reloading = True
                        self.reload_started_at = now
                        self.reload_finished_at = now + max(
                            0.1, self.config.reload_time
                        )
                    else:
                        self._unlimited_rounds_fired[self.weapon_id] = rounds_fired
            else:
                self.magazine_ammo -= 1
        self.last_fired_at = time.monotonic()

    def is_reloading_now(self):
        return self.reloading

    def start_reload(self):
        if self.reloading:
            return False
        if self.unlimited_ammo:
            if (
                not self.config.projectile
                or self.config.magazine_size <= 0
                or self.config.reload_time <= 0
                or self.magazine_ammo <= 0
                or not self._unlimited_rounds_fired.get(self.weapon_id, 0)
            ):
                return False
            now = time.monotonic()
            self._unlimited_rounds_fired[self.weapon_id] = 0
            self.reloading = True
            self.reload_started_at = now
            self.reload_finished_at = now + self.config.reload_time
            return True
        if self.config.magazine_size <= 0:
            return False
        if self.magazine_ammo >= self.config.magazine_size:
            return False
        if not self.infinite_reserve and self.reserve_ammo <= 0:
            return False

        now = time.monotonic()
        self.reloading = True
        self.reload_started_at = now
        self.reload_finished_at = now + max(0.1, self.config.reload_time)
        return True

    def update_reload(self):
        if not self.reloading:
            return False
        if time.monotonic() < self.reload_finished_at:
            return False

        if self.unlimited_ammo:
            self.reloading = False
            self.reload_started_at = 0.0
            self.reload_finished_at = 0.0
            self._unlimited_rounds_fired[self.weapon_id] = 0
            return True

        missing = self.config.magazine_size - self.magazine_ammo
        loaded = (
            missing
            if self.infinite_reserve
            else min(missing, self.reserve_ammo)
        )
        if loaded <= 0:
            self.reloading = False
            self.reload_started_at = 0.0
            self.reload_finished_at = 0.0
            return False

        self.magazine_ammo += loaded
        if not self.infinite_reserve:
            self.reserve_ammo -= loaded
        self.reloading = False
        self.reload_started_at = 0.0
        self.reload_finished_at = 0.0
        return True

    def reload(self):
        return self.start_reload()

    def ammo_text(self):
        if self.reloading:
            return f"재장전 {self.config.name}..."
        reserve = "∞" if self.infinite_reserve else self.reserve_ammo
        return f"{self.magazine_ammo}/{reserve}"
