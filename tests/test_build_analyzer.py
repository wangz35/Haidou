"""Synthetic inputs only. Nothing in this module is used as live game data."""

import pytest

from build_analyzer import Combo, ItemStat, analyze_builds


@pytest.fixture
def items():
    rows = {
        i: {"priceTotal": 2800, "to": [], "categories": ["SpellDamage"]}
        for i in range(1, 11)
    }
    rows[1]["categories"].append("MagicPenetration")
    rows[7] = {"priceTotal": 2250, "to": [8]}
    rows[8] = {"priceTotal": 2250, "inStore": False}
    rows.update({
        11: {"priceTotal": 1800, "categories": ["Boots"]},
        12: {"priceTotal": 1600, "to": [1]},
        13: {"priceTotal": 400, "categories": ["Consumable"]},
        14: {"priceTotal": 2800, "isLegendary": False},
    })
    return rows


def test_unordered_core_is_neither_first_nor_four_item_data(items):
    # Shape of 16.24.4. The same statistics appear as items and build.coreItems.
    rows = [
        {"id": i, "averageIndex": None, "stats": {"winRate": 0.54, "pickRate": i / 20}}
        for i in [1, 2, 3, 4, 5, 6, 11, 12, 13, 14]
    ]
    build = {
        "queueId": 2400, "patch": "16.24", "role": "ALL",
        "coreItems": [{"itemIds": [r["id"]], **r["stats"]} for r in rows[:3]],
        "fullItems": [], "itemExtensions": [],
    }
    detail = {"items": rows, "build": build, "builds": [build]}
    result = analyze_builds(detail, {str(i): row for i, row in items.items()})
    assert result.first is None
    assert result.combos == ()
    assert [r.item_id for r in result.singles] == [6, 5, 4, 3, 2]
    assert result.direction == "法强"
    assert "缺少四件联合数据" in result.note


def test_first_slot_by_win_rate_and_all_slots_are_distinct(items):
    result = analyze_builds({
        "items": [
            {"id": 1, "averageIndex": 1, "stats": {"winRate": 0.99, "pickRate": 0.6}},
            {"id": 2, "position": 2, "stats": {"winRate": 0.98}},
            {"id": 3, "position": 1, "stats": {"winRate": 0.51}},
        ],
        "build": {"firstItems": [
            {"itemIds": [11], "winRate": 0.99},
            {"itemIds": [1], "winRate": 0.48, "pickRate": 0.9},
            {"itemId": 4, "wins": 6, "games": 10, "pickRate": 0.1},
        ]},
    }, items)
    assert result.first == ItemStat(4, 0.6, 0.1, 10)
    assert result.singles == (ItemStat(1, 0.99, 0.6, None),)
    assert result.direction == "法强 · 法穿"


def test_top_five_by_rate_excludes_components_and_shoes(items):
    catalog = {"data": [{"id": i, **meta} for i, meta in items.items()]}
    rows = [
        {"itemIds": [11, 1, 12, 2, 3, i], "winRate": i / 10, "completionSeconds": 750}
        for i in [4, 6, 5, 8, 9, 7]
    ]
    rows += [
        {"itemIds": [1, 2, 3, 11], "winRate": 1},
        {"itemIds": [99, 1, 2, 3, 4], "winRate": 1},  # unknown, don't promote 5th
    ]
    build = {"fullItems": rows}
    result = analyze_builds({"build": build, "builds": [build]}, catalog)
    assert [r.item_ids for r in result.combos] == [(1, 2, 3, i) for i in [9, 8, 7, 6, 5]]
    assert result.combos[0] == Combo((1, 2, 3, 9), 0.9, None, 12.5)
    assert result.note == "组合胜率，样本量可能低于单件胜率"


def test_conditional_extensions_use_leaf_denominators(items):
    build = {
        "coreItems": [{
            "itemIds": [1, 2], "wins": 90, "games": 100,
            "itemExtensions": [{
                "itemId": 3,
                "itemExtensions": [
                    {"itemId": 4, "wins": 6, "games": 10, "completionMinutes": 13},
                    {"itemIds": [1, 2, 3, 5], "stats": {"winRate": 0.55}},
                ],
            }],
        }],
        "itemExtensions": [
            {"prefixItemIds": [1, 2, 3], "itemId": 4, "wins": 12, "games": 30,
             "completionMinutes": 15},
            {"coreItemIds": [2, 1], "itemIds": [3, 4], "wins": 5, "games": 10},
        ],
    }
    result = analyze_builds({"builds": [build], "build": build}, items)
    assert result.combos == (
        Combo((1, 2, 3, 5), 0.55, None, None),
        Combo((2, 1, 3, 4), 0.5, 10, None),
        Combo((1, 2, 3, 4), 0.45, 40, 14.5),
    )
    assert result.first is None


def test_pairs_do_not_identify_a_four_item_win_rate(items):
    result = analyze_builds({"build": {
        "coreItems": [{"itemIds": [1, 2], "games": 300, "wins": 200}],
        "itemExtensions": [
            {"itemIds": [2, 3], "winRate": 0.55},
            {"itemIds": [3, 4], "winRate": 0.6},
        ],
    }}, items)
    assert result.combos == ()
    assert result.first is None
    assert result.singles == ()


def test_longer_branches_are_weighted_without_double_counting(items):
    combos = analyze_builds({"build": {"fullItems": [
        {"itemIds": [1, 2, 3, 4, 5], "games": 10, "wins": 8, "completionMinutes": 20},
        {"itemIds": [1, 2, 3, 4, 5, 9], "games": 2, "wins": 2},
        {"itemIds": [1, 2, 3, 4, 6], "games": 30, "wins": 9, "completionMinutes": 18},
        {"itemIds": [2, 1, 3, 4], "games": 100, "wins": 66},
        {"itemIds": [2, 1, 3, 4, 6], "games": 30, "wins": 29},
        # Mixed missing denominators, cannot obtain an aggregate rate.
        {"itemIds": [1, 3, 2, 4, 6], "winRate": 0.99},
        {"itemIds": [1, 3, 2, 4, 5], "games": 30, "wins": 29},
    ]}}, items).combos
    assert combos == (
        Combo((2, 1, 3, 4), 0.66, 100, None),
        Combo((1, 2, 3, 4), 17 / 40, 40, None),
    )


def test_reject_invalid_samples_old_patches_and_regular_aram(items):
    path = [1, 2, 3, 4]
    valid = {"itemIds": path, "winRate": 0.6}
    result = analyze_builds({
        "gamePatch": "16.24",
        "builds": [
            {"patch": "16.23", "fullItems": [valid]},
            {"queueId": 450, "fullItems": [valid]},
            {"queueId": 2400, "itemCombinations": [
                {**valid, "games": 0}, {**valid, "games": -1},
                {**valid, "games": 2, "wins": 3}, {**valid, "winRate": float("nan")},
                {**valid, "winRate": 55}, {**valid, "stats": {"gamePatch": "16.23"}},
                {**valid, "itemIds": [1, "invalid", 3, 4]},
            ]},
        ],
    }, items)
    assert result.combos == ()
    assert analyze_builds({}, {}).first is None


def test_three_direct_items_fallback_and_four_item_observations_do_not_compete(items):
    paths = [{"itemIds": [1, 2, 3], "games": 1000, "wins": 700}]
    assert analyze_builds({"fullItems": paths}, items).combos == (
        Combo((1, 2, 3), 0.7, 1000, None),
    )
    paths.append({"itemIds": [1, 2, 3, 4], "games": 500, "wins": 250})
    assert analyze_builds({"fullItems": paths}, items).combos == (
        Combo((1, 2, 3, 4), 0.5, 500, None),
    )


def _route(ids, games, rate):
    return {"purchaseOrder": [{"id": i} for i in ids], "sampleCount": games, "winRate": rate}


def _kit(routes=(), *, singles=(), slots=None):
    profile = {
        "sampleCount": 32000, "itemSet": [{"id": i} for i in [8, 9, 10]],
        "winRate": 0.95, "routes": list(routes),
    }
    return {
        "champion": {"id": 30},
        "builds": {
            "unfiltered": {"archetypes": [{"key": "bruiser", "profiles": [profile]}]},
            "filtered": {"archetypes": [{"profiles": [{"routes": [_route([1, 2, 3], 900, 1)]}]}]},
        },
        "items": {
            "unfiltered": {"all": list(singles), "slots": slots or {}},
            "filtered": {"slots": {"1": [{"id": 3, "sampleCount": 800, "winRate": 1}]}},
        },
    }


def test_kit_top_five_depends_on_purchase_order_not_item_set_or_later_items(items):
    best = _route([3, 2, 1], 400, 0.66)
    best["laterItems"] = [{"item": {"id": 4}, "sampleCount": 80, "winRate": 0.99}]
    best["purchaseOrder"][0]["augmentSpecific"] = [{"id": 90, "sampleCount": 500, "winRate": 0.8}]
    kit = _kit([
        best, _route([3, 2, 1], 50, 0.95), _route([1, 2, 3], 750, 0.54),
        _route([1, 3, 2], 1000, 0.54), _route([2, 3, 1], 400, 0.53),
        _route([2, 1, 3], 400, 0.52), _route([3, 1, 2], 400, 0.51),
        _route([3, 2, 4], 399, 0.97), _route([3, 2, 11], 420, 0.98),
        _route([1, 2, 12], 410, 0.85), _route([9, 2, 999], 450, 0.92),
        _route([1, 2, 3], 400, 0.87),
    ])
    result = analyze_builds({"championId": 30}, items, kit=kit)
    assert result.source == "ARAMKit"
    assert result.direction == "战士"
    assert result.combos == (
        Combo((3, 2, 1), 0.66, 400, None), Combo((1, 3, 2), 0.54, 1000, None),
        Combo((1, 2, 3), 0.54, 750, None), Combo((2, 3, 1), 0.53, 400, None),
        Combo((2, 1, 3), 0.52, 400, None),
    )
    assert not result.synergies
    assert result.first is None


def test_kit_only_first_slot_with_confirmed_items_and_400_games(items):
    valid = {"id": 3, "sampleCount": 400, "winRate": 0.54, "pickRate": 0.07}
    kit = _kit(singles=[{**valid, "winRate": 0.98}], slots={
        "1": [
            {**valid, "id": 1, "winRate": 0.53, "pickRate": 0.72}, valid,
            {**valid, "id": 2, "sampleCount": 399, "winRate": 0.99},
            {**valid, "id": 11, "winRate": 0.97}, {**valid, "id": 998, "winRate": 0.96},
        ],
        "2": [{**valid, "id": 5, "winRate": 1}],
    })
    result = analyze_builds({}, items, kit=kit)
    assert result.first == ItemStat(3, 0.54, 0.07, 400, 1)
    assert result.singles == (ItemStat(3, 0.98, 0.07, 400),)
    assert result.combos == ()


def test_kit_synergies_require_explicit_slot_and_separate_joint_sample(items):
    base = {"id": 100, "sampleCount": 400, "winRate": 0.53, "pickRate": 0.25}
    linked = {"id": 2, "sampleCount": 3600, "winRate": 0.70, "augmentSpecific": [base]}
    kit = _kit(singles=[
        linked,
        {"id": 11, "augmentSpecific": [base]},
        {"id": 2, "augmentSpecific": [{**base, "slot": 1, "winRate": 0.64}]},
        {"id": 3, "augmentSpecific": [{**base, "winRate": 0.98, "sampleCount": 399}]},
    ], slots={
        "1": [linked, {"id": 4, "augmentSpecific": [{**base, "slot": 1, "winRate": 0.57}]}],
        "2": [{"id": 2, "augmentSpecific": [{**base, "slot": 2, "winRate": 0.52}]}],
        "3": [
            {"id": 5, "augmentSpecific": [{**base, "slot": 3, "winRate": 0.56}]},
            {"id": 1, "augmentSpecific": [{**base, "slot": 1}, {**base, "slot": 3, "winRate": None}]},
            {"id": 999, "augmentSpecific": [{**base, "slot": 3}]},
        ],
        "4": [{"id": 3, "augmentSpecific": [{**base, "slot": 4}]}],
    })
    report = analyze_builds({}, items, kit=kit)
    assert report.synergies == {100: (
        ItemStat(4, 0.57, 0.25, 400, 1), ItemStat(5, 0.56, 0.25, 400, 3),
        ItemStat(2, 0.53, 0.25, 400), ItemStat(2, 0.52, 0.25, 400, 2),
        ItemStat(3, 0.98, 0.25, 399),
    )}
    assert [s.low_sample for s in report.synergies[100]] == [False] * 4 + [True]


def test_kit_rejects_bad_samples_and_incomplete_paths(items):
    kit = _kit([
        _route([1, 2, 3], 399, 0.99), _route([1, 2, 3], None, 0.87),
        _route([1, 2, 3], 500, None), _route([1, 2, 3], 482, 53),
        _route([1, 2, 2], 600, 0.6), _route([1, 2], 800, 0.52),
    ], slots={"1": [{"id": 1, "winRate": 0.7, "sampleCount": 399}]})
    report = analyze_builds({}, items, kit=kit)
    assert report.combos == () and report.first is None
    assert "400" in report.note


def test_kit_champion_and_patch_mismatch_keep_aramgg(items):
    kit = _kit([_route([1, 2, 3], 500, 0.65)])
    detail = {"championId": 30, "gamePatch": "16.24",
              "items": [{"id": 2, "stats": {"winRate": 0.5, "pickRate": 0.3}}]}
    fallback = analyze_builds(detail, items)
    assert analyze_builds(detail, items, kit={**kit, "champion": {"id": 40}}) == fallback
    assert analyze_builds(detail, items, kit={**kit, "gamePatch": "16.23"}) == fallback
    assert analyze_builds(detail, items, kit={"items": {"filtered": {}}}) == fallback


def test_kit_comparisons_use_each_slots_joint_sample_and_keep_win_rate_order(items):
    pair = {"id": 100, "sampleCount": 400, "winRate": 0.54,
            "withoutItemWinRate": 0.56, "synergyDelta": -0.02,
            "withoutAugmentWinRate": 0.43, "interaction": 0.11}
    item = {"id": 2, "sampleCount": 9000, "winRate": 0.7, "augmentSpecific": [pair]}
    slot_one = {**pair, "slot": 1, "sampleCount": 1200, "winRate": 0.5336,
                "withoutItemWinRate": 0.4795, "synergyDelta": 0.0541}
    slot_two = {**pair, "slot": 2, "sampleCount": 399, "winRate": 0.8,
                "withoutItemWinRate": 0.5, "synergyDelta": 0.3}
    kit = _kit(singles=[item], slots={
        "1": [{**item, "augmentSpecific": [slot_one, slot_two, pair]}],
        "2": [{**item, "augmentSpecific": [slot_two, slot_one, pair]}],
    })
    report = analyze_builds({}, items, kit=kit)
    assert report.synergies[100] == (
        ItemStat(2, 0.54, None, 400, None, 0.56, -0.02),
        ItemStat(2, 0.5336, None, 1200, 1, 0.4795, 0.0541),
        ItemStat(2, 0.8, None, 399, 2, 0.5, 0.3),
    )
    assert [s.low_sample for s in report.synergies[100]] == [False, False, True]
    assert report.first == ItemStat(2, 0.7, None, 9000, 1)
    assert report.singles == (ItemStat(2, 0.7, None, 9000),)


def _kit_comparison(items, **fields):
    pair = {"id": 100, "sampleCount": 530, "winRate": 0.55,
            "withoutAugmentWinRate": 0.5, "interaction": 0.05, **fields}
    item = {"id": 1, "sampleCount": 6300, "winRate": 0.5,
            "withoutItemWinRate": 0.5, "synergyDelta": 0.05, "augmentSpecific": [pair]}
    report = analyze_builds({}, items, kit=_kit(singles=[item]))
    return report.synergies[100][0]


@pytest.mark.parametrize("joint, baseline, source, expected", [
    (0.5194, 0.5126, {"synergyDelta": 0.0067}, 0.0067),
    (0.51, 0.54, {"synergyDelta": -0.0301}, -0.0301),
    (0.51, 0.51, {"synergyDelta": 0}, 0),
    (0.53, 0.46, {}, 0.07),
    (0.46, 0.53, {}, -0.07),
    (0, 1, {}, -1),
    (1, 0, {}, 1),
])
def test_kit_comparison_keeps_rounded_delta_or_derives_missing_delta(
        items, joint, baseline, source, expected):
    stat = _kit_comparison(items, winRate=joint, withoutItemWinRate=baseline, **source)
    assert stat.without_item_win_rate == baseline
    assert stat.synergy_delta == pytest.approx(expected)


@pytest.mark.parametrize("delta", [
    0.05011, 0.04989, -0.05, 5, None, True, "bad", float("nan"), float("inf"),
])
def test_kit_invalid_explicit_delta_keeps_control_without_recalculating(items, delta):
    stat = _kit_comparison(items, withoutItemWinRate=0.5, synergyDelta=delta)
    assert stat == ItemStat(1, 0.55, None, 530, None, 0.5, None)


@pytest.mark.parametrize("fields", [
    {}, {"withoutItemWinRate": None}, {"withoutItemWinRate": True},
    {"withoutItemWinRate": -0.01}, {"withoutItemWinRate": 1.01},
    {"withoutItemWinRate": "bad"}, {"withoutItemWinRate": float("nan")},
])
def test_kit_no_valid_control_never_uses_parent_or_other_augment_statistics(items, fields):
    stat = _kit_comparison(items, synergyDelta=0.05, **fields)
    assert stat == ItemStat(1, 0.55, None, 530)
