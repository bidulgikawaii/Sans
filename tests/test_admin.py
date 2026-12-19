import json
import os
from pathlib import Path
import secrets
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pygame

from AdminAuth import AdminAuth, encode_code, load_security, set_super_code
from AdminPanel import AdminPanel
from AdminSkill import AdminAccess, Movement, RoundControl, Session
from Config import (FPS, GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN,
                    PLAYER_NORMAL_SPEED, WATER_SPEED_MULTIPLIER)
from NetworkProtocol import dumps, loads


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = secrets.token_hex(16)
        cls.digest = encode_code(cls.code)

    def test_tls_and_secret_required(self):
        self.assertEqual(AdminAuth().verify("ip", self.code, True), "disabled")
        self.assertEqual(AdminAuth(self.digest).verify("ip", self.code, False), "disabled")
        with patch.dict(os.environ, {"SANS_ADMIN_HASH": self.digest}, clear=True):
            with self.assertRaises(ValueError):
                load_security()

    def test_verify_and_limit_across_connections(self):
        auth = AdminAuth(self.digest)
        with patch("AdminAuth.time.monotonic", return_value=10) as clock:
            self.assertEqual(auth.verify("ip", "wrong", True), "failed")
            for _ in range(4):
                self.assertEqual(auth.verify("ip", "", True), "failed")
            clock.return_value = 69.99
            self.assertEqual(auth.verify("ip", self.code, True), "limited")
            clock.return_value = 70
            self.assertEqual(auth.verify("ip", self.code, True), "authenticated")

    def test_network_data_only(self):
        for value in (b'[]', b'{"x":NaN}', b'{"x":1e999}', b'not-json', b'\x80\x04N.'):
            with self.assertRaises(ValueError):
                loads(value)
        message = {"flagdown_progress": {0: 4.5, 1: 0}, "team_counts": {0: 1}}
        self.assertEqual(loads(dumps(message)), message)

    def test_independent_role_secrets_and_shared_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "admin.private.json")
            path.write_text(json.dumps({"scrypt": self.digest}))
            with patch("AdminAuth.SECRET_FILE", path):
                with self.assertRaises(ValueError):
                    set_super_code(self.code)
                code = secrets.token_hex(16)
                set_super_code(code)
            config = json.loads(path.read_text())
        self.assertEqual(config["scrypt"], self.digest)
        auth = AdminAuth(self.digest, config["super_scrypt"])
        self.assertEqual(auth.verify("ip", code, False), "disabled")
        self.assertEqual(auth.verify("ip", code, True), "super_authenticated")
        self.assertEqual(auth.verify("ip", self.code, True), "authenticated")
        for _ in range(3):
            self.assertEqual(auth.verify("ip", "", True), "failed")
        self.assertEqual(auth.verify("ip", code, True), "limited")
        self.assertEqual(AdminAuth(self.digest).verify("ip", code, True), "failed")
        with self.assertRaises(ValueError):
            AdminAuth(self.digest, self.digest)
        ambiguous = AdminAuth(self.digest, encode_code(self.code))
        self.assertEqual(ambiguous.verify("ip", self.code, True), "conflict")


class RoundTests(unittest.TestCase):
    def setUp(self):
        self.round = RoundControl()
        self.session = Session(admin=True)
        self.players = {k: {"hp": 100, "stunned_until": 30} for k in "abcd"}
        self.lobby = SimpleNamespace(
            match_player_ids={m: set("abc") for m in (GAME_MODE_DEATHMATCH, GAME_MODE_FLAGDOWN)},
            started={GAME_MODE_DEATHMATCH: True, GAME_MODE_FLAGDOWN: True},
            team_for={"a": 0, "b": 0, "c": 1}.get,
        )

    def act(self, action="cast", owner="a", now=100, mode=GAME_MODE_DEATHMATCH, finished=False, **packet):
        return self.round.control(self.session, owner, action, mode, self.lobby,
                                  self.players, now, finished, packet)

    def test_forgery_and_replay(self):
        packet = {"is_admin": True, "player_id": "a", "seq": 1}
        self.session = Session()
        self.assertTrue(self.session.accept(packet))
        for action in ("cast", "apply", "reset", "close", "cancel", "revoke"):
            self.assertEqual(self.act(action), "denied")
        self.assertFalse(self.session.accept(packet))
        self.assertFalse(self.session.accept({"seq": True}))
        self.session.admin = True
        self.assertEqual(self.act(finished=True), "inactive")
        self.players["a"]["hp"] = 0
        self.assertEqual(self.act(), "inactive")

    def snapshot(self, owner="a", mode=GAME_MODE_DEATHMATCH, now=100):
        return self.round.snapshot(self.session, owner, now, mode, self.lobby, self.players)

    def test_authorized_open_required_and_immediate_reopen(self):
        edit = dict(targets=["b"], changes={"damage": 50})
        self.assertEqual(self.act("apply", **edit), "denied")
        self.assertEqual(self.act("reset", targets=["b"]), "denied")
        self.assertEqual(self.act(), "cast")
        self.assertNotIn("cooldown_ms", self.snapshot())
        self.assertTrue(self.snapshot()["panel_open"])
        for now in (101, 102):
            self.assertEqual(self.act("apply", now=now, **edit), "applied")
        self.assertEqual(self.act("close", now=103), "closed")
        self.assertFalse(self.snapshot(now=103)["panel_open"])
        self.assertEqual(self.round.settings("b")["damage"], 50)
        self.assertEqual(self.act("apply", **edit), "denied")
        self.assertEqual(self.act(now=103), "cast")
        self.assertEqual(next(t["damage"] for t in self.snapshot(now=120)["targets"] if t["id"] == "b"), 50)

    def test_transfer_global_reset_and_shutdown_preserve_normal_combat(self):
        access = AdminAccess()
        controls = {GAME_MODE_DEATHMATCH: self.round, GAME_MODE_FLAGDOWN: RoundControl()}
        sessions = {"a": Session(), "b": Session()}
        for pid, session in sessions.items():
            access.login(session, pid, pid == "b")

        def request(pid, action, **fields):
            return access.request(sessions[pid], pid, dict(action=action, revision=access.revision, **fields),
                                  controls, GAME_MODE_DEATHMATCH, self.lobby, self.players, 100, False)

        self.round.movement["c"] = Movement(0, teleport_ready=120)
        self.players["c"]["hook_pull"] = {"expires_at": 130}
        edit = dict(targets=["c"], changes=dict(damage=0, speed=0, skills=False, hud=False))
        self.assertEqual(request("a", "cast"), "cast")
        self.assertEqual(request("a", "apply", **edit), "applied")
        self.assertEqual(request("b", "grant", target="b"), "granted")
        self.assertEqual(access.owner, "b")
        self.assertFalse(self.snapshot()["panel_open"])
        self.assertEqual(self.round.settings("c")["speed"], 100)
        self.assertEqual(request("b", "cast"), "cast")
        self.assertEqual(request("b", "apply", **edit), "applied")
        self.assertEqual(request("b", "clear_all"), "cleared")
        self.assertEqual(self.round.settings("c"), dict(damage=100, speed=100, skills=True, hud=True))
        self.assertEqual(request("b", "apply", **edit), "applied")
        self.assertEqual(request("b", "set_global", enabled=0), "invalid")
        self.assertEqual(request("b", "set_global", enabled=False), "updated")
        self.assertIsNone(access.owner)
        self.assertFalse(self.snapshot("b")["panel_open"])
        self.assertEqual(request("b", "cast"), "disabled")
        self.assertEqual(request("b", "apply", **edit), "disabled")
        self.assertEqual(request("b", "clear_all"), "cleared")
        self.assertEqual(request("b", "set_global", enabled=True), "updated")
        self.assertEqual(self.round.settings("c"), dict(damage=100, speed=100, skills=True, hud=True))
        self.assertEqual(self.round.movement["c"].teleport_ready, 120)
        self.assertEqual(self.players["c"]["hook_pull"]["expires_at"], 130)
        self.assertEqual(self.players["c"]["stunned_until"], 30)
        self.assertTrue(sessions["a"].admin and sessions["b"].super_admin)
        self.assertEqual(request("b", "set_enabled", enabled=False, target="b"), "denied")
        self.assertEqual(request("a", "set_enabled", enabled=False, target="b"), "denied")
        self.assertEqual(request("b", "set_enabled", enabled=False, target="a"), "updated")
        access.login(sessions["a"], "a", False)
        self.assertEqual(request("a", "cast"), "disabled")
        self.assertEqual(request("b", "set_enabled", enabled=True, target="a"), "updated")
        self.assertEqual(request("a", "cast"), "cast")
        self.assertEqual(request("b", "cast"), "occupied")

    def test_team_targets_and_live_roster(self):
        mode = GAME_MODE_FLAGDOWN
        self.assertEqual(self.act(mode=mode), "cast")
        self.assertEqual([p["id"] for p in self.snapshot(mode=mode)["targets"]], ["a", "b", "c"])
        self.assertEqual(self.act("apply", mode=mode, targets=["b"], changes={"hud": False}), "applied")
        self.assertFalse(self.round.settings("b")["hud"])
        self.assertTrue(self.round.settings("c")["hud"])
        self.assertEqual(self.act("reset", mode=mode, targets=["b"]), "reset")
        self.assertTrue(self.round.settings("b")["hud"])
        for pid in ("d",):
            self.assertEqual(self.act("apply", mode=mode, targets=[pid], changes={"hud": False}), "invalid")
        self.act("close", mode=mode)
        self.players["b"]["name"] = self.players["c"]["name"] = "같은 이름"
        self.assertEqual(self.act(now=120), "cast")
        self.assertEqual([(p["id"], p["name"]) for p in self.snapshot(now=120)["targets"]],
                         [("a", "a"), ("b", "같은 이름"), ("c", "같은 이름")])
        self.lobby.match_player_ids[GAME_MODE_DEATHMATCH].add("d")
        self.assertEqual(len(self.snapshot()["targets"]), 4)
        self.players.pop("b")
        self.assertEqual(self.act("apply", targets=["c", "b"], changes={"speed": 0}), "invalid")
        self.assertEqual(self.round.settings("c")["speed"], 100)
        self.assertEqual([p["id"] for p in self.snapshot()["targets"]], ["a", "c", "d"])

    def test_reject_invalid_values_and_target_ids_atomically(self):
        self.act()
        for targets in (None, "b", [], ["unknown"], ["b", "d"], ["b", "b"], ["c", ["b"]]):
            self.assertEqual(self.act("apply", targets=targets, changes={"skills": False}), "invalid")
            self.assertEqual(self.act("reset", targets=targets), "invalid")
        for changes in (None, {}, [], {"speed": -1}, {"damage": 201}, {"damage": True},
                        {"speed": 100.0}, {"speed": "50"}, {"skills": 1}, {"hud": 0},
                        {"damage": 0, "unknown": True}, {"damage": 50, "skills": "ON"}):
            self.assertEqual(self.act("apply", targets=["b", "c"], changes=changes), "invalid")
        for target in ("b", "c"):
            self.assertEqual(self.round.settings(target), dict(damage=100, speed=100, skills=True, hud=True))

    def test_independent_mixed_settings_and_selected_reset(self):
        self.lobby.match_player_ids[GAME_MODE_DEATHMATCH].add("d")
        self.act()
        settings = {
            "b": dict(damage=50, speed=150, skills=True, hud=False),
            "c": dict(damage=200, speed=30, skills=False, hud=True),
            "d": dict(damage=0, speed=0, skills=False, hud=False),
        }
        for pid, values in settings.items():
            self.assertEqual(self.act("apply", targets=[pid], changes=values), "applied")
        for pid, values in settings.items():
            self.assertEqual(self.round.settings(pid), values)
            state = self.round.snapshot(Session(), pid, 100, GAME_MODE_DEATHMATCH, self.lobby, self.players)
            self.assertNotIn("targets", state)
            self.assertEqual(state["speed"], values["speed"] / 100)
            self.assertEqual(state["skills"], values["skills"])
            self.assertEqual(state["hud"], values["hud"])
        for flag in (False, True, False):
            self.assertEqual(self.act("apply", targets=["b", "c"], changes={"skills": flag, "hud": flag}), "applied")
            for pid in ("b", "c"):
                self.assertEqual(self.round.settings(pid), dict(settings[pid], skills=flag, hud=flag))
        self.assertEqual(self.act("reset", targets=["b", "c"]), "reset")
        for pid in ("b", "c"):
            self.assertEqual(self.round.settings(pid), dict(damage=100, speed=100, skills=True, hud=True))
        self.assertEqual(self.round.settings("d"), settings["d"])
        self.assertEqual(self.players["b"]["stunned_until"], 30)

    def test_multiple_owners_death_and_cleanup(self):
        self.act()
        self.act(owner="b")
        self.act("apply", targets=["c"], changes={"speed": 50, "skills": False})
        self.act("apply", owner="b", targets=["c"], changes={"speed": 200, "hud": False})
        self.players["c"]["hp"] = 0
        self.round.prune(self.players, 150)
        self.players["c"]["hp"] = 100
        self.round.prune(self.players, 160)
        self.assertEqual(self.round.settings("c"), dict(damage=100, speed=200, skills=False, hud=False))
        self.assertEqual(self.act("cancel"), "cancelled")
        self.assertEqual(self.round.settings("c"), dict(damage=100, speed=200, skills=True, hud=False))
        self.round.leave("b")
        self.assertEqual(self.round.settings("c"), dict(damage=100, speed=100, skills=True, hud=True))
        self.act("apply", targets=["c"], changes={"damage": 0})
        self.assertEqual(self.act("revoke", now=110), "revoked")
        self.assertEqual(self.round.settings("c")["damage"], 100)
        self.session.admin = True
        self.assertEqual(self.act(now=111), "cast")
        self.act("apply", targets=["c"], changes={"hud": False})
        self.round.clear()
        self.assertTrue(self.round.settings("c")["hud"])
        self.assertFalse(self.snapshot()["panel_open"])
        self.assertEqual(self.act(now=125), "cast")

    def test_fractional_damage_does_not_carry_across_reset(self):
        self.act()
        self.act("apply", targets=["b"], changes={"damage": 1})
        damage = self.round.outgoing_damage
        self.assertEqual(sum(damage("b", "c", 3) for _ in range(100)), 3)
        self.assertEqual(damage("b", "b", 100), 100)
        self.assertEqual(damage("b", "c", 99), 0)
        self.act("reset", targets=["b"])
        self.act("apply", targets=["b"], changes={"damage": 1})
        self.assertEqual(damage("b", "c", 3), 0)

    def test_movement_limit_water_and_flood(self):
        terrain = SimpleNamespace(map_width=100, map_height=100,
                                  is_in_water=lambda x, y: True, check_collision=lambda rect: False)
        player = {"posX": 100, "posY": 100, "weapon_id": "pistol"}
        packet = {"posX": 2000, "posY": 100, "speed": 9999, "move_input": [1, 0]}
        for scale in (0, 0.05, 1, 1.5, 2):
            motion = Movement(100)
            tick = 0.5 / FPS
            x, y, corrected = motion.validate(player, packet, terrain, 100 + tick, scale)
            base = tick * PLAYER_NORMAL_SPEED * FPS * WATER_SPEED_MULTIPLIER
            self.assertTrue(corrected)
            self.assertAlmostEqual(x - 100, base * scale)
            for _ in range(20):
                self.assertEqual(motion.validate(player, packet, terrain, 100 + tick, scale)[0], 100)
        packet.update(posX=250, teleport=True)
        motion = Movement(100)
        self.assertEqual(motion.validate(player, packet, terrain, 101, 0, skills_allowed=False)[0], 100)
        self.assertEqual(motion.validate(player, packet, terrain, 102, 0, skills_allowed=True)[0], 250)


class PanelTests(unittest.TestCase):
    def test_input_mask_and_no_plaintext_send(self):
        panel, font = AdminPanel(), Mock()
        font.render.return_value = pygame.Surface((40, 12))
        font.get_linesize.return_value = 14
        panel.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F12,
                     mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT), True)
        panel.handle(pygame.event.Event(pygame.TEXTINPUT, text="가"), True)
        panel.draw(pygame.Surface((500, 300)), font, 0)
        self.assertEqual(font.render.call_args_list[1].args[0], "*")
        panel.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), True)
        client = Mock(secure=False)
        panel.exchange(client)
        client.sendall.assert_not_called()
        self.assertFalse(panel.code or panel.pending)

    def test_latest_snapshot_controls_hud_and_skills_independently(self):
        panel = AdminPanel()
        panel.sync({"control": {"hud": False, "skills": True, "speed": 1.5}}, 1000)
        self.assertTrue(panel.blocked(60000))
        self.assertEqual(panel.speed, 1.5)
        self.assertTrue(panel.skills)
        self.assertFalse(panel.admin)
        panel.sync({"control": {"hud": True, "skills": False}}, 60001)
        self.assertFalse(panel.blocked(60001))
        self.assertFalse(panel.skills)
        panel.sync({"control": {}}, 60002)
        self.assertTrue(panel.skills)
        self.assertEqual(panel.speed, 1.0)
