import os
import unicodedata

import pygame

from Settings import settings

_loaded_sounds = []

WEAPON_SOUND_FILES = {
    "rifle_fire": "라이플 사운드.mp3",
    "rifle_reload": "라이플 장전 사운드.mp3",
    "shotgun_fire": "샷건 발사 사운드.mp3",
    "shotgun_interval": "샷건 발사 간격 사운드.mp3",
    "shotgun_reload": "샷건 장전 사운드.mp3",
    "sniper_fire": "저격총 사운드.mp3",
    "sniper_interval": "저격 발사간격 사운드.mp3",
    "sniper_reload": "저격총 장전 사운드.mp3",
    "bat_equip": "현민빠따 장착.mp3",
    "bat_kill": "현민빠따 킬.mp3",
    "bat_swing": "현민빠따 휘두름.mp3",
}
WEAPON_FIRE_SOUND_SEQUENCES = {
    "rifle": ("rifle_fire", None),
    "shotgun": ("shotgun_fire", "shotgun_interval"),
    "sniper": ("sniper_fire", "sniper_interval"),
}
WEAPON_RELOAD_SOUND_IDS = {
    "rifle": "rifle_reload",
    "shotgun": "shotgun_reload",
    "sniper": "sniper_reload",
}


# 오디오 자산이나 믹서 초기화 실패를 게임 전체의 시작 실패로 전파하지 않습니다.
def load_effect_sound(filename):
    """효과음 파일이 없어도 게임이 실행되도록 선택적으로 로드합니다."""
    display_filename = filename
    filename = unicodedata.normalize("NFD", filename)
    sound_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "Sound", filename
    )
    try:
        sound = pygame.mixer.Sound(sound_path)
        sound.set_volume(settings["sound_volume"])
        _loaded_sounds.append(sound)
        return sound
    except (pygame.error, OSError) as error:
        print(f"[사운드 로드 실패] {display_filename}: {error}")
        return None


def play_effect_sound(sound, filename):
    if sound is None:
        return None
    try:
        sound.set_volume(settings["sound_volume"])
        return sound.play()
    except pygame.error as error:
        print(f"[사운드 재생 실패] {filename}: {error}")
        return None


def queue_effect_sound(channel, sound, filename):
    if channel is None or sound is None:
        return False
    try:
        channel.queue(sound)
        return True
    except pygame.error as error:
        print(f"[사운드 예약 실패] {filename}: {error}")
        return False


def load_weapon_sounds():
    return {
        sound_id: load_effect_sound(filename)
        for sound_id, filename in WEAPON_SOUND_FILES.items()
    }


def play_weapon_sound(sounds, sound_id, followup_sound_id=None):
    filename = WEAPON_SOUND_FILES[sound_id]
    channel = play_effect_sound(sounds[sound_id], filename)
    if followup_sound_id is None:
        return

    followup_filename = WEAPON_SOUND_FILES[followup_sound_id]
    followup_sound = sounds[followup_sound_id]
    if channel is None:
        play_effect_sound(followup_sound, followup_filename)
    else:
        queue_effect_sound(channel, followup_sound, followup_filename)


def set_effect_volume(volume):
    """로드된 효과음과 현재 재생 중인 채널에 음량을 즉시 반영합니다."""
    for sound in _loaded_sounds:
        try:
            sound.set_volume(volume)
        except pygame.error as error:
            print(f"[사운드 음량 변경 실패]: {error}")