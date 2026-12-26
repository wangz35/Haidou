"""Recognize the ten-slot ARAM draft bench from the top of a client image."""

from pathlib import Path

import cv2
import numpy as np


# Normalize the upper middle half of a 16:9 client to the scale of a 1024px HUD.
_CENTERS = np.rint(256 + (np.arange(10) - 4.5) * 47.2).astype(int)


def bench_bounds(width: int, height: int) -> tuple[int, int, int, int]:
    """Return x, y, width, height in physical client pixels."""
    left = round(width / 4)
    return left, 0, round(3 * width / 4) - left, round(height / 8)


def _grid(strip: np.ndarray) -> tuple[int, int] | None:
    """Fit one translation to ten square frames, including empty ones."""
    gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY).astype(np.int16)

    def edges(vertical: bool, direction: int) -> np.ndarray:
        # Each border is a thin bright ridge against the dark gutter. Count
        # supporting pixels along each side, tolerating 2px of resampling error.
        outside = np.roll(gray, direction * 2, axis=1 if vertical else 0)
        ridge = ((gray > outside + 13) & (outside < 65)).astype(np.float32)
        coverage = cv2.boxFilter(ridge, -1, (1, 28) if vertical else (28, 1))
        return cv2.dilate(coverage, np.ones((1, 5) if vertical else (5, 1), np.uint8))

    left, right = edges(True, 1), edges(True, -1)
    top, bottom = edges(False, 1), edges(False, -1)
    xs = _CENTERS[:, None, None] + np.arange(-10, 11)
    ys = np.arange(20, 39)[None, :, None]
    support = (left[ys, xs - 20] + right[ys, xs + 20]
               + top[ys - 20, xs] + bottom[ys + 20, xs]) / 4
    consensus = support.mean(axis=0)
    row, col = np.unravel_index(consensus.argmax(), consensus.shape)
    if np.count_nonzero(support[:, row, col] >= .72) < 7:
        return None
    return int(col) - 10, int(row) + 20


class BenchMatcher:
    def __init__(self, cache: Path):
        self._folder = Path(cache) / "icons" / "champion"
        self._patterns: dict[int, np.ndarray] = {}
        self._stamp = None

    def _load(self):
        try:
            stamp = self._folder.stat().st_mtime_ns
            if self._stamp == stamp:
                return
            files = list(self._folder.glob("*.png"))
        except OSError:
            return
        patterns = {}
        for path in files:
            if not path.stem.isdecimal() or len(path.stem) > 10 or int(path.stem) <= 0:
                continue
            try:
                image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
                if image is not None:
                    square = cv2.resize(image, (42, 42), interpolation=cv2.INTER_AREA)
                    # Ignore outer edges, corner overlays and the client frame.
                    patch = square[6:-6, 6:-6]
                    if patch.std(axis=(0, 1)).mean() >= 14:
                        patterns[int(path.stem)] = patch.copy()
            except (cv2.error, OSError, ValueError):
                continue
        self._patterns = patterns
        self._stamp = stamp

    def _match(self, tile: np.ndarray) -> int | None:
        inner = tile[7:-7, 7:-7]
        if np.ptp(inner, axis=2).mean() < 7 or inner.std(axis=(0, 1)).mean() < 14:
            return None
        best = runner_up = 0.0
        winner = None
        for cid, pattern in self._patterns.items():
            result = cv2.matchTemplate(tile, pattern, cv2.TM_CCOEFF_NORMED)
            _, score, _, offset = cv2.minMaxLoc(result)
            if score > best:
                best, runner_up, winner, location = score, best, cid, offset
            else:
                runner_up = max(score, runner_up)
        if winner is None or best < .80 or best - runner_up < .08:
            return None
        # Correlation alone is insensitive to darkened / disabled portraits.
        x, y = location
        icon = self._patterns[winner]
        seen = tile[y:y + icon.shape[0], x:x + icon.shape[1]]
        if (seen.mean() < .65 * icon.mean()
                or np.ptp(seen, axis=2).mean() < .45 * np.ptp(icon, axis=2).mean()):
            return None
        return winner

    def read(self, bgr: np.ndarray) -> tuple[tuple[int, ...], bool]:
        """Return unique, readable candidates in visual order plus independent grid evidence."""
        height, width = bgr.shape[:2]
        x, y, w, h = bench_bounds(width, height)
        if w < 240 or h < 32:
            return (), False
        strip = cv2.resize(bgr[y:y+h, x:x+w], (512, 72), interpolation=cv2.INTER_AREA)
        grid = _grid(strip)
        if grid is None:
            return (), False
        self._load()
        dx, center_y = grid
        ids = []
        for center_x in _CENTERS + dx:
            tile = strip[center_y-20:center_y+20, center_x-20:center_x+20]
            cid = self._match(tile)
            if cid is not None and cid not in ids:
                ids.append(cid)
        return tuple(ids), True
