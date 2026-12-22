import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pygame
from LeaderboardClient import LeaderboardApp, default_address, parse_address

from LeaderboardClient import fetch_with_local_retry, parse_leaderboard_snapshot
from urllib.error import URLError


class LeaderboardClientTests(unittest.TestCase):
    def test_snapshot_keeps_standings_separate_by_mode(self):
        modes = parse_leaderboard_snapshot(
            json.dumps({
                "modes": [
                    {
                        "id": "deathmatch",
                        "label": "데스매치",
                        "players": [{"rank": 1, "name": "플레이어", "kills": 4}],
                    },
                    {
                        "id": "flagdown",
                        "label": "플래그다운",
                        "players": [{"rank": 1, "name": "다른 플레이어", "kills": 2}],
                    },
                ],
            }).encode("utf-8")
        )
        self.assertEqual(
            modes,
            [
                ("deathmatch", "데스매치", [("1", "플레이어", "4")]),
                ("flagdown", "플래그다운", [("1", "다른 플레이어", "2")]),
            ],
        )

    def test_invalid_snapshot_shape_raises_clear_error(self):
        with self.assertRaisesRegex(ValueError, "형식"):
            parse_leaderboard_snapshot(b'{"modes":{}}')


    def test_address_uses_online_host_and_separate_http_port(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(parse_address(default_address(root)), ("10.16.20.102", 5556))
            (root / "network.online.json").write_text('{"host":"game.local","port":5557}')
            self.assertEqual(parse_address(default_address(root)), ("game.local", 5556))
            (root / "network.local.json").write_text('{"leaderboard_port":6000}')
            self.assertEqual(parse_address(default_address(root)), ("game.local", 5556))
            (root / "network.online.json").unlink()
            self.assertEqual(parse_address(default_address(root)), ("127.0.0.1", 6000))
        for address in ("", "x:", "x:0", "x:65536", "https://host", "x y"):
            with self.assertRaises(ValueError):
                parse_address(address)

    @patch("LeaderboardClient.socket.gethostbyname_ex", return_value=("pc", [], ["10.16.20.102"]))
    @patch("LeaderboardClient.fetch_leaderboard")
    def test_only_automatic_local_server_retries_loopback(self, fetch, lookup):
        refused = URLError(ConnectionRefusedError())
        fetch.side_effect = [refused, [], refused, refused]
        self.assertEqual(fetch_with_local_retry("10.16.20.102", True), ("127.0.0.1:5556", []))
        fetch.assert_called_with("127.0.0.1:5556")
        with self.assertRaises(URLError):
            fetch_with_local_retry("10.16.20.103", True)
        with self.assertRaises(URLError):
            fetch_with_local_retry("10.16.20.102", False)
        self.assertEqual(fetch.call_count, 4)

    def test_malformed_rows_do_not_replace_rankings(self):
        for player in (None, {}, {"rank": 1, "name": "A", "kills": -1}):
            raw = {"modes": [{"id": "m", "players": [player]}]}
            with self.assertRaises(ValueError):
                parse_leaderboard_snapshot(json.dumps(raw).encode())


class LeaderboardWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict("os.environ", SDL_VIDEODRIVER="dummy"):
            cls.app = LeaderboardApp()

    @classmethod
    def tearDownClass(cls):
        pygame.display.quit()

    def setUp(self):
        self.app.host = "localhost"
        self.app.selected_mode_id = None
        self.app.scroll_offset = 0
        self.modes = [
            ("a", "데스매치", [(str(i), f"P{i}", "0") for i in range(1, 13)]),
            ("b", "플래그다운", [("1", "Kim", "3")]),
        ]
        self.deliver(self.modes)

    def deliver(self, rows, error=None):
        self.app.results.put(("localhost", "localhost", rows, error))
        self.app._handle_result()

    def test_all_twelve_rows_render_at_each_window_size(self):
        app = self.app
        for size in ((960, 680), (320, 200), (1200, 1000)):
            app._handle_event(pygame.event.Event(pygame.VIDEORESIZE, size=size))
            app._scroll(-99)
            with patch.object(app, "_draw_text", wraps=app._draw_text) as draw:
                for _ in range(13):
                    app._draw()
                    app._handle_event(pygame.event.Event(pygame.MOUSEWHEEL, y=-1))
                names = {c.args[0] for c in draw.call_args_list}
                self.assertTrue({f"P{i}" for i in range(1, 13)} <= names)
            app._handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_UP))
            self.assertEqual(app.scroll_offset, max(0, 11 - app._visible_row_count()))

    def test_team_columns_keep_names_and_kills_in_rank_order(self):
        from types import SimpleNamespace
        from LeaderboardAPI import build_leaderboard_snapshot

        modes = ("deathmatch", "flagdown")
        players = {name: {"name": name} for name in ("별", "달", "해")}
        snapshot = build_leaderboard_snapshot(
            [SimpleNamespace(mode_id=m, label=m) for m in modes], set(modes),
            {m: list(players) for m in modes}, players,
            {m: {"kill_scores": {"별": 3, "해": 8}} for m in modes},
            team_assignments={"별": 1, "달": 0, "해": 0},
        )
        self.assertNotIn("team_id", snapshot["modes"][0]["players"][0])
        self.deliver(parse_leaderboard_snapshot(json.dumps(snapshot).encode()))
        self.assertEqual(self.app.rows[0], ("1", "해", "8"))
        self.app._select_mode("flagdown")
        blue, red = self.app._columns()
        self.assertEqual([r[1:3] for r in blue], [("해", "8"), ("달", "0")])
        self.assertEqual([r[1:3] for r in red], [("별", "3")])
        with patch.object(self.app, "_draw_text", wraps=self.app._draw_text) as draw:
            self.app._draw()
            texts = {c.args[0] for c in draw.call_args_list}
            self.assertTrue({"청팀", "홍팀", "해", "달", "별", "8", "3", "0"} <= texts)

    def test_legacy_server_preserves_flagdown_players(self):
        self.deliver([("flagdown", "플래그다운", [("1", "달", "0")])])
        self.app._draw()
        self.assertEqual(self.app._columns(), [[("1", "달", "0")]])

    def test_offline_mode_switch_and_reconnect(self):
        self.app._select_mode("b")
        self.deliver(None, OSError("offline"))
        self.app._select_mode("a")
        self.assertEqual(self.app.rows, [])
        self.assertNotIn("실시간", self.app.status)
        self.deliver(self.modes)
        self.assertEqual(self.app.rows, self.modes[1][2])
        self.deliver([])
        self.assertFalse(self.app.rows)

    def test_late_response_from_previous_host_is_discarded(self):
        self.app.host = "different"
        self.deliver(self.modes)
        self.assertFalse(self.app.modes)
        self.assertFalse(self.app.refreshing)


if __name__ == "__main__":
    unittest.main()
