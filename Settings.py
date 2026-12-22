"""클라이언트 설정값과 로컬 저장을 관리합니다."""

import json
from pathlib import Path

import pygame


KEY_ACTION_LABELS = {
    "move_up": "위로 이동",
    "move_down": "아래로 이동",
    "move_left": "왼쪽 이동",
    "move_right": "오른쪽 이동",
    "sprint": "달리기",
    "dash": "대시",
    "skill_inventory": "스킬 인벤토리",
    "use_healing": "회복 아이템 사용",
    "skill_action": "텔레포트",
    "reload": "재장전",
    "vision": "시야 모양 변경",
    "remove_device": "지뢰·와드 제거",
    "slot_q": "스킬 슬롯 1",
    "slot_e": "스킬 슬롯 2",
    "slot_t": "스킬 슬롯 3",
    "toggle_minimap": "\ubbf8\ub2c8\ub9f5 \ud45c\uc2dc \uc804\ud658",
}

DEFAULT_KEY_BINDINGS = {
    "move_up": pygame.K_w,
    "move_down": pygame.K_s,
    "move_left": pygame.K_a,
    "move_right": pygame.K_d,
    "sprint": pygame.K_LSHIFT,
    "dash": pygame.K_g,
    "skill_inventory": pygame.K_TAB,
    "use_healing": pygame.K_h,
    "skill_action": pygame.K_f,
    "toggle_minimap": pygame.K_m,
    "reload": pygame.K_r,
    "slot_q": pygame.K_q,
    "slot_e": pygame.K_e,
    "slot_t": pygame.K_t,
    "vision": pygame.K_v,
    "remove_device": pygame.K_x,
}
RESERVED_KEYS = {
    pygame.K_UNKNOWN, pygame.K_ESCAPE,
    pygame.K_1, pygame.K_2, pygame.K_3, pygame.K_4,
    pygame.K_F1, pygame.K_F3, pygame.K_F8, pygame.K_F9, pygame.K_F10,
}

SETTINGS_PATH = Path(__file__).resolve().with_name("settings.json")
MOUSE_SENSITIVITY_MIN = 0.1
MOUSE_SENSITIVITY_MAX = 6.0
DEFAULT_SETTINGS = {
    "mouse_sensitivity": 1.0,
    "sound_volume": 0.7,
    "music_enabled": True,
    "owned_skills_only": False,
    "show_sound_zones": False,
    "show_aim_ray": False,
}
settings = DEFAULT_SETTINGS.copy()
key_bindings = DEFAULT_KEY_BINDINGS.copy()


def load_settings():
    """읽을 수 있는 설정값만 가져오고 나머지는 기본값으로 둡니다."""
    try:
        saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return

    sensitivity = saved.get("mouse_sensitivity", settings["mouse_sensitivity"])
    if isinstance(sensitivity, (int, float)):
        settings["mouse_sensitivity"] = min(
            MOUSE_SENSITIVITY_MAX,
            max(MOUSE_SENSITIVITY_MIN, float(sensitivity)),
        )
    sound_volume = saved.get("sound_volume", settings["sound_volume"])
    if isinstance(sound_volume, (int, float)):
        settings["sound_volume"] = min(1.0, max(0.0, float(sound_volume)))
    if isinstance(saved.get("music_enabled"), bool):
        settings["music_enabled"] = saved["music_enabled"]
    if isinstance(saved.get("owned_skills_only"), bool):
        settings["owned_skills_only"] = saved["owned_skills_only"]
    if isinstance(saved.get("show_sound_zones"), bool):
        settings["show_sound_zones"] = saved["show_sound_zones"]
    if isinstance(saved.get("show_aim_ray"), bool):
        settings["show_aim_ray"] = saved["show_aim_ray"]

    saved_bindings = saved.get("key_bindings", {})
    if isinstance(saved_bindings, dict):
        for action in DEFAULT_KEY_BINDINGS:
            key = saved_bindings.get(action)
            if isinstance(key, int) and key >= 0 and key != pygame.K_F3:
                key_bindings[action] = key
        if "vision" not in saved_bindings and key_bindings["skill_inventory"] == pygame.K_b:
            key_bindings["skill_inventory"] = pygame.K_TAB


def save_settings():
    data = {
        **settings,
        "key_bindings": key_bindings,
    }
    SETTINGS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def reset_settings():
    """Restore all options and key bindings, then save the defaults."""
    settings.clear()
    settings.update(DEFAULT_SETTINGS)
    key_bindings.clear()
    key_bindings.update(DEFAULT_KEY_BINDINGS)
    save_settings()


def get_key(action):
    return key_bindings[action]


def rebind_key(action, key):
    """이미 배정한 키를 선택하면 두 동작의 키를 교환합니다."""
    if key in RESERVED_KEYS:
        return False
    for other, bound in key_bindings.items():
        if bound == key:
            key_bindings[other] = key_bindings[action]
            break
    key_bindings[action] = key
    return True


def is_key_in_use(action, key):
    return any(
        other_action != action and bound_key == key
        for other_action, bound_key in key_bindings.items()
    )


def key_label(action):
    return pygame.key.name(get_key(action)).upper()


load_settings()
