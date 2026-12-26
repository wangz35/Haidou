"""Local-only tests for the zh-TW names bundle and OCR aliases."""

from copy import deepcopy
from dataclasses import replace
import json
import sys

import pytest
import requests

import language_store as lang
from data_fetcher import Snapshot
from language_store import LanguageStore, TaiwanNames


@pytest.fixture
def snap():
    return Snapshot(
        version="16.24.5", patch="16.24", updated="test",
        champions={4: {"id": 4, "alias": "TwistedFate", "name": "崔斯特", "title": "卡牌大师"}},
        augments={
            1002: {"id": 1002, "key": "ARAM_ApexInventor", "name": "尖端发明家",
                   "rarity": 1, "rarityName": "gold"},
            3150: {"id": 3150, "key": "Upgrade_Stormsurge", "name": "升级：风暴狂涌",
                   "rarity": 1, "rarityName": "gold"},
        },
        items={1001: {"id": 1001, "name": "鞋子"}, 2008: {"id": 2008, "name": ""}},
    )


def documents(snap):
    result = {}
    for resource in ("champions", "augments", "items"):
        rows = deepcopy(list(getattr(snap, resource).values()))
        result[resource] = {
            "locale": "zh-TW", "resource": resource, "total": len(rows), "data": rows,
            "dataVersion": snap.version, "gamePatch": snap.patch,
        }
    result["champions"]["data"][0].update(name="逆命", title=" 卡牌大師", stats={"winRate": 0.5})
    result["augments"]["data"][0].update(name="頂尖發明家", tooltip="不写入缓存")
    result["augments"]["data"][1].update(name="升級雷霆風暴")
    return result


@pytest.fixture(autouse=True)
def block_remote(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("The test unexpectedly attempted a remote request")

    monkeypatch.setattr(requests.Session, "send", unexpected)
    monkeypatch.setattr(lang, "_get_json", unexpected)


def test_refresh_uses_only_matching_tw_resources_then_reuses_compact_cache(tmp_path, snap, monkeypatch):
    fetcher = LanguageStore(tmp_path)
    base = "https://data.dtodo.cn/api/client/v1/data/16.24.5/zh-TW"
    urls = {f"{base}/{k}.json": doc for k, doc in documents(snap).items()}
    monkeypatch.setattr(lang, "_get_json", urls.pop)
    assert fetcher.load(snap) is None
    names = fetcher.refresh(snap)
    assert not urls
    assert names.champions == {4: {"name": "逆命", "title": "卡牌大師"}}
    assert names.augments == {1002: "頂尖發明家", 3150: "升級雷霆風暴"}
    assert names.items == {1001: "鞋子", 2008: "", 3039: "終末戰戟", 124011: "破曉綻放之劍"}
    assert LanguageStore(tmp_path).load(snap) == fetcher.refresh(snap) == names
    payload = json.loads((tmp_path / "16.24.5" / "zh-TW.json").read_text(encoding="utf-8"))
    assert payload["champions"] == {"4": {"name": "逆命", "title": "卡牌大師"}}
    assert payload["augments"]["1002"] == "頂尖發明家"
    assert snap.champions[4]["name"] == "崔斯特"


def test_patch_extras_never_replace_localized_rows_or_leak_to_new_patches(tmp_path, snap):
    store = LanguageStore(tmp_path)
    snap.items[3039] = {"id": 3039, "name": "原始装备"}
    docs = documents(snap)
    docs["items"]["data"][-1]["name"] = "資料來源的名稱"
    assert store.install(snap, docs).items[3039] == "資料來源的名稱"
    newer = replace(snap, version="17.1.0", patch="17.1")
    assert store.load(newer) is None
    current = store.install(newer, documents(newer))
    assert set(current.items) == set(snap.items) and 124011 not in current.items


@pytest.mark.parametrize("key,field,value", [
    ("champions", "alias", "Annie"), ("champions", "title", None),
    ("augments", "key", "another"), ("augments", "rarity", 2),
    ("augments", "rarity", True), ("augments", "rarityName", "silver"),
    ("augments", "name", " "), ("items", "id", 99), ("items", "name", ""),
])
def test_wrong_identity_or_invalid_name_cannot_overwrite_bundle(tmp_path, snap, key, field, value):
    store = LanguageStore(tmp_path)
    good = store.install(snap, documents(snap))
    docs = documents(snap)
    docs[key]["data"][0][field] = value
    with pytest.raises(ValueError):
        store.install(snap, docs)
    assert store.load(snap) == good


@pytest.mark.parametrize("field,value", [
    ("locale", "zh-CN"), ("dataVersion", "16.24.4"), ("gamePatch", "16.23"),
    ("resource", "champions"), ("total", 8),
])
def test_wrong_resource_metadata_rejected_before_write(tmp_path, snap, field, value):
    docs = documents(snap)
    docs["items"][field] = value
    with pytest.raises(ValueError):
        LanguageStore(tmp_path).install(snap, docs)
    assert not (tmp_path / snap.version / "zh-TW.json").exists()


def test_partial_download_and_invalid_version_are_safe(tmp_path, snap, monkeypatch):
    store = LanguageStore(tmp_path)
    invalid = replace(snap, version="../16.24.5")
    assert store.load(invalid) is None
    with pytest.raises(ValueError):
        store.refresh(invalid)

    def fail_items(url):
        if url.endswith("/items.json"):
            raise requests.Timeout()
        return documents(snap)[url.rsplit("/", 1)[1].removesuffix(".json")]

    monkeypatch.setattr(lang, "_get_json", fail_items)
    with pytest.raises(requests.Timeout):
        store.refresh(snap)
    assert store.load(snap) is None
    assert not (tmp_path / snap.version / "zh-TW.json").exists()


def test_invalid_local_cache_is_never_used(tmp_path, snap):
    store = LanguageStore(tmp_path)
    store.install(snap, documents(snap))
    path = tmp_path / snap.version / "zh-TW.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    for edit in [{"locale": "en-US"}, {"gamePatch": "16.23"}, {"dataVersion": "16.24.6"},
                 {"champions": {"4": {}}}, {"augments": {}}, {"items": []}]:
        path.write_text(json.dumps({**raw, **edit}), encoding="utf-8")
        assert store.load(snap) is None
    path.write_bytes(b"{")
    assert store.load(snap) is None


def test_unambiguous_aliases_preserve_punctuation_and_ignore_disabled_rows(snap, monkeypatch):
    monkeypatch.setattr(lang, "_simplify", lambda text: text)
    names = TaiwanNames({}, {1002: "甲", 3150: "甲！"}, {})
    assert names.ocr_aliases(snap) == {"甲": "尖端发明家", "甲！": "升级：风暴狂涌"}
    names.augments[1002] = "甲 !"
    assert names.ocr_aliases(snap) == {}
    snap.augments[3150]["enabled"] = False
    assert names.ocr_aliases(snap) == {"甲 !": "尖端发明家"}


def test_simplified_alias_collision_cannot_hijack_official_name(snap, monkeypatch):
    monkeypatch.setattr(lang, "_simplify", lambda text: "尖端发明家")
    names = TaiwanNames({}, {1002: "頂尖發明家", 3150: "升級雷霆風暴"}, {})
    assert names.ocr_aliases(snap) == {"頂尖發明家": "尖端发明家", "升級雷霆風暴": "升级：风暴狂涌"}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows NLS")
def test_windows_nls_supports_glyph_conversion_with_different_regional_words(tmp_path, snap):
    aliases = LanguageStore(tmp_path).install(snap, documents(snap)).ocr_aliases(snap)
    assert aliases["頂尖發明家"] == aliases["顶尖发明家"] == "尖端发明家"
    assert aliases["升級雷霆風暴"] == aliases["升级雷霆风暴"] == "升级：风暴狂涌"
