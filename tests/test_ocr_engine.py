"""Synthetic, in-memory OCR fixtures. No game, recording or network needed."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

import cv2
import numpy as np
import pytest

from ocr_engine import CardRead, OCREngine, match_name


@pytest.mark.parametrize(("raw", "expected"), [
    (" 泰 坦 的 坚 诀 ", "泰坦的坚决"),
    ("罪恶快感", "罪恶快感"),
    ("罪恶快感!", "罪恶快感！"),
    ("升级无尽之刃", "升级：无尽之刃"),
    ("回力ok镖", "回力OK镖"),
    ("邦", "邦！"),
    ("万用的瞄准镜", ""),  # 两个近似分数相同时绝不猜测
    ("巨力", ""),
    ("", ""),
    ("无匹配文本", ""),
])
def test_match(raw, expected):
    names = ["泰坦的坚决", "罪恶快感", "罪恶快感！", "升级：无尽之刃", "回力OK镖",
             "邦！", "大力", "最万用的瞄准镜", "更万用的瞄准镜"]
    assert match_name(raw, names) == expected


@pytest.mark.parametrize("raw", ["寶石手套", "宝石手套", "保石手套"])
def test_multiple_spellings_compete_as_one_official_title(raw):
    aliases = dict.fromkeys(["寶石手套", "宝石手套"], "珠光护手")
    # 两种字体的“宝”同时误识为“保”时，两条近似候选指向同一个目标。
    assert match_name(raw, ["珠光护手"], aliases) == "珠光护手"


def test_reject_alias_conflicts_and_targets_outside_current_catalog():
    aliases = {"罪恶快感!": "大鬧一場", "罪恶快感！": "狂躁！"}
    assert not match_name("罪恶快感！", ["大鬧一場", "狂躁！"], aliases)
    assert not match_name("宝石手套", ["珠光护手", "宝石手套"], {"宝石手套": "珠光护手"})
    assert not match_name("宝石手套", ["閃光彈"], {"宝石手套": "珠光护手"})
    assert not match_name("風", ["颱風"], {"台风": "颱風"})


def _frame(xs, y=620, size=(2560, 1440)):
    """Use outlines for the light-on-dark detector. The reader is mocked separately."""
    frame = np.zeros((size[1], size[0], 3), np.uint8)
    for x in xs:
        for dx in (-44, -12, 20):
            cv2.rectangle(frame, (x + dx, y - 14), (x + dx + 24, y + 14), (190, 222, 232), 3)
    return frame


def test_aliases_keep_empty_slots_and_raw_text_for_low_confidence_or_unknown():
    engine = OCREngine()
    engine.set_aliases({"侵蚀装甲": "侵蝕裝甲"})
    engine._reader = Mock(side_effect=[
        ([["侵蚀装甲", 0.96]], []), ([["未登錄的名稱", 0.99]], []),
        ([["侵蚀装甲", 0.35]], []), ([["侵蝕裝甲", 0.96]], []),
    ])
    frame = _frame([850, 1710])
    assert engine.scan_frame(frame, ["侵蝕裝甲"]).slots == (
        CardRead("侵蚀装甲", "侵蝕裝甲"), CardRead(), CardRead("未登錄的名稱")
    )
    assert engine.scan_frame(frame, ["侵蝕裝甲"], force=True).slots == (
        CardRead("侵蚀装甲"), CardRead(), CardRead("侵蝕裝甲", "侵蝕裝甲")
    )


def test_aliases_copied_and_switched_only_between_frames():
    engine = OCREngine()
    aliases = {"宝石手套": "珠光护手"}
    engine.set_aliases(aliases)
    aliases.clear()
    started, resume = Event(), Event()

    def read(_):
        started.set()
        assert resume.wait(5)
        return [["宝石手套", 0.98]], []

    engine._reader = read
    frame = _frame([850, 1280, 1710])
    with ThreadPoolExecutor(max_workers=1) as worker:
        result = worker.submit(engine.scan_frame, frame, ["珠光护手"])
        assert started.wait(5)
        engine.set_aliases({})
        resume.set()
        assert result.result(timeout=5).slots == (CardRead("宝石手套", "珠光护手"),) * 3
    assert engine.scan_frame(frame, ["珠光护手"]).slots == (CardRead("宝石手套"),) * 3


def test_no_selection_avoids_onnx_and_f6_bypasses_detection():
    engine = OCREngine()
    frame = _frame([1280])
    assert not engine.scan_frame(frame, []).visible
    assert engine._reader is None
    engine._reader = Mock(side_effect=[(None, []), ([["灵巧", 0.98]], []), (None, [])])
    result = engine.scan_frame(frame, ["灵巧"], force=True)
    assert result.visible
    assert result.slots == (CardRead(), CardRead("灵巧", "灵巧"), CardRead())


@pytest.mark.parametrize("force", [False, True])
def test_missing_middle_is_never_filled_from_other_slots_or_other_rows(force):
    frame = _frame([850, 1710]) | _frame([1280], y=735)
    engine = OCREngine()
    engine._reader = Mock(side_effect=[([["泰坦的坚诀", 0.91]], []), ([["未知文字", 0.93]], [])])
    result = engine.scan_frame(frame, iter(["泰坦的坚决"]), force=force)
    assert result.visible
    assert result.slots == (CardRead("泰坦的坚诀", "泰坦的坚决"), CardRead(), CardRead("未知文字"))
    assert engine._reader.call_count == 2


def test_reader_failure_only_clears_its_slot():
    engine = OCREngine()
    engine._reader = Mock(side_effect=[
        ([["灵巧", 0.91]], []), RuntimeError("bad frame"), ([["侵蚀", 0.93]], []),
    ])
    result = engine.scan_frame(_frame([850, 1280, 1710]), ["灵巧", "侵蚀"])
    assert result.slots == (CardRead("灵巧", "灵巧"), CardRead(), CardRead("侵蚀", "侵蚀"))
    assert "1 张识别失败" in result.status


def test_custom_rois(tmp_path):
    path = tmp_path / "roi.json"
    frame = _frame([256, 1280, 2304], y=900)
    assert not OCREngine(path).scan_frame(frame, []).visible
    path.write_text(json.dumps([[x, 0.58, 0.1, 0.1] for x in (0.05, 0.45, 0.85)]))
    engine = OCREngine(path)
    engine._reader = Mock(side_effect=[
        ([["test", 0.98]], []), ([["侵蚀", 0.22]], []), ([["灵巧", 0.97]], []),
    ])
    assert engine.scan_frame(frame, ["侵蚀", "灵巧"]).slots == (
        CardRead(), CardRead("侵蚀"), CardRead("灵巧", "灵巧")
    )
    path.write_text(json.dumps([[0, 0, 1, 1]] * 3))
    with pytest.raises(ValueError, match="OCR"):
        OCREngine(path)


def test_capture_only_foreground_game_and_keep_negative_monitor_offset():
    engine = OCREngine(card_count=3)
    engine._reader = Mock(return_value=([["灵巧", 0.93]], []))
    with patch("ocr_engine._game_rect", return_value=None), patch("mss.MSS") as mss:
        assert not engine.scan([], force=True).visible
        mss.assert_not_called()
    with patch("ocr_engine._game_rect", return_value=(-2560, 30, 2560, 1440)), patch("mss.MSS") as mss:
        grab = mss.return_value.__enter__.return_value.grab
        frame = _frame([850, 1710])
        grab.return_value = cv2.cvtColor(frame[410:830, 640:1920], cv2.COLOR_BGR2BGRA)
        assert engine.scan(["灵巧"]).slots == (CardRead("灵巧", "灵巧"), CardRead(), CardRead("灵巧", "灵巧"))
        grab.assert_called_once_with((-1920, 440, -640, 860))


def test_local_rapidocr_on_synthetic_chinese_titles():
    from PIL import Image, ImageDraw, ImageFont

    font = Path("C:/Windows/Fonts/msyhbd.ttc")
    if not font.is_file():
        pytest.skip("需要微软雅黑字体生成中文 OCR 测试图")
    engine = OCREngine()
    names = ["泰坦的坚决", "珠光护手", "升级：无尽之刃"]
    for width, height, shown in [(2560, 1440, names), (1920, 1080, names), (3440, 1440, names),
                                 (2560, 1440, [names[0], "", ""])]:
        scale = height / 1440
        image = Image.new("RGB", (width, height), (10, 20, 26))
        draw = ImageDraw.Draw(image)
        title = ImageFont.truetype(font, round(31 * scale))
        body = ImageFont.truetype(font, round(19 * scale))
        for offset, text in zip((-425, 0, 425), shown):
            x = width / 2 + offset * scale
            draw.text((x, 620 * scale), text, font=title, fill=(250, 227, 185), anchor="mm")
            draw.text((x, 695 * scale), "测试描述", font=body, fill=(215, 223, 232), anchor="mm")
        result = engine.scan_frame(cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR), names)
        assert [slot.name for slot in result.slots] == shown


def test_rapidocr_on_traditional_chinese_can_return_simplified_text():
    from PIL import Image, ImageDraw, ImageFont

    font = Path("C:/Windows/Fonts/msjhbd.ttc")
    if not font.is_file():
        pytest.skip("需要微软正黑体生成繁体中文 OCR 测试图")
    engine = OCREngine()
    names = ["泰坦的決意", "侵蝕裝甲", "寶石手套"]
    engine.set_aliases(dict(zip(["泰坦的决意", "侵蚀装甲", "宝石手套"], names)))
    image = Image.new("RGB", (2560, 1440), (10, 20, 26))
    draw = ImageDraw.Draw(image)
    title = ImageFont.truetype(font, 31)
    for x, text in zip((850, 1280, 1710), names):
        draw.text((x, 620), text, font=title, fill=(250, 227, 185), anchor="mm")
    result = engine.scan_frame(cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR), names)
    assert [slot.name for slot in result.slots] == names


def test_secondary_reader_only_accepts_confident_exact_title_from_same_crop():
    engine = OCREngine()
    engine._reader = Mock(return_value=([["喂鸣喂鸣", 0.98]], []))
    engine._using_v5 = True
    engine._fallback = Mock(side_effect=[
        ([["喂呜喂呜", 0.99]], []), ([["喂鸣喂呜", 0.99]], []),
        ([["喂呜喂呜", 0.81]], []), RuntimeError("optional retry failed"),
    ])
    result = engine.scan_frame(_frame([850, 1280, 1710]), ["喂呜喂呜"])
    assert result.slots == (CardRead("喂呜喂呜", "喂呜喂呜"), CardRead("喂鸣喂鸣"), CardRead("喂鸣喂鸣"))
    for original, retry in zip(engine._reader.call_args_list, engine._fallback.call_args_list):
        assert original.args[0] is retry.args[0]
    assert engine.scan_frame(_frame([850, 1710]), ["喂呜喂呜"]).slots[0] == CardRead("喂鸣喂鸣")


def test_offline_bilingual_model_on_short_traditional_titles():
    from PIL import Image, ImageDraw, ImageFont
    from ocr_engine import _RECOGNIZER
    font = Path("C:/Windows/Fonts/msjhbd.ttc")
    if not (_RECOGNIZER.is_file() and font.is_file()):
        pytest.skip("需要本地中繁模型与微软正黑体")
    titles = ["颱風", "衝鋒", "鯊魚誘餌"]
    engine = OCREngine()
    image = Image.new("RGB", (2560, 1440), (10, 20, 26))
    draw = ImageDraw.Draw(image)
    for x, label in zip((850, 1280, 1710), titles):
        draw.text((x, 620), label, font=ImageFont.truetype(font, 31), fill=(250, 227, 185), anchor="mm")
    result = engine.scan_frame(cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR), titles)
    assert [slot.name for slot in result.slots] == titles
