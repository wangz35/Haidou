"""只聚合有共同分母的出装数据。所有概率均为 0 到 1 的小数。

16.24.4 的 items 和单件 coreItems 是全局出装频次，没有购买顺序。
若源提供顺序，接收 firstItems / position=1、按先后排列的 itemIds，
以及有完整上游路径的 itemExtensions。独立的 A+B、B+C、C+D 不能
确定 P(胜利 | A,B,C,D)，不可拼接或相乘。

ARAMKit 提供 purchaseOrder 对应的前三件成装联合统计。itemSet 不含
购买顺序，laterItems 不限定第四件，两者均不可代替顺序路径。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from math import isfinite


MIN_GAMES = 400


@dataclass(frozen=True, slots=True)
class ItemStat:
    item_id: int
    win_rate: float | None
    pick_rate: float | None
    games: int | None
    slot: int | None = None
    # Only an augmentSpecific row can supply these same-augment comparisons.
    # Both are fractions. A delta of 0.0541 means +5.41 percentage points.
    without_item_win_rate: float | None = None
    synergy_delta: float | None = None

    @property
    def low_sample(self) -> bool:
        return self.games is None or self.games < MIN_GAMES


@dataclass(frozen=True, slots=True)
class Combo:
    item_ids: tuple[int, ...]
    win_rate: float
    games: int | None
    minutes: float | None


@dataclass(frozen=True, slots=True)
class BuildReport:
    first: ItemStat | None = None
    combos: tuple[Combo, ...] = ()
    singles: tuple[ItemStat, ...] = ()
    direction: str = ""
    note: str = ""
    source: str = ""
    synergies: dict[int, tuple[ItemStat, ...]] = field(default_factory=dict)


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if isfinite(number) and number >= 0 else None


def _integer(value) -> int | None:
    value = _number(value)
    return int(value) if value is not None and value.is_integer() else None


def _rate(value) -> float | None:
    value = _number(value)
    return value if value is not None and value <= 1 else None


def _catalog(items) -> dict[int, Mapping]:
    if isinstance(items, Mapping):
        items = items.get("data", items)
    rows = items.items() if isinstance(items, Mapping) else ((None, item) for item in items)
    return {key: row for k, row in rows if isinstance(row, Mapping)
            and (key := _integer(row.get("id", k)))}


def _legendary(item: Mapping, catalog: Mapping) -> bool:
    # items.json 没有统一的传说标志。排除鞋、消耗品、起始装及散件。
    if item.get("isBoots") or {"Boots", "Trinket", "Consumable", "Lane", "Jungle"}.intersection(
        item.get("categories") or ()
    ):
        return False
    if isinstance(item.get("isLegendary"), bool):
        return item["isLegendary"]
    price = _number(item.get("priceTotal")) or 0
    # 等价转化（例如耳语头环 → 歌之权冠）也属于成装。
    return price >= 1500 and all(
        _number(catalog.get(_integer(target), {}).get("priceTotal")) == price
        for target in item.get("to") or ()
    )


def _in_scope(row: Mapping, patch: str | None) -> bool:
    version = row.get("gamePatch") or row.get("patch")
    return (not patch or not version or patch == version) and str(row.get("queueId", 2400)) == "2400"


def _branches(rows, patch, parent=()):
    """扩展只继承本节点明确给出的条件，绝不在不同分支间猜测前序。"""
    for row in rows or ():
        if not isinstance(row, Mapping) or not _in_scope(row, patch) or row.get("isBoots"):
            continue
        prefix = row.get("prefixItemIds", row.get("coreItemIds", parent))
        suffix = row.get("itemIds") or [row.get("itemId", row.get("id"))]
        if not isinstance(prefix, (list, tuple)) or not isinstance(suffix, (list, tuple)):
            continue
        prefix = tuple(map(_integer, prefix))
        suffix = tuple(map(_integer, suffix))
        # 扩展有两种写法，给出完整路径或只给出下一段。
        path = suffix if suffix[:len(prefix)] == prefix else prefix + suffix
        if not all(path):
            continue
        stats = row.get("stats") or {}
        if isinstance(stats, Mapping) and _in_scope(stats, patch):
            yield path, {**row, **stats}
        yield from _branches(row.get("itemExtensions"), patch, path)


def _observations(detail: Mapping):
    primary = detail.get("build") or {}
    if not isinstance(primary, Mapping):
        primary = {}
    patch = detail.get("gamePatch") or primary.get("patch") or detail.get("patch")
    # 同一份汇总常同时出现在 build、builds[0]，不可重复计数。
    builds = [b for b in detail.get("builds") or [primary]
              if isinstance(b, Mapping) and _in_scope(b, patch)]
    overall = [b for b in builds if b.get("role") == "ALL"]
    for source in [detail, *(overall or builds)]:
        if not _in_scope(source, patch):
            continue
        for key in ("items", "firstItems", "coreItems", "situationalItems",
                    "fullItems", "itemCombinations", "itemExtensions"):
            for path, row in _branches(source.get(key), patch):
                position = _integer(row.get("position"))
                first = key == "firstItems" or position == 1
                standalone = key != "itemExtensions" and position in (None, 1)
                yield path, row, first, standalone


def _time(row: Mapping) -> float | None:
    # 只读取单位明确的时间，不能根据价格外推。
    minutes = _number(row.get("completionMinutes")) or _number(row.get("averageCompletionMinutes"))
    seconds = _number(row.get("completionSeconds"))
    return minutes or (seconds / 60 if seconds else None)


def _combine(paths: dict[tuple, list[Combo]]) -> Iterable[Combo]:
    """同一有序组合下，取互不包含的路径，按场次加权汇总胜率。"""
    groups = defaultdict(list)
    for ids, rows in paths.items():
        # 若已知 A→B→C→D 整体统计，不再叠加其第五件分支。
        if not any(ids[:n] in paths for n in range(4, len(ids))):
            groups[ids[:4]].extend(rows)
    for ids, rows in groups.items():
        if len(rows) == 1:
            yield rows[0]
            continue
        if any(r.games is None for r in rows):
            continue  # 多个分支缺分母，无法用简单平均数代替。
        games = sum(r.games for r in rows)
        rate = sum(r.win_rate * r.games for r in rows) / games
        minutes = None
        if all(r.minutes is not None for r in rows):
            minutes = sum(r.minutes * r.games for r in rows) / games
        yield Combo(ids, rate, games, minutes)


_ATTRIBUTES = {
    "SpellDamage": "法强", "Damage": "攻击", "CriticalStrike": "暴击",
    "ArmorPenetration": "物穿", "MagicPenetration": "法穿", "AttackSpeed": "攻速",
    "Health": "生命", "Armor": "护甲", "SpellBlock": "魔抗", "OnHit": "攻击特效",
    "ManaRegen": "回蓝", "LifeSteal": "吸血", "AbilityHaste": "技能急速",
}


def _direction(ids, catalog):
    counts = Counter(tag for item_id in ids for tag in catalog[item_id].get("categories") or ())
    ranked = sorted((tag for tag in _ATTRIBUTES if counts[tag]), key=counts.get, reverse=True)
    return " · ".join(_ATTRIBUTES[tag] for tag in ranked[:2])


def _by_win_rate(item: ItemStat):
    return -item.win_rate, -(item.games or 0), item.item_id


def _common_items(items: Iterable[ItemStat]) -> tuple[ItemStat, ...]:
    return tuple(sorted(items, key=lambda x: (
        x.pick_rate is None, -(x.pick_rate or 0), -(x.games or 0), x.item_id
    ))[:5])


def _best_paths(combos: Iterable[Combo]) -> tuple[Combo, ...]:
    # 三件和四件的完成条件不同，不能放在同一榜中竞争。
    rows = list(combos)
    size = max((len(row.item_ids) for row in rows), default=0)
    return tuple(sorted((r for r in rows if len(r.item_ids) == size),
                        key=lambda r: (-r.win_rate, -(r.games or 0), r.item_ids))[:5])


_ARCHETYPES = {
    "ap": "法术输出", "ad": "物理输出", "on_hit": "攻击特效", "tank": "坦克",
    "bruiser": "战士", "crit": "暴击", "lethality": "穿甲", "hybrid": "混合输出",
    "utility": "功能辅助", "support": "辅助", "enchanter": "护盾治疗",
}


def _obj(value) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _rows(value) -> Iterable[Mapping]:
    if isinstance(value, (list, tuple)):
        yield from (row for row in value if isinstance(row, Mapping))


def _kit_item(iid: int, row: Mapping, slot: int | None = None) -> ItemStat | None:
    games = _integer(row.get("sampleCount"))
    rate = _rate(row.get("winRate"))
    if games and rate is not None:
        return ItemStat(iid, rate, _rate(row.get("pickRate")), games, slot)
    return None


def _kit_pair(iid: int, row: Mapping, slot: int | None) -> ItemStat | None:
    """Compare this item with its own control under the same hero and augment.

    The parent item's rate, withoutAugmentWinRate and interaction have different
    denominators. No sample count for the control or purchase time is inferred.
    """
    joint = _kit_item(iid, row, slot)
    baseline = _rate(row.get("withoutItemWinRate"))
    if joint is None or baseline is None:
        return joint
    difference = joint.win_rate - baseline
    # Each source field is independently rounded to 4 decimal places. The
    # supplied signed delta can differ by one last digit from subtraction.
    if "synergyDelta" in row:
        raw = row["synergyDelta"]
        try:
            delta = float(raw) if not isinstance(raw, bool) else None
        except (TypeError, ValueError, OverflowError):
            delta = None
        if delta is not None and not (
            -1 <= delta <= 1 and abs(delta - difference) <= 0.0001 + 1e-12
        ):
            delta = None
    else:
        delta = round(difference, 12)
    return ItemStat(iid, joint.win_rate, joint.pick_rate, joint.games, slot, baseline, delta)


def _kit_items(items: Mapping, finished: set[int]):
    slots = _obj(items.get("slots"))
    first_items, singles = [], {}
    linked = defaultdict(dict)
    for slot in (None, 1, 2, 3):
        rows = slots.get(str(slot)) if slot else items.get("all")
        for row in _rows(rows):
            iid = _integer(row.get("id"))
            if iid not in finished:
                continue
            stat = _kit_item(iid, row, slot)
            if stat and not stat.low_sample:
                if slot == 1:
                    first_items.append(stat)
                elif slot is None:
                    singles[iid] = stat
            # 无位置的联合统计也会被复制到各个 slots，不能当作指定位置的观测。
            for pair in _rows(row.get("augmentSpecific")):
                if slot is None and pair.get("slot") is not None:
                    continue
                if slot is not None and _integer(pair.get("slot")) != slot:
                    continue
                aid = _integer(pair.get("id"))
                joint = _kit_pair(iid, pair, slot)
                if aid and joint:
                    linked[aid][iid, slot] = joint

    def order(item):
        return item.low_sample, _by_win_rate(item), item.slot or 0

    synergies = {aid: tuple(sorted(rows.values(), key=order))
                 for aid, rows in linked.items()}
    first = min(first_items, key=_by_win_rate, default=None)
    return first, _common_items(singles.values()), synergies


def _kit_report(kit: Mapping, catalog: dict, finished: set[int]) -> BuildReport | None:
    # filtered 与 unfiltered 存在重叠，仅取后者，避免重复计数。
    items = _obj(_obj(kit.get("items")).get("unfiltered"))
    builds = _obj(_obj(kit.get("builds")).get("unfiltered"))
    if not items and not builds:
        return None
    first, common, synergies = _kit_items(items, finished)

    routes, directions = {}, {}
    for archetype in _rows(builds.get("archetypes")):
        for profile in _rows(archetype.get("profiles")):
            for row in _rows(profile.get("routes")):
                order = row.get("purchaseOrder")
                games = _integer(row.get("sampleCount"))
                rate = _rate(row.get("winRate"))
                if rate is None or not games or games < MIN_GAMES:
                    continue
                if not isinstance(order, list) or len(order) != 3:
                    continue
                ids = tuple(_integer(_obj(x).get("id")) for x in order)
                if len(set(ids)) != 3 or not finished.issuperset(ids):
                    continue
                if ids not in routes or games > routes[ids].games:
                    routes[ids] = Combo(ids, rate, games, _time(row))
                    directions[ids] = _ARCHETYPES.get(str(archetype.get("key")))

    combos = _best_paths(routes.values())
    typical = combos[0].item_ids if combos else tuple(item.item_id for item in common[:3])
    direction = directions.get(typical) or _direction(typical, catalog)
    note = ("前三件组合胜率，后续装备未区分第四件" if combos else
            f"暂无达到 {MIN_GAMES} 场的有效三件路线" + ("，仅显示单件统计" if common else ""))
    return BuildReport(first, combos, common, direction, note, "ARAMKit", synergies)


def analyze_builds(detail: Mapping, items: Mapping | Iterable[Mapping], *,
                   kit: Mapping | None = None) -> BuildReport:
    """首件按胜率排序，缺联合统计时另外给出按出装率排序的单件榜。"""
    catalog = _catalog(items)
    finished = {key for key, item in catalog.items() if _legendary(item, catalog)}
    if isinstance(kit, Mapping):
        cid = _integer(detail.get("championId") or _obj(detail.get("champion")).get("id"))
        kit_id = _integer(_obj(kit.get("champion")).get("id"))
        patch = detail.get("gamePatch") or _obj(detail.get("build")).get("patch") or detail.get("patch")
        if (not cid or not kit_id or cid == kit_id) and _in_scope(kit, patch):
            if report := _kit_report(kit, catalog, finished):
                return report
    singles = {}
    first_items = []
    paths = defaultdict(list)
    for path, row, first, standalone in _observations(detail):
        if any(i not in catalog for i in path):
            continue  # 未知装备可能是成装，不能擅自把第五件前移。
        ids = tuple(i for i in path if i in finished)
        games = _integer(row.get("games"))
        wins = _integer(row.get("wins"))
        if row.get("games") is not None and not games:
            continue
        if row.get("wins") is not None and (wins is None or (games and wins > games)):
            continue
        rate = _rate(row.get("winRate"))
        observed = wins / games if wins is not None and games else rate
        if len(path) == len(ids) == 1 and standalone:
            pick = _rate(row.get("pickRate"))
            item = ItemStat(ids[0], rate if rate is not None else observed, pick, games)
            if first and item.win_rate is not None:
                first_items.append(item)
            elif not first and (pick is not None or observed is not None):
                singles.setdefault(ids[0], item)
        elif len(ids) >= 3 and observed is not None:
            # 五件及以上的完成时间不能用作第四件完成时间。
            minutes = _time(row) if len(ids) <= 4 and path[-1] == ids[-1] else None
            paths[ids].append(Combo(ids[:4], observed, games, minutes))

    first = min(first_items, key=_by_win_rate, default=None)
    combos = _best_paths(_combine(paths))
    common = _common_items(singles.values())
    typical = [x.item_id for x in common[:3]] or (combos[0].item_ids if combos else ())
    if combos:
        note = "组合胜率，样本量可能低于单件胜率"
    else:
        note = "缺少四件联合数据" + ("，仅显示单件统计" if common else "")
    return BuildReport(first, combos, common, _direction(typical, catalog), note)
