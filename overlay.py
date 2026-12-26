"""Compact, non-activating PySide6 HUD. All drawing uses local data only."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
import sys

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSettings, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import QApplication, QWidget

from augment_ranker import CardStats, best_slot
from build_analyzer import BuildReport
from data_fetcher import CACHE
from draft_analyzer import Draft
from draft_panel import DraftPanel, wr

INK = "#f2f6fb"
SOFT = "#afc1d0"
MUTED = "#90a4b9"
TEAL = "#63e3cf"
GOLD = "#ffd47b"
BLUE = "#82baff"
RULE = "#293949"
RARITY = {"白银": "#d1e1ef", "黄金": "#f1c66d", "棱彩": "#c8acff"}
WIDTH = 548
CARD_STEP = 176
CARD_ACTIONS = ("10", "11", "12", "14")  # 13 remains Ctrl+F6 (clear).
LINK_PAGE_SIZE = 3
LINK_SLOTS = ((-1, "全部"), (1, "首件"), (2, "二件"), (3, "三件"), (0, "不限"))
RIGHT = Qt.AlignmentFlag.AlignRight
CENTER = Qt.AlignmentFlag.AlignHCenter
LEFT = Qt.AlignmentFlag.AlignLeft


@dataclass(frozen=True)
class Slot:
    raw: str = ""
    name: str = ""
    stats: CardStats | None = None


@dataclass
class View:
    slots: tuple[Slot, ...] = (Slot(), Slot(), Slot())
    champion: dict = field(default_factory=dict)
    items: dict[int, dict] = field(default_factory=dict)
    build: BuildReport | None = None
    phase: str = "等待客户端"
    scan: str = "等待对局"
    version: str = ""
    updated: str = ""
    data_status: str = "正在同步"
    stats_status: str = ""
    detail_status: str = ""
    preview: bool = False
    marked: CardStats | None = None
    kit_error: str = ""
    draft: Draft | None = None
    other_queue: bool = False

    @property
    def four_cards(self):
        return len(self.slots) == 4 and not self.draft and not self.other_queue

    @property
    def links(self):
        if not self.build or not self.marked:
            return ()
        return self.build.synergies.get(self.marked.hero.augment_id, ())


def scan_notice(view: View) -> tuple[str, str, str] | None:
    """Give one reason and next step for an empty row, never cover a partial read."""
    if any(slot.raw or slot.name or slot.stats for slot in view.slots):
        return None
    status = view.scan
    if "画面全黑" in status or "截图失败" in status:
        title = "画面全黑" if "画面全黑" in status else "截图失败"
        return title, "将游戏切换为无边框或窗口模式，再按 F6 重试。", GOLD
    if "等待前台" in status:
        return "等待前台游戏窗口", "请切回对局窗口，助手会自动继续检测。", SOFT
    if "OCR 失败" in status:
        return "OCR 识别失败", "请检查识别模型和标题区域配置，再按 F6 重试。", GOLD
    if view.preview:
        return "未读到海克斯标题", "请使用完整的游戏客户区截图，确保卡片标题清晰可见。", SOFT
    if "未检测到选项" in status:
        return "未检测到选项", "如果卡片已出现，请让标题完整显示，按 F6 重扫。", SOFT
    if "未读到标题" in status or status == "识别中":
        return "未读到标题", "请移开遮挡卡片的窗口，等卡片展开后按 F6 重试。", GOLD
    if "确认卡位" in status:
        return "正在确认卡位", "等卡片展开后会自动识别，也可以按 F6 重扫。", TEAL
    if status == "等待海克斯选择":
        return status, "卡片出现后会自动识别。如果已经显示，请按 F6 重扫。", TEAL
    if status == "选人请保持客户端在前台" or status == "F7 刷新":
        return view.phase, "选人时请保持客户端在前台，按 F7 刷新阵容。", SOFT
    if status == "等待对局":
        return "等待进入对局", "进入海克斯大乱斗后会自动检测卡片。", SOFT
    return status, "请让卡片标题完整显示，按 F6 重扫。", SOFT


def pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.2%}"


def games(value: int | None) -> str:
    return "场次未知" if value is None else f"{value:,} 场"


def points(value: float | None) -> str:
    """Signed percentage points in a column with an explicit unit."""
    if value is None:
        return "—"
    shown = f"{value * 100:+.2f}"
    return "0.00" if shown in ("+0.00", "-0.00") else shown


def stamp(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%m-%d %H:%M")
    except (TypeError, ValueError):
        return "—"


@lru_cache(maxsize=96)
def font(size: int, bold: bool, digits: bool) -> QFont:
    f = QFont("Segoe UI" if digits else "Microsoft YaHei UI")
    f.setPixelSize(size)
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return f


class Overlay(QWidget):
    recognize = Signal()
    refresh_hero = Signal()
    pin_card = Signal(int)
    choose_cards = Signal(int)

    def __init__(self, cache: Path = CACHE, *, preview=False, settings=None):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setWindowTitle("海斗助手 · 海克斯大乱斗")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # Tool windows do not normally count as the application's last window.
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.cache = cache
        self.view = View(preview=preview)
        self.draft_panel = DraftPanel()
        self._settings = settings or QSettings("Haidou", "MayhemOverlay")
        self._drag = None
        self._compact = False
        self._hover = ""
        self._bound = set()
        self._hotkeys_ready = False
        self._four_requested = False
        self._warning = ""
        self._pixmaps = {}
        self._design_height = 0
        self._extra = 0
        self._before_four = None
        self._scale = 1.0
        self._link_key = None
        self._link_slot = -1
        self._link_page = 0
        self._size()
        saved = self._settings.value("position")
        if isinstance(saved, QPoint) and not preview:
            self.move(saved)
            self._clamp()
        else:
            self.reset_position()

    def setup_windows(self):
        """Call after show() on the GUI thread. Hotkeys bind to this HWND."""
        if sys.platform != "win32" or self.view.preview:
            return
        api = ctypes.windll.user32
        handle = wintypes.HWND(int(self.winId()))
        # WDA_EXCLUDEFROMCAPTURE where supported. Keep the HUD away from ROIs
        # on older compositors that may ignore this flag or black out the window.
        api.SetWindowDisplayAffinity(handle, 0x11)
        failed = []
        bindings = [(6, 0x75, 0, "F6"), (7, 0x76, 0, "F7"), (8, 0x77, 0, "F8"),
                    (15, 0x75, 4, "Shift+F6"),
                    (9, 0x77, 4, "Shift+F8"), (13, 0x75, 2, "Ctrl+F6")]
        bindings += [(10+i, 0x70+i, 2, f"Ctrl+F{i+1}") for i in range(3)]
        for key, vk, modifiers, label in bindings:
            if api.RegisterHotKey(handle, key, 0x4000 | modifiers, vk):  # MOD_NOREPEAT
                self._bound.add(key)
            else:
                failed.append(label)
        if failed:
            self._warning = "/".join(failed) + " 已被占用"
            self.update()
        self._hotkeys_ready = True
        self._sync_fourth_key()

    def _sync_fourth_key(self):
        # Ctrl+F4 is a common desktop shortcut. Reserve it only for a four-card offer.
        wanted = self.view.four_cards and not self.view.preview
        if not self._hotkeys_ready or wanted == self._four_requested:
            return
        self._four_requested = wanted
        api = ctypes.windll.user32
        handle = wintypes.HWND(int(self.winId()))
        if wanted:
            if api.RegisterHotKey(handle, 14, 0x4000 | 2, 0x73):
                self._bound.add(14)
        elif 14 in self._bound:
            api.UnregisterHotKey(handle, 14)
            self._bound.remove(14)
        self.update()

    def nativeEvent(self, event_type, message):
        if sys.platform == "win32":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312 and msg.wParam in self._bound:  # WM_HOTKEY
                self.action(str(msg.wParam))
                return True, 0
        return super().nativeEvent(event_type, message)

    def closeEvent(self, event):
        self._hotkeys_ready = self._four_requested = False
        if self._bound:
            for key in self._bound:
                ctypes.windll.user32.UnregisterHotKey(wintypes.HWND(int(self.winId())), key)
            self._bound.clear()
        self._save()
        super().closeEvent(event)

    def _save(self):
        if not self.view.preview:
            pos = self.pos()
            if self._before_four is not None:
                pos.setX(self._before_four)
            self._settings.setValue("position", pos)
            self._settings.sync()

    def saved_card_count(self):
        return 4 if str(self._settings.value("cardCount", 3)) == "4" else 3

    def remember_card_count(self, count):
        if not self.view.preview and count in (3, 4):
            self._settings.setValue("cardCount", count)
            self._settings.sync()

    def _link_layout(self):
        v = self.view
        key = (v.champion.get("id"), v.marked.hero.augment_id) if v.marked else None
        if key != self._link_key:
            self._link_key = key
            self._link_slot, self._link_page = -1, 0
        rows = v.links
        slots = {row.slot or 0 for row in rows}
        # -1 includes every observation. 0 only includes slot-agnostic data.
        self._link_tabs = ()
        if len(rows) > LINK_PAGE_SIZE and len(slots) > 1:
            self._link_tabs = tuple((slot, label) for slot, label in LINK_SLOTS
                                    if slot == -1 or slot in slots)
        if self._link_slot != -1:
            if self._link_tabs and self._link_slot in slots:
                rows = tuple(r for r in rows if (r.slot or 0) == self._link_slot)
            else:
                self._link_slot, self._link_page = -1, 0
        self._link_pages = max(1, (len(rows) + LINK_PAGE_SIZE - 1) // LINK_PAGE_SIZE)
        self._link_page = min(self._link_page, self._link_pages - 1)
        start = self._link_page * LINK_PAGE_SIZE
        self._link_rows = rows[start:start + LINK_PAGE_SIZE]
        # Keep navigation stationary even on a partially filled final page.
        if not v.champion:
            return 0
        if not v.marked:
            return 39
        return 88 + min(LINK_PAGE_SIZE, len(rows)) * 32 if rows else 70

    def _link_controls(self):
        if not self.view.marked or self._compact or not self.link_h:
            return
        for i, (slot, label) in enumerate(self._link_tabs):
            x = 411 + self._extra - 36 * (len(self._link_tabs) - i)
            yield f"slot:{slot}", QRectF(x, 298, 33, 21), label, slot == self._link_slot
        if self._link_pages > 1:
            y = 292 + self.link_h - 31
            yield "prev", QRectF(426 + self._extra, y, 26, 21), "‹", False
            yield "next", QRectF(496 + self._extra, y, 26, 21), "›", False

    def _size(self):
        report = self.view.build
        count = len(report.combos or report.singles) if report else 0
        self.row_h = (44 if len(report.combos[0].item_ids) == 3 else 54) if report and report.combos else 37
        self.link_h = self._link_layout()
        rows_h = count * self.row_h + 23 if count else 0
        if self._compact:
            height = 48
        elif self.view.other_queue:
            height = 166
        elif self.view.draft:
            height = 211 + rows_h if self.draft_panel.builds else self.draft_panel.height
        else:
            height = 390 + self.link_h + rows_h
        # Coordinates are logical pixels. On short displays preserve the full list.
        screen = self.screen() or QApplication.primaryScreen()
        area = screen.availableGeometry()
        self._extra = CARD_STEP if self.view.four_cards and not self._compact else 0
        width = WIDTH + self._extra
        self._scale = min(1.0, (area.height() - 16) / max(683, height), (area.width() - 16) / width)
        self._design_height = height
        self.setFixedSize(round(width * self._scale), round(height * self._scale))
        # A temporary fourth offer must not permanently displace a right-docked HUD.
        if self._drag is None:
            right_x = area.right() - self.width() + 1
            if self._extra and self.x() > right_x:
                if self._before_four is None:
                    self._before_four = self.x()
                self.move(right_x, self.y())
            elif not self._extra and self._before_four is not None:
                self.move(self._before_four, self.y())
                self._before_four = None

    def _clamp(self):
        screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(max(area.left(), min(self.x(), area.right() - self.width() + 1)),
                  max(area.top(), min(self.y(), area.bottom() - self.height() + 1)))

    def reset_position(self):
        self._before_four = None
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.x() + 16, area.y() + 42)
        self._clamp()
        self._save()

    def present(self, view: View):
        self.view = view
        self._sync_fourth_key()
        self.draft_panel.sync(view.draft)
        self._size()
        if self._drag is None:
            self._clamp()
        self.update()

    def reveal_draft(self):
        if self.view.draft:
            self._compact = self.draft_panel.builds = False
            self.present(self.view)

    def action(self, key):
        if key == "6":
            self.recognize.emit()
        elif key == "7":
            self.refresh_hero.emit()
        elif key in ("cards-3", "cards-4", "15"):
            if not self.view.draft and not self.view.other_queue:
                count = 7 - len(self.view.slots) if key == "15" else int(key[-1])
                self.choose_cards.emit(count)
        elif key == "8":
            self._compact = not self._compact
            self._size()
            self._clamp()
            self.update()
        elif key == "9":
            self._compact = False
            self._size()
            self.reset_position()
            self.update()
        elif key.startswith("draft-") and self.view.draft:
            self.draft_panel.action(key)
            self.present(self.view)
        elif key == "13":
            self.pin_card.emit(-1)
        elif key in CARD_ACTIONS:
            index = CARD_ACTIONS.index(key)
            if index < 3 or self.view.four_cards:
                self.pin_card.emit(index)
        elif key in ("next", "prev") or key.startswith("slot:"):
            if key.startswith("slot:"):
                self._link_slot, self._link_page = int(key[5:]), 0
            else:
                step = 1 if key == "next" else -1
                self._link_page = (self._link_page + step) % self._link_pages
            self.present(self.view)
        elif key == "close":
            self.close()

    def _hit(self, point):
        x, y = point.x() / self._scale, point.y() / self._scale
        if y < 46:
            if not self.view.draft and not self.view.other_queue and 7 <= y < 39 and 130 <= x < 226:
                return "cards-3" if x < 178 else "cards-4"
            if self.view.draft and not self._compact and 393 <= x < 474:
                return "draft-builds"
            width = WIDTH + self._extra
            return "close" if x >= width - 38 else "8" if x >= width - 74 else ""
        if self._compact:
            return ""
        if self.view.draft or self.view.other_queue:
            if y >= self._design_height - 33:
                return "7" if x < 120 else "8" if x < 198 else ""
            if self.view.draft and not self.draft_panel.builds:
                return self.draft_panel.hit(x, y)
            return ""
        if not self._compact and 47 <= y < 216:
            for i, slot in enumerate(self.view.slots):
                if 14 + CARD_STEP*i <= x < 182 + CARD_STEP*i and slot.stats:
                    return CARD_ACTIONS[i]
        for key, rect, _, _ in self._link_controls():
            if rect.contains(x, y):
                return key
        if self.view.marked and 293 <= y < 322 and x > 415 + self._extra:
            return "13"
        if not self._compact and y >= self._design_height - 33:
            return "6" if x < 88 else "7" if x < 164 else "8" if x < 244 else ""
        return ""

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            key = self._hit(event.position())
            if key:
                self.action(key)
            else:
                self._drag = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            self._before_four = None
            self.move(event.globalPosition().toPoint() - self._drag)
            return
        hover = self._hit(event.position())
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.CursorShape.PointingHandCursor if hover else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, event):
        if self._drag is not None:
            self._drag = None
            self._clamp()
            self._save()

    def mouseDoubleClickEvent(self, event):
        if event.position().y() < 46 * self._scale and not self._hit(event.position()):
            self._drag = None
            self.reset_position()

    def _text(self, x, y, w, h, text, size=13, color=INK, bold=False, align=LEFT, digits=False,
              minimum=None):
        text = str(text)
        f = font(size, bold, digits)
        while minimum and size > minimum and QFontMetrics(f).horizontalAdvance(text) > w:
            size -= 1
            f = font(size, bold, digits)
        self.p.setFont(f)
        self.p.setPen(QColor(color))
        shown = QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, int(w))
        self.p.drawText(QRectF(x, y, w, h), align | Qt.AlignmentFlag.AlignVCenter, shown)

    def _box(self, x, y, w, h, fill, radius=6, stroke=None, weight=1):
        self.p.setPen(QPen(QColor(stroke), weight) if stroke else Qt.PenStyle.NoPen)
        self.p.setBrush(QColor(fill) if isinstance(fill, str) else fill)
        self.p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

    def _line(self, x, y, x2, color=RULE):
        self.p.setPen(QPen(QColor(color), 1))
        self.p.drawLine(QPointF(x, y), QPointF(x2, y))

    def _icon(self, kind, key, x, y, size, fallback, circle=False):
        path = self.cache / "icons" / kind / f"{key}.png"
        if path not in self._pixmaps and path.is_file():
            self._pixmaps[path] = QPixmap(str(path))
        pix = self._pixmaps.get(path)
        r = size / 2 if circle else 5
        self._box(x-1, y-1, size+2, size+2, "#223445", r, "#496273")
        if not pix or pix.isNull():
            self._text(x, y, size, size, fallback[:1], 12, SOFT, True, CENTER)
            return
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(x, y, size, size), r, r)
        self.p.save()
        self.p.setClipPath(clip)
        self.p.drawPixmap(QRect(x, y, size, size), pix)
        self.p.restore()

    def _header(self):
        v = self.view
        p = self.p
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(TEAL), 2))
        p.drawPolygon(QPolygonF([QPointF(27, 11), QPointF(39, 20), QPointF(35, 30),
                                  QPointF(27, 36), QPointF(19, 30), QPointF(15, 20)]))
        p.setBrush(QColor(TEAL))
        p.drawPolygon(QPolygonF([QPointF(27, 17), QPointF(31, 23),
                                  QPointF(27, 29), QPointF(23, 23)]))
        self._text(49, 0, 82, 46, "海斗助手", 17, INK, True)
        if not v.draft and not v.other_queue:
            self._box(130, 7, 96, 32, "#101e2c", 7, "#334b60")
            for count, left in ((3, 132), (4, 178)):
                active = count == len(v.slots)
                if active or self._hover == f"cards-{count}":
                    self._box(left, 9, 46, 28, "#1b494c" if active else "#253c50", 5)
                self._text(left, 9, 46, 27, "三卡" if count == 3 else "四卡", 13,
                           TEAL if active else SOFT, True, CENTER)
        if self._compact and v.draft:
            hero = v.draft.me
            label = f"{hero.name}  {wr(hero)}" if hero else "等待分配"
            a = v.draft.composition
            hint = a.summary.split("，")[0] if a else "等待完整阵容"
            if not v.draft.confirmed:
                hint = "队列未确认 · 仅供参考"
            elif v.draft.intents:
                hint = "含预选 · " + hint
            elif "旧缓存" in (v.data_status + v.stats_status):
                hint = "旧缓存 · " + hint
            self._text(131, 0, 158, 46, label, 14, TEAL, True, minimum=10)
            self._text(284, 0, 181, 46, hint + "   F7 展开", 12, GOLD, align=RIGHT, minimum=10)
        elif v.other_queue:
            self._text(134, 0, 325, 46, "当前队列不适用海克斯大乱斗统计", 12, SOFT)
        elif v.draft:
            self._text(130, 0, 259, 46, f"海克斯大乱斗  ·  {v.phase}" if v.draft.confirmed
                       else "队列未确认  ·  海克斯大乱斗参考", 12, TEAL if v.draft.confirmed else GOLD,
                       minimum=10)
            self._box(393, 10, 75, 26, "#305467" if self._hover == "draft-builds" else "#223747", 6)
            self._text(393, 9, 75, 26, "‹  阵容" if self.draft_panel.builds else "看出装  ›",
                       12, INK, True, CENTER)
        elif self._compact:
            best = best_slot(s.stats for s in v.slots)
            notice = scan_notice(v)
            rec = notice[0] if notice else v.scan
            if best is not None:
                where = f"第{best+1}张" if v.four_cards else "左中右"[best]
                rec = f"{where}  {v.slots[best].name}"
            if (v.links and not v.links[0].low_sample and not any(s.name for s in v.slots)
                    and v.scan in ("等待海克斯选择", "等待对局")):
                rec = self._item_name(v.links[0].item_id)
            label = v.champion.get("name") or v.phase
            self._text(235, 1, 230, 24, rec if label == rec else f"{label}   {rec}", 13, GOLD, True, minimum=10)
            self._text(235, 23, 230, 19, v.data_status, 11, SOFT)
        else:
            state = f"{v.phase}   ·   {v.scan}"
            if QFontMetrics(font(12, False, False)).horizontalAdvance(state) <= 148 + self._extra:
                self._text(235, 0, 80, 46, "海克斯大乱斗", 12, MUTED)
            self._text(235, 0, 230+self._extra, 46, state, 12, TEAL if v.champion else SOFT, align=RIGHT,
                       minimum=10)
        for i, key in enumerate(("8", "close")):
            x = 492 + self._extra + 34 * i
            if self._hover == key:
                self._box(x - 14, 9, 28, 28, "#354555" if not i else "#86444b")
            p.setPen(QPen(QColor(SOFT), 1.6))
            if i:
                p.drawLine(x-5, 18, x+5, 28)
                p.drawLine(x-5, 28, x+5, 18)
            else:
                p.drawLine(x-6, 23, x+6, 23)
                if self._compact:
                    p.drawLine(x, 17, x, 29)

    def _position(self, index):
        return str(index+1) if self.view.four_cards else "左中右"[index]

    def _empty_cards(self, title, hint, tone):
        width = WIDTH + self._extra - 28
        self._box(14, 47, width, 90, "#172838", 10, "#30465a")
        self._text(26, 59, width-24, 32, title, 17, tone, True, CENTER, minimum=12)
        self._text(26, 92, width-24, 28, hint, 13, SOFT, align=CENTER, minimum=11)
        for index in range(len(self.view.slots)):
            x = 14 + CARD_STEP * index
            self._box(x, 145, 168, 71, "#141f2c", 9, "#293949")
            self._text(x+12, 152, 19, 22, self._position(index), 12, MUTED, True)
            self._box(x+74, 180, 20, 2, "#496273", 1)

    def _card(self, index, slot, best):
        x, y, w = 14 + CARD_STEP * index, 47, 168
        c = slot.stats
        reason = c.fit.reason if c else ""
        insufficient = reason in ("样本不足", "样本未知")
        grade = c.fit.grade if c else ""
        tone = GOLD if grade == "S" else BLUE if grade == "A" else SOFT
        border = tone if best else "#314254"
        marked = c and self.view.marked == c
        if marked or self._hover == CARD_ACTIONS[index]:
            border = TEAL
        bg = QLinearGradient(0, y, 0, y + 169)
        bg.setColorAt(0, ("#3e3320" if grade == "S" else "#1e3851") if best else "#1b293b")
        bg.setColorAt(1, "#141f2c")
        self._box(x, y, w, 169, bg, 10, border, 1.7 if best else 1)
        self._text(x+12, y+7, 19, 22, self._position(index), 12, MUTED, True)
        if not c:
            status = "未匹配" if slot.raw and not slot.name else "无数据" if slot.name else "未读到标题"
            if slot.raw or slot.name:
                self._text(x+8, y+44, w-16, 36, slot.name or slot.raw, 16, INK, True, CENTER,
                           minimum=11)
            else:
                for j in range(3):
                    self._box(x+70+j*12, y+60, 5, 5, "#577082", 2)
            self._text(x+8, y+82, w-16, 25, status, 14, MUTED, align=CENTER)
            return
        q = RARITY.get(c.quality, SOFT)
        self._text(x+36, y+7, 49, 22, "◆ " + c.quality, 11, q, True)
        if marked:
            self._text(x+82, y+7, 40, 22, "已标", 12, TEAL, True, RIGHT)
        elif best:
            self._text(x+82, y+7, 40, 22, "推荐", 12, tone, True, RIGHT)
        if grade:
            self._box(x+132, y+7, 25, 23, tone, 6)
            self._text(x+132, y+6, 25, 23, grade, 17, "#101b29", True, CENTER, True)
        self._text(x+11, y+31, 147, 26, c.name, 17, INK, True, minimum=11)
        hero = c.hero.win_rate is not None
        wr = c.hero.win_rate if hero else c.global_stats.win_rate
        label = "英雄胜率" if hero else "全局胜率"
        self._text(x+10, y+56, 95, 34, pct(wr), 25, MUTED if insufficient else tone if grade else INK,
                   True, digits=True, minimum=19)
        self._text(x+103, y+64, 54, 23, label, 11, SOFT, align=RIGHT)
        ref = f"#{c.reference.position}/{c.reference.total}" if c.reference.position else "无数据"
        self._text(x+11, y+91, 89, 21, games(c.hero.games if hero else c.global_stats.games),
                   12, SOFT, minimum=10)
        rank = (f"#{c.fit.position}/{c.fit.total}" if c.fit.position else reason) if hero else ref
        self._text(x+90, y+91, 67, 21, rank, 13, MUTED if insufficient else tone, True, RIGHT)
        self._line(x+11, y+118, x+157, "#344658")
        if not hero:
            self._text(x+11, y+121, 146, 21, "英雄适配  ·  无数据", 12, SOFT)
            self._text(x+11, y+141, 146, 20, "样本不足" if insufficient else "仅供参考  ·  不评级", 11, MUTED)
            return
        self._text(x+11, y+121, 96, 21, f"全局  {pct(c.global_stats.win_rate)}", 12, SOFT)
        self._text(x+100, y+121, 57, 21, ref, 12, SOFT, align=RIGHT)
        self._text(x+11, y+141, 146, 20, "全局  " + games(c.global_stats.games), 11, MUTED)

    def _item_name(self, key):
        return self.view.items.get(key, {}).get("name") or f"装备 {key}"

    def _champion(self):
        v, report = self.view, self.view.build
        extra = self._extra
        name = v.champion.get("name", "")
        self._icon("champion", v.champion.get("id", 0), 18, 234, 45, name or "?", True)
        self._text(75, 229, 157+extra, 27, name or "等待英雄", 17, INK, True, minimum=11)
        hint = report.direction if report and report.direction else v.detail_status
        self._text(75, 256, 157+extra, 20, f"出装方向  {hint}" if report and report.direction
                   else hint or "选人后自动同步", 12, TEAL if name else MUTED, minimum=10)
        self._text(416+extra, 231, 110, 19, "独立首件胜率最高", 12, SOFT, align=RIGHT)
        if report and report.first:
            item = report.first
            self._icon("item", item.item_id, 235+extra, 238, 34, self._item_name(item.item_id))
            self._text(279+extra, 230, 137, 21, self._item_name(item.item_id), 13, INK, True, minimum=10)
            self._text(279+extra, 253, 247, 22,
                       f"胜率 {pct(item.win_rate)}   出装 {pct(item.pick_rate)}   {games(item.games)}",
                       12, TEAL, align=RIGHT, minimum=10)
        else:
            self._text(292+extra, 252, 234, 24, "缺少首件顺序" if report else "暂无数据",
                       13, MUTED, align=RIGHT)

    def _synergy(self):
        v = self.view
        extra = self._extra
        if not self.link_h:
            return
        if not v.marked:
            self._box(14, 292, 520+extra, 32, "#162c38", 6)
            hint = ("标记已选海克斯    Ctrl + F1 / F2 / F3 / F4   对应第 1 至 4 张，或点上方卡片"
                    if v.four_cards else "标记已选海克斯    Ctrl + F1 / F2 / F3   对应左中右，或点上方卡片")
            self._text(24, 292, 500+extra, 32, hint, 12, TEAL)
            return
        self._box(14, 292, 520+extra, self.link_h - 6, "#142c37", 7)
        title_w = 378 + extra - len(self._link_tabs) * 36
        self._text(25, 294, title_w, 28, f"{v.marked.name}   ·   同局装备对照",
                   13, TEAL, True, minimum=10)
        self._text(416+extra, 294, 106, 28, "清除  Ctrl + F6", 11,
                   INK if self._hover == "13" else SOFT, align=RIGHT)
        if not v.links:
            message = v.kit_error or "缺少该英雄与此海克斯的单件统计，下方为英雄通用路线"
            self._text(25, 320, 495+extra, 27, message, 12, SOFT)
            return
        for key, rect, label, active in self._link_controls():
            fill = "#25524e" if active else "#365460" if key == self._hover else "#203c49"
            self._box(rect.x(), rect.y(), rect.width(), rect.height(), fill, 5)
            self._text(rect.x(), rect.y()-1, rect.width(), rect.height(), label,
                       11 if key.startswith("slot:") else 18, TEAL if active else SOFT, True, CENTER)
        # Use one set of column edges for the heading and the observation rows.
        games_x, with_x, without_x, delta_x = (extra*i//4 for i in (1, 2, 3, 4))
        self._text(25, 321, 158+games_x, 21, "出装位  /  装备", 11, SOFT)
        for x, width, label in ((183+games_x, 83, "搭配场次"), (269+with_x, 75, "搭配胜率"),
                                (347+without_x, 75, "对照胜率"), (425+delta_x, 98, "差值（百分点）")):
            self._text(x, 321, width, 21, label, 11, SOFT, align=RIGHT)
        self._line(25, 343, 523+extra, "#284754")
        for idx, obs in enumerate(self._link_rows):
            y = 344 + idx * 32
            name = self._item_name(obs.item_id)
            position = f"第{obs.slot}件" if obs.slot else "不限"
            self._text(25, y, 40, 31, position, 11, SOFT)
            self._icon("item", obs.item_id, 67, y+5, 21, name)
            self._text(95, y, 92+games_x, 31, name, 12, MUTED if obs.low_sample else INK, True, minimum=9)
            if obs.low_sample:
                self._text(190+games_x, y, 76, 16, games(obs.games), 11, MUTED, align=RIGHT)
                self._text(190+games_x, y+15, 76, 15, "样本不足", 10, MUTED, align=RIGHT)
            else:
                self._text(190+games_x, y, 76, 31, games(obs.games), 12, SOFT, align=RIGHT, minimum=10)
            self._text(269+with_x, y, 75, 31, pct(obs.win_rate), 15, MUTED if obs.low_sample else INK,
                       True, RIGHT, True, minimum=12)
            self._text(347+without_x, y, 75, 31, pct(obs.without_item_win_rate), 13,
                       MUTED if obs.low_sample else SOFT, align=RIGHT, digits=True)
            delta = obs.synergy_delta
            tone = MUTED if obs.low_sample or not delta else TEAL if delta > 0 else "#ffa195"
            self._text(425+delta_x, y, 98, 31, points(delta), 15, tone, True, RIGHT, True)
        note_y = 292 + self.link_h - 31
        slots = {r.slot for r in self._link_rows}
        if slots == {None}:
            control = "对照组整局没出该件"
        elif None in slots:
            control = "对照组该位没出该件，“不限”看整局"
        else:
            control = "对照组在该位没出该件"
        note = f"同英雄同海克斯，{control}。选取与购买先后未知。"
        self._text(25, note_y, 396+extra, 21, note, 11, SOFT, minimum=10)
        if self._link_pages > 1:
            self._text(452+extra, note_y, 44, 21, f"{self._link_page+1}/{self._link_pages}",
                       12, INK, align=CENTER, digits=True)

    def _builds(self):
        report = self.view.build
        self._synergy()
        self.p.save()
        self.p.translate(0, self.link_h)
        try:
            self._rows(report)
        finally:
            self.p.restore()

    def _rows(self, report):
        extra = self._extra
        self._line(15, 293, WIDTH + extra - 15)
        if not report or not (report.combos or report.singles):
            message = self.view.detail_status or ("暂无出装数据" if report else "等待选人或对局数据")
            self._text(16, 295, 516+extra, 33, message, 13, MUTED, align=CENTER)
            return
        y = 328
        if report.combos:
            triple = len(report.combos[0].item_ids) == 3
            step = extra // (3 if triple else 4)
            heading = "英雄通用  ·  前三件购买顺序" if triple else "英雄通用  ·  前四件购买顺序"
            self._text(18, 295, 350, 32, heading + "   /   胜率 Top 5", 13, INK, True)
            self._text(390+extra, 295, 135, 32, "组合胜率 / 场次", 12, SOFT, align=RIGHT)
            for n, combo in enumerate(report.combos, 1):
                self._box(14, y, 520+extra, self.row_h-3, "#193238" if n == 1 else "#182535", 6)
                self._text(16, y, 24, self.row_h-4, n, 13, TEAL, True, CENTER, True)
                for j, iid in enumerate(combo.item_ids):
                    if triple:
                        x, name = 42 + j * (131+step), self._item_name(iid)
                        self._icon("item", iid, x, y+8, 25, name)
                        self._text(x+31, y, 87+step//2, 41, name, 12, INK, True, minimum=9)
                        if j < 2:
                            self._text(x+114+step*2//3, y-1, 16, 41, "›", 19, MUTED, align=CENTER)
                        continue
                    x, name = 41 + j * (97+step), self._item_name(iid)
                    self._icon("item", iid, x + 35 + step//2, y+4, 24, name)
                    self._text(x, y+29, 94+step, 19, name, 11, INK, align=CENTER, minimum=9)
                self._text(429+extra, y+1, 94, 21, pct(combo.win_rate), 16, TEAL, True, RIGHT, True)
                when = f"约 {combo.minutes:.1f} 分" if combo.minutes else games(combo.games)
                self._text(428+extra, y+21, 95, 18, when, 11, SOFT, align=RIGHT)
                y += self.row_h
        else:
            games_x, rate_x = extra//3, extra*2//3
            self._text(18, 295, 197, 32, "热门成装  ·  单件", 13, INK, True)
            for x, label in ((218+games_x, "场次"), (324+rate_x, "胜率"), (435+extra, "出装率")):
                self._text(x, 295, 88, 32, label, 12, SOFT, align=RIGHT)
            for n, item in enumerate(report.singles, 1):
                self._box(14, y, 520+extra, 34, "#182535" if n % 2 else "#14202e", 6)
                self._text(17, y, 23, 33, n, 13, TEAL if n == 1 else MUTED, True, CENTER, True)
                name = self._item_name(item.item_id)
                self._icon("item", item.item_id, 45, y+4, 26, name)
                self._text(82, y, 140+games_x, 33, name, 13, INK, True, minimum=11)
                num = f"{item.games:,}" if item.games is not None else "—"
                self._text(220+games_x, y, 86, 33, num, 13, SOFT, align=RIGHT, digits=True)
                self._text(323+rate_x, y, 89, 33, pct(item.win_rate), 14, INK, True, RIGHT, True)
                self._text(434+extra, y-2, 89, 33, pct(item.pick_rate), 14, TEAL, True, RIGHT, True)
                if item.pick_rate is not None:
                    self._box(450+extra, y+27, 73, 2, "#2b414e", 1)
                    self._box(450+extra, y+27, 73 * item.pick_rate, 2, TEAL, 1)
                y += 37
        note = ("ARAMKit  ·  仅统计完成该顺序的对局，至少 400 场。未按海克斯筛选。"
                if report.combos and report.source == "ARAMKit" else report.note)
        if self.view.kit_error:
            note = self.view.kit_error + "  ·  " + note
        self._text(18, y-1, 512+extra, 24, note, 12, MUTED, minimum=10)

    def _footer(self):
        v = self.view
        y = self._design_height - 60
        self._line(15, y, WIDTH+self._extra-15)
        version = f"v{v.version}   ·   更新 {stamp(v.updated)}" if v.version else "暂无数据版本"
        self._text(18, y+2, 223, 23, version, 11, MUTED)
        state = "  ·  ".join(filter(None, (v.data_status, v.stats_status)))
        self._text(232, y+2, 296+self._extra, 23, state, 11, GOLD if v.data_status != "已同步" else SOFT,
                   align=RIGHT, minimum=10)
        if v.draft or v.other_queue:
            for x, key, label in ((17, "7", "刷新阵容"), (120, "8", "收起")):
                self._box(x, y+30, 27, 20, "#354555" if self._hover == key else "#233447", 4)
                self._text(x, y+29, 27, 20, "F" + key, 12, INK, True, CENTER, True)
                self._text(x+34, y+28, 58, 22, label, 12, SOFT)
            hint = "阵容按定位与历史数据估算  ·  不预测本局胜率"
            self._text(202, y+28, 326, 22, self._warning or hint, 11,
                       GOLD if self._warning else MUTED, align=RIGHT, minimum=10)
            return
        for j, label in enumerate(("识别", "英雄", "收起")):
            x, k = 17 + j * 77, str(j+6)
            self._box(x, y+30, 27, 20, "#354555" if self._hover == k else "#233447", 4)
            self._text(x, y+29, 27, 20, "F" + k, 12, INK, True, CENTER, True)
            self._text(x+34, y+28, 32, 22, label, 12, SOFT)
        warning = self._warning
        if self._four_requested and 14 not in self._bound:
            warning = ("Ctrl+F4 已被占用，可点第 4 张卡片  " + warning).strip()
        hint = warning or ("预览模式 · 不连接游戏" if v.preview else "Shift + F6 切换卡数  ·  英雄样本 ≥ 400 场")
        self._text(242, y+28, 286+self._extra, 22, hint, 11, GOLD if warning else MUTED, align=RIGHT)

    def paintEvent(self, event):
        painter = QPainter(self)
        self.p = painter
        try:
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            painter.scale(self._scale, self._scale)
            self._box(1, 1, WIDTH+self._extra-2, self._design_height-2, "#fa0e1825", 14, "#3b5165")
            self._header()
            if self._compact:
                return
            if self.view.other_queue:
                self._text(16, 49, 516, 48, "仅在海克斯大乱斗选人时显示阵容分析", 14, MUTED, align=CENTER)
            elif self.view.draft:
                if self.draft_panel.builds:
                    painter.save()
                    painter.translate(0, -179)
                    self._champion()
                    self._rows(self.view.build)
                    painter.restore()
                else:
                    self.draft_panel.draw(self)
            else:
                notice = scan_notice(self.view)
                if notice:
                    self._empty_cards(*notice)
                else:
                    best = best_slot(s.stats for s in self.view.slots)
                    for i, slot in enumerate(self.view.slots):
                        self._card(i, slot, i == best)
                self._champion()
                self._builds()
            self._footer()
        finally:
            painter.end()
            self.p = None
