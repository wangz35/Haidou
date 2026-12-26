"""Synthetic client bench tests. No actual client screenshots or player information."""

from pathlib import Path

import cv2
import numpy as np
import pytest

from draft_bench import BenchMatcher, bench_bounds


def portrait(seed):
    rng = np.random.default_rng(seed)
    img = rng.integers(0, 255, (11, 11, 3), dtype=np.uint8)
    return cv2.resize(img, (128, 128), interpolation=cv2.INTER_CUBIC)


def save_icon(cache: Path, cid: int, image: np.ndarray):
    folder = cache / "icons" / "champion"
    folder.mkdir(parents=True, exist_ok=True)
    cv2.imencode(".png", image)[1].tofile(folder / f"{cid}.png")


def panel(images=(), boxes=10):
    frame = np.full((576, 1024, 3), 9, dtype=np.uint8)
    for j in range(boxes):
        x = round(512 + (j - 4.5) * 47.2)
        cv2.rectangle(frame, (x-20, 6), (x+19, 45), (65, 60, 60), 1)
        if j < len(images) and images[j] is not None:
            icon = cv2.resize(images[j], (42, 42), interpolation=cv2.INTER_AREA)
            frame[8:44, x-18:x+18] = icon[3:-3, 3:-3]
    return frame


@pytest.mark.parametrize("width,dx,dy", [(1024, 0, 0), (1280, 6, 3), (1920, -5, -3), (2560, 5, -1)])
def test_order_gaps_duplicate_unknown_and_disabled(tmp_path, width, dx, dy):
    cache = tmp_path / "缓存"
    icons = [portrait(cid) for cid in (5, 8, 3, 6, 9)]
    for cid, img in zip((5, 8, 3, 6, 9), icons):
        save_icon(cache, cid, img)
    grey = cv2.cvtColor(cv2.cvtColor(icons[1], cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    frame = panel([icons[0], grey, None, icons[2], icons[2], portrait(37), icons[3] // 3,
                   None, None, icons[4]])
    height = width * 9 // 16
    frame = cv2.resize(frame, (width, height))
    frame = np.roll(frame, (dy, dx), axis=(0, 1))
    x, y, w, h = bench_bounds(width, height)
    crop_only = np.zeros_like(frame)
    crop_only[y:y+h, x:x+w] = frame[y:y+h, x:x+w]
    assert BenchMatcher(cache).read(crop_only) == ((5, 3, 9), True)


def test_empty_grid_not_dependent_on_cache_or_icon_recognition(tmp_path):
    matcher = BenchMatcher(tmp_path)
    assert matcher.read(panel()) == ((), True)
    data = panel([portrait(5)])
    assert matcher.read(data) == ((), True)
    save_icon(tmp_path, 5, portrait(5))
    assert matcher.read(data) == ((5,), True)


def test_corrupt_and_ambiguous_assets_do_not_guess(tmp_path):
    icon = portrait(44)
    save_icon(tmp_path, 1, icon)
    save_icon(tmp_path, 2, icon)
    (tmp_path / "icons" / "champion" / "3.png").write_bytes(b"")
    assert BenchMatcher(tmp_path).read(panel([icon])) == ((), True)


def test_shape_required_even_when_icons_exist(tmp_path):
    save_icon(tmp_path, 1, portrait(1))
    matcher = BenchMatcher(tmp_path)
    for other in (panel(boxes=0), panel([portrait(1)], boxes=4),
                  np.random.default_rng(9).integers(0, 255, (576, 1024, 3), dtype=np.uint8)):
        assert matcher.read(other) == ((), False)
