"""Offline API contract tests with isolated, temporary snapshot directories."""

import json
from base64 import b64decode
from collections import Counter
from pathlib import Path

import pytest
import requests

import data_fetcher as api
from data_fetcher import DataFetcher, GlobalStats, parse_iesdev


CONFIG = "https://data.dtodo.cn/api/client/v1/config"
DATA = "https://data.dtodo.cn/api/client/v1/data"
STATS = "https://data.v2.iesdev.com/api/v1/query_objects/prod/lol/aram_mayhem_augments"
CDN = "https://cdn.dtodo.cn/hextech"


def publish(routes, version="1.2.3", patch="1.2"):
    """Publish a tiny synthetic version, never real user or game data."""
    meta = {"dataVersion": version, "gamePatch": patch}
    routes[CONFIG] = meta
    for resource, rows in {
        "champions": [{"id": 1, "name": "甲"}, {"id": 2, "name": "乙"}],
        "items": [{"id": 3, "name": "丙"}, {"id": 4, "name": ""}],
        "augments": [{"id": 5, "name": "丁"}],
    }.items():
        routes[f"{DATA}/{version}/{resource}.json"] = {
            **meta, "data": rows, "resource": resource, "total": len(rows),
        }
    routes[STATS] = {"data": [{"patch": patch, "augment_id": "5",
                              "stats": {"num_games": 410, "win_rate": 0.51}}]}


@pytest.fixture
def server(monkeypatch, tmp_path):
    routes, calls = {}, []
    publish(routes)

    def get(url, *, timeout, allow_redirects):
        assert allow_redirects is False and all(t > 0 for t in timeout)
        calls.append(url)
        assert url in routes, f"Unexpected request: {url}"
        payload = routes[url]
        if isinstance(payload, Exception):
            raise payload
        response = requests.Response()
        response.status_code = 200
        response._content = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return response

    def block_network(*args, **kwargs):
        pytest.fail("Unexpected network connection")

    monkeypatch.setattr(requests.Session, "send", block_network)
    monkeypatch.setattr(requests, "get", get)
    return DataFetcher(tmp_path), routes, calls


def test_iesdev_patch_latest_snapshot_and_missing_fields():
    base = {"augment_id": "5", "patch": "1.2"}
    latest = {
        **base, "dt": "2026-12-22",
        "stats": {"num_games": "402", "win_rate": "0.512", "pick_rate": 0.1, "tier": 2},
        "augment_stage_stats": [{"stage": 1}],
    }
    rows = [
        latest,
        {**base, "dt": "2026-12-21", "stats": {"num_games": 902}},
        {**latest, "patch": "1.3", "dt": "2026-12-23", "stats": {"num_games": 1000}},
        {**base, "augment_id": 6, "stats": {"tier": 1, "top_champions": []}},
        {**base, "augment_id": 7, "stats": {"win_rate": 54, "num_games": -4,
                                             "pick_rate": False, "augment_stage_stats": {}}},
        {**base, "augment_id": False, "stats": {}},
        {**base, "augment_id": 8, "stats": None}, None,
    ]
    expected = {
        5: GlobalStats(5, "1.2", 0.512, 402, 0.1, 2, [{"stage": 1}]),
        6: GlobalStats(6, "1.2", None, None, None, 1, None),
        7: GlobalStats(7, "1.2", None, None, None, None, {}),
    }
    assert parse_iesdev({"data": rows}, "1.2") == expected
    assert parse_iesdev(rows[::-1], "1.2") == expected
    with pytest.raises(ValueError):
        parse_iesdev({"data": {}}, "1.2")


def test_cache_first_and_same_version_only_updates_stats(server):
    fetcher, routes, calls = server
    assert fetcher.load() is None and calls == []
    snap = fetcher.refresh().snapshot
    assert snap.version == "1.2.3" and snap.patch == "1.2"
    assert snap.updated and snap.stats_updated and snap.stats[5].num_games == 410
    assert snap.items[4]["name"] == ""
    assert calls[0] == CONFIG and calls[-1] == STATS
    assert Counter(calls[1:-1]) == Counter(
        f"{DATA}/1.2.3/{name}.json" for name in ("augments", "champions", "items")
    )
    calls.clear()
    assert DataFetcher(fetcher.root).load() == snap
    assert calls == []

    routes[STATS]["data"][0]["stats"] = {"tier": 4, "top_champions": None}
    result = fetcher.refresh()
    assert calls == [CONFIG, STATS]
    assert result.snapshot.stats[5].num_games is None
    assert "场次未提供" in result.stats_status
    assert fetcher.load() == result.snapshot


def test_offline_distinguishes_empty_cache_and_last_good_snapshot(server):
    fetcher, routes, calls = server
    routes[CONFIG] = requests.Timeout()
    empty = fetcher.refresh()
    assert empty.snapshot is None and "无缓存" in empty.data_status
    publish(routes)
    old = fetcher.refresh().snapshot
    for failure in (requests.ConnectionError(), {"dataVersion": "../1.2.3"}):
        calls.clear()
        routes[CONFIG] = failure
        result = fetcher.refresh()
        assert calls == [CONFIG]
        assert result.snapshot == old == fetcher.load()
        assert "旧缓存" in result.data_status


def test_corrupt_files_are_isolated_and_recoverable(server):
    fetcher, _, calls = server
    snap = fetcher.refresh().snapshot
    calls.clear()
    folder = fetcher.root / snap.version
    (folder / "iesdev.json").write_bytes(b"{")
    recovered = fetcher.load()
    assert recovered.augments == snap.augments and not recovered.stats
    (folder / "items.json").write_bytes(b"{}")
    assert fetcher.load() is None and calls == []
    repaired = fetcher.refresh().snapshot
    assert repaired.items == snap.items and repaired.stats == snap.stats
    assert repaired == fetcher.load()


@pytest.mark.parametrize("failure", [
    requests.Timeout(), {"total": 100}, {"dataVersion": "1.2.3"},
    {"gamePatch": "1.2"}, {"resource": "champions"},
])
def test_partial_or_inconsistent_update_never_switches_version(server, failure):
    fetcher, routes, _ = server
    old = fetcher.refresh().snapshot
    publish(routes, "1.3.0", "1.3")
    url = f"{DATA}/1.3.0/items.json"
    routes[url] = failure if isinstance(failure, Exception) else {**routes[url], **failure}
    result = fetcher.refresh(old)
    assert "旧缓存" in result.data_status
    assert fetcher.load() == result.snapshot == old


def test_failed_pointer_replace_leaves_previous_version_readable(server, monkeypatch):
    fetcher, routes, _ = server
    old = fetcher.refresh().snapshot
    publish(routes, "1.3.0", "1.3")
    replace = api.os.replace

    def locked(src, dst):
        if Path(dst) == fetcher.root / "current.json":
            raise PermissionError("simulated lock")
        replace(src, dst)

    monkeypatch.setattr(api.os, "replace", locked)
    assert fetcher.refresh().snapshot == old == fetcher.load()


def test_iesdev_outage_keeps_same_patch_stats_but_never_copies_across_patches(server):
    fetcher, routes, _ = server
    old = fetcher.refresh().snapshot
    routes[STATS] = requests.Timeout()
    stale = fetcher.refresh()
    assert stale.snapshot == old and "旧统计" in stale.stats_status

    publish(routes, "1.3.0", "1.3")
    routes[STATS]["data"][0]["patch"] = "1.2"
    current = fetcher.refresh()
    assert current.snapshot.version == "1.3.0"
    assert current.snapshot.stats == {} and "不可用" in current.stats_status
    assert current.snapshot == fetcher.load()


def test_detail_is_lazy_validated_and_cached_by_version(server):
    fetcher, routes, calls = server
    old = fetcher.refresh().snapshot
    calls.clear()
    assert fetcher.detail(old, 1, offline=True) is None
    assert fetcher.detail(old, 999) is None
    assert calls == []

    url = f"{DATA}/1.2.3/champions/1.json"
    valid = {"dataVersion": "1.2.3", "championId": 1, "champion": {"id": 1}, "augments": []}
    for mismatch in ({"dataVersion": "1.2.2"}, {"championId": 2}, {"champion": {"id": 2}},
                     {"augments": [None]}, {"items": [{}]}, {"augments": [{"id": -1}]}):
        routes[url] = {**valid, **mismatch}
        with pytest.raises(ValueError):
            fetcher.detail(old, 1)
        assert fetcher.detail(old, 1, offline=True) is None
    calls.clear()
    routes[url] = valid
    assert fetcher.detail(old, 1) == fetcher.detail(old, 1) == valid
    assert calls == [url]

    publish(routes, "1.3.0", "1.3")
    current = fetcher.refresh().snapshot
    assert fetcher.detail(current, 1, offline=True) is None
    assert fetcher.detail(old, 1, offline=True) == valid


def test_prefetch_shards_and_download_only_uncovered_details(server):
    fetcher, routes, calls = server
    snap = fetcher.refresh().snapshot
    prefix = f"{DATA}/1.2.3"
    routes[f"{prefix}/manifest.json"] = {
        "dataVersion": "1.2.3", "files": [
            {"path": "champion-shards/0.json"}, {"path": "champion-shards/index.json"},
            {"path": "champion-shards/../other.json"},
        ],
    }
    routes[f"{prefix}/champion-shards/0.json"] = {
        "dataVersion": "1.2.3", "champions": {"1": {"champion": {"id": 1}, "augments": []}},
    }
    routes[f"{prefix}/champions/2.json"] = {"dataVersion": "1.2.3", "championId": 2, "augments": []}
    calls.clear()
    assert fetcher.prefetch(snap) == (2, 0)
    assert calls == [f"{prefix}/manifest.json", f"{prefix}/champion-shards/0.json",
                     f"{prefix}/champions/2.json"]
    for cid in (1, 2):
        assert fetcher.detail(snap, cid, offline=True)["championId"] == cid


def test_only_advertised_aramgg_icons_are_fetched_and_cached(server):
    fetcher, routes, calls = server
    url = f"{CDN}/item-icons/3.png"
    item = {"id": 3, "iconUrl": url}
    assert not fetcher.ensure_icon("item", {**item, "iconUrl": "https://example.invalid/3.png"})
    assert not fetcher.ensure_icon("champion", item)
    assert not fetcher.ensure_icon("other", item)
    assert calls == []
    routes[url] = b"<html>not an image</html>"
    assert not fetcher.ensure_icon("item", item)
    assert not fetcher.icon("item", 3).exists()
    routes[url] = b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
        "+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    assert fetcher.ensure_icon("item", item) and fetcher.ensure_icon("item", item)
    assert calls == [url, url]
    assert fetcher.icon("item", 3).read_bytes() == routes[url]
