"""Versioned, public, all-bracket ARAMKit statistics. https://aramkit.com/en-US/terms"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import logging
from pathlib import Path
import re
import time

from data_fetcher import CACHE, ERRORS, GlobalStats, Snapshot, _get_json, _read, _save, count, rate

HOST = "https://data.aramkit.com"
VERSIONS = f"{HOST}/data/versions.json"
LOG = logging.getLogger(__name__)


def item_catalog(snap: Snapshot) -> dict[int, dict]:
    """Only two missing shop items, checked against Data Dragon 16.24.1 (map 12).

    Do not treat augment rewards like Wooglet's Witchcap as purchasable.
    """
    if snap.patch != "16.24":
        return snap.items
    result = snap.items.copy()
    for iid, name, tags in ((3039, "阿塔玛的清算", ["Health", "CriticalStrike"]),
                            (124011, "花晓之剑", ["Health", "SpellDamage", "OnHit", "AbilityHaste"])):
        result.setdefault(iid, {"id": iid, "name": name, "categories": tags, "isLegendary": True})
    return result


@dataclass(frozen=True)
class KitIndex:
    patch: str
    data_path: str
    day: str
    ratings: dict[int, GlobalStats]
    champion_ids: frozenset[int] = frozenset()
    all_matches: int | None = None


def _validate_path(key: str, patch: str) -> None:
    if (not re.fullmatch(r"\d+\.\d+", patch)
            or not re.fullmatch(r"data/" + re.escape(patch) + r"-\d{8}-[a-zA-Z0-9]+", key)):
        raise ValueError("ARAMKit 版本或资源路径不匹配")


def _entry(meta: dict, patch: str) -> tuple[str, str]:
    key = meta["dataPath"]
    if meta["version"] != patch:
        raise ValueError("ARAMKit 补丁不匹配")
    _validate_path(key, patch)
    day = date.fromisoformat(meta["dataDate"]).isoformat()
    return key, day


def _index(meta: dict, rows: list, snap: Snapshot) -> KitIndex:
    key, day = _entry(meta, snap.patch)
    ratings = {}
    for row in rows:
        aid, games = count(row["id"]), count(row["sampleCount"])
        wr = rate(row["winRate"])
        if not aid or not games or wr is None or aid in ratings:
            raise ValueError("ARAMKit 全局字段缺失或重复")
        ratings[aid] = GlobalStats(aid, snap.patch, wr, games, rate(row.get("pickRate")), None, None)
    expected = {aid for aid, a in snap.augments.items() if a.get("enabled") is not False}
    if not expected or not expected.issubset(ratings):
        raise ValueError("ARAMKit 同补丁全局榜不完整")
    matches = meta.get("allMatches")
    if matches is not None and (type(matches) is not int or matches <= 0):
        raise ValueError("ARAMKit 全分段总场次无效")
    return KitIndex(snap.patch, key, day, ratings, frozenset(snap.champions), matches)


_DAMAGE = ("physicalDamageToChampions", "magicDamageToChampions", "trueDamageToChampions")
_IMPACT = (*_DAMAGE, "damageToChampions", "healsOnTeammates",
           "damageShieldedOnTeammates", "timeCcingOthers")
_RATES = ("winRate", "pickRate", "blueWinRate", "redWinRate", "killParticipation", "damageShare")


def _champion_stats(stats: dict) -> dict:
    """Keep raw per-game averages. The rankings only have counts and rates."""
    games = stats["sampleCount"]
    if type(games) is not int or games <= 0 or "winRate" not in stats or "id" in stats:
        raise ValueError("ARAMKit 英雄胜率或样本量缺失")
    for name, value in stats.items():
        if (type(value) not in (int, float) or not 0 <= value < float("inf")
                or (name in _RATES and value > 1)):
            raise ValueError("ARAMKit 英雄统计字段无效")
    if any(k in stats for k in _IMPACT):
        # 分项和与总伤害可能存在差异，不能反推出缺失分项，也不能用零作分母。
        if (not all(k in stats for k in _IMPACT) or not stats["damageToChampions"]
                or not sum(stats[k] for k in _DAMAGE)):
            raise ValueError("ARAMKit 英雄伤害或辅助数据不完整")
    return stats


def _champion_rows(index: KitIndex, rows: list) -> dict[int, dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("ARAMKit 英雄榜为空")
    result = {}
    for row in rows:
        cid = row["id"]
        if type(cid) is not int or cid <= 0 or cid in result:
            raise ValueError("ARAMKit 英雄编号无效或重复")
        result[cid] = _champion_stats({k: v for k, v in row.items() if k not in ("id", "tier", "rank")})
    if index.champion_ids and result.keys() != index.champion_ids:
        raise ValueError("ARAMKit 英雄名单与当前版本不一致")
    # 每场十个出场记录。拒绝不完整的榜单和 high 等其他分段的数据。
    if index.all_matches and sum(s["sampleCount"] for s in result.values()) != 10 * index.all_matches:
        raise ValueError("ARAMKit 英雄榜与全分段总场次不符")
    return result


def _compatible(base: dict, detail: dict) -> bool:
    return all(base.get(k, value) == value for k, value in detail.items())


def _compact(doc: dict, cid: int) -> dict:
    """Keep joint rows intact. Never use archetype/itemSet rates for ordered routes."""
    if (type(doc["champion"]["id"]) is not int or doc["champion"]["id"] != cid
            or type(cid) is not int or cid <= 0):
        raise ValueError("ARAMKit 英雄不匹配")
    raw = doc["items"]["unfiltered"]
    styles = doc["builds"]["unfiltered"]["archetypes"]
    if not isinstance(styles, list) or not isinstance(raw["all"], list):
        raise ValueError("ARAMKit 英雄字段不完整")
    builds = []
    for style in styles:
        profiles = []
        for profile in style["profiles"]:
            routes = []
            for row in profile["routes"]:
                ids = [{"id": i["id"]} for i in row["purchaseOrder"]]
                routes.append({"purchaseOrder": ids, "sampleCount": row["sampleCount"],
                               "winRate": row["winRate"]})
            profiles.append({"routes": routes})
        builds.append({"key": style["key"], "profiles": profiles})
    items = {"all": raw["all"], "slots": {}}
    for slot in ("1", "2", "3"):
        rows = raw["slots"].get(slot, [])
        items["slots"][slot] = [i for i in rows if slot == "1" or i.get("augmentSpecific")]
    champion = {"id": cid}
    try:
        champion["stats"] = _champion_stats(doc["champion"]["stats"])
    except ERRORS:
        # 旧压缩缓存仅保留 id。英雄统计缺失不影响原有出装与联动。
        pass
    return {"champion": champion, "items": {"unfiltered": items},
            "builds": {"unfiltered": {"archetypes": builds}}}


class KitStore:
    def __init__(self, root: Path = CACHE):
        self.root = Path(root) / "aramkit"

    def _pointer(self, snap):
        if not re.fullmatch(r"\d+\.\d+", snap.patch):
            raise ValueError("无效补丁号")
        return self.root / (snap.patch + ".json")

    def load(self, snap: Snapshot) -> KitIndex | None:
        try:
            saved = _read(self._pointer(snap))
            return _index(saved["meta"], saved["all"], snap)
        except ERRORS:
            return None

    def install(self, snap: Snapshot, meta: dict, payload: dict) -> KitIndex:
        rows = [{k: r.get(k) for k in ("id", "sampleCount", "winRate", "pickRate")}
                for r in payload["all"]]
        index = _index(meta, rows, snap)
        _save(self._pointer(snap), {"meta": meta, "all": rows})
        return index

    def refresh(self, snap: Snapshot) -> KitIndex:
        versions = _get_json(VERSIONS)
        meta = next((v for v in versions["versions"] if v.get("version") == snap.patch), None)
        if not meta:
            raise ValueError("ARAMKit 暂无同补丁数据")
        key, _ = _entry(meta, snap.patch)
        cached = self.load(snap)
        if cached and cached.data_path == key:
            return cached
        return self.install(snap, meta, _get_json(f"{HOST}/{key}/stats/all/augment-rankings.json"))

    def _champions_path(self, index: KitIndex) -> Path:
        _validate_path(index.data_path, index.patch)
        return self.root / f"champions-{Path(index.data_path).name}.json"

    def load_champions(self, index: KitIndex) -> dict[int, dict]:
        """Read the roster for this exact immutable release without any network access."""
        try:
            saved = _read(self._champions_path(index))
            if saved["dataPath"] == index.data_path:
                return _champion_rows(index, saved["rows"])
        except ERRORS:
            pass
        return {}

    def _save_champions(self, index: KitIndex, stats: dict[int, dict]) -> dict[int, dict]:
        rows = [{"id": cid, **s} for cid, s in sorted(stats.items())]
        result = _champion_rows(index, rows)
        _save(self._champions_path(index), {"dataPath": index.data_path, "rows": rows})
        return result

    def refresh_champions(self, index: KitIndex, snap: Snapshot) -> dict[int, dict]:
        """Use one all-bracket ranking at most. Never download individual heroes here."""
        if (index.patch != snap.patch or not snap.champions
                or (index.champion_ids and index.champion_ids != snap.champions.keys())):
            raise ValueError("ARAMKit 英雄名单与当前版本不一致")
        _validate_path(index.data_path, index.patch)
        cached = self.load_champions(index)
        local = {}
        for cid in snap.champions:
            if "damageToChampions" in cached.get(cid, {}):
                continue
            doc = self._cached_detail(index, cid)
            if doc and "stats" in doc["champion"]:
                local[cid] = doc["champion"]["stats"]
        if not cached and local.keys() == snap.champions.keys():
            try:
                return self._save_champions(index, local)
            except ValueError:
                # 本地详情齐全但全分段总场次校验失败，改由榜单逐个核对。
                LOG.warning("ARAMKit 本地英雄统计未通过全量校验，重新核对同版榜单")
        stats = cached.copy()
        if not cached:
            payload = _get_json(f"{HOST}/{index.data_path}/stats/all/champion-rankings.json")
            stats = _champion_rows(index, payload["rows"])
            if stats.keys() != snap.champions.keys():
                raise ValueError("ARAMKit 同补丁英雄榜不完整")
        for cid, detail in local.items():
            # 只合并同英雄、同分母、同胜率的详情。冲突时保留榜单的基础统计。
            base = stats.get(cid, {})
            if _compatible(base, detail):
                stats[cid] = {**base, **detail}
        return cached if stats == cached else self._save_champions(index, stats)

    def _path(self, index, cid):
        _validate_path(index.data_path, index.patch)
        if type(cid) is not int or cid <= 0:
            raise ValueError("无效英雄")
        return self.root / index.data_path / f"{cid}.json"

    def install_detail(self, index: KitIndex, cid: int, raw: dict) -> dict:
        doc = _compact(raw, cid)
        _save(self._path(index, cid), {"dataPath": index.data_path, "data": doc})
        return doc

    def _cached_detail(self, index: KitIndex, cid: int) -> dict | None:
        path = self._path(index, cid)
        try:
            saved = _read(path)
            if saved["dataPath"] == index.data_path:
                return _compact(saved["data"], cid)
        except ERRORS:
            pass
        return None

    def detail(self, index: KitIndex, cid: int, *, offline: bool = False,
               need_stats: bool = False) -> dict | None:
        """Only explicit online requests may upgrade cached builds missing per-game averages."""
        doc = self._cached_detail(index, cid)
        stats = doc["champion"].get("stats", {}) if doc else {}
        if need_stats or (doc and not stats):
            base = self.load_champions(index).get(cid, {})
            if base:
                stats = {**base, **stats} if _compatible(base, stats) else base
                if doc:
                    doc["champion"]["stats"] = stats
        if offline or (doc and (not need_stats or "damageToChampions" in stats)):
            return doc
        raw = _get_json(f"{HOST}/{index.data_path}/stats/all/champion-details/{cid}.json")
        if need_stats:
            # 先核对完整详情和同版本榜单。失败时绝不覆盖旧出装，也不吞掉限流异常。
            fresh = _compact(raw, cid)["champion"].get("stats", {})
            if "damageToChampions" not in fresh or not _compatible(stats, fresh):
                raise ValueError("ARAMKit 英雄详情缺少指标或与同版榜单冲突")
            if doc:
                doc["champion"]["stats"] = fresh
                raw = doc
        return self.install_detail(index, cid, raw)

    def prefetch(self, index: KitIndex, snap: Snapshot, *, need_stats: bool = False) -> int:
        """Optional serial sync. Skip every hero already covered at the requested level."""
        if index.patch != snap.patch:
            raise ValueError("ARAMKit 补丁不匹配")
        roster = self.load_champions(index) if need_stats else {}
        total = 0
        for cid in snap.champions:
            doc = self._cached_detail(index, cid)
            base = roster.get(cid, {})
            stats = doc["champion"].get("stats", {}) if doc else {}
            if doc and (not need_stats or "damageToChampions" in base
                        or ("damageToChampions" in stats and _compatible(base, stats))):
                total += 1
                continue
            try:
                self.detail(index, cid, need_stats=need_stats)
                total += 1
            except ERRORS as exc:
                LOG.warning("ARAMKit 英雄 %s 暂不可用 %s", cid, exc)
                if getattr(getattr(exc, "response", None), "status_code", None) in (403, 429):
                    break
            time.sleep(2.5)
        return total
