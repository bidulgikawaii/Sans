"""Pygame event and wire-level tests for the existing administrator interface."""

import unittest
from unittest.mock import Mock

import pygame

from AdminPanel import AdminPanel, BUTTONS, INPUTS, PANEL_SIZE, ROWS, SLIDERS, TOGGLES
from FontAssets import get_game_font
from NetworkProtocol import dumps, loads


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.panel = AdminPanel()
        self.players = [
            dict(id="a", name="상대", damage=50, speed=150, skills=True, hud=False),
            dict(id="b", name="상대", damage=200, speed=30, skills=False, hud=True),
            dict(id="c", name="다른 상대", damage=0, speed=0, skills=False, hud=False),
        ]
        self.sync()

    def sync(self, **changes):
        state = dict(admin=True, panel_open=True, targets=self.players)
        state.update(changes)
        self.panel.sync({"control": state}, 1000)

    def event(self, kind, **fields):
        return self.panel.handle(pygame.event.Event(kind, **fields), True)

    def click(self, rect):
        self.event(pygame.MOUSEBUTTONDOWN, pos=rect.center, button=1)
        self.event(pygame.MOUSEBUTTONUP, pos=rect.center, button=1)

    def exchange(self, result):
        client = Mock(secure=True)
        client.recv.return_value = dumps({"result": result})
        self.panel.exchange(client)
        return loads(client.sendall.call_args.args[0])

    def test_only_server_can_open_and_no_empty_selection(self):
        self.sync(admin=False)
        self.assertFalse(self.panel.panel_open)
        self.assertFalse(self.panel.targets)
        self.event(pygame.KEYDOWN, key=pygame.K_F9, mod=pygame.KMOD_CTRL)
        self.assertIsNone(self.panel.pending)
        self.sync(panel_open=False)
        self.event(pygame.KEYDOWN, key=pygame.K_F9, mod=pygame.KMOD_CTRL)
        self.assertEqual(self.exchange("cast")["action"], "cast")
        self.assertFalse(self.panel.panel_open)
        self.sync()
        self.click(BUTTONS["apply"])
        self.click(BUTTONS["reset"])
        self.assertIsNone(self.panel.pending)

    def test_legacy_server_never_receives_old_mass_skill(self):
        self.panel.sync({"control": {"admin": True, "blocked_ms": 0, "speed": 1}}, 1000)
        self.assertTrue(self.event(pygame.KEYDOWN, key=pygame.K_F9, mod=pygame.KMOD_CTRL))
        self.assertIsNone(self.panel.pending)
        self.assertIn("Server.py", self.panel.notice)
        self.sync(panel_open=False)
        self.event(pygame.KEYDOWN, key=pygame.K_F9, mod=pygame.KMOD_CTRL)
        self.assertEqual(self.exchange("no_targets")["action"], "cast")
        self.assertIn("Server.py", self.panel.notice)

    def test_empty_panel_preview_is_local_and_discarded_on_join(self):
        self.sync(targets=[])
        self.assertTrue(self.panel.panel_open)
        self.assertEqual(self.panel.value("damage"), 100)
        self.click(INPUTS["damage"])
        self.event(pygame.TEXTINPUT, text="150")
        self.click(TOGGLES["hud"])
        self.sync(targets=[])
        self.assertEqual(self.panel.value("damage"), 150)
        self.assertFalse(self.panel.value("hud"))
        self.click(BUTTONS["apply"])
        self.click(BUTTONS["reset"])
        self.assertIsNone(self.panel.pending)
        self.sync()
        self.assertFalse(self.panel.selected or self.panel.changes)
        self.click(ROWS[0])
        self.assertEqual(self.panel.value("damage"), self.players[0]["damage"])

    def test_duplicate_names_mixed_partial_apply_and_failure(self):
        self.click(ROWS[1])
        self.assertEqual(self.panel.selected, {"b"})
        self.assertEqual(self.panel.value("damage"), 200)
        self.assertFalse(self.panel.value("skills"))
        self.click(ROWS[0])
        for key in ("damage", "speed", "skills", "hud"):
            self.assertIsNone(self.panel.value(key))
        self.click(TOGGLES["hud"])
        self.assertTrue(self.panel.value("hud"))
        self.sync()
        self.click(BUTTONS["apply"])
        request = self.exchange("invalid")
        self.assertEqual(request["targets"], ["a", "b"])
        self.assertEqual(request["changes"], {"hud": True})
        self.assertEqual(self.panel.changes, {"hud": True})
        self.assertTrue(self.panel.notice)
        self.click(BUTTONS["apply"])
        self.assertEqual(self.exchange("applied")["action"], "apply")
        self.assertFalse(self.panel.changes)
        self.assertIn("2명", self.panel.notice)

    def test_live_updates_keep_edits_and_prune_disconnected_ids(self):
        self.click(BUTTONS["all"])
        self.click(TOGGLES["skills"])
        self.players.pop(1)
        self.players.append(dict(self.players[0], id="d"))
        self.sync()
        self.assertEqual(self.panel.selected, {"a", "c"})
        self.assertEqual(self.panel.changes, {"skills": True})
        self.click(BUTTONS["reset"])
        request = self.exchange("reset")
        self.assertEqual(request["targets"], ["a", "c"])
        self.assertNotIn("changes", request)
        self.click(BUTTONS["none"])
        self.assertFalse(self.panel.selected)
        self.click(ROWS[0])
        self.click(TOGGLES["hud"])
        self.sync(targets=[])
        self.assertFalse(self.panel.selected or self.panel.changes)

    def test_slider_and_numeric_editing_are_staged(self):
        self.click(ROWS[0])
        for key in ("damage", "speed"):
            bar = SLIDERS[key]
            self.event(pygame.MOUSEBUTTONDOWN, pos=bar.center, button=1)
            for value in range(201):
                pos = (bar.left + round(bar.width * value / 200), bar.centery)
                self.event(pygame.MOUSEMOTION, pos=pos)
                self.assertEqual(self.panel.value(key), value)
            self.event(pygame.MOUSEBUTTONUP, pos=pos, button=1)
            self.click(INPUTS[key])
            self.assertEqual(self.panel.entry, "200")
            self.event(pygame.TEXTINPUT, text="2")
            self.sync()
            self.event(pygame.TEXTINPUT, text="0")
            for invalid in ("1", "-", "a", "1.5"):
                self.event(pygame.TEXTINPUT, text=invalid)
            self.assertEqual(self.panel.entry, "20")
            self.assertEqual(self.panel.value(key), 20)
            self.event(pygame.KEYDOWN, key=pygame.K_BACKSPACE, mod=0)
            self.assertEqual(self.panel.value(key), 2)
            self.event(pygame.KEYDOWN, key=pygame.K_a, mod=pygame.KMOD_CTRL)
            self.event(pygame.TEXTINPUT, text="0")
            self.assertEqual(self.panel.value(key), 0)
            self.event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0)
            self.assertIsNone(self.panel.pending)
        self.click(BUTTONS["apply"])
        self.assertEqual(self.exchange("applied")["changes"], {"damage": 0, "speed": 0})

    def test_toggles_close_and_auth_loss(self):
        self.click(ROWS[0])
        for key in ("hud", "skills"):
            for _ in range(4):
                before = self.panel.value(key)
                self.click(TOGGLES[key])
                self.assertIs(self.panel.value(key), not before)
        self.assertFalse(self.event(pygame.QUIT))
        self.assertFalse(self.event(pygame.KEYDOWN, key=pygame.K_F1, mod=0))
        self.assertEqual(self.exchange("closed")["action"], "close")
        self.sync(panel_open=False)
        self.assertFalse(self.panel.selected)
        self.sync()
        self.click(ROWS[1])
        self.sync(admin=False)
        self.assertFalse(self.panel.panel_open or self.panel.selected)
        self.assertFalse(self.panel.targets)

    def test_draw_and_hit_testing_at_game_and_small_sizes(self):
        if not pygame.font.get_init():
            pygame.font.init()
            self.addCleanup(pygame.font.quit)
        # Cached SDL fonts are invalid once another test reinitializes pygame.
        self.addCleanup(get_game_font.cache_clear)
        font = get_game_font(20)
        for size in ((1920, 1080), (800, 480)):
            surface = pygame.Surface(size)
            self.panel.draw(surface, font, 1200)
            self.assertTrue(surface.get_rect().contains(self.panel.bounds))
            bounds = self.panel.bounds
            pos = (bounds.x + round(ROWS[0].centerx * bounds.width / PANEL_SIZE[0]),
                   bounds.y + round(ROWS[0].centery * bounds.height / PANEL_SIZE[1]))
            self.event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos)
            self.assertEqual(self.panel.selected, {"a"})
            self.panel.draw(surface, font, 1220)
            self.event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos)
            self.assertFalse(self.panel.selected)
