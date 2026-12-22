"""Client-side input and display. Only server snapshots enable the controls."""

import pygame

from FontAssets import get_game_font
from NetworkProtocol import ADMIN_VERSION, dumps, loads


# 패널 안의 논리 좌표를 입력과 그리기에 함께 사용합니다.
PANEL_SIZE = (1040, 704)
PREVIEW_DEFAULTS = {"damage": 100, "speed": 100, "skills": True, "hud": True}
BUTTONS = {
    "close": pygame.Rect(879, 24, 129, 44),
    "all": pygame.Rect(32, 151, 184, 42),
    "none": pygame.Rect(226, 151, 184, 42),
    "skip_phase": pygame.Rect(32, 630, 234, 50),
    "reset": pygame.Rect(570, 630, 234, 50),
    "apply": pygame.Rect(818, 630, 190, 50),
}
ROWS = [pygame.Rect(32, 207 + i * 36, 378, 33) for i in range(11)]
SLIDERS = {
    "damage": pygame.Rect(478, 206, 512, 32),
    "speed": pygame.Rect(478, 347, 512, 32),
}
INPUTS = {key: pygame.Rect(888, bar.top - 52, 120, 43) for key, bar in SLIDERS.items()}
TOGGLES = {"skills": pygame.Rect(873, 469, 135, 44), "hud": pygame.Rect(873, 535, 135, 44)}
MANAGE_ROWS = [pygame.Rect(32, 210 + i * 43, 976, 40) for i in range(8)]
MANAGE_BUTTONS = {
    "close": BUTTONS["close"],
    "set_global": pygame.Rect(745, 103, 263, 50),
    "set_enabled": pygame.Rect(32, 576, 212, 50),
    "withdraw": pygame.Rect(256, 576, 205, 50),
    "grant": pygame.Rect(473, 576, 205, 50),
    "clear_all": pygame.Rect(725, 576, 283, 50),
}


class AdminPanel:
    def __init__(self):
        self.sequence = 0
        self.canvas = None
        self.bounds = pygame.Rect((0, 0), PANEL_SIZE)
        self.focus = None
        self.reset()

    def reset(self):
        self.close_input()
        self.pending = None
        self.admin = False
        self.super_admin = self.manage_open = False
        self.enabled = True
        self.suspended = self.needs_grant = self.owns_panel = False
        self.approval_required = False
        self.revision = 0
        self.members = {}
        self.member_id = None
        self.member_scroll = 0
        self.legacy_server = False
        self.panel_open = False
        self.targets = {}
        self.selected = set()
        self.scroll = 0
        self._discard_edits()
        self.speed = 1.0
        self.hud = self.skills = True
        self.notice = ""
        self.notice_until = 0

    def close_input(self):
        if getattr(self, "open", False) and pygame.display.get_init():
            pygame.key.stop_text_input()
        self.open = False
        self.code = ""

    def sync(self, snapshot, now):
        state = (snapshot or {}).get("control", {})
        self.admin = state.get("admin") is True
        self.super_admin = self.admin and state.get("role") == "SUPER_ADMIN"
        self.enabled = state.get("enabled", True)
        self.suspended = state.get("suspended", False)
        self.needs_grant = state.get("needs_grant", False)
        self.owns_panel = state.get("owns_panel", False)
        self.approval_required = state.get("approval_required", False)
        self.revision = state.get("revision", 0)
        self.members = {m["id"]: m for m in state.get("admins", [])} if self.super_admin else {}
        if not self.super_admin:
            self.manage_open = False
        if self.member_id not in self.members:
            self.member_id = None
        self.member_scroll = min(self.member_scroll, max(0, len(self.members) - len(MANAGE_ROWS)))
        self.legacy_server = self.admin and "blocked_ms" in state and "panel_open" not in state
        self.hud = state.get("hud", True)
        self.skills = state.get("skills", True)
        self.speed = state.get("speed", 1.0)
        self.panel_open = self.admin and state.get("panel_open") is True
        if self.panel_open:
            had_targets = bool(self.targets)
            self.targets = {target["id"]: target for target in state.get("targets", [])}
            self.selected.intersection_update(self.targets)
            self.scroll = min(self.scroll, max(0, len(self.targets) - len(ROWS)))
            if not self.selected and (had_targets or self.targets):
                self._discard_edits()
        elif self.targets or self.selected or self.changes or self.focus or self.drag:
            self.targets.clear()
            self.selected.clear()
            self.scroll = 0
            self._discard_edits()

    def blocked(self, now):
        return not self.hud

    def _discard_edits(self):
        self._blur()
        self.changes = {}
        self.drag = None

    def _blur(self):
        if self.focus and pygame.display.get_init():
            pygame.key.stop_text_input()
        self.focus = None
        self.entry = ""

    def value(self, field):
        """미적용 변경값을 우선합니다. 서버 값이 서로 다르면 혼합(None)입니다."""
        if field in self.changes:
            return self.changes[field]
        if self.panel_open and not self.targets:
            return PREVIEW_DEFAULTS[field]
        values = {self.targets[pid][field] for pid in self.selected}
        return values.pop() if len(values) == 1 else None

    def _position(self, pos):
        return ((pos[0] - self.bounds.left) * PANEL_SIZE[0] // self.bounds.width,
                (pos[1] - self.bounds.top) * PANEL_SIZE[1] // self.bounds.height)

    def _slide(self, x):
        bar = SLIDERS[self.drag]
        self.changes[self.drag] = max(0, min(200, round(200 * (x - bar.left) / bar.width)))

    def _click(self, pos):
        self._blur()
        self.drag = None
        if BUTTONS["close"].collidepoint(pos):
            self.pending = {"action": "close"}
            return
        if BUTTONS["skip_phase"].collidepoint(pos):
            self.pending = {"action": "skip_phase"}
            return
        if BUTTONS["all"].collidepoint(pos) or BUTTONS["none"].collidepoint(pos):
            self.selected = set(self.targets) if BUTTONS["all"].collidepoint(pos) else set()
            self._discard_edits()
            return
        for pid, row in zip(list(self.targets)[self.scroll:], ROWS):
            if row.collidepoint(pos):
                self.selected.symmetric_difference_update({pid})
                self._discard_edits()
                return
        if self.targets and not self.selected:
            return
        for key, bar in SLIDERS.items():
            if bar.inflate(20, 0).collidepoint(pos):
                self.drag = key
                self._slide(pos[0])
                return
            if INPUTS[key].collidepoint(pos):
                self.focus = key
                value = self.value(key)
                self.entry = str(value) if value is not None else ""
                self.replace_entry = True
                if pygame.display.get_init():
                    pygame.key.start_text_input()
                return
        for key, rect in TOGGLES.items():
            if rect.collidepoint(pos):
                self.changes[key] = not self.value(key)
                return
        if not self.selected:
            return
        if BUTTONS["reset"].collidepoint(pos):
            self.pending = {"action": "reset", "targets": sorted(self.selected)}
        elif BUTTONS["apply"].collidepoint(pos) and self.changes:
            self.pending = {"action": "apply", "targets": sorted(self.selected),
                            "changes": self.changes.copy()}

    def _edit_number(self, text):
        if text and not (text.isascii() and text.isdecimal()):
            return
        digits = "" if self.replace_entry else self.entry
        digits = digits + text if text else digits[:-1]
        if len(digits) > 3 or (digits and int(digits) > 200):
            return
        self.replace_entry = False
        self.entry = digits
        if digits:
            self.changes[self.focus] = int(digits)
        else:
            self.changes.pop(self.focus, None)

    def _handle_editor(self, event):
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_ESCAPE, pygame.K_F1):
                self._blur()
                self.pending = {"action": "close"}
                return event.key == pygame.K_ESCAPE
            if self.focus:
                if event.key == pygame.K_a and event.mod & pygame.KMOD_CTRL:
                    self.replace_entry = True
                elif event.key in (pygame.K_BACKSPACE, pygame.K_DELETE):
                    self._edit_number("")
                elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self._blur()
        elif event.type == pygame.TEXTINPUT and self.focus:
            self._edit_number(event.text)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self._click(self._position(event.pos))
        elif event.type == pygame.MOUSEMOTION and self.drag:
            self._slide(self._position(event.pos)[0])
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self.drag = None
        elif event.type == pygame.MOUSEWHEEL:
            self.scroll = max(0, min(len(self.targets) - len(ROWS), self.scroll - event.y))
        return event.type != pygame.QUIT

    def notify(self, message):
        self.notice = message
        self.notice_until = pygame.time.get_ticks() + 2600

    def _management_actions(self):
        actions = {
            "set_global": {"enabled": not self.enabled},
            "clear_all": {},
            "close": {},
        }
        member = self.members.get(self.member_id)
        if member:
            target = {"target": self.member_id}
            if member["role"] == "ADMIN":
                actions["set_enabled"] = dict(target, enabled=member["suspended"])
            if member["owns_panel"]:
                actions["withdraw"] = target
            elif self.enabled and not member["suspended"]:
                actions["grant"] = target
        return actions

    def _manage(self, event):
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_ESCAPE, pygame.K_F1) or (
                    event.key == pygame.K_F8 and event.mod & pygame.KMOD_CTRL):
                self.manage_open = False
                return event.key != pygame.K_F1
        elif event.type == pygame.MOUSEWHEEL:
            self.member_scroll = max(0, min(len(self.members) - len(MANAGE_ROWS), self.member_scroll - event.y))
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and not self.pending:
            pos = self._position(event.pos)
            for pid, row in zip(list(self.members)[self.member_scroll:], MANAGE_ROWS):
                if row.collidepoint(pos):
                    self.member_id = pid
                    return True
            for action, fields in self._management_actions().items():
                if MANAGE_BUTTONS[action].collidepoint(pos):
                    if action == "close":
                        self.manage_open = False
                    else:
                        self.pending = {"action": action, **fields}
                    break
        return event.type != pygame.QUIT

    def handle(self, event, available):
        if event.type == pygame.WINDOWFOCUSLOST:
            self.close_input()
            self._blur()
            self.drag = None
        if self.manage_open:
            return self._manage(event)
        if (event.type == pygame.KEYDOWN and not self.open and not self.pending
                and event.mod & pygame.KMOD_CTRL):
            if self.super_admin and event.key == pygame.K_F8:
                if self.panel_open:
                    self.pending = {"action": "close"}
                    self._blur()
                self.manage_open = True
                return True
            if self.admin and event.key == pygame.K_F9 and event.mod & pygame.KMOD_SHIFT:
                self.pending = {"action": "release"}
                return True
        if self.panel_open:
            if event.type == pygame.QUIT:
                return False
            if self.pending is not None:
                return True
            if event.type == pygame.KEYDOWN and event.mod & pygame.KMOD_CTRL:
                if event.key in (pygame.K_F10, pygame.K_F11):
                    self.pending = {"action": "cancel" if event.key == pygame.K_F10 else "revoke"}
                    return True
            return self._handle_editor(event)
        if self.open and event.type == pygame.TEXTINPUT:
            if event.text.isprintable():
                self.code = (self.code + event.text)[:128]
            return True
        if event.type != pygame.KEYDOWN:
            return self.open and event.type != pygame.QUIT
        if self.open:
            if event.key in (pygame.K_ESCAPE, pygame.K_F1):
                self.close_input()
                return event.key == pygame.K_ESCAPE
            if event.key == pygame.K_BACKSPACE:
                self.code = self.code[:-1]
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                if self.code:
                    self.pending = {"action": "login", "code": self.code}
                    self.close_input()
            return True
        if self.pending is not None:
            return True
        if self.admin and event.mod & pygame.KMOD_CTRL:
            action = {pygame.K_F9: "cast", pygame.K_F10: "cancel",
                      pygame.K_F11: "revoke"}.get(event.key)
            if action == "cast" and self.legacy_server:
                # 구버전에서는 같은 요청이 전체 감속 스킬을 즉시 발동합니다.
                self.notify("구버전 서버입니다. 최신 Server.py를 다시 실행한 뒤 접속하세요.")
                return True
            if action:
                self.pending = {"action": action}
                return True
        if event.key == pygame.K_F12 and event.mod & pygame.KMOD_CTRL and event.mod & pygame.KMOD_SHIFT:
            if available is None:
                self.notify("관리자 기능을 사용하려면 서버와 클라이언트를 함께 업데이트하세요.")
            elif not available:
                self.notify("관리자 인증에는 활성화된 TLS 서버가 필요합니다.")
            else:
                self.open = True
                self.code = ""
                if pygame.display.get_init():
                    pygame.key.start_text_input()
            return True
        return False

    def exchange(self, client):
        request, self.pending = self.pending, None
        if not request or not getattr(client, "secure", False):
            return
        self.sequence += 1
        client.sendall(dumps({"type": "admin", "seq": self.sequence, "version": ADMIN_VERSION,
                              "revision": self.revision, **request}))
        result = loads(client.recv(4096)).get("result")
        if result in ("applied", "reset", "cancelled", "closed", "revoked", "phase_skipped"):
            self._discard_edits()
        count = len(request.get("targets", []))
        messages = {
            "authenticated": "관리자 인증 성공",
            "super_authenticated": "최상위 관리자 인증 성공 · Ctrl+F8 권한 관리",
            "occupied": "다른 관리자가 관리자 기능 사용 권한을 보유하고 있습니다.",
            "disabled": "관리자 기능이 정지되어 있습니다.",
            "approval_required": "최상위 관리자의 사용권 부여가 필요합니다.",
            "released": "패널 사용권을 반납하고 적용한 효과를 해제했습니다.",
            "withdrawn": "패널 사용권을 회수했습니다.",
            "granted": "패널 사용권을 부여했습니다.",
            "cleared": "모든 관리자 효과를 초기화했습니다.",
            "updated": "관리자 설정을 변경했습니다.",
            "stale": "관리자 권한이 변경되었습니다. 상태를 확인하고 다시 시도하세요.",
            "conflict": "두 관리자 코드가 같습니다. 서버 설정을 확인하세요.",
            "update_required": "서버와 클라이언트를 함께 업데이트하세요.",
            "failed": "관리자 인증 코드를 확인하세요.",
            "denied": "이 작업을 수행할 권한이 없습니다.",
            "duplicate": "이미 처리한 요청입니다. 다시 시도하세요.",
            "no_targets": "혼자 패널을 열려면 최신 Server.py를 다시 실행한 뒤 접속하세요.",
            "limited": "인증 시도 제한 · 60초 후 다시 시도하세요.",
            "busy": "인증 서버가 사용 중입니다.",
            "cast": "",
            "closed": "",
            "applied": f"{count}명에게 설정을 적용했습니다.",
            "reset": f"{count}명의 설정을 초기화했습니다.",
            "invalid": "대상과 설정값을 다시 확인하세요.",
            "cancelled": "내가 적용한 효과 해제",
            "revoked": "관리자 권한 해제",
            "inactive": "진행 중인 경기에서 생존 시 사용할 수 있습니다.",
            "phase_skipped": "게임 페이즈를 다음 단계로 이동했습니다.",
            "no_phase": "현재 게임 모드에는 건너뛸 페이즈가 없습니다.",
        }
        self.notify(messages.get(result, "관리자 요청이 거부되었습니다."))

    def draw(self, surface, font, now):
        if self.panel_open or self.manage_open:
            self._draw_editor(surface, font, now)
            return
        if self.blocked(now) and not self.open:
            return
        lines = []
        if self.open:
            lines = ["관리자 인증 코드", "*" * len(self.code) if self.code else " ",
                     "Enter  인증     Esc  취소"]
        elif self.admin:
            title = "최상위 관리자   Ctrl+F8 권한 관리" if self.super_admin else "관리자"
            status = ("전체 OFF" if not self.enabled else "개별 정지" if self.suspended else
                      "승인 대기" if self.needs_grant else "사용권 보유" if self.owns_panel else "사용권 미보유")
            lines = [f"{title}   ·   {status}", "Ctrl+F9 제어 패널     Ctrl+Shift+F9 사용권 반납",
                     "Ctrl+F10 효과 해제     Ctrl+F11 권한 해제"]
        if self.notice and now < self.notice_until:
            lines.append(self.notice)
        if not lines:
            return
        images = [font.render(line, True, (197, 237, 255)) for line in lines]
        height = font.get_linesize() + 6
        panel = pygame.Rect(0, 0, min(surface.get_width() - 24, max(i.get_width() for i in images) + 36),
                            height * len(images) + 20)
        if self.open:
            panel.center = surface.get_rect().center
        else:
            panel.midtop = (surface.get_width() // 2, 132)
        pygame.draw.rect(surface, (13, 24, 38), panel, border_radius=8)
        pygame.draw.rect(surface, (97, 189, 226), panel, 2, border_radius=8)
        for i, image in enumerate(images):
            width = min(image.get_width(), panel.width - 24)
            surface.blit(image, (panel.centerx - width // 2, panel.top + 10 + i * height),
                         (image.get_width() - width, 0, width, image.get_height()))

    def _draw_management(self, label, button, mouse, now):
        gold, cyan, muted = (255, 222, 141), (116, 217, 255), (159, 183, 209)
        green, red = (134, 231, 191), (255, 155, 155)
        small = get_game_font(17)
        label("관리자 권한 관리", 32, 45, gold, get_game_font(31))
        label(f"전체 서버  ·  관리자 {len(self.members)}명", 310, 46, muted, small)
        for y in (87, 558):
            pygame.draw.line(self.canvas, (54, 81, 108), (32, y), (1008, y))
        owner = next((m for m in self.members.values() if m["owns_panel"]), None)
        name = f'{owner["name"]}   #{owner["id"][:6]}' if owner else "없음"
        label("전투 패널 사용권", 32, 128, muted)
        label(name, 225, 128, cyan, width=495)
        for x, title in ((48, "닉네임"), (350, "등급"), (560, "개별 기능"), (715, "사용 상태"), (890, "사용권")):
            label(title, x, 187, muted, small)
        for member, row in zip(list(self.members.values())[self.member_scroll:], MANAGE_ROWS):
            selected = self.member_id == member["id"]
            fill = (27, 79, 107) if selected else (32, 54, 75) if row.collidepoint(mouse) else (19, 35, 52)
            pygame.draw.rect(self.canvas, fill, row, border_radius=6)
            y = row.centery
            name = ("(나) " if member["me"] else "") + member["name"]
            label(name, 48, y, cyan if selected else (235, 243, 252), width=201)
            label("#" + member["id"][:6], 260, y, muted, small, width=80)
            label(member["role"], 350, y, gold if member["role"] == "SUPER_ADMIN" else cyan, small)
            label("OFF" if member["suspended"] else "ON", 560, y, red if member["suspended"] else green)
            status = ("전체 정지" if not self.enabled else "개별 정지" if member["suspended"] else
                      "승인 대기" if member["needs_grant"] else "사용 중" if member["owns_panel"] else
                      "대기" if owner else "획득 가능")
            label(status, 715, y, muted)
            label("보유" if member["owns_panel"] else "—", 890, y, gold if member["owns_panel"] else muted)
        member = self.members.get(self.member_id)
        actions = self._management_actions()
        titles = {
            "close": "닫기  Esc",
            "set_global": "전체 기능  ON → OFF" if self.enabled else "전체 기능  OFF → ON",
            "set_enabled": "개별 기능 켜기" if member and member["suspended"] else "개별 기능 끄기",
            "withdraw": "사용권 회수", "grant": "사용권 부여", "clear_all": "모든 관리자 효과 초기화",
        }
        for action, title in titles.items():
            button(action, title, action in actions)
        hint = "관리자를 선택하세요. 사용권을 넘기면 이전 보유자의 효과가 해제됩니다."
        if self.approval_required:
            hint = "정지·회수 이후 새로 인증한 일반 관리자는 직접 사용권을 부여해야 합니다."
        if self.notice and now < self.notice_until:
            label(self.notice, 32, 661, gold, width=800)
        else:
            label(hint, 32, 661, muted, small, width=800)
        if len(self.members) > len(MANAGE_ROWS):
            label(f"휠로 이동  {self.member_scroll + 1}–{self.member_scroll + len(MANAGE_ROWS)}",
                  1008, 661, muted, small, "midright")

    def _draw_editor(self, surface, font, now):
        if self.canvas is None:
            self.canvas = pygame.Surface(PANEL_SIZE, pygame.SRCALPHA)
        canvas = self.canvas
        canvas.fill((0, 0, 0, 0))
        self.bounds = canvas.get_rect()
        if not surface.get_rect().contains(self.bounds):
            self.bounds = self.bounds.fit(surface.get_rect())
        self.bounds.center = surface.get_rect().center
        mouse = self._position(pygame.mouse.get_pos()) if pygame.display.get_init() else (-1, -1)
        regular, small = (235, 243, 252), get_game_font(17)
        accent, muted, edge = (116, 217, 255), (159, 183, 209), (54, 81, 108)
        gold = (255, 222, 141)

        def label(text, x, y, color=regular, face=font, align="midleft", width=None):
            image = face.render(text, True, color)
            if width and image.get_width() > width:
                image = pygame.transform.smoothscale(image, (width, image.get_height()))
            canvas.blit(image, image.get_rect(**{align: (x, y)}))

        def button(key, text, enabled=True):
            rect = (MANAGE_BUTTONS if self.manage_open else BUTTONS)[key]
            active = enabled and self.pending is None
            hover = active and rect.collidepoint(mouse)
            fill = (41, 76, 108) if hover else (26, 49, 72)
            color = regular if active else (107, 132, 156)
            if active and key in ("apply", "grant"):
                fill, color = ((164, 230, 255) if hover else accent), (9, 31, 50)
            pygame.draw.rect(canvas, fill, rect, border_radius=7)
            pygame.draw.rect(canvas, accent if hover else edge, rect, 1, border_radius=7)
            label(text, *rect.center, color, align="center")

        pygame.draw.rect(canvas, (13, 24, 38), canvas.get_rect(), border_radius=14)
        pygame.draw.rect(canvas, (97, 189, 226), canvas.get_rect(), 2, border_radius=14)
        if self.manage_open:
            self._draw_management(label, button, mouse, now)
            surface.blit(pygame.transform.smoothscale(canvas, self.bounds.size)
                         if self.bounds.size != PANEL_SIZE else canvas, self.bounds)
            return
        for y in (90, 606):
            pygame.draw.line(canvas, edge, (32, y), (1008, y))
        pygame.draw.line(canvas, edge, (437, 113), (437, 580))
        label("관리자 제어 패널", 32, 45, gold, get_game_font(31))
        label("적용한 설정은 패널을 닫아도 이번 라운드 동안 유지됩니다.", 300, 47, muted, small)
        button("close", "닫기  Esc")

        label("경기 참가자", 32, 121)
        label(f"{len(self.selected)} / {len(self.targets)}명 선택", 410, 121, accent, align="midright")
        button("all", "전체 선택", bool(self.targets))
        button("none", "전체 해제", bool(self.selected))
        if not self.targets:
            label("선택할 참가자가 없습니다.", 221, 380, muted, align="center")
        for pid, row in zip(list(self.targets)[self.scroll:], ROWS):
            chosen = pid in self.selected
            color = accent if chosen else regular
            if chosen or row.collidepoint(mouse):
                fill = (25, 71, 100) if chosen else (26, 49, 72)
                pygame.draw.rect(canvas, fill, row, border_radius=6)
            check = pygame.Rect(row.x + 10, row.centery - 9, 18, 18)
            pygame.draw.rect(canvas, accent if chosen else edge, check, 2, border_radius=4)
            if chosen:
                x, y = check.topleft
                pygame.draw.lines(canvas, accent, False, [(x + 4, y + 8), (x + 7, y + 12),
                                                         (x + 14, y + 5)], 2)
            name = ("(나) " if self.targets[pid].get("me") else "") + self.targets[pid]["name"]
            label(name, row.x + 40, row.centery, color, width=245)
            label("#" + pid[:6], row.right - 8, row.centery, muted, small, "midright", 80)

        label("대상 설정", 465, 121)
        label("변경한 항목만 적용됩니다.", 1008, 121, muted, small, "midright")
        for key, title in (("damage", "가하는 피해량"), ("speed", "이동 속도")):
            bar, box = SLIDERS[key], INPUTS[key]
            value = self.value(key)
            label(title, 465, box.centery, accent if key in self.changes else regular)
            focused = self.focus == key
            pygame.draw.rect(canvas, (8, 17, 30), box, border_radius=6)
            pygame.draw.rect(canvas, accent if focused or box.collidepoint(mouse) else edge,
                             box, 2 if focused else 1, border_radius=6)
            if focused and self.replace_entry:
                pygame.draw.rect(canvas, (34, 89, 127), box.inflate(-10, -10), border_radius=4)
            if focused:
                caret = "|" if not self.replace_entry and now % 1000 < 550 else ""
                label(self.entry + caret + " %", *box.center, accent, align="center")
            elif value is None:
                label("혼합" if self.selected else "-", *box.center, gold, align="center")
            else:
                label(f"{value} %", *box.center, align="center")
            y = bar.centery
            pygame.draw.line(canvas, edge, (bar.left, y), (bar.right, y), 6)
            if value is not None:
                x = bar.left + round(bar.width * value / 200)
                pygame.draw.line(canvas, accent, (bar.left, y), (x, y), 6)
            pygame.draw.line(canvas, gold, (bar.centerx, y - 8), (bar.centerx, y + 8), 2)
            if value is not None:
                pygame.draw.circle(canvas, accent, (x, y), 11)
                pygame.draw.circle(canvas, (10, 30, 50), (x, y), 5)
            label("0%", bar.left - 10, y + 30, muted, small)
            label("100% 기본", bar.centerx, y + 30, gold, small, "center")
            label("200%", bar.right + 10, y + 30, muted, small, "midright")

        pygame.draw.line(canvas, edge, (465, 442), (1008, 442))
        for key, title in (("skills", "스킬 사용 허용"), ("hud", "인게임 UI 표시")):
            rect = TOGGLES[key]
            value = self.value(key)
            label(title, 465, rect.centery, accent if key in self.changes else regular)
            color = gold if value is None else (114, 227, 184) if value else (255, 150, 154)
            hover = self.selected and rect.collidepoint(mouse)
            pygame.draw.rect(canvas, (36, 64, 86) if hover else (23, 41, 59), rect, border_radius=22)
            pygame.draw.rect(canvas, color if self.selected else edge, rect, 1, border_radius=22)
            if value is None:
                label("혼합" if self.selected else "-", *rect.center, color, align="center")
            else:
                x = rect.right - 23 if value else rect.left + 23
                pygame.draw.circle(canvas, color, (x, rect.centery), 13)
                label("ON" if value else "OFF", rect.centerx, rect.centery, color, align="center")

        if self.notice and now < self.notice_until:
            label(self.notice, 282, 655, gold, width=270)
        elif not self.targets:
            label("미리보기 모드 · 변경한 값은 적용되지 않습니다.", 282, 655, muted, small)
        elif not self.selected:
            label("왼쪽에서 설정을 바꿀 참가자를 선택하세요.", 282, 655, muted)
        elif self.changes:
            label(f"{len(self.selected)}명에게 {len(self.changes)}개 항목 변경 예정", 282, 655, accent)
        else:
            label("선택한 경기의 현재 페이즈를 한 단계 넘깁니다.", 282, 655, muted, small)
        button("skip_phase", "페이즈 건너뛰기", True)
        button("reset", "선택 대상 초기화", bool(self.selected))
        button("apply", "설정 적용", bool(self.selected and self.changes))
        if self.bounds.size != PANEL_SIZE:
            canvas = pygame.transform.smoothscale(canvas, self.bounds.size)
        surface.blit(canvas, self.bounds)
