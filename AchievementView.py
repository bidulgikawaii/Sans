"""Personal achievement screen, local profile identity and compact HUD notices."""

from collections import deque
from functools import lru_cache
import threading
import unicodedata
import uuid

import pygame

from Achievements import BY_ID, CATALOG, DATA_DIR, valid_rows
from FontAssets import get_game_font
import NetworkProtocol as protocol


GOLD = (255, 220, 120)
LIGHT = (236, 242, 251)
MUTED = (166, 185, 208)
MINT = (114, 235, 187)
LEVEL = {"쉬움": (126, 207, 250), "보통": GOLD, "어려움": (255, 146, 126)}


@lru_cache(maxsize=1)
def device_id(path=DATA_DIR / "achievement_device.txt"):
    """Keep a private random namespace, never a player's progress, on this PC."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="ascii") as output:
                output.write(uuid.uuid4().hex)
        except FileExistsError:
            pass
        return uuid.UUID(hex=path.read_text(encoding="ascii").strip())
    except (ValueError, OSError):
        return None


def profile_for(name):
    device = device_id()
    if device is not None:
        return uuid.uuid5(device, unicodedata.normalize("NFC", name.strip()[:16])).hex
    return None


class AchievementView:
    def __init__(self):
        self.worker = None
        self.result = None
        self.notices = deque()
        self.toast = None
        self.open("")

    def open(self, name):
        self.name = name
        self.revision = None
        self.stats = {}
        self.earned = set()
        self.message = "기록을 불러오는 중입니다."
        self.next_refresh = 0
        self.page = None
        self.request_session = object()

    @property
    def busy(self):
        return self.worker is not None and self.worker.is_alive()

    def _fetch(self, session, network, reconnect, offline, key, revision):
        # The game socket is idle in the main menu. Never publish a partial reply.
        try:
            if offline and not reconnect():
                self.result = session, None, "오프라인 · 서버에 다시 연결하는 중입니다."
                return
            if network.init_data.get("achievements") is not True:
                self.result = session, None, "이 서버에서는 도전과제를 사용할 수 없습니다."
                return
            network.client.sendall(protocol.dumps({
                "type": "achievements", "profile": key, "revision": revision,
            }))
            data = protocol.loads(network.client.recv(4096))
            if (data.get("type") != "achievements" or type(data.get("revision")) is not int
                    or data["revision"] < 0):
                raise ValueError
            if data["revision"] != revision:
                earned = data.get("earned")
                if (not valid_rows(data.get("achievements")) or not isinstance(earned, list)
                        or not all(isinstance(code, str) for code in earned)):
                    raise ValueError
            else:
                data = {"revision": revision, "saving": data.get("saving", True)}
            self.result = session, data, ""
        except (OSError, ValueError, EOFError):
            self.result = session, None, "서버 연결을 확인하세요. 잠시 후 다시 시도합니다."
            reconnect()

    def update(self, network, reconnect, offline, now):
        if self.busy:
            return
        if self.result is not None:
            session, data, error = self.result
            self.result = None
            if session is self.request_session:
                self._apply(data, error)
                self.next_refresh = now + 3000
        if now >= self.next_refresh:
            key = profile_for(self.name)
            if not key:
                self._apply(None, "이 PC의 프로필 파일을 확인하세요. 기록을 저장할 수 없습니다.")
                self.next_refresh = now + 3000
                return
            self.worker = threading.Thread(
                target=self._fetch,
                args=(self.request_session, network, reconnect, offline, key, self.revision),
                daemon=True,
            )
            self.worker.start()

    def _apply(self, data, message):
        if data is not None:
            if not data.get("saving", True):
                message = "서버 저장 지연 · 확정된 기록만 표시합니다."
            if self.revision == data["revision"] and message == self.message:
                return
            if "achievements" in data:
                self.stats = {row["id"]: row for row in data["achievements"]}
                self.earned = set(data["earned"]).intersection(BY_ID)
                self.revision = data["revision"]
        else:
            if self.revision is None and self.message == message:
                return
            self.stats = {}
            self.earned = set()
            self.revision = None
        self.message = message
        self.page = None

    def draw(self, surface):
        if self.page is None or self.page.get_size() != surface.get_size():
            self.page = pygame.Surface(surface.get_size())
            self._render_page()
        surface.blit(self.page, (0, 0))
        return self.back

    def _render_page(self):
        screen = self.page
        w, h = screen.get_size()
        scale = min(w / 1920, h / 1080)

        def px(n):
            return round(n * scale)

        def label(value, size, color, x, y, anchor="midleft", limit=0):
            text = get_game_font(px(size)).render(value, True, color)
            if limit and text.get_width() > limit:
                text = pygame.transform.smoothscale(
                    text, (limit, round(text.get_height() * limit / text.get_width()))
                )
            screen.blit(text, text.get_rect(**{anchor: (x, y)}))

        screen.fill((12, 20, 34))
        margin, gap = px(68), px(20)
        width = (w - 2 * margin - gap) // 2
        label("도전과제", 48, GOLD, margin, px(62))
        label(self.name, 28, LIGHT, margin + px(250), px(64), limit=px(510))
        label(self.message or "데스매치와 플래그다운에서 달성할 수 있습니다.",
              22, MUTED if not self.message else GOLD, margin, px(119))
        count = str(len(self.earned)) if self.revision is not None else "—"
        label("나의 기록", 23, MUTED, w // 2 + px(10), px(64))
        label(f"{count} / {len(CATALOG)}", 34, LIGHT, w - px(336), px(62), "midright")
        step = (w // 2 - px(340)) // len(CATALOG)
        for i in range(len(CATALOG)):
            bar = pygame.Rect(w // 2 + px(10) + i * step, px(110), step - px(6), px(12))
            pygame.draw.rect(screen, MINT if i < len(self.earned) else (49, 67, 88), bar,
                             border_radius=px(3))
        self.back = pygame.Rect(w - margin - px(200), px(48), px(200), px(72))
        pygame.draw.rect(screen, (34, 49, 69), self.back, border_radius=px(9))
        pygame.draw.rect(screen, (100, 126, 158), self.back, 2, border_radius=px(9))
        label("뒤로  ESC", 25, LIGHT, *self.back.center, "center")

        rows = (len(CATALOG) + 1) // 2
        height = (h - px(204)) // rows
        for i, item in enumerate(CATALOG):
            x = margin + (i % 2) * (width + gap)
            y = px(162) + i // 2 * height
            rect = pygame.Rect(x, y, width, height - px(12))
            done = item.id in self.earned
            stats = self.stats.get(item.id)
            accent = MINT if done else (64, 85, 111)
            pygame.draw.rect(screen, (23, 51, 56) if done else (24, 36, 54), rect,
                             border_radius=px(10))
            pygame.draw.rect(screen, accent, (x, y + px(13), px(5), rect.h - px(26)),
                             border_radius=px(2))
            label(item.difficulty, 20, LEVEL[item.difficulty], x + px(26), y + px(27))
            label(item.name, 27, LIGHT, x + px(108), y + px(26))
            state = "달성" if done else ("미달성" if stats else "확인 전")
            if done:
                cx, cy = rect.right - px(95), y + px(26)
                pygame.draw.lines(screen, MINT, False, [
                    (cx - px(7), cy), (cx, cy + px(6)), (cx + px(12), cy - px(9))
                ], max(2, px(3)))
            label(state, 21, MINT if done else MUTED, rect.right - px(25), y + px(27), "midright")
            label(item.condition, 22, LIGHT, x + px(26), y + px(61), limit=width - px(52))
            first = (stats["first"] or "미달성") if stats else "—"
            total = f'{stats["count"]}명' if stats else "—"
            label(f"최초 달성자   {first}", 20, MUTED, x + px(26), y + px(94), limit=width - px(265))
            label(f"전체 달성자   {total}", 20, MUTED, rect.right - px(25), y + px(94), "midright")
        label("이 PC에서 같은 닉네임을 입력하면 기록을 이어갈 수 있습니다.",
              20, MUTED, margin, h - px(27))

    def receive(self, own):
        if not own or not isinstance(own.get("achievement_unlocks"), list):
            return
        for code in own["achievement_unlocks"]:
            if isinstance(code, str) and code in BY_ID:
                self.notices.append(code)

    def draw_notice(self, screen, now):
        if self.toast is not None and now >= self.until:
            self.toast = None
        if self.toast is None:
            if not self.notices:
                return
            item = BY_ID[self.notices.popleft()]
            text = get_game_font(20).render(f"도전과제 달성   {item.name}", True, LIGHT)
            self.toast = pygame.Surface((text.get_width() + 40, 44), pygame.SRCALPHA)
            pygame.draw.rect(self.toast, (13, 36, 44, 225), self.toast.get_rect(), border_radius=7)
            pygame.draw.rect(self.toast, MINT, (0, 6, 4, 32), border_radius=2)
            self.toast.blit(text, text.get_rect(center=self.toast.get_rect().center))
            self.until = now + 1900
        self.toast.set_alpha(min(255, self.until - now))
        screen.blit(self.toast, (30, screen.get_height() - 174))
