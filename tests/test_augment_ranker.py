"""Synthetic inputs only. No client, local snapshot, or network is required."""

import unittest

from augment_ranker import (
    Observation, Ranking, analyze_augments, best_slot, rank_by_quality, rank_global,
)
from data_fetcher import GlobalStats, Snapshot


def augment(aid, wr=None, games=None, *, quality="gold", **extra):
    return {
        "id": aid, "name": f"卡{aid}", "rarityName": quality,
        "stats": {"winRate": wr, "games": games, "gamePatch": "16.24"}, **extra,
    }


def snapshot(*rows, stats=()):
    return Snapshot("16.24.4", "16.24", "", {r["id"]: r for r in rows}, {}, {},
                    {s.augment_id: s for s in stats})


def detail(*rows):
    return {"championId": 17, "augments": list(rows)}


class QualityTests(unittest.TestCase):
    def test_grade_edges_independent_of_other_qualities_and_input_order(self):
        # Disjoint rates make cross-quality sorting produce obvious failures.
        rows = [
            Observation(group * 100 + pos, quality, (100 - group * 30 - pos) / 100, 400)
            for pos in range(1, 22)
            for group, quality in enumerate(("白银", "黄金", "棱彩"))
        ]
        ranked = rank_global(reversed(rows))
        self.assertEqual(ranked, rank_by_quality(rows))
        self.assertEqual(len(ranked), 63)
        for group in range(3):
            for pos, grade in ((1, "S"), (10, "S"), (11, "A"), (20, "A"), (21, "")):
                self.assertEqual(ranked[group * 100 + pos], Ranking(pos, 21, grade))

    def test_unknown_and_too_small_samples_do_not_consume_slots(self):
        rows = [
            Observation(1, "黄金", 1, 399),
            Observation(2, "黄金", 1, None),
            Observation(3, "黄金", 1, 0),
            Observation(4, "黄金", 0, 400),
        ]
        ranked = rank_global(rows)
        self.assertEqual(ranked[1], Ranking(reason="样本不足"))
        self.assertEqual(ranked[2], Ranking(reason="样本未知"))
        self.assertEqual(ranked[3], Ranking(reason="样本不足"))
        self.assertEqual(ranked[4], Ranking(1, 1, "S"))

    def test_invalid_rates_and_unknown_quality(self):
        rows = [Observation(i, "白银", r, 500)
                for i, r in enumerate((None, True, -0.1, 52, float("nan"), float("inf")))]
        rows.append(Observation(7, "未知", 0.80, 500))
        for result in rank_global(rows).values():
            self.assertEqual(result, Ranking(reason="无数据"))

    def test_custom_minimum_and_ties_use_id(self):
        rows = [Observation(9, "棱彩", 0.60, 700), Observation(3, "棱彩", 0.60, 600)]
        self.assertEqual(rank_global(rows, 600)[3], Ranking(1, 2, "S"))
        self.assertEqual(rank_global(rows, 601)[9], Ranking(1, 1, "S"))
        with self.assertRaises(ValueError):
            rank_global([], 0)


class CardTests(unittest.TestCase):
    def test_hero_fit_and_global_reference_have_opposite_order(self):
        snap = snapshot(
            augment(1, 0.70, 1000), augment(2, 0.30, 2000),
            augment(3, 0.80, 1200, quality=None, rarity=0),
            augment(4, 0.90, 1600, quality=None, rarityDisplayName="棱彩"),
            augment(5, 1, 5000, enabled=False),
        )
        first = augment(1, 0.50, 712)
        first["stats"]["rank"] = 1  # Cross-quality upstream rank is not a fit rank.
        cards = analyze_augments(snap, detail(first, augment(2, 0.60, 400), augment(3, 0.55, 430)))
        self.assertNotIn("卡5", cards)
        self.assertEqual(cards["卡1"].fit, Ranking(2, 2, "S"))
        self.assertEqual(cards["卡1"].reference, Ranking(1, 2))
        self.assertEqual(cards["卡2"].fit, Ranking(1, 2, "S"))
        self.assertEqual(cards["卡2"].reference, Ranking(2, 2))
        self.assertEqual(cards["卡3"].quality, "白银")
        self.assertEqual(cards["卡3"].fit, Ranking(1, 1, "S"))
        self.assertEqual(cards["卡4"].quality, "棱彩")
        self.assertEqual(cards["卡4"].reference, Ranking(1, 1))
        self.assertFalse(cards["卡4"].fit.grade)
        self.assertEqual(best_slot([cards["卡3"], None, cards["卡2"]]), 2)
        self.assertIsNone(best_slot([None, cards["卡4"], None]))

    def test_both_sample_limits_and_unavailable_counts(self):
        snap = snapshot(
            augment(1, 0.50, 9999), augment(2, 0.52, 399), augment(3, 0.51),
            augment(4, 0.53, 8000),
        )
        cards = analyze_augments(snap, detail(
            augment(1, 0.95, 399), augment(2, 0.90, 700),
            augment(3, 0.70, 400), augment(4, 0.80),
        ))
        self.assertEqual(cards["卡1"].hero.win_rate, 0.95)
        self.assertEqual(cards["卡1"].global_stats.games, 9999)
        self.assertEqual(cards["卡1"].fit, Ranking(reason="样本不足"))
        self.assertEqual(cards["卡2"].fit, Ranking(reason="样本不足"))
        self.assertEqual(cards["卡3"].fit, Ranking(1, 1, "S"))
        self.assertEqual(cards["卡4"].fit, Ranking(reason="样本未知"))
        # Global placement describes the whole quality and never grants an S/A.
        self.assertEqual(cards["卡2"].reference, Ranking(2, 4))
        self.assertEqual(best_slot([cards["卡1"], cards["卡3"], cards["卡2"]]), 1)

    def test_never_fabricate_hero_samples_from_metadata_or_global_count(self):
        snap = snapshot(augment(1, 0.65, 8000))
        for invalid in (None, False, True, -1, 400.5, "many", float("nan")):
            with self.subTest(games=invalid):
                row = augment(1, 0.90, invalid)
                row["stats"].update(winRateMinimumGames=500, total=1000, wins=700, rank=1)
                card = analyze_augments(snap, detail(row))["卡1"]
                self.assertIsNone(card.hero.games)
                self.assertEqual(card.fit, Ranking(reason="样本未知"))
                self.assertIsNone(best_slot([card]))

    def test_indexed_hero_stats_only_for_selected_champion(self):
        snap = snapshot(
            augment(1, 0.70, 9000, topChampions=[
                {"id": 17, "rank": 1, "stats": None},
                {"id": 4, "stats": {"winRate": 0.95, "games": 500}},
            ]),
            augment(2, champions={"17": {"winRate": 0.54, "games": 424}}),
            augment(3, champions=[{"championId": 17, "stats": {"winRate": 0.55, "games": 900}}]),
        )
        cards = analyze_augments(snap, detail())
        self.assertIsNone(cards["卡1"].hero.win_rate)
        self.assertEqual(cards["卡1"].global_stats.win_rate, 0.70)
        self.assertEqual(cards["卡1"].fit, Ranking(reason="无数据"))
        self.assertEqual(cards["卡2"].fit, Ranking(2, 2, "S"))
        self.assertEqual(cards["卡3"].fit, Ranking(1, 2, "S"))
        self.assertIsNone(best_slot(analyze_augments(snap, None).values()))

    def test_mismatched_patches_do_not_leak_rates_or_veto_grades(self):
        old_hero = augment(1, 0.98, 2000)
        old_hero["stats"]["winRateGamePatch"] = "16.23"
        old_base = augment(2, 0.96, 399)
        old_base["stats"]["gamePatch"] = "16.23"
        old_extra = GlobalStats(1, "16.23", 0.99, 99, None, 1, None)
        snap = snapshot(augment(1, 0.50, 800), old_base, stats=[old_extra])
        cards = analyze_augments(snap, detail(old_hero, augment(2, 0.52, 401)))
        self.assertIsNone(cards["卡1"].hero.win_rate)
        self.assertEqual(cards["卡1"].global_stats, Observation(1, "黄金", 0.50, 800))
        self.assertEqual(cards["卡1"].reference, Ranking(1, 1))
        self.assertIsNone(cards["卡2"].global_stats.win_rate)
        self.assertEqual(cards["卡2"].fit, Ranking(1, 1, "S"))

    def test_iesdev_sparse_complete_and_count_only_rows(self):
        snap = snapshot(
            augment(1, 0.40), augment(2, 0.60), augment(3, 0.50),
            stats=[
                GlobalStats(1, "16.24", 0.61, 927, None, 5, None),
                GlobalStats(2, "16.24", None, None, None, 1, [{"num_games": 9000}]),
                GlobalStats(3, "16.24", None, 350, None, 3, None),
            ],
        )
        cards = analyze_augments(snap, detail(augment(3, 0.70, 543)))
        self.assertEqual(cards["卡1"].global_stats, Observation(1, "黄金", 0.61, 927))
        self.assertEqual(cards["卡1"].reference, Ranking(1, 3))
        self.assertEqual(cards["卡1"].global_source, "iesdev")
        self.assertEqual(cards["卡2"].global_stats, Observation(2, "黄金", 0.60, None))
        self.assertEqual(cards["卡2"].global_source, "aramgg")
        self.assertEqual(cards["卡3"].global_stats, Observation(3, "黄金", 0.50, 350))
        self.assertEqual(cards["卡3"].fit, Ranking(reason="样本不足"))
