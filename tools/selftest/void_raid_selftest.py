#!/usr/bin/env python
"""离线自检: void_raid（虚空讨伐 · 局内决策）—— 零消耗、零点击、不碰游戏窗口。

2026-12-17 用户两条口径，逐条钉死:
    ① **进局不要一直往下方拖动**: 实跑 08:27 战机在 (574,1209) 被拖到 (422,1298)
       (向下 89px)、08:35 更狠 (370,970)→1270(向下 300px); 08:28 起救援每 10s
       又各向下 90px。现在 _enter_position 只横移/上移, 救援看不到战机时本拍不拖。
    ② **遇到危险要点击技能**: 旧版只有中屏红色密度 ≥10 才放护盾, 而实跑区间
       0.8~12.8 → 两场一次都没触发。现在「弹幕压到战机周围」也算危险。

覆盖:
    A. _drag_to 死区(≤12px 不动) / 单次位移截断(≤160px)
    B. _enter_position 四组起始位置: 两跳拖拽终点 y **都 ≤ 起点 y**(绝不向下),
       且只做横向微调; 战机模板找不到(开场动画)时**一跳都不拖**
    C. _danger: 空天不危险 / 弹幕压到机周(≥3)危险 / 中屏爆表(≥10)危险 /
       远处弹幕(贴边)不危险 —— 阈值两侧都要有样本
    D. battle_loop 救援: 战机不可见 → **零拖拽**(旧版从固定点起拖 = 每拍向下偏移);
       可见 → 拖向标记下方且单次位移 ≤ MOVE_MAX_STEP
    E. battle_loop 危险 → 点右下护盾键(遇到危险点技能)

用法:
    uv run python tools/selftest/void_raid_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import ClassVar

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np  # noqa: E402

from wb import selftest_kit as st  # noqa: E402
from tools.cases import void_raid as vr  # noqa: E402

W, H = vr.REF          # 845x1521: 全部按基准坐标裁量


class _Stop(Exception):
    """跑到足够拍数就收工（battle_loop 是死循环，靠取帧异常退出）。"""


class _Screen:
    """最小 Screen 替身: 只实现 battle_loop/_enter_position 用到的接口。

    不截屏、不点鼠标、不写盘 —— 拖拽/点击只记账。
    """

    def __init__(self, img, *, max_grabs: int | None = None, rescue_hit=None,
                 done: bool = False, w: int = W, h: int = H):
        self.img = img
        self.w, self.h = w, h
        self.dry = True
        self.max_grabs = max_grabs
        self.rescue_hit = rescue_hit
        self.done = done
        self.grabs = 0
        self.drags: list[tuple[int, int, int, int]] = []
        self.clicks: list[tuple[int, int, str]] = []

    # ---- 取帧/匹配 ----
    def grab(self, *, fresh: bool = False, ttl=None):
        self.grabs += 1
        if self.max_grabs is not None and self.grabs > self.max_grabs:
            raise _Stop
        return self.img

    def find(self, name, th=None):
        if name == vr.RESCUE_TPL and self.rescue_hit is not None:
            return self.rescue_hit
        if name == "cr_done" and self.done:
            return (W // 2, 100, 0.99)
        return None

    def look(self, *names, th=None, fresh=False):
        return dict.fromkeys(names)

    def find_all(self, *a, **k):
        return []

    # ---- 动作(只记账) ----
    def click(self, hit, what, **kw):
        self.clicks.append((int(hit[0]), int(hit[1]), what))

    def click_at(self, x, y, what):
        self.clicks.append((int(x), int(y), what))

    def click_base(self, x, y, what):
        self.clicks.append((int(x), int(y), what))

    def drag_base(self, x1, y1, x2, y2, **kw):
        self.drags.append((int(x1), int(y1), int(x2), int(y2)))

    def shot(self, tag, **kw):
        return None


def _frame(bullets=(), base: int = 16) -> np.ndarray:
    """深色星空底 + 若干红色弹幕方块 (x, y, 边长)。"""
    img = np.full((H, W, 3), base, np.uint8)
    for x, y, s in bullets:
        img[y:y + s, x:x + s] = (0, 0, 255)     # BGR 纯红 → HSV 落在 RED_LO~RED_HI
    return img


def _invoke_loop(sc, *, frames: int = 5, tick: float = 0.02) -> None:
    """跑 battle_loop 若干拍(靠 _Stop 收工); 顺带把节拍压到毫秒级。"""
    old = (vr.TICK, vr.SKILL_FIRST, vr.FIGHT_TIMEOUT)
    vr.TICK, vr.SKILL_FIRST, vr.FIGHT_TIMEOUT = tick, 0.0, 30.0
    try:
        sc.max_grabs = frames
        vr.battle_loop(sc)
    except _Stop:
        pass
    finally:
        vr.TICK, vr.SKILL_FIRST, vr.FIGHT_TIMEOUT = old


def _patch_find_ship(seq):
    """把 _find_ship 换成按序列返回（序列耗尽后恒 None）; 返回还原函数。"""
    it = iter(seq)
    orig = vr._find_ship
    vr._find_ship = lambda sc, img=None: next(it, None)
    return lambda: setattr(vr, "_find_ship", orig)


# ------------------------------------------------------------------ A
def case_drag_guard(rp):
    """A. _drag_to: 死区不动 / 单次位移截断。"""
    sc = _Screen(_frame())
    probs = []
    moved = vr._drag_to(sc, (400, 1000), 406, 1008, "死区")
    if moved or sc.drags:
        probs.append(f"死区内({moved}, {sc.drags}) 不该拖")
    sc.drags.clear()
    vr._drag_to(sc, (400, 1000), 400, 1000 + 500, "远目标")
    if len(sc.drags) != 1:
        probs.append(f"应拖 1 次, 得 {sc.drags}")
    else:
        x1, y1, x2, y2 = sc.drags[0]
        if (x1, y1) != (400, 1000):
            probs.append(f"起点不是战机位置: {sc.drags[0]}")
        if max(abs(x2 - x1), abs(y2 - y1)) > vr.MOVE_MAX_STEP:
            probs.append(f"单次位移超过 {vr.MOVE_MAX_STEP}px: {sc.drags[0]}")
    return not probs, f"死区不拖 / 远目标截断到 {sc.drags}"


# ------------------------------------------------------------------ B
def case_entry_no_down(rp):
    """B. 进局摆位: 绝不向下拖（回归 08:27 / 08:35 实跑）。"""
    probs = []
    for start in [(574, 1209), (370, 970), (422, 1400), (600, 700)]:
        sc = _Screen(_frame())
        restore = _patch_find_ship([start])       # 第一拍找到, 之后「不可见」走兜底
        try:
            vr._enter_position(sc)
        finally:
            restore()
        down = [d for d in sc.drags if d[3] > d[1]]
        over = [d for d in sc.drags if max(abs(d[2] - d[0]), abs(d[3] - d[1])) > vr.MOVE_MAX_STEP]
        print(f"    起始 {start} → 拖拽 {sc.drags}")
        if down:
            probs.append(f"{start} 往下拖了: {down}")
        if over:
            probs.append(f"{start} 单次位移超限: {over}")
    # 战机模板完全找不到(开场动画) → 一跳都不拖
    sc = _Screen(_frame())
    restore = _patch_find_ship([])
    try:
        vr._enter_position(sc)
    finally:
        restore()
    if sc.drags:
        probs.append(f"战机不可见却拖了: {sc.drags}")
    return not probs, "四组起始位置零向下拖拽; 不可见时零拖拽"


# ------------------------------------------------------------------ C
def case_danger(rp):
    """C. 危险判定: 阈值两侧各有样本（离线只有合成弹幕，真阈值靠实跑日志标定）。"""
    ship = (400, 1100)
    probs = []

    empty = _frame()
    d, why = vr._danger(empty, ship, W, H)
    print(f"    空天        → danger={d} ({why})")
    if d:
        probs.append(f"空天判成危险: {why}")

    # 弹幕压到战机周围: 10 块 24x24 = 5760px / 460x340 = 3.7% ≥ 3.0
    near = _frame([(300 + (i % 5) * 40, 860 + (i // 5) * 100, 24) for i in range(10)])
    d, why = vr._danger(near, ship, W, H)
    print(f"    机周弹幕    → danger={d} ({why})")
    if not d or "机周" not in why:
        probs.append(f"机周弹幕未判危险: {why}")

    # 中屏爆表: 整条中屏带全红
    y0, y1 = int(H * 0.20), int(H * 0.72)
    burst = _frame()
    burst[y0:y1, :] = (0, 0, 255)
    d, why = vr._danger(burst, ship, W, H)
    print(f"    中屏爆表    → danger={d} ({why})")
    if not d or "爆表" not in why:
        probs.append(f"中屏爆表未判危险: {why}")

    # 远处弹幕(贴左上角)不关我的事
    far = _frame([(20 + (i % 4) * 30, 40 + (i // 4) * 30, 20) for i in range(8)])
    d, why = vr._danger(far, ship, W, H)
    print(f"    远处弹幕    → danger={d} ({why})")
    if d:
        probs.append(f"远处弹幕误判危险: {why}")

    # 战机不可见时只用中屏口径, 不能崩
    d, why = vr._danger(near, None, W, H)
    print(f"    战机不可见  → danger={d} ({why})")
    if d:
        probs.append(f"战机不可见时按机周误判: {why}")
    return not probs, "空天/远处不危险, 机周/爆表危险, 不可见走中屏口径"


# ------------------------------------------------------------------ D
def case_rescue_no_drift(rp):
    """D. 救援: 战机不可见 → 零拖拽；可见 → 拖向标记下方且位移截断。"""
    probs = []
    hit = (600, 900, 1.0)          # 「救援中」命中点(客户区 = 基准坐标)

    sc = _Screen(_frame(), rescue_hit=hit)
    restore = _patch_find_ship([])
    try:
        _invoke_loop(sc, frames=6)
    finally:
        restore()
    if sc.drags:
        probs.append(f"战机不可见却拖了 {sc.drags}（旧版每拍向下偏移 90px 就是这么来的）")

    sc = _Screen(_frame(), rescue_hit=hit)
    restore = _patch_find_ship([(300, 1100)] * 12)
    try:
        _invoke_loop(sc, frames=6)
    finally:
        restore()
    print(f"    可见时拖拽 {sc.drags}")
    if not sc.drags:
        probs.append("看到战机/救援标记却一次都没拖")
    for x1, y1, x2, y2 in sc.drags:
        if (x1, y1) != (300, 1100):
            probs.append(f"起点不是战机位置: {(x1, y1, x2, y2)}")
        if y2 > y1:
            probs.append(f"救援拖拽往下走了: {(x1, y1, x2, y2)}")
        if max(abs(x2 - x1), abs(y2 - y1)) > vr.MOVE_MAX_STEP:
            probs.append(f"救援单次位移超限: {(x1, y1, x2, y2)}")
    return not probs, "不可见零拖拽; 可见时朝标记上方/横向移动且单次 ≤160px"


# ------------------------------------------------------------------ E
def case_danger_click(rp):
    """E. 遇到危险 → 点右下护盾技能；空天不点。"""
    probs = []
    ship = (400, 1100)

    hot = _frame([(300 + (i % 5) * 40, 860 + (i // 5) * 100, 24) for i in range(10)])
    sc = _Screen(hot)
    restore = _patch_find_ship([ship] * 12)
    try:
        _invoke_loop(sc, frames=4)
    finally:
        restore()
    print(f"    危险帧点击 {sc.clicks}")
    if not any((x, y) == vr.SKILL_XY for x, y, _ in sc.clicks):
        probs.append(f"危险时没点护盾键 {vr.SKILL_XY}: {sc.clicks}")

    sc = _Screen(_frame())
    restore = _patch_find_ship([ship] * 12)
    try:
        _invoke_loop(sc, frames=4)
    finally:
        restore()
    print(f"    空天点击 {sc.clicks}")
    if any((x, y) == vr.SKILL_XY for x, y, _ in sc.clicks):
        probs.append(f"空天乱点护盾: {sc.clicks}")
    return not probs, "危险帧点护盾(右下) / 空天不点"


# ------------------------------------------------------------------ F~I 房间/列表状态机
class _Nav:
    """按「当前阶段」回答案例查找结果的替身（真人点击只负责切阶段）。

    与 _Screen 的区别: _Screen 只服务局内(战斗)决策; 这里要跑 one_attempt/wait_host/
    leave_room 这类**页面状态机**, 需要 look() 返回一整套按键的在场情况。
    命中值用固定坐标 —— 本组断言只关心「点了哪个键」, 不关心坐标标定。
    """

    XY: ClassVar[dict] = {"cr_entry": (435, 1433), "cr_join": (634, 1230), "cr_refresh": (229, 1228),
          "cr_prep": (433, 1432), "cr_cancel": (441, 1433), "cr_start": (435, 1433),
          "cr_leave": (730, 1457), "cr_room": (371, 1339), "cr_fast": (433, 906),
          "cr_ok": (430, 1422), "cr_title": (420, 210), "cr_x": (713, 230),
          "cr_x_v2": (760, 227), "cr_done": (430, 300)}

    def __init__(self, stages, first: str, join_seq=(), at=None):
        self.stages = stages          # {阶段: (在场模板名集合)}
        self.cur = first
        self.join_seq = list(join_seq)
        self.at = at                  # at(t) -> 阶段(按虚拟时间自动切), 可选
        self.clicks: list[tuple[int, int, str]] = []
        self.whats: list[str] = []
        self.dry = False
        self.shots: list[str] = []
        self.t0: float | None = None   # at() 收相对秒: kit.now() 是 epoch 级大数, 不能直接比阈值

    def _stage(self):
        if not self.at:
            return self.cur
        t = vr.kit.now()
        if self.t0 is None:
            self.t0 = t
        return self.at(t - self.t0)

    def grab(self, **kw):
        return np.zeros((H, W, 3), np.uint8)

    def find(self, name, th=None):
        # 未登记的阶段按「什么都没有」处理(点完离开队伍后画面就过渡到别的页了)
        return self.XY[name] + (1.0,) if name in self.stages.get(self._stage(), set()) else None

    def look(self, *names, th=None, fresh=False):
        return {n: self.find(n) for n in names}

    def wait(self, name, timeout, interval=0.35, th=None):
        hit = self.find(name)
        if hit is None:
            vr.kit.nap(timeout)       # 虚拟时钟下只是推时间
        return hit

    def click(self, hit, what, **kw):
        self.clicks.append((int(hit[0]), int(hit[1]), what))
        self.whats.append(what)
        if "集结战斗" in what:
            self.cur = "list"
        elif "快速加入" in what:
            if self.join_seq:
                self.cur = self.join_seq.pop(0)
        elif what == "准备":
            self.cur = "ready"
        elif "取消准备" in what:
            self.cur = "ready"
        elif "离开队伍" in what:
            self.cur = "list"
        elif "关闭覆盖面板" in what:
            self.cur = "room"

    def click_at(self, x, y, what):
        self.clicks.append((int(x), int(y), what))
        self.whats.append(what)

    click_base = click_at

    def shot(self, tag, **kw):
        self.shots.append(tag)
        return None

    def drag_base(self, *a, **k):
        return None

def _with_clock(fn):
    """虚拟时钟跑一段: nap 不真睡, kit.now() 可推进（60s 等待变毫秒级）。"""
    def run(*a, **k):
        with st.fake_clock():
            return fn(*a, **k)
    return run

def case_where_real(rp):
    """F. _where 判层: 用 2026-12-19 的三张真留证帧(零合成)。"""
    import cv2

    probs = []
    want = {"_vraid_raid_no_room.png": "list",
            "_vraid_raid_host_room.png": "room",
            "_vraid_raid_host_timeout.png": "room"}
    for fn, exp in want.items():
        path = Path(__file__).resolve().parents[2] / "shots" / fn
        img = cv2.imread(str(path))
        if img is None:
            print(f"    [skip] 缺留证帧 {fn}")
            continue
        sc = _ImgScreen(img)
        got, st = vr._where(sc)
        sc_ = {k: (None if v is None else round(v[2], 3)) for k, v in st.items()}
        print(f"    {fn:32s} → {got:5s} (期望 {exp:5s}) {sc_}")
        if got != exp:
            probs.append(f"{fn} 判成 {got}, 期望 {exp}")
    return not probs, "列表页→list / 房主视角→room / 队员等待→room"

class _ImgScreen:
    """在一张真帧上做真实模板匹配的最小替身（只实现 look/find）。"""

    def __init__(self, img):
        self.img = img
        self.dry = True

    def find(self, name, th=None):
        return vr.bot.find_on_frame(self.img, name, th or vr.TH)

    def look(self, *names, th=None, fresh=False):
        return {n: self.find(n, th) for n in names}

def case_join_swallowed(rp):
    """G. 「快速加入」点击被吞(仍停列表页) → 原地补点, 不许退出重排。

    回归 2026-12-19 实跑: 15:26:54 / 15:34:09 / 15:34:28 / 15:36:11 四次「未进入房间
    → 退出重试」, 每次白烧一整轮集结(第 3 场 5 轮里烧掉 2 轮后整轮收工)。留证帧
    _vraid_raid_no_room.png 里「换一批」「快速加入」都还在 —— 人根本没离开列表页。
    """
    probs = []
    sc = _Nav({"entry": {"cr_entry"}, "list": {"cr_join", "cr_refresh"},
               "room": {"cr_prep", "cr_leave", "cr_room"}, "ready": {"cr_cancel", "cr_leave", "cr_room"}},
              "entry", join_seq=["list", "room"])     # 第 1 发被吞, 第 2 发才进房
    orig_wait_host, orig_back = vr.wait_host, vr.back_to_crusade
    back_calls = []
    vr.wait_host = lambda s: False
    vr.back_to_crusade = lambda s: back_calls.append(1) or True
    try:
        r = vr.one_attempt(sc)
    finally:
        vr.wait_host, vr.back_to_crusade = orig_wait_host, orig_back
    joins = [w for w in sc.whats if "快速加入" in w]
    print(f"    点击序列 {sc.whats}")
    if len(joins) < 2:
        probs.append(f"点击被吞后没补点(只点了 {len(joins)} 次快速加入)")
    if any("返回" in w for w in sc.whats) or back_calls:
        probs.append(f"点击被吞就退出重排了: {sc.whats} / back={back_calls}")
    if "准备" not in sc.whats:
        probs.append(f"补点进房后没点「准备」: {sc.whats}")
    if r is not None:
        probs.append(f"one_attempt 应当返回 None(本场景没有真进局), 实际 {r}")
    return not probs, f"补点 {len(joins)} 次快速加入后进房并点准备, 零退出重排"

def case_popup_mask(rp):
    """H. 「操作过快」遮罩淡出期间, 不许把「键全消失」当房主已出击去盲点。

    回归 2026-12-19 实跑 15:27:49: 关弹窗后 3 拍里房间键全被遮罩盖住 → 判「面板已收起
    → 房主已出击」→ 盲点 (423,687) 正中角色卡 → 个人信息面板盖住房间, 一直卡到
    60s 超时(两次)。
    """
    probs = []
    # t<2 队员已准备; 2~3 弹「操作过快」; 3~6 遮罩(全部键看不见); 之后房间仍在
    def at(t):
        if t < 2.0:
            return "ready"
        if t < 3.0:
            return "popup"
        if t < 6.0:
            return "masked"
        return "ready"

    sc = _Nav({"ready": {"cr_cancel", "cr_leave", "cr_room"},
               "popup": {"cr_fast", "cr_cancel", "cr_leave", "cr_room"},
               "masked": set()}, "ready", at=at)
    left = []
    orig_leave, orig_wait = vr.leave_room, vr.WAIT_HOST
    vr.leave_room = lambda s: left.append(1)
    vr.WAIT_HOST = 12
    try:
        vr.wait_host(sc)
    finally:
        vr.leave_room, vr.WAIT_HOST = orig_leave, orig_wait
    blind = [c for c in sc.clicks if (c[0], c[1]) == vr.PICK_XY]
    print(f"    点击 {[(x, y, w) for x, y, w in sc.clicks]}")
    if blind:
        probs.append(f"遮罩期间在房间盲点了三选一卡 {blind}")
    if not any("确认" in w for w in sc.whats):
        probs.append("没关「操作过快」弹窗")
    if not left:
        probs.append("等满 12s 仍未走超时离队路径")
    return not probs, "遮罩期零盲点; 弹窗被关掉; 超时后正常离队"

def case_host_no_cancel(rp):
    """I. 房主视角离队: 绝不点「取消准备」(那里是「开始战斗」, 点错=替用户开局)。"""
    probs = []
    sc = _Nav({"room": {"cr_start", "cr_leave", "cr_room"}}, "room")
    calls = []
    orig_back = vr.back_to_crusade
    vr.back_to_crusade = lambda s: calls.append(1) or True
    try:
        vr.leave_room(sc)
    finally:
        vr.back_to_crusade = orig_back
    print(f"    点击 {sc.whats}")
    if any("取消准备" in w for w in sc.whats):
        probs.append(f"房主视角点了「取消准备」: {sc.whats}")
    # ⚠ 不能按坐标断言: 「集结战斗」(cr_entry) 与「开始战斗」(cr_start) 都在底部中间,
    #   同一个位置 → 只能按点击**标签**区分。
    if any("开始战斗" in w for w in sc.whats):
        probs.append(f"点到了「开始战斗」(= 替用户开局): {sc.whats}")
    if not any("离开队伍" in w for w in sc.whats):
        probs.append(f"没走「离开队伍」: {sc.whats}")
    return not probs, "房主视角跳过取消准备, 直接离开队伍"

def case_popup_then_launch(rp):
    """J. 遮罩静默期的**反面**: 遮罩过后真出击了, 必须照样认出来。

    H 把「键消失」在静默期内一律不算证据 —— 但若静默期把**真出击**也一起挡掉,
    就变成另一头的假超时(房主明明走了, 我们却干等到 60s 再离队)。这里钉死:
    遮罩退去后房间真的消失 → 仍要判「已出击」并进局。
    """
    probs = []
    # t<1 已准备; 1~2 弹窗; 2~4 遮罩; 4 之后房间彻底消失(真出击) → 局内技能框出现
    def at(t):
        if t < 1.0:
            return "ready"
        if t < 2.0:
            return "popup"
        if t < 4.0:
            return "masked"
        return "battle"

    sc = _Nav({"ready": {"cr_cancel", "cr_leave", "cr_room"},
               "popup": {"cr_fast", "cr_cancel", "cr_leave", "cr_room"},
               "masked": set()}, "ready", at=at)
    # 进局判据: 技能框 / 挑战完成 —— 直接按时间给答案, 不依赖真帧内容
    orig_find = sc.find
    def find(name, th=None):
        if name in ("cr_skill_frame", "cr_skill_empty", "cr_done"):
            t = vr.kit.now()
            if sc.t0 is None:
                sc.t0 = t
            return (420, 800, 1.0) if (t - sc.t0) >= 4.0 else None
        return orig_find(name, th)
    sc.find = find
    left = []
    orig_leave, orig_wait = vr.leave_room, vr.WAIT_HOST
    vr.leave_room = lambda s: left.append(1)
    vr.WAIT_HOST = 30
    try:
        got = vr.wait_host(sc)
    finally:
        vr.leave_room, vr.WAIT_HOST = orig_leave, orig_wait
    print(f"    结果 {got} / 点击 {[(x, y, w) for x, y, w in sc.clicks]} / 离队 {left}")
    if not got:
        probs.append("遮罩退去后真出击了, 却没判进局(静默期把真出击也挡掉了)")
    if left:
        probs.append("真出击却走了离队路径")
    return not probs, "遮罩期不误判, 遮罩后真出击仍能认出并进局"

def case_prep_fade_in(rp):
    """L. 进房瞬间只有「离开队伍」、「准备」还没淡入 → 必须等, 不许判成房主视角。

    回归 2026-12-19 17:23:34 实跑: _where 因 cr_leave 判成 room, 但那一帧 cr_prep
    还是 None → 被当成「房主视角/无准备键」直接离开队伍, 白烧一轮集结。留证帧
    _vraid_raid_host_room.png 上 cr_prep=0.954, 键随后就出来了。
    """
    probs = []
    # 房间突变帧: 只有「离开队伍」在场 → 一个 tick 之后「准备」才淡入
    class _Fade(_Nav):
        def find(self, name, th=None):
            hit = super().find(name, th)
            if hit is None and name == "cr_prep" and self.faded:
                return self.XY["cr_prep"] + (0.954,)
            return hit
        faded = False
        def wait(self, name, timeout, interval=0.35, th=None):
            if name == "cr_prep":
                self.faded = True
                return self.XY["cr_prep"] + (0.954,)
            return super().wait(name, timeout, interval, th)

    sc = _Fade({"entry": {"cr_entry"}, "list": {"cr_join", "cr_refresh"},
                "room": {"cr_leave"}}, "entry", join_seq=["room"])
    orig_wait_host, orig_back = vr.wait_host, vr.back_to_crusade
    vr.wait_host = lambda s: False        # 准备点完不真等房主, 直接收
    vr.back_to_crusade = lambda s: True
    try:
        vr.one_attempt(sc)
    finally:
        vr.wait_host, vr.back_to_crusade = orig_wait_host, orig_back
    print(f"    点击 {sc.whats}")
    if any("离开队伍" in w for w in sc.whats):
        probs.append(f"「准备」还没淡入就判成房主视角离队了: {sc.whats}")
    if "准备" not in sc.whats:
        probs.append(f"没等到「准备」就放弃: {sc.whats}")
    return not probs, "等「准备」淡入后正常准备, 零误离队"

def case_one_attempt_host(rp):
    """K. one_attempt 进到房主视角: 走离队, 既不点准备, 也绝不点开始战斗。"""
    probs = []
    sc = _Nav({"entry": {"cr_entry"}, "list": {"cr_join", "cr_refresh"},
               "room": {"cr_start", "cr_leave", "cr_room"}},
              "entry", join_seq=["room"])       # 一加入就是房主视角
    calls = []
    orig_back = vr.back_to_crusade
    vr.back_to_crusade = lambda s: calls.append(1) or True
    try:
        r = vr.one_attempt(sc)
    finally:
        vr.back_to_crusade = orig_back
    print(f"    点击 {sc.whats}")
    if "准备" in sc.whats:
        probs.append(f"房主视角点了「准备」(那里是开始战斗): {sc.whats}")
    if any("取消准备" in w for w in sc.whats):
        probs.append(f"房主视角点了「取消准备」: {sc.whats}")
    if any("开始战斗" in w for w in sc.whats):
        probs.append("点到了「开始战斗」(= 替用户开局)")
    if not any("离开队伍" in w for w in sc.whats):
        probs.append(f"没走「离开队伍」: {sc.whats}")
    if r is not None:
        probs.append(f"房主视角应返回 None(重排), 实际 {r}")
    return not probs, "房主视角 → 离开队伍重排, 零「准备」零「开始战斗」"

SCENES = [
    ("A. _drag_to 死区与位移截断", [], case_drag_guard),
    ("B. 进局摆位绝不往下拖", [], case_entry_no_down),
    ("C. 危险判定阈值两侧", [], case_danger),
    ("D. 救援不漂移(不可见不拖)", [], case_rescue_no_drift),
    ("E. 遇到危险点护盾技能", [], case_danger_click),
    ("F. 判层(真帧): 列表/房主/队员", [], case_where_real),
    ("G. 快速加入被吞 → 原地补点", [], _with_clock(case_join_swallowed)),
    ("H. 「操作过快」遮罩期不盲点", [], _with_clock(case_popup_mask)),
    ("I. 房主视角离队不点取消准备", [], _with_clock(case_host_no_cancel)),
    ("J. 遮罩后真出击仍能认出(对称)", [], _with_clock(case_popup_then_launch)),
    ("K. 进到房主视角 → 离队不点准备/不点开战", [], _with_clock(case_one_attempt_host)),
    ("L. 「准备」淡入慢一拍 → 等它, 不误判房主", [], _with_clock(case_prep_fade_in)),
]

if __name__ == "__main__":
    st.run_one("虚空讨伐 · 局内决策离线自检", SCENES)
