"""Offline ARAMKit contract tests. All payloads are synthetic."""

import json
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
import requests

import aramkit
from data_fetcher import GlobalStats, Snapshot


HOST = "https://data.aramkit.com"
VERSIONS = f"{HOST}/data/versions.json"
PATH = "data/16.24-20261220-abc123456789"
REVISION = "data/16.24-20261221-def123456789"
RANKINGS = f"{HOST}/{PATH}/stats/all/augment-rankings.json"
CHAMPIONS = f"{HOST}/{PATH}/stats/all/champion-rankings.json"
DETAILS = f"{HOST}/{PATH}/stats/all/champion-details"
META = {"version": "16.24", "dataPath": PATH, "dataDate": "2026-12-20"}
OTHER = {"version": "16.25", "dataPath": "data/16.25-20261224-abcd", "dataDate": "2026-12-24"}
SNAP = Snapshot(
    "16.24.5", "16.24", "",
    {1: {"enabled": True}, 2: {}, 3: {"enabled": False}},
    {1: {}, 2: {}, 3: {}}, {},
)


def hero(cid):
    first = {"id": 11, "winRate": 0.51, "sampleCount": 900, "pickRate": 0.25}
    synergy = {
        "id": 22, "winRate": 0.43, "sampleCount": 1800,
        "augmentSpecific": [{"id": 1, "sampleCount": 450, "winRate": 0.60}],
    }
    route = {
        "purchaseOrder": [{"id": 33}, {"id": 11, "extra": 7}, {"id": 22}],
        "sampleCount": 405, "winRate": 0.49, "rank": 3,
        "laterItems": [{"item": {"id": 44}, "sampleCount": 72, "winRate": 0.92}],
    }
    profile = {"itemSet": [11, 22, 33], "winRate": 0.72, "sampleCount": 900, "routes": [route]}
    return {
        "champion": {"id": cid, "stats": {"winRate": 0.88}},
        "items": {
            "filtered": {"all": [], "slots": {}},
            "unfiltered": {"all": [first, synergy],
                           "slots": {"1": [first], "2": [synergy], "3": [first]}},
        },
        "builds": {
            "filtered": {"archetypes": []},
            "unfiltered": {"archetypes": [{"key": "ap", "winRate": 0.82, "profiles": [profile]}]},
        },
    }


@pytest.fixture
def server(monkeypatch, tmp_path):
    routes = {
        VERSIONS: {"latest": "16.25", "versions": [OTHER, META]},
        RANKINGS: {"all": [
            {"id": 2, "winRate": 0.42, "sampleCount": 399, "tier": "S", "rank": 1},
            {"id": 1, "winRate": 0.60, "sampleCount": 710, "pickRate": 0.05},
        ], "stages": {"1": [{"id": 1, "winRate": 0.90, "sampleCount": 700}]}},
        **{f"{DETAILS}/{cid}.json": hero(cid) for cid in SNAP.champions},
    }
    calls = []

    def get(url):
        calls.append(url)
        assert url in routes, f"Unexpected URL {url}"
        payload = routes[url]
        if isinstance(payload, Exception):
            raise payload
        return deepcopy(payload)

    def block(*args, **kwargs):
        pytest.fail("Unexpected network request")

    monkeypatch.setattr(requests.Session, "send", block)
    monkeypatch.setattr(aramkit, "_get_json", get)
    monkeypatch.setattr(aramkit, "time", SimpleNamespace(sleep=lambda seconds: None))
    return aramkit.KitStore(tmp_path), routes, calls


def test_matching_patch_not_latest_and_no_repeated_download(server):
    store, _, calls = server
    assert store.load(SNAP) is None and not calls
    index = store.refresh(SNAP)
    assert calls == [VERSIONS, RANKINGS]
    assert (index.patch, index.data_path, index.day) == ("16.24", PATH, "2026-12-20")
    assert index.ratings == {
        1: GlobalStats(1, "16.24", 0.60, 710, 0.05, None, None),
        2: GlobalStats(2, "16.24", 0.42, 399, None, None, None),
    }
    calls.clear()
    assert store.load(SNAP) == index and not calls
    assert store.refresh(SNAP) == index and calls == [VERSIONS]
    assert store.load(replace(SNAP, patch="16.25")) is None


def test_shop_item_additions_are_patch_scoped_and_never_override_catalog():
    snap = replace(SNAP, items={3039: {"id": 3039, "name": "原名"}})
    catalog = aramkit.item_catalog(snap)
    assert catalog[3039] == snap.items[3039]
    assert catalog[124011]["isLegendary"] is True
    assert 124011 not in snap.items
    assert aramkit.item_catalog(replace(snap, patch="16.25")) == snap.items


@pytest.mark.parametrize("entry", [
    OTHER, {**META, "dataPath": OTHER["dataPath"]},
    {**META, "dataPath": PATH + "/../other"}, {**META, "dataDate": "2026-02-30"},
])
def test_bad_version_rejected_before_fetching_payload(server, entry):
    store, routes, calls = server
    routes[VERSIONS]["versions"] = [entry]
    with pytest.raises(ValueError):
        store.refresh(SNAP)
    assert calls == [VERSIONS] and store.load(SNAP) is None


@pytest.mark.parametrize("bad", [
    {"id": 3}, {"id": 1}, {"sampleCount": 0}, {"sampleCount": True},
    {"sampleCount": 400.5}, {"winRate": None}, {"winRate": 55}, {"winRate": float("nan")},
])
def test_invalid_duplicate_or_incomplete_ratings_cannot_replace_last_good(server, bad):
    store, routes, _ = server
    index = store.refresh(SNAP)
    routes[VERSIONS]["versions"] = [{**META, "dataPath": REVISION, "dataDate": "2026-12-21"}]
    new = deepcopy(routes[RANKINGS])
    new["all"][0].update(bad)
    routes[RANKINGS.replace(PATH, REVISION)] = new
    with pytest.raises(ValueError):
        store.refresh(SNAP)
    assert store.load(SNAP) == index


def test_timeout_and_unreadable_or_poisoned_cache(server):
    store, routes, calls = server
    index = store.refresh(SNAP)
    versions = routes[VERSIONS]
    routes[VERSIONS] = requests.Timeout()
    with pytest.raises(requests.Timeout):
        store.refresh(SNAP)
    assert store.load(SNAP) == index
    routes[VERSIONS] = versions
    pointer = store.root / "16.24.json"
    saved = json.loads(pointer.read_text(encoding="utf-8"))
    for raw in ("{", json.dumps({**saved, "meta": OTHER}),
                json.dumps({**saved, "all": saved["all"][:1]})):
        pointer.write_text(raw, encoding="utf-8")
        calls.clear()
        assert store.load(SNAP) is None and not calls
        assert store.refresh(SNAP) == index
        assert calls == [VERSIONS, RANKINGS]


def test_detail_preserves_joint_purchase_order_and_augment_relationships(server):
    store, routes, calls = server
    index = store.refresh(SNAP)
    calls.clear()
    assert store.detail(index, 1, offline=True) is None and not calls
    data = store.detail(index, 1)
    assert store.detail(index, 1) == data == store.detail(index, 1, offline=True)
    assert calls == [f"{DETAILS}/1.json"]
    styles = data["builds"]["unfiltered"]["archetypes"]
    assert styles == [{"key": "ap", "profiles": [{"routes": [{
        "purchaseOrder": [{"id": 33}, {"id": 11}, {"id": 22}],
        "sampleCount": 405, "winRate": 0.49,
    }]}]}]
    compact = data["items"]["unfiltered"]
    original = routes[f"{DETAILS}/1.json"]["items"]["unfiltered"]
    assert compact["slots"]["1"] == original["slots"]["1"]
    assert compact["slots"]["2"] == original["slots"]["2"]
    assert compact["all"] == original["all"]


def test_invalid_hero_id_and_unrelated_patch_rejected_before_any_request(server):
    store, _, calls = server
    index = store.refresh(SNAP)
    calls.clear()
    for cid in (True, -1, 0, "1"):
        with pytest.raises(ValueError):
            store.detail(index, cid)
    with pytest.raises(ValueError):
        store.install_detail(index, 1, hero(True))
    with pytest.raises(ValueError):
        store.prefetch(index, replace(SNAP, patch="16.25"))
    assert not calls and store.detail(index, 1, offline=True) is None


def test_wrong_hero_or_different_data_path_never_reused(server):
    store, routes, calls = server
    index = store.refresh(SNAP)
    routes[f"{DETAILS}/1.json"] = hero(2)
    with pytest.raises(ValueError):
        store.detail(index, 1)
    assert store.detail(index, 1, offline=True) is None
    original = store.install_detail(index, 1, hero(1))
    with pytest.raises(ValueError):
        store.install_detail(index, 1, hero(2))
    assert store.detail(index, 1, offline=True) == original
    path = store.root / PATH / "1.json"
    for raw in ({"dataPath": REVISION, "data": original}, {"dataPath": PATH, "data": hero(2)}):
        path.write_text(json.dumps(raw), encoding="utf-8")
        calls.clear()
        assert store.detail(index, 1, offline=True) is None and not calls
    routes[f"{DETAILS}/1.json"] = hero(1)
    assert store.detail(index, 1) == original
    assert calls == [f"{DETAILS}/1.json"]


def test_same_patch_new_release_isolates_champion_cache(server):
    store, routes, calls = server
    old = store.refresh(SNAP)
    data = store.detail(old, 1)
    routes[VERSIONS]["versions"] = [{**META, "dataPath": REVISION, "dataDate": "2026-12-21"}]
    routes[RANKINGS.replace(PATH, REVISION)] = routes[RANKINGS]
    calls.clear()
    new = store.refresh(SNAP)
    assert store.load(SNAP) == new and new.data_path == REVISION
    assert store.detail(new, 1, offline=True) is None
    assert store.detail(old, 1, offline=True) == data
    assert calls == [VERSIONS, RANKINGS.replace(PATH, REVISION)]


def test_corrupt_detail_and_failed_download_do_not_invalidate_global_index(server):
    store, routes, calls = server
    index = store.refresh(SNAP)
    original = store.detail(index, 1)
    path = store.root / PATH / "1.json"
    path.write_bytes(b"{")
    routes[f"{DETAILS}/1.json"] = requests.Timeout()
    calls.clear()
    assert store.detail(index, 1, offline=True) is None and not calls
    with pytest.raises(requests.Timeout):
        store.detail(index, 1)
    assert store.load(SNAP) == index
    routes[f"{DETAILS}/1.json"] = hero(1)
    assert store.detail(index, 1) == original


@pytest.mark.parametrize("status", [403, 429])
def test_prefetch_stops_on_server_refusal_and_resumes_without_repeats(server, status):
    store, routes, calls = server
    index = store.refresh(SNAP)
    response = requests.Response()
    response.status_code = status
    urls = [f"{DETAILS}/{i}.json" for i in SNAP.champions]
    routes[urls[1]] = requests.HTTPError(response=response)
    calls.clear()
    assert store.prefetch(index, SNAP) == 1 and calls == urls[:2]
    routes[urls[1]] = hero(2)
    calls.clear()
    assert store.prefetch(index, SNAP) == 3 and calls == urls[1:]
    calls.clear()
    assert store.prefetch(index, SNAP) == 3 and not calls


def _base(cid):
    return {"sampleCount": 500 + cid, "winRate": 0.51, "pickRate": 0.03,
            "blueWinRate": 0.52, "redWinRate": 0.5}


def _averages(cid):
    return {**_base(cid), "damageToChampions": 10000, "physicalDamageToChampions": 3000,
            "magicDamageToChampions": 6000, "trueDamageToChampions": 999,
            "healsOnTeammates": 0, "damageShieldedOnTeammates": 850, "timeCcingOthers": 24.7,
            "damageTaken": 21000, "damageSelfMitigated": 14000, "kills": 10.5}


@pytest.fixture
def roster(server):
    store, routes, calls = server
    index = store.refresh(SNAP)
    routes[CHAMPIONS] = {"rows": [
        {"id": cid, "rank": cid, "tier": "S", **_base(cid)} for cid in SNAP.champions
    ]}
    for cid in SNAP.champions:
        routes[f"{DETAILS}/{cid}.json"]["champion"]["stats"] = _averages(cid)
    calls.clear()
    return store, index, routes, calls


def test_roster_one_ranking_then_only_cached_details_enrich_same_release(roster):
    store, index, routes, calls = roster
    assert store.load_champions(index) == {} and not calls
    store.install_detail(index, 1, routes[f"{DETAILS}/1.json"])
    expected = {1: _averages(1), 2: _base(2), 3: _base(3)}
    assert store.refresh_champions(index, SNAP) == expected
    assert calls == [CHAMPIONS]
    calls.clear()
    assert store.load_champions(index) == store.refresh_champions(index, SNAP) == expected
    assert not calls
    assert store.detail(index, 2)["champion"]["stats"] == _averages(2)
    expected[2] = _averages(2)
    assert store.refresh_champions(index, SNAP) == store.load_champions(index) == expected
    assert calls == [f"{DETAILS}/2.json"]


def test_complete_details_rebuild_roster_offline_and_supply_legacy_details(roster):
    store, index, _, calls = roster
    assert store.prefetch(index, SNAP) == 3
    calls.clear()
    expected = {cid: _averages(cid) for cid in SNAP.champions}
    assert store.refresh_champions(index, SNAP) == store.load_champions(index) == expected
    legacy = hero(1)
    legacy["champion"].pop("stats")
    store.install_detail(index, 1, legacy)
    path = store.root / PATH / "1.json"
    old_bytes = path.read_bytes()
    assert store.detail(index, 1, offline=True)["champion"]["stats"] == expected[1]
    assert store.refresh_champions(index, SNAP) == expected
    assert path.read_bytes() == old_bytes and not calls


@pytest.mark.parametrize("bad", [
    {"sampleCount": 700}, {"winRate": 0.49}, {"damageToChampions": 0},
    {"physicalDamageToChampions": 0, "magicDamageToChampions": 0, "trueDamageToChampions": 0},
    {"timeCcingOthers": -1}, {"damageShieldedOnTeammates": True},
    {"healsOnTeammates": float("nan")}, {"trueDamageToChampions": None},
])
def test_bad_or_conflicting_averages_keep_ranking_and_builds(roster, bad):
    store, index, routes, calls = roster
    detail = routes[f"{DETAILS}/1.json"]
    detail["champion"]["stats"].update(bad)
    store.install_detail(index, 1, detail)
    assert store.refresh_champions(index, SNAP)[1] == _base(1)
    assert store.detail(index, 1, offline=True)["items"]["unfiltered"]["all"]
    assert calls == [CHAMPIONS]


@pytest.mark.parametrize("bad", [
    {"id": True}, {"id": 2}, {"id": 10}, {"sampleCount": True}, {"sampleCount": 0},
    {"sampleCount": 1.5}, {"winRate": 55}, {"winRate": float("inf")}, {"winRate": None},
])
def test_roster_rejects_invalid_ranking_before_writing_cache(roster, bad):
    store, index, routes, calls = roster
    routes[CHAMPIONS]["rows"][0].update(bad)
    with pytest.raises(ValueError):
        store.refresh_champions(index, SNAP)
    assert store.load_champions(index) == {} and calls == [CHAMPIONS]


def test_roster_validates_ten_champion_appearances_per_match(server):
    store, routes, calls = server
    snap = replace(SNAP, champions={cid: {} for cid in range(1, 11)})
    routes[VERSIONS]["versions"] = [{**META, "allMatches": 500}]
    index = store.refresh(snap)
    rows = [{"id": cid, "sampleCount": 500, "winRate": 0.5} for cid in snap.champions]
    routes[CHAMPIONS] = {"rows": rows}
    calls.clear()
    rows[0]["sampleCount"] -= 1
    with pytest.raises(ValueError, match="场次"):
        store.refresh_champions(index, snap)
    assert store.load_champions(index) == {}
    rows[0]["sampleCount"] += 1
    assert len(store.refresh_champions(index, snap)) == 10
    assert calls == [CHAMPIONS, CHAMPIONS]


def test_complete_local_roster_with_wrong_total_rechecks_against_one_ranking(server):
    store, routes, calls = server
    snap = replace(SNAP, champions={cid: {} for cid in range(1, 11)})
    routes[VERSIONS]["versions"] = [{**META, "allMatches": 500}]
    index = store.refresh(snap)
    rows = [{"id": cid, "sampleCount": 500, "winRate": 0.51} for cid in snap.champions]
    routes[CHAMPIONS] = {"rows": rows}
    calls.clear()
    for cid in snap.champions:
        detail = hero(cid)
        detail["champion"]["stats"] = {**_averages(cid), "sampleCount": 499 if cid == 1 else 500}
        store.install_detail(index, cid, detail)
    stats = store.refresh_champions(index, snap)
    assert stats[1] == {"sampleCount": 500, "winRate": 0.51}
    assert stats[2] == {**_averages(2), "sampleCount": 500}
    assert store.load_champions(index) == stats and calls == [CHAMPIONS]


def test_roster_isolated_by_release_and_recoverable_after_damage(roster):
    store, first, routes, calls = roster
    expected = store.refresh_champions(first, SNAP)
    second = replace(first, data_path=REVISION, day="2026-12-21")
    url = CHAMPIONS.replace(PATH, REVISION)
    routes[url] = requests.Timeout()
    calls.clear()
    assert store.load_champions(second) == {} and not calls
    with pytest.raises(requests.Timeout):
        store.refresh_champions(second, SNAP)
    assert store.load_champions(first) == expected and calls == [url]
    routes[url] = deepcopy(routes[CHAMPIONS])
    routes[url]["rows"][0]["winRate"] = 0.48
    assert store.refresh_champions(second, SNAP)[1]["winRate"] == 0.48
    assert store.load_champions(first) == expected
    cache = store._champions_path(first)
    raw = json.loads(cache.read_text(encoding="utf-8"))
    for invalid in ("{", json.dumps({**raw, "dataPath": REVISION}),
                    json.dumps({**raw, "rows": raw["rows"][:-1]})):
        calls.clear()
        cache.write_text(invalid, encoding="utf-8")
        assert store.load_champions(first) == {} and not calls
        assert store.refresh_champions(first, SNAP) == expected and calls == [CHAMPIONS]


def test_roster_patch_or_id_mismatch_stops_before_network(roster):
    store, index, _, calls = roster
    for invalid in (replace(SNAP, patch="16.25"), replace(SNAP, champions={1: {}})):
        with pytest.raises(ValueError):
            store.refresh_champions(index, invalid)
    with pytest.raises(ValueError):
        store.refresh_champions(replace(index, data_path=PATH + "/../other"), SNAP)
    assert not calls


def test_only_explicit_online_request_can_upgrade_old_build_cache(roster):
    store, index, routes, calls = roster
    store.refresh_champions(index, SNAP)
    legacy = hero(1)
    legacy["champion"].pop("stats")
    old = store.install_detail(index, 1, legacy)
    path = store.root / PATH / "1.json"
    original = path.read_bytes()
    calls.clear()
    assert store.detail(index, 1)["champion"]["stats"] == _base(1)
    assert store.detail(index, 1, need_stats=True, offline=True)["champion"]["stats"] == _base(1)
    assert store.detail(index, 2, need_stats=True, offline=True) is None
    assert path.read_bytes() == original and not calls

    url = f"{DETAILS}/1.json"
    routes[url]["items"]["unfiltered"]["all"] = []
    upgraded = store.detail(index, 1, need_stats=True)
    assert upgraded["champion"]["stats"] == _averages(1)
    assert upgraded["items"] == old["items"] and upgraded["builds"] == old["builds"]
    assert store.detail(index, 1, offline=True) == store.detail(index, 1, need_stats=True) == upgraded
    assert store.refresh_champions(index, SNAP)[1] == _averages(1)
    assert calls == [url]


@pytest.mark.parametrize("failure", [
    "timeout", "wrong_hero", "missing_stats", "damaged_build", "wrong_count", "wrong_rate",
])
def test_failed_stats_upgrade_leaves_old_build_bytes_and_ranking_intact(roster, failure):
    store, index, routes, calls = roster
    roster_before = store.refresh_champions(index, SNAP)
    store.install_detail(index, 1, hero(1))
    path = store.root / PATH / "1.json"
    original = path.read_bytes()
    before = store.detail(index, 1, offline=True)
    url = f"{DETAILS}/1.json"
    raw = routes[url]
    if failure == "timeout":
        routes[url] = requests.Timeout()
    elif failure == "wrong_hero":
        raw["champion"]["id"] = 2
    elif failure == "missing_stats":
        raw["champion"]["stats"] = _base(1)
    elif failure == "damaged_build":
        raw.pop("builds")
    elif failure == "wrong_count":
        raw["champion"]["stats"]["sampleCount"] += 1
    else:
        raw["champion"]["stats"]["winRate"] = 0.48
    calls.clear()
    with pytest.raises((requests.Timeout, KeyError, ValueError)):
        store.detail(index, 1, need_stats=True)
    assert store.detail(index, 1) == before
    assert path.read_bytes() == original and store.load_champions(index) == roster_before
    assert calls == [url]


def test_prefetch_stats_skips_complete_details_and_roster_and_resumes_after_limit(roster):
    store, index, routes, calls = roster
    store.install_detail(index, 1, routes[f"{DETAILS}/1.json"])
    assert store.refresh_champions(index, SNAP)[1] == _averages(1)
    for cid in (1, 2, 3):
        store.install_detail(index, cid, hero(cid))
    calls.clear()
    assert store.detail(index, 1, need_stats=True)["champion"]["stats"] == _averages(1)
    assert store.prefetch(index, SNAP) == 3 and not calls
    url = f"{DETAILS}/2.json"
    good = routes[url]
    response = requests.Response()
    response.status_code = 429
    routes[url] = requests.HTTPError(response=response)
    assert store.prefetch(index, SNAP, need_stats=True) == 1 and calls == [url]
    assert store.detail(index, 2, offline=True)["items"]["unfiltered"]["all"]
    routes[url] = good
    calls.clear()
    assert store.prefetch(index, SNAP, need_stats=True) == 3
    assert calls == [url, f"{DETAILS}/3.json"]
    calls.clear()
    assert store.prefetch(index, SNAP, need_stats=True) == 3 and not calls
