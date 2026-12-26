"""The empty OCR row should say what happened without hiding individual slots."""
from unittest.mock import patch

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from overlay import Overlay, Slot, View, scan_notice


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def hud(app, tmp_path):
    settings = QSettings(str(tmp_path / "scan.ini"), QSettings.Format.IniFormat)
    widget = Overlay(cache=tmp_path, settings=settings)
    yield widget
    widget.close()


def painted(hud, view):
    hud.present(view)
    with patch.object(hud, "_text", wraps=hud._text) as draw:
        assert not hud.grab().isNull()
    return [str(call.args[4]) for call in draw.call_args_list]


@pytest.mark.parametrize("status,reason,action", [
    ("等待对局", "等待进入对局", "自动检测"),
    ("等待前台游戏窗口", "等待前台游戏窗口", "切回对局窗口"),
    ("等待海克斯选择", "等待海克斯选择", "F6"),
    ("未检测到选项 · F6 重试", "未检测到选项", "F6"),
    ("未读到标题 · F6 重试", "未读到标题", "F6"),
    ("识别中", "未读到标题", "F6"),
    ("正在确认卡位", "正在确认卡位", "F6"),
    ("画面全黑，请使用无边框模式", "画面全黑", "无边框"),
    ("截图失败，请使用无边框模式", "截图失败", "无边框"),
    ("OCR 失败，请检查配置", "OCR 识别失败", "模型"),
])
def test_empty_row_explains_cause_once_and_keeps_all_positions(hud, status, reason, action):
    for positions in ("左中右", "1234"):
        view = View(phase="对局中", scan=status, slots=(Slot(),) * len(positions))
        labels = painted(hud, view)
        assert labels.count(reason) == 1
        assert all(position in labels for position in positions)
        assert any(action in label for label in labels)
        assert "识别中" not in labels


def test_unmatched_text_and_missing_data_stay_in_their_slots(hud):
    view = View(phase="对局中", scan="已匹配 1/3", slots=(
        Slot("不认识的名字"), Slot(), Slot("泰坦的坚决", "泰坦的坚决")))
    assert scan_notice(view) is None
    labels = painted(hud, view)
    assert {"不认识的名字", "未匹配", "泰坦的坚决", "无数据"} <= set(labels)
    assert labels.count("未读到标题") == 1
    assert labels.index("未匹配") < labels.index("未读到标题") < labels.index("无数据")


def test_empty_offline_preview_does_not_recommend_live_capture(hud):
    view = View(phase="本地预览", scan="等待海克斯选择", preview=True)
    notice = scan_notice(view)
    assert "截图" in notice[1] and "F6" not in notice[1]
    assert notice[1] in painted(hud, view)


def test_empty_compact_row_retains_failure_cause(hud):
    hud.action("8")
    view = View(phase="对局中", scan="画面全黑，请使用无边框模式", champion={"name": "亚索"})
    labels = painted(hud, view)
    assert any("画面全黑" in label for label in labels)
