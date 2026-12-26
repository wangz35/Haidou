"""Synthetic draft fixtures. No live client, network or cached statistics."""

import unittest
from dataclasses import replace

from data_fetcher import Snapshot
from draft_analyzer import analyze_draft
from lcu_bridge import GameState


def metrics(wr=.50, games=400, damage=(45, 50, 5), utility=False):
    return {
        "winRate": wr, "sampleCount": games,
        "physicalDamageToChampions": damage[0], "magicDamageToChampions": damage[1],
        "trueDamageToChampions": damage[2], "timeCcingOthers": 35 if utility else 34,
        "healsOnTeammates": 1000, "damageShieldedOnTeammates": 2000 if utility else 1999,
    }


class DraftTests(unittest.TestCase):
    def setUp(self):
        # Slot 2 supplies the team's only control and protection. Hero 6 cannot
        # preserve either, 7 can, and 9 is a strong alternative outside the bench.
        roles = (("mage", "tank"), ("marksman",), ("support",), ("fighter",),
                 ("mage",), ("tank",), ("tank",), ("assassin",), ("tank",))
        rows = {
            cid: {"name": f"测试英雄{cid}", "roles": role,
                  "stats": {"gamePatch": "16.24", "winRate": .42, "games": 777}}
            for cid, role in enumerate(roles, 1)
        }
        self.snap = Snapshot("test", "16.24", "", {}, rows, {})
        self.stats = {cid: metrics(utility=cid in (3, 7, 9)) for cid in rows}
        self.stats[6]["winRate"] = .61
        self.stats[7]["winRate"] = .54
        self.stats[9]["winRate"] = .65
        self.state = GameState("ChampSelect", 3, team=(1, 2, 3, 4, 5), local_index=2,
                               bench=(7, 6, 8, 7, 2), queue_id=2400)

    def analyze(self, **changes):
        return analyze_draft(replace(self.state, **changes), self.snap, self.stats)

    def test_full_leaderboard_win_rate_then_games_then_id(self):
        self.stats[5]["sampleCount"] = 401
        draft = self.analyze()
        self.assertEqual(draft.source, "ARAMKit")
        self.assertEqual([h.id for h in draft.rankings], [9, 6, 7, 5, 1, 2, 3, 4, 8])
        self.assertEqual([h.rank for h in draft.rankings], list(range(1, 10)))
        self.assertEqual([h.id for h in draft.bench], [6, 7, 8])
        self.assertTrue(draft.me.eligible)
        self.assertEqual(draft.me.games, 400)

    def test_insufficient_unknown_and_invalid_counts_never_unlock_ranks_or_suggestions(self):
        for count in (399, 0, None, -1, 400.5, True, float("inf")):
            with self.subTest(count=count):
                self.stats[7] = metrics(.99, count, utility=True)
                draft = self.analyze()
                last = draft.rankings[-1]
                self.assertEqual(last.id, 7)
                self.assertEqual(last.wr, .99)
                self.assertFalse(last.eligible)
                self.assertFalse(last.damage)
                self.assertIsNone(last.control)
                self.assertIsNone(last.protection)
                self.assertTrue(all(h.rank is None for h in draft.rankings))
                self.assertEqual(draft.bench[-1].id, 7)
                self.assertIsNone(draft.suggestion)

    def test_never_mix_sources_or_patch_denominators(self):
        self.stats[7].pop("sampleCount")
        self.stats[8].pop("winRate")
        del self.stats[9]
        heroes = {h.id: h for h in self.analyze().rankings}
        self.assertEqual((heroes[7].wr, heroes[7].games), (.54, None))
        self.assertEqual((heroes[8].wr, heroes[8].games), (None, 400))
        self.assertEqual((heroes[9].wr, heroes[9].games), (None, None))
        self.stats.clear()
        self.snap.champions[7]["stats"]["gamePatch"] = "16.23"
        draft = self.analyze(bench=(7,))
        self.assertEqual(draft.source, "aramgg")
        self.assertEqual((draft.me.wr, draft.me.games), (.42, 777))
        self.assertTrue(all(h.rank is None for h in draft.rankings))
        stale = next(h for h in draft.rankings if h.id == 7)
        self.assertEqual((stale.wr, stale.games), (None, None))
        self.assertIsNone(draft.suggestion)

    def test_partial_unknown_or_duplicate_rosters_are_not_evaluated(self):
        for ids in ((), (1, 2, 3), (1, 2, 3, None, 5), (1, 2, 3, 4, 404), (1, 2, 3, 4, 1)):
            with self.subTest(team=ids):
                draft = self.analyze(team=ids)
                self.assertEqual(len(draft.team), 5)
                self.assertIsNone(draft.composition)
                self.assertFalse(draft.swaps)
                self.assertIsNone(draft.suggestion)
        self.snap.champions[1]["roles"] = ["unsupported"]
        draft = self.analyze()
        self.assertEqual(draft.known, 4)
        self.assertIsNone(draft.composition)

    def test_role_and_metric_gaps_use_primary_tank_and_inclusive_thresholds(self):
        baseline = self.analyze().composition
        self.assertEqual((baseline.tanks, baseline.carries, baseline.control, baseline.protection),
                         (0, 1, 1, 1))
        self.assertEqual(baseline.needs, ("前排",))
        self.stats[3] = metrics()
        short = self.analyze(team=(1, 8, 3, 4, 5)).composition
        self.assertEqual(set(short.needs), {"前排", "射手", "控制", "保护"})
        one = self.analyze(team=(1, 2, 3, 4, 7)).composition
        self.assertEqual((one.tanks, one.needs), (1, ("前排",)))
        two = self.analyze(team=(1, 2, 3, 6, 7)).composition
        self.assertEqual((two.tanks, two.needs), (2, ()))

    def test_damage_shares_weight_raw_totals_and_include_true_damage(self):
        # Combined damage is 200 physical, 500 magical and 100 true.
        self.stats[1] = metrics(damage=(100, 400, 0))
        for cid in (2, 3, 4, 5):
            self.stats[cid] = metrics(damage=(25, 25, 25))
        comp = self.analyze().composition
        self.assertEqual(comp.damage, (.25, .625, .125))
        self.assertNotIn("物理", comp.needs)
        self.stats[1] = metrics(damage=(99, 401, 0))
        self.assertIn("物理", self.analyze().composition.needs)
        self.stats[1] = metrics(damage=(401, 99, 0))
        self.assertIn("魔法", self.analyze().composition.needs)

    def test_unknown_metrics_do_not_create_or_resolve_a_gap(self):
        for cid in self.state.team:
            self.stats[cid] = metrics(damage=(5, 90, 5))
        self.stats[7] = metrics(damage=(None, 45, 5))
        self.stats[7].pop("timeCcingOthers")
        self.stats[7].pop("healsOnTeammates")
        swap = self.analyze().swaps[7]
        self.assertEqual(swap.after.damage, ())
        self.assertIsNone(swap.after.control)
        self.assertIsNone(swap.after.protection)
        self.assertIsNone(self.analyze(bench=(7,)).suggestion)
        for gap in ("物理", "控制", "保护"):
            self.assertNotIn(gap, swap.after.needs)
            self.assertNotIn(gap, swap.helps)

    def test_only_replace_local_slot_with_available_hero_without_new_gap(self):
        draft = self.analyze()
        self.assertEqual(set(draft.swaps), {6, 7, 8})
        self.assertEqual(draft.swaps[6].helps, ("前排",))
        self.assertEqual(set(draft.swaps[6].costs), {"控制", "保护"})
        self.assertEqual(draft.swaps[6].after.carries, 1)
        self.assertEqual(draft.suggestion.hero.id, 7)
        self.assertEqual(draft.suggestion.costs, ())
        self.assertEqual(draft.suggestion.after.control, 1)
        self.assertEqual(draft.suggestion.after.protection, 1)
        self.assertIsNone(self.analyze(bench=(6, 8, 404)).suggestion)
        self.assertIsNone(self.analyze(bench=()).suggestion)
        self.assertEqual([h.id for h in draft.team], list(self.state.team))
        for changes in ({"local_index": None}, {"local_index": 12}, {"champion_id": 1}):
            with self.subTest(changes=changes):
                uncertain = self.analyze(**changes)
                self.assertFalse(uncertain.swaps)
                self.assertIsNone(uncertain.suggestion)

    def test_phase_mode_and_hover_gate_suggestions(self):
        self.assertIsNone(analyze_draft(self.state, None, self.stats))
        self.assertIsNone(self.analyze(phase="InProgress"))
        self.assertIsNone(self.analyze(queue_id=450))
        unknown = self.analyze(queue_id=None)
        self.assertFalse(unknown.confirmed)
        self.assertIsNone(unknown.suggestion)
        for intentions in ((0,), (2,), (1, 2)):
            draft = self.analyze(intents=intentions)
            self.assertTrue(draft.confirmed)
            self.assertIsNone(draft.suggestion)
