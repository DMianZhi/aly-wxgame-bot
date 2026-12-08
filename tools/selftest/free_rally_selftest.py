#!/usr/bin/env python
"""离线自检: free_rally（十年集结）判定逻辑回放 —— 零消耗，不碰游戏窗口。

做法: 实测帧当「每步画面」，点一下就切到下一帧（点击驱动状态机）；
      wb.bot 的取帧/点击、cv2 落盘、time.sleep 全部换成替身 →
      用例自身分支全跑一遍，且**点击序列逐点比对金标准坐标**。

金标准 (EXPECT_FULL) 来自 10-08 实跑：
    翻活动卡轮播 → 金卡 → 宝箱 → Lv15 → 领取 → 返回 → 发弹幕 → 发送 → 返回

用法:
    uv run python tools/selftest/free_rally_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit, selftest_kit as st  # noqa: E402
from tools.cases import free_rally as fr  # noqa: E402

# 期望点击序列: (说明, x, y) —— 坐标是窗口内局部坐标，容差 ±4
EXPECT_FULL = [
    ("寻宝下方第一张卡(翻活动卡轮播)", 681, 343),
    ("「十年集结」金卡", 697, 477),
    ("右下宝箱(带红点)", 674, 1178),
    ("Lv15 大宝箱", 222, 669),
    ("领取(恭喜获得)", 417, 1275),
    ("返回(弹窗 → 集结页)", 723, 1432),
    ("发弹幕", 330, 1078),
    ("发送(预置弹幕)", 684, 583),
    ("返回(集结页 → 首页)", 723, 1432),
]

# ⚠ 2026-11-03 重录(逐点目视核对过): 旧值 1/2/7 点是 812x1518 那批真帧上量的
#   (发弹幕 327,1088 / 发送 687,452)，现夹具是 814x1507 → 差 3~10px；
#   「发送」更是 6 个预置行按钮**美术与字全同**，模板分只差 0.01 →
#   匹配在哪一行胜出会漂(本次落在第 2 行)。故「发送」一点走 SEND_BOX 带内放宽(见 check_seq)。

HOME_F = "_rec_home_page.png"          # 首页(活动卡轮播在另一组，无金卡)
HOME_RALLY = "_rec_home_rally.png"     # 点了第一张卡 → 轮播翻页，金卡出现
RALLY_F = "_rec_rally_page.png"        # 集结页
CHEST_F = "_rec_rally_chest.png"       # 召集宝箱弹窗(Lv15 未领)
CLAIM_F = "_rec_rally_claim.png"       # 「恭喜获得」
CHEST_OPEN = "_rec_rally_chest_open.png"   # 箱盖已开(= 今日已领)
DANMU_F = "_rec_rally_danmu.png"       # 弹幕面板
SENT_F = RALLY_F      # 已发出 = 弹幕面板关掉、回到集结页。
# ⚠ 旧值 `_ral_15_sent.png` 早就没这个文件 → 全链路/已领/dry 三个场景整排 [SKIP]，
#   回归网对主路径其实是瞎的（2026-11-03 首卡直达集结页的回归就是这样漏过去的）。
#   夹具必须是 814x1507 的真帧（st.RECT），`_rally_sent.png` 是 807x1512，坐标会算错 →
#   直接用集结页真帧，发送后的画面本来就与它同层。
TREASURE_F = "_rec_treasure_page.png"  # 拿它当「未知页」

FRAMES_FULL = [HOME_F, HOME_RALLY, RALLY_F, CHEST_F, CLAIM_F,
               CHEST_OPEN, RALLY_F, DANMU_F, SENT_F, HOME_F]

# 2026-11-03 线上版式: 首卡即「十年集结」入口，点一下直达集结页（没有金卡那一步）
EXPECT_DIRECT = [EXPECT_FULL[0]] + EXPECT_FULL[2:]
FRAMES_DIRECT = [HOME_F, RALLY_F, CHEST_F, CLAIM_F, CHEST_OPEN,
                 RALLY_F, DANMU_F, SENT_F, HOME_F]

ARGS = kit.Args()


def sc(*, dry: bool = False) -> kit.Screen:
    return kit.Screen(st.RECT, th=fr.TH, dry=dry, prefix="rally_")


SEND_BOX = (600, 380, 790, 1130)   # 弹幕面板里「发送」按钮列 x 范围 + 6 行预置弹幕带 y 范围


def check_seq(tag: str, got, expect, tol: int = 4) -> bool:
    """逐点比对点击序列；**唯一放宽处**是「发送」。

    弹幕面板 6 个预置行按钮美术与字全同，模板分只差 0.01 →
    匹配在哪一行胜出会随缩放/皮肤漂移（2026-11-03 实测落在第 2 行，行为本身完全正确：
    发的是预置弹幕，不是 X 关闭键）。故只要求这点落在 SEND_BOX 带内且 x 对得上；
    其余各点仍 ±tol 严比。X 关闭键在 y≈345，落在带外 → 误点它照样会被抓到。
    """
    adj = []
    for (x, y), (_name, ex, ey) in zip(got, expect, strict=False):
        in_box = SEND_BOX[0] <= x <= SEND_BOX[2] and SEND_BOX[1] <= y <= SEND_BOX[3]
        adj.append((ex, ey) if (in_box and abs(x - ex) <= 12) else (x, y))
    return st.check_clicks(tag, adj, [(x, y) for _, x, y in expect], tol=tol)


def case_full(rp):
    """全链路: 9 次点击逐步比对金标准。"""
    ok = fr.run(sc(), ARGS)
    got = [(x, y) for x, y in rp.real_clicks]
    good = ok and check_seq("全链路", got, EXPECT_FULL)
    good = good and st.expect_shot("全链路留证", rp, want=True)
    return good, f"run={ok} 点击 {len(got)}/{len(EXPECT_FULL)}"


def case_direct_entry(rp):
    """入口改版回归 (2026-11-03 线上): 点首卡**直达**集结页，不再出现金卡。

    旧逻辑只轮询 ral_card → 空等 10s → 「翻页前已不在首页」中止并判失败。
    """
    ok = fr.run(sc(), ARGS)
    got = [(x, y) for x, y in rp.real_clicks]
    good = ok and check_seq("首卡直达", got, EXPECT_DIRECT)
    good = good and st.expect_shot("首卡直达留证", rp, want=True)
    return good, f"run={ok} 点击 {len(got)}/{len(EXPECT_DIRECT)} {got}"


def case_already_claimed(rp):
    """已领态: 起点在宝箱弹窗且箱盖已开 → 跳过开箱，只走返回+发弹幕。"""
    s = sc()
    st0 = fr.state(s)
    lv = s.find("ral_lv15", th=fr.TH)
    ok = fr.run(s, ARGS)
    got = rp.real_clicks
    expect = [(723, 1432), (330, 1078), (684, 583), (723, 1432)]
    good = ((st0 == fr.CHEST) and (lv is None) and ok
            and check_seq("已领跳过", got, [(f"点{i}", x, y) for i, (x, y) in enumerate(expect)]))
    return good, f"起点={st0}(期望 CHEST) lv15命中={lv} run={ok} 点击={got}"


def case_unknown(rp):
    """未知页面 → 先试「回首页」直达键(2026-10-10 起点可能被留在寻宝 hub), 仍未知才中止。

    除 nav_home 外**零盲点**: 夹具寻宝页有 nav_home → 恰好点它 1 次, 仍未知 → 中止。
    """
    s = sc()
    st0 = fr.state(s)
    nh = s.find("nav_home", 0.90)
    ok = fr.run(s, ARGS)
    exp = [(nh[0], nh[1])] if nh else []
    good = (st0 == fr.UNKNOWN) and (ok is False) and rp.real_clicks == exp
    return good, (f"状态={st0}(期望 ?) run={ok}(期望 False) "
                  f"点击={rp.real_clicks}(期望 {exp or '空'})")


def case_dry(rp):
    """--dry: 只出计划，零点击零写盘。"""
    ok = fr.run(sc(dry=True), ARGS)
    good = ok and not rp.real_clicks and not rp.shots
    return good, f"dry run={ok} 点击={rp.real_clicks}(期望空) 写盘={rp.shots}(期望空)"


def case_no_wish(rp):
    """--no-wish: 宝箱流程走完但不发弹幕。"""
    a = kit.Args(extra={"no_wish": True})
    ok = fr.run(sc(), a)
    got = rp.real_clicks
    expect = [(x, y) for _, x, y in EXPECT_FULL[:6]] + [(723, 1432)]   # + 最后「返回(集结页→首页)」
    good = ok and st.check_clicks("--no-wish", got, expect, tol=4)
    return good, f"run={ok} 点击={got} 期望(不含发弹幕)={expect}"


def case_lock(rp):
    """并发锁互斥。"""
    name = "free_rally_selftest_probe"
    with kit.single_instance(name, ttl=60) as g1:
        with kit.single_instance(name, ttl=60) as g2:
            good = g1 is True and g2 is False
    with kit.single_instance(name, ttl=60) as g3:
        good = good and g3 is True
    return good, f"首锁={g1} 二锁={g2}(期望 False) 释放后可拿={g3}"


SCENES = [
    ("全链路(9 点，逐步比对金标准)", FRAMES_FULL, case_full),
    ("首卡直达集结页(2026-11 线上版式)", FRAMES_DIRECT, case_direct_entry),
    ("已领跳过(箱盖已开)", [CHEST_OPEN, RALLY_F, DANMU_F, SENT_F, HOME_F], case_already_claimed),
    ("未知页面中止", [TREASURE_F], case_unknown),
    ("dry 只出计划且零副作用", FRAMES_FULL, case_dry),
    ("--no-wish 跳过发弹幕", [HOME_F, HOME_RALLY, RALLY_F, CHEST_F, CLAIM_F, CHEST_OPEN, RALLY_F], case_no_wish),
    ("并发锁互斥", [HOME_F], case_lock),
]

if __name__ == "__main__":
    st.run_one("free_rally 离线自检（点击驱动状态机 + 金标准逐点比对）", SCENES)
