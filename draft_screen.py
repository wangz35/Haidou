"""Local champion-select fallback when LeagueClient supplies no usable lockfile.

Only the foreground League client is eligible. The game and the desktop never
qualify. Frames and OCR labels are local temporaries, not persistent state.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
from pathlib import Path
import sys

import cv2
import numpy as np
import psutil

from draft_analyzer import MAYHEM
from draft_bench import BenchMatcher, bench_bounds
from draft_team import TeamMatcher, team_bounds
from lcu_bridge import GameState
from ocr_engine import OCREngine


@dataclass(frozen=True)
class ClientRect:
    hwnd: int
    left: int
    top: int
    width: int
    height: int


def _foreground_client() -> ClientRect | None:
    if sys.platform != "win32":
        return None
    from ctypes import wintypes as wt

    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetForegroundWindow.restype = wt.HWND
    u.IsIconic.argtypes = [wt.HWND]
    u.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    u.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    u.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
    hwnd = u.GetForegroundWindow()
    if not hwnd or u.IsIconic(hwnd):
        return None
    window_class = ctypes.create_unicode_buffer(96)
    u.GetClassNameW(hwnd, window_class, len(window_class))
    if window_class.value not in {"RCLIENT", "Chrome_WidgetWin_1"}:
        return None
    pid = wt.DWORD()
    if not u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
        return None
    try:
        if psutil.Process(pid.value).name().casefold() not in {"leagueclientux.exe", "leagueclient.exe"}:
            return None
    except psutil.Error:
        return None
    bounds, origin = wt.RECT(), wt.POINT()
    if not u.GetClientRect(hwnd, ctypes.byref(bounds)) or not u.ClientToScreen(hwnd, ctypes.byref(origin)):
        return None
    if bounds.bottom < 360 or not 1.70 <= bounds.right / bounds.bottom <= 1.86:
        return None
    return ClientRect(hwnd, origin.x, origin.y, bounds.right, bounds.bottom)


def _label_boxes(width, height):
    # Mode at the bottom right, selected champion title above the skin carousel.
    def box(x, y, w, h):
        return (round(x * width / 1024), round(y * height / 576),
                round(w * width / 1024), round(h * height / 576))
    return box(796, 545, 115, 29), box(415, 369, 194, 29)


def _crop(frame, box):
    x, y, w, h = box
    return frame[y:y+h, x:x+w]


def _capture(rect: ClientRect) -> np.ndarray | None:
    from mss import MSS

    w, h = rect.width, rect.height
    regions = [team_bounds(w, h), bench_bounds(w, h), *_label_boxes(w, h)]
    image = np.zeros((h, w, 3), dtype=np.uint8)
    with MSS() as screen:
        for box in regions:
            if _foreground_client() != rect:
                return None
            x, y, width, height = box
            x, y = rect.left + x, rect.top + y
            shot = screen.grab((x, y, x + width, y + height))
            _crop(image, box)[:] = cv2.cvtColor(np.asarray(shot), cv2.COLOR_BGRA2BGR)
    return image if _foreground_client() == rect else None


def _mode(label: str) -> int | None:
    text = label.translate(str.maketrans("亂鬥極隨機單", "乱斗极随机单"))
    if "海克斯大乱斗" in text or "arammayhem" in text:
        return MAYHEM
    if text in {"极地大乱斗", "随机单中", "aram"}:
        return 450
    return None


def _title_index(text: str, team, champions) -> int | None:
    if not text:
        return None
    positions = []
    for idx, cid in enumerate(team):
        row = champions.get(cid, {})
        for key in ("title", "title_tw", "name", "name_tw"):
            name = "".join(c for c in (row.get(key) or "").casefold() if c.isalnum())
            if name == text:
                positions.append(idx)
                break
    return positions[0] if len(positions) == 1 else None


class DraftScreen:
    def __init__(self, cache: Path):
        self.cache = Path(cache)
        self._team = self._bench = None
        self._catalog = None
        # A separate reader is lazy and only used by the serialized poll job.
        self._ocr = OCREngine()

    def read(self, frame: np.ndarray, champions: dict) -> GameState | None:
        if (frame is None or frame.ndim != 3 or frame.shape[2] != 3
                or frame.dtype != np.uint8 or not champions):
            return None
        h, w = frame.shape[:2]
        if h < 360 or not 1.70 <= w / h <= 1.86:
            return None
        if self._catalog is not champions:
            self._team = TeamMatcher(self.cache, champions)
            self._bench = BenchMatcher(self.cache)
            self._catalog = champions

        team, local = self._team.read(frame)
        bench, bar = self._bench.read(frame)
        known = {cid for cid in team if cid in champions}
        if not bar and len(known) < 3:
            return None
        mode_box, title_box = _label_boxes(w, h)
        queue = _mode(self._ocr.read_label(_crop(frame, mode_box)))
        # Without a readable mode require both independent visual signals.
        # An unknown queue can show reference stats but never a swap suggestion.
        if queue is None and (not bar or len(known) < 3):
            return None
        if local is None:
            local = _title_index(self._ocr.read_label(_crop(frame, title_box)), team, champions)
        available = tuple(dict.fromkeys(cid for cid in bench if cid in champions and cid not in known))
        return GameState("ChampSelect", team[local] if local is not None else None,
                         "Screen", "选人中 · 屏幕识别", team, local, available, (), queue)

    def read_file(self, path: Path, champions: dict) -> GameState | None:
        frame = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        return self.read(frame, champions)

    def fallback(self, state: GameState, champions: dict) -> GameState:
        """Never override a working LCU or Live Client connection."""
        if state.phase != "Disconnected" or not champions:
            return state
        rect = _foreground_client()
        if not rect:
            return state
        try:
            frame = _capture(rect)
            if frame is None:
                return state
            if not frame.any():
                return GameState("ClientOpen", source="Screen", message="选人画面不可读")
            result = self.read(frame, champions)
        except Exception:
            # mss, OpenCV and ONNX use different exception types. No frame or
            # user information should appear in the message or a traceback.
            return GameState("ClientOpen", source="Screen", message="选人读图失败 · F7 重试")
        if _foreground_client() != rect:
            return state
        return result or GameState("ClientOpen", source="Screen", message="客户端已识别 · 等待选人")
