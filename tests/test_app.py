"""Application-level tests use an isolated Qt window without attaching to a game."""

from threading import Event
import time
from unittest.mock import Mock, patch

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from data_fetcher import Snapshot
from aramkit import KitStore
from augment_ranker import analyze_augments, best_slot
from build_analyzer import BuildReport, ItemStat
from lcu_bridge import GameState
from main import Controller, arguments, example_slots, next_delay
from ocr_engine import CardRead, OCREngine, ScanResult
from overlay import Overlay, View, points


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def hud(app, tmp_path):
    settings = QSettings(str(tmp_path / "hud.ini"), QSettings.Format.IniFormat)
    widget = Overlay(cache=tmp_path, settings=settings)
    yield widget
    widget.close()


def pump(app, condition, timeout=3):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "worker did not complete"
        app.processEvents()
        time.sleep(0.005)


def snapshot():
    heroes = {i: {"id": i, "name": f"英雄{i}"} for i in (1, 2)}
    augs = {i: {"id": i, "name": f"海克斯{i}", "rarity": 1,
                "stats": {"winRate": 0.49}} for i in (1, 2, 3)}
    return Snapshot("16.24.4", "16.24", "2026-12-23T00:00:00+08:00", augs, heroes, {})


def detail(snap, cid, offline):
    assert offline
    return {"championId": cid, "augments": [
        {"id": cid, "stats": {"winRate": 0.55, "games": 500}}
    ]}


def test_hud_flags_collapse_drag_persistence_and_reset(app, hud):
    flags = hud.windowFlags()
    for flag in (Qt.WindowType.WindowStaysOnTopHint, Qt.WindowType.WindowDoesNotAcceptFocus,
                 Qt.WindowType.FramelessWindowHint):
        assert flags & flag
    assert hud.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert hud.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose)
    hud.present(View())
    assert len(hud.view.slots) == 3 and not hud.grab().isNull()
    normal = hud.height()
    hud.action("8")
    assert hud.height() < normal
    hud.action("9")
    assert hud.height() == normal
    hud.move(37, 42)
    hud.close()
    other = Overlay(cache=hud.cache, settings=hud._settings)
    assert other.pos() == hud.pos()
    other.close()


def test_no_hero_sync_or_automatic_ocr_in_preview(app, hud):
    fetcher = Mock()
    fetcher.load.return_value = snapshot()
    fetcher.detail.side_effect = detail
    engine, bridge = Mock(), Mock()
    controller = Controller(hud, fetcher, bridge, engine, offline=True, preview=1)
    try:
        controller.start()
        pump(app, lambda: not controller.busy)
        assert hud.view.champion["id"] == 1
        assert hud.view.preview and len(hud.view.slots) == 3
        assert all(slot.stats is not None for slot in hud.view.slots)
        assert not hud.grab().isNull()
        bridge.poll.assert_not_called()
        engine.scan.assert_not_called()
        fetcher.refresh.assert_not_called()
        assert not controller.scan_timer.isActive()
        assert len(example_slots({}).slots) == 3
    finally:
        controller.stop()


def test_closing_tool_window_terminates_event_loop(app, hud):
    hud.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    hud.show()
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(lambda: app.exit(3))
    timeout.start(1200)
    QTimer.singleShot(0, hud.close)
    assert app.exec() == 0
    timeout.stop()


def test_slow_frame_coalesces_manual_requests_and_never_replays_ticks(app, hud):
    assert [next_delay(i) for i in (0, 200, 750, 1800)] == [750, 550, 120, 120]
    fetcher, bridge, engine = Mock(), Mock(), Mock()
    fetcher.load.return_value = snapshot()
    fetcher.detail.side_effect = detail
    bridge.poll.return_value = GameState("InProgress", 1, "Live", "对局中")
    gate = Event()
    calls = []

    def scan(names, force=False):
        calls.append(force)
        assert gate.wait(3)
        return ScanResult(True, (CardRead(names[0], names[0]), CardRead(),
                                 CardRead("未识别原文")), "已匹配 1/3")

    engine.scan.side_effect = scan
    c = Controller(hud, fetcher, bridge, engine, offline=True)
    try:
        c.start()
        pump(app, lambda: calls and c.detail is not None)
        assert not c.scan_timer.isActive()
        for _ in range(8):
            c.scan()
            hud.action("6")
        assert calls == [False]
        gate.set()
        pump(app, lambda: len(calls) == 2 and "ocr" not in c.busy)
        assert calls == [False, True] and c.scan_timer.isActive()
        assert hud.view.slots[0].stats.fit.grade == "S"
        assert hud.view.slots[1].raw == "" and hud.view.slots[2].raw == "未识别原文"
        assert not hud.grab().isNull()
        c._polled(GameState("Lobby"), None)
        assert not c.scan_timer.isActive()
        assert not any(slot.stats for slot in hud.view.slots)
    finally:
        gate.set()
        c.stop()


def test_late_hero_response_cannot_replace_new_pick(app, hud):
    fetcher, bridge, engine = Mock(), Mock(), Mock()
    fetcher.load.return_value = snapshot()
    gate = Event()

    def blocked(snap, cid, offline):
        if cid == 1:
            assert gate.wait(3)
        return detail(snap, cid, offline)

    fetcher.detail.side_effect = blocked
    bridge.poll.return_value = GameState("ChampSelect", 1)
    c = Controller(hud, fetcher, bridge, engine, offline=True)
    try:
        c.start()
        pump(app, lambda: "detail" in c.busy)
        bridge.poll.return_value = GameState("ChampSelect", 2)
        hud.action("7")
        pump(app, lambda: c.state.champion_id == 2)
        gate.set()
        pump(app, lambda: not c.busy)
        assert c.view.champion["id"] == c.detail["championId"] == 2
        assert c.cards["海克斯2"].fit.grade == "S"
        assert not c.cards["海克斯1"].fit.grade
        engine.scan.assert_not_called()
    finally:
        gate.set()
        c.stop()


def test_late_ocr_after_match_end_is_discarded(app, hud):
    fetcher, bridge, engine = Mock(), Mock(), Mock()
    fetcher.load.return_value = snapshot()
    bridge.poll.return_value = GameState("InProgress")
    gate = Event()

    def blocked(*_, **kwargs):
        assert gate.wait(3)
        return ScanResult(True, (CardRead("旧", "海克斯1"), CardRead(), CardRead()))

    engine.scan.side_effect = blocked
    c = Controller(hud, fetcher, bridge, engine, offline=True)
    try:
        c.start()
        pump(app, lambda: "ocr" in c.busy)
        c._polled(GameState("EndOfGame"), None)
        gate.set()
        pump(app, lambda: not c.busy)
        assert not c.view.slots[0].raw and not c.scan_timer.isActive()
    finally:
        gate.set()
        c.stop()


def seed_kit(hud):
    snap = snapshot()
    snap.items.update({iid: {"id": iid, "name": f"装备{iid}", "isLegendary": True}
                       for iid in (41, 42, 43)})
    store = KitStore(hud.cache)
    index = store.install(snap, {"version": "16.24", "dataDate": "2026-12-20",
                                "dataPath": "data/16.24-20261220-abcdef"},
                          {"all": [{"id": aid, "sampleCount": 30000 + aid, "winRate": 0.5 + aid/100}
                                   for aid in snap.augments]})
    item = {"id": 41, "winRate": 0.45, "sampleCount": 4000, "pickRate": 0.5,
            "augmentSpecific": [{"id": 2, "sampleCount": 850, "winRate": 0.61, "slot": 1,
                                 "withoutItemWinRate": 0.51, "synergyDelta": 0.1}]}
    hero = {"champion": {"id": 1},
            "items": {"unfiltered": {"all": [], "slots": {"1": [item]}}},
            "builds": {"unfiltered": {"archetypes": [{"key": "ap", "profiles": [{"routes": [
                {"purchaseOrder": [{"id": i} for i in (41, 42, 43)], "sampleCount": 4400,
                 "winRate": 0.52}]}]}]}}}
    store.install_detail(index, 1, hero)
    return snap, index


def test_global_reference_changes_source_only_as_complete_same_patch_group(hud):
    snap, index = seed_kit(hud)
    ratings = dict(index.ratings)
    hero = detail(snap, 1, True)
    card = analyze_augments(snap, hero, kit_ratings=ratings)["海克斯1"]
    assert card.global_source == "ARAMKit" and card.global_stats.games == 30001
    assert card.reference.position == 3 and card.hero.games == 500 and card.fit.position == 1
    ratings.pop(3)
    fallback = analyze_augments(snap, hero, kit_ratings=ratings)["海克斯1"]
    assert fallback.global_source == "aramgg" and fallback.global_stats.games is None
    snap = Snapshot("16.25.1", "16.25", "", snap.augments, snap.champions, snap.items)
    wrong_patch = analyze_augments(snap, hero, kit_ratings=index.ratings)["海克斯1"]
    assert wrong_patch.global_stats.games is None


def test_marking_an_offer_only_changes_joint_section_and_clears_on_reroll(app, hud):
    snap, index = seed_kit(hud)
    fetcher, engine, bridge = Mock(), Mock(), Mock()
    fetcher.load.return_value = snap
    fetcher.detail.side_effect = detail
    c = Controller(hud, fetcher, bridge, engine, offline=True, preview=1, preview_pin=2)
    try:
        c.start()
        pump(app, lambda: not c.busy)
        assert c.view.slots[1].stats == c.view.marked and c.view.marked.hero.augment_id == 2
        assert c.view.links[0].slot == 1 and c.view.links[0].win_rate == 0.61
        assert c.view.links[0].without_item_win_rate == .51
        assert c.view.links[0].synergy_delta == .1
        path = c.view.build.combos[0]
        assert path.win_rate == 0.52 and path.games == 4400 and not hud.grab().isNull()
        hud.action("13")
        assert not c.view.marked and not c.view.links
        hud.action("10")
        assert c.view.marked and not c.view.links and c.view.build.combos[0] == path
        hud.action("11")
        assert c.view.links and c.view.build.combos[0] == path
        c.last_visible = time.monotonic() - 20
        hud.action("10")
        assert c.view.marked.hero.augment_id == 2
        c.preview = None
        c._polled(GameState("ChampSelect", 2), None)
        pump(app, lambda: not c.busy)
        assert not c.view.marked and not c.view.links and not c.view.build.combos
        assert c.view.kit_error and not engine.scan.called and not bridge.poll.called
    finally:
        c.stop()


def test_link_panel_labels_controls_and_low_samples(hud):
    snap = snapshot()
    card = analyze_augments(snap, detail(snap, 1, True))["海克斯1"]
    rows = (ItemStat(41, .5336, None, 58917, 1, .4795, .0541),
            ItemStat(42, .4900, None, 400, 2),
            ItemStat(43, .4012, None, 399, None, .4615, -.0603))
    hud.present(View(champion=snap.champions[1], marked=card,
                     build=BuildReport(synergies={1: rows})))
    with patch.object(hud, "_text", wraps=hud._text) as draw:
        assert not hud.grab().isNull()
        labels = [c.args[4] for c in draw.call_args_list]
        assert {"搭配场次", "搭配胜率", "对照胜率", "差值（百分点）", "58,917 场",
                "53.36%", "47.95%", "+5.41", "399 场", "样本不足", "-6.03"} <= set(labels)
        assert labels.count("样本不足") == 1 and labels.count("—") >= 2
    assert points(None) == "—" and points(0) == points(-0.0) == "0.00"
    assert points(.01) == "+1.00" and points(-.01) == "-1.00"


def test_link_paging_filtering_and_reset_without_changing_pin_or_build(hud):
    snap = snapshot()
    cards = analyze_augments(snap, detail(snap, 1, True))
    rows = tuple(ItemStat(40 + i, .55 - i / 100, None, 500, slot, .5, .05 - i / 100)
                 for i, slot in enumerate((1, 1, 2, 1, 3, 1, None)))
    report = BuildReport(synergies={1: rows, 2: rows[:1]})
    view = View(champion=snap.champions[1], marked=cards["海克斯1"], build=report)
    hud.present(view)
    pins = []
    hud.pin_card.connect(pins.append)

    def click(key):
        rect = next(r for k, r, *_ in hud._link_controls() if k == key)
        pos = rect.center() * hud._scale
        QTest.mouseClick(hud, Qt.MouseButton.LeftButton,
                         pos=QPoint(round(pos.x()), round(pos.y())))

    assert hud._link_rows == rows[:3] and hud._link_pages == 3
    height = hud.height()
    click("next")
    assert hud._link_rows == rows[3:6]
    hud.present(view)  # OCR polling should not reset the page.
    click("next")
    assert hud._link_rows == rows[6:] and hud.height() == height
    click("next")
    assert hud._link_rows == rows[:3]
    click("slot:1")
    assert hud._link_rows == (rows[0], rows[1], rows[3])
    click("prev")
    assert hud._link_rows == (rows[5],)
    click("slot:0")
    assert hud._link_rows == (rows[6],) and hud._link_pages == 1
    click("slot:2")
    assert hud._link_rows == (rows[2],)
    hud.action("8")
    assert not list(hud._link_controls())
    hud.action("8")
    assert hud._link_rows == (rows[2],)
    assert not pins and view.marked is cards["海克斯1"] and view.build is report
    # The controller reuses a mutable View when switching to another augment.
    view.marked = cards["海克斯2"]
    hud.present(view)
    assert hud._link_rows == rows[:1] and not list(hud._link_controls())
    view.marked = cards["海克斯1"]
    hud.present(view)
    assert hud._link_rows == rows[:3]


def test_recent_cards_survive_panel_close_but_are_never_automatically_marked(app, hud):
    snap, _ = seed_kit(hud)
    fetcher, engine, bridge = Mock(), Mock(), Mock()
    fetcher.load.return_value = snap
    fetcher.detail.side_effect = detail
    bridge.poll.return_value = GameState("InProgress", 1)
    engine.scan.side_effect = [ScanResult(True, (CardRead(), CardRead("海克斯2", "海克斯2"),
                                                CardRead())), ScanResult(), ScanResult()]
    c = Controller(hud, fetcher, bridge, engine, offline=True)
    try:
        c.start()
        pump(app, lambda: c.last_visible is not None and not c.busy)
        c.scan()
        pump(app, lambda: not c.busy)
        assert c.view.slots[1].name == "海克斯2" and c.view.marked is None
        hud.action("11")
        assert c.view.marked.name == "海克斯2"
        c.last_visible -= 15
        c.scan()
        pump(app, lambda: not c.busy)
        assert not any(s.name for s in c.view.slots) and c.view.links
        c._polled(GameState("EndOfGame"), None)
        assert not c.view.marked and not c.view.links
    finally:
        c.stop()


def test_fourth_slot_recommendation_click_mark_and_manual_switch(app, hud):
    snap, _ = seed_kit(hud)
    fetcher, engine, bridge = Mock(), Mock(), Mock()
    fetcher.load.return_value = snap
    fetcher.detail.side_effect = lambda *a, **kw: {"championId": 1, "augments": [
        {"id": i, "stats": {"winRate": wr, "games": games}}
        for i, wr, games in [(1, .51, 400), (2, .60, 401), (3, .80, 399)]
    ]}
    bridge.poll.return_value = GameState("InProgress", 1)
    a, b, low = (CardRead(f"海克斯{i}", f"海克斯{i}") for i in (1, 2, 3))
    four = ScanResult(True, (low, CardRead(), a, b), "已匹配 3/4")
    engine.card_count = 4
    three = ScanResult(True, (a, b, low))
    engine.scan.side_effect = [four, ScanResult.empty(4), three, three]
    c = Controller(hud, fetcher, bridge, engine, offline=True)
    try:
        c.start()
        pump(app, lambda: c.last_visible and not c.busy)
        assert c.view.four_cards and not c.pin
        assert best_slot(s.stats for s in c.view.slots) == 3
        assert c.view.slots[0].stats.fit.reason == "样本不足"
        assert not c.view.slots[1].stats
        assert hud.width() == round(724 * hud._scale)
        hud.action("8")
        with patch.object(hud, "_text", wraps=hud._text) as draw:
            assert not hud.grab().isNull()
            assert any("第4张" in str(call.args[4]) for call in draw.call_args_list)
        hud.action("8")

        def click(x, y):
            pos = QPoint(round(x * hud._scale), round(y * hud._scale))
            QTest.mouseClick(hud, Qt.MouseButton.LeftButton, pos=pos)

        click(626, 130)
        assert c.pin == 2 and c.view.links[0].games == 850 and not hud.grab().isNull()
        click(658, 304)
        assert c.pin is None
        c.scan()
        pump(app, lambda: not c.busy)
        assert c.view.four_cards and c.view.scan == "上一轮 · 可标记"
        hud.action("14")
        assert c.pin == 2 and c.view.marked == c.view.slots[3].stats
        c.scan()
        pump(app, lambda: not c.busy)
        assert c.view.four_cards and c.pin == 2
        click(155, 23)
        pump(app, lambda: not c.busy)
        assert engine.card_count == 3 and c.view.slots[1].name == "海克斯2"
        assert len(c.view.slots) == 3 and c.pin == 2 and c.view.links
        hud.action("13")
        hud.action("14")
        c.mark(3)
        assert c.pin is None and hud.width() == round(548 * hud._scale)
    finally:
        c.stop()


def test_four_card_preview_pins_last_without_duplicate_or_capture(app, hud):
    snap, _ = seed_kit(hud)
    fetcher, bridge = Mock(), Mock()
    fetcher.load.return_value = snap
    fetcher.detail.side_effect = detail
    args = arguments(["--preview", "1", "--cards", "4", "--pin", "2", "--offline"])
    engine = OCREngine(card_count=args.cards)
    c = Controller(hud, fetcher, bridge, engine, offline=args.offline,
                   preview=args.preview, preview_pin=args.pin)
    try:
        c.start()
        pump(app, lambda: not c.busy)
        assert c.view.four_cards and c.view.marked is c.view.slots[3].stats
        assert len({s.name for s in c.view.slots if s.name}) == 3
        assert sum(not s.name for s in c.view.slots) == 1
        assert engine._reader is None and not hud.grab().isNull()
        bridge.poll.assert_not_called()
    finally:
        c.stop()
    assert arguments([]).cards is None
    for incompatible in (["--cards", "5"], ["--cards", "4", "--preview-draft"]):
        with pytest.raises(SystemExit):
            arguments(incompatible)


def test_fourth_hotkey_only_bound_in_four_card_layout(hud):
    with patch("overlay.ctypes") as native, patch("overlay.sys") as platform:
        platform.platform = "win32"
        api = native.windll.user32
        api.RegisterHotKey.return_value = True
        hud.setup_windows()
        assert 14 not in hud._bound
        api.RegisterHotKey.reset_mock()
        four = View(slots=View().slots + (View().slots[0],))
        hud.present(four)
        hud.present(four)
        api.RegisterHotKey.assert_called_once()
        assert api.RegisterHotKey.call_args.args[1:] == (14, 0x4002, 0x73)
        assert 14 in hud._bound
        hud.present(View())
        api.UnregisterHotKey.assert_called_once()
        assert api.UnregisterHotKey.call_args.args[1] == 14 and 14 not in hud._bound
        hud.close()


def test_manual_card_count_survives_restart_compact_f7_and_unknown_frames(hud, app):
    def press(x):
        QTest.mouseClick(hud, Qt.MouseButton.LeftButton,
                         pos=QPoint(round(x * hud._scale), round(23 * hud._scale)))

    engine = OCREngine()
    c = Controller(hud, Mock(), Mock(), engine, offline=True)
    try:
        c.render()
        assert len(hud.view.slots) == engine.card_count == 3
        press(201)
        assert engine.card_count == 4 and hud.view.four_cards
        hud.action("8")
        assert hud._compact
        press(150)
        assert len(hud.view.slots) == 3 and engine.card_count == 3
        hud.action("15")
        assert hud.view.four_cards and engine.card_count == 4
        hud.action("8")
        c._reset_scan()
        c.render()
        assert hud.view.four_cards and hud.saved_card_count() == 4
        c.state = GameState("ChampSelect")
        c.set_card_count(3)
        assert engine.card_count == 4
    finally:
        c.stop()
    other = Overlay(hud.cache, settings=QSettings(hud._settings.fileName(), QSettings.Format.IniFormat))
    c = Controller(other, Mock(), Mock(), OCREngine(), offline=True)
    try:
        c.render()
        assert other.view.four_cards and c.engine.card_count == 4
        c.engine.scan = Mock(side_effect=[
            ScanResult(), ScanResult.empty(4, "等待前台游戏窗口"),
            ScanResult.empty(4, "画面全黑，请使用无边框模式"),
            RuntimeError("test"), ScanResult(True, (CardRead(),) * 4, "未读到标题 · F6 重试")
        ])
        for _ in range(5):
            c.manual_scan()
            pump(app, lambda: not c.busy)
            assert other.view.four_cards and c.last_visible is None
        assert other.saved_card_count() == 4
    finally:
        c.stop()
        other.close()


def test_change_during_inference_discards_old_read_and_coalesces_refresh(app, hud):
    gate = Event()
    calls = []
    engine = Mock()
    engine.card_count = 3
    def scan(*_, **kw):
        count = engine.card_count
        calls.append(count)
        assert gate.wait(3)
        return ScanResult(True, (CardRead(str(count)),) * count)
    engine.scan.side_effect = scan
    c = Controller(hud, Mock(), Mock(), engine, offline=True)
    try:
        c.state = GameState("InProgress")
        c.scan()
        pump(app, lambda: bool(calls))
        hud.action("cards-4")
        assert len(c.view.slots) == 4 and not any(s.raw for s in c.view.slots)
        hud.action("6")
        gate.set()
        pump(app, lambda: len(calls) == 2 and not c.busy)
        assert calls == [3, 4]
        assert [s.raw for s in hud.view.slots] == ["4"] * 4
        assert c.scan_timer.isActive()
    finally:
        gate.set()
        c.stop()


def test_preview_clicks_never_change_saved_live_card_count(hud):
    c = Controller(hud, Mock(), Mock(), OCREngine(), preview=1, offline=True)
    try:
        c.render()
        hud.action("cards-4")
        assert len(c.view.slots) == 4 and c.engine.card_count == 4
        assert not hud._settings.contains("cardCount")
    finally:
        c.stop()
