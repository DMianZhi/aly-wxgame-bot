#!/usr/bin/env python
"""离线自检: claim_reward（奖励领取）—— 零消耗，不碰游戏窗口。

夹具:
    HOME    = "_rw3_step0_home.png"     首页(顶栏三图标带红点, 812x1518)
    PANEL   = "_rw6_rw_panel.png"       奖励面板(实帧, 812x1518)
    NOTHING = "_rw_rw_nothing.png"      奖励面板**已开**但 6 行全是「进度 0%」(845x1521)
    DIM     = "_rw_rw_no_panel.png"     转场压暗的首页(845x1521; 顶栏带 max=127=255x0.5)

覆盖:
    ① 入口定位: rw_entry 在首页命中 (394,236)±8
    ② 可领检测: rw_claim 在奖励面板 find_all = 4 行, 第一行 (696,866)±8
    ③ 面板正向判据: PANEL 判「已开」、HOME 判「未开」(旧代码靠「找不到按钮」反推)
    ④ ⭐ 压暗帧上的判据: DIM 顶栏亮度 < DIM_MAX 且面板判「未开」——
       这正是 2026-12-20 那次 code=1 的现场: 画面被 50% 黑幕压暗、rw_entry 仍命中
       0.981 但点击被吞。
    ⑤ ⭐ 转场慢到面板(核心回归): HOME → DIM → DIM → NOTHING → HOME
       验证「压暗期间不点击、轮询到面板出现后正常收工」, 且**结果不再是失败**。
    ⑥ ⭐ 面板真的打不开: HOME → DIM ×5 → 验证留证+返回 False(该失败时才失败)
    ⑦ 无可领 = 做到当前边界(不算失败): 面板已开但无领取行 → 返回 True
    ⑧ dry 零点击零写盘; ⑨ 并发锁互斥

历史夹具勘误(2026-12-20):
    旧场景③④ 用 "_rw7_after_claim.png" 当「已领面板」—— 该帧实际是**活跃度面板**
    (它只命中 ral_back/nav_home, 不命中任何奖励面板要素), 所以那两个场景一直在
    测错误的页面、却因为「rw_claim 不命中」而恒 PASS（假绿）。现改用真·奖励面板帧。

用法:
    uv run python tools/selftest/claim_reward_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402

from wb import kit, selftest_kit as st  # noqa: E402
from wb.cfg import SHOTS_DIR  # noqa: E402
from wb.selftest_kit import FakeRect  # noqa: E402
from tools.cases import claim_reward as cr  # noqa: E402

HOME = "_rw3_step0_home.png"
PANEL = "_rw6_rw_panel.png"
NOTHING = "_rw_rw_nothing.png"
DIM = "_rw_rw_no_panel.png"

C_ENTRY = (394, 236)                # 2026-10-19 按新夹具重标定（原 393,225）
C_CLAIM1 = (696, 866)               # 第 1 行领取按钮（2026-10-19 实测; 当日面板只有 4 行）
C_PANEL_X = (746, 246)              # 面板右上 X（sweep_close, 812x1518 PANEL 帧 0.995）
C_PANEL_X_N = (769, 235)            # 同款 X 在 NOTHING 帧(845x1521)上的命中点, 0.990
C_DIM_ENTRY = (409, 225)            # 压暗帧上 rw_entry 的命中点（845x1521, 0.981）


def _live_sc(name: str) -> kit.Screen:
    """按帧尺寸建 Screen，但**不覆盖 grab_window** —— 让回放器自己切帧。

    ⚠️ 与 _frame() 的区别很关键: _frame() 把 grab_window 钉成固定帧（单帧判据够用），
      而「转场慢到面板」这类场景必须让帧随时钟推进, 钉死就永远看不到面板。
      尺寸取该帧真实尺寸: 压暗帧是 845x1521, 与 RECT(814x1507) 不同。
    """
    img = cv2.imread(str(SHOTS_DIR / name))
    assert img is not None, f"缺夹具 {name}"
    h, w = img.shape[:2]
    return kit.Screen(FakeRect(0, 0, w, h), th=cr.TH, dry=False, prefix="rw_")


def _frame(name: str, dry: bool = True) -> kit.Screen:
    img = cv2.imread(str(SHOTS_DIR / name))
    assert img is not None, f"缺夹具 {name}"
    h, w = img.shape[:2]
    sc = kit.Screen(FakeRect(0, 0, w, h), th=cr.TH, dry=dry, prefix="rw_")
    import wb.bot as _bot
    _bot.grab_window = lambda rect, _i=img: _i
    return sc


def case_entry(rp):
    """① 入口定位。"""
    sc = _frame(HOME)
    e = sc.find(cr.ENTRY_TPL)
    good = e is not None and abs(e[0] - C_ENTRY[0]) <= 8 and abs(e[1] - C_ENTRY[1]) <= 8
    return good, f"奖励图标={e and (e[0], e[1])} (期望 {C_ENTRY}±8)"


def case_rows(rp):
    """② 可领检测: 行数 + 第一行位置（本套夹具为 2026-10-19 实帧: 4 行）。"""
    sc = _frame(PANEL)
    hits = sc.find_all(cr.CLAIM_TPL, max_hits=8)
    ok1 = len(hits) == 4      # 2026-10-19: 该账号当日只有 4 行可领（旧帧是 6 行）
    ok2 = (abs(hits[0][0] - C_CLAIM1[0]) <= 8 and abs(hits[0][1] - C_CLAIM1[1]) <= 8) if hits else False
    return ok1 and ok2, f"可领行={len(hits)}(期望 4) 第一行={hits and (hits[0][0], hits[0][1])}"


def case_judge(rp):
    """③ 面板正向判据：面板帧判「已开」、首页判「未开」。"""
    on = cr.panel_open(_frame(PANEL))
    off = cr.panel_open(_frame(HOME))
    x = _frame(PANEL).find(cr.PANEL_X, cr.PANEL_X_TH)
    good = on is True and off is False and x is not None
    return good, (f"面板帧判开={on}(期望 True) 首页帧判开={off}(期望 False) "
                  f"面板X={x and (x[0], x[1])}")


def case_dim(rp):
    """④ 压暗帧: 亮度判据 + 面板仍未开（2026-12-20 code=1 的现场）。"""
    sc = _frame(DIM)
    mx = cr._band_max(sc)
    opened = cr.panel_open(sc)
    # 同一帧上 rw_entry 仍能命中（正是「匹配分数看不出问题」的证据）
    e = sc.find(cr.ENTRY_TPL)
    good = mx < cr.DIM_MAX and opened is False and e is not None
    return good, (f"顶栏亮度上限={mx}(期望 <{cr.DIM_MAX}) 面板判开={opened}(期望 False) "
                  f"rw_entry={e and (e[0], e[1], round(e[2], 3))}(命中仍看不出异常)")


def case_slow_panel(rp):
    """⑤ ⭐ 核心回归: 转场压暗两帧后面板才出现 → 压暗期不点、最终正常收工。

    帧序 HOME→DIM→DIM→NOTHING→HOME: 每次点击切一帧。
      第 1 次点击(入口) → DIM(压暗, 面板未开) → 轮询第 1 探仍是 DIM
      → 第 2 探 DIM → 第 3 探 NOTHING(面板已开) → 无可领 → 点面板 X 收起。
    断言: 总点击 = [入口, 面板X]; **压暗帧上零点击**; 返回值 True(不再判失败)。
    """
    ok = cr.claim_once(_live_sc(HOME))
    clicks = list(rp.real_clicks)
    dim_clicks = [c for c in rp.click_frames if c == DIM]
    # 入口点击落在 HOME 帧(812x1518) → 用 C_ENTRY; 面板 X 落在 NOTHING 帧(845x1521) → C_PANEL_X_N。
    # ⚠ 两个期望值必须分别对各自的帧标定: 同一元素在不同帧尺寸上坐标本来就不同,
    #   混用会把「布局缩放」误报成逻辑错(以前 _uniform_shift 兜住的正是这个)。
    good = (ok is True and len(clicks) == 2 and not dim_clicks
            and abs(clicks[0][0] - C_ENTRY[0]) <= 8 and abs(clicks[0][1] - C_ENTRY[1]) <= 8
            and abs(clicks[1][0] - C_PANEL_X_N[0]) <= 10 and abs(clicks[1][1] - C_PANEL_X_N[1]) <= 10)
    return good, (f"run={ok}(期望 True) 点击={clicks} 压暗帧点击={len(dim_clicks)}(期望 0) "
                  f"写盘={rp.shots}")


def case_never_opens(rp):
    """⑥ 面板真的打不开: 压暗帧一直不变 → 留证 + 返回 False(该失败时才失败)。"""
    ok = cr.claim_once(_live_sc(HOME))
    shots = str(rp.shots)
    good = (ok is False and "rw_no_panel" in shots)
    return good, f"run={ok}(期望 False) 写盘含 rw_no_panel={'rw_no_panel' in shots} 点击={rp.real_clicks}"


def case_nothing(rp):
    """⑦ 无可领 = 做到当前边界: 面板已开但无领取行 → True, 且只在面板上点 X。"""
    sc = _frame(NOTHING, dry=False)
    ok = cr._claim_in_panel(sc)
    clicks = list(rp.real_clicks)
    shots = str(rp.shots)
    claim_clicks = [c for c in clicks if 600 <= c[0] <= 800 and 300 <= c[1] <= 1300]
    good = ok is True and "rw_nothing" in shots and not claim_clicks
    return good, (f"run={ok}(期望 True) 领取点击={claim_clicks}(期望空) "
                  f"写盘含 rw_nothing={'rw_nothing' in shots}")


def case_dry(rp):
    """⑧ dry: 零点击零写盘。"""
    sc = _frame(HOME)
    sc2 = kit.Screen(sc.rect, th=cr.TH, dry=True, prefix="rw_")
    import wb.bot as _bot
    img = cv2.imread(str(SHOTS_DIR / HOME))
    _bot.grab_window = lambda rect, _i=img: _i
    ok = cr.run(sc2, kit.Args(dry=True))
    return ok and not rp.real_clicks and not rp.shots, \
        f"dry run={ok} 点击={rp.real_clicks}(期望空) 写盘={rp.shots}(期望空)"


def case_lock(_rp):
    """⑨ 并发锁互斥。"""
    name = "claim_reward_selftest_probe"
    with kit.single_instance(name, ttl=60) as g1:
        with kit.single_instance(name, ttl=60) as g2:
            good = g1 is True and g2 is False
    with kit.single_instance(name, ttl=60) as g3:
        good = good and g3 is True
    return good, f"首锁={g1} 二锁={g2}(期望 False) 释放后可拿={g3}"


SCENES = [
    ("①入口定位(顶栏奖励图标)", [HOME], case_entry),
    ("②可领检测(4 行, 首行位置)", [PANEL], case_rows),
    ("③面板正向判据(开/未开)", [PANEL], case_judge),
    ("④压暗帧识别(255x0.5 遮罩)", [DIM], case_dim),
    # holds: 轮询期间**没有点击**, 帧不会自己前进 → 用时间驱动让压暗帧各停 1.2s 后翻页
    #        (idx 1/2 是两张压暗帧, 共 2.4s > 首窗 6s 内的前 4 探, 面板在第 3~4 探出现)
    ("⑤⭐转场慢到面板(压暗期不点, 最终成功)", [HOME, DIM, DIM, NOTHING, HOME],
     case_slow_panel, {1: 1.2, 2: 1.2}),
    ("⑥面板始终不开(该失败才失败)", [HOME, DIM, DIM, DIM, DIM, DIM, DIM, DIM], case_never_opens),
    ("⑦无可领=做到当前边界(不算失败)", [NOTHING, HOME], case_nothing),
    ("⑧dry 零点击零写盘", [HOME], case_dry),
    ("⑨并发锁互斥", [HOME], case_lock),
]


def ensure_fixtures() -> bool:
    need = [HOME, PANEL, NOTHING, DIM]
    missing = [f for f in need if not (SHOTS_DIR / f).is_file()]
    if missing:
        print(f"[SKIP] 缺真帧夹具: {missing}")
        return False
    return True


if __name__ == "__main__":
    if not ensure_fixtures():
        raise SystemExit(0)
    st.run_one("claim_reward 离线自检（判据/转场/无可领边界）", SCENES)
