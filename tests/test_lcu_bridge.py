"""Local fixtures, no game process or network required."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import psutil

from lcu_bridge import GameState, LcuBridge, _local_path, live_champion, selected_champion


CHAMPIONS = [
    {"id": 4, "alias": "TwistedFate", "name": "崔斯特", "title": "卡牌大师"},
    {"id": 17, "alias": "Teemo", "name": "提莫", "title": "迅捷斥候"},
]
SELECT = {
    "localPlayerCellId": 0,
    "myTeam": [
        {"cellId": 2, "championId": 1},
        {"cellId": 0, "championId": 4, "championPickIntent": 17},
    ],
}
LIVE = {
    "activePlayer": {"riotId": "Player#ABC", "summonerName": "Player"},
    "allPlayers": [
        {"summonerName": "Player", "riotId": "Player#DEF", "championId": 4},
        {"summonerName": "Player", "riotIdGameName": "Player", "riotIdTagLine": "abc",
         "rawChampionName": "game_character_displayname_Teemo"},
    ],
}


class ChampionTests(unittest.TestCase):
    def test_only_local_cell_and_assigned_before_intent(self):
        self.assertEqual(selected_champion(SELECT), (4, False))
        self.assertEqual(selected_champion({**SELECT, "localPlayerCellId": 9}), (None, False))
        hover = {"localPlayerCellId": 0, "myTeam": [{"cellId": "0", "championId": 0,
                                                    "championPickIntent": "17"}]}
        self.assertEqual(selected_champion(hover), (17, True))
        self.assertEqual(selected_champion({}), (None, False))

    def test_full_riot_id_and_raw_alias(self):
        self.assertEqual(live_champion(LIVE, {"data": CHAMPIONS}), 17)
        # A missing or non-matching tag cannot identify one of two namesakes.
        for active in ({"summonerName": "Player"}, {"riotId": "Player#XYZ", "summonerName": "Player"}, {}):
            self.assertIsNone(live_champion({**LIVE, "activePlayer": active}, CHAMPIONS))

    def test_localized_fields_and_direct_ids(self):
        active = {"summonerName": "自己"}
        for name in ("崔斯特", "卡牌大师", "TwistedFate"):
            data = {"activePlayer": active, "allPlayers": [{**active, "championName": name}]}
            self.assertEqual(live_champion(data, {"4": CHAMPIONS[0]}), 4)
            self.assertIsNone(live_champion(data, ()))
        self.assertEqual(live_champion({"activePlayer": {"championID": "4"}}, ()), 4)
        self.assertIsNone(live_champion({"activePlayer": {"championId": -1}}, ()))

    def test_taiwan_name_title_and_separator_variants(self):
        index = [
            {**CHAMPIONS[0], "name_tw": "逆命", "title_tw": "卡牌大師"},
            {"id": 888, "alias": "Renata", "name_tw": "睿娜妲‧格萊斯克"},
        ]
        active = {"riotId": "本人#TW1"}
        for label in ("逆命", "卡牌大師", "卡牌大师", "崔斯特", "Ｔｗｉｓｔｅｄ　Ｆａｔｅ"):
            data = {"activePlayer": active, "allPlayers": [{**active, "championName": label}]}
            self.assertEqual(live_champion(data, iter(index)), 4)
        for separator in ("．", "‧", "·", "・", ".", " "):
            name = f"睿娜妲{separator}格萊斯克"
            self.assertEqual(live_champion({"activePlayer": {"championName": name}}, index), 888)
        self.assertEqual(live_champion({"activePlayer": {"heroName": "逆命"}}, index), 4)

    def test_raw_alias_before_display_and_ambiguous_names_stay_unknown(self):
        index = [
            {**CHAMPIONS[0], "name_tw": "甲．乙"},
            {**CHAMPIONS[1], "title_tw": "甲‧乙"},
        ]
        for rows in (index, index[::-1]):
            self.assertIsNone(live_champion({"activePlayer": {"championName": "甲乙"}}, rows))
            player = {"championName": "提莫", "rawChampionName": "game_character_displayname_TwistedFate"}
            self.assertEqual(live_champion({"activePlayer": player}, rows), 4)
            player["championId"] = 17
            self.assertEqual(live_champion({"activePlayer": player}, rows), 17)
        index[1]["alias"] = "TWISTED FATE"
        self.assertIsNone(live_champion({"activePlayer": {"rawChampionName": "TwistedFate"}}, index))

    def test_english_aliases_and_exact_playable_forms(self):
        examples = {
            20: ("Nunu", "Nunu & Willump"), 62: ("MonkeyKing", "Wukong"),
            888: ("Renata", "Renata Glasc"), 121: ("Khazix", "Kha'Zix"),
            31: ("Chogath", "Cho’Gath"), 9: ("FiddleSticks", "Fiddlesticks"),
            60: ("Elise", "EliseSpider"), 76: ("Nidalee", "NidaleeCougar"),
            102: ("Shyvana", "ShyvanaDragon"), 96: ("KogMaw", "KogMawDead"),
            133: ("Quinn", "QuinnValor"), 240: ("Kled", "KledRider"),
        }
        index = {cid: {"alias": entry[0]} for cid, entry in examples.items()}
        for cid, (_, label) in examples.items():
            with self.subTest(label=label):
                self.assertEqual(live_champion({"activePlayer": {"championName": label}}, index), cid)
                raw = f"game_character_displayname_{label}"
                self.assertEqual(live_champion({"activePlayer": {"rawChampionName": raw}}, index), cid)
        for invalid in ("EliseSpiderling", "Jade_Elise", "FiddlesticksEffigy", "‧", None):
            self.assertIsNone(live_champion({"activePlayer": {"rawChampionName": invalid}}, index))

    def test_champion_normalization_does_not_change_player_identity(self):
        data = {"activePlayer": {"riotId": "玩家.A#TW1"},
                "allPlayers": [{"riotId": "玩家A#TW1", "championName": "提莫"}]}
        self.assertIsNone(live_champion(data, CHAMPIONS))


class BridgeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "lockfile"
        self.path.write_text("LeagueClient:11:52000:test-only:https", encoding="utf-8")
        self.bridge = LcuBridge(self.path)
        self.addCleanup(self.bridge.close)

    def test_select_load_live_reconnect_end(self):
        sequence = [
            "ChampSelect", SELECT, None, "GameStart", None, "InProgress", LIVE,
            "Reconnect", None, "InProgress", None, "EndOfGame", "InProgress", None,
        ]
        with patch.object(self.bridge, "_get", side_effect=sequence):
            selected = self.bridge.poll(CHAMPIONS)
            self.assertEqual((selected.champion_id, selected.source), (4, "LCU"))
            self.assertFalse(selected.in_game)
            self.assertEqual(selected.team, (1, 4))
            loading = self.bridge.poll()
            self.assertEqual(loading.champion_id, 4)
            self.assertEqual(loading.team, ())
            self.assertIsNone(loading.local_index)
            playing = self.bridge.poll(CHAMPIONS)
            self.assertEqual((playing.champion_id, playing.source), (17, "Live"))
            self.assertTrue(playing.in_game)
            self.assertFalse(self.bridge.poll().in_game)
            self.assertEqual(self.bridge.poll().champion_id, 17)
            self.assertIsNone(self.bridge.poll().champion_id)
            self.assertIsNone(self.bridge.poll().champion_id)

    def test_hover_is_not_retained_for_next_game(self):
        hover = {"localPlayerCellId": 1, "myTeam": [{"cellId": 1, "championPickIntent": 17}]}
        with patch.object(self.bridge, "_get", side_effect=["ChampSelect", hover, None, "InProgress", None]):
            self.assertEqual(self.bridge.poll().champion_id, 17)
            self.assertIsNone(self.bridge.poll().champion_id)

    def test_ordered_allies_gaps_intents_and_bench(self):
        class PrivateFields(dict):
            def get(self, key, *args):
                if key in {"theirTeam", "summonerId", "puuid", "displayName"}:
                    raise AssertionError(key)
                return super().get(key, *args)

        session = PrivateFields(
            queueId="2400", localPlayerCellId=0,
            myTeam=[
                PrivateFields(cellId=2, championId=4, championPickIntent=8, puuid="private"),
                None, {"cellId": "0", "championId": 0, "championPickIntent": "17"},
                {"cellId": 3, "championPickIntent": 9}, {}, {"cellId": 7, "championId": 42},
            ],
            theirTeam=[{"championId": 100}],
            benchChampions=[{"championId": 4}, 17, 9, -1, True, 0, None, {}, {"championId": "8"},
                            8, 3, {"championId": 3}, *range(100, 110)],
        )
        with patch.object(self.bridge, "_get", side_effect=["ChampSelect", session]) as get:
            state = self.bridge.poll()
        self.assertEqual(get.call_count, 2)
        self.assertEqual(state.team, (4, None, 17, 9, None))
        self.assertEqual(state.local_index, 2)
        self.assertEqual(state.intents, (2, 3))
        self.assertEqual((state.champion_id, state.message), (17, "预选英雄"))
        self.assertEqual(state.bench, (8, 3, *range(100, 108)))
        self.assertEqual(state.queue_id, 2400)
        self.assertNotIn("private", repr(state))

    def test_bench_honors_explicit_flags_and_whole_bench_disable(self):
        session = {**SELECT, "queue": {"id": 450}, "benchChampions": [
            {"championId": 2, "unavailable": True}, {"championId": 3, "isAvailable": False},
            {"championId": 5, "isLocked": True}, {"championId": 6, "isDisabled": True},
            {"championId": 7, "isAvailable": True}, {"championId": 8, "unavailable": False},
            {"championId": 9}, {"championId": 10, "isPickable": False},
        ]}
        sequence = ["ChampSelect", session, "ChampSelect", {**session, "benchEnabled": False}]
        with patch.object(self.bridge, "_get", side_effect=sequence):
            first, second = self.bridge.poll(), self.bridge.poll()
        self.assertEqual((first.queue_id, first.bench), (450, (7, 8, 9)))
        self.assertEqual(second.bench, ())
        self.assertEqual(second.team, first.team)

    def test_local_zero_valid_but_duplicate_or_bad_cells_do_not_guess(self):
        row = {"cellId": 0, "championId": 4}
        for cell, rows, index in (
            ("0", [row], 0), (0, [row, {"cellId": "0"}], None),
            (0, [row, {}, {}, {}, {}, row], None), (0, [{}, {}, {}, {}, {}, row], None),
            (None, [row], None), (False, [row], None), (-1, [row], None), (0, [None, {}], None),
        ):
            session = {"queueId": 2400, "localPlayerCellId": cell, "myTeam": rows}
            with self.subTest(cell=cell, rows=rows), \
                    patch.object(self.bridge, "_get", side_effect=["ChampSelect", session]):
                state = self.bridge.poll()
                self.assertEqual(state.local_index, index)
                self.assertEqual(state.champion_id, 4 if index == 0 else None)
                self.assertEqual(selected_champion(session), (state.champion_id, False))

    def test_gameflow_queue_cached_per_game_and_direct_queue_wins(self):
        first = {**SELECT, "gameId": "123456789012"}
        second = {**SELECT, "gameId": 123456789013}
        sequence = [
            "ChampSelect", first, {"gameData": {"gameId": 123456789012, "queue": {"id": "2400"}}},
            "ChampSelect", first,
            "ChampSelect", second, {"phase": "ChampSelect", "gameData": {"queue": {"id": 450}}},
            "ChampSelect", {**second, "gameData": {"queue": {"id": 2400}}},
        ]
        with patch.object(self.bridge, "_get", side_effect=sequence) as get:
            self.assertEqual([self.bridge.poll().queue_id for _ in range(4)], [2400, 2400, 450, 2400])
        phase, draft, flow = ("/lol-gameflow/v1/gameflow-phase", "/lol-champ-select/v1/session",
                              "/lol-gameflow/v1/session")
        expected = [phase, draft, flow, phase, draft, phase, draft, flow, phase, draft]
        self.assertEqual([c.args for c in get.call_args_list],
                         [(52000, path, "test-only") for path in expected])

    def test_missing_game_id_or_failed_lookup_retries_after_five_seconds(self):
        session = {**SELECT, "gameId": 0, "queueId": 0, "benchEnabled": True}
        sequence = [
            "ChampSelect", session, None, "ChampSelect", session,
            "ChampSelect", session, {"gameData": {"queue": {"id": 450}}}, "ChampSelect", session,
            "ChampSelect", session, {"gameData": {"queue": {"id": 2400}}},
        ]
        with patch.object(self.bridge, "_get", side_effect=sequence), \
                patch("lcu_bridge.time.monotonic", side_effect=[10, 14, 15, 19, 20]):
            self.assertEqual([self.bridge.poll().queue_id for _ in range(5)], [None, None, 450, 450, 2400])

    def test_mismatched_game_or_phase_stays_unknown(self):
        session = {**SELECT, "gameId": 321, "benchEnabled": True}
        data = {"gameId": 321, "queue": {"id": 2400}}
        sequence = [
            "ChampSelect", session, {"gameData": {**data, "gameId": 322}},
            "ChampSelect", session, {"gameData": data, "phase": "Lobby"},
            "ChampSelect", session, {"gameData": data},
        ]
        with patch.object(self.bridge, "_get", side_effect=sequence), \
                patch("lcu_bridge.time.monotonic", side_effect=[10, 15, 20]):
            self.assertEqual([self.bridge.poll().queue_id for _ in range(3)], [None, None, 2400])

    def test_draft_reset_on_exit_lost_session_and_client_rotation(self):
        draft = {**SELECT, "gameId": 33, "benchChampions": [17]}
        known = {**draft, "queueId": 2400}
        sequence = [
            "ChampSelect", known, "Lobby", "ChampSelect", draft, None,
            "ChampSelect", known, "ChampSelect", None, "ChampSelect", draft, None,
            "ChampSelect", known, "ChampSelect", draft, None,
        ]
        with patch.object(self.bridge, "_get", side_effect=sequence) as get:
            for _ in range(2):
                self.assertEqual(self.bridge.poll().queue_id, 2400)
                state = self.bridge.poll()
                self.assertEqual((state.team, state.local_index, state.bench, state.intents, state.queue_id),
                                 ((), None, (), (), None))
                self.assertIsNone(self.bridge.poll().queue_id)
            self.assertEqual(self.bridge.poll().queue_id, 2400)
            self.path.write_text("LeagueClient:12:52001:rotated:https", encoding="utf-8")
            self.assertIsNone(self.bridge.poll().queue_id)
            self.assertEqual(get.call_args.args, (52001, "/lol-gameflow/v1/session", "rotated"))

    def test_live_only_and_disconnect(self):
        self.path.unlink()
        with patch.object(self.bridge, "_get", side_effect=[LIVE, None]) as get:
            self.assertEqual(self.bridge.poll(CHAMPIONS).champion_id, 17)
            self.assertEqual(get.call_args.args, (2999, "/liveclientdata/allgamedata"))
            disconnected = self.bridge.poll(CHAMPIONS)
            self.assertIsNone(disconnected.champion_id)
            self.assertEqual(disconnected.phase, GameState().phase)

    def test_discovery_and_rotation(self):
        client = MagicMock()
        client.info = {"name": "LeagueClientUx.exe"}
        client.exe.return_value = str(self.path.with_name("LeagueClientUx.exe"))
        bridge = LcuBridge()
        with patch("lcu_bridge.psutil.process_iter", return_value=[client]), \
                patch.object(bridge, "_get", return_value="Lobby") as get:
            self.assertEqual(bridge.poll().phase, "Lobby")
            self.assertEqual(get.call_args.args, (52000, "/lol-gameflow/v1/gameflow-phase", "test-only"))
            self.path.write_text("LeagueClient:12:52001:rotated:https", encoding="utf-8")
            bridge.poll()
            self.assertEqual(get.call_args.args, (52001, "/lol-gameflow/v1/gameflow-phase", "rotated"))
            client.cmdline.assert_not_called()
        bridge.close()

    def test_invalid_locks_never_forward_auth(self):
        for invalid in ("", "LeagueClient:11:2999:x:https", "not-a-client:11:1234:x:https",
                        "LeagueClient:11:70000:x:https", "LeagueClient:11:1234:x:http"):
            self.path.write_text(invalid, encoding="utf-8")
            with patch.object(self.bridge, "_get", return_value=None) as get:
                self.assertFalse(self.bridge.poll().in_game)
                get.assert_called_once_with(2999, "/liveclientdata/allgamedata")

    def test_manual_lockfile_diagnostics_and_live_fallback(self):
        with patch("lcu_bridge._find_lockfile") as discover, \
                patch.object(self.bridge, "_get", return_value=None) as get:
            for text, message in [
                ("", "客户端连接文件为空"), ("  \n", "客户端连接文件为空"),
                ("RiotClient:12:51000:test-only:https", "连接文件无效"),
                ("LeagueClient:12:2999:test-only:https", "连接文件无效"),
            ]:
                self.path.write_text(text, encoding="utf-8")
                with self.subTest(text=text):
                    self.assertEqual(self.bridge.poll(), GameState(message=message))
            with patch.object(Path, "open", side_effect=PermissionError()):
                self.assertEqual(self.bridge.poll().message, "连接文件无权限")
            self.path.unlink()
            self.assertEqual(self.bridge.poll().message, "请检查 lockfile")
            self.assertTrue(all(call.args == (2999, "/liveclientdata/allgamedata")
                                for call in get.call_args_list))
            self.path.touch()
            get.return_value = LIVE
            self.assertEqual(self.bridge.poll(CHAMPIONS), GameState("InProgress", 17, "Live", "对局中"))
            discover.assert_not_called()

    def test_loopback_get_only_no_live_credentials(self):
        with patch("lcu_bridge.http.client.HTTPSConnection") as connection:
            conn = connection.return_value
            response = conn.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.side_effect = [b'"InProgress"', json.dumps(LIVE).encode()]
            self.assertEqual(self.bridge.poll(CHAMPIONS).champion_id, 17)
            self.assertEqual([c.args for c in connection.call_args_list],
                             [("127.0.0.1", 52000), ("127.0.0.1", 2999)])
            phase, live = conn.request.call_args_list
            self.assertEqual(phase.args, ("GET", "/lol-gameflow/v1/gameflow-phase"))
            self.assertIn("Authorization", phase.kwargs["headers"])
            self.assertEqual(live.args, ("GET", "/liveclientdata/allgamedata"))
            self.assertNotIn("Authorization", live.kwargs["headers"])
            self.assertEqual(conn.close.call_count, 2)

    def test_bad_json_and_timeout_clear_state(self):
        with patch("lcu_bridge.http.client.HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.side_effect = [b"{", TimeoutError("test-only")]
            state = self.bridge.poll()
            self.assertEqual(state.phase, "Disconnected")
            self.assertEqual(state.message, "LCU 连接失败")
            self.assertNotIn("test-only", repr(state))


class InstallDiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manifest = self.root / "Riot Games" / "RiotClientInstalls.json"
        self.manifest.parent.mkdir()
        self.folder = self.root / "WeGameApps" / "英雄联盟" / "LeagueClient"
        self.folder.mkdir(parents=True)
        (self.folder / "LeagueClient.exe").touch()
        self.path = self.folder / "lockfile"
        self.path.write_text("LeagueClient:11:52000:test-only:https", encoding="utf-8")
        raw = (self.folder.parent / "Riot Client" / ".." / "LeagueClient").as_posix() + "/"
        self.write_manifest([raw, raw.lower()])
        self.client = MagicMock()
        self.client.info = {"name": "LEAGUECLIENTUX.EXE"}
        self.client.exe.side_effect = psutil.AccessDenied(pid=11)
        self.enterContext(patch.dict(os.environ, {"PROGRAMDATA": str(self.root)}))
        # Do not read any installed client files even if one exists on this PC.
        self.enterContext(patch("lcu_bridge._local_path", side_effect=lambda path:
                                None if path == "C:/Riot Games/League of Legends" else _local_path(path)))
        self.procs = self.enterContext(patch("lcu_bridge.psutil.process_iter", return_value=[self.client]))
        self.bridge = LcuBridge()
        self.addCleanup(self.bridge.close)
        self.get = self.enterContext(patch.object(self.bridge, "_get", return_value=None))

    def write_manifest(self, keys):
        doc = {"associated_client": {k: "never-use-this-value" for k in keys}}
        self.manifest.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8-sig")

    def test_wegame_install_found_when_process_path_is_unavailable(self):
        self.get.side_effect = ["ChampSelect", {**SELECT, "queueId": 2400}]
        state = self.bridge.poll()
        self.assertEqual((state.phase, state.champion_id, state.queue_id), ("ChampSelect", 4, 2400))
        self.assertEqual(self.get.call_args_list[0].args, (52000, "/lol-gameflow/v1/gameflow-phase", "test-only"))
        self.assertEqual(self.bridge._path, self.path)
        self.client.cmdline.assert_not_called()

    def test_invalid_earlier_candidates_do_not_hide_working_install(self):
        stale = self.root / "old"
        stale.mkdir()
        self.client.exe.side_effect = None
        self.client.exe.return_value = str(stale / "LeagueClientUx.exe")
        self.get.return_value = "Lobby"
        for content in ["", "RiotClient:13:52001:test-only:https"]:
            (stale / "lockfile").write_text(content, encoding="utf-8")
            self.bridge.close()
            self.assertEqual(self.bridge.poll().phase, "Lobby")
            self.assertEqual(self.get.call_args.args[0], 52000)

    def test_placeholder_is_reported_only_when_client_is_running_and_recovers(self):
        self.path.write_bytes(b"")
        self.procs.return_value = []
        self.assertEqual(self.bridge.poll(), GameState(message="等待客户端"))
        self.procs.return_value = [self.client]
        self.assertEqual(self.bridge.poll(), GameState(message="客户端连接文件为空"))
        self.path.write_text("LeagueClient:11:52001:rotated:https", encoding="utf-8")
        self.get.return_value = "Lobby"
        self.assertEqual(self.bridge.poll().phase, "Lobby")
        self.assertEqual(self.get.call_args.args, (52001, "/lol-gameflow/v1/gameflow-phase", "rotated"))

    def test_manifest_needs_league_executable_next_to_lockfile(self):
        (self.folder / "LeagueClient.exe").unlink()
        (self.folder / "RiotClientServices.exe").touch()
        self.assertEqual(self.bridge.poll(), GameState(message="等待客户端"))
        self.get.assert_called_once_with(2999, "/liveclientdata/allgamedata")

    def test_broken_and_unrelated_manifests_are_ignored(self):
        self.procs.side_effect = psutil.AccessDenied(pid=11)
        for text in ("{", "[]", '{"associated_client":"x"}', '{"other":{}}'):
            self.manifest.write_text(text, encoding="utf-8")
            self.assertEqual(self.bridge.poll(), GameState(message="等待客户端"))
        self.assertTrue(all(call.args == (2999, "/liveclientdata/allgamedata")
                            for call in self.get.call_args_list))

    @unittest.skipUnless(os.name == "nt", "Windows paths")
    def test_relative_unc_device_and_network_drive_paths_are_rejected(self):
        for raw in (r"Riot Games\LeagueClient", r"X:LeagueClient", r"\\server\share\LeagueClient",
                    r"\\?\C:\LeagueClient", r"\\.\C:\LeagueClient", "X:/bad\x00name"):
            with self.subTest(raw=raw):
                self.assertIsNone(_local_path(raw))
        with patch("ctypes.windll.kernel32.GetDriveTypeW", return_value=4):
            self.assertIsNone(_local_path("R:/LeagueClient"))
