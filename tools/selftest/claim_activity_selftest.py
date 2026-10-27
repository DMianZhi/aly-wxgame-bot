#!/usr/bin/env python
"""离线自检: claim_activity（活跃度奖励）—— 零消耗，不碰游戏窗口。

夹具(实探真帧):
    HOME  = "_act2_act2_home.png"               首页(顶栏四图标)
    PANEL = "_cap_capwork_active_panel.png"     活跃度面板(812x1518, 「一键领取」灰着)

覆盖:
    ① 入口定位: act_entry 在首页命中 (187,225)±8
    ② 面板正向判据: panel_open(首页)=False / panel_open(面板)=True，
       且面板帧上 act_claim 不命中（灰钮 = 「无可领」分支的判据）
    ③ dry 零点击零写盘; ④ 并发锁互斥

⚠ 2026-10-27 换夹具: 原 PANEL 夹具 `_rw1_probe_icon2.png` 已不在 shots/ 里 →
  整个自检被 ensure_fixtures 判 SKIP（静默不跑）。现改用还活着的
  `_cap_capwork_active_panel.png`：那天活跃度 18 →「一键领取」是灰的，
  所以**橙钮坐标**这条断言没有真帧可验（只能靠实跑覆盖），改为验「灰钮→无可领」。

用法:
    uv run python tools/selftest/claim_activity_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402

from wb import kit, selftest_kit as st  # noqa: E402
from wb.cfg import SHOTS_DIR  # noqa: E402
from wb.selftest_kit import FakeRect  # noqa: E402
from tools.cases import claim_activity as ca  # noqa: E402

HOME = "_act2_act2_home.png"
PANEL = "_cap_capwork_active_panel.png"

# act_entry 模板裁自基准 (258,188) 64x74 → 基准中心 (290,225)。
# ⚠ 这张 812x1518 夹具(2026-10 早期版本帧)顶栏比基准低 ~11px，实测命中 (292,236)；
#   实跑 818x1507 命中 (294,224)（与基准一致）。两处都在图标内，按夹具取值免假红。
C_ENTRY = (292, 236)


def _frame(name: str, dry: bool = True) -> kit.Screen:
    img = cv2.imread(str(SHOTS_DIR / name))
    assert img is not None, f"缺夹具 {name}"
    h, w = img.shape[:2]
    sc = kit.Screen(FakeRect(0, 0, w, h), th=ca.TH, dry=dry, prefix="act_")
    import wb.bot as _bot
    _bot.grab_window = lambda rect, _i=img: _i
    return sc


def case_entry(rp):
    """① 入口定位。"""
    sc = _frame(HOME)
    e = sc.find(ca.ENTRY_TPL)
    good = e is not None and abs(e[0] - C_ENTRY[0]) <= 8 and abs(e[1] - C_ENTRY[1]) <= 8
    return good, f"活跃度图标={e and (e[0], e[1])} (期望 {C_ENTRY}±8)"


def case_panel(rp):
    """② 面板正向判据 + 「灰钮=无可领」判据。

    ⚠ 顺序不能反: _frame 是**全局**替换 grab_window，先建帧再判定，否则拿到的是后一张图。
    """
    on_home = ca.panel_open(_frame(HOME))
    p = _frame(PANEL)
    on_panel = ca.panel_open(p)
    btn = p.find(ca.CLAIM_TPL)
    good = (on_home is False) and (on_panel is True) and (btn is None)
    return good, (f"首页判面板={on_home}(期望 False) 面板判面板={on_panel}(期望 True) "
                  f"灰钮 act_claim={btn and (btn[0], btn[1])}(期望 None)")


def case_dry(rp):
    """③ dry: 零点击零写盘。"""
    sc = _frame(HOME)
    sc2 = kit.Screen(sc.rect, th=ca.TH, dry=True, prefix="act_")
    import wb.bot as _bot
    img = cv2.imread(str(SHOTS_DIR / HOME))
    _bot.grab_window = lambda rect, _i=img: _i
    ok = ca.run(sc2, kit.Args(dry=True))
    return ok and not rp.real_clicks and not rp.shots, \
        f"dry run={ok} 点击={rp.real_clicks}(期望空) 写盘={rp.shots}(期望空)"


def case_lock(_rp):
    """④ 并发锁互斥。"""
    name = "claim_activity_selftest_probe"
    with kit.single_instance(name, ttl=60) as g1:
        with kit.single_instance(name, ttl=60) as g2:
            good = g1 is True and g2 is False
    with kit.single_instance(name, ttl=60) as g3:
        good = good and g3 is True
    return good, f"首锁={g1} 二锁={g2}(期望 False) 释放后可拿={g3}"


SCENES = [
    ("①入口定位(顶栏第②图标)", [HOME], case_entry),
    ("②面板正向判据/灰钮无可领", [HOME, PANEL], case_panel),
    ("③dry 零点击零写盘", [HOME], case_dry),
    ("④并发锁互斥", [HOME], case_lock),
]


def ensure_fixtures() -> bool:
    need = [HOME, PANEL]
    missing = [f for f in need if not (SHOTS_DIR / f).is_file()]
    if missing:
        print(f"[SKIP] 缺真帧夹具: {missing}")
        return False
    return True


if __name__ == "__main__":
    if not ensure_fixtures():
        raise SystemExit(0)
    st.run_one("claim_activity 离线自检（入口/面板判据/无可领）", SCENES)
