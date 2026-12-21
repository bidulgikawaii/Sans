"""게임에서 사용하는 이미지와 애니메이션 프레임을 한 번 로드합니다."""

# Surface를 초기화 단계에 준비해 게임 루프에서 디스크 읽기와 변환을 반복하지 않습니다.
import re
from pathlib import Path

import pygame
from GameRendering import draw_reverse_icon

from Config import (
    MAIN_SCREEN_IMAGE_SIZES,
    PISTOL_IMAGE_SIZE,
    REVERSE_SKILL_NAME,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
    SKILL_ICON_SIZE,
    SKILL_PANEL_SIZE,
)


SKILL_ICON_FILES = {
    "폭탄받아라!": "Bomb.png",
    "매의 눈": "egle_Eyes.png",
    "그랩": "Grab.png",
    "보호막": "ProtectShield.png",
    "은신": "Invis.png",
    "텔포": "Tp.png",
    "기절탄": "Stun_Icon.png",
    "자폭": "SelfBoom.png",
    "와드": "Ward.png",
    "지뢰": "Mine.png",
    "플레어건": "flaregun.png",
    "영혼탄환": "SoulBullet.png",
}
PLAYER_FRAME_SIZE = (72, 72)
PLAYER_VISIBLE_SIZE = (44, 64)


GOLDEN_REVOLVER_IMAGE_SIZE = (96, 56)


class Imageload:
    """Pygame Surface 자산을 캐시해 기존 getter 인터페이스로 제공합니다."""

    _WEAPON_IMAGE_ATTRIBUTES = {
        "pistol": "Pistol",
        "rifle": "Liple",
        "smg": "Gigwan",
        "sniper": "Sniper",
        "shotgun": "ShotGun",
        "knife": "HBlade",
        "flaregun": "FlareGun",
        "bat": "BatIcon",
        "blackhole_generator": "BlackHoleGun",
        "plasma_cannon": "PlasmaGun",
        "Revolver_golden": "GoldenRevolver",
        "scythe": "Scythe",

    }

    def __init__(self):
        # convert_alpha()를 쓰므로 Pygame 디스플레이 초기화 이후 생성해야 합니다.
        self.root = Path(__file__).resolve().parent / "Image"
        self.player_path = self.root / "Player.png"
        self.backGround = str(self.root / "Back")  # 기존 속성명과 자료형 유지
        self.BackG = self._load_image_file(self.root / "BackG.png")
        self.KillLog = self._load_kill_log()

        self.Liple = self._load_scaled_image("Liple.png", (128, 64))
        self.Pistol = self._load_scaled_image("pistol_idle_transparent.png", PISTOL_IMAGE_SIZE)
        self.PistolFire = self._load_scaled_image("pistol_fire_transparent.png", PISTOL_IMAGE_SIZE)
        self.PistolSmoke = self._load_scaled_image("pistol_smoke_transparent.png", PISTOL_IMAGE_SIZE)
        self.Gigwan = self._load_scaled_image("Gigwan.png", (128, 64))
        self.HBlade = self._load_animation("karambit", (128, 128))
        self.Bat = self._load_animation("hyeonminbat", (128, 128))
        self.Scythe = self._load_animation("nat_", (192, 192))
        self.Blink = self._load_animation(
            "blink_", (256, 144), directory="blink-frames"
        )
        self.Comet = self._load_animation(
            "comet-on-a-path_",
            (72, 72),
            directory="comet-on-a-path-frames (1)",
        )
        self.SpiritTrialGhost = self._load_animation(
            "floating-ghost_",
            (56, 56),
            directory="floating-ghost-frames",
        )
        self.SpiritTrialAura = self._load_animation(
            "haunted-candle-blue-flame_",
            (88, 88),
            directory="haunted-candle-blue-flame-frames",
        )
        self.BatIcon = self.Bat[0] if self.Bat else self._create_flaregun_image()
        self.Expo = self._load_animation("Expo", (128, 128))
        self.BlackHoleEffect = self._load_animation(
            "black-hole_", (160, 160), directory="Black_Hole_Effect"
        )
        self.BlackHoleBullet = self._load_animation(
            "black-hole_", (72, 72), directory="black_hole_Bullet"
        )
        self.ManaLance = self._load_animation(
            "mana-lance_", (256, 136), directory="mana-lance-frames"
        )
        self.ManaDrain = self._load_animation(
            "mana-drain_", (256, 88), directory="mana-drain-frames"
        )
        self.IonCannon = self._load_animation(
            "ion-cannon_", directory="ion-cannon-frames"
        )
        self.GoldenRevolverBullet = self._load_animation(
            "pixel-art-blue-fireball_",
            (56, 32),
            directory="Golden_Revolver_Bullet",
        )
        self.GoldenSun = self._load_animation(
            "eclipse_",
            (1200, 675),
            directory="the sun",
        )
        golden_revolver = self._load_image_file(
            self.root / "GoldenRevolver.png"
        )
        if golden_revolver is not None:
            visible_bounds = golden_revolver.get_bounding_rect(min_alpha=8)
            self.GoldenRevolver = (
                pygame.transform.smoothscale(
                    golden_revolver.subsurface(visible_bounds),
                    GOLDEN_REVOLVER_IMAGE_SIZE,
                )
                if visible_bounds.width > 0 and visible_bounds.height > 0
                else None
            )
        else:
            self.GoldenRevolver = None
        self.CooldownReady = self._load_animation(
            "cooldown-ready_",
            directory="cooldown-ready-frames",
        )
        self.MarkedForDeath = self._load_animation(
            "marked-for-death_",
            (112, 112),
            directory="marked-for-death-frames",
        )
        flaregun = self._load_scaled_image("flaregun.png", (96, 48))
        self.FlareGun = flaregun if flaregun is not None else self._create_flaregun_image()
        self.PlasmaGun = self._load_scaled_image("plazmaGun.png", (128, 64))
        if self.PlasmaGun is None:
            self.PlasmaGun = self._create_plasma_gun_image()
        black_hole_gun = self._load_scaled_image("black_gun.png", (96, 72))
        self.BlackHoleGun = (
            black_hole_gun
            if black_hole_gun is not None
            else (
                pygame.transform.smoothscale(self.BlackHoleBullet[0], (96, 72))
                if self.BlackHoleBullet
                else self._create_blackhole_gun_image()
            )
        )
        self.Sniper = self._load_scaled_image("Sniper.png", (192, 64))
        shotgun = self._load_scaled_image("ShotGun_3.png", (128, 64))
        self.ShotGun = [shotgun] if shotgun is not None else []
        self.WeaponPreviewImages = {
            "pistol": self._load_weapon_preview_image("pistol_idle_transparent.png"),
            "rifle": self._load_weapon_preview_image("Liple.png"),
            "smg": self._load_weapon_preview_image("Gigwan.png"),
            "sniper": self._load_weapon_preview_image("Sniper.png"),
            "shotgun": self._load_weapon_preview_image("ShotGun_3.png"),
            "blackhole_generator": self._load_weapon_preview_image("black_gun.png"),
            "plasma_cannon": self._load_weapon_preview_image("plazmaGun.png"),
        }

        self.Tile = self._load_scaled_image("Tile.png", (64, 64))
        self.Player = self._load_player_frame("Player.png")
        self.PlayerWalk = [
            frame for frame in (
                self._load_player_frame("PlayerWalk (1).png"),
                self._load_player_frame("PlayerWalk (2).png"),
            )
            if frame is not None
        ]
        self.HpBar = self._load_image_file(self.root / "HpBar.png")
        self.HealIcon = self._load_scaled_image("Heal_Icon.png", (72, 72))
        self.SkillWindow = self._load_image_file(self.root / "SkillWindow.png")
        self.QuickSlot = self._load_image_file(self.root / "QuickSlot.png")
        self.TpStatue = self._load_scaled_image(
            "TpStatue.png",
            (SKILL_PANEL_SIZE[1], SKILL_PANEL_SIZE[1]),
        )
        self.WardSet = self._load_scaled_image("ward_Set.PNG", (160, 160))
        hurt = self._load_image_file(self.root / "Hurt.png")
        self.Hurt = (
            pygame.transform.smoothscale(hurt, (SCREEN_WIDTH, SCREEN_HEIGHT))
            if hurt is not None
            else None
        )

        self.TitleImages = self._load_title_images()
        if self.BackG is not None:
            self.TitleImages["BackG"] = self.BackG
        self.skill_icons = {
            name: self._load_scaled_image(filename, (SKILL_ICON_SIZE, SKILL_ICON_SIZE))
            for name, filename in SKILL_ICON_FILES.items()
        }
        reverse_icon = pygame.Surface((SKILL_ICON_SIZE, SKILL_ICON_SIZE), pygame.SRCALPHA)
        pygame.draw.rect(reverse_icon, (60, 16, 79), reverse_icon.get_rect(), border_radius=12)
        pygame.draw.rect(reverse_icon, (239, 77, 196), reverse_icon.get_rect(), 3, border_radius=12)
        draw_reverse_icon(reverse_icon, reverse_icon.get_rect().center, 2)
        self.skill_icons[REVERSE_SKILL_NAME] = reverse_icon
        self.PlasmaSkillIcon = pygame.transform.smoothscale(
            self.PlasmaGun, (SKILL_ICON_SIZE, SKILL_ICON_SIZE)
        )
        self.Protect = self._load_image_file(self.root / "Protect.png")
        self.GrassTile = self._load_scaled_image("Grass.jpg", (64, 64))
        if self.GrassTile is None:
            self.GrassTile = self._load_scaled_image("GrassTile.png", (64, 64))
        self.DirtTiles = self._load_dirt_tiles()
        self.DirtTile = (
            self.DirtTiles[0]
            if self.DirtTiles
            else self._load_scaled_image("Dirt.png", (64, 64))
        )
        self.WaterTile = self._load_scaled_image("water.png", (64, 64))
        self.UnbreakableTile = self._load_scaled_image(
            "UnbreakAble.png", (64, 64)
        )

    @staticmethod
    def _load_image_file(path):
        """파일이 있으면 투명도를 보존해 로드하고, 없으면 None을 반환합니다."""
        path = Path(path)
        if not path.is_file():
            return None
        return pygame.image.load(str(path)).convert_alpha()

    def _load_scaled_image(self, filename, size):
        image = self._load_image_file(self.root / filename)
        if image is None:
            return None
        return pygame.transform.smoothscale(image, size)

    def _load_dirt_tiles(self):
        filenames = (
            "dirt1.jpg",
            "dirt2.jpg",
            "dirt3.png",
            "dirt4.png",
            "dirt5.png",
        )
        return tuple(
            image
            for image in (
                self._load_scaled_image(filename, (64, 64))
                for filename in filenames
            )
            if image is not None
        )

    def _load_weapon_preview_image(self, filename):
        """Cache a compact source-ratio preview, separate from in-game sprites."""
        image = self._load_image_file(self.root / filename)
        if image is None:
            return None
        visible_rect = image.get_bounding_rect(min_alpha=1)
        if visible_rect.width <= 0 or visible_rect.height <= 0:
            return None
        visible_image = image.subsurface(visible_rect).copy()
        max_width, max_height = 480, 240
        scale = min(
            1.0,
            max_width / visible_image.get_width(),
            max_height / visible_image.get_height(),
        )
        if scale < 1.0:
            visible_image = pygame.transform.smoothscale(
                visible_image,
                (
                    max(1, round(visible_image.get_width() * scale)),
                    max(1, round(visible_image.get_height() * scale)),
                ),
            )
        return visible_image

    def _load_kill_log(self):
        """킬로그 장식의 투명 여백을 제거해 화면에서 쓰기 좋은 크기로 준비합니다."""
        image = self._load_image_file(self.root / "KillLog.png")
        if image is None:
            return None

        visible_rect = image.get_bounding_rect(min_alpha=1)
        if visible_rect.width <= 0 or visible_rect.height <= 0:
            return None

        # 원본은 캔버스가 매우 크고 장식은 중앙에 있으므로 보이는 부분만 캐싱합니다.
        panel = image.subsurface(visible_rect).copy()
        panel_width = 480
        panel_height = round(panel_width * visible_rect.height / visible_rect.width)
        return pygame.transform.smoothscale(panel, (panel_width, panel_height))

    def _load_player_frame(self, filename):
        image = self._load_image_file(self.root / filename)
        if image is None:
            return None
        visible_rect = image.get_bounding_rect(min_alpha=8)
        if visible_rect.width <= 0 or visible_rect.height <= 0:
            return None
        visible_image = image.subsurface(visible_rect).copy()
        visible_image = pygame.transform.smoothscale(visible_image, PLAYER_VISIBLE_SIZE)
        frame = pygame.Surface(PLAYER_FRAME_SIZE, pygame.SRCALPHA)
        frame.blit(visible_image, visible_image.get_rect(center=frame.get_rect().center))
        return frame

    def _load_animation(
        self, prefix, target_size=None, directory=None, stretch_to_target=False
    ):
        """괄호 또는 밑줄 뒤의 숫자를 기준으로 프레임을 정렬해 로드합니다."""
        animation_dir = self.root / directory if directory else self.root
        if not animation_dir.is_dir():
            return []
        paths = [
            path for path in animation_dir.iterdir()
            if path.is_file() and path.suffix.lower() == ".png"
            and path.name.lower().startswith(prefix.lower())
        ]

        def frame_number(path):
            match = re.search(r"\((\d+)\)|_(\d+)$", path.stem)


            return int(match.group(1) or match.group(2)) if match else -1

    
        ordered_paths = sorted(paths, key=frame_number)
        if target_size is None:
            images = []
            for path in ordered_paths:
                image = self._load_image_file(path)
                if image is not None:
                    images.append(image)
            return images

        bounds = []
        for path in ordered_paths:
            image = self._load_image_file(path)
            if image is not None:
                bounds.append((
                    path,
                    image.get_bounding_rect(min_alpha=8),
                    image.get_size(),
                ))
                del image
        visible_bounds = [
            item[1] for item in bounds if item[1].width and item[1].height
        ]
        #print(f"애니메이션프레임 {len(visible_bounds)}개")
        if not visible_bounds:
            frames = []
            for item in bounds:
                image = self._load_image_file(item[0])
                if image is not None:
                    frames.append(pygame.transform.smoothscale(image, target_size))
            return frames

        left = min(rect.left for rect in visible_bounds)
        top = min(rect.top for rect in visible_bounds)
        right = max(rect.right for rect in visible_bounds)
        bottom = max(rect.bottom for rect in visible_bounds)
        crop = pygame.Rect(left, top, right - left, bottom - top)
        frames = []
        shared_canvas = len({item[2] for item in bounds}) == 1
        for item in bounds:
            path, visible_rect = item[0], item[1]
            image = self._load_image_file(path)
            if image is None:
                continue
            frame = pygame.Surface(target_size, pygame.SRCALPHA)
            frame_crop = (
                visible_rect
                if stretch_to_target
                else crop if shared_canvas else visible_rect
            )
            if frame_crop.width and frame_crop.height:
                visible = image.subsurface(frame_crop).copy()
                if stretch_to_target:
                    frame_size = target_size
                else:
                    frame_scale = min(
                        target_size[0] / frame_crop.width,
                        target_size[1] / frame_crop.height,
                    )
                    frame_size = (
                        max(1, round(frame_crop.width * frame_scale)),
                        max(1, round(frame_crop.height * frame_scale)),
                    )
                visible = pygame.transform.smoothscale(visible, frame_size)
            else:
                visible = pygame.transform.smoothscale(image, target_size)
            frame.blit(visible, visible.get_rect(center=frame.get_rect().center))
            frames.append(frame)
            del image, visible
        return frames

    @staticmethod
    def _create_flaregun_image():
        image = pygame.Surface((72, 36), pygame.SRCALPHA)
        pygame.draw.rect(image, (70, 75, 90), (13, 10, 48, 14), border_radius=4)
        pygame.draw.rect(image, (245, 120, 55), (31, 7, 18, 20), border_radius=3)
        pygame.draw.rect(image, (180, 190, 200), (55, 13, 15, 8), border_radius=2)
        pygame.draw.polygon(image, (50, 55, 65), ((20, 22), (38, 22), (33, 35), (23, 35)))
        pygame.draw.circle(image, (255, 225, 145), (45, 17), 3)
        return image

    @staticmethod
    def _create_plasma_gun_image():
        image = pygame.Surface((96, 48), pygame.SRCALPHA)
        pygame.draw.rect(image, (35, 55, 85), (12, 14, 58, 16), border_radius=5)
        pygame.draw.rect(image, (80, 210, 255), (53, 11, 28, 22), border_radius=4)
        pygame.draw.polygon(image, (45, 60, 95), ((18, 28), (42, 28), (34, 44), (20, 44)))
        pygame.draw.circle(image, (220, 255, 255), (68, 22), 5)
        return image

    @staticmethod
    def _create_blackhole_gun_image():
        image = pygame.Surface((96, 48), pygame.SRCALPHA)
        pygame.draw.rect(image, (32, 28, 48), (12, 14, 62, 16), border_radius=5)
        pygame.draw.rect(image, (110, 70, 170), (48, 10, 30, 24), border_radius=5)
        pygame.draw.circle(image, (25, 10, 38), (66, 22), 9)
        pygame.draw.circle(image, (190, 120, 255), (66, 22), 11, 2)
        pygame.draw.polygon(image, (42, 32, 58), ((20, 28), (44, 28), (36, 44), (23, 44)))
        return image

    def _load_title_images(self):
        image_dir = self.root / "MainScreen"
        images = {}
        if not image_dir.is_dir():
            return images
        # 화면에서 쓰는 파일만 한 번 순회해 읽고, 크기 지정이 있는 자산만 축소합니다.
        for path in image_dir.iterdir():
            if not path.is_file() or path.suffix.lower() != ".png":
                continue
            image = self._load_image_file(path)
            if image is None:
                continue
            size = MAIN_SCREEN_IMAGE_SIZES.get(path.stem)
            images[path.stem] = pygame.transform.smoothscale(image, size) if size else image
        return images

    def GetLiple(self):
        return self.Liple

    def GetKillLog(self):
        return self.KillLog

    def GetTitles(self):
        return self.TitleImages

    def GetTitiles(self):
        """기존 호출부의 오탈자 메서드를 호환용 별칭으로 유지합니다."""
        return self.GetTitles()

    def GetShotGun(self, index=0):
        return self.ShotGun[index]

    def GetGigwan(self):
        return self.Gigwan

    def GetPlayer(self):
        return self.Player

    def GetPlayerWalkFrames(self):
        return self.PlayerWalk

    def GetPistol(self):
        return self.Pistol

    def GetPistolFire(self):
        return self.PistolFire

    def GetPistolSmoke(self):
        return self.PistolSmoke

    def GetSniper(self):
        return self.Sniper

    def GetWeaponImage(self, weapon_id):
        attribute = self._WEAPON_IMAGE_ATTRIBUTES.get(weapon_id)
        image = getattr(self, attribute, None) if attribute else None
        if isinstance(image, (list, tuple)):
            image = image[0] if image else None
        if image is None:
            return self.PlasmaGun
        return image

    def GetWeaponPreviewImage(self, weapon_id):
        image = self.WeaponPreviewImages.get(weapon_id)
        return image if image is not None else self.GetWeaponImage(weapon_id)

    def GetBladeFrames(self):
        return self.HBlade

    def GetBatFrames(self):
        return self.Bat

    def GetScytheFrames(self):
        return self.Scythe

    def GetBlinkFrames(self):
        return self.Blink

    def GetCometFrames(self):
        return self.Comet

    def GetSpiritTrialGhostFrames(self):
        return self.SpiritTrialGhost

    def GetSpiritTrialAuraFrames(self):
        return self.SpiritTrialAura

    def GetHurtImage(self):
        return self.Hurt

    def GetExplosionFrames(self):
        return self.Expo

    def GetBlackHoleEffectFrames(self):
        return self.BlackHoleEffect

    def GetBlackHoleBulletFrames(self):
        return self.BlackHoleBullet

    def GetManaLanceFrames(self):
        return self.ManaLance

    def GetIonCannonFrames(self):
        return self.IonCannon

    def GetGoldenRevolverBulletFrames(self):
        return self.GoldenRevolverBullet

    def GetGoldenSunFrames(self):
        return self.GoldenSun

    def GetCooldownReadyFrames(self):
        return self.CooldownReady

    def GetMarkedForDeathFrames(self):
        return self.MarkedForDeath

    def GetTileTest(self):
        return self.Tile

    def GetSkillIcon(self, skill_name):
        skill_icon = self.skill_icons.get(skill_name)
        if skill_icon is not None:
            return skill_icon
        return self.PlasmaSkillIcon

    def GetProtectImage(self):
        return self.Protect

    def GetWardImage(self):
        return self.WardSet

    def GetGrassTile(self):
        return self.GrassTile

    def GetDirtTile(self):
        return self.DirtTile

    def GetDirtTiles(self):
        return self.DirtTiles

    def GetWaterTile(self):
        return self.WaterTile

    def GetUnbreakableTile(self):
        return self.UnbreakableTile
