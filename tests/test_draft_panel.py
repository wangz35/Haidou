"""Isolated draft interactions and client phase changes, with no network or real inputs."""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from data_fetcher import Snapshot
from draft_analyzer import analyze_draft
from lcu_bridge import GameState
from main import Controller, arguments, draft_example
from overlay import Overlay, View


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def hud(app, tmp_path):
    settings = QSettings(str(tmp_path / "draft.ini"), QSettings.Format.IniFormat)
    widget = Overlay(cache=tmp_path, settings=settings)
    yield widget
    widget.close()


@pytest.fixture
def roster():
    s = draft_example()
    ids = s.team + s.bench
    heroes = {cid: {"id": cid, "name": f"英雄{cid}",
                    "roles": ["tank" if cid in (223, 72) else "marksman"]}
              for cid in ids}
    stats = {cid: {"winRate": .56 if cid == 72 else .50, "sampleCount": 800,
                   "damageToChampions": 100, "physicalDamageToChampions": 50,
                   "magicDamageToChampions": 45, "trueDamageToChampions": 5,
                   "timeCcingOthers": 40, "healsOnTeammates": 3000,
                   "damageShieldedOnTeammates": 0}
             for cid in ids}
    return Snapshot("16.24.1", "16.24", "", {}, heroes, {}), stats


def left_click(hud, x, y):
    pos = QPoint(round(x * hud._scale), round(y * hud._scale))
    QTest.mouseClick(hud, Qt.MouseButton.LeftButton, pos=pos)
    assert not hud.grab().isNull()


def test_trial_only_changes_local_simulation_and_cancels_on_refresh(hud, roster):
    state = draft_example()
    hud.present(View(draft=analyze_draft(state, *roster)))
    panel = hud.draft_panel
    assert panel.data.me.id == 157 and panel.data.suggestion.hero.id == 72
    pin, refresh = Mock(), Mock()
    hud.pin_card.connect(pin)
    hud.refresh_hero.connect(refresh)
    left_click(hud, 90, 542)
    assert panel.trial == 72 and panel.data.me.id == 157
    assert panel.data.composition.tanks == 1 and panel.data.swaps[72].after.tanks == 2
    hud.present(View(draft=analyze_draft(state, *roster)))
    assert panel.trial == 72
    left_click(hud, 90, 542)
    assert panel.trial is None
    left_click(hud, 90, 542)
    hud.present(View(draft=analyze_draft(replace(state, bench=(72,)), *roster)))
    assert panel.trial is None and len(panel.shown) == 1
    pin.assert_not_called()
    refresh.assert_not_called()


def test_pagination_build_toggle_compact_and_exit(hud, roster):
    hud.present(View(draft=analyze_draft(draft_example(), *roster)))
    panel = hud.draft_panel
    left_click(hud, 165, 500)
    assert panel.full and panel.pages == 2 and len(panel.shown) == 10
    left_click(hud, 517, 499)
    assert panel.page == 1 and len(panel.shown) == 1
    left_click(hud, 517, 499)
    assert panel.page == 0
    left_click(hud, 439, 499)
    assert panel.page == 1
    left_click(hud, 430, 23)
    assert panel.builds
    left_click(hud, 430, 23)
    assert not panel.builds and panel.page == 1
    hud.action("8")
    assert hud._compact and not hud.grab().isNull()
    hud.action("8")
    left_click(hud, 53, 495)
    assert not panel.full and panel.page == 0
    left_click(hud, 90, 542)
    left_click(hud, 430, 23)
    hud.present(View())
    assert not panel.data and not panel.builds and panel.trial is None


def test_select_updates_when_only_ally_changes_then_enters_game(hud, roster):
    bridge, engine = Mock(), Mock()
    c = Controller(hud, Mock(), bridge, engine, offline=True)
    try:
        state = draft_example()
        c.snapshot, c.roster_stats = roster
        c.state, c.detail = GameState("Lobby", 157), {"championId": 157}
        c._polled(state, None)
        assert c.poll_timer.interval() == 1000 and not c.scan_timer.isActive()
        left_click(hud, 90, 542)
        c._polled(replace(state, team=(110, 157, 11, 25, 101)), None)
        assert hud.view.draft.composition.tanks == 0
        assert hud.draft_panel.trial is None
        hud.action("6")
        engine.scan.assert_not_called()
        bridge.poll.assert_not_called()
        c._polled(replace(state, queue_id=450), None)
        assert hud.view.other_queue and hud.view.draft is None and not hud.grab().isNull()
        c._polled(state, None)
        c._polled(GameState("InProgress", 157), None)
        assert not hud.view.other_queue and not hud.view.draft
        assert c.scan_timer.isActive() and c.poll_timer.interval() == 2000
        assert len(hud.view.slots) == 3 and not hud.grab().isNull()
    finally:
        c.stop()


def test_preview_is_offline_and_never_reads_the_client(hud, roster):
    args = arguments(["--preview-draft"])
    assert args.offline and args.preview == 157
    fetcher, bridge, engine = Mock(), Mock(), Mock()
    fetcher.load.return_value = roster[0]
    c = Controller(hud, fetcher, bridge, engine, preview_draft=True)
    try:
        c.start()
        assert c.offline and hud.view.preview and hud.view.draft.me.id == 157
        assert not c.scan_timer.isActive() and not c.poll_timer.isActive()
        assert not c.sync_timer.isActive()
        assert not hud.grab().isNull()
        fetcher.refresh.assert_not_called()
        bridge.poll.assert_not_called()
        engine.scan.assert_not_called()
    finally:
        c.stop()


def test_f7_reads_screen_on_disconnect_and_reveals_real_draft(hud, roster):
    bridge, engine = Mock(), Mock()
    bridge.poll.return_value = GameState(message="客户端连接文件为空")
    c = Controller(hud, Mock(), bridge, engine, offline=True)
    try:
        c.snapshot, c.roster_stats = roster
        c.live_names = c.snapshot.champions
        c.state, c.detail = GameState("Lobby", 157), {"championId": 157}
        c.draft_screen = Mock()
        c.draft_screen.fallback.return_value = replace(draft_example(), source="Screen",
                                                       message="选人中 · 屏幕识别")
        def job(key, work, callback):
            assert key == "poll"
            callback(work(), None)
        c._job = job
        hud.action("8")
        assert hud._compact
        hud.action("7")
        assert not hud._compact and hud.view.draft.me.id == 157
        assert "屏幕识别" in hud.view.phase
        hud.action("draft-builds")
        assert hud.draft_panel.builds
        hud.action("7")
        assert not hud.draft_panel.builds and not hud.grab().isNull()
        bridge.poll.return_value = GameState("InProgress", 157, "Live", "对局中")
        c.poll()
        assert c.draft_screen.fallback.call_count == 2
        assert hud.view.draft is None and c.scan_timer.isActive()
    finally:
        c.stop()


@pytest.mark.parametrize("args", [["--pin", "1"], ["--preview", "1"], ["--sync"], ["--image", "img.png"]])
def test_preview_rejects_incompatible_options(args):
    with pytest.raises(SystemExit):
        arguments(["--preview-draft", *args])


def test_legacy_metrics_retry_and_stale_draft_response(hud, roster):
    c = Controller(hud, Mock(), Mock(), Mock())
    try:
        c.snapshot, metrics = roster
        c.state = draft_example()
        c.kit_index = Mock(day="2026-12-20")
        c.kit = Mock()
        c._job = Mock()
        c.roster_stats = {110: {"winRate": .50, "sampleCount": 800}}
        c._fill_draft_stats()
        _, work, loaded = c._job.call_args.args
        work()
        c.kit.detail.assert_called_once_with(c.kit_index, 110, offline=False, need_stats=True)
        loaded(None, TimeoutError())
        assert 110 not in c.draft_attempted and c.next_draft_try > 0
        c._fill_draft_stats()
        assert c._job.call_count == 1
        c.next_draft_try = 0
        c._fill_draft_stats()
        assert c._job.call_count == 2
        current = c._job.call_args.args[2]
        doc = {"champion": {"id": 110, "stats": metrics[110]}}
        c._merge_stats(110, {"champion": {"id": 101, "stats": metrics[101]}})
        assert "damageToChampions" not in c.roster_stats[110]
        current(doc, None)
        assert c.roster_stats[110] == metrics[110]
        c.kit_index = Mock(day="2026-12-21")
        c.roster_stats[110] = {"winRate": .50, "sampleCount": 800}
        current(doc, None)
        assert "damageToChampions" not in c.roster_stats[110]
    finally:
        c.stop()
