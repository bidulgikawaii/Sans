"""Exercise the deployment boundary, actual game listener and Pygame admin input."""

import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import pygame

import SetupLAN
from AdminAuth import encode_code
from AdminPanel import AdminPanel, BUTTONS, MANAGE_BUTTONS, MANAGE_ROWS, TOGGLES
from NetworkConfig import read_online_profile
from NetworkProtocol import dumps, loads


ROOT = Path(__file__).resolve().parents[1]
OPENSSL = shutil.which("openssl") or Path("C:/Program Files/Git/usr/bin/openssl.exe")


def exchange(client, **packet):
    client.sendall(dumps(packet))
    return loads(client.recv(4096))


class OnlineTests(unittest.TestCase):
    def test_profile_rejects_private_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "network.online.json")
            for field in ({"scrypt": ""}, {"ca_pem": "-----BEGIN PRIVATE KEY-----"}):
                path.write_text(json.dumps(dict(host="localhost", port=5555, **field)))
                with self.assertRaises(ValueError):
                    read_online_profile(path)

    @unittest.skipUnless(Path(OPENSSL).is_file(), "OpenSSL CLI required")
    def test_public_client_profile_and_private_server(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        server, client = root / "server", root / "client"
        server.mkdir()
        client.mkdir()
        for source in ROOT.glob("*.py"):
            shutil.copy(source, server)
        for name in ("NetworkConfig", "NetworkClient", "NetworkProtocol", "Config"):
            shutil.copy(ROOT / f"{name}.py", client)
        host = os.getenv("SANS_TEST_IP", "127.0.0.1")
        with socket.socket() as probe:
            probe.bind((host, 0))
            port = probe.getsockname()[1]
        profile = server / "network.online.json"
        with patch.multiple(SetupLAN, ONLINE_FILE=profile, SERVER_TLS_DIR=server / "Sans" / "ServerTLS"):
            SetupLAN.setup_lan(host, port)
        shutil.copy(profile, client)
        # A server-only local development profile must not override online TLS.
        (server / "network.local.json").write_text(json.dumps({
            "tls_dir": "unused", "port": 1, "leaderboard_port": 0,
        }))
        code = secrets.token_hex(12)
        elevated = secrets.token_hex(12)
        (server / "admin.private.json").write_text(json.dumps({
            "scrypt": encode_code(code), "super_scrypt": encode_code(elevated),
        }))
        env = {k: v for k, v in os.environ.items() if not k.startswith("SANS_")}
        process = subprocess.Popen([
            sys.executable, "-B", "-u", "-c",
            "import sys; sys.path.insert(0,sys.argv[1]); import Server; Server.main()", str(server),
        ], cwd=root, env=dict(env, LOCALAPPDATA=str(server)), stdout=subprocess.PIPE)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait, 5)
        self.addCleanup(process.terminate)
        for line in process.stdout:
            if b"TLS=True" in line:
                break
        else:
            self.fail("Server did not start with TLS")

        # Import from an installation containing no server credentials or local settings.
        with patch.dict(os.environ, env, clear=True), patch.dict(sys.modules), \
                patch.object(sys, "path", [str(client), *sys.path]):
            for name in ("NetworkConfig", "Config", "NetworkClient"):
                sys.modules.pop(name, None)
            import NetworkClient as net
            self.assertEqual(Path(net.__file__).parent, client)
            self.assertIsNone(net.LOCAL_TLS_DIR)
            first = net.network.client
            self.addCleanup(first.close)
            self.assertTrue(first.secure and net.network.init_data["admin_available"])
            second = net.connect_to_server(allow_offline=False)
            self.addCleanup(second.close)
            init = loads(second.recv(1024))
            self.assertTrue(second.secure and init["admin_available"])
            clients = {net.network.player_id: first, init["init_id"]: second}
            join = dict(type="lobby_join", mode="deathmatch")
            for conn in clients.values():
                self.assertTrue(exchange(conn, **join)["accepted"])
            for conn in clients.values():
                status = exchange(conn, type="lobby_ready", ready=True)
                self.assertTrue(status["accepted"])
            time.sleep(status["countdown_ms"] / 1000 + 0.1)
            status = exchange(first, **join)
            self.assertTrue(status["started"])
            owner = status["host_id"]
            guest, = clients.keys() - {owner}
            guest_panel = self.check_panel(clients, guest, owner, code)
            owner_panel = self.check_panel(clients, owner, guest, code)
            self.check_management(clients, guest, guest_panel, owner, owner_panel, code, elevated)

            # The same computer and IP on a fresh socket have no permission.
            self.assertTrue(net.reconnect_to_server())
            self.addCleanup(net.network.client.close)
            self.assertNotIn(net.network.player_id, clients)
            reply = exchange(net.network.client, type="admin", action="cast", seq=1)
            self.assertEqual(reply["result"], "denied")
            with patch.dict(net.ONLINE_PROFILE):
                del net.ONLINE_PROFILE["ca_pem"]
                with self.assertRaises(ssl.SSLCertVerificationError):
                    net.connect_to_server(allow_offline=False)

    def check_panel(self, clients, actor, target, code):
        panel = AdminPanel()
        frame = dict(posX=124, posY=124, hp=100, angle=0)

        def event(kind, **fields):
            self.assertTrue(panel.handle(pygame.event.Event(kind, **fields), True))

        def sync():
            panel.exchange(clients[actor])
            snapshot = exchange(clients[actor], **frame)
            self.assertNotIn("control", snapshot[target])
            panel.sync(snapshot[actor], pygame.time.get_ticks())

        sync()
        self.assertFalse(panel.admin)
        event(pygame.KEYDOWN, key=pygame.K_F12, mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT)
        event(pygame.TEXTINPUT, text=code)
        event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0)
        sync()
        self.assertTrue(panel.admin)
        event(pygame.KEYDOWN, key=pygame.K_F9, mod=pygame.KMOD_CTRL)
        sync()
        self.assertTrue(panel.panel_open)
        self.assertEqual(set(panel.targets), {actor, target})
        for button in (BUTTONS["all"], TOGGLES["hud"], BUTTONS["apply"]):
            event(pygame.MOUSEBUTTONDOWN, button=1, pos=button.center)
        sync()
        state = exchange(clients[target], **frame)[target]["control"]
        self.assertFalse(state["admin"] or state["hud"])
        event(pygame.KEYDOWN, key=pygame.K_F11, mod=pygame.KMOD_CTRL)
        sync()
        self.assertFalse(panel.admin or panel.panel_open)
        self.assertTrue(exchange(clients[target], **frame)[target]["control"]["hud"])
        return panel

    def check_management(self, clients, pid, panel, target, other, code, elevated):
        def sync(actor, editor):
            editor.exchange(clients[actor])
            snapshot = exchange(clients[actor], posX=124, posY=124, hp=100, angle=0)
            editor.sync(snapshot[actor], pygame.time.get_ticks())

        def key(editor, keycode, mod=pygame.KMOD_CTRL):
            self.assertTrue(editor.handle(pygame.event.Event(pygame.KEYDOWN, key=keycode, mod=mod), True))

        def click(rect):
            event = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=rect.center)
            self.assertTrue(panel.handle(event, True))
            sync(pid, panel)

        for actor, editor, value in ((target, other, code), (pid, panel, code), (pid, panel, elevated)):
            key(editor, pygame.K_F12, pygame.KMOD_CTRL | pygame.KMOD_SHIFT)
            self.assertTrue(editor.open)
            editor.handle(pygame.event.Event(pygame.TEXTINPUT, text=value), True)
            key(editor, pygame.K_RETURN, 0)
            sync(actor, editor)
            self.assertEqual(editor.super_admin, value == elevated)
        key(other, pygame.K_F9)
        sync(target, other)
        self.assertTrue(other.panel_open)
        sync(pid, panel)
        key(panel, pygame.K_F9)
        sync(pid, panel)
        self.assertEqual(panel.notice, "다른 관리자가 관리자 기능 사용 권한을 보유하고 있습니다.")
        key(panel, pygame.K_F8)
        self.assertTrue(panel.manage_open)
        click(MANAGE_ROWS[list(panel.members).index(target)])
        self.assertTrue(panel.members[target]["owns_panel"])
        click(MANAGE_BUTTONS["set_global"])
        sync(target, other)
        self.assertFalse(panel.enabled or other.panel_open or other.owns_panel)
        self.assertTrue(panel.manage_open and other.admin)
        click(MANAGE_BUTTONS["clear_all"])
        self.assertIn("초기화", panel.notice)
        click(MANAGE_BUTTONS["set_global"])
        click(MANAGE_BUTTONS["grant"])
        sync(target, other)
        self.assertTrue(panel.enabled and other.owns_panel)
        click(MANAGE_BUTTONS["set_enabled"])
        sync(target, other)
        self.assertTrue(other.suspended)
        self.assertFalse(other.owns_panel)
        click(MANAGE_BUTTONS["set_enabled"])
        click(MANAGE_BUTTONS["grant"])
        sync(target, other)
        self.assertTrue(other.owns_panel and not other.suspended)
        click(MANAGE_BUTTONS["withdraw"])
        self.assertTrue(panel.members[target]["needs_grant"])
        click(MANAGE_BUTTONS["close"])
        self.assertFalse(panel.manage_open)
