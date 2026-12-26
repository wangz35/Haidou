"""Read-only Mayhem champion selection. Observed rates stay separate from role rules."""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite
from typing import Mapping

from build_analyzer import MIN_GAMES
from data_fetcher import Snapshot, count, rate
from lcu_bridge import GameState


MAYHEM = 2400
ROLES = {"fighter": "战士", "tank": "坦克", "assassin": "刺客",
         "mage": "法师", "support": "辅助", "marksman": "射手"}
DAMAGE = ("physicalDamageToChampions", "magicDamageToChampions", "trueDamageToChampions")
# Explicit, descriptive heuristics. No team win probability or hidden benefit score.
CC_SECONDS = 35
ALLY_HP = 3000
DAMAGE_FLOOR = .25


@dataclass(frozen=True)
class Hero:
    id: int
    name: str
    roles: tuple[str, ...] = ()
    wr: float | None = None
    games: int | None = None
    rank: int | None = None
    damage: tuple[float, ...] = ()
    control: bool | None = None
    protection: bool | None = None

    @property
    def eligible(self):
        return self.wr is not None and self.games is not None and self.games >= MIN_GAMES

    @property
    def role(self):
        return " / ".join(ROLES[r] for r in self.roles) or "定位未知"


@dataclass(frozen=True)
class Composition:
    tanks: int
    carries: int
    control: int | None
    protection: int | None
    damage: tuple[float, ...]
    needs: tuple[str, ...]
    summary: str

    @property
    def complete(self):
        return bool(self.damage) and self.control is not None and self.protection is not None


@dataclass(frozen=True)
class Swap:
    hero: Hero
    helps: tuple[str, ...]
    costs: tuple[str, ...]
    after: Composition

    @property
    def label(self):
        if self.helps and self.costs:
            return "补" + self.helps[0] + " · 少" + self.costs[0]
        if self.helps:
            return "补" + self.helps[0]
        return "少" + self.costs[0] if self.costs else "短板不变"


@dataclass(frozen=True)
class Draft:
    team: tuple[Hero | None, ...]
    local: int | None
    intents: tuple[int, ...]
    bench: tuple[Hero, ...]
    rankings: tuple[Hero, ...]
    source: str
    confirmed: bool
    composition: Composition | None
    swaps: dict[int, Swap]
    suggestion: Swap | None

    @property
    def me(self):
        return self.team[self.local] if self.local is not None else None

    @property
    def known(self):
        return sum(bool(h and h.roles) for h in self.team)

    @property
    def signature(self):
        return (tuple(h.id if h else None for h in self.team), self.local,
                tuple(h.id for h in self.bench), self.intents, self.confirmed)


def _metric(row, name):
    n = row.get(name)
    return n if type(n) in (int, float) and 0 <= n < 1e9 and isfinite(n) else None


def _hero(cid, row, stats):
    roles = tuple(r for r in row.get("roles") or () if r in ROLES)
    h = Hero(cid, row.get("name") or f"英雄 #{cid}", roles,
             rate(stats.get("winRate")), count(stats.get("sampleCount")))
    if not h.eligible:
        return h
    dmg = tuple(_metric(stats, k) for k in DAMAGE)
    cc = _metric(stats, "timeCcingOthers")
    heal = _metric(stats, "healsOnTeammates")
    shield = _metric(stats, "damageShieldedOnTeammates")
    return replace(h, damage=dmg if None not in dmg and sum(dmg) else (),
                   control=cc >= CC_SECONDS if cc is not None else None,
                   protection=heal + shield >= ALLY_HP if None not in (heal, shield) else None)


def _catalog(snap: Snapshot, stats: Mapping[int, dict]):
    # Never borrow a denominator from another source. The fallback may lack counts.
    heroes = []
    for cid, row in snap.champions.items():
        if stats:
            data = stats.get(cid) or {}
        else:
            raw = row.get("stats") or {}
            data = ({"winRate": raw.get("winRate"), "sampleCount": raw.get("games")}
                    if raw.get("gamePatch", snap.patch) == snap.patch else {})
        heroes.append(_hero(cid, row, data))
    heroes.sort(key=lambda h: (not h.eligible, h.wr is None, -(h.wr or 0), -(h.games or 0), h.id))
    # Only show an overall rank for a fully observed, single-source population.
    if all(h.eligible for h in heroes):
        heroes = [replace(h, rank=i) for i, h in enumerate(heroes, 1)]
    return {h.id: h for h in heroes}


def composition(team: tuple[Hero, ...]) -> Composition:
    """Requires a complete roster. Counts are role/metric coverage, not skill predictions."""
    tanks = [h for h in team if h.roles[0] == "tank"]
    carries = sum("marksman" in h.roles for h in team)
    cc = sum(h.control for h in team) if all(h.control is not None for h in team) else None
    guard = sum(h.protection for h in team) if all(h.protection is not None for h in team) else None
    shares = ()
    if all(h.damage for h in team):
        totals = tuple(sum(t) for t in zip(*(h.damage for h in team)))
        shares = tuple(n / sum(totals) for n in totals)
    gaps = {}
    if not tanks:
        gaps["前排"] = "缺主坦，优先补能承伤的前排"
    if shares and shares[0] < DAMAGE_FLOOR:
        gaps["物理"] = "物理伤害偏低"
    if shares and shares[1] < DAMAGE_FLOOR:
        gaps["魔法"] = "魔法伤害偏低"
    if not carries:
        gaps["射手"] = "没有射手定位，留意持续输出"
    if cc == 0:
        gaps["控制"] = "缺长时间控场"
    if guard == 0:
        gaps["保护"] = "队友治疗和护盾偏少"
    if len(tanks) == 1:
        gaps["前排"] = f"主坦只有{tanks[0].name}，前排压力集中"
    if gaps:
        summary = "，".join(list(gaps.values())[:2]) + "。"
    elif shares and cc is not None and guard is not None:
        summary = "前排、输出和保护都有覆盖，暂时没有明显短板。"
    else:
        summary = "基础定位已有覆盖，其余指标数据不足。"
    return Composition(len(tanks), carries, cc, guard, shares, tuple(gaps), summary)


def _swap(team, local, current, hero):
    after = composition(team[:local] + (hero,) + team[local+1:])
    def comparable(need):
        if need in ("物理", "魔法"):
            return bool(current.damage and after.damage)
        if need == "控制":
            return None not in (current.control, after.control)
        if need == "保护":
            return None not in (current.protection, after.protection)
        return True
    helps = [k for k in current.needs if comparable(k) and k not in after.needs]
    costs = [k for k in after.needs if comparable(k) and k not in current.needs]
    if after.tanks > current.tanks and current.tanks < 2 and "前排" not in helps:
        helps.insert(0, "前排")
    if after.tanks < current.tanks and after.tanks < 2 and "前排" not in costs:
        costs.insert(0, "前排")
    return Swap(hero, tuple(helps), tuple(costs), after)


def analyze_draft(state: GameState, snap: Snapshot | None, stats: Mapping[int, dict]) -> Draft | None:
    if not snap or state.phase != "ChampSelect" or state.queue_id not in (None, MAYHEM):
        return None
    roster = _catalog(snap, stats)
    ids = list(state.team[:5])
    local = state.local_index
    if not ids and state.champion_id:
        ids, local = [state.champion_id], 0
    if local is not None and not 0 <= local < len(ids):
        local = None
    ids.extend([None] * (5 - len(ids)))
    def lookup(cid):
        return roster.get(cid) or Hero(cid, f"英雄 #{cid}")
    team = tuple(lookup(cid) if cid else None for cid in ids)
    bench = tuple(lookup(cid) for cid in dict.fromkeys(state.bench) if cid and cid not in ids)[:10]
    bench = tuple(sorted(bench, key=lambda h: (not h.eligible, h.wr is None, -(h.wr or 0))))
    complete = all(h and h.roles for h in team) and len(set(ids)) == 5
    current = composition(team) if complete else None
    swaps, best = {}, None
    if current and local is not None and team[local].id == state.champion_id:
        swaps = {h.id: _swap(team, local, current, h) for h in bench if h.roles}
        # Only suggest candidates that address an actual gap without opening another.
        options = [s for s in swaps.values()
                   if s.helps and not s.costs and s.hero.eligible
                   and current.complete and s.after.complete]
        if options and state.queue_id == MAYHEM and not state.intents:
            best = min(options, key=lambda s: (
                min(current.needs.index(k) for k in s.helps), -len(s.helps), -s.hero.wr, s.hero.id))
    return Draft(team, local, state.intents, bench, tuple(roster.values()),
                 "ARAMKit" if stats else "aramgg", state.queue_id == MAYHEM, current, swaps, best)
