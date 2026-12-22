"""Loopback integration with the real threaded handler and disposable TLS credentials."""

import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import Server
from AdminAuth import encode_code, load_security
from Config import FLAGDOWN_SKILL_NAMES, GAME_MODE_DEATHMATCH as MODE, GAME_MODE_FLAGDOWN, GAME_MODE_DEBUG
from Lobby import LobbyState
from NetworkProtocol import ADMIN_VERSION, FramedSocket, dumps, loads
from TileGenerator import Tile

OPENSSL = shutil.which("openssl") or Path("C:/Program Files/Git/usr/bin/openssl.exe")


@unittest.skipUnless(Path(OPENSSL).is_file(), "OpenSSL CLI required for disposable test certificate")
class AdminTLSTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        crt, key = Path(tmp.name, "cert.pem"), Path(tmp.name, "server.key")
        subprocess.run([
            str(OPENSSL), "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
            "-keyout", str(key), "-out", str(crt),
        ], check=True, stderr=subprocess.PIPE)
        self.code = secrets.token_hex()
        with patch.dict(os.environ, {
            "SANS_ADMIN_HASH": encode_code(self.code),
            "SANS_SUPER_ADMIN_HASH": "",
            "SANS_TLS_CERT": str(crt), "SANS_TLS_KEY": str(key),
        }):
            context, auth = load_security()
        self.client_context = ssl.create_default_context(cafile=str(crt))
        self.server = patch.multiple(
            Server, auth=auth, admin_access=Server.AdminAccess(), tls_context=context, lobby=LobbyState(), players={},
            match_events={m: Server.new_match_events() for m in (MODE, GAME_MODE_FLAGDOWN, GAME_MODE_DEBUG)},
            completed_match_winner_ids={},
            result_pending_player_ids={}, player_count=0,
        )
        self.server.start()
        self.addCleanup(self.server.stop)
        self.threads = []

    def connect(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            client = socket.create_connection(listener.getsockname(), timeout=10)
            conn, _ = listener.accept()
        pid = Server.generate_player_id()
        Server.update_player_count(1)
        thread = threading.Thread(target=Server.handle_client, args=(conn, pid), daemon=True)
        self.threads.append(thread)
        thread.start()
        self.addCleanup(thread.join, 3)
        client = FramedSocket(self.client_context.wrap_socket(client, server_hostname="127.0.0.1"))
        self.addCleanup(client.close)
        init = loads(client.recv(1024))
        self.assertEqual(init["init_id"], pid)
        self.assertTrue(init["admin_available"])
        self.assertEqual(init["admin_version"], ADMIN_VERSION)
        client.revision = 0
        client.pid = pid
        return pid, client

    @staticmethod
    def send(client, **packet):
        if packet.get("type") == "admin":
            packet.setdefault("version", ADMIN_VERSION)
            packet.setdefault("revision", client.revision)
        client.sendall(dumps(packet))
        reply = loads(client.recv(4096))
        state = reply.get(client.pid, {}).get("control", reply)
        client.revision = state.get("revision", client.revision)
        return reply

    def prepare_lane(self, mode, positions):
        with Server.player_lock:
            arena = Server.match_events[mode]["terrain"]
            for x in range(2, 24):
                for y in range(2, 9):
                    arena.map_data[x, y] = Tile(0, True)
            for pid, x in positions.items():
                Server.players[pid].update(posX=x, posY=124)

    def start_panel(self, count):
        clients = [self.connect() for _ in range(count)]
        aid, admin = clients[0]
        for _, client in clients:
            self.assertTrue(self.send(client, type="lobby_join", name="동명이인", mode=MODE)["accepted"])
        for _, client in clients:
            self.assertTrue(self.send(client, type="lobby_ready", ready=True)["accepted"])
        with Server.player_lock:
            Server.lobby.start_at[MODE] = time.monotonic() - 1
            self.assertTrue(Server.lobby.status(aid)["started"])
        self.frame = dict(posX=124, posY=124, hp=100, angle=0)
        for _, client in clients:
            self.send(client, **self.frame)
        self.prepare_lane(MODE, {pid: 124 + 120*i for i, (pid, _) in enumerate(clients)})
        self.assertEqual(self.send(admin, type="admin", seq=1, action="login", code=self.code)["result"],
                         "authenticated")
        self.assertEqual(self.send(admin, type="admin", seq=2, action="cast")["result"], "cast")
        self.admin = admin
        self.seq = 2
        return clients

    def change(self, targets, **changes):
        self.seq += 1
        action = "apply" if changes else "reset"
        response = self.send(self.admin, type="admin", seq=self.seq, action=action,
                             targets=targets, changes=changes)
        self.assertEqual(response["result"], "applied" if changes else "reset")

    def start_solo_practice(self):
        pid, client = self.connect()
        mode = GAME_MODE_DEBUG
        self.assertTrue(self.send(client, type="lobby_join", mode=mode, debug_enabled=True)["can_confirm"])
        self.assertTrue(self.send(client, type="lobby_ready", ready=True)["accepted"])
        with Server.player_lock:
            Server.lobby.start_at[mode] = time.monotonic() - 1
            self.assertTrue(Server.lobby.status(pid)["started"])
        return pid, client

    def test_simultaneous_auth_and_one_owner_across_modes(self):
        a, b = self.connect(), self.connect()
        for pid, client in (a, b):
            self.assertTrue(self.send(client, type="lobby_join", mode=MODE)["accepted"])
        for pid, client in (a, b):
            self.send(client, type="lobby_ready", ready=True)
        with Server.player_lock:
            Server.lobby.start_at[MODE] = time.monotonic() - 1
            self.assertTrue(Server.lobby.status(a[0])["started"])

        def race(action, seq):
            ready = threading.Barrier(2)
            def request(pair):
                ready.wait(timeout=5)
                fields = {"code": self.code} if action == "login" else {}
                return self.send(pair[1], type="admin", action=action, seq=seq, **fields)["result"]
            with ThreadPoolExecutor(2) as pool:
                return list(pool.map(request, (a, b)))

        self.assertEqual(race("login", 1), ["authenticated"] * 2)
        results = race("cast", 2)
        self.assertCountEqual(results, ["cast", "occupied"])
        winner, loser = (a, b) if results[0] == "cast" else (b, a)
        self.assertEqual(self.send(winner[1], type="admin", action="close", seq=3)["result"], "closed")
        other_pid, other = self.start_solo_practice()
        self.assertEqual(self.send(other, type="admin", action="login", code=self.code, seq=1)["result"],
                         "authenticated")
        self.assertEqual(self.send(other, type="admin", action="cast", seq=2)["result"], "occupied")
        self.assertEqual(self.send(loser[1], type="admin", action="apply", seq=3,
                                   targets=[winner[0]], changes={"hud": False})["result"], "denied")
        self.assertEqual(self.send(winner[1], type="admin", action="release", seq=4)["result"], "released")
        self.send(other, posX=100, posY=100, hp=100, angle=0)
        self.assertEqual(self.send(other, type="admin", action="cast", seq=3)["result"], "cast")
        self.assertEqual(Server.admin_access.owner, other_pid)
        other.close()
        self.threads[-1].join(3)
        self.assertIsNone(Server.admin_access.owner)

    def test_admin_target_suspension_reconnect_and_delayed_requests(self):
        elevated = secrets.token_hex(16)
        Server.auth = Server.AdminAuth(encode_code(self.code), encode_code(elevated))
        (aid, a), (bid, b), (cid, c) = self.start_panel(3)
        self.change([bid, cid], damage=0, speed=0, skills=False, hud=False)
        self.assertEqual(self.send(b, type="admin", seq=1, action="login", code=self.code)["result"],
                         "authenticated")
        state = self.send(b, **self.frame)[bid]["control"]
        self.assertEqual(state["role"], "ADMIN")
        self.assertNotIn("admins", state)
        self.assertEqual([state[k] for k in ("damage", "speed", "skills", "hud")], [0, 0, False, False])
        self.assertCountEqual([m["id"] for m in self.send(a, **self.frame)[aid]["control"]["targets"]], [aid, bid, cid])
        self.assertEqual(self.send(a, type="admin", seq=4, action="apply", targets=[bid, cid],
                                   changes={"hud": True})["result"], "applied")
        self.assertTrue(self.send(b, **self.frame)[bid]["control"]["hud"])
        self.assertTrue(self.send(c, **self.frame)[cid]["control"]["hud"])
        self.assertEqual(self.send(b, type="admin", seq=2, action="set_global", enabled=False,
                                   role="SUPER_ADMIN")["result"], "denied")
        self.assertEqual(self.send(b, type="admin", seq=3, action="login", code=elevated)["result"],
                         "super_authenticated")
        old = a.revision
        self.assertEqual(self.send(b, type="admin", seq=4, action="withdraw", target=aid)["result"], "withdrawn")
        self.assertTrue(self.send(c, **self.frame)[cid]["control"]["hud"])
        self.assertEqual(self.send(a, type="admin", seq=5, action="login", code=self.code)["result"],
                         "authenticated")
        self.assertEqual(self.send(a, type="admin", seq=6, action="cast")["result"], "approval_required")
        self.assertEqual(self.send(b, type="admin", seq=5, action="grant", target=aid)["result"], "granted")
        self.send(a, **self.frame)
        self.assertEqual(self.send(a, type="admin", seq=7, action="cast")["result"], "cast")
        self.assertEqual(self.send(a, type="admin", seq=8, action="apply", revision=old, targets=[cid],
                                   changes={"hud": False})["result"], "stale")
        self.assertTrue(self.send(c, **self.frame)[cid]["control"]["hud"])
        self.assertEqual(self.send(a, type="admin", seq=9, action="apply", targets=[cid],
                                   changes={"hud": False})["result"], "applied")
        self.assertEqual(self.send(b, type="admin", seq=6, action="set_enabled", target=aid,
                                   enabled=False)["result"], "updated")
        state = self.send(a, **self.frame)[aid]["control"]
        self.assertTrue(state["admin"] and state["suspended"])
        self.assertFalse(state["panel_open"] or state["owns_panel"])
        self.assertTrue(self.send(c, **self.frame)[cid]["control"]["hud"])
        self.assertEqual(self.send(a, type="admin", seq=10, action="cast")["result"], "disabled")
        a.close()
        self.threads[0].join(3)
        did, d = self.connect()
        self.assertEqual(self.send(d, type="admin", seq=1, action="login", code=self.code)["result"],
                         "authenticated")
        self.assertEqual(self.send(d, type="admin", seq=2, action="cast")["result"], "approval_required")
        roster = self.send(b, **self.frame)[bid]["control"]["admins"]
        self.assertEqual({m["id"] for m in roster}, {bid, did})

    def test_solo_reverse_shot_stops_on_training_dummy(self):
        pid, client = self.start_solo_practice()
        frame = dict(posX=124, posY=124, hp=100, angle=0, reverse_dummy=[344, 124])
        self.send(client, **frame)
        self.prepare_lane(GAME_MODE_DEBUG, {pid: 124})
        launch = self.send(client, **frame, reverse_shot=dict(id=1, dx=1, dy=0))[pid]
        self.assertEqual(len(launch["reverse_shots"]), 1)
        time.sleep(0.35)
        hit = self.send(client, **frame)[pid]
        self.assertEqual(hit["reverse_shots"], [])
        self.assertTrue(0 < hit["reverse_dummy_ms"] <= 5000)
        self.assertNotIn("REVERSE_MOVEMENT", hit.get("status_effects", {}))
        self.assertGreater(hit["reverse_cooldown_ms"], 0)
        self.assertEqual(self.send(client, **frame)[pid]["reverse_shots"], [])

    def test_solo_online_practice_can_target_self(self):
        pid, client = self.start_solo_practice()
        self.assertEqual(self.send(client, type="admin", seq=1, action="cast")["result"], "denied")
        self.assertEqual(self.send(client, type="admin", seq=2, action="login", code=self.code)["result"],
                         "authenticated")
        self.assertEqual(self.send(client, type="admin", seq=3, action="cast")["result"], "cast")
        state = self.send(client, posX=100, posY=100, hp=100, angle=0)[pid]["control"]
        self.assertTrue(state["panel_open"])
        self.assertEqual([t["id"] for t in state["targets"]], [pid])
        self.assertEqual(self.send(client, type="admin", seq=4, action="apply",
                                   targets=[pid], changes={"speed": 150})["result"], "applied")
        self.assertEqual(self.send(client, posX=100, posY=100, hp=100, angle=0)[pid]["control"]["speed"], 1.5)
        for seq, action in enumerate(("apply", "reset"), 5):
            self.assertEqual(self.send(client, type="admin", seq=seq, action=action,
                                       targets=[], changes={"speed": 0})["result"], "invalid")

    def test_partial_apply_live_roster_and_reset(self):
        (aid, a), (bid, b), (cid, c) = self.start_panel(3)
        self.change([bid], damage=50, speed=150, skills=True, hud=False)
        self.change([cid], damage=200, speed=30, skills=False, hud=True)
        self.change([bid, cid], speed=0)
        roster = self.send(a, **self.frame)[aid]["control"]["targets"]
        self.assertEqual(len(roster), 3)
        self.assertEqual({t["name"] for t in roster}, {"동명이인"})
        self.assertEqual({t["id"]: (t["damage"], t["speed"], t["skills"], t["hud"]) for t in roster},
                         {aid: (100, 100, True, True), bid: (50, 0, True, False), cid: (200, 0, False, True)})
        with Server.player_lock:
            Server.players[bid].update(hp=0, deathmatch_respawn_at=time.monotonic() - 1)
        result = self.send(b, **dict(self.frame, hp=0))[bid]
        self.assertGreater(result["hp"], 0)
        self.assertFalse(result["control"]["hud"])
        self.change([bid])
        self.assertTrue(self.send(b, **self.frame)[bid]["control"]["hud"])
        self.assertFalse(self.send(c, **self.frame)[cid]["control"]["skills"])
        b.close()
        self.threads[1].join(3)
        roster = self.send(a, **self.frame)[aid]["control"]["targets"]
        self.assertCountEqual([target["id"] for target in roster], [aid, cid])
        result = self.send(a, type="admin", seq=self.seq + 1, action="apply",
                           targets=[bid, cid], changes={"speed": 200})
        self.assertEqual(result["result"], "invalid")
        self.assertEqual(self.send(c, **self.frame)[cid]["control"]["speed"], 0)

    def test_damage_uses_attacker_not_reporter_or_target(self):
        (aid, a), (bid, b) = self.start_panel(2)
        shot = dict(weapon_id="pistol", x=240, y=150, angle=0, client_bullet_token=7)
        self.send(b, **self.frame, bullets=[shot])
        event_id = Server.match_events[MODE]["next_bullet_event_id"] - 1
        hit = dict(target_id=aid, attacker_id=bid, weapon_id="pistol", damage=99999,
                   source_bullet_event_id=event_id, client_bullet_token=7)
        for percent, expected in ((0, 0), (50, 6), (100, 12), (150, 18), (200, 24)):
            self.change([bid], damage=percent)
            with Server.player_lock:
                Server.players[aid]["hp"] = 100
            snap = self.send(a, **self.frame, hit_events=[hit])
            self.assertEqual(snap[aid]["hp"], 100 - expected)
        self.change([bid], damage=0)
        incoming = self.send(a, **self.frame, hit_events=[dict(target_id=bid, weapon_id="pistol")])
        self.assertEqual(incoming[bid]["hp"], 88)
        self.change([bid], damage=50)
        with Server.player_lock:
            Server.players[aid].update(hp=100, shield_hp=5)
        tick = dict(target_id=aid, weapon_id="blackhole_generator", damage=45)
        snap = self.send(b, **self.frame, hit_events=[tick, tick])
        self.assertEqual((snap[aid]["shield_hp"], snap[aid]["hp"]), (0, 60))

    def test_expired_shield_does_not_absorb_damage(self):
        (aid, a), (bid, b) = self.start_panel(2)
        self.send(a, **self.frame, shield_token=1)
        with Server.player_lock:
            target = Server.players[aid]
            target["hp"] = 100
            self.assertEqual(target["shield_hp"], Server.SHIELD_HP)
            self.assertAlmostEqual(
                target["shield_expires_at"] - time.monotonic(),
                Server.SHIELD_DURATION_MS / 1000,
                delta=0.1,
            )
            target["shield_expires_at"] = time.monotonic() - 0.001

        hit = dict(
            target_id=aid,
            attacker_id=bid,
            weapon_id="blackhole_generator",
            damage=45,
        )
        snapshot = self.send(b, **self.frame, hit_events=[hit])
        self.assertEqual(snapshot[aid]["shield_hp"], 0)
        self.assertEqual(snapshot[aid]["shield_remaining_ms"], 0)
        self.assertEqual(snapshot[aid]["hp"], 55)

    def test_block_new_skills_only_and_preserve_launched_effects(self):
        (aid, a), (bid, b) = self.start_panel(2)
        bolt = dict(x=300, y=150, angle=0, weapon_id="pistol", stun_ms=999999, client_bullet_token=1)
        self.send(b, **self.frame, bullets=[bolt], bomb_launches=[dict(skill="폭탄받아라!", id=7)],
                  wards=[[120, 150]], shield_token=1, stealth_token=1, stealth=True)
        self.change([bid], skills=False, damage=50, speed=0)
        target = self.send(b, **dict(self.frame, posX=400), move_input=[1, 0], teleport=True,
                           reverse_shot=dict(id=1, dx=1, dy=0), hook_launch_requests=[dict(hook_id=1)],
                           wards=[[120, 150], [300, 300]], shield_token=2, stealth_token=2, stealth=True,
                           mine_placement_requests=[dict(request_id=1, x=300, y=200)],
                           supply_spawn_requests=[dict(source="flare", type="special_weapon", x=500, y=500)],
                           bomb_launches=[dict(skill="자폭", id=8)],
                           bullets=[dict(bolt, client_bullet_token=2),
                                    dict(bolt, weapon_id="spirit_trial", stun_ms=0, client_bullet_token=3),
                                    dict(bolt, stun_ms=0, client_bullet_token=4)])
        self.assertFalse(target[bid]["control"]["skills"])
        self.assertFalse(target[bid]["reverse_shots"])
        self.assertEqual(target[bid]["wards"], [[120, 150]])
        self.assertEqual(target[bid]["shield_token"], 1)
        self.assertTrue(target[bid]["stealth"])
        with Server.player_lock:
            state = Server.match_events[MODE]
            self.assertIsNone(Server.players[bid]["active_grab_hook_id"])
            self.assertFalse(state["mines"] or state["supply_drops"])
            self.assertEqual(set(state["client_bullet_tokens"]), {(bid, 1), (bid, 4)})
        rejected = [dict(target_id=aid, skill_source="자폭", bomb_id=8),
                    dict(target_id=aid, client_bullet_token=2, stun_ms=3000)]
        self.assertEqual(self.send(b, **self.frame, hit_events=rejected)[aid]["hp"], 100)
        time.sleep(0.22)
        hit = self.send(b, **self.frame, hit_events=[
            dict(target_id=aid, skill_source="폭탄받아라!", bomb_id=7),
            dict(target_id=aid, client_bullet_token=1, stun_ms=99999),
            dict(target_id=aid, client_bullet_token=4),
        ])[aid]
        self.assertEqual(hit["hp"], 100 - 35 - 5 - 6)
        self.assertTrue(0 < hit["stun_ms_remaining"] <= 2500)
        self.change([bid], skills=True)
        snap = self.send(b, **self.frame, reverse_shot=dict(id=2, dx=1, dy=0))
        self.assertEqual(len(snap[bid]["reverse_shots"]), 1)

    def test_requeue_after_server_already_removed_player(self):
        pid, client = self.connect()
        self.assertTrue(self.send(client, type="lobby_join", mode=MODE)["accepted"])
        with Server.player_lock:
            Server.lobby.finish_match(MODE)
        self.assertEqual(self.send(client, type="lobby_leave")["type"], "lobby_left")
        status = self.send(client, type="lobby_join", mode=MODE)
        self.assertTrue(status["accepted"])
        self.assertEqual(status["player_id"], pid)
        self.assertFalse(status["confirmed"])

    def test_requeue_waits_for_last_player_to_receive_result(self):
        (aid, a), (bid, b) = self.start_panel(2)
        with Server.player_lock:
            Server.lobby.started_at[MODE] = time.monotonic() - Server.DEATHMATCH_DURATION_MS / 1000 - 1
        self.send(a, **self.frame)
        self.assertEqual(self.send(a, type="lobby_leave")["type"], "match_result_complete")
        waiting = self.send(a, type="lobby_join", mode=MODE)
        self.assertFalse(waiting["accepted"])
        self.assertFalse(waiting.get("started"))
        self.send(b, **self.frame)
        self.assertTrue(self.send(a, type="lobby_join", mode=MODE)["accepted"])

    def test_round_ends_and_same_connections_start_fresh(self):
        (aid, a), (bid, b) = self.start_panel(2)
        self.change([bid], damage=0, speed=0, skills=False, hud=False)
        with Server.player_lock:
            Server.lobby.started_at[MODE] = time.monotonic() - Server.DEATHMATCH_DURATION_MS / 1000 - 1
        self.assertFalse(self.send(a, **self.frame)[aid]["control"]["panel_open"])
        self.assertTrue(self.send(b, **self.frame)[bid]["control"]["skills"])
        for client in (a, b):
            self.assertTrue(self.send(client, type="lobby_join", mode=MODE)["accepted"])
        for client in (a, b):
            self.assertTrue(self.send(client, type="lobby_ready", ready=True)["accepted"])
        with Server.player_lock:
            Server.lobby.start_at[MODE] = time.monotonic() - 1
            self.assertTrue(Server.lobby.status(aid)["started"])
        current = self.send(b, **self.frame)[bid]["control"]
        self.assertEqual(current, dict(admin=False, damage=1, speed=1, hud=True, skills=True))
        self.assertEqual(self.send(a, type="admin", seq=4, action="cast")["result"], "cast")

    def test_reverse_shot_two_clients(self):
        (aid, a), (bid, b) = self.connect(), self.connect()
        for client in (a, b):
            self.assertTrue(self.send(client, type="lobby_join", mode=MODE)["accepted"])
        for client in (a, b):
            self.assertTrue(self.send(client, type="lobby_ready", ready=True)["accepted"])
        with Server.player_lock:
            Server.lobby.start_at[MODE] = time.monotonic() - 1
            self.assertTrue(Server.lobby.status(aid)["started"])
        shooter = dict(posX=124, posY=124, hp=100, angle=0)
        target = dict(posX=360, posY=124, hp=100, angle=37)
        self.send(a, **shooter)
        self.send(b, **target)
        self.prepare_lane(MODE, {aid: 124, bid: 360})
        shot = dict(id=1, dx=1, dy=0, target_id=aid, duration=9999)
        launch = self.send(a, **shooter, reverse_shot=shot)
        self.assertEqual(len(launch[aid]["reverse_shots"]), 1)
        self.assertTrue(24000 < launch[aid]["reverse_cooldown_ms"] <= 25000)
        self.assertNotIn("REVERSE_MOVEMENT", launch[bid].get("status_effects", {}))
        time.sleep(0.36)
        hit = self.send(b, **target)
        self.assertFalse(hit[bid]["reverse_shots"])
        self.assertNotIn("REVERSE_MOVEMENT", hit[aid].get("status_effects", {}))
        remaining = hit[bid]["status_effects"]["REVERSE_MOVEMENT"]
        self.assertTrue(0 < remaining <= 5000)
        time.sleep(0.025)
        moved = self.send(b, **dict(target, posX=365), move_input=[1, 0])
        self.assertLess(moved[bid]["posX"], 360)
        self.assertEqual(moved[bid]["angle"], 37)
        self.assertLess(moved[bid]["status_effects"]["REVERSE_MOVEMENT"], remaining)
        again = self.send(a, **shooter, reverse_shot=dict(shot, id=2))
        self.assertFalse(again[aid]["reverse_shots"])
        self.assertIn("REVERSE_MOVEMENT", again[bid]["status_effects"])
        with Server.player_lock:
            Server.players[bid].update(hp=0, deathmatch_respawn_at=time.monotonic() - 1)
        respawn = self.send(b, **dict(target, hp=0))
        self.assertGreater(respawn[bid]["hp"], 0)
        self.assertNotIn("REVERSE_MOVEMENT", respawn[bid].get("status_effects", {}))

    def test_team_match_and_revoke(self):
        mode = GAME_MODE_FLAGDOWN
        (aid, a), (bid, b), (cid, c) = [self.connect() for _ in range(3)]
        for client, team in ((a, 0), (b, 0), (c, 1)):
            self.assertTrue(self.send(client, type="lobby_join", mode=mode)["accepted"])
            self.assertTrue(self.send(client, type="lobby_team", team_id=team)["accepted"])
        for client in (a, b, c):
            self.assertTrue(self.send(client, type="lobby_ready", ready=True)["accepted"])
        with Server.player_lock:
            Server.lobby.start_at[mode] = time.monotonic() - 1
            self.assertTrue(Server.lobby.status(aid)["started"])
            Server.lobby.started_at[mode] -= 300
        pick = dict(type="spectator_snapshot", flagdown_pick_ready=True,
                    skill_loadout=dict(zip("QET", FLAGDOWN_SKILL_NAMES)))
        for pid, client in ((aid, a), (bid, b), (cid, c)):
            view = self.send(client, **pick)[pid]
            self.assertEqual(view["flagdown_phase"], "active" if pid == cid else "pick")
            self.assertEqual(view["flagdown_round_wins"], {0: 0, 1: 0})
            self.assertIn("control", view)
        frame = dict(angle=0, posX=300, posY=300, hp=100)
        self.send(a, type="admin", seq=1, action="login", code=self.code)
        self.assertEqual(self.send(a, type="admin", seq=2, action="cast")["result"], "cast")
        roster = self.send(a, **frame)[aid]["control"]["targets"]
        self.assertCountEqual([t["id"] for t in roster], [aid, bid, cid])
        self.assertEqual(self.send(a, type="admin", seq=3, action="apply",
                                   targets=[cid, bid], changes={"speed": 50})["result"], "applied")
        for pid, client in ((bid, b), (cid, c)):
            self.assertEqual(self.send(client, **frame)[pid]["control"]["speed"], 0.5)
        self.assertEqual(self.send(a, type="admin", seq=4, action="apply",
                                   targets=[cid], changes={"speed": 30, "hud": False})["result"], "applied")
        self.assertTrue(self.send(b, **frame)[bid]["control"]["hud"])
        self.assertFalse(self.send(c, **frame)[cid]["control"]["hud"])
        self.prepare_lane(mode, {aid: 124, bid: 220, cid: 360})
        self.send(a, **dict(frame, posX=124, posY=124), reverse_shot=dict(id=1, dx=1, dy=0))
        time.sleep(0.36)
        target = dict(frame, posX=360, posY=124)
        hit = self.send(c, **target)
        for pid in (aid, bid):
            self.assertNotIn("REVERSE_MOVEMENT", hit[pid].get("status_effects", {}))
        self.assertIn("REVERSE_MOVEMENT", hit[cid]["status_effects"])
        self.assertEqual(hit[cid]["control"]["speed"], 0.30)
        self.assertEqual(self.send(a, type="admin", seq=5, action="revoke")["result"], "revoked")
        self.assertEqual(self.send(b, **frame)[bid]["control"]["speed"], 1)
        after = self.send(c, **target)[cid]
        self.assertTrue(after["control"]["hud"])
        self.assertIn("REVERSE_MOVEMENT", after["status_effects"])
        with Server.player_lock:
            Server.match_events[mode]["reverse"].until[cid] = time.monotonic() - 1
        time.sleep(0.025)  # Allow one movement interval even on coarse Windows clocks.
        expired = self.send(c, **target, move_input=[1, 0])[cid]
        self.assertNotIn("REVERSE_MOVEMENT", expired.get("status_effects", {}))
        self.assertGreater(expired["posX"], 360)
        self.assertFalse(self.send(a, **frame)[aid]["control"]["admin"])

        with Server.player_lock:
            events = Server.match_events[mode]
            events["flagdown_progress"] = {0: 100, 1: 0}
        result = self.send(a, **frame)[aid]
        self.assertEqual(result["flagdown_phase"], "result")
        self.assertEqual(result["flagdown_round_result"]["progress"][0], 100)
        for client in (a, b, c):
            self.send(client, type="spectator_snapshot", flagdown_continue=True)
        first_round_skills = set(FLAGDOWN_SKILL_NAMES[:3])
        for client, own_id in ((a, aid), (b, bid), (c, cid)):
            rejected = self.send(client, **pick)
            self.assertEqual(
                set(rejected[own_id]["flagdown_banned_skills"]),
                first_round_skills,
            )
        with Server.player_lock:
            series = events["flagdown_series"]
            self.assertEqual(series["phase"], "pick")
            self.assertTrue(
                all(not loadout for loadout in series["skill_loadouts"].values())
            )
        next_pick = dict(
            type="spectator_snapshot",
            flagdown_pick_ready=True,
            skill_loadout=dict(zip("QET", FLAGDOWN_SKILL_NAMES[3:6])),
        )
        for client in (a, b, c):
            self.send(client, **next_pick)
        with Server.player_lock:
            series = events["flagdown_series"]
            self.assertEqual(series["phase"], "reveal")
            for player_id in (aid, bid, cid):
                self.assertTrue(
                    first_round_skills.isdisjoint(
                        series["skill_loadouts"][player_id].values()
                    )
                )
            series["pick_reveal_started_at"] -= 4
        second = self.send(a, type="spectator_snapshot")[aid]
        self.assertEqual(second["flagdown_phase"], "active")
        self.assertEqual(second["flagdown_round_number"], 2)
        self.assertEqual(second["flagdown_round_wins"], {0: 1, 1: 0})
        self.assertEqual(second["reverse_cooldown_ms"], 0)
        with Server.player_lock:
            events["flagdown_progress"] = {0: 0, 1: 100}
        self.assertEqual(self.send(a, **frame)[aid]["flagdown_phase"], "result")
        with Server.player_lock:
            second_round_skills = set(FLAGDOWN_SKILL_NAMES[3:6])
            for player_id in (aid, bid, cid):
                self.assertTrue(
                    (first_round_skills | second_round_skills).issubset(
                        events["flagdown_series"]["banned_skills"][player_id]
                    )
                )
        for client, thread in zip((b, c), self.threads[1:]):
            client.close()
            thread.join(3)
        last = self.send(a, type="spectator_snapshot")[aid]
        self.assertEqual(last["winner_ids"], [aid])
        # The handler finishes cleanup after sending the result. Wait for its next reply.
        self.assertEqual(self.send(a, type="lobby_leave")["type"], "lobby_left")
        self.assertFalse(Server.lobby.started[mode])

    def test_session_skill_and_disconnect(self):
        aid, a = self.connect()
        bid, b = self.connect()
        for client in (a, b):
            status = self.send(client, type="lobby_join", mode=MODE)
            self.assertTrue(status["accepted"])
        for client in (a, b):
            self.assertTrue(self.send(client, type="lobby_ready", ready=True)["accepted"])
        with Server.player_lock:
            Server.lobby.start_at[MODE] = time.monotonic() - 1
            self.assertTrue(Server.lobby.status(aid)["started"])
        frame = dict(angle=0, posX=300, posY=300, hp=100)
        self.assertFalse(self.send(b, **frame)[bid]["control"]["admin"])
        self.assertEqual(self.send(a, type="admin", seq=1, action="login", code="bad")["result"], "failed")
        self.assertEqual(self.send(a, type="admin", seq=2, action="login", code=self.code)["result"], "authenticated")
        self.assertEqual(self.send(b, type="admin", seq=1, action="cast",
                                   player_id=aid, is_admin=True)["result"], "denied")
        cast = dict(type="admin", action="cast", seq=3, duration=9999, target=aid)
        self.assertEqual(self.send(a, **cast)["result"], "cast")
        self.assertEqual(self.send(a, **cast)["result"], "duplicate")
        self.assertEqual(self.send(a, type="admin", seq=4, action="close")["result"], "closed")
        self.assertEqual(self.send(a, **dict(cast, seq=5))["result"], "cast")
        self.assertEqual(self.send(b, type="admin", seq=2, action="apply", targets=[aid],
                                   changes={"hud": False}, is_admin=True)["result"], "denied")
        self.assertEqual(self.send(a, type="admin", seq=6, action="apply", targets=[bid],
                                   changes={"speed": 0, "hud": False})["result"], "applied")
        self.assertEqual(self.send(a, type="admin", seq=7, action="close")["result"], "closed")
        snap = self.send(b, **frame)
        self.assertNotIn("control", snap[aid])
        self.assertEqual(snap[bid]["control"]["speed"], 0)
        self.assertFalse(snap[bid]["control"]["hud"])
        self.assertTrue(snap[bid]["position_rejected"])
        self.assertTrue(self.send(a, **frame)[aid]["control"]["admin"])
        a.close()
        self.threads[0].join(3)
        self.assertNotIn(aid, Server.players)
        self.assertTrue(Server.match_events[MODE]["control"].settings(bid)["hud"])
        _, c = self.connect()
        self.assertEqual(self.send(c, **cast)["result"], "denied")
        for seq in range(4, 7):
            self.assertEqual(self.send(c, type="admin", seq=seq, action="login", code="bad")["result"], "failed")
        self.assertEqual(self.send(c, type="admin", seq=7, action="login", code=self.code)["result"], "limited")
