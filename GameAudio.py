import os
import unicodedata

import pygame

from Settings import settings

_loaded_sounds = []
_sound_volume_scales = {}
_scheduled_effect_sounds = []
SPATIAL_SOUND_RADII = (360, 520, 720)
SPATIAL_SOUND_VOLUME_SCALES = (1.0, 0.62, 0.3)
BAT_SOUND_VOLUME_SCALE = 0.6
BLACKHOLE_SOUND_VOLUME_SCALE = 3.0
MUSIC_VOLUME_SCALE = 0.45
BACKGROUND_MUSIC = {
    "title": "title.mp3",
    "battle": "Battle.wav",
    "flagdown_pick": "flagdownSkillSelect.mp3",
}
_current_music_track = None
_failed_music_tracks = set()

WEAPON_SOUND_FILES = {
    "sword_swing": "Sword swing.mp3",
    "laser_shoot": "plazma shoot.mp3",
    "blackhole_spawn": "BlackholeV2.mp3",
    "golden_revolver_fire": "Gold_revolver.m4a",
    "rifle_fire": "라이플 사운드.mp3",
    "rifle_reload": "라이플 장전 사운드.mp3",
    "shotgun_fire": "샷건 발사 사운드.mp3",
    "shotgun_interval": "샷건 발사 간격 사운드.mp3",
    "shotgun_reload": "샷건 장전 사운드.mp3",
    "sniper_fire": "저격총 사운드.mp3",
    "sniper_interval": "저격 발사간격 사운드.mp3",
    "sniper_reload": "저격총 장전 사운드.mp3",
    "pistol_fire": "저격총 사운드.mp3",
    "pistol_reload": "저격총 장전 사운드.mp3",
    "bat_equip": "현민빠따 장착.mp3",
    "bat_kill": "현민빠따 킬.mp3",
    "bat_swing": "현민빠따 휘두름.mp3",
}
WEAPON_FIRE_SOUND_SEQUENCES = {
    "pistol": ("pistol_fire", None),
    "rifle": ("rifle_fire", None),
    "shotgun": ("shotgun_fire", "shotgun_interval"),
    "sniper": ("sniper_fire", "sniper_interval"),
    "Revolver_golden": ("golden_revolver_fire", None),
}
WEAPON_RELOAD_SOUND_IDS = {
    "pistol": "pistol_reload",
    "rifle": "rifle_reload",
    "shotgun": "shotgun_reload",
    "sniper": "sniper_reload",
}
PITCHED_SOUND_ALIASES = {
    "pistol_fire": ("sniper_fire", 1.4),
    "pistol_reload": ("sniper_reload", 1.4),
}


# 오디오 자산이나 믹서 초기화 실패를 게임 전체의 시작 실패로 전파하지 않습니다.
def load_effect_sound(filename, volume_scale=1.0):
    """효과음 파일이 없어도 게임이 실행되도록 선택적으로 로드합니다."""
    display_filename = filename
    filename = unicodedata.normalize("NFD", filename)
    sound_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "Sound", filename
    )
    try:
        sound = pygame.mixer.Sound(sound_path)
        sound_id = id(sound)
        _sound_volume_scales[sound_id] = volume_scale
        sound.set_volume(settings["sound_volume"] * volume_scale)
        _loaded_sounds.append(sound)
        return sound
    except (pygame.error, OSError) as error:
        print(f"[사운드 로드 실패] {display_filename}: {error}")
        return None


def pitch_shift_sound(sound, pitch_factor):
    """Return a faster, higher-pitched copy of a decoded mixer sound."""
    if sound is None or pitch_factor <= 0:
        return None
    mixer_settings = pygame.mixer.get_init()
    if mixer_settings is None:
        return None
    try:
        _frequency, mixer_format, channels = mixer_settings
        frame_width = abs(mixer_format) // 8 * channels
        raw_audio = sound.get_raw()
        source_frames = len(raw_audio) // frame_width
        output_frames = int(source_frames / pitch_factor)
        if source_frames <= 0 or output_frames <= 0:
            return None
        pitched_audio = bytearray(output_frames * frame_width)
        for output_index in range(output_frames):
            source_index = min(
                source_frames - 1,
                int(output_index * pitch_factor),
            )
            source_start = source_index * frame_width
            output_start = output_index * frame_width
            pitched_audio[output_start:output_start + frame_width] = raw_audio[
                source_start:source_start + frame_width
            ]
        pitched_sound = pygame.mixer.Sound(buffer=pitched_audio)
        _sound_volume_scales[id(pitched_sound)] = _sound_volume_scales.get(
            id(sound), 1.0
        )
        pitched_sound.set_volume(
            settings["sound_volume"] * _sound_volume_scales[id(pitched_sound)]
        )
        _loaded_sounds.append(pitched_sound)
        return pitched_sound
    except (pygame.error, TypeError, ValueError, ZeroDivisionError) as error:
        print(f"[사운드 피치 변환 실패]: {error}")
        return None


def play_effect_sound(sound, filename, volume_scale=1.0):
    if sound is None:
        return None
    try:
        base_scale = _sound_volume_scales.get(id(sound), 1.0)
        sound.set_volume(settings["sound_volume"] * base_scale * volume_scale)
        return sound.play()
    except pygame.error as error:
        print(f"[사운드 재생 실패] {filename}: {error}")
        return None


def schedule_effect_sound(sound, filename, delay_ms, volume_scale=1.0, now=None):
    if sound is None:
        return False
    if delay_ms < 0:
        raise ValueError("delay_ms must be non-negative")
    scheduled_at = pygame.time.get_ticks() if now is None else now
    _scheduled_effect_sounds.append(
        (scheduled_at + delay_ms, sound, filename, volume_scale)
    )
    return True


def play_scheduled_effect_sounds(now=None):
    if now is None:
        now = pygame.time.get_ticks()
    due_sounds = []
    pending_sounds = []
    for scheduled_at, sound, filename, volume_scale in _scheduled_effect_sounds:
        if scheduled_at <= now:
            due_sounds.append((sound, filename, volume_scale))
        else:
            pending_sounds.append(
                (scheduled_at, sound, filename, volume_scale)
            )
    _scheduled_effect_sounds[:] = pending_sounds
    for sound, filename, volume_scale in due_sounds:
        play_effect_sound(sound, filename, volume_scale)
    return len(due_sounds)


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
    sounds = {}
    for sound_id, filename in WEAPON_SOUND_FILES.items():
        if sound_id in PITCHED_SOUND_ALIASES:
            continue
        sounds[sound_id] = load_effect_sound(
            filename,
            BAT_SOUND_VOLUME_SCALE if sound_id.startswith("bat_") else 1.0,
        )
    for alias, (source_id, pitch_factor) in PITCHED_SOUND_ALIASES.items():
        sounds[alias] = pitch_shift_sound(sounds.get(source_id), pitch_factor)
    return sounds


def spatial_sound_volume_scale(distance):
    """Return the volume tier for a source's world distance from the listener."""
    if distance > SPATIAL_SOUND_RADII[-1]:
        return 0.0
    for radius, volume_scale in zip(
        SPATIAL_SOUND_RADII, SPATIAL_SOUND_VOLUME_SCALES
    ):
        if distance <= radius:
            return volume_scale
    return SPATIAL_SOUND_VOLUME_SCALES[-1]


def play_spatial_weapon_sound(sounds, sound_id, distance):
    filename = WEAPON_SOUND_FILES[sound_id]
    return play_effect_sound(
        sounds.get(sound_id),
        filename,
        spatial_sound_volume_scale(distance)
        * (BLACKHOLE_SOUND_VOLUME_SCALE if sound_id == "blackhole_spawn" else 1.0),
    )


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


def set_background_music(track_id):
    """Switch the looping background track only when the screen changes it."""
    global _current_music_track
    if track_id == _current_music_track:
        return
    _current_music_track = track_id
    try:
        if track_id is None:
            pygame.mixer.music.stop()
            return
        filename = BACKGROUND_MUSIC.get(track_id)
        if filename is None:
            pygame.mixer.music.stop()
            return
        path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "Sound",
            unicodedata.normalize("NFD", filename),
        )
        if not os.path.isfile(path):
            if track_id not in _failed_music_tracks:
                print(f"[배경 음악 파일 없음] {filename}")
                _failed_music_tracks.add(track_id)
            pygame.mixer.music.stop()
            return
        pygame.mixer.music.stop()
        pygame.mixer.music.load(path)
        pygame.mixer.music.set_volume(settings["sound_volume"] * MUSIC_VOLUME_SCALE)
        pygame.mixer.music.play(-1)
    except (pygame.error, OSError) as error:
        if track_id not in _failed_music_tracks:
            print(f"[배경 음악 재생 실패] {track_id}: {error}")
            _failed_music_tracks.add(track_id)


def update_background_music(screen_state):
    if not settings.get("music_enabled", True):
        set_background_music(None)
        return
    if screen_state == "FlagdownPickView":
        track_id = "flagdown_pick"
    elif screen_state in ("GameView", "PracticeView"):
        track_id = "battle"
    elif screen_state in (
        "MainView", "AchievementView", "ModeSelectView", "NameInputView", "LoadingView",
        "SettingsView", "ExitConfirmView", "Victory", "Draw", "GameOver",
    ):
        track_id = "title"
    else:
        track_id = None
    set_background_music(track_id)


def set_effect_volume(volume):
    """로드된 효과음과 현재 재생 중인 채널에 음량을 즉시 반영합니다."""
    for sound in _loaded_sounds:
        try:
            sound.set_volume(volume * _sound_volume_scales.get(id(sound), 1.0))
        except pygame.error as error:
            print(f"[사운드 음량 변경 실패]: {error}")
    try:
        music_volume = volume if settings.get("music_enabled", True) else 0.0
        pygame.mixer.music.set_volume(music_volume * MUSIC_VOLUME_SCALE)
    except pygame.error:
        pass
