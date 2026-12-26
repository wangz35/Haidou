"""Foreground-only fallback. Test pixels are synthetic and contain no player data."""
from unittest.mock import Mock, patch

import numpy as np
import pytest

from draft_screen import ClientRect, DraftScreen, _capture, _foreground_client, _label_boxes, _mode
from draft_analyzer import analyze_draft
from draft_team import team_bounds
from draft_bench import bench_bounds
from lcu_bridge import GameState, LcuBridge
from main import arguments
from ocr_engine import OCREngine

CHAMPS = {i: {"name": f"测试{i}", "title": f"称号{i}"} for i in range(1, 10)}
RECT = ClientRect(73, -1280, 112, 1024, 576)


def scene():
    return np.zeros((576, 1024, 3), np.uint8)


@pytest.fixture
def reader(tmp_path):
    d = DraftScreen(tmp_path)
    d._catalog = CHAMPS
    d._team, d._bench, d._ocr = Mock(), Mock(), Mock()
    d._team.read.return_value = ((1, 2, 3, 4, 5), 2)
    d._bench.read.return_value = ((6, 7, 8, 9, 6, 5, 404), True)
    d._ocr.read_label.return_value = "海克斯大乱斗"
    return d


@pytest.mark.parametrize("text,expected", [
    ("海克斯大乱斗", 2400), ("海克斯大亂鬥", 2400), ("arammayhem", 2400),
    ("极地大乱斗", 450), ("隨機單中", 450), ("", None), ("乱斗", None), ("海克斯", None)
])
def test_no_mode_inference_from_partial_title(text, expected):
    assert _mode(text) == expected


def test_title_reader_does_not_fuzzily_match_low_confidence():
    engine = OCREngine()
    engine._reader = Mock(side_effect=[([["海克斯大乱斗", .6]], None),
                                        ([[" 海克斯 大乱斗 ", .9]], None), (None, None)])
    pixels = scene()[200:221, 300:401]
    assert engine.read_label(pixels) == ""
    assert engine.read_label(pixels) == "海克斯大乱斗"
    assert engine.read_label(pixels) == ""


def test_direct_no_client_no_capture_and_positive_lcu_live_priority(reader):
    with patch("draft_screen._foreground_client", return_value=None) as active, \
            patch("draft_screen._capture") as grab:
        for phase in ("ChampSelect", "Lobby", "InProgress", "GameStart", "Reconnect"):
            state = GameState(phase, 1)
            assert reader.fallback(state, CHAMPS) is state
        active.assert_not_called()
        waiting = GameState(message="客户端连接文件为空")
        assert reader.fallback(waiting, CHAMPS) is waiting
        active.assert_called_once()
        grab.assert_not_called()


def test_only_expected_client_class_and_process_can_qualify():
    if not hasattr(__import__("ctypes"), "WinDLL"):
        pytest.skip("Windows only")
    with patch("draft_screen.ctypes.WinDLL") as dll, patch("draft_screen.psutil.Process") as proc:
        u = dll.return_value
        u.GetForegroundWindow.return_value = 73
        u.IsIconic.return_value = False
        u.GetClassNameW.side_effect = lambda h, buf, n: setattr(buf, "value", "RiotWindowClass")
        assert _foreground_client() is None
        proc.assert_not_called()
        u.GetClassNameW.side_effect = lambda h, buf, n: setattr(buf, "value", "RCLIENT")
        proc.return_value.name.return_value = "browser.exe"
        assert _foreground_client() is None
        proc.return_value.name.return_value = "LeagueClientUx.exe"
        def size(_, rect):
            rect._obj.right, rect._obj.bottom = 1024, 576
            return True
        u.GetClientRect.side_effect = size
        assert _foreground_client() == ClientRect(73, 0, 0, 1024, 576)
        u.IsIconic.return_value = True
        assert _foreground_client() is None


def test_cropped_capture_and_mid_scan_focus_change():
    def grab(bounds):
        x1, y1, x2, y2 = bounds
        assert -1280 <= x1 < x2 <= -256 and 112 <= y1 < y2 <= 688
        return np.full((y2 - y1, x2 - x1, 4), 255, np.uint8)
    with patch("mss.MSS") as mss, patch("draft_screen._foreground_client", return_value=RECT) as fg:
        screenshot = mss.return_value.__enter__.return_value.grab
        screenshot.side_effect = grab
        image = _capture(RECT)
        assert screenshot.call_count == 4
        expected = scene()
        for x, y, w, h in [team_bounds(1024, 576), bench_bounds(1024, 576), *_label_boxes(1024, 576)]:
            expected[y:y+h, x:x+w] = 255
        assert np.array_equal(expected, image)
        screenshot.reset_mock()
        fg.side_effect = [RECT, None]
        assert _capture(RECT) is None
        screenshot.assert_called_once()


def test_empty_lockfile_recovers_draft_then_prefers_live_and_lcu(reader, tmp_path):
    path = tmp_path / "lockfile"
    path.write_bytes(b"")
    bridge = LcuBridge(path)
    try:
        with patch("draft_screen._foreground_client", return_value=RECT), \
                patch("draft_screen._capture", return_value=scene()+20) as grab, \
                patch.object(bridge, "_get", side_effect=[None, {"activePlayer": {"championId": 4}}, "Lobby"]):
            initial = bridge.poll(CHAMPS)
            assert initial.phase == "Disconnected" and "为空" in initial.message
            draft = reader.fallback(initial, CHAMPS)
            assert (draft.phase, draft.source, draft.queue_id) == ("ChampSelect", "Screen", 2400)
            assert (draft.champion_id, draft.team, draft.bench) == (3, (1, 2, 3, 4, 5), (6, 7, 8, 9))
            assert reader.fallback(bridge.poll(CHAMPS), CHAMPS).source == "Live"
            path.write_text("LeagueClient:10:49001:test-only:https")
            assert reader.fallback(bridge.poll(CHAMPS), CHAMPS).source == "LCU"
            grab.assert_called_once()
    finally:
        bridge.close()


def test_no_spurious_lobby_selection_or_conflicting_mode(reader):
    reader._team.read.return_value = ((None,) * 5, None)
    reader._bench.read.return_value = ((), False)
    assert reader.read(scene(), CHAMPS) is None
    reader._ocr.read_label.assert_not_called()
    reader._team.read.return_value = ((1, 2, 3, 4, 5), 0)
    reader._ocr.read_label.return_value = ""
    assert reader.read(scene(), CHAMPS) is None
    reader._bench.read.return_value = ((6,), True)
    assert reader.read(scene(), CHAMPS).queue_id is None
    reader._ocr.read_label.return_value = "极地大乱斗"
    other = reader.read(scene(), CHAMPS)
    assert other.queue_id == 450
    assert analyze_draft(other, Mock(), {}) is None
    assert reader.read(scene()[:, :500], CHAMPS) is None


def test_only_unique_known_teammate_can_be_self_if_gold_title_missing(reader):
    reader._team.read.return_value = ((1, 2, None, 4, 5), None)
    reader._ocr.read_label.side_effect = ["海克斯大乱斗", "称号4", "海克斯大乱斗", "称号8"]
    state = reader.read(scene(), CHAMPS)
    assert state.local_index == 3 and state.champion_id == 4 and state.team[2] is None
    assert reader.read(scene(), CHAMPS).champion_id is None


def test_capture_failure_is_visible_but_never_leaks_exception(reader):
    with patch("draft_screen._foreground_client", return_value=RECT), \
            patch("draft_screen._capture", side_effect=RuntimeError("private string")):
        result = reader.fallback(GameState(), CHAMPS)
        assert result.phase == "ClientOpen" and "失败" in result.message
        assert "private" not in repr(result)


def test_screenshot_replay_cli_is_always_offline(tmp_path):
    file = tmp_path / "选人.png"
    file.touch()
    cfg = arguments(["--draft-image", str(file)])
    assert cfg.offline and cfg.preview_draft and cfg.draft_image == file
    for incompatible in (["--preview", "1"], ["--preview-draft"], ["--sync"], ["--pin", "3"]):
        with pytest.raises(SystemExit):
            arguments(["--draft-image", str(file), *incompatible])
