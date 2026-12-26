"""Reproduce whole rows lost to aligned ornamentation. No screen capture or networking."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from ocr_engine import OCREngine


NAMES = ("吸元秘术", "王冠之重", "升级：耀光", "命运之武器")
FONT = Path("C:/Windows/Fonts/msyhbd.ttc")


@pytest.fixture(scope="module")
def engine():
    if not FONT.is_file():
        pytest.skip("需要微软雅黑字体生成离线中文测试画面")
    return OCREngine()


def panel(count, height, y, *, dim=False, icon=True, missing=None, names=NAMES):
    """Paint in 1440p coordinates, then rasterize text at the target resolution."""
    scale = height / 1440
    width = round(height * 16 / 9)
    image = Image.new("RGB", (width, height), (39, 58, 67))
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype(FONT, round(31 * scale))
    small_font = ImageFont.truetype(FONT, round(21 * scale))
    title_color = (151, 128, 87) if dim else (248, 225, 185)
    spacing = 430 if count == 3 else 340
    half_width = (spacing - 15) / 2
    for i in range(count):
        x = width / 2 + (i - (count - 1) / 2) * spacing * scale

        def point(dx, dy):
            return round(x + dx * scale), round((y + dy) * scale)

        draw.rounded_rectangle((point(-half_width, -300), point(half_width, 260)), radius=18,
                               fill=(14, 28, 38), outline=(174, 156, 114), width=2)
        draw.line([point(-125, -35), point(125, -35)], fill=(181, 166, 104), width=2)
        if icon:
            # These bright interior edges meet the old line detector's size,
            # alignment, brightness and centring criteria on every card.
            draw.ellipse((point(-68, -213), point(68, -77)), fill=(53, 55, 77),
                         outline=(144, 112, 86), width=4)
            draw.line([point(0, -169), point(24, -145), point(0, -121),
                       point(-24, -145), point(0, -169)],
                      fill=(250, 232, 167), width=round(5 * scale), joint="curve")
        if i != missing:
            draw.text(point(0, 0), names[i], font=title_font, fill=title_color, anchor="mm")
        for j, line in enumerate(("使用技能命中英雄时", "获得一层额外效果")):
            draw.text(point(0, 42 + j * 28), line, font=small_font, fill=(187, 198, 209), anchor="mm")
    return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)


@pytest.mark.parametrize("count,height,y", [
    (3, 1440, 700), (4, 1080, 770), (3, 1080, 770), (4, 1440, 700),
])
def test_titles_below_bright_aligned_icons(engine, count, height, y):
    result = engine.scan_frame(panel(count, height, y), NAMES)
    assert result.visible
    assert tuple(slot.name for slot in result.slots) == NAMES[:count], result


@pytest.mark.parametrize("count,height", [(3, 1440), (4, 1080)])
def test_dim_gold_title_above_brighter_body(engine, count, height):
    result = engine.scan_frame(panel(count, height, 710, dim=True, icon=False), NAMES)
    assert tuple(slot.name for slot in result.slots) == NAMES[:count], result


@pytest.mark.parametrize("height", [1080, 1440])
def test_long_titles_next_to_card_borders_stay_in_their_slot(engine, height, monkeypatch):
    monkeypatch.setattr(engine, "card_count", 4)
    names = ("鼓声暴起 低音轰鸣", "属性叠属性叠属性！", "属性叠属性！", "属性！")
    frame = panel(4, height, 620, dim=True, names=names)
    result = engine.scan_frame(frame, names)
    assert tuple(s.name for s in result.slots) == names, result


@pytest.mark.parametrize("count,height,missing", [(3, 1080, 1), (4, 1440, 2)])
def test_icon_and_description_do_not_fill_an_obscured_title(engine, count, height, missing):
    result = engine.scan_frame(panel(count, height, 700, missing=missing), NAMES)
    assert tuple(slot.name for slot in result.slots) == tuple(
        "" if i == missing else name for i, name in enumerate(NAMES[:count])
    ), result
    assert not result.slots[missing].raw


@pytest.mark.parametrize("count", [3, 4])
def test_manual_rescue_finds_dim_titles_without_detectable_contours(count):
    if not FONT.is_file():
        pytest.skip("需要微软雅黑字体")
    engine = OCREngine(card_count=count)
    im = Image.new("RGB", (2560, 1440), (13, 20, 30))
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype(FONT, 30)
    for i, name in enumerate(NAMES[:count]):
        x = 1280 + (475 if count == 3 else 480) * (i - (count - 1)/2)
        draw.text((x, 570), name, font=font, fill=(100, 101, 99), anchor="mm")
    frame = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    assert not engine.scan_frame(frame, NAMES).visible
    result = engine.scan_frame(frame, NAMES, force=True)
    assert tuple(s.name for s in result.slots) == NAMES[:count]


def test_other_card_geometry_never_changes_fixed_count():
    from unittest.mock import Mock
    for count in (3, 4):
        ocr = OCREngine(card_count=count)
        ocr._reader = Mock(return_value=(None, []))
        for n in (4, 3, 4, 3):
            r = ocr.scan_frame(panel(n, 1080, 700), NAMES)
            assert len(r.slots) == count


def test_retry_another_aligned_row_only_when_whole_first_row_failed():
    from unittest.mock import Mock
    ocr = OCREngine(card_count=3)
    ocr._reader = Mock(side_effect=[(None, [])] * 3 + [([[n, .99]], []) for n in NAMES[:3]])
    result = ocr.scan_frame(panel(3, 1440, 700), NAMES)
    assert tuple(s.name for s in result.slots) == NAMES[:3]
    assert ocr._reader.call_count == 6
