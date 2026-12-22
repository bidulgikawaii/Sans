"""Exercise server facts, durable registration, UI and the live multiplayer path."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import socket
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

import pygame

import Server
from Achievements import BY_ID, CATALOG
from AchievementServer import AchievementStore, MatchAchievements
from AchievementView import AchievementView, device_id, profile_for
from Config import GAME_MODE_DEATHMATCH as DM, GAME_MODE_FLAGDOWN as FD, GAME_MODE_DEBUG
from FlagdownRounds import (begin_next_flagdown_pick, new_flagdown_series,
                            resolve_flagdown_round, start_next_flagdown_round)
from FontAssets import get_game_font
from LeaderboardAPI import LeaderboardHTTPServer
from LeaderboardClient import LeaderboardApp, fetch_leaderboard, parse_leaderboard_snapshot
from Lobby import LobbyState
from MainScreen import MainScreenRenderer
from NetworkProtocol import FramedSocket, dumps, load_game_response, loads


def by_id(snapshot):
    return {item["id"]: item for item in snapshot["achievements"]}


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "records.sqlite3"
        self.store = AchievementStore(self.path)
        self.addCleanup(lambda: self.store.close())
        self.match = MatchAchievements(self.store)
        self.a, self.b = uuid.uuid4().hex, uuid.uuid4().hex
        self.match.join("a", self.a, "바다")
        self.match.join("b", self.b, "하늘")

    def earned(self, key):
        self.store.flush()
        return set(self.store.snapshot(key)["earned"])

    def test_first_counts_repeat_restart_and_reconnect(self):
        self.assertEqual(len(BY_ID), len(CATALOG))
        self.assertTrue(10 <= len(CATALOG) <= 15)
        self.assertIsNone(by_id(self.store.snapshot())["kill"]["first"])
        self.match.kill("a", "b", 120, 1)
        self.assertFalse(self.store.snapshot(self.a)["earned"])
        self.assertEqual(self.earned(self.a), {"kill"})
        self.store.close()
        self.store = AchievementStore(self.path)
        match = MatchAchievements(self.store)
        match.join("new", self.a, "다시 접속")
        match.join("b", self.b, "하늘")
        match.award("new", "kill")
        match.award("b", "kill")
        self.assertEqual(self.earned(self.a), {"kill"})
        self.assertEqual(self.earned(self.b), {"kill"})
        row = by_id(self.store.snapshot())["kill"]
        self.assertEqual((row["first"], row["count"]), ("바다", 2))
        self.assertFalse(match.members["new"].notices)
        self.assertEqual(match.members["b"].notices, ["kill"])
        self.assertNotIn("achievements", self.store.snapshot(self.b, revision=2))

    def test_concurrent_order_matches_database_and_duplicate_attempts(self):
        n = 12
        for i in range(n):
            self.match.join(i, uuid.uuid4().hex, f"도전자{i}")
        barrier = threading.Barrier(n)

        def unlock(i):
            barrier.wait(timeout=5)
            for _ in range(10):
                self.match.award(i, "supply")
                self.store.flush()

        with ThreadPoolExecutor(n) as pool:
            list(pool.map(unlock, range(n)))
        with sqlite3.connect(self.path) as db:
            saved = db.execute("SELECT nickname FROM unlocks ORDER BY seq").fetchall()
        db.close()
        self.assertEqual(len(saved), n)
        row = by_id(self.store.snapshot())["supply"]
        self.assertEqual((row["first"], row["count"]), (saved[0][0], n))
        self.assertTrue(all(self.match.members[i].notices == ["supply"] for i in range(n)))

    def test_locked_database_never_announces_before_commit_and_retries_in_order(self):
        other = sqlite3.connect(self.path)
        self.addCleanup(other.close)
        other.execute("BEGIN EXCLUSIVE")
        self.match.award("b", "supply")
        self.store.flush()
        self.assertFalse(self.store.snapshot()["saving"])
        self.assertFalse(self.match.members["b"].notices)
        self.assertEqual(by_id(self.store.snapshot())["supply"]["count"], 0)
        self.match.award("a", "supply")
        other.rollback()
        with patch("AchievementServer.time.monotonic", return_value=time.monotonic() + 6):
            self.store.flush()
        row = by_id(self.store.snapshot())["supply"]
        self.assertEqual((row["first"], row["count"]), ("하늘", 2))

    def test_private_device_and_same_name_across_relaunch(self):
        path = self.root / "device"
        namespace = device_id(path)
        device_id.cache_clear()
        self.assertEqual(device_id(path), namespace)
        self.assertNotEqual(device_id(self.root / "other"), namespace)
        with patch("AchievementView.device_id", return_value=namespace):
            self.assertEqual(profile_for("  별  "), profile_for("별"))
            self.assertNotEqual(profile_for("별"), profile_for("달"))
        self.assertIsNone(device_id(self.root))
        self.match.join("c", "invalid", "익명")
        self.match.award("c", "hit")
        self.assertEqual(self.store.snapshot()["revision"], 0)

    def test_skill_shield_and_enemy_checks(self):
        event = dict(attacker_id="a", target_id="b", damage=0, shield_damage=0, stun_ms=0)
        self.match.damage(event, "지뢰", 100)
        self.match.damage(dict(event, target_id="a", damage=150), "폭탄받아라!", 0)
        self.assertEqual(self.earned(self.a), set())
        self.match.damage(dict(event, shield_damage=10), "지뢰", 100)
        self.match.damage(dict(event, damage=10, stun_ms=500), None, 0)
        self.assertEqual(self.earned(self.a), {"hit", "blast"})
        self.assertEqual(self.earned(self.b), {"shield"})
        self.match.damage(dict(event, damage=10, stun_ms=500), None, 1)
        self.assertIn("stun", self.earned(self.a))

    def test_kill_windows_deaths_and_round_reset(self):
        match = self.match
        match.kill("b", "a", 100, 0)
        match.kill("a", "b", 30, 1)
        match.kill("a", "b", 31, 13)
        match.kill("a", "b", 31, 18)
        self.assertEqual(self.earned(self.a), {"kill", "revenge", "clutch", "double", "streak"})
        match.kill("b", "b", 0, 20)
        match.kill("b", "a", 31, 21)
        match.flagdown_end({"round_results": [{"winner_team": None}]}, {"a": 0, "b": 1})
        match.kill("b", "a", 31, 22)
        match.kill("b", "a", 31, 34.01)
        self.assertEqual(self.earned(self.b), {"kill"})

    def test_real_round_resolution_draw_shutout_and_set(self):
        series = new_flagdown_series(0, ("a", "b"))
        for index, scores in enumerate(((0, 0), (50, 0), (75, 40))):
            if index:
                self.assertTrue(begin_next_flagdown_pick(series))
            self.assertTrue(start_next_flagdown_round(series, index * 300))
            resolve_flagdown_round(series, dict(enumerate(scores)), index * 300 + 210)
            self.match.flagdown_end(series, {"a": 0, "b": 1})
            self.assertEqual(self.earned(self.b), set())
            expected = (set(), {"round", "shutout"}, {"round", "shutout", "set"})
            self.assertEqual(self.earned(self.a), expected[index])

    def test_time_limit_ties_and_empty_scores(self):
        self.match.deathmatch_end(["a", "b"], {"a": 0, "b": 0})
        self.match.deathmatch_end(["a"], {"a": 10})
        self.assertFalse(self.earned(self.a))
        self.match.deathmatch_end(["a", "b"], {"a": 1, "b": 1})
        self.assertEqual(self.earned(self.a), {"top"})
        self.assertEqual(self.earned(self.b), {"top"})


def connect_player():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        client = FramedSocket(socket.create_connection(listener.getsockname(), timeout=12))
        server, _ = listener.accept()
    Server.update_player_count(1)
    handler = threading.Thread(target=Server.handle_client, args=(server, Server.generate_player_id()),
                               daemon=True)
    handler.start()
    return client, handler, loads(client.recv(4096))


def exchange(client, **data):
    client.sendall(dumps(data))
    return load_game_response(client.recv(4096))


class MultiplayerTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = AchievementStore(root / "test.sqlite3")
        self.addCleanup(self.store.close)
        self.enterContext(patch.multiple(
            Server, achievement_store=self.store, players={}, lobby=LobbyState(), tls_context=None,
            match_events={}, completed_match_winner_ids={}, result_pending_player_ids={},
            cancelled_match_notices={}, player_count=0, admin_access=Server.AdminAccess(),
        ))
        for mode in (DM, FD, GAME_MODE_DEBUG):
            Server.reset_match_events(mode)

    def connect(self):
        client, thread, init = connect_player()
        self.addCleanup(thread.join, 5)
        self.addCleanup(client.close)
        self.assertTrue(init["achievements"])
        return client, init["init_id"]

    def start(self, mode):
        a, self.aid = self.connect()
        b, self.bid = self.connect()
        self.key1, self.key2 = uuid.uuid4().hex, uuid.uuid4().hex
        for i, (client, key) in enumerate(((a, self.key1), (b, self.key2))):
            self.assertTrue(exchange(client, type="lobby_join", name=("감자", "고구마")[i],
                                     mode=mode, achievement_profile=key)["accepted"])
            if mode == FD:
                self.assertTrue(exchange(client, type="lobby_team", team_id=i)["accepted"])
        for client in (a, b):
            self.assertTrue(exchange(client, type="lobby_ready", ready=True)["accepted"])
        with Server.player_lock:
            Server.lobby.start_at[mode] = time.monotonic() - 1
            self.assertTrue(Server.lobby.status(self.aid)["started"])
        self.frame = dict(posX=128, posY=128, hp=150, angle=0, shared_snapshot=True)
        return a, b

    def test_match_toast_privacy_reconnect_http_and_final_packet(self):
        a, b = self.start(DM)
        ignored = exchange(a, **self.frame, achievement_unlocks=["top"], kill_count=500,
                           hit_events=[dict(target_id=self.bid, skill_source="지뢰")])
        self.assertNotIn("achievement_unlocks", ignored[self.aid])
        self.assertEqual(self.store.snapshot()["revision"], 0)
        exchange(b, **self.frame, shield_token=1)
        event = dict(target_id=self.bid, weapon_id="sniper")
        shot = exchange(a, **self.frame, hit_events=[event])
        self.assertEqual(shot[self.aid]["achievement_unlocks"], ["hit"])
        self.assertNotIn("achievement_unlocks", shot[self.bid])
        self.assertNotIn(self.key1, str(shot))
        victim = exchange(b, type="spectator_snapshot")
        self.assertEqual(victim[self.bid]["achievement_unlocks"], ["shield"])
        self.assertNotIn("achievement_unlocks", exchange(b, **self.frame)[self.bid])
        fatal = exchange(a, **self.frame, hit_events=[event, event])
        self.assertEqual(fatal[self.aid]["achievement_unlocks"], ["kill"])
        self.assertEqual(fatal[self.bid]["hp"], 0)
        self.assertEqual(fatal[self.aid]["kill_scores"][self.aid], 1)

        api = LeaderboardHTTPServer(("127.0.0.1", 0), None, Server.get_leaderboard_snapshot)
        thread = threading.Thread(target=api.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(api.server_close)
        self.addCleanup(api.shutdown)
        address = f"127.0.0.1:{api.server_port}"
        modes = fetch_leaderboard(address)
        self.assertEqual(modes[0][2][0], ("1", "감자", "1"))
        self.assertIn(("첫 처치", "감자", "1"), modes[-1][2])
        self.assertNotIn(self.key1, str(Server.get_leaderboard_snapshot()))
        with Server.player_lock:
            Server.lobby.started_at[DM] -= 200
        victory = exchange(a, **self.frame)
        self.assertEqual(victory[self.aid]["winner_ids"], [self.aid])
        self.assertEqual(victory[self.aid]["achievement_unlocks"], ["top"])
        exchange(b, **self.frame)
        a.close()
        new, pid = self.connect()
        self.assertNotEqual(pid, self.aid)
        profile = exchange(new, type="achievements", profile=self.key1, earned=["streak"])
        self.assertEqual(set(profile["earned"]), {"hit", "kill", "top"})
        other = exchange(b, type="achievements", profile=self.key2)
        self.assertEqual(other["earned"], ["shield"])
        self.assertEqual(other["achievements"], profile["achievements"])
        self.assertEqual([m[0] for m in fetch_leaderboard(address)], ["achievements"])

    def test_flagdown_real_round_and_series_snapshots(self):
        a, b = self.start(FD)
        exchange(a, type="spectator_snapshot")
        events = Server.match_events[FD]
        series = events["flagdown_series"]
        for i in range(2):
            with Server.player_lock:
                if i:
                    self.assertTrue(begin_next_flagdown_pick(series))
                self.assertTrue(Server.reset_flagdown_round(events, series, time.monotonic()))
                events["flagdown_progress"][0] = 100
            won = exchange(a, **self.frame)[self.aid]
            self.assertEqual(set(won["achievement_unlocks"]), {"round", "shutout"} if not i else {"set"})
            self.assertNotIn("achievement_unlocks", exchange(b, type="spectator_snapshot")[self.bid])
        self.assertEqual(won["winner_ids"], [self.aid])

    def test_lobby_practice_friendly_fire_and_finished_matches_excluded(self):
        events = Server.match_events[FD]
        for mode in (FD, GAME_MODE_DEBUG):
            Server.lobby.started[mode] = True
            Server.lobby.match_player_ids[mode] = {"a", "b"}
        Server.players.update(a={"hp": 100}, b={"hp": 100})
        for pid in ("a", "b"):
            Server.lobby.modes[pid] = FD
            Server.lobby.team_assignments[pid] = 0
        events["flagdown_series"] = new_flagdown_series(1)
        self.assertFalse(Server._achievement_combat(events, FD, "a", "b", 1))
        start_next_flagdown_round(events["flagdown_series"], 1)
        self.assertFalse(Server._achievement_combat(events, FD, "a", "b", 1))
        self.assertFalse(Server._achievement_combat(Server.match_events[GAME_MODE_DEBUG],
                                                    GAME_MODE_DEBUG, "a", "b", 1))
        Server.lobby.team_assignments["b"] = 1
        self.assertTrue(Server._achievement_combat(events, FD, "a", "b", 1))
        Server.completed_match_winner_ids[FD] = ["a"]
        self.assertFalse(Server._achievement_combat(events, FD, "a", "b", 1))

    def test_menu_incremental_fetch_and_confirmed_supply_and_skills(self):
        a, b = self.start(DM)
        view = AchievementView()
        view.open("감자")
        network = SimpleNamespace(client=a, init_data={"achievements": True})

        def refresh(now):
            with patch("AchievementView.profile_for", return_value=self.key1):
                view.update(network, self.fail, False, now)
                view.worker.join(3)
                self.assertFalse(view.busy)
                view.update(network, self.fail, False, now + 1)

        refresh(1)
        self.assertEqual(view.revision, 0)
        shot = dict(weapon_id="pistol", x=120, y=120, angle=0, stun_ms=1, client_bullet_token=77)
        exchange(a, **self.frame, bullets=[shot], bomb_launches=[dict(skill="폭탄받아라!", id=9)])
        with Server.player_lock:
            player = Server.players[self.aid]
            now = time.monotonic()
            Server.match_events[DM]["supply_drops"][11] = dict(
                id=11, type="skill", x=player["posX"] + 36, y=player["posY"] + 36,
                warning_until=now - 1, expires_at=now + 30, warning_duration_ms=0,
            )
        received = exchange(a, **self.frame, supply_collect_ids=[11, 11],
                            hit_events=[dict(target_id=self.bid, client_bullet_token=77),
                                        dict(target_id=self.bid, skill_source="폭탄받아라!", bomb_id=9)])
        self.assertEqual(set(received[self.aid]["achievement_unlocks"]), {"hit", "supply", "blast", "stun"})
        self.assertNotIn("achievement_unlocks", exchange(b, **self.frame)[self.bid])
        refresh(3100)
        self.assertEqual(view.earned, {"hit", "supply", "blast", "stun"})
        old_stats = view.stats
        refresh(6200)
        self.assertIs(view.stats, old_stats)


class ScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict("os.environ", SDL_VIDEODRIVER="dummy"):
            cls.app = LeaderboardApp()

    @classmethod
    def tearDownClass(cls):
        pygame.display.quit()

    def setUp(self):
        self.records = [
            dict(id=item.id, name=item.name, first="별" * 16 if i else None, count=i)
            for i, item in enumerate(CATALOG)
        ]

    def test_menu_button_cached_page_offline_and_notice_expiry(self):
        for size in ((1920, 1080), (1280, 720)):
            surface = pygame.Surface(size)
            renderer = MainScreenRenderer(surface, {
                "MainProfile": pygame.Surface((520, 146)), "TeamMutant": pygame.Surface((50, 50))
            }, get_game_font(30), size)
            buttons = renderer.draw_main()
            button = buttons.pop("achievements")
            self.assertTrue(surface.get_rect().contains(button))
            self.assertFalse(any(button.colliderect(r) for r in buttons.values()))
            view = AchievementView()
            view.open("별" * 16)
            self.assertTrue(surface.get_rect().contains(view.draw(surface)))
            offline = view.page
            view._apply(dict(revision=4, achievements=self.records, earned=["kill"]), "")
            view.draw(surface)
            self.assertIsNot(view.page, offline)
            online = view.page
            view.draw(surface)
            self.assertIs(view.page, online)
            view.receive({"achievement_unlocks": ["kill", "unknown", "streak"]})
            view.draw_notice(surface, 0)
            self.assertEqual(list(view.notices), ["streak"])
            view.draw_notice(surface, 2000)
            self.assertFalse(view.notices)
            view.draw_notice(surface, 4000)
            self.assertIsNone(view.toast)

    def test_tab_click_scroll_back_to_live_standings_and_legacy(self):
        app = self.app
        app.selected_mode_id = None
        payload = {"modes": [dict(id=DM, label="데스매치", players=[dict(name="별", rank=1, kills=7)])]}
        def parse():
            return parse_leaderboard_snapshot(json.dumps(payload).encode())

        legacy = parse()
        payload["achievements"] = [dict(count=-1)]
        self.assertEqual(parse(), legacy)
        payload["achievements"] = self.records
        app.results.put((app.host, app.host, parse(), None))
        app._handle_result()
        app._draw()
        tabs = {mode: rect.center for rect, mode in app.mode_button_rects}
        app._handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=tabs["achievements"]))
        self.assertEqual(app.rows[0], ("명중!", "미달성", "0"))
        self.assertEqual(len(app.rows), len(CATALOG))
        for size in ((640, 420), (960, 680), (1200, 1000)):
            app._handle_event(pygame.event.Event(pygame.VIDEORESIZE, size=size))
            app._scroll(-100)
            with patch.object(app, "_draw_text", wraps=app._draw_text) as draw:
                for _ in range(len(CATALOG)):
                    app._draw()
                    app._handle_event(pygame.event.Event(pygame.MOUSEWHEEL, y=-1))
                visible = {call.args[0] for call in draw.call_args_list}
                self.assertTrue({item.name for item in CATALOG} <= visible)
                self.assertTrue({"미달성", "최초 달성자", "전체 달성자 수", "별" * 16} <= visible)
        app._select_mode(DM)
        self.assertEqual(app.rows, [("1", "별", "7")])
        self.assertEqual(app.scroll_offset, 0)

    def test_idle_board_follows_match_unless_operator_selected_achievements(self):
        app = self.app
        app.selected_mode_id = None
        idle = [("achievements", "도전과제", [("명중!", "미달성", "0")])]
        live = [(DM, "데스매치", [("1", "별", "1")]), *idle]

        def deliver(modes):
            app.results.put((app.host, app.host, modes, None))
            app._handle_result()

        deliver(idle)
        self.assertEqual(app.selected_mode_id, "achievements")
        deliver(live)
        self.assertEqual(app.selected_mode_id, DM)
        deliver(idle)
        app._select_mode("achievements")
        deliver(live)
        self.assertEqual(app.selected_mode_id, "achievements")
