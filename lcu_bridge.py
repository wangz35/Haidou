"""Read-only, loopback-only League Client and Live Client polling.

Call poll() serially on a worker. Champ select exposes only allied champion
slots, the local slot, bench and queue. No credentials or identities are logged.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import ssl
import time
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import psutil


ChampionIndex = Mapping[int | str, Mapping] | Iterable[Mapping]
_PHASE = "/lol-gameflow/v1/gameflow-phase"
_SELECT = "/lol-champ-select/v1/session"
_FLOW = "/lol-gameflow/v1/session"
_LIVE = "/liveclientdata/allgamedata"
_LIVE_PORT = 2999
_CLIENTS = {"leagueclient.exe", "leagueclientux.exe"}
_MISSING = "请检查 lockfile"

# English display names and playable forms whose internal name differs from
# the base alias. Exact matches only: e.g. EliseSpiderling is a separate unit.
_CHAMPION_ALIASES = {
    "wukong": "monkeyking", "nunuwillump": "nunu", "renataglasc": "renata",
    "elisespider": "elise", "nidaleecougar": "nidalee", "shyvanadragon": "shyvana",
    "kogmawdead": "kogmaw", "quinnvalor": "quinn", "kledrider": "kled",
}


@dataclass(frozen=True, slots=True)
class GameState:
    phase: str = "Disconnected"
    champion_id: int | None = None
    source: str = ""
    message: str = ""
    team: tuple[int | None, ...] = ()
    local_index: int | None = None
    bench: tuple[int, ...] = ()
    intents: tuple[int, ...] = ()
    queue_id: int | None = None

    @property
    def in_game(self) -> bool:
        return self.phase == "InProgress"


def _local_path(raw: str) -> Path | None:
    """Reject relative, UNC, device and mapped network paths before reading files."""
    if not raw or "\x00" in raw:
        return None
    path = Path(os.path.normpath(raw))
    if not path.is_absolute():
        return None
    if os.name == "nt":
        import ctypes

        if len(path.drive) != 2 or path.drive[1] != ":" or ":" in str(path)[2:]:
            return None
        # Local removable, fixed and RAM drives only.
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            return None
    return path


def _installed_folders() -> Iterable[Path]:
    """Riot lists installation folders as keys, including WeGame's ../LeagueClient/."""
    root = _local_path(os.environ.get("PROGRAMDATA", "C:/ProgramData"))
    if root is None:
        return
    try:
        manifest = root / "Riot Games" / "RiotClientInstalls.json"
        with manifest.open(encoding="utf-8-sig") as stream:
            doc = json.loads(stream.read(1024 * 1024))
        folders = doc.get("associated_client") if isinstance(doc, dict) else None
        if isinstance(folders, dict):
            for raw in folders:
                folder = _local_path(raw)
                if folder is not None:
                    yield folder
    except (OSError, ValueError, RecursionError):
        return


def _lock_candidates() -> Iterable[tuple[Path, bool]]:
    """Use executable paths and the install manifest, never command lines or memory."""
    running = False
    try:
        for proc in psutil.process_iter(["name"]):
            if (proc.info["name"] or "").casefold() not in _CLIENTS:
                continue
            running = True
            try:
                exe = _local_path(proc.exe())
                if not exe or exe.name.casefold() not in _CLIENTS:
                    continue
                yield exe.parent / "lockfile", True
                if (exe.parent.parent / "LeagueClient.exe").is_file():
                    yield exe.parent.parent / "lockfile", True
            except (psutil.Error, OSError):
                continue
    except (psutil.Error, OSError):
        pass
    default = _local_path("C:/Riot Games/League of Legends")
    for folder in dict.fromkeys((*_installed_folders(), default)):
        try:
            if folder and (folder / "LeagueClient.exe").is_file():
                yield folder / "lockfile", running
        except OSError:
            continue


def _find_lockfile() -> Path | None:
    fallback = None
    seen = set()
    for candidate, running in _lock_candidates():
        if candidate in seen:
            continue
        seen.add(candidate)
        connection, issue = _inspect_lockfile(candidate)
        if connection:
            return candidate
        # A zero-length placeholder from an inactive installation is not a client.
        if running and issue != _MISSING and fallback is None:
            fallback = candidate
    return fallback


def _read_lockfile(path: Path) -> tuple[int, str] | None:
    return _inspect_lockfile(path)[0]


def _inspect_lockfile(path: Path) -> tuple[tuple[int, str] | None, str]:
    # Re-read every poll so client restarts and port/token rotation just work.
    try:
        with path.open(encoding="utf-8-sig") as stream:
            text = stream.read(1025).strip()
        if not text:
            return None, "客户端连接文件为空"
        if len(text) > 1024:
            return None, "连接文件无效"
        name, pid, raw_port, password, protocol = text.split(":")
        port = int(raw_port)
        if name.casefold().removesuffix(".exe") != "leagueclient" or protocol != "https" or int(pid) <= 0:
            return None, "连接文件无效"
        if not (1 <= port <= 65535) or port == _LIVE_PORT or not password:
            return None, "连接文件无效"
        return (port, password), ""
    except FileNotFoundError:
        return None, _MISSING
    except PermissionError:
        return None, "连接文件无权限"
    except OSError:
        return None, "连接文件读取失败"
    except ValueError:
        return None, "连接文件无效"


def _nonnegative(value: object, digits: int = 10) -> int | None:
    if isinstance(value, str) and value.isdecimal() and len(value) <= digits:
        value = int(value)
    return value if type(value) is int and value >= 0 else None


def _positive_id(value: object) -> int | None:
    return _nonnegative(value) or None


def _mapping(value: object) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _bench_pick(row: object) -> int | None:
    if not isinstance(row, Mapping):
        return _positive_id(row)
    if any(row.get(field) is True for field in (
        "unavailable", "isUnavailable", "locked", "isLocked", "disabled", "isDisabled"
    )):
        return None
    if any(row.get(field) is False for field in ("available", "isAvailable", "pickable", "isPickable")):
        return None
    return _positive_id(row.get("championId"))


def _selection(session: Mapping, queue_id: int | None = None) -> GameState:
    """Keep the original order, including empty cells. Never inspect theirTeam."""
    rows = session.get("myTeam")
    rows = rows if isinstance(rows, list) else []
    cell = _nonnegative(session.get("localPlayerCellId"))
    matches = [i for i, row in enumerate(rows)
               if cell is not None and _nonnegative(_mapping(row).get("cellId")) == cell]
    local = matches[0] if len(matches) == 1 and matches[0] < 5 else None
    team, intents = [], []
    for index, row in enumerate(rows[:5]):
        member = _mapping(row)
        assigned = _positive_id(member.get("championId"))
        pick = assigned or _positive_id(member.get("championPickIntent"))
        if pick and not assigned:
            intents.append(index)
        team.append(pick)

    bench = []
    pool = session.get("benchChampions")
    if session.get("benchEnabled", True) is True and isinstance(pool, list):
        for row in pool:
            pick = _bench_pick(row)
            if pick and pick not in team and pick not in bench:
                bench.append(pick)
                if len(bench) == 10:
                    break

    cid = team[local] if local is not None else None
    label = "预选英雄" if local in intents else "选人中" if cid else "等待分配英雄"
    return GameState("ChampSelect", cid, "LCU", label, tuple(team), local,
                     tuple(bench), tuple(intents), queue_id)


def selected_champion(session: Mapping) -> tuple[int | None, bool]:
    """Return (id, is_hover). Cell zero is a real cell, unlike champion zero."""
    state = _selection(session)
    return state.champion_id, state.local_index in state.intents


def _text(value: object) -> str:
    return value.strip().casefold() if isinstance(value, str) else ""


def _riot_id(player: Mapping) -> str:
    name = _text(player.get("riotIdGameName"))
    tag = _text(player.get("riotIdTagLine"))
    if name and tag:
        return f"{name}#{tag}"
    for field in ("riotId", "summonerName"):
        value = _text(player.get(field))
        if "#" in value:
            return value
    return ""


def _local_player(active: Mapping, players: list) -> Mapping | None:
    # Never choose the first player or rely on a display name shared by others.
    rows = [p for p in players if isinstance(p, Mapping)]
    identity = _riot_id(active)
    if identity and any(_riot_id(p) for p in rows):
        matches = [p for p in rows if _riot_id(p) == identity]
    else:
        name = _text(active.get("summonerName")) or _text(active.get("riotIdGameName")) or _text(active.get("riotId"))
        if not name:
            return None
        matches = [
            p for p in rows
            if name in (_text(p.get("summonerName")), _text(p.get("riotIdGameName")), _text(p.get("riotId")))
        ]
    return matches[0] if len(matches) == 1 else None


def _champion_key(value: object) -> str:
    # The zh-TW game and catalog disagree on Renata's separator (． versus ‧).
    # Normalize champion labels only. Punctuation in a Riot ID is significant.
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).casefold()
    return "".join(c for c in text if c.isalnum())


def _champion_id(player: Mapping, champions: ChampionIndex) -> int | None:
    raw = _champion_key(player.get("rawChampionName")).removeprefix("gamecharacterdisplayname")
    display = _champion_key(player.get("championName")) or _champion_key(player.get("heroName"))
    if not raw and not display:
        return None
    raw_alias = _CHAMPION_ALIASES.get(raw, raw)
    display_alias = _CHAMPION_ALIASES.get(display, display)
    # Accept champions.json, its data array, or an id -> champion cache.
    if isinstance(champions, Mapping) and isinstance(champions.get("data"), list):
        champions = champions["data"]
    rows = champions.items() if isinstance(champions, Mapping) else ((None, c) for c in champions)
    raw_matches, alias_matches, localized = set(), set(), set()
    for key, row in rows:
        if not isinstance(row, Mapping):
            continue
        cid = _positive_id(row.get("id")) or _positive_id(key)
        if not cid:
            continue
        alias = _champion_key(row.get("alias"))
        if raw and raw_alias == alias:
            raw_matches.add(cid)
        if display and display_alias == alias:
            alias_matches.add(cid)
        if display and any(display == _champion_key(row.get(field))
                           for field in ("name", "title", "name_tw", "title_tw")):
            localized.add(cid)
    # Prefer the stable internal alias. Never use row order to break ties.
    candidates = raw_matches or alias_matches or localized
    return next(iter(candidates)) if len(candidates) == 1 else None


def live_champion(data: Mapping, champions: ChampionIndex) -> int | None:
    """Resolve Live's localized champion name against the offline aramgg index."""
    active, players = data.get("activePlayer"), data.get("allPlayers")
    if not isinstance(active, Mapping):
        return None
    player = _local_player(active, players) if isinstance(players, list) else None
    for row in (active, player or {}):
        direct = _positive_id(row.get("championId")) or _positive_id(row.get("championID"))
        if direct:
            return direct
    return _champion_id(player or active, champions)


class LcuBridge:
    def __init__(self, lockfile: str | Path | None = None):
        self._manual = Path(lockfile) if lockfile else None
        self._path = self._manual
        self._confirmed: tuple[int, str] | None = None
        self._queue_cache: tuple[tuple[int, int | None], int | None, float] | None = None
        # Riot uses self-signed certificates. This context is never shared with
        # public data downloads. HTTPSConnection does not follow proxies/redirects.
        self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self._tls.check_hostname = False
        self._tls.verify_mode = ssl.CERT_NONE

    def close(self) -> None:
        # Connections are closed after each request, even on failed handshakes.
        self._confirmed = None
        self._queue_cache = None
        self._path = self._manual

    def _get(self, port: int, path: str, password: str = "") -> object:
        headers = {"Accept": "application/json"}
        if password:
            auth = base64.b64encode(f"riot:{password}".encode()).decode("ascii")
            headers["Authorization"] = f"Basic {auth}"
        conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=0.65, context=self._tls)
        try:
            conn.request("GET", path, headers=headers)
            with conn.getresponse() as response:
                if response.status == 200:
                    return json.loads(response.read(2 * 1024 * 1024))
        except (OSError, http.client.HTTPException, ValueError):
            pass
        finally:
            conn.close()
        return None

    def _selection_queue(self, session: Mapping, port: int, password: str) -> int | None:
        """One extra GET per identified draft. Retry missing data at a lower rate."""
        game = _mapping(session.get("gameData"))
        game_id = _nonnegative(session.get("gameId"), 20) or _nonnegative(game.get("gameId"), 20) or None
        queue_id = (_positive_id(session.get("queueId"))
                    or _positive_id(_mapping(session.get("queue")).get("id"))
                    or _positive_id(game.get("queueId"))
                    or _positive_id(_mapping(game.get("queue")).get("id")))
        key = (port, game_id)
        now = time.monotonic()
        if queue_id is None:
            if self._queue_cache:
                previous, value, until = self._queue_cache
                if previous == key and now < until:
                    return value
            flow = _mapping(self._get(port, _FLOW, password))
            data = _mapping(flow.get("gameData"))
            flow_id = _nonnegative(data.get("gameId"), 20) or _nonnegative(flow.get("gameId"), 20)
            # The draft can end between the two requests.
            if flow.get("phase") in (None, "ChampSelect") and not (
                game_id and flow_id and game_id != flow_id
            ):
                queue_id = _positive_id(_mapping(data.get("queue")).get("id"))
        until = float("inf") if game_id and queue_id else now + 5.0
        self._queue_cache = (key, queue_id, until)
        return queue_id

    def poll(self, champions: ChampionIndex = ()) -> GameState:
        self._path = self._path or _find_lockfile()
        lock, issue = _inspect_lockfile(self._path) if self._path else (None, "等待客户端")
        phase = self._get(lock[0], _PHASE, lock[1]) if lock else None
        if not isinstance(phase, str) or not phase:
            phase = None
            self._path = self._manual

        if phase == "ChampSelect" and lock:
            session = _mapping(self._get(lock[0], _SELECT, lock[1]))
            if not session:
                self._queue_cache = None
                self._confirmed = None
                return _selection({})
            result = _selection(session, self._selection_queue(session, *lock))
            cid = result.champion_id
            self._confirmed = (cid, "LCU") if cid and result.local_index not in result.intents else None
            return result

        self._queue_cache = None
        if phase and phase not in {"GameStart", "InProgress", "Reconnect"}:
            self._confirmed = None
            label = {
                "Lobby": "大厅", "Matchmaking": "匹配中", "ReadyCheck": "等待确认",
                "PreEndOfGame": "对局结束", "EndOfGame": "对局结束",
            }.get(phase, "等待选人")
            return GameState(phase, source="LCU", message=label)

        # One snapshot keeps activePlayer and allPlayers in the same match.
        live = self._get(_LIVE_PORT, _LIVE)
        if isinstance(live, Mapping) and isinstance(live.get("activePlayer"), Mapping):
            cid = live_champion(live, champions)
            result = GameState("InProgress", cid, "Live", "对局中" if cid else "英雄未匹配")
            self._confirmed = (cid, "Live") if cid else None
            return result
        if phase:
            # Retain only a confirmed pick across loading and transient Live errors.
            cid, source = self._confirmed or (None, "LCU")
            label = "等待重连" if phase == "Reconnect" else "等待 Live 同步"
            return GameState(phase, cid, source, label)

        self._confirmed = None
        label = "LCU 连接失败" if lock else issue
        return GameState(message=label)
