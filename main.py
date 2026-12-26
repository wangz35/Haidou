"""海斗助手 Windows entry point and non-blocking Qt coordination."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path
import sys
import time

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from aramkit import KitStore, item_catalog
from augment_ranker import analyze_augments
from build_analyzer import analyze_builds
from data_fetcher import APP_DIR, ERRORS, DataFetcher, Refresh, Snapshot
from draft_analyzer import MAYHEM, analyze_draft
from draft_screen import DraftScreen
from language_store import LanguageStore, TaiwanNames
from lcu_bridge import GameState, LcuBridge
from ocr_engine import CardRead, OCREngine, ScanResult
from overlay import Overlay, Slot, View


LOG = logging.getLogger("haidou")
SCAN_MS = 750
REST_MS = 120
RECENT_SECONDS = 12


def draft_example() -> GameState:
    """Only champion IDs from the example lobby. No account data or disabled picks."""
    return GameState("ChampSelect", 157, "Preview", "选人预览",
                     team=(110, 157, 223, 25, 101), local_index=1,
                     bench=(711, 420, 72, 11, 799, 91), queue_id=MAYHEM)


def next_delay(elapsed_ms: int) -> int:
    """Schedule from completion. No missed timer events are replayed."""
    return max(REST_MS, SCAN_MS - elapsed_ms)


def example_slots(cards: dict, pin: int | None = None, count: int = 3) -> ScanResult:
    """Show actual entries from one quality in preview, without implying OCR ran."""
    groups = [[c for c in cards.values() if c.quality == quality]
              for quality in ("黄金", "白银", "棱彩")]
    selected = next((c for c in cards.values() if c.hero.augment_id == pin), None)
    group = max(groups, key=lambda g: (
        selected in g,
        len({c.fit.grade for c in g if c.fit.grade}) + any(c.fit.reason == "样本不足" for c in g),
        len(g),
    ))
    remaining = sorted(group, key=lambda c: (c.fit.position or 999, c.name))
    result = []
    # Put the marked example last in a four-card preview to exercise that slot.
    grades = ("A", "S", "样本不足") if count == 3 else ("A", None, "样本不足", "S")
    for grade in grades:
        match = selected if grade == "S" else None
        if not match and grade:
            match = next((c for c in remaining if c != selected and grade in (c.fit.grade, c.fit.reason)), None)
        if not match and remaining:
            match = next((c for c in remaining if c != selected), None)
        if match:
            remaining.remove(match)
        result.append(CardRead(match.name, match.name) if match else CardRead())
    return ScanResult(True, tuple(result), "四卡示例" if count == 4 else "同品质示例")


def image_scan(engine, filename: Path, names: tuple, force: bool) -> ScanResult:
    import cv2
    import numpy as np
    frame = cv2.imdecode(np.frombuffer(filename.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
    return engine.scan_frame(frame, names, force=force)


class Controller(QObject):
    # Background jobs never touch QWidget or mutate application state directly.
    done = Signal(str, object, object, object)

    def __init__(self, window: Overlay, fetcher: DataFetcher, bridge: LcuBridge, engine: OCREngine,
                 *, offline=False, preview=None, image=None, preview_pin=None, preview_draft=False,
                 draft_image=None):
        super().__init__()
        self.win, self.fetcher, self.bridge, self.engine = window, fetcher, bridge, engine
        # The user owns the layout. Screenshots, OCR success counts and game
        # phase changes are never allowed to switch the number of slots.
        initial = engine.card_count
        if initial not in (3, 4):
            initial = 3 if preview or preview_draft or draft_image else window.saved_card_count()
        self.default_slots = self.engine.card_count = initial
        self.offline, self.preview, self.image = offline, preview, image
        self.draft_screen = DraftScreen(window.cache)
        self.draft_image = draft_image
        self.preview_draft = preview_draft or bool(draft_image)
        self.reveal_draft = False
        if self.preview_draft:
            self.preview, self.offline = True, True
        self.view = View(preview=bool(self.preview))
        self.languages = LanguageStore(window.cache)
        self.aliases_loaded = False
        self.live_names = {}
        self.kit = KitStore(window.cache)
        self.kit_index = self.kit_detail = None
        self.roster_stats = {}
        self.draft_attempted = set()
        self.next_draft_try = 0.0
        self.kit_status = ""
        self.fallback_status = ""
        self.next_kit_try = 0.0
        self.preview_pin = preview_pin
        self.pin = None
        self.last_visible = None
        self.snapshot: Snapshot | None = None
        self.state = GameState(message="等待客户端")
        self.detail = None
        self.cards = {}
        self.reads = ScanResult.empty(self.default_slots)
        self.epoch = 0
        self.busy = set()
        self.closed = False
        self.manual_pending = False
        self.started = 0.0
        self.next_detail_try = 0.0
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="data")
        self.icon_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="icon")
        self.ocr_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ocr")
        self.done.connect(self._completed, Qt.ConnectionType.QueuedConnection)
        self.poll_timer = QTimer(self, interval=2000)
        self.poll_timer.timeout.connect(self.poll)
        self.sync_timer = QTimer(self, interval=30 * 60 * 1000)
        self.sync_timer.timeout.connect(self.refresh)
        self.scan_timer = QTimer(self, singleShot=True)
        self.scan_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.scan_timer.timeout.connect(self.scan)
        window.recognize.connect(self.manual_scan)
        window.refresh_hero.connect(self.force_poll)
        window.pin_card.connect(self.mark)
        window.choose_cards.connect(self.set_card_count)

    def start(self):
        cached = self.fetcher.load()
        if self.draft_image:
            self.state = GameState("ClientOpen", message="识别选人截图")
        elif self.preview_draft:
            self.state = draft_example()
        elif self.preview:
            self.state = GameState("Preview", self.preview, "", "本地预览")
        message = "离线缓存" if self.offline else "缓存 · 检查更新"
        if not cached:
            message = "离线 · 无缓存" if self.offline else "首次同步中"
        missing = cached and not any(r.num_games is not None for r in cached.stats.values())
        self._snapshot(Refresh(cached, message, "全局场次未提供" if missing else ""))
        if self.draft_image:
            def read_image():
                return (self.draft_screen.read_file(self.draft_image, self.live_names)
                        or GameState("ClientOpen", message="没有识别到选人画面"))
            self._job("draft-image", read_image, self._polled)
        if not self.offline:
            self.refresh()
            self.sync_timer.start()
        if not self.preview:
            self.poll_timer.start()
            self.poll()

    def _job(self, key, work, callback, *, ocr=False):
        if self.closed or key in self.busy:
            return
        self.busy.add(key)

        def run():
            error, result = None, None
            try:
                result = work()
            except Exception as exc:
                LOG.exception("任务失败 %s", key)
                error = exc
            if not self.closed:
                self.done.emit(key, callback, result, error)

        pool = self.icon_pool if key.startswith("icon-") else self.pool
        (self.ocr_pool if ocr else pool).submit(run)

    def _completed(self, key, callback, result, error):
        self.busy.discard(key)
        if not self.closed:
            callback(result, error)

    def refresh(self):
        old = self.snapshot
        def finished(result, error):
            self._snapshot(result if not error else Refresh(
                old, "aramgg 不可用 · 旧缓存" if old else "aramgg 不可用 · 无缓存"))
            snap = self.snapshot
            if snap:
                if not self.aliases_loaded:
                    self._job(f"tw-{snap.version}", lambda: self.languages.refresh(snap),
                              lambda names, err: self._updated_language(snap, names, err))
                self._job("kit-index", lambda: self.kit.refresh(snap),
                          lambda index, err: self._updated_kit(snap, index, err))
        self._job("snapshot", lambda: self.fetcher.refresh(old), finished)

    def _set_names(self, snap: Snapshot | None, names: TaiwanNames | None):
        # Regional aliases are input-only. The overlay uses the main snapshot.
        self.aliases_loaded = names is not None and snap is not None
        self.engine.set_aliases(names.ocr_aliases(snap) if names and snap else {})
        self.live_names = snap.champions if snap else {}
        if names and snap:
            self.live_names = {
                cid: {**row, "name_tw": names.champions[cid]["name"],
                      "title_tw": names.champions[cid]["title"]}
                for cid, row in snap.champions.items()
            }

    def _updated_language(self, snap, names, error):
        if (error or not names or not self.snapshot
                or (snap.version, snap.patch) != (self.snapshot.version, self.snapshot.patch)):
            return
        self._set_names(self.snapshot, names)

    def _updated_kit(self, snap, index, error):
        if not self.snapshot or snap.version != self.snapshot.version:
            return
        self.kit_status = ("旧缓存" if self.kit_index else "不可用") if error else ""
        if index and (not self.kit_index or self.kit_index.data_path != index.data_path):
            self.kit_index = index
            self._reset_roster()
            self.kit_detail = None
            self.view.kit_error = ""
            self._analyze()
        if self.kit_index and not self.kit_detail:
            self._load_kit_detail()
        self._refresh_roster()
        self.render()

    def _reset_roster(self):
        self.roster_stats = self.kit.load_champions(self.kit_index) if self.kit_index else {}
        self.draft_attempted.clear()
        self.next_draft_try = 0.0

    def _refresh_roster(self):
        index, snap = self.kit_index, self.snapshot
        if self.offline or not index or not snap:
            return

        def loaded(rows, error):
            if index is not self.kit_index or not rows or error:
                return
            for cid, row in rows.items():
                if "damageToChampions" not in self.roster_stats.get(cid, {}):
                    self.roster_stats[cid] = row
            if self.state.champion_id:
                self._merge_stats(self.state.champion_id, self.kit_detail)
            self.render()
        self._job("roster-" + index.data_path, lambda: self.kit.refresh_champions(index, snap), loaded)

    def _merge_stats(self, cid, detail):
        base = self.roster_stats.get(cid, {})
        hero = (detail or {}).get("champion") or {}
        stats = hero.get("stats") or {}
        if (base and hero.get("id") == cid and "damageToChampions" in stats
                and all(base.get(k, value) == value for k, value in stats.items())):
            self.roster_stats[cid] = {**base, **stats}

    def _fill_draft_stats(self):
        # New snapshots may initially have only ranking rows. Fetch static hero
        # details serially, with the same spacing as prefetch and no player data.
        index, state = self.kit_index, self.state
        if (not index or state.phase != "ChampSelect" or state.queue_id != MAYHEM
                or time.monotonic() < self.next_draft_try or "draft-detail" in self.busy):
            return
        for cid in (*state.team, *state.bench):
            if cid == state.champion_id and not self.kit_detail:
                continue  # The build loader is already responsible for this hero.
            if (cid in self.roster_stats and cid not in self.draft_attempted
                    and "damageToChampions" not in self.roster_stats[cid]):
                break
        else:
            return
        self.draft_attempted.add(cid)
        self.next_draft_try = time.monotonic() + (0 if self.offline else 2.5)

        def loaded(detail, error):
            if index is not self.kit_index:
                return
            if error:
                self.draft_attempted.discard(cid)
                self.next_draft_try = time.monotonic() + 60
            elif detail:
                self._merge_stats(cid, detail)
                self.render()
        self._job("draft-detail", lambda: self.kit.detail(
            index, cid, offline=self.offline, need_stats=True), loaded)

    def _load_kit_detail(self):
        cid, index = self.state.champion_id, self.kit_index
        if not cid or not index or not self.snapshot or cid not in self.snapshot.champions:
            return

        def loaded(detail, error):
            if self.kit_index is not index or cid != self.state.champion_id:
                self._load_kit_detail()
                return
            self.kit_detail = detail
            self._merge_stats(cid, detail)
            self.next_kit_try = time.monotonic() + 60
            self.view.kit_error = "" if detail else ("路线下载失败" if error else "无路线缓存")
            self._analyze()
            self._icons()
            self.render()

        self._job("kit-detail", lambda: self.kit.detail(index, cid, offline=self.offline), loaded)

    def _snapshot(self, result):
        previous = self.snapshot
        self.snapshot = snap = result.snapshot
        v = self.view
        v.data_status, self.fallback_status = result.data_status, result.stats_status
        if not self.offline:
            self.sync_timer.setInterval(30 * 60 * 1000 if result.data_status == "已同步" else 60_000)
        if snap:
            v.version, v.updated, v.items = snap.version, snap.updated, item_catalog(snap)
        if not previous or not snap or previous.version != snap.version:
            self._set_names(snap, self.languages.load(snap) if snap else None)
            self.kit_index = self.kit.load(snap) if snap else None
            self._reset_roster()
            self.kit_status = "" if self.kit_index else "未缓存" if self.offline else "同步中"
            self._change_hero()
        else:
            self._analyze()
            self.render()

    def poll(self):
        index = self.live_names

        def detect():
            state = self.bridge.poll(index)
            if state.phase == "Disconnected":
                return self.draft_screen.fallback(state, index)
            return state
        self._job("poll", detect, self._polled)

    def force_poll(self):
        if self.preview:
            self._change_hero()
        else:
            self.next_detail_try = 0
            self.next_kit_try = 0
            self.reveal_draft = True
            self.poll()

    def _polled(self, state, error):
        if error:
            state = GameState(message="截图识别失败" if self.draft_image else "客户端连接失败")
        old, self.state = self.state, state
        if (old.phase == "ChampSelect") != (state.phase == "ChampSelect"):
            self.poll_timer.setInterval(1000 if state.phase == "ChampSelect" else 2000)
        self.view.phase = state.message
        if state.champion_id != old.champion_id:
            self._change_hero()
        elif old.in_game != state.in_game:
            self._reset_scan()
        elif not self.detail and time.monotonic() >= self.next_detail_try:
            self._load_detail()
        if not self.offline and not self.kit_detail and time.monotonic() >= self.next_kit_try:
            self._load_kit_detail()
        self._fill_draft_stats()
        if state.phase == "ChampSelect" and (state.team, state.bench) != (old.team, old.bench):
            self._icons()
        self.render()
        if self.reveal_draft:
            self.reveal_draft = False
            if self.view.draft:
                self.win.reveal_draft()

    def _reset_scan(self):
        self.epoch += 1
        self.manual_pending = False
        self.scan_timer.stop()
        self.pin, self.last_visible = None, None
        self.reads = ScanResult.empty(self.default_slots, "等待海克斯选择" if self.state.in_game else "等待对局")
        if self.state.in_game:
            self.scan_timer.start(0)

    def _change_hero(self):
        self._reset_scan()
        self.detail, self.kit_detail, self.view.build = None, None, None
        self.view.kit_error = ""
        self.view.phase = self.state.message
        self.view.detail_status = ""
        self.view.champion = {}
        self._analyze()
        self._load_detail()
        self._load_kit_detail()
        self.render()

    def _load_detail(self):
        snap, cid = self.snapshot, self.state.champion_id
        if not snap or not cid:
            if not snap:
                self.view.detail_status = "等待数据快照"
            return
        if cid not in snap.champions:
            self.view.detail_status = f"当前版本无英雄 #{cid} 的数据"
            return
        self.view.champion = snap.champions[cid]
        self.view.detail_status = "正在加载出装"
        # Ignore stale responses after rerolls or data-version switches.
        def loaded(detail, error):
            if (self.state.champion_id != cid or not self.snapshot
                    or self.snapshot.version != snap.version):
                self._load_detail()
                return
            self.detail = detail
            self.next_detail_try = time.monotonic() + 60
            if not detail:
                self.view.detail_status = ("aramgg 英雄详情不可用 · 无缓存" if error
                                           else "未缓存该英雄的详情")
            else:
                self.view.detail_status = ""
            self._analyze()
            if self.preview and not self.preview_draft:
                self.manual_scan(force=False)
            self._icons()
            self.render()

        self._job("detail", lambda: self.fetcher.detail(snap, cid, offline=self.offline), loaded)

    def _icons(self):
        if self.offline or not self.snapshot:
            return
        report = self.view.build
        ids = set()
        if report:
            if report.first:
                ids.add(report.first.item_id)
            ids.update(item.item_id for item in report.singles)
            ids.update(i for combo in report.combos for i in combo.item_ids)
            ids.update(item.item_id for item in report.synergies.get(self.pin, ()))
        visible = {self.state.champion_id}
        if self.state.phase == "ChampSelect" and self.state.queue_id in (None, MAYHEM):
            visible.update(self.state.team)
            visible.update(self.state.bench)
        wanted = [("champion", self.snapshot.champions[i]) for i in visible if i in self.snapshot.champions]
        wanted.extend(("item", self.snapshot.items[i]) for i in ids if i in self.snapshot.items)
        for kind, row in wanted:
            if self.fetcher.icon(kind, row["id"]).is_file():
                continue
            self._job(f"icon-{kind}-{row['id']}", lambda k=kind, r=row: self.fetcher.ensure_icon(k, r),
                      lambda result, err: self.win.update())

    def _analyze(self):
        snap = self.snapshot
        ratings = self.kit_index.ratings if self.kit_index else None
        self.cards = analyze_augments(snap, self.detail, kit_ratings=ratings) if snap else {}
        if snap and (self.detail or self.kit_detail):
            detail = self.detail or {"championId": self.state.champion_id}
            self.view.build = analyze_builds({**detail, "gamePatch": snap.patch},
                                             self.view.items, kit=self.kit_detail)
        else:
            self.view.build = None

    def mark(self, slot: int):
        """The player identifies the chosen augment. No input is sent to the game."""
        if slot == -1:
            self.pin = None
        elif 0 <= slot < len(self.view.slots) and self.view.slots[slot].stats:
            if self.last_visible is not None and time.monotonic() - self.last_visible > RECENT_SECONDS:
                return
            self.pin = self.view.slots[slot].stats.hero.augment_id
            self._icons()
        self.render()

    def set_card_count(self, count):
        if count not in (3, 4) or self.state.phase == "ChampSelect" or self.preview_draft:
            return
        self.win.remember_card_count(count)
        if count == self.default_slots:
            return
        # Invalidate an in-flight read before changing any slot or timer. Keep
        # the chosen augment by ID, but never carry over OCR by screen index.
        self.epoch += 1
        self.scan_timer.stop()
        self.default_slots = self.engine.card_count = count
        self.last_visible = None
        self.reads = ScanResult.empty(count, "等待海克斯选择" if self.state.in_game else "等待对局")
        self.render()
        if self.preview and not self.image:
            self.reads = example_slots(self.cards, self.pin, count)
            self.render()
        elif self.state.in_game or self.image:
            if "ocr" in self.busy:
                self.manual_pending = True
            else:
                self.scan()

    def manual_scan(self, force=True):
        if self.state.phase == "ChampSelect":
            return
        if self.preview and not self.image:
            self.reads = example_slots(self.cards, self.preview_pin, self.default_slots)
            self.pin = self.preview_pin
            self.render()
            return
        if "ocr" in self.busy:
            self.manual_pending = True
            return
        self.scan(force)

    def scan(self, force=False):
        if self.closed or "ocr" in self.busy or not (self.state.in_game or force or self.image):
            return
        self.scan_timer.stop()
        names = tuple(self.cards)
        epoch = self.epoch
        self.started = time.monotonic()
        if self.image:
            work = lambda: image_scan(self.engine, self.image, names, force)
        else:
            work = lambda: self.engine.scan(names, force=force)

        def finished(result, error):
            if epoch == self.epoch:
                if error or not result:
                    result = ScanResult.empty(self.default_slots, "OCR 失败，请检查配置")
                elif len(result.slots) != self.default_slots:
                    result = ScanResult.empty(self.default_slots, "未检测到选项 · F6 重试")
                if (not result.visible and result.status == "等待海克斯选择" and self.last_visible is not None
                        and time.monotonic() - self.last_visible <= RECENT_SECONDS and not force):
                    self.reads = ScanResult(False, self.reads.slots, "上一轮 · 可标记")
                else:
                    self.reads = result
                    can_mark = result.visible and any(card.name for card in result.slots)
                    self.last_visible = time.monotonic() if can_mark else None
                self.render()
            if self.manual_pending:
                self.manual_pending = False
                self.manual_scan()
            elif self.state.in_game:
                elapsed = int((time.monotonic() - self.started) * 1000)
                self.scan_timer.start(next_delay(elapsed))

        self._job("ocr", work, finished, ocr=True)

    def render(self):
        self.view.draft = analyze_draft(self.state, self.snapshot, self.roster_stats)
        self.view.other_queue = (self.state.phase == "ChampSelect"
                                 and self.state.queue_id not in (None, MAYHEM))
        if self.kit_index:
            self.view.stats_status = f"ARAMKit {self.kit_index.day} {self.kit_status}".strip()
        else:
            self.view.stats_status = f"ARAMKit {self.kit_status}  {self.fallback_status}".strip()
        if self.view.draft and not self.roster_stats:
            self.view.stats_status = "英雄榜暂缺 · aramgg 参考"
        self.view.marked = next((c for c in self.cards.values() if c.hero.augment_id == self.pin), None)
        self.view.scan = self.reads.status
        if self.state.phase == "Disconnected" and not self.preview and not self.reads.visible:
            self.view.scan = "选人请保持客户端在前台"
        elif self.state.phase == "ClientOpen":
            self.view.scan = "离线预览" if self.draft_image else "F7 刷新"
        self.view.slots = tuple(Slot(c.raw, c.name, self.cards.get(c.name)) for c in self.reads.slots)
        self.win.present(self.view)

    def stop(self):
        self.closed = True
        for timer in (self.scan_timer, self.poll_timer, self.sync_timer):
            timer.stop()
        for pool in (self.pool, self.icon_pool, self.ocr_pool):
            pool.shutdown(wait=False, cancel_futures=True)
        self.bridge.close()


def arguments(argv=None):
    parser = argparse.ArgumentParser(description="海斗助手 · 海克斯大乱斗")
    parser.add_argument("--lockfile", type=Path, help="手动指定 LeagueClient 的 lockfile")
    parser.add_argument("--roi", type=Path, default=APP_DIR / "roi.json",
                        help="三卡或四卡标题区域 JSON")
    parser.add_argument("--cards", type=int, choices=(3, 4),
                        help="指定启动时使用三卡或四卡，未指定时读取上次手动选择，初次默认三卡")
    parser.add_argument("--image", type=Path, help="仅预览，读取本地游戏客户区截图")
    parser.add_argument("--preview", type=int, metavar="ID", help="按英雄 ID 预览，不连接 LCU 或注册热键")
    parser.add_argument("--preview-draft", action="store_true", help="离线预览亚索选人阵容与备选英雄")
    parser.add_argument("--draft-image", type=Path, help="离线识别完整选人客户区截图，不连接游戏")
    parser.add_argument("--pin", type=int, metavar="ID", help="在示例预览中标记指定海克斯 ID")
    parser.add_argument("--save-preview", type=Path, metavar="PNG", help="仅渲染预览到 PNG 后退出")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="禁用全部公网请求")
    mode.add_argument("--sync", action="store_true", help="预缓存所有英雄、英雄头像和常用装备图标后退出")
    args = parser.parse_args(argv)
    if args.draft_image:
        if args.preview_draft or not args.draft_image.is_file():
            parser.error("--draft-image 需要存在的选人截图，不能和 --preview-draft 一起使用")
        args.preview_draft = True
    if args.preview_draft:
        if args.preview is not None or args.sync or args.image or args.pin is not None or args.cards:
            parser.error("选人预览请单独使用，可附加 --save-preview")
        args.preview, args.offline = (True if args.draft_image else draft_example().champion_id), True
    if args.image and (not args.preview or not args.image.is_file()):
        parser.error("--image 要求存在的图片和 --preview ID")
    if args.save_preview and not args.preview:
        parser.error("--save-preview 仅限 --preview ID")
    if args.pin is not None and (not args.preview or args.image or args.pin <= 0):
        parser.error("--pin 仅限英雄示例预览")
    if args.preview is not None and (args.preview <= 0 or args.sync):
        parser.error("--preview 需要正整数英雄 ID，不能和 --sync 同用")
    return args


def main(argv=None):
    args = arguments(argv)
    logging.basicConfig(level=logging.WARNING)
    fetcher = DataFetcher()
    if args.sync:
        refresh = fetcher.refresh()
        snap = refresh.snapshot
        print(refresh.data_status, refresh.stats_status)
        if not snap or refresh.data_status != "已同步":
            return 1
        try:
            names = LanguageStore(fetcher.root).refresh(snap)
            print(f"识别别名 · {len(names.champions)} 位英雄 · {len(names.augments)} 个海克斯")
        except ERRORS as exc:
            LOG.warning("台服译名更新失败 %s", exc)
        total, icons = fetcher.prefetch(snap)
        print(f"v{snap.version} · {total}/{len(snap.champions)} 英雄 · {len(snap.augments)} 海克斯"
              f" · {len(snap.items)} 件装备 · 缓存图标 {icons}")
        store = KitStore(fetcher.root)
        try:
            index = store.refresh(snap)
            done = store.prefetch(index, snap, need_stats=True)
            store.refresh_champions(index, snap)
            print(f"ARAMKit {index.day} · {len(index.ratings)} 条全局统计 · {done} 份英雄出装")
        except ERRORS as exc:
            LOG.warning("ARAMKit 更新失败 %s", exc)
            return 1
        return int(total != len(snap.champions) or done != total)
    app = QApplication([sys.argv[0]])
    app.setApplicationName("海斗助手")
    try:
        engine = OCREngine(args.roi, card_count=args.cards)
    except (ValueError, OSError) as exc:
        message = f"OCR 配置错误\n{exc}"
        if sys.stderr:
            print(message, file=sys.stderr)
        elif not args.save_preview:
            QMessageBox.warning(None, "海斗助手", message)
        return 2
    window = Overlay(fetcher.root, preview=bool(args.preview))
    controller = Controller(window, fetcher, LcuBridge(args.lockfile), engine,
                            offline=args.offline, preview=args.preview, image=args.image, preview_pin=args.pin,
                            preview_draft=args.preview_draft, draft_image=args.draft_image)
    app.aboutToQuit.connect(controller.stop)
    if args.save_preview:
        def save():
            if controller.busy:
                QTimer.singleShot(50, save)
                return
            ok = window.grab().save(str(args.save_preview), "PNG")
            ready = controller.view.draft if args.preview_draft else controller.detail
            app.exit(0 if ok and ready and "失败" not in controller.view.scan else 1)
        QTimer.singleShot(0, save)
    else:
        window.show()
        window.setup_windows()
    controller.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
