import json
import queue
import socket
from urllib.error import URLError
import threading
from http.client import HTTPException
from urllib.request import urlopen

import pygame

from NetworkConfig import APP_DIR, read_online_profile
from FontAssets import get_game_font
from Achievements import valid_rows


WINDOW_SIZE = (960, 680)
BACKGROUND = (18, 24, 34)
PANEL = (30, 40, 54)
ACCENT = (100, 210, 170)
TEXT = (235, 240, 245)
MUTED = (155, 170, 185)


TEAMS = (("청팀", (100, 190, 255)), ("홍팀", (255, 120, 130)))
DEFAULT_LAN_HOST = "10.16.20.102"
DEFAULT_PORT = 5556
MIN_SIZE = (640, 420)
ROW_HEIGHT = 44
TABLE_TOP = 230
FOOTER_HEIGHT = 48
HEADER_HEIGHT = 64


def default_address(directory=APP_DIR):
    profile = read_online_profile(directory / "network.online.json")
    if profile:
        return profile["host"]
    local = directory / "network.local.json"
    if local.is_file():
        port = int(json.loads(local.read_text(encoding="utf-8-sig")).get(
            "leaderboard_port", DEFAULT_PORT
        ))
        return f"127.0.0.1:{port}"
    return DEFAULT_LAN_HOST


def parse_address(address):
    host, separator, port = address.strip().partition(":")
    if (not host or any(c in host for c in "/?#@\\")
            or any(c.isspace() or not c.isprintable() for c in host)
            or (separator and not port.isdecimal())):
        raise ValueError("서버 주소를 확인하세요.")
    port = int(port) if separator else DEFAULT_PORT
    if not 1 <= port <= 65535:
        raise ValueError("포트를 확인하세요.")
    return host, port


def parse_leaderboard_snapshot(raw):
    snapshot = json.loads(raw.decode("utf-8"))
    invalid = "서버 순위 데이터 형식이 올바르지 않습니다."
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("modes"), list):
        raise ValueError(invalid)

    rows = []
    seen = set()
    for mode in snapshot["modes"]:
        if not isinstance(mode, dict):
            raise ValueError(invalid)
        mode_id = mode.get("id")
        players = mode.get("players")
        label = mode.get("label", mode_id)
        if (not isinstance(mode_id, str) or not mode_id or mode_id in seen
                or not isinstance(players, list) or not isinstance(label, str)
                or not label.isprintable()):
            raise ValueError(invalid)
        seen.add(mode_id)
        standings = []
        for rank, player in enumerate(players, 1):
            if (not isinstance(player, dict) or not isinstance(player.get("name"), str)
                    or type(player.get("kills")) is not int or player["kills"] < 0
                    or type(player.get("rank")) is not int or player["rank"] != rank):
                raise ValueError(invalid)
            name = "".join(c for c in player["name"][:64] if c.isprintable())
            row = (str(rank), name or "플레이어", str(player["kills"]))
            team = player.get("team_id")
            if mode_id == "flagdown" and type(team) is int and team in (0, 1):
                row += (team,)
            standings.append(row)
        rows.append((mode_id, label[:16], standings))
    # A legacy or unavailable achievement service must not hide live kills.
    records = snapshot.get("achievements")
    if "achievements" not in seen and valid_rows(records):
        rows.append(("achievements", "도전과제", [
            (row["name"], row.get("first") or "미달성", str(row["count"]))
            for row in records
        ]))
    return rows


def fetch_leaderboard(address):
    host, port = parse_address(address)
    url = f"http://{host}:{port}/api/leaderboard"
    with urlopen(url, timeout=3) as response:
        raw = response.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("서버 응답이 너무 큽니다.")
    return parse_leaderboard_snapshot(raw)


def fetch_with_local_retry(address, automatic):
    try:
        return address, fetch_leaderboard(address)
    except URLError as error:
        if not automatic or not isinstance(error.reason, ConnectionRefusedError):
            raise
        host, port = parse_address(address)
        if host.startswith("127.") or host not in socket.gethostbyname_ex(socket.gethostname())[2]:
            raise
        local = f"127.0.0.1:{port}"
        return local, fetch_leaderboard(local)


class LeaderboardApp:
    def __init__(self):
        pygame.display.init()
        pygame.font.init()
        pygame.display.set_caption("Sans - 실시간 킬 순위 · 도전과제")
        self.screen = pygame.display.set_mode(WINDOW_SIZE, pygame.RESIZABLE)
        self.clock = pygame.time.Clock()
        self.title_font = get_game_font(36)
        self.body_font = get_game_font(24)
        self.small_font = get_game_font(18)
        try:
            self.host = default_address()
        except (OSError, ValueError, TypeError, AttributeError, OverflowError):
            self.host = ""
        self.automatic_address = True
        self.host_active = False
        pygame.key.stop_text_input()
        self.modes = []
        self.selected_mode_id = None
        self.achievements_selected = False
        self.rows = []
        self.mode_button_rects = []
        self.status = "게임 서버를 실행한 뒤 연결하세요."
        self.refreshing = False
        self.next_refresh_at = 0
        self.results = queue.Queue()
        self.scroll_offset = 0
        self.running = True
        self.address_rect = self.refresh_rect = pygame.Rect(0, 0, 0, 0)
        self.online = False
        self.last_address = None

    def _disconnect(self, message):
        self.online = False
        self.modes = []
        self.rows = []
        self.mode_button_rects = []
        self.scroll_offset = 0
        self.status = message

    def refresh(self):
        if self.refreshing:
            return
        host = self.host.strip()
        try:
            parse_address(host)
        except ValueError:
            self._disconnect("서버 주소를 확인하세요. 예: 192.168.0.10:5556")
            self.next_refresh_at = pygame.time.get_ticks() + 2000
            return
        if self.last_address != host:
            self._disconnect("서버 연결 중...")
            self.last_address = host
            self.selected_mode_id = None
            self.achievements_selected = False
        elif not self.online:
            self.status = "서버 연결 중..."
        self.refreshing = True

        automatic = self.automatic_address

        def request():
            try:
                connected, rows = fetch_with_local_retry(host, automatic)
            except (HTTPException, OSError, ValueError, RecursionError) as error:
                self.results.put((host, host, None, error))
            else:
                self.results.put((host, connected, rows, None))

        threading.Thread(target=request, daemon=True).start()

    def _handle_result(self):
        try:
            host, connected, rows, error = self.results.get_nowait()
        except queue.Empty:
            return
        self.refreshing = False
        self.next_refresh_at = pygame.time.get_ticks() + 2000
        if host != self.host.strip() or (connected != host and not self.automatic_address):
            self._disconnect("서버 주소가 변경되었습니다.")
            self.next_refresh_at = 0
            return
        if error is not None:
            self._disconnect(
                "연결할 수 없습니다. 게임 서버, 주소와 방화벽을 확인하세요."
                if isinstance(error, OSError)
                else "순위 응답을 읽지 못했습니다. 서버 주소와 포트를 확인하세요."
            )
            return
        self.host = self.last_address = connected
        self.online = True
        self.modes = rows
        mode_ids = {mode_id for mode_id, _label, _standings in self.modes}
        # An idle festival display should follow the next match automatically
        # unless the operator explicitly chose the achievements tab.
        if (self.selected_mode_id not in mode_ids
                or (self.selected_mode_id == "achievements" and not self.achievements_selected
                    and len(mode_ids) > 1)):
            self.selected_mode_id = self.modes[0][0] if self.modes else None
            self.achievements_selected = False
            self.scroll_offset = 0
        self.rows = self._selected_rows()
        self._scroll(0)
        self._update_status()

    def _update_status(self):
        if not self.modes:
            self.status = "진행 중인 모드가 없습니다."
        elif self.selected_mode_id == "achievements":
            self.status = f"실시간 업데이트 · 도전과제 {len(self.rows)}개"
            if len(self.modes) == 1:
                self.status += " · 진행 중인 경기 없음"
        elif self.rows:
            self.status = f"실시간 업데이트 · {len(self.rows)}명"
        else:
            self.status = "선택한 모드에 플레이어가 없습니다."

    def _selected_rows(self):
        for mode_id, _label, standings in self.modes:
            if mode_id == self.selected_mode_id:
                return standings
        return []

    def _select_mode(self, mode_id):
        if not self.online:
            return
        self.achievements_selected = mode_id == "achievements"
        if mode_id == self.selected_mode_id:
            return
        self.selected_mode_id = mode_id
        self.rows = self._selected_rows()
        self.scroll_offset = 0
        self._update_status()

    def _visible_row_count(self):
        space = self.screen.get_height() - TABLE_TOP - FOOTER_HEIGHT - HEADER_HEIGHT - 10
        return max(1, space // ROW_HEIGHT)

    def _columns(self):
        if self.selected_mode_id == "flagdown" and all(len(row) == 4 for row in self.rows):
            return [[row for row in self.rows if row[3] == team] for team in (0, 1)]
        return [self.rows]

    def _scroll(self, delta):
        limit = max(0, max(map(len, self._columns())) - self._visible_row_count())
        self.scroll_offset = min(limit, max(0, self.scroll_offset + delta))

    def _draw_text(self, text, font, color, position, anchor="topleft", max_width=None):
        rendered = font.render(str(text), True, color)
        if max_width and rendered.get_width() > max_width:
            rendered = pygame.transform.smoothscale(rendered, (max_width, rendered.get_height()))
        rect = rendered.get_rect(**{anchor: position})
        self.screen.blit(rendered, rect)
        return rect

    def _draw(self):
        width, height = self.screen.get_size()
        self.screen.fill(BACKGROUND)
        achievements = self.selected_mode_id == "achievements"
        self._draw_text("도전과제" if achievements else "실시간 킬 순위", self.title_font, TEXT, (32, 24))
        self._draw_text(
            "서버 전체의 최초 달성자와 달성 인원입니다." if achievements else "게임 서버의 경기별 순위를 표시합니다.",
            self.small_font,
            MUTED,
            (34, 72),
        )

        address_rect = pygame.Rect(32, 112, min(520, width - 210), 48)
        pygame.draw.rect(self.screen, PANEL, address_rect, border_radius=6)
        pygame.draw.rect(
            self.screen,
            ACCENT if self.host_active else (75, 90, 108),
            address_rect,
            2,
            border_radius=6,
        )
        self.screen.set_clip(address_rect.inflate(-16, 0))
        self._draw_text(
            self.host[-26:] or "서버 주소",
            self.body_font,
            TEXT if self.host else MUTED,
            (address_rect.x + 12, address_rect.centery),
            "midleft",
        )
        self.screen.set_clip(None)
        self.address_rect = address_rect

        self.refresh_rect = pygame.Rect(width - 152, 112, 120, 48)
        pygame.draw.rect(self.screen, ACCENT, self.refresh_rect, border_radius=6)
        self._draw_text(
            "새로고침",
            self.body_font,
            (18, 32, 35),
            self.refresh_rect.center,
            "center",
        )

        self.mode_button_rects = []
        tab_x = 32
        tab_y = 178
        tab_height = 40
        for mode_id, label, _standings in self.modes:
            tab_width = self.small_font.size(label)[0] + 30
            tab_width = min(tab_width, (width - 80) // max(1, len(self.modes)))
            tab_rect = pygame.Rect(tab_x, tab_y, tab_width, tab_height)
            is_selected = mode_id == self.selected_mode_id
            pygame.draw.rect(
                self.screen,
                ACCENT if is_selected else PANEL,
                tab_rect,
                border_radius=6,
            )
            if not is_selected:
                pygame.draw.rect(
                    self.screen,
                    (75, 90, 108),
                    tab_rect,
                    1,
                    border_radius=6,
                )
            self._draw_text(
                label,
                self.small_font,
                (18, 32, 35) if is_selected else TEXT,
                tab_rect.center,
                "center",
            )
            self.mode_button_rects.append((tab_rect, mode_id))
            tab_x = tab_rect.right + 8

        self._scroll(0)
        columns = self._columns()
        split = len(columns) == 2
        panel_width = (width - 80) // 2 if split else width - 64
        for index, rows in enumerate(columns):
            rect = pygame.Rect(32 + index * (panel_width + 16), TABLE_TOP,
                               panel_width, height - TABLE_TOP - FOOTER_HEIGHT)
            self._draw_standings(rect, rows, index if split else None)

        status = self.status
        if self.rows and self.selected_mode_id == "flagdown" and not split:
            status = "팀 정보 미수신 · 서버 버전을 확인하세요."
        self._draw_text(status, self.small_font, MUTED, (34, height - 24), "midleft")
        length = max(map(len, columns))
        visible = self._visible_row_count()
        if length > visible:
            end = min(length, self.scroll_offset + visible)
            self._draw_text(f"{self.scroll_offset + 1}-{end} / {length}  ↑ ↓",
                            self.small_font, ACCENT, (width - 32, height - 24), "midright")
        pygame.display.flip()

    def _draw_standings(self, rect, rows, team):
        achievements = self.selected_mode_id == "achievements"
        title, color = TEAMS[team] if team is not None else ("순위", ACCENT)
        pygame.draw.rect(self.screen, PANEL, rect, border_radius=8)
        pygame.draw.rect(self.screen, (60, 75, 92), rect, 1, border_radius=8)
        name_x = rect.left + (rect.width // 3 if achievements else 80)
        for text, x, anchor in (("도전과제" if achievements else title, rect.left + 18, "midleft"),
                                ("최초 달성자" if achievements else "닉네임", name_x, "midleft"),
                                ("전체 달성자 수" if achievements else "킬 수", rect.right - 18, "midright")):
            self._draw_text(text, self.small_font, color, (x, rect.top + 26), anchor)
        pygame.draw.line(self.screen, color, (rect.left + 14, rect.top + 50),
                         (rect.right - 14, rect.top + 50), 2)
        start = self.scroll_offset
        for index, row in enumerate(rows[start:start + self._visible_row_count()]):
            rank, name, kills = row[:3]
            if team is not None:
                rank = str(start + index + 1)
            elif self.selected_mode_id == "flagdown":
                label = TEAMS[row[3]][0] if len(row) == 4 else "팀 미상"
                name = f"[{label}] {name}"
            y = rect.top + HEADER_HEIGHT + index * ROW_HEIGHT
            if index % 2 == 0:
                pygame.draw.rect(self.screen, (35, 47, 62),
                                 (rect.left + 8, y - 4, rect.width - 16, ROW_HEIGHT),
                                 border_radius=4)
            if achievements:
                self._draw_text(rank, self.small_font, TEXT, (rect.left + 18, y + 16),
                                "midleft", name_x - rect.left - 32)
                self._draw_text(name, self.small_font if rect.width < 750 else self.body_font,
                                MUTED if kills == "0" else color, (name_x, y + 16),
                                "midleft", rect.right - name_x - 135)
                self._draw_text(f"{kills}명", self.small_font, TEXT, (rect.right - 18, y + 16), "midright")
                continue
            self._draw_text(rank, self.small_font, color, (rect.left + 22, y + 16), "midleft")
            self.screen.set_clip((name_x, y, rect.width - 150, ROW_HEIGHT))
            self._draw_text(name, self.body_font, TEXT, (name_x, y + 16), "midleft")
            self.screen.set_clip(None)
            self._draw_text(kills, self.body_font, color, (rect.right - 18, y + 16), "midright")

    def _handle_event(self, event):
        if event.type == pygame.QUIT:
            self.running = False
        elif event.type == pygame.VIDEORESIZE:
            size = tuple(map(max, event.size, MIN_SIZE))
            self.screen = pygame.display.set_mode(size, pygame.RESIZABLE)
            self._scroll(0)
        elif event.type == pygame.MOUSEWHEEL:
            self._scroll(-event.y)
        elif event.type == pygame.MOUSEBUTTONDOWN:
            if event.button == 1:
                self.host_active = self.address_rect.collidepoint(event.pos)
                if self.host_active:
                    pygame.key.start_text_input()
                else:
                    pygame.key.stop_text_input()
                for rect, mode_id in self.mode_button_rects:
                    if rect.collidepoint(event.pos):
                        self._select_mode(mode_id)
                        break
                if self.refresh_rect.collidepoint(event.pos):
                    self.refresh()
        elif event.type == pygame.TEXTINPUT and self.host_active:
            self.automatic_address = False
            self.host = (self.host + "".join(c for c in event.text if c.isprintable()))[:253]
            self._disconnect("주소 입력 후 Enter를 누르세요.")
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.host_active = False
                pygame.key.stop_text_input()
            elif self.host_active and event.key == pygame.K_BACKSPACE:
                self.automatic_address = False
                self.host = self.host[:-1]
                self._disconnect("주소 입력 후 Enter를 누르세요.")
            elif event.key in (pygame.K_UP, pygame.K_DOWN):
                self._scroll(1 if event.key == pygame.K_DOWN else -1)
            elif event.key == pygame.K_RETURN:
                self.host_active = False
                pygame.key.stop_text_input()
                self.refresh()

    def run(self):
        self._draw()
        self.refresh()
        while self.running:
            for event in pygame.event.get():
                self._handle_event(event)
            if not self.running:
                break
            self._handle_result()
            if (
                not self.host_active and not self.refreshing
                and pygame.time.get_ticks() >= self.next_refresh_at
            ):
                self.refresh()
            self._draw()
            self.clock.tick(30)
        pygame.key.stop_text_input()
        pygame.quit()


if __name__ == "__main__":
    LeaderboardApp().run()
