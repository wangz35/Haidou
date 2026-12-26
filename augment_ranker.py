"""Independent global and champion leaderboards. Pure functions, no I/O."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from data_fetcher import GlobalStats, Snapshot, count, rate


MIN_GAMES = 400
QUALITIES = {"silver": "白银", "gold": "黄金", "prismatic": "棱彩",
             0: "白银", 1: "黄金", 2: "棱彩"}


@dataclass(frozen=True)
class Observation:
    augment_id: int
    quality: str
    win_rate: float | None
    games: int | None


@dataclass(frozen=True)
class Ranking:
    position: int | None = None
    total: int = 0
    grade: str = ""
    reason: str = ""


@dataclass(frozen=True)
class CardStats:
    name: str
    quality: str
    hero: Observation
    global_stats: Observation
    fit: Ranking
    reference: Ranking
    global_source: str = ""


def _positions(rows: Iterable[Observation]) -> dict[int, Ranking]:
    groups = defaultdict(list)
    for row in rows:
        if row.quality in QUALITIES.values() and rate(row.win_rate) is not None:
            groups[row.quality].append(row)
    result = {}
    for group in groups.values():
        # Never rely on the API's cross-quality rank, or on the incoming order.
        group.sort(key=lambda r: (-float(r.win_rate), r.augment_id))
        for pos, row in enumerate(group, 1):
            result[row.augment_id] = Ranking(pos, len(group))
    return result


def rank_by_quality(rows: Iterable[Observation], min_games: int = MIN_GAMES) -> dict[int, Ranking]:
    """Grade one population at a time. Small or unknown samples occupy no S/A slots."""
    if min_games < 1:
        raise ValueError("样本阈值必须大于 0")
    result, eligible = {}, []
    for row in rows:
        sample = count(row.games)
        if sample is not None and sample < min_games:
            reason = "样本不足"
        elif rate(row.win_rate) is None or row.quality not in QUALITIES.values():
            reason = "无数据"
        elif sample is None:
            reason = "样本未知"
        else:
            eligible.append(row)
            continue
        result[row.augment_id] = Ranking(reason=reason)
    for aid, ranking in _positions(eligible).items():
        pos = ranking.position
        result[aid] = Ranking(pos, ranking.total, "S" if pos <= 10 else "A" if pos <= 20 else "")
    return result


def rank_global(stats: Iterable[Observation], min_games: int = MIN_GAMES) -> dict[int, Ranking]:
    """Pure global win-rate grouping, descending sort, placement and sample-gated S/A."""
    return rank_by_quality(stats, min_games)


def _for_patch(stats: dict, patch: str) -> bool:
    reported = stats.get("winRateGamePatch") or stats.get("gamePatch") or stats.get("patch")
    return not reported or str(reported) == patch


def _hero_stats(aug: dict, detail_rows: dict, cid: int | None, patch: str) -> dict:
    if not cid:
        return {}
    # A topChampions index alone is not evidence of a win rate for this hero.
    rows = [detail_rows.get(aug["id"])]
    for field in ("champions", "topChampions"):
        entries = aug.get(field) or []
        if isinstance(entries, dict):
            entries = [entries.get(str(cid), entries.get(cid))]
            rows.extend(entries)
        else:
            rows.extend(r for r in entries if isinstance(r, dict)
                        and count(r.get("championId", r.get("id"))) == cid)
    for row in rows:
        if not isinstance(row, dict):
            continue
        stats = row.get("stats", row)
        if isinstance(stats, dict) and _for_patch(stats, patch) and rate(stats.get("winRate")) is not None:
            return stats
    return {}


def analyze_augments(snapshot: Snapshot, detail: dict | None,
                     min_games: int = MIN_GAMES, *,
                     kit_ratings: dict[int, GlobalStats] | None = None) -> dict[str, CardStats]:
    """The overlay grades hero fit only. Global reference is always a separate number."""
    detail = detail or {}
    cid = detail.get("championId")
    by_id = {int(a["id"]): a for a in detail.get("augments", [])}
    # Select a whole population once. A partial update cannot splice two sources
    # into a quality leaderboard or attach another population's sample count.
    use_kit = kit_ratings and all(
        (row := kit_ratings.get(aid)) and row.patch == snapshot.patch
        and row.num_games and row.win_rate is not None
        for aid, aug in snapshot.augments.items() if aug.get("enabled") is not False
    )
    hero, overall, names, sources = {}, {}, {}, {}
    for aid, aug in snapshot.augments.items():
        if aug.get("enabled") is False:
            continue
        quality = (QUALITIES.get(aug.get("rarityName")) or QUALITIES.get(aug.get("rarity"))
                   or aug.get("rarityDisplayName") or "未知")
        names[aid] = aug["name"]
        h = _hero_stats(aug, by_id, cid, snapshot.patch)
        hero[aid] = Observation(aid, quality, rate(h.get("winRate")), count(h.get("games")))
        base = aug.get("stats") or {}
        if not _for_patch(base, snapshot.patch):
            base = {}
        supplement = snapshot.stats.get(aid)
        if supplement and supplement.patch != snapshot.patch:
            supplement = None
        if use_kit:
            row = kit_ratings[aid]
            wr, n, source = row.win_rate, row.num_games, "ARAMKit"
        elif supplement and supplement.win_rate is not None:
            wr, n, source = supplement.win_rate, supplement.num_games, "iesdev"
        else:
            wr, n, source = rate(base.get("winRate")), count(base.get("games")), "aramgg"
            if supplement and supplement.num_games is not None:
                n, source = supplement.num_games, "aramgg 胜率 / iesdev 场次"
        overall[aid] = Observation(aid, quality, wr, n)
        sources[aid] = source
    # A known small global sample also vetoes a hero grade. Unknown global counts
    # cannot stand in for hero counts, which must meet the threshold themselves.
    veto = {i for i, row in overall.items() if row.games is not None and row.games < min_games}
    fit = rank_by_quality((r for i, r in hero.items() if i not in veto), min_games)
    # Reference positions include the whole quality group, even without samples.
    # No letters are attached to this descriptive comparison.
    reference = _positions(overall.values())
    return {name: CardStats(
        name, hero[i].quality, hero[i], overall[i],
        fit.get(i, Ranking(reason="样本不足")), reference.get(i, Ranking()), sources[i],
    ) for i, name in names.items()}


def best_slot(cards: Iterable[CardStats | None]) -> int | None:
    """Only highlight comparable, eligible hero observations."""
    candidates = [(card.fit.position, -card.hero.win_rate, index)
                  for index, card in enumerate(cards) if card and card.fit.position]
    return min(candidates)[2] if candidates else None
