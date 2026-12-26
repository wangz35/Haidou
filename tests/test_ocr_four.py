"""Offline checks of three/four-slot geometry, recognition and calibration."""

import json
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
import pytest

from ocr_engine import CardRead, OCREngine


THREE = (850, 1280, 1710)
FOUR = (635, 1065, 1495, 1925)
COMPACT = (770, 1110, 1450, 1790)
NAMES = ("泰坦的坚决", "珠光护手", "升级：无尽之刃", "侵蚀装甲")
LEVELS = (175, 195, 215, 235)


def panel(centers, *, missing=None, y=620):
    """Encode the physical slot in the glyphs. Body lines survive a missing title."""
    frame = np.zeros((1440, 2560, 3), np.uint8)
    for slot, x in enumerate(centers):
        if slot != missing:
            for dx in (-44, -12, 20):
                cv2.rectangle(frame, (x + dx, y - 14), (x + dx + 24, y + 14),
                              (LEVELS[slot],) * 3, 3)
        for dx in (-49, -28, -7, 14, 35):
            cv2.rectangle(frame, (x + dx, y + 66), (x + dx + 14, y + 82), (255,) * 3, 2)
    return frame


def glyph_reader(crop):
    # Reading a description, an adjacent slot or a frame in the wrong order
    # must give a different result even if the number of OCR calls is correct.
    level = int(crop.max())
    text = NAMES[LEVELS.index(level)] if level in LEVELS else "说明文字"
    return [[text, .99]], []


def test_auto_layout_switches_without_extra_ocr_or_trailing_slots():
    engine = OCREngine()
    engine._reader = Mock(side_effect=glyph_reader)
    for centers in (THREE, FOUR, THREE, COMPACT, THREE):
        engine._reader.reset_mock()
        result = engine.scan_frame(panel(centers), iter(NAMES))
        size = len(centers)
        assert result.visible and f"{size}/{size}" in result.status
        assert tuple(slot.name for slot in result.slots) == NAMES[:size]
        assert engine._reader.call_count == size


@pytest.mark.parametrize("pitch", (430, 450, 460, 470))
def test_middle_description_distinguishes_three_slots_from_narrow_four(pitch):
    engine = OCREngine()
    engine._reader = Mock(side_effect=glyph_reader)
    frame = panel((1280-pitch, 1280, 1280+pitch), missing=1)
    result = engine.scan_frame(frame, NAMES)
    assert tuple(slot.name for slot in result.slots) == (NAMES[0], "", NAMES[2])
    assert engine._reader.call_count == 2


@pytest.mark.parametrize("centers", [FOUR, COMPACT])
@pytest.mark.parametrize("missing", range(4))
@pytest.mark.parametrize("force", [False, True])
def test_one_blank_keeps_its_position_even_with_four_aligned_descriptions(centers, missing, force):
    engine = OCREngine()
    engine._reader = Mock(side_effect=glyph_reader)
    result = engine.scan_frame(panel(centers, missing=missing), NAMES, force=force)
    assert result.visible and "3/4" in result.status
    assert result.slots == tuple(CardRead() if i == missing else CardRead(name, name)
                                 for i, name in enumerate(NAMES))
    assert engine._reader.call_count == 3


@pytest.mark.parametrize("centers,missing", [(FOUR, 0), (COMPACT, 1), (FOUR, 2), (COMPACT, 3)])
def test_a_fully_hidden_card_does_not_recenter_the_remaining_three(centers, missing):
    frame = panel(centers)
    x = centers[missing]
    frame[:, x - 60:x + 60] = 0
    engine = OCREngine()
    engine._reader = Mock(side_effect=glyph_reader)
    result = engine.scan_frame(frame, NAMES)
    assert tuple(slot.name for slot in result.slots) == tuple(
        "" if i == missing else name for i, name in enumerate(NAMES)
    )


def test_unmatched_failed_and_low_confidence_reads_do_not_erase_the_fourth():
    engine = OCREngine()
    engine._reader = Mock(side_effect=[
        ([["未收录文字", .99]], []), RuntimeError("bad crop"),
        ([[NAMES[2], .2]], []), ([[NAMES[3], .99]], []),
    ])
    result = engine.scan_frame(panel(FOUR), NAMES)
    assert result.slots == (CardRead("未收录文字"), CardRead(), CardRead(NAMES[2]),
                            CardRead(NAMES[3], NAMES[3]))
    assert "1/4" in result.status and "失败" in result.status


def test_foreground_capture_reads_outer_slots_on_negative_offset_display():
    frame = panel(FOUR)
    left, top = -2560, 38

    def capture(bounds):
        x0, y0, x1, y1 = bounds
        assert left <= x0 < x1 <= left + 2560 and top <= y0 < y1 <= top + 1440
        return cv2.cvtColor(frame[y0-top:y1-top, x0-left:x1-left], cv2.COLOR_BGR2BGRA)

    engine = OCREngine()
    engine._reader = Mock(side_effect=glyph_reader)
    with patch("ocr_engine._game_rect", return_value=(left, top, 2560, 1440)), patch("mss.MSS") as mss:
        grab = mss.return_value.__enter__.return_value.grab
        grab.side_effect = capture
        result = engine.scan(NAMES)
        grab.assert_called_once()
    assert tuple(slot.name for slot in result.slots) == NAMES


def test_four_slot_override_keeps_four_independent_crops_on_forced_scan():
    frame = np.zeros((1440, 2560, 3), np.uint8)
    engine = OCREngine(card_count=4)
    engine._reader = Mock(return_value=(None, []))
    assert not engine.scan_frame(frame, NAMES).visible
    engine._reader.assert_not_called()
    result = engine.scan_frame(frame, NAMES, force=True)
    assert result.visible and result.slots == (CardRead(),) * 4
    assert engine._reader.call_count == 4


def boxes(xs):
    return [[x / 2560 - .06, .61, .12, .08] for x in xs]


def test_four_custom_boxes_and_dual_layout_calibration(tmp_path):
    three, four = (384, 1280, 2176), (256, 922, 1536, 2304)
    path = tmp_path / "roi.json"
    for config, layouts in [(boxes(four), [four]),
                            ({"3": boxes(three), "4": boxes(four)}, [three, four, three])]:
        path.write_text(json.dumps(config), encoding="utf8")
        engine = OCREngine(path)
        engine._reader = Mock(side_effect=glyph_reader)
        for centers in layouts:
            result = engine.scan_frame(panel(centers, y=936), NAMES)
            assert tuple(slot.name for slot in result.slots) == NAMES[:len(centers)]


@pytest.mark.parametrize("bad", [
    boxes((635, 1065, 1495, 1570)),  # overlap
    boxes((635, 1065, 1495, 2500)),  # outside the frame
    {"3": boxes(THREE), "4": boxes(THREE)},
])
def test_bad_calibration_cannot_shift_the_fourth_slot(tmp_path, bad):
    path = tmp_path / "roi.json"
    path.write_text(json.dumps(bad), encoding="utf8")
    with pytest.raises(ValueError):
        OCREngine(path)


def test_rapidocr_four_titles_at_multiple_resolutions_with_body_text():
    from PIL import Image, ImageDraw, ImageFont

    font = Path("C:/Windows/Fonts/msyhbd.ttc")
    if not font.is_file():
        pytest.skip("需要微软雅黑字体生成中文 OCR 测试图")
    engine = OCREngine()
    for width, height, centers in [(2560, 1440, FOUR), (1920, 1080, COMPACT), (3440, 1440, FOUR)]:
        scale = height / 1440
        image = Image.new("RGB", (width, height), (10, 20, 26))
        draw = ImageDraw.Draw(image)
        title = ImageFont.truetype(font, round(31 * scale))
        body = ImageFont.truetype(font, round(19 * scale))
        for center, name in zip(centers, NAMES):
            x = width / 2 + (center - 1280) * scale
            draw.text((x, 620 * scale), name, font=title, fill=(250, 227, 185), anchor="mm")
            draw.text((x, 695 * scale), "测试描述", font=body, fill=(215, 223, 232), anchor="mm")
        result = engine.scan_frame(cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR), NAMES)
        assert tuple(slot.name for slot in result.slots) == NAMES, (width, height, result)
