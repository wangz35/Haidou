"""Champion-select view. All interactions below operate on the local snapshot."""

from __future__ import annotations

from PySide6.QtCore import Qt

from draft_analyzer import Draft, ROLES
from build_analyzer import MIN_GAMES

TEAL = "#63e3cf"
GOLD = "#ffd47b"
BLUE = "#82baff"
INK = "#f2f6fb"
SOFT = "#afc1d0"
MUTED = "#90a4b9"
RIGHT = Qt.AlignmentFlag.AlignRight
CENTER = Qt.AlignmentFlag.AlignHCenter
GRID_Y = 521
ROW_H = 48
PAGE = 10


def wr(h):
    return f"{h.wr:.2%}" if h and h.wr is not None else "—"


def samples(h):
    if not h or h.games is None:
        return "场次未知"
    return f"{h.games:,} 场" if h.games >= MIN_GAMES else f"{h.games} 场 · 样本不足"


def role_count(n):
    return str(n) if n is not None else "—"


class DraftPanel:
    def __init__(self):
        self.data: Draft | None = None
        self.full = False
        self.page = 0
        self.trial = None
        self.builds = False

    def sync(self, draft):
        if not draft or not self.data:
            self.full = self.builds = False
            self.page = 0
            self.trial = None
        elif self.data.signature != draft.signature:
            self.trial = None
        if draft and self.trial not in draft.swaps:
            self.trial = None
        self.data = draft
        self.page = min(self.page, self.pages - 1)

    @property
    def pages(self):
        return max(1, (len(self.data.rankings) + PAGE - 1) // PAGE) if self.data else 1

    @property
    def shown(self):
        if self.full:
            return self.data.rankings[self.page*PAGE:(self.page+1)*PAGE]
        return self.data.bench

    @property
    def height(self):
        rows = 5 if self.full else max(1, (len(self.data.bench)+1)//2)
        return GRID_Y + ROW_H * rows + 67

    def hit(self, x, y):
        if 483 <= y < 516:
            if 14 <= x < 124:
                return "draft-bench"
            if 125 <= x < 241:
                return "draft-all"
            if self.full and self.pages > 1:
                if 423 <= x < 452:
                    return "draft-prev"
                if 501 <= x < 533:
                    return "draft-next"
        if not self.full and y >= GRID_Y and (y - GRID_Y) % ROW_H < ROW_H-4:
            col = 0 if 14 <= x < 270 else 1 if 278 <= x < 534 else -1
            idx = 2 * int((y - GRID_Y) // ROW_H) + col
            if col >= 0 and 0 <= idx < len(self.shown) and self.shown[idx].id in self.data.swaps:
                return f"draft-try-{self.shown[idx].id}"
        return ""

    def action(self, key):
        if key == "draft-builds":
            self.builds = not self.builds
        elif key in ("draft-bench", "draft-all"):
            self.full, self.page, self.trial = key == "draft-all", 0, None
        elif key in ("draft-prev", "draft-next"):
            self.page = (self.page + (1 if key == "draft-next" else -1)) % self.pages
        elif key.startswith("draft-try-"):
            cid = int(key.rsplit("-", 1)[1])
            if cid in self.data.swaps:
                self.trial = None if self.trial == cid else cid

    def draw(self, w):
        self._hero(w)
        self._team(w)
        self._analysis(w)
        self._choices(w)

    def _hero(self, w):
        d, h = self.data, self.data.me
        w._box(14, 47, 520, 74, "#18303b", 9, "#30545b")
        if not h:
            w._text(30, 50, 480, 40, "等待分配英雄", 18, INK, True)
            w._text(30, 88, 480, 24, "匹配到本人位置后显示英雄总体胜率", 12, SOFT)
            return
        w._icon("champion", h.id, 26, 58, 51, h.name, True)
        w._text(90, 55, 167, 30, h.name, 19, INK, True, minimum=12)
        tag = "我的预选" if d.local in d.intents else "我的英雄"
        w._text(90, 85, 184, 24, f"{tag}  ·  {h.role}", 12, SOFT, minimum=10)
        w._text(266, 55, 95, 22, "全英雄排名", 11, SOFT, align=RIGHT)
        pos = f"#{h.rank} / {len(d.rankings)}" if h.rank else "—"
        w._text(260, 78, 101, 29, pos, 17, GOLD, True, RIGHT, True)
        w._text(375, 52, 143, 20, "总体胜率", 11, SOFT, align=RIGHT)
        w._text(375, 68, 143, 29, wr(h), 23, TEAL if h.eligible else SOFT, True, RIGHT, True)
        w._text(370, 96, 148, 20, samples(h), 11, SOFT, align=RIGHT)

    def _analysis(self, w):
        d = self.data
        trial = d.swaps.get(self.trial)
        a = trial.after if trial else d.composition
        w._box(14, 130, 520, 139, "#152535", 9, "#2d4254")
        title = f"试换 · {trial.hero.name}" if trial else "阵容分析" + (" · 含预选" if d.intents else "")
        w._text(25, 135, 177, 25, title, 14, TEAL if trial else INK, True, minimum=10)
        if not a:
            w._text(25, 171, 495, 35, f"已识别 {d.known}/5 个英雄，等待完整阵容", 15, GOLD, True)
            w._text(25, 211, 490, 25, "空位或未知英雄不会算作阵容短板。", 12, SOFT)
            return
        cells = (("主坦", a.tanks), ("射手", a.carries), ("控场", a.control), ("保护", a.protection))
        for j, (label, n) in enumerate(cells):
            w._text(193+j*82, 135, 79, 25, f"{label}  {role_count(n)}",
                    12, GOLD if n == 0 else SOFT, True, RIGHT)
        if a.damage:
            left = 26
            for i, (label, color) in enumerate((("物理", "#ffa578"), ("魔法", BLUE), ("真实", "#cbd7df"))):
                right = round(26 + 496 * sum(a.damage[:i+1]))
                if right > left:
                    w._box(left, 167, max(1, right-left-1), 5, color, 2)
                left = right
                w._text(26 + i*107, 176, 104, 21, f"{label}  {a.damage[i]:.1%}", 12, color, True)
            w._text(340, 176, 182, 21, "按英雄场均伤害估算", 11, MUTED, align=RIGHT)
        else:
            w._text(26, 165, 496, 32, "伤害明细不足，仅分析已知定位和指标", 12, MUTED)
        w._line(26, 201, 521)
        w._text(26, 205, 493, 29, a.summary, 14, GOLD if a.needs else TEAL, True, minimum=11)
        if trial:
            changes = []
            if trial.helps:
                changes.append("补" + "、".join(trial.helps))
            if trial.costs:
                changes.append("留意" + "、".join(trial.costs) + "缺口")
            text = "试换效果  ·  " + ("，".join(changes) or "主要短板不变") + "    再点取消"
            if not a.complete or not d.composition.complete:
                text = "部分数据不足，仅预览已知指标    再点取消"
        elif not d.confirmed:
            text = "队列未确认，仅供海克斯大乱斗参考"
        elif d.intents:
            text = "含预选英雄，实际阵容可能变化"
        elif d.suggestion:
            pick = d.suggestion
            text = f"想补{pick.helps[0]}可看{pick.hero.name}"
            if a.damage and pick.after.damage:
                text += f"    换下{d.me.name}后物理占比 {a.damage[0]:.1%} → {pick.after.damage[0]:.1%}"
        elif not d.bench:
            text = "暂无备选英雄，等待客户端更新"
        elif d.local is None or not d.swaps:
            text = "未确认本人位置，暂不比较换人效果"
        elif not a.complete or any(not s.after.complete for s in d.swaps.values()):
            text = "部分指标不足，仅显示可核实的阵容信息"
        elif a.needs:
            text = "暂未找到能补位且不新增短板的达标备选"
        else:
            text = "按熟练度选择，点下方备选可比较换人效果"
        w._text(26, 233, 493, 27, text, 12, SOFT, minimum=10)

    def _team(self, w):
        d = self.data
        w._text(19, 274, 135, 28, f"我方英雄   {d.known}/5", 13, INK, True)
        w._text(165, 274, 116, 28, "定位", 12, MUTED)
        for x, width, label in ((267, 71, "胜率"), (340, 115, "样本场次"), (456, 65, "总排名")):
            w._text(x, 274, width, 28, label, 12, MUTED, align=RIGHT)
        for j, hero in enumerate(d.team):
            y = 303 + 35*j
            me = j == d.local
            w._box(14, y, 520, 32, "#193c40" if me else "#182535" if j % 2 == 0 else "#14202e", 5)
            if not hero:
                w._text(26, y, 380, 32, f"{j+1}    等待分配", 12, MUTED)
                continue
            w._icon("champion", hero.id, 23, y+5, 22, hero.name, True)
            tag = ("我" if me else "") + ("预" if j in d.intents else "")
            w._text(53, y, 79 if tag else 106, 32, hero.name, 13, INK, True, minimum=9)
            if tag:
                w._text(130, y, 26, 32, tag, 11, TEAL, True, RIGHT)
            w._text(165, y, 105, 32, hero.role, 12, SOFT, minimum=10)
            w._text(267, y, 71, 32, wr(hero), 14, TEAL if me else INK, True, RIGHT, True)
            w._text(340, y, 115, 32, samples(hero), 12, SOFT, align=RIGHT, minimum=10)
            w._text(456, y, 65, 32, f"#{hero.rank}" if hero.rank else "—", 13, SOFT, True, RIGHT, True)

    def _choices(self, w):
        d = self.data
        for i, (key, label) in enumerate((("draft-bench", f"备选英雄  {len(d.bench)}"),
                                          ("draft-all", f"全英雄  {len(d.rankings)}"))):
            x, active = 14 + 112*i, self.full == bool(i)
            w._box(x, 486, 107, 28, "#21514f" if active else "#2a4051" if w._hover == key else "#1c2b3b", 6)
            w._text(x, 485, 107, 28, label, 12, TEAL if active else SOFT, True, CENTER)
        if self.full:
            for key, x, label in (("draft-prev", 424, "‹"), ("draft-next", 502, "›")):
                w._box(x, 486, 31, 27, "#365460" if w._hover == key else "#203447", 5)
                w._text(x, 485, 31, 27, label, 18, SOFT, True, CENTER)
            w._text(454, 486, 48, 27, f"{self.page+1}/{self.pages}", 12, INK, align=CENTER)
            w._text(247, 485, 168, 28, "总体胜率降序" if all(h.rank for h in d.rankings)
                    else "有场次的达标项优先", 11, MUTED, align=RIGHT)
        else:
            label = "点备选试换  ·  能否换人以客户端为准" if d.swaps else "可选状态以客户端为准"
            w._text(245, 485, 281, 28, label, 11, SOFT, align=RIGHT)
        if not self.shown:
            w._text(20, GRID_Y, 505, 41, "没有备选，或客户端未提供候选名单", 12, MUTED, align=CENTER)
        for j, h in enumerate(self.shown):
            x, y = 14 + j % 2 * 264, GRID_Y + j // 2 * ROW_H
            swap = None if self.full else d.swaps.get(h.id)
            active = self.trial == h.id and swap
            highlight = active or (not self.trial and swap and d.suggestion is swap)
            hover = swap and w._hover == f"draft-try-{h.id}"
            w._box(x, y, 256, 44, "#1a3a40" if highlight else "#253b4c" if hover else "#182737",
                   6, TEAL if active or hover else "#37746e" if highlight else None)
            w._icon("champion", h.id, x+9, y+7, 30, h.name, True)
            w._text(x+48, y+2, 116, 21, h.name, 13, INK, True, minimum=9)
            desc, tone = h.role, MUTED
            if self.full and h.rank:
                desc = f"#{h.rank}   {desc}"
            elif (swap and d.confirmed and not d.intents and d.composition.complete
                  and swap.after.complete and (swap.helps or swap.costs)):
                desc = swap.label if swap.helps and swap.costs else f"{ROLES[h.roles[0]]}  ·  {swap.label}"
                tone = TEAL if swap.helps and not swap.costs else GOLD
            w._text(x+48, y+22, 112, 19, desc, 11, tone, minimum=9)
            w._text(x+163, y+2, 82, 22, wr(h), 14, INK if h.eligible else SOFT, True, RIGHT, True)
            w._text(x+148, y+21, 97, 20, samples(h), 11, SOFT, align=RIGHT, minimum=9)
