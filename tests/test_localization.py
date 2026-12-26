"""The HUD stays in Simplified Chinese while recognizing either game locale."""

from dataclasses import replace
from unittest.mock import Mock, patch

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from augment_ranker import analyze_augments, best_slot
from build_analyzer import BuildReport, ItemStat
from data_fetcher import Snapshot
from language_store import TaiwanNames
from lcu_bridge import live_champion
from main import Controller, arguments
from ocr_engine import CardRead, ScanResult, match_name
from overlay import Overlay


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def hud(app, tmp_path):
    settings = QSettings(str(tmp_path / "labels.ini"), QSettings.Format.IniFormat)
    settings.setValue("language", "zh-TW")  # Persisted by the former toggle.
    settings.sync()
    w = Overlay(cache=tmp_path, settings=settings, preview=True)
    yield w
    w.close()


def click(w, x, y):
    QTest.mouseClick(w, Qt.MouseButton.LeftButton,
                     pos=QPoint(round(x * w._scale), round(y * w._scale)))


def demo():
    snap = Snapshot("16.24.5", "16.24", "",
                    {3081: {"id": 3081, "name": "命运之武器", "rarity": 1},
                     1002: {"id": 1002, "name": "尖端发明家", "rarity": 1}},
                    {950: {"id": 950, "name": "纳亚菲利"}},
                    {2517: {"id": 2517, "name": "无穷饥渴"}})
    names = TaiwanNames({950: {"name": "娜菲芮", "title": "百犬之牙"}},
                        {3081: "命定武器", 1002: "頂尖發明家"}, {2517: "無盡飢渴"})
    return snap, names


def painted_labels(hud):
    with patch.object(hud, "_text", wraps=hud._text) as printed:
        assert not hud.grab().isNull()
        return {str(call.args[4]) for call in printed.call_args_list}


def test_stale_preference_and_former_language_controls_do_nothing(hud):
    assert "海克斯大乱斗" in hud.windowTitle()
    labels = painted_labels(hud)
    assert "海克斯大乱斗" in labels
    assert not ({"简", "繁", "F9"} & labels)
    with patch.object(hud, "action", wraps=hud.action) as dispatched:
        click(hud, 421, 23)
        click(hud, 451, 23)
        click(hud, 290, hud._design_height - 18)
        dispatched.assert_not_called()
    hud.action("8")
    assert hud._compact
    with patch.object(hud, "action", wraps=hud.action) as dispatched:
        click(hud, 451, 23)
        dispatched.assert_not_called()
    hud.action("14")
    assert hud._compact
    hud.action("8")
    assert painted_labels(hud) == labels


def test_windows_registers_existing_actions_without_f9(hud):
    # Stub the Win32 calls so the test never binds a real global shortcut.
    with patch("overlay.ctypes") as native, patch("overlay.sys") as platform:
        platform.platform = "win32"
        win32 = native.windll.user32
        win32.RegisterHotKey.return_value = True
        hud.view.preview = False
        try:
            hud.setup_windows()
            registered = {(call.args[2] & ~0x4000, call.args[3])
                          for call in win32.RegisterHotKey.call_args_list}
            assert registered == {
                (0, 0x75), (0, 0x76), (0, 0x77), (4, 0x77),  # F6–F8, Shift+F8
                (4, 0x75),  # Shift+F6 toggles the fixed card count
                (2, 0x70), (2, 0x71), (2, 0x72), (2, 0x75),  # Ctrl+F1–F3, Ctrl+F6
            }
            assert 14 not in hud._bound
        finally:
            hud.close()


def test_taiwanese_ocr_and_live_input_keep_display_and_recommendations_in_chinese(hud):
    snap, names = demo()
    detail = {"championId": 950, "augments": [
        {"id": 3081, "stats": {"games": 500, "winRate": .52}},
        {"id": 1002, "stats": {"games": 450, "winRate": .51}},
    ]}
    c = Controller(hud, Mock(), Mock(), Mock(), offline=True, preview=950)
    try:
        c.snapshot = snap
        c._set_names(snap, names)
        c.view.champion, c.view.items = snap.champions[950], snap.items
        c.view.build = BuildReport(first=ItemStat(2517, .5, .04, 500))
        assert c.aliases_loaded
        for label in ("娜菲芮", "百犬之牙", "纳亚菲利"):
            assert live_champion({"activePlayer": {"championName": label}}, c.live_names) == 950
        assert "name_tw" not in snap.champions[950]
        aliases = c.engine.set_aliases.call_args.args[0]
        c.cards = analyze_augments(snap, detail)
        raw = ("待辨識原字", "命定武器", "頂尖發明家")
        c.reads = ScanResult(True, tuple(CardRead(s, match_name(s, c.cards, aliases)) for s in raw))
        c.render()
        slots = c.view.slots
        assert [slot.name for slot in slots] == ["", "命运之武器", "尖端发明家"]
        assert best_slot(s.stats for s in slots) == 1 and c.pin is None
        assert c.view.marked is None
        labels = painted_labels(hud)
        assert {"纳亚菲利", "无穷饥渴", "命运之武器", "尖端发明家", "推荐", "待辨識原字", "未匹配"} <= labels
        assert not ({"娜菲芮", "無盡飢渴", "命定武器", "頂尖發明家"} & labels)
        click(hud, 440, 90)  # Mark the right card despite the middle recommendation.
        assert c.view.slots == slots and c.view.marked is slots[2].stats and c.pin == 1002
        c._updated_language(snap, names, None)
        assert c.view.marked is slots[2].stats and c.pin == 1002
        assert best_slot(s.stats for s in c.view.slots) == 1
        assert {"推荐", "已标"} <= painted_labels(hud)
        hud.action("13")
        assert c.view.marked is None and c.view.slots == slots
        c.engine.scan.assert_not_called()
        c.fetcher.refresh.assert_not_called()
        c.bridge.poll.assert_not_called()
    finally:
        c.stop()


def test_stale_alias_callback_is_ignored_and_valid_names_can_be_cleared(hud):
    snap, names = demo()
    c = Controller(hud, Mock(), Mock(), Mock(), offline=True, preview=950)
    try:
        c.snapshot = snap
        c.view.items, c.view.version = snap.items, snap.version
        c._set_names(snap, None)
        c.engine.set_aliases.assert_called_once_with({})
        c.render()
        c._updated_language(replace(snap, version="16.24.4"), names, None)
        c._updated_language(replace(snap, patch="16.23"), names, None)
        c._updated_language(snap, None, ValueError("offline"))
        assert not c.aliases_loaded and c.live_names == snap.champions
        c.engine.set_aliases.assert_called_once_with({})
        c._updated_language(snap, names, None)
        assert c.aliases_loaded and c.live_names[950]["name_tw"] == "娜菲芮"
        assert hud._item_name(2517) == "无穷饥渴"
        c._set_names(None, None)
        assert not c.aliases_loaded and not c.live_names
        c.engine.set_aliases.assert_called_with({})
    finally:
        c.stop()


def test_language_switch_removed_from_command_line(capsys):
    assert not hasattr(arguments([]), "lang")
    with pytest.raises(SystemExit) as invalid:
        arguments(["--lang", "zh-TW"])
    assert invalid.value.code == 2 and "--lang" in capsys.readouterr().err
