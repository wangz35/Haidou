"""Offline recognition of the five portrait slots in the client lobby.

Only the portrait centres and the colour of the champion title are inspected.
The large skin artwork, player names and chat are never used for matching.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np


# Reference coordinates for a 1024 x 576 League client. Keep a little space
# around each portrait to tolerate borders, animation and client scaling.
_LEFT, _TOP, _WIDTH, _HEIGHT = 32, 72, 128, 336
_CENTRES = tuple(38 + 64 * i for i in range(5))
_RADIUS = 14
_EMPTY = (None,) * 5


def team_bounds(width: int, height: int) -> tuple[int, int, int, int]:
    """Return x, y, width, height in client pixels for the left team strip."""
    return (round(_LEFT * width / 1024), round(_TOP * height / 576),
            round(_WIDTH * width / 1024), round(_HEIGHT * height / 576))


def _icon(path: Path) -> np.ndarray | None:
    try:
        icon = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    except (OSError, cv2.error):
        return None
    if icon is None or icon.shape[0] != icon.shape[1] or len(icon) < 32:
        return None
    # Only the middle half of the square icon fits inside the round portrait
    # without gold borders, summoner spells, or the reroll badge.
    edge = len(icon) // 4
    tile = cv2.resize(icon[edge:-edge, edge:-edge], (28, 28), interpolation=cv2.INTER_AREA)
    if cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY).std() < 6:
        return None
    return tile


def _gold_title(strip: np.ndarray, x: int, y: int) -> bool:
    # The local player's champion title is gold. Inspect the upper line only.
    region = strip[y-15:y-2, x+32:x+94]
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, (13, 115, 165), (36, 255, 255))
    # Solid gold backgrounds and a few isolated highlights are not text.
    edges = np.count_nonzero(gold[:, 1:] != gold[:, :-1])
    return 35 <= cv2.countNonZero(gold) <= gold.size * .68 and edges >= 36


def _verify(region: np.ndarray, templates: tuple[np.ndarray, ...]) -> tuple[float, int, int]:
    region = cv2.GaussianBlur(region, (3, 3), .6)
    best = (-1., 0, 0)
    for template in templates:
        scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
        # Templates omit the bottom/right four pixels next to the reroll
        # badge. Recover the true centre relative to the search window.
        centre = (len(template) + 4) // 2
        best = max(best, (score, dx + centre, dy + centre))
    return best


class TeamMatcher:
    def __init__(self, cache: Path, champions: dict):
        self._icons = {}
        for cid in champions:
            if type(cid) is not int or cid <= 0:
                continue
            tile = _icon(Path(cache) / "icons" / "champion" / f"{cid}.png")
            if tile is not None:
                small = cv2.resize(tile, (14, 14), interpolation=cv2.INTER_AREA)
                # Accommodate small variations in the portrait crop. A soft
                # filter tolerates fractional shifts at non-integral DPI.
                templates = tuple(cv2.GaussianBlur(cv2.resize(tile, (s, s)), (3, 3), .6)[:-4, :-4]
                                  for s in (24, 26, 28, 30))
                self._icons[cid] = (templates, cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))

    def read(self, bgr: np.ndarray) -> tuple[tuple[int | None, ...], int | None]:
        if not self._icons or bgr is None or bgr.ndim != 3 or bgr.shape[2] != 3:
            return _EMPTY, None
        x, y, w, h = team_bounds(bgr.shape[1], bgr.shape[0])
        if w < 64 or h < 168 or bgr.dtype != np.uint8:
            return _EMPTY, None
        strip = cv2.resize(bgr[y:y+h, x:x+w], (_WIDTH, _HEIGHT), interpolation=cv2.INTER_AREA)
        portraits = strip[:, :64]
        gray = cv2.cvtColor(cv2.resize(portraits, (32, 168), interpolation=cv2.INTER_AREA),
                            cv2.COLOR_BGR2GRAY)

        # Locate each icon once on a half-size strip. All five search windows
        # have a fixed row index, including when neighbours are obscured.
        rows = [[] for _ in _CENTRES]
        for cid, (_, small) in self._icons.items():
            matches = cv2.matchTemplate(gray, small, cv2.TM_CCOEFF_NORMED)
            for i, centre in enumerate(_CENTRES):
                top = centre // 2 - _RADIUS
                _, score, _, (u, v) = cv2.minMaxLoc(matches[top:top+15, 2:17])
                if score >= .60:
                    rows[i].append((score, cid, 2 * (u+2), 2 * (v+top)))

        ids = list(_EMPTY)
        local = []
        for i, candidates in enumerate(rows):
            # Recheck at native reference size in colour, including sub-grid
            # shifts. Reject weak matches and closely competing portraits.
            fine = []
            for _, cid, u, v in sorted(candidates, reverse=True)[:6]:
                region = portraits[v-4:v+32, u-4:u+32]
                score, dx, dy = _verify(region, self._icons[cid][0])
                fine.append((score, cid, u+dx-4, v+dy-4))
            if not fine:
                continue
            fine.sort(reverse=True)
            score, cid, cx, cy = fine[0]
            if score < .81 or (len(fine) > 1 and score - fine[1][0] < .07):
                continue
            ids[i] = cid
            if _gold_title(strip, cx, cy):
                local.append(i)
        return tuple(ids), local[0] if len(local) == 1 else None
