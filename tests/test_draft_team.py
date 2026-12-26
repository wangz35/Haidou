"""Synthetic client portraits. No player information, real screenshots or client required."""

import cv2
import numpy as np
import pytest

from draft_team import TeamMatcher, team_bounds


def _write(root, cid, icon):
    path = root / "icons" / "champion" / f"{cid}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(cv2.imencode(".png", icon)[1].tobytes())


@pytest.fixture
def gallery(tmp_path):
    root = tmp_path / "头像"
    rng = np.random.default_rng(207)
    icons = {}
    for cid in range(1, 9):
        small = rng.integers(5, 231, size=(15, 15, 3), dtype=np.uint8)
        icons[cid] = cv2.resize(small, (128, 128), interpolation=cv2.INTER_CUBIC)
        _write(root, cid, icons[cid])
    return root, icons


def _frame(icons, ids, *, gold=(3,), size=(1024, 576), delta=(0, 0), diameter=56):
    canvas = np.zeros((576, 1024, 3), np.uint8)
    for row, cid in enumerate(ids):
        if not cid:
            continue
        x, y = 64 + delta[0], 110 + 64 * row + delta[1]
        tile = cv2.resize(icons[cid], (diameter, diameter), interpolation=cv2.INTER_AREA)
        r = diameter // 2
        target = canvas[y-r:y+r, x-r:x+r]
        yy, xx = np.ogrid[-r:r, -r:r]
        circle = yy*yy + xx*xx < 23*23
        target[circle] = tile[circle]
        cv2.circle(canvas, (x, y), 23, (32, 117, 197), 1)
        cv2.circle(canvas, (x+17, y+17), 9, (14, 22, 22), -1)
        tint = (13, 192, 255) if row in gold else (224, 230, 232)
        for dx in range(32, 80, 12):
            cv2.rectangle(canvas, (x+dx, y-12), (x+dx+8, y-4), tint, 2)
        # Gold in the second line does not identify the local champion.
        cv2.rectangle(canvas, (x+32, y+3), (x+64, y+12), (0, 194, 255), 2)
    scaled = cv2.resize(canvas, size)
    x, y, width, height = team_bounds(*size)
    cropped = np.zeros_like(scaled)
    cropped[y:y+height, x:x+width] = scaled[y:y+height, x:x+width]
    return cropped


@pytest.mark.parametrize(("size", "delta", "diameter"), [
    ((800, 450), (0, 0), 56),
    ((1024, 576), (7, -8), 52),
    ((1280, 720), (-8, 5), 56),
    ((1600, 900), (5, -7), 58),
    ((1920, 1080), (0, 0), 60),
    ((2560, 1440), (0, 8), 56),
])
def test_portraits_keep_order_across_scales(gallery, size, delta, diameter):
    root, icons = gallery
    ids = (3, 8, 5, 1, 4)
    frame = _frame(icons, ids, size=size, delta=delta, diameter=diameter)
    matcher = TeamMatcher(root, icons)
    assert matcher.read(frame) == (ids, 3)
    assert matcher.read(cv2.convertScaleAbs(frame, alpha=.87, beta=6)) == (ids, 3)


def test_unknown_missing_and_ambiguous_slots_stay_empty(gallery):
    root, icons = gallery
    # 3 and 9 have identical portraits, 6 is absent from the catalog, 8 corrupt.
    _write(root, 9, icons[3])
    (root / "icons" / "champion" / "8.png").write_bytes(b"invalid")
    matcher = TeamMatcher(root, {i: {} for i in (3, 9, 5, 8, 10)})
    frame = _frame(icons, (3, 6, None, 8, 5))
    assert matcher.read(frame) == ((None, None, None, None, 5), None)


@pytest.mark.parametrize("selected", ((), (1, 2), (0,), (4,)))
def test_only_a_unique_gold_title_marks_the_player(gallery, selected):
    root, icons = gallery
    ids = (7, 3, 5, 2, 4)
    frame = _frame(icons, ids, gold=selected)
    if not selected:
        # A bright flat decoration is not a title.
        frame[95:108, 96:158] = (0, 189, 245)
    local = selected[0] if len(selected) == 1 else None
    assert TeamMatcher(root, icons).read(frame) == (ids, local)


def test_empty_gallery_and_obscured_frame_have_no_player(gallery):
    root, icons = gallery
    unknown = ((None,) * 5, None)
    frame = _frame(icons, (1, 2, 3, 4, 5))
    assert TeamMatcher(root, {}).read(frame) == unknown
    matcher = TeamMatcher(root, icons)
    assert matcher.read(np.zeros_like(frame)) == unknown
    assert matcher.read(frame[:100]) == unknown
