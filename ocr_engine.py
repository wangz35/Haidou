"""前台游戏客户区的三卡和四卡识别。每个卡位分别找标题、识别、匹配。"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
import sys
from threading import Lock
from typing import Iterable, Mapping
import unicodedata

import cv2
import numpy as np


_APP = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
_RECOGNIZER = _APP / "models" / "ch_PP-OCRv5_rec_mobile.onnx"
_MODEL_SHA256 = "5825fc7ebf84ae7a412be049820b4d86d77620f204a041697b0494669b1742c5"


def _reader_for(model: Path | None = None):
    from rapidocr_onnxruntime import RapidOCR
    options = {"rec_model_path": str(model)} if model else {}
    return RapidOCR(use_det=False, use_cls=False, intra_op_num_threads=2,
                    inter_op_num_threads=1, **options)


@dataclass(frozen=True)
class CardRead:
    raw: str = ""
    name: str = ""


@dataclass(frozen=True)
class ScanResult:
    visible: bool = False
    slots: tuple[CardRead, ...] = (CardRead(),) * 3
    status: str = "等待海克斯选择"

    @classmethod
    def empty(cls, count: int, status: str = "等待海克斯选择") -> ScanResult:
        return cls(False, (CardRead(),) * count, status)


def _normalize(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def _letters(text: str) -> str:
    return "".join(c for c in text if c.isalnum())


class _Titles:
    """同一帧共用索引。繁简体、地区译名及 OCR 输出都指向本次正式名称。"""

    def __init__(self, names: Iterable[str], aliases: Mapping[str, str]):
        self.exact: dict[str, set[str]] = {}
        self.loose: dict[str, set[str]] = {}
        official = {name for name in names if name}
        for name in official:
            self._add(name, name)
        for spelling, target in aliases.items():
            if spelling and target in official:  # 不允许旧语言、旧版本别名引入不存在的条目
                self._add(spelling, target)

    def _add(self, spelling: str, target: str) -> None:
        text = _normalize(spelling)
        key = _letters(text)
        if key:
            self.exact.setdefault(text, set()).add(target)
            self.loose.setdefault(key, set()).add(target)

    def match(self, raw: str) -> str:
        text = _normalize(raw)
        key = _letters(text)
        # 保留能区分「罪恶快感」和「罪恶快感！」等名称的标点，歧义时不猜。
        choices = self.exact.get(text) or self.loose.get(key)
        if choices:
            return next(iter(choices)) if len(choices) == 1 else ""
        if len(key) < 3:
            return ""
        scores: dict[str, float] = {}
        for variant, targets in self.loose.items():
            if len(variant) < 3 or abs(len(key) - len(variant)) > 1:
                continue
            score = SequenceMatcher(None, key, variant).ratio()
            for target in targets:
                # 同一名称的多个别名不互相竞争，避免简繁两种写法并列造成误判。
                scores[target] = max(score, scores.get(target, 0.0))
        ranked = sorted(scores, key=scores.get, reverse=True)
        if not ranked or scores[ranked[0]] < 0.75:
            return ""
        if len(ranked) > 1 and scores[ranked[0]] - scores[ranked[1]] < 0.06:
            return ""
        return ranked[0]


def match_name(raw: str, names: Iterable[str], aliases: Mapping[str, str] | None = None) -> str:
    """只返回本次 names 中的正式名。未匹配或多个名称同样可信时返回空串。"""
    return _Titles(names, aliases or {}).match(raw)


def _game_rect() -> tuple[int, int, int, int] | None:
    """仅允许前台对局窗口。返回客户区的物理屏幕坐标，含副屏负坐标。"""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes as wt

    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetForegroundWindow.restype = wt.HWND
    user.IsIconic.argtypes = [wt.HWND]
    user.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    user.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
    hwnd = user.GetForegroundWindow()
    if not hwnd or user.IsIconic(hwnd):
        return None
    cls = ctypes.create_unicode_buffer(128)
    title = ctypes.create_unicode_buffer(256)
    user.GetClassNameW(hwnd, cls, len(cls))
    user.GetWindowTextW(hwnd, title, len(title))
    if cls.value != "RiotWindowClass" and title.value != "League of Legends (TM) Client":
        return None
    rect, point = wt.RECT(), wt.POINT()
    if not user.GetClientRect(hwnd, ctypes.byref(rect)) or not user.ClientToScreen(
        hwnd, ctypes.byref(point)
    ):
        return None
    if rect.right < 640 or rect.bottom < 360:
        return None
    return point.x, point.y, rect.right, rect.bottom


def _load_rois(path: str | Path | None) -> dict[int, list[list[float]]]:
    if not path or not Path(path).exists():
        return {}
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        # A legacy list calibrates only that layout. The other remains automatic.
        if isinstance(raw, list):
            raw = {str(len(raw)): raw}
        if not isinstance(raw, dict) or not raw or not raw.keys() <= {"3", "4"}:
            raise ValueError
        for key, rois in raw.items():
            if not isinstance(rois, list) or len(rois) != int(key):
                raise ValueError
            previous_end = 0
            for rect in rois:
                if not isinstance(rect, list) or any(type(v) not in (float, int) for v in rect):
                    raise ValueError
                x, y, w, h = rect
                if not (previous_end <= x < x + w <= 1 and 0 <= y < y + h <= 1):
                    raise ValueError
                previous_end = x + w
        return {int(k): v for k, v in raw.items()}
    except (ValueError, TypeError) as error:
        raise ValueError('OCR 配置需要 3 或 4 个从左到右互不重叠的 [x,y,宽,高] 比例框，'
                         '范围 0~1。也可分别提供 "3" 和 "4" 两组框。') from error


Rect = tuple[int, int, int, int]  # 客户区内的 x, y, w, h


def _regions(width: int, height: int, rois: list[list[float]] | None,
             count: int = 3, pitch: int = 430, cell_width: int | None = None) -> list[Rect]:
    if rois:
        return [
            (round(x * width), round(y * height), round(w * width), round(h * height))
            for x, y, w, h in rois
        ]
    # 2560×1440 初值。以中心为锚，超宽屏两侧留白不改变卡位间距。
    scale = min(height / 1440, width / (count * pitch + 30))
    cell = cell_width or pitch - 10
    return [
        (round(width / 2 + ((i - (count-1)/2) * pitch - cell/2) * scale),
         round(height / 2 - 310 * scale), round(cell * scale), round(420 * scale))
        for i in range(count)
    ]


@dataclass
class _Line:
    y: float
    height: int
    score: float
    pixels: np.ndarray
    dx: float


def _lines(crop: np.ndarray, top: int, scale: float) -> list[_Line]:
    """廉价检测暗面板上的亮字行。此处不加载或运行 ONNX 模型。"""
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    # Muted gold headings can be darker than the white description below.
    mask = cv2.threshold(gray, 110, 255, cv2.THRESH_BINARY)[1]
    # A long name can be within one glyph of the bright card border. Remove
    # full-height rules before merging glyphs, but leave tight custom ROIs alone.
    if mask.shape[0] >= 100 * scale:
        border = cv2.reduce(mask, 0, cv2.REDUCE_AVG)[0] > 204
        mask[:, border] = 0
    # 全角冒号与下一字可能隔近一个字宽，如「升级：无尽之刃」。
    kernel = np.ones((max(1, round(5 * scale)), max(2, round(36 * scale))), np.uint8)
    merged = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    stats = cv2.connectedComponentsWithStats(merged)[2]
    rows, cols = gray.shape
    lines = []
    for x, y, w, h, _ in stats[1:].tolist():
        if not (16 * scale <= h <= 58 * scale and 0.9 * h <= w <= 14 * h):
            continue
        dx = abs((x + w / 2) / cols - 0.5)
        # Wrong layouts often cut the text of a neighbour exactly at a box edge.
        if dx > 0.34 or (dx > 0.14 and (x == 0 or x + w >= cols)):
            continue
        pad = max(2, round(0.24 * h))
        ys, xs = slice(max(0, y - pad), y + h + pad), slice(max(0, x - pad), x + w + pad)
        density = cv2.countNonZero(mask[y:y + h, x:x + w]) / (w * h)
        if not (0.07 <= density <= 0.72 and np.mean(gray[ys, xs] < 105) >= 0.45):
            continue
        # 标题通常比正文大，且接近该卡水平中心。
        dy = abs((y + h / 2) / rows - 0.5)
        score = min(1.1, h / (32 * scale)) + min(0.3, w / h / 10) - dx - dy * .62
        if h > 38 * scale and w < 1.55 * h:
            # The aligned central emblems can also form bright single blobs.
            # Keep genuinely short title candidates available for a second pass.
            score -= .65
        lines.append(_Line(top + y + h / 2, h, score, crop[ys, xs], dx))
    return sorted(lines, key=lambda line: line.score, reverse=True)[:8]


def _aligned(candidates: list[list[_Line]]) -> tuple[list[_Line | None], float] | None:
    """至少两槽各自存在同高、对齐的候选行。缺行只影响该槽位。"""
    best, best_score = None, -float("inf")
    panel = False
    centered_columns = 0
    for slot in candidates:
        for anchor in slot:
            group = [
                next((line for line in lines if
                      abs(line.y - anchor.y) < anchor.height * 0.45
                      and 0.70 <= line.height / anchor.height <= 1.4), None)
                for lines in candidates
            ]
            hits = [line for line in group if line is not None]
            centered_columns = max(centered_columns, sum(line.dx < 0.16 for line in hits))
            # 正文对齐也可以佐证界面存在。只有一个大标题清晰时，不让三行小字取代它。
            panel |= len(hits) >= 2
            bonus = (0, 0, 0.28, 0.40, 0.52)[len(hits)]
            score = sum(line.score for line in hits) / len(hits) + bonus
            if score > best_score:
                best, best_score = group, score
    if not panel:
        return None
    # Prefer independent centred evidence over edge fragments. Never infer the
    # layout from the number of successful OCR matches, which may include gaps.
    hits = [line for line in best if line]
    # Two outer titles can fit both a wide three-card and a narrow four-card
    # layout. Aligned body text confirms the column count, never the title.
    geometry = best_score - sum(line.dx for line in hits) / len(hits)
    return best, geometry + 0.14 * centered_columns


class OCREngine:
    """同一后台线程串行识别，其他线程可以切换别名。无网络调用，不保存截图。"""

    def __init__(self, roi_path: str | Path | None = None, *, card_count: int | None = None):
        if card_count not in (None, 3, 4):
            raise ValueError("OCR 卡位数量只能指定 3 或 4")
        self.card_count = card_count
        self._rois = _load_rois(roi_path)
        self._reader = None
        self._using_v5 = False
        self._fallback = None
        self._aliases: dict[str, str] = {}
        self._alias_lock = Lock()

    def set_aliases(self, aliases: dict[str, str]) -> None:
        """整表替换「别名 → 当前正式名」。传入空字典清空，不修改进行中的识别。"""
        with self._alias_lock:
            self._aliases = dict(aliases)

    def _layouts(self, width: int, height: int) -> list[list[Rect]]:
        # Live mode supplies the user's count. A standalone scan_frame without
        # a mode can still compare both layouts for offline calibration.
        count_override = self.card_count
        counts = (count_override,) if count_override else (3, 4)
        grids = []
        for count in counts:
            if count in self._rois:
                grids.append(_regions(width, height, self._rois[count]))
            elif count == 3:
                grids.append(_regions(width, height, None))
                grids.append(_regions(width, height, None, 3, 475, 320))
            else:
                grids.extend(_regions(width, height, None, count, p) for p in (430, 340, 385, 480, 300))
        return grids

    def scan(self, names: Iterable[str], *, force: bool = False) -> ScanResult:
        rect = _game_rect()
        if not rect:
            return ScanResult.empty(self.card_count or 3, "等待前台游戏窗口")
        from mss import MSS, ScreenShotError

        left, top, width, height = rect
        grids = self._layouts(width, height)
        # 同一帧只截图一次，后续始终按各自卡位裁切。
        regions = [box for grid in grids for box in grid]
        x0, y0 = min(x for x, *_ in regions), min(y for _, y, *_ in regions)
        x1 = max(x + w for x, _, w, _ in regions)
        y1 = max(y + h for _, y, _, h in regions)
        try:
            with MSS() as screen:
                shot = screen.grab((left + x0, top + y0, left + x1, top + y1))
        except ScreenShotError:
            return ScanResult.empty(self.card_count or 3, "截图失败，请使用无边框模式")
        if _game_rect() != rect:
            return ScanResult.empty(self.card_count or 3, "等待前台游戏窗口")
        image = cv2.cvtColor(np.asarray(shot), cv2.COLOR_BGRA2BGR)
        if cv2.norm(image, cv2.NORM_INF) < 12:
            return ScanResult.empty(self.card_count or 3, "画面全黑，请使用无边框模式")
        local = [[(x - x0, y - y0, w, h) for x, y, w, h in grid] for grid in grids]
        return self._scan(image, local, height, names, force)

    def scan_frame(self, bgr: np.ndarray, names: Iterable[str], *, force: bool = False) -> ScanResult:
        """离线校验入口。传入完整游戏客户区 BGR 图像，使用与实时采集相同的流程。"""
        if bgr is None or bgr.ndim != 3 or bgr.shape[2] != 3 or bgr.dtype != np.uint8:
            raise ValueError("需要 8 位 BGR 客户区截图")
        height, width = bgr.shape[:2]
        return self._scan(bgr, self._layouts(width, height), height, names, force)

    def _scan(self, image, grids, height, names, force) -> ScanResult:
        with self._alias_lock:
            aliases = self._aliases  # set_aliases 仅替换引用，不在原字典上增删
        best_score = -float("inf")
        chosen = fallback = None
        for grid in grids:
            if any(w < 8 or h < 8 for _, _, w, h in grid):
                raise ValueError("OCR 标题区域过小")
            crops = [image[y:y+h, x:x+w] for x, y, w, h in grid]
            candidates = [_lines(crop, box[1], height / 1440) for crop, box in zip(crops, grid)]
            custom = len(grid) in self._rois
            if force and (fallback is None or (custom and len(fallback[0]) not in self._rois)):
                fallback = crops, candidates, None
            result = _aligned(candidates)
            if result is None:
                continue
            lines, score = result
            # Favour calibration and, on very close ties, the ordinary three-card HUD.
            score += (0.12 if custom else 0) + (0.04 if len(grid) == 3 else 0)
            if score > best_score:
                chosen = crops, candidates, lines
                best_score = score
        if not chosen and not fallback:
            return ScanResult.empty(self.card_count or 3)
        crops, candidates, aligned = chosen or fallback
        titles = _Titles(names, aliases)
        reads, failures = self._read_row(crops, candidates, aligned, titles, height)
        if aligned and not failures and not any(c.name for c in reads):
            # Try one other aligned row in exactly the same columns. Do not
            # splice text from other rows into a partially recognized offer.
            first = next(line for line in aligned if line is not None)
            rest = [[line for line in column if abs(line.y - first.y) > first.height * .7]
                    for column in candidates]
            second = _aligned(rest)
            if second and sum(x is not None for x in second[0]) >= 2:
                alternative, errors = self._read_row(crops, rest, second[0], titles, height)
                if any(c.name for c in alternative):
                    reads, failures = alternative, errors
        if (force and len(crops) not in self._rois and not failures
                and not any(c.name for c in reads)):
            # F6 gets a separate, narrow title-band pass even if an entire
            # card row was too dark for connected components. No wide OCR.
            grid = min((g for g in grids if len(g) == len(crops)),
                       key=lambda g: abs((g[1][0] - g[0][0]) - height / 3))
            bands = []
            for x, y, w, h in grid:
                mid, cx = y + round(h * 160 / 420), x + w // 2
                half_h, half_w = max(4, round(h / 14)), min(w // 2, round(h * 160 / 420))
                band = image[mid-half_h:mid+half_h, cx-half_w:cx+half_w]
                gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
                line = _Line(mid, 2*half_h, 0, band, 0) if np.ptp(gray) >= 35 else None
                bands.append(line)
            if any(bands):
                alternative, errors = self._read_row(crops, candidates, bands, titles, height)
                if any(c.name for c in alternative) or not any(c.raw for c in reads):
                    reads, failures = alternative, errors
        if failures and not any(card.raw for card in reads):
            raise failures[0]
        count = sum(bool(card.name) for card in reads)
        if any(card.raw for card in reads):
            status = f"已匹配 {count}/{len(reads)}"
        else:
            status = "未读到标题 · F6 重试" if aligned else "未检测到选项 · F6 重试"
        if failures:
            status += f" · {len(failures)} 张识别失败"
        return ScanResult(True, tuple(reads), status)

    def _read_row(self, crops, candidates, aligned, titles, height):
        reads, failures = [], []
        for i, crop in enumerate(crops):
            line = aligned[i] if aligned else None
            if aligned is None and candidates[i]:
                line = candidates[i][0]
            if line is not None:
                crop = line.pixels
            elif aligned is None:
                # F6 可以在未检测到选择界面时手动识别，仍只使用本卡标题区。
                if len(crops) not in self._rois:
                    mid, half = crop.shape[0] // 2, max(4, round(30 * height / 1440))
                    crop = crop[mid-half:mid+half]
            else:
                reads.append(CardRead())
                continue
            try:
                reads.append(self._read(crop, titles))
            except Exception as error:
                # ONNX Runtime 有多种独立异常；单槽推理出错不影响其他卡。
                if self._reader is None:
                    raise
                failures.append(error)
                reads.append(CardRead())
        return reads, failures

    def _load_reader(self):
        # PP-OCRv5 covers both character sets. Load only on the OCR thread,
        # once a panel has been detected. A source-only install can still run v4.
        if _RECOGNIZER.is_file():
            with _RECOGNIZER.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != _MODEL_SHA256:
                    raise ValueError("OCR 模型校验失败")
            self._reader = _reader_for(_RECOGNIZER)
            self._using_v5 = True
        else:
            self._reader = _reader_for()

    def read_label(self, crop: np.ndarray, min_confidence: float = .85) -> str:
        """Read one client label. Never apply fuzzy augment aliases to a mode or hero."""
        if self._reader is None:
            self._load_reader()
        height, width = crop.shape[:2]
        if min(height, width) < 4:
            return ""
        enlarged = cv2.resize(crop, (round(width * 72 / height), 72), interpolation=cv2.INTER_CUBIC)
        lines, _ = self._reader(enlarged)
        if not lines or lines[0][1] < min_confidence:
            return ""
        return _letters(_normalize(lines[0][0]))

    def _read(self, crop: np.ndarray, titles: _Titles) -> CardRead:
        if self._reader is None:
            self._load_reader()
        pixels = np.ascontiguousarray(crop)
        lines, _ = self._reader(pixels)
        if not lines:
            return CardRead()
        raw, confidence = lines[0]
        raw = raw.strip()
        if not re.search(r"[\u3400-\u9fff]", raw):
            return CardRead()
        if confidence < 0.55:
            return CardRead(raw)
        name = titles.match(raw)
        if not name and self._using_v5:
            # Retry the very same crop. A second opinion may recover short
            # Simplified titles, but must be an unambiguous, exact match.
            try:
                if self._fallback is None:
                    self._fallback = _reader_for()
                retry, _ = self._fallback(pixels)
            except Exception:
                # The optional second pass must never discard the original.
                return CardRead(raw)
            if retry and retry[0][1] >= 0.85:
                label = retry[0][0].strip()
                exact = titles.exact.get(_normalize(label), set())
                if len(exact) == 1:
                    return CardRead(label, next(iter(exact)))
        return CardRead(raw, name)
