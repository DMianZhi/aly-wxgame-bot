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


SCENES = [
    ("A. _drag_to 死区与位移截断", [], case_drag_guard),
    ("B. 进局摆位绝不往下拖", [], case_entry_no_down),
    ("C. 危险判定阈值两侧", [], case_danger),
    ("D. 救援不漂移(不可见不拖)", [], case_rescue_no_drift),
    ("E. 遇到危险点护盾技能", [], case_danger_click),
]

if __name__ == "__main__":
    st.run_one("虚空讨伐 · 局内决策离线自检", SCENES)
