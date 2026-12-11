#!/usr/bin/env python
"""离线自检: guild_boss（战队 BOSS 征讨）—— 零消耗，不碰游戏窗口。

夹具: 真帧全部来自今天实跑(814x1507 客户区，与自检 RECT 同尺寸 → 黄金坐标=帧坐标)。
    首页 `_home_now.png` / 战队页 `_expl_expl_guildpage.png`
    / 征讨页·未达 `_expl_expl_bossguild.png`(开战前今日伤害 0) / 征讨页·可领 `_expl_expl_after_ok.png`
    / 征讨页·已领 `_expl_expl_claim2.png` / 恭喜获得弹层 `_expl_expl_claim1.png`
    / 结算页 `_expl_expl_w6.png` / 局内 `_expl_expl_inbattle.png`
    —— 三态都是**真帧**(不必合成): 实测 未达 红点0/绿勾0、可领 红点65、已领 绿勾486。
  唯一合成: `_ts_gbb_unknown.png`(纯深色 = 未知页)。

覆盖:
    ① 判层专场: 8 张逐帧判对 —— 含**局内帧必须判 UNKNOWN**(不然 enter_page 会在局内瞎点)、
       弹层不冒充征讨页(全屏暗幕把 gb_go 压到 0.407)
    ② 50M 槽三态: 未达=红点0/绿勾0=pending / 可领(红点)=claim / 已领(绿勾)=claimed
    ③ 前提闸门: 「奖励等级 MAX」在征讨页命中；**结算页必须被 0.90 阈值挡住**
       (结算页有「MAX 100%」进度条，gb_max 实测 0.79 假命中 —— 本用例最容易翻的车)
    ④ 开局已可领 → 先领掉(领奖不占次数) → 再打满 3 次出击 + 全链路点击比对
    ⑤ 今日已领(绿勾) → 照样打满 3 次出击(2026-11-13 用户口径: 出击 1 次改 3 次)
    ⑥ 未达 → 出击 → 第 2 次达标就领 → 第 3 次照打 / 未达 ×3 → 打满收工 + 留证
    ⑦ 真 sortie: 点出击 → 「离开征讨页」闸门 → 局内跑到超时；卡在征讨页 → 停手留证；
       出击被吞(征讨页闪回) → 必须重点，不能白记一次出击
    ⑧ 结算页点「确定」→ 回征讨页
    ⑨ 未知页零点击 / dry 零点击零写盘 / 并发锁
    ⑫ 2026-12-04 改版专项: 结算页「确定结算」(gb_ok_v2) / 奖励槽三态(黄线+绿勾)

用法:
    uv run python tools/selftest/guild_boss_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from wb import kit, selftest_kit as st  # noqa: E402
from wb.cfg import SHOTS_DIR  # noqa: E402
from tools.cases import guild_boss as gb  # noqa: E402

HM = "_home_now.png"                    # 真帧: 首页(814x1507, 与自检 RECT 同尺寸)
GD = "_expl_expl_guildpage.png"         # 真帧: 战队页
P1 = "_expl_expl_after_ok.png"          # 真帧: 征讨页(50M 可领)
P2 = "_expl_expl_claim2.png"            # 真帧: 征讨页(50M 已领)
POP = "_expl_expl_claim1.png"           # 真帧: 恭喜获得弹层
DN = "_expl_expl_w6.png"                # 真帧: 结算页「挑战完成」
BAT = "_expl_expl_inbattle.png"         # 真帧: 局内
PEND = "_expl_expl_bossguild.png"       # 真帧: 征讨页·开战前(今日伤害 0)= 未达 50M
ARG = "_gb_armed.png"                 # 真帧: 征讨页 + 「本期战术武装」推荐弹窗(2026-10-14)
PAG2 = "_gb_armed_after.png"          # 真帧: 点「知道了」关掉弹窗后的征讨页(同一次实测)
GS = "_gb_notice.png"                 # 真帧: 公示期征讨页(出击灰键 + 「公示期无法进行战队BOSS征讨」)
UNK = "_ts_gbb_unknown.png"             # 合成: 纯深色未知页
LAYERS = [HM, GD, P1, P2, POP, DN, BAT, UNK]

# 黄金点击坐标（帧坐标 = 客户区坐标，容差 ±6）:
#   C_ENTRY 实测 _home_now.png 上 gd_entry 命中中心；C_GB_ENTRY/C_GO/C_OK 是模板裁框中心；
#   C_D50  = 基准(725,1195) 经 ref_to_client(814,1507) → (707,1184)，即实帧上量的钻石 icon 中心；
#   C_CLAIM = claim_btn 在真弹层帧上的命中中心。
C_ENTRY = (699, 1051)
C_GB_ENTRY = (509, 601)
C_GO = (420, 1379)
C_D50 = (707, 1184)
C_OK = (422, 1397)
C_CLAIM = (417, 1280)
C_SKILL = (721, 1288)   # wb.battle 的技能**兜底坐标**(本模式技能键换皮 → 模板不中即走兜底)


def _sc(dry: bool = False) -> kit.Screen:
    # RECT 用夹具帧的真实客户区尺寸 → 帧坐标==客户区坐标，黄金坐标可直接比对
    return kit.Screen((0, 0, 814, 1507), th=gb.TH, dry=dry, prefix="gbb_")


def _stub_sortie(calls: list, rp):
    """出击桩: 每次调用推进一格画面(模拟「打完一次回征讨页，伤害变了」)。

    只测 run() 的循环决策(3 次上限/未达继续/达标就领)，真局内由 boss_mode 自检覆盖。
    返回真身，用例 finally 里恢复。
    """
    real = gb.sortie

    def fake(sc):
        calls.append(rp.idx)
        rp.idx += 1
        return True

    gb.sortie = fake
    return real


def case_layers(rp):
    """① 判层专场: 8 张真帧/合成帧逐帧判对。"""
    sc = _sc()
    want = [gb.HOME, gb.GUILD, gb.PAGE, gb.PAGE, gb.POPUP, gb.DONE, gb.UNKNOWN, gb.UNKNOWN]
    bad = []
    for i, (f, exp) in enumerate(zip(LAYERS, want, strict=False)):
        rp.idx = i
        got = gb.page(sc)
        print(f"  [{'ok  ' if got == exp else '!!  '}] {f:26s} -> {got:8s} (期望 {exp})")
        if got != exp:
            bad.append(f"{f}:{got}!={exp}")
    return not bad, f"判层失败项={bad or '无'}"


def case_states(rp):
    """② 50M 槽三态: 红点=可领 / 绿勾=已领 / 都没有=未达。"""
    sc = _sc()
    bad = []
    for i, (f, exp) in enumerate(((P1, "claim"), (P2, "claimed"), (PEND, "pending"))):
        rp.idx = i
        got = gb.reward_state(sc)
        print(f"  [{'ok  ' if got == exp else '!!  '}] {f:26s} -> {got:8s} (期望 {exp})")
        if got != exp:
            bad.append(f"{f}:{got}")
    return not bad, f"三态失败项={bad or '无'}"


def case_gate(rp):
    """③ 前提闸门: 征讨页命中「奖励等级 MAX」；结算页必须被 0.90 挡住。"""
    sc = _sc()
    rp.idx = 0
    on_page = gb._find(sc, "gb_max", gb.TH_MAX)
    rp.idx = 1
    on_done = gb._find(sc, "gb_max", gb.TH_MAX)
    print(f"  [{'ok  ' if on_page else '!!  '}] 征讨页 gb_max@{gb.TH_MAX} = {on_page}")
    print(f"  [{'ok  ' if on_done is None else '!!  '}] 结算页 gb_max@{gb.TH_MAX} = {on_done}"
          f" (该页有 MAX 100% 进度条，必须挡住)")
    return bool(on_page) and on_done is None, f"征讨页={on_page} 结算页={on_done}"


def case_claim_now(rp):
    """④ 开局 50M 已可领 → 先领掉(领奖不占出击次数) → 再打满 3 次。"""
    calls: list = []
    real = _stub_sortie(calls, rp)
    try:
        ok = gb.run(_sc(), kit.Args())
    finally:
        gb.sortie = real
    expect = [C_ENTRY, C_GB_ENTRY, C_D50, C_CLAIM]
    clicks_ok = st.check_clicks("开局已可领→先领再打满", rp.real_clicks, expect)
    n = len(rp.real_clicks)
    m = len(calls)
    print(f"[{'ok  ' if n == 4 else '!!  '}] 点击 {n} 次 (期望 4 = 进场 2 + 领奖 2)")
    print(f"[{'ok  ' if m == gb.MAX_TRIES else '!!  '}] 出击 {m} 次 (期望 {gb.MAX_TRIES}: 领完照打)")
    return ok and clicks_ok and n == 4 and m == gb.MAX_TRIES, \
        f"run={ok} 点击={rp.real_clicks} 出击={m}"


def case_already(rp):
    """⑤ 今日已领(绿勾) → 照样打满 3 次(出击次数要打完, 领奖不占次数)。"""
    calls: list = []
    real = _stub_sortie(calls, rp)
    try:
        ok = gb.run(_sc(), kit.Args())
    finally:
        gb.sortie = real
    clicks_ok = st.check_clicks("今日已领→打满出击", rp.real_clicks, [C_ENTRY, C_GB_ENTRY])
    m = len(calls)
    print(f"[{'ok  ' if m == gb.MAX_TRIES else '!!  '}] 出击 {m} 次 (期望 {gb.MAX_TRIES})")
    return ok and clicks_ok and m == gb.MAX_TRIES, f"run={ok} 点击={rp.real_clicks} 出击={m}"


def case_tries_claim(rp):
    """⑥ 未达 → 继续出击 → 第 2 次达标就领 → 领完第 3 次照打。"""
    calls: list = []
    real = _stub_sortie(calls, rp)
    try:
        ok = gb.run(_sc(), kit.Args())
    finally:
        gb.sortie = real
    expect = [C_ENTRY, C_GB_ENTRY, C_D50, C_CLAIM]
    clicks_ok = st.check_clicks("未达→出击→达标就领", rp.real_clicks, expect)
    n = len(calls)
    print(f"[{'ok  ' if n == gb.MAX_TRIES else '!!  '}] 出击 {n} 次 "
          f"(期望 {gb.MAX_TRIES}: 第 2 次达标领奖, 第 3 次照打)")
    return ok and clicks_ok and n == gb.MAX_TRIES, f"run={ok} 出击={n} 点击={rp.real_clicks}"


def case_tries_stop(rp):
    """⑥b 3 次都未达 50M → 打满即收工(False 报未达) + 留证。"""
    calls: list = []
    real = _stub_sortie(calls, rp)
    try:
        ok = gb.run(_sc(), kit.Args())
    finally:
        gb.sortie = real
    n = len(calls)
    shot = st.expect_shot("未达 3 次留证", rp, True)
    print(f"[{'ok  ' if n == gb.MAX_TRIES else '!!  '}] 出击 {n} 次 (期望 {gb.MAX_TRIES})")
    print(f"[{'ok  ' if not ok else '!!  '}] run={ok} (期望 False: 3 次打满仍没到 50M → 报未达)")
    return (n == gb.MAX_TRIES) and (not ok) and shot, f"出击={n} run={ok} 留证={rp.shots}"


def case_sortie_real(rp):
    """⑦ 真 sortie: 点出击 → 离开征讨页闸门 → 局内跑到超时(FIGHT_TIMEOUT 改小控预算)。

    局内会按节拍点技能 —— 本模式技能键换皮，battle_skill 模板不命中 → 走兜底坐标，
    所以「第一次点击=出击，其余全是技能兜底点」就是正确形状(技能次数随超时长短而变，
    故只校验形状不校验个数)。
    """
    old = gb.FIGHT_TIMEOUT
    gb.FIGHT_TIMEOUT = 6
    try:
        ok = gb.sortie(_sc())
    finally:
        gb.FIGHT_TIMEOUT = old
    got = rp.real_clicks
    first_ok = bool(got) and abs(got[0][0] - C_GO[0]) <= 6 and abs(got[0][1] - C_GO[1]) <= 6
    rest_ok = all(abs(x - C_SKILL[0]) <= 6 and abs(y - C_SKILL[1]) <= 6 for x, y in got[1:])
    print(f"[{'ok  ' if first_ok else '!!  '}] 首次点击=出击 {got[:1]}")
    print(f"[{'ok  ' if rest_ok else '!!  '}] 其余 {len(got) - 1} 次都是局内技能点(兜底 {C_SKILL})")
    print(f"[{'ok  ' if not ok else '!!  '}] 局内不回征讨页 → 超时 sortie={ok} (期望 False)")
    return first_ok and rest_ok and (not ok), f"sortie={ok} 点击={got} 留证={rp.shots}"


def case_sortie_swallowed(rp):
    """⑦c 出击被吞（点完征讨页消失一拍又回来）→ 必须**重点**，不能白记一次出击。

    ⭐ 2026-12-11 用户抓到: 第 2 次出击 3 秒就走完「进局内→征讨结束」，实际那一仗
      根本没开打（点击压在领取弹窗的收场动画上被吞），于是「今日还有一次机会没出击」。
      夹具用 holds 让 POP 只停 0.3s 再自动回征讨页 —— 正是「消失一拍又出现」的形状。
    """
    old_t = gb.FIGHT_TIMEOUT
    gb.FIGHT_TIMEOUT = 6
    try:
        ok = gb.sortie(_sc())
    finally:
        gb.FIGHT_TIMEOUT = old_t
    got = rp.real_clicks
    go_hits = [p for p in got if abs(p[0] - C_GO[0]) <= 6 and abs(p[1] - C_GO[1]) <= 6]
    print(f"[{'ok  ' if len(go_hits) == 2 else '!!  '}] 出击点了 {len(go_hits)} 次 (期望 2: 被吞后重点)")
    print(f"[{'ok  ' if not ok else '!!  '}] 局内不回征讨页 → 超时 sortie={ok} (期望 False)")
    return len(go_hits) == 2 and (not ok), f"出击={len(go_hits)} sortie={ok} 点击={got}"

def case_sortie_stuck(rp):
    """⑦b 点出击后仍停在征讨页(次数用尽/网络慢) → 停手 + 留证，不进局内白等。"""
    ok = gb.sortie(_sc())
    clicks_ok = st.check_clicks("出击卡页", rp.real_clicks, [C_GO])
    shot = st.expect_shot("出击未开打留证", rp, True)
    return clicks_ok and (not ok) and shot, f"sortie={ok} 点击={rp.real_clicks} 留证={rp.shots}"


def case_finish(rp):
    """⑧ 结算页「确定」→ 回征讨页。"""
    ok = gb.finish_result(_sc())
    clicks_ok = st.check_clicks("结算页确定", rp.real_clicks, [C_OK])
    return ok and clicks_ok, f"finish={ok} 点击={rp.real_clicks}"


def case_unknown(rp):
    """⑨ 未知页中止: 零点击。"""
    ok = gb.run(_sc(), kit.Args())
    safe = not rp.real_clicks
    print(f"[{'ok  ' if safe else '!!  '}] 未知页点击 {len(rp.real_clicks)} 次 (期望 0)")
    return (not ok) and safe, f"run={ok}(期望 False) 点击={rp.real_clicks}"


def case_dry(rp):
    """⑨b dry: 零点击零写盘。"""
    ok = gb.run(_sc(dry=True), kit.Args(dry=True))
    good = ok and not rp.real_clicks and not rp.shots
    return good, f"dry run={ok} 点击={rp.real_clicks}(期望空) 写盘={rp.shots}(期望空)"


def case_lock(rp):
    """⑨c 并发锁互斥。"""
    name = "guild_boss_selftest_probe"
    with kit.single_instance(name, ttl=60) as g1:
        with kit.single_instance(name, ttl=60) as g2:
            good = g1 is True and g2 is False
    with kit.single_instance(name, ttl=60) as g3:
        good = good and g3 is True
    return good, f"首锁={g1} 二锁={g2}(期望 False) 释放后可拿={g3}"


SCENES = [
    ("①判层专场(局内必须 UNKNOWN)", LAYERS, case_layers),
    ("②50M 槽三态", [P1, P2, PEND], case_states),
    ("③前提闸门(结算页必须挡住)", [P1, DN], case_gate),
    ("④开局已可领→先领再打满 3 次", [HM, GD, P1, POP, P2, P2, P2, P2], case_claim_now),
    ("⑤今日已领→照样打满 3 次", [HM, GD, P2, P2, P2, P2], case_already),
    ("⑥未达→出击→达标就领→第 3 次照打",
     [HM, GD, PEND, PEND, P1, POP, P2, P2], case_tries_claim),
    ("⑥b 未达×3→打满收工+留证", [HM, GD, PEND, PEND, PEND, PEND], case_tries_stop),
    ("⑦真 sortie: 出击→局内超时", [P1] + [BAT] * 40, case_sortie_real),
    ("⑦b 出击后卡在征讨页→停手留证", [P1, P1, P1], case_sortie_stuck),
    ("⑧结算页点确定→回征讨页", [DN, P1], case_finish),
    ("⑨未知页零点击", [UNK], case_unknown),
    ("⑨b dry 零点击零写盘", [P1], case_dry),
    ("⑨c 并发锁互斥", [P1], case_lock),
]


def ensure_fixtures() -> bool:
    """合成夹具按需生成（缺真帧则整份自检失去意义 → 直接跳过）。"""
    for f in (HM, GD, PEND, P1, P2, POP, DN, BAT):
        if not (SHOTS_DIR / f).is_file():
            print(f"[SKIP] 缺真帧夹具 {f}")
            return False
    if not (SHOTS_DIR / UNK).is_file():
        cv2.imwrite(str(SHOTS_DIR / UNK), np.full((1507, 814, 3), 16, np.uint8))
        print(f"[生成] {UNK}（合成: 纯深色，不含任何页面标志）")
    return True


def case_armed_page(rp):
    """⑩ 「本期战术武装」推荐弹窗在场 → 必须判 ARMED（旧代码会误判 PAGE）。

    ⭐ 2026-10-14 回归: 每期征讨开启(如新的一周)进页会弹这个推荐弹窗，它**遮住
      gb_max(奖励等级 MAX)那一行**、但底部「出击」还露在外(gb_go≈0.99) → 旧判层
      判成 PAGE → 接着 gb_max 不命中 → 误判「奖励等级不是 MAX」直接停手。
      留证 _guildboss_page_state.png / _guildboss_not_max.png 实测标题 0.98/0.97 就是它。
    """
    sc = _sc()
    p = gb.page(sc)
    print(f"[{'ok  ' if p == gb.ARMED else '!!  '}] page={p} (期望 ARMED)")
    return p == gb.ARMED, f"page={p}"


def case_armed_close(rp):
    """⑩b 点「知道了」关掉弹窗 → 回到征讨页，且 gb_max 恢复命中(=确实是 MAX 号)。"""
    sc = _sc()
    ok = gb.enter_page(sc)
    p = gb.page(sc)
    mx = gb._find(sc, "gb_max", gb.TH_MAX)
    good1 = ok and p == gb.PAGE
    print(f"[{'ok  ' if good1 else '!!  '}] enter_page={ok} page={p} (期望 True / PAGE)")
    print(f"[{'ok  ' if mx else '!!  '}] gb_max={None if mx is None else round(mx[2], 3)} "
          f"(期望 ≥{gb.TH_MAX}: 关掉遮挡后必须恢复)")
    return good1 and mx is not None, \
        f"page={p} gb_max={None if mx is None else round(mx[2], 3)}"


ARMED_SCENES = [
    ("⑩ 武装推荐弹窗 → 判 ARMED（旧代码误判 PAGE）", [ARG], case_armed_page),
    ("⑩b 点「知道了」关弹窗 → 回征讨页 + gb_max 恢复", [ARG, PAG2], case_armed_close),
]

def case_notice_page(rp):
    """⑪ 公示期征讨页 → 必须判 NOTICE（旧代码判 UNKNOWN → 白点两次返回 + exit=1）。

    ⭐ 2026-10-27 回归: 每期结束到下一期开启之间是「公示期」—— 出击键变灰**不命中**
      (gb_go=None)、50M 奖励槽整排消失(换成一行「公示期无法进行战队BOSS征讨」)。
      旧判层四种标志全不中 → UNKNOWN。留证 _guildboss_unknown_page.png。
    """
    sc = _sc()
    p = gb.page(sc)
    n = gb._find(sc, "gb_notice", gb.TH_NOTICE)
    go = gb._find(sc, "gb_go")
    print(f"[{'ok  ' if p == gb.NOTICE else '!!  '}] page={p} (期望 NOTICE)")
    print(f"[{'ok  ' if n else '!!  '}] gb_notice={None if n is None else round(n[2], 3)} "
          f"(期望 ≥{gb.TH_NOTICE})  gb_go={go} (灰键必须不命中)")
    return p == gb.NOTICE and n is not None and go is None, \
        f"page={p} notice={None if n is None else round(n[2], 3)} go={go}"


def case_notice_fallback(rp):
    """⑪b 提示行模板失灵时的兜底: gb_max 命中 + 出击/结算页都不在 → 仍判 NOTICE。

    兜底的意义: 长文本模板对缩放的容忍度有限(窗口尺寸变化时可能掉到阈值下)，
    而「奖励等级 MAX 这行在、出击却不在」本身就是「征讨页 + 出击不可用」的铁证。
    """
    real = gb.TH_NOTICE
    gb.TH_NOTICE = 2.0                     # 模拟模板完全不命中
    try:
        p = gb.page(_sc())
    finally:
        gb.TH_NOTICE = real
    print(f"[{'ok  ' if p == gb.NOTICE else '!!  '}] page={p} (期望 NOTICE: 由 gb_max 兜底)")
    return p == gb.NOTICE, f"page={p}"


def case_notice_run(rp):
    """⑪c 公示期跑 run(): 一次点击都不该有，且**返回 True**(无仗可打 ≠ 失败)。"""
    ok = gb.run(_sc(), kit.Args())
    safe = not rp.real_clicks
    print(f"[{'ok  ' if ok else '!!  '}] run={ok} (期望 True: 公示期不算失败)")
    print(f"[{'ok  ' if safe else '!!  '}] 点击 {len(rp.real_clicks)} 次 (期望 0)")
    return ok and safe, f"run={ok} 点击={rp.real_clicks}"


NOTICE_SCENES = [
    ("⑪ 公示期征讨页 → 判 NOTICE（旧代码判 UNKNOWN）", [GS], case_notice_page),
    ("⑪b 提示行模板失灵 → gb_max 兜底判 NOTICE", [GS], case_notice_fallback),
    ("⑪c 公示期 run() → 零点击 + 收工(不算失败)", [GS], case_notice_run),
]


# ---------------------------------------------------------------- 2026-12-04 改版专项
# ⭐ 游戏更新: ① 结算页按钮「确定」→「确定结算」且从居中挪到右下(与「放弃本局」并排)
#    ② 征讨页奖励槽换皮: 三档奖励(15M 白银钥匙 / 30M 黄金钥匙 / 50M 钻石20)同排、
#       进度黄线横穿图标、**右上角红点没了**, 图标下移到 y≈1162..1250。
#    旧模板 gb_ok 在结算页只剩 0.612 → 点不动、卡在结算页白等 15s → exit=1;
#    旧三态判据(红点)恒为 0 → 可领态被误判「未达」→ 50M 档永不领取。
#    这四张帧都是改版后真帧(825x1507), 期望坐标按该尺寸标定。
N_DONE = "_gb_1204_done.png"             # 结算页: 挑战完成 + 放弃本局 / 确定结算
N_PEND = "_gb_1204_page_pending.png"     # 征讨页: 今日伤害 0(黄线未过 50M 图标) = 未达
N_CLAIM = "_gb_1204_page_claimable.png"  # 征讨页: 今日伤害 312.5M(黄线已过) = 可领
N_CLAIMED = "_gb_1204_page_claimed.png"  # 征讨页: 50M 已领(图标盖绿勾)
N_NOCNT = "_gb_1204_nocnt.png"           # 征讨页 + 「战队BOSS挑战次数不足」弹窗(今日次数用尽)
N_W, N_H = 825, 1507                     # 改版帧客户区尺寸
C_OK_N = (597, 1395)                     # 「确定结算」键中心(该帧客户区坐标)
C_GO_N = (425, 1379)                     # 「出击」键中心
C_NOCNT_OK = (424, 905)                  # 「次数不足」弹窗的「确认」键中心

def _sc_n(dry: bool = False) -> kit.Screen:
    return kit.Screen((0, 0, N_W, N_H), th=gb.TH, dry=dry, prefix="gbn_")

def case_n_done(rp):
    """⑫ 改版结算页 → 判 DONE, 且 gb_ok 变体(gb_ok_v2)必须命中。"""
    sc = _sc_n()
    p = gb.page(sc)
    ok = gb._find(sc, "gb_ok")
    done = gb._find(sc, "gb_done")
    print(f"[{'ok  ' if p == gb.DONE else '!!  '}] page={p} (期望 DONE)")
    print(f"[{'ok  ' if ok else '!!  '}] gb_ok={None if ok is None else round(ok[2], 3)}"
          f" (期望 ≥{gb.TH}: 旧模板 0.612 点不动)")
    print(f"[{'ok  ' if done else '!!  '}] gb_done={None if done is None else round(done[2], 3)}")
    return p == gb.DONE and ok is not None and done is not None, \
        f"page={p} gb_ok={None if ok is None else round(ok[2], 3)}"

def case_n_states(rp):
    """⑫b 改版奖励槽三态: 黄线未到=未达 / 黄线已过=可领 / 绿勾=已领。"""
    sc = _sc_n()
    bad = []
    for i, (f, exp) in enumerate(((N_PEND, "pending"), (N_CLAIM, "claim"), (N_CLAIMED, "claimed"))):
        rp.idx = i
        got = gb.reward_state(sc)
        print(f"  [{'ok  ' if got == exp else '!!  '}] {f:28s} -> {got:8s} (期望 {exp})")
        if got != exp:
            bad.append(f"{f}:{got}")
    return not bad, f"三态失败项={bad or '无'}"

def case_n_finish(rp):
    """⑫c 改版结算页点「确定结算」→ 回征讨页(点击落在按钮中心 ±6px)。"""
    ok = gb.finish_result(_sc_n())
    clicks_ok = st.check_clicks("改版结算页确定结算", rp.real_clicks, [C_OK_N])
    print(f"[{'ok  ' if ok else '!!  '}] finish_result={ok} (期望 True)")
    return ok and clicks_ok, f"finish={ok} 点击={rp.real_clicks}"

def case_n_nocnt(rp):
    """⑫d 次数用尽: 出击 → 弹「次数不足」→ 点确认 → sortie=False(不算开打)。

    ⚠ 2026-12-04 实跑踩到: 弹窗把整页压暗 → gb_go 掉到阈值下 → 旧代码当成「已进局内」,
      在弹窗上白跑一整轮局内循环, 最后拿压暗帧判 50M → 误报 pending → exit=1。
    """
    ok = gb.sortie(_sc_n())
    clicks_ok = st.check_clicks("次数不足弹窗", rp.real_clicks, [C_GO_N, C_NOCNT_OK])
    print(f"[{'ok  ' if not ok else '!!  '}] sortie={ok} (期望 False: 没开打)")
    return (not ok) and clicks_ok, f"sortie={ok} 点击={rp.real_clicks}"

class _ClickSpy:
    """只记点击的 Screen 替身（⑦c 用: 那条路径与画面无关，纯逻辑）。"""

    dry = False

    def __init__(self, finder) -> None:
        self.clicks: list[tuple[int, int]] = []
        self._finder = finder

    def click(self, hit, what: str = "", **_k) -> None:      # noqa: ARG002
        self.clicks.append((hit[0], hit[1]))

    def look(self, *names, **_k):
        return {n: self._finder(n) for n in names}


def case_sortie_swallow_logic(rp):      # noqa: ARG001
    """⑦c 出击被吞: gb_go 消失一拍又出现 → 必须**重点一次**，不能白记一次出击。

    ⭐ 2026-12-11 用户抓到「还有一次机会没出击」: 第 2 次出击 3 秒就走完
      「进局内→征讨结束」，实际没开打（点击压在领取弹窗的收场动画上被吞）。
      这里用替身按顺序喂 gb_go 的查找结果，直接验「闪回 → 重点」这条判定。
    """
    GO = (420, 1379, 0.99)
    # 顺序: 找键 → 点后不在 → 又回来(点空) → 重点前找键 → 不在 → 不在(进局内)
    seq = [GO, None, GO, GO, None, None]
    idx = {"i": 0}

    def finder(name):
        if name != "gb_go":
            return None
        i = idx["i"]
        idx["i"] = min(i + 1, len(seq) - 1)
        return seq[i]

    stub = _ClickSpy(finder)
    real_find, real_fight, real_nap = gb._find, gb.fight, kit.nap
    gb._find = lambda sc, name, th=None: finder(name)        # noqa: ARG005
    gb.fight, kit.nap = (lambda sc: False), (lambda s: None)
    try:
        ok = gb.sortie(stub)
    finally:
        gb._find, gb.fight, kit.nap = real_find, real_fight, real_nap
    n = len(stub.clicks)
    good = n == 2 and not ok
    print(f"[{'ok  ' if n == 2 else '!!  '}] 出击点了 {n} 次 (期望 2: 吞了要重点)")
    print(f"[{'ok  ' if not ok else '!!  '}] sortie={ok} (期望 False: fight 未开打)")
    return good, f"出击={n} sortie={ok} 点击={stub.clicks}"


SORTIE_SCENES = [
    ("⑦c 出击被吞(征讨页闪回)→重点不白记", [GS], case_sortie_swallow_logic),
]

N1204_SCENES = [
    ("⑫ 改版结算页 → 判 DONE + gb_ok 变体命中", [N_DONE], case_n_done),
    ("⑫b 改版奖励槽三态(黄线/绿勾)", [N_PEND, N_CLAIM, N_CLAIMED], case_n_states),
    ("⑫c 改版结算页点「确定结算」→ 回征讨页", [N_DONE, N_CLAIM], case_n_finish),
    ("⑫d 次数用尽弹窗 → 点确认 + 不开打", [N_CLAIMED, N_NOCNT, N_CLAIMED], case_n_nocnt),
]

if __name__ == "__main__":
    # ⭐ 两个专项**先跑**: 只依赖各自那轮新帧，历史夹具缺失也不影响它们。
    #   注意用 st.run 而不是 st.run_one —— run_one 会 raise SystemExit 直接结束脚本。
    rc = st.run("guild_boss 离线自检 · 改版专项（2026-12-04 结算页/奖励槽）", N1204_SCENES)
    rc |= st.run("guild_boss 离线自检 · 武装推荐弹窗专项（2026-10-14）", ARMED_SCENES)
    rc |= st.run("guild_boss 离线自检 · 公示期专项（2026-10-27）", NOTICE_SCENES)
    rc |= st.run("guild_boss 离线自检 · 出击被吞专项（2026-12-11）", SORTIE_SCENES)
    if not ensure_fixtures():
        print("[SKIP] 历史场景（真帧夹具缺失，仅跑上方专项目）")
        raise SystemExit(rc)
    rc |= st.run("guild_boss 离线自检（真帧回放: 三态/闸门/循环/出击闸门）", SCENES)
    raise SystemExit(rc)
