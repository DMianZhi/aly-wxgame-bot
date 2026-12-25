#!/usr/bin/env python
"""离线自检: boss_mode（BOSS 闪击）—— 零消耗，不碰游戏窗口。

夹具: `_bossmode_*.png` / `_boss_*.png` / `ref_boss_prompt.png` 全部是**实跑截下的真帧**；
      局内战斗的三张（复活/装备UP/结算）是**合成**的 —— 用 templates/ 里的真模板贴在深底上
      （那三个弹窗只在战斗中一闪而过，历史上没留过图）。合成只为验**状态机的判定顺序**。

覆盖:
    ① 判页专场: 12 张真帧逐一判对（含「次数耗尽提示叠在列表/站内页上」→ prompt 优先）
    ② 导航状态机: 首页→关卡页→BOSS列表→站内，点击逐步比对
    ③ 已在别站: 先按「返回」回列表，再选目标站
    ④ 次数用尽: 点闪击 → 弹提示 → 确认关闭 → 跳过本站（不误判成失败）
    ⑤ 局内状态机: 点技能 → 阵亡复活 → 装备UP确认 → 结算继续（判定优先级: 复活>装备UP>结算）
    ⑤b 技能**周期性**点: 停在局内页时反复点(老写法只点一次，加载页空点后就再不补点)
    ⑥ 站内页停留 2 次**不算**打完（防战斗间隙误判）/ 连续 3 次才算打完
    ⑦ dry 零点击零写盘；⑧ 并发锁互斥；⑨ 基准→客户区坐标换算（3 个实测尺寸）

用法:
    uv run python tools/selftest/boss_mode_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from wb import battle, bot as _bot, kit, selftest_kit as st  # noqa: E402
from wb.cfg import SHOTS_DIR, TEMPLATE_PATH  # noqa: E402
from tools.cases import boss_mode as bm  # noqa: E402

# ---- 真帧（磁盘上确实存在）----
LIST0 = "_bossmode_stuck_prompt_pegasus.png"     # BOSS 列表页
STN_CYG = "_bossmode_noflash_cygnus.png"         # 副武器站内页(次数用尽, 无闪击)
STN_AND = "_bossmode_noflash_andro.png"          # 僚机站内页
STN_END = "_boss_strike_final.png"               # 站内页(闪击收尾)
STN_REF = "_boss_ref_scale.png"                  # 站内页(缩放参考)
STN_OLD = "_bossmode_unknown_cygnus.png"         # 站内页(曾被判 unknown)
EQP = "_bossmode_fight_timeout.png"              # 站内 + 装备UP选择弹窗
# ⚠ 2026-12-25: 原 PRM_PEG/PRM_DRA 用的是 `_bossmode_nodialog_*.png`，实测这两帧**没有**提示层
#   (boss_noattempts 只有 0.152，就是「点了出击但对话框没来」的普通站内页，名字 nodialog 正是此意)
#   → 「次数用尽」用例一直在等一个不存在的提示，长期 FAIL。真提示层只有 ref_boss_prompt.png
#   (boss_noattempts 1.000 / boss_confirm_ok 0.995)。
PRM_REF = "ref_boss_prompt.png"                  # 次数耗尽提示(真帧)
FADEIN = "_bossmode_list_fadein.png"             # 列表页淡入中途(2026-12-25 战机站在此被判 unknown)
# ⚠ 2026-12-25: UNK0 本来就是**首页**(截图里底部「闯关模式」黄键清清楚楚)，当年 stage_btn 模板
#   在它上面没命中才被记成 unknown。现在判 page()=home，期望跟着改成 home。
UNK0 = "_boss_unknown_state.png"                 # 首页(曾因 stage_btn 失配被误判 unknown)
UNK1 = "_diag_now.png"                           # 扫荡面板+背包已满(非 BOSS 页面)

# ---- 合成帧（局内战斗，用真模板贴深底）----
IDLE = "_ts_fight_idle.png"                      # 局内空白(→点技能)
IDLE845 = "_ts_fight_idle845.png"                 # 局内空白(845x1521: 让 match_adaptive 走 identity, 快)
REVIVE = "_ts_fight_revive.png"                  # 阵亡复活弹窗
EQUIPUP = "_ts_fight_equipup.png"                # 装备UP选择弹窗
RESULT = "_ts_fight_result.png"                  # 结算页

# 判页期望: 文件名 -> (可接受页面集, 期望弹窗, 说明)
# 注: 弹窗带遮罩时背后站内页会被压暗, boss_flash/boss_equipup_btn 不命中属正常，
#     此时页面判为 unknown 不影响流程(流程先判弹窗，站内页判定只用于收尾)。
PAGE_CASES = [
    (LIST0, {"bosslist"}, None, "BOSS 列表页(4空间站)"),
    (STN_CYG, {"station"}, None, "副武器站内页(次数用尽, 无闪击)"),
    (STN_AND, {"station"}, None, "僚机站内页(周BOSS 噩梦, 无闪击)"),
    (STN_END, {"station"}, None, "站内页(闪击收尾)"),
    (STN_REF, {"station"}, None, "站内页(缩放标定参考)"),
    (STN_OLD, {"station"}, None, "站内页(曾被判 unknown 那次)"),
    (EQP, {"station"}, "boss_equipup_title", "站内+装备UP选择弹窗"),
    (PRM_REF, {"prompt"}, "boss_noattempts", "次数耗尽提示(真帧, 叠在站内页上)"),
    (UNK0, {"home"}, None, "首页(曾误判 unknown)"),
    (UNK1, {"unknown"}, None, "扫荡面板+背包已满(非 BOSS 页面)"),
]
DIALOGS = ("boss_revive_diamond", "boss_equipup_title", "boss_result_next",
           "boss_noattempts", "boss_confirm_ok")

# 金标准坐标全部**从夹具帧实测**（不是手填）:
#   stage_btn@home(620,1383) / stage_boss@snap_20261008_091133(328,1450)
#   boss_stn_pegasus@列表页(256,1097) / boss_flash@站内(308,1418)
#   boss_back@STN_CYG(726,1457) / boss_confirm_ok@提示层(418,913)
STAGE_PAGE = "snap_20261008_091133.png"          # 真帧: 关卡页(stage_boss, 无 stage_btn)
# ⚠ 2026-12-25 重标定: 换肤/模板更新后命中点整体挪了几像素, 旧值(stage 620,1383 / pegasus 256,1097 /
#   back 726,1457 / flash 308,1418) 让三条场景假 FAIL(点击其实都落在按钮内, 流程也走通了)。
#   现值 = 当前模板在上述夹具帧上的实测命中点; 容差仍 ±6px。
C_STAGE = (616, 1372)
C_BOSS = (329, 1450)
C_PEGASUS = (259, 1090)
C_FLASH = (309, 1404)
C_BACK = (721, 1444)
C_CONFIRM = (418, 913)
# 技能兜底坐标: **按 battle.SKILL_XY + st.RECT 现算**, 别再硬编码 —— 夹具窗口尺寸一改,
# 硬编码值立刻过期: 812x1518 时代写死 (723,1297); 换 814x1507 后实际落点变 (721,1288),
# 「状态机」「周期性补点」两个用例当场假失败(点击其实全都发生了)。比较留 ±6px, 与
# st.check_clicks 同口径, 吸收换算取整。
C_SKILL = tuple(int(v) for v in
                _bot.ref_rect_to_client(*battle.SKILL_XY, 1, 1, st.RECT[2], st.RECT[3])[:2])
                        # （窗口小于基准时基准坐标会点到窗口外，故实跑走的是换算后的值）


def _sc(dry: bool = False) -> kit.Screen:
    return kit.Screen(st.RECT, th=bm.TH, dry=dry, prefix="bossmode_")


def _paste_dark(name: str, tpl: str, cx: int, cy: int) -> None:
    """深底 + 贴一个真模板（局内弹窗合成）。"""
    img = np.full((1518, 812, 3), 16, np.uint8)
    t = cv2.imread(str(TEMPLATE_PATH(tpl)))
    h, w = t.shape[:2]
    x0, y0 = max(0, cx - w // 2), max(0, cy - h // 2)
    img[y0:y0 + h, x0:x0 + w] = t
    cv2.imwrite(str(SHOTS_DIR / name), img)


def ensure_fixtures() -> bool:
    # ⚠ 2026-12-25: STN_AND(_bossmode_noflash_andro.png) 从未入库(自 2e5a899 起就缺) →
    #   旧写法整份自检 [SKIP] 退出, 11 个场景长期没跑过。僚机站内页那条改成**缺帧就跳过该条**,
    #   别的场景照跑(缺帧时 case_pages 里会明示 [SKIP])。
    for f in (LIST0, STN_CYG, STN_END, PRM_REF, FADEIN, "_guildtest_home.png", STAGE_PAGE):
        if not (SHOTS_DIR / f).is_file():
            print(f"[SKIP] 缺真帧夹具 {f}")
            return False
    made = []
    _p845 = SHOTS_DIR / IDLE845
    if not _p845.is_file():                        # 基准尺寸(845x1521) → 省掉多候选重采样
        cv2.imwrite(str(_p845), np.full((1521, 845, 3), 16, np.uint8))
        made.append(IDLE845)
    # ⚠ 2026-12-25: 装备UP 弹窗帧必须**一次贴全**（标题 + 确认键）。旧写法用 note 文件记
    #   「ok 键已补过」—— 帧被清掉重建后 note 还在 → 新帧没有确认键 → 局内状态机点的是标题位
    #   (200,700 而不是 200,900)，长期假 FAIL。
    for name, tpls in (
        (IDLE, ()),
        (REVIVE, (("boss_revive_diamond", 200, 420),)),
        (EQUIPUP, (("boss_equipup_title", 200, 700), ("boss_equipup_ok", 200, 900))),
        (RESULT, (("boss_result_next", 200, 520),)),
    ):
        p = SHOTS_DIR / name
        if p.is_file():
            continue
        img = np.full((1518, 812, 3), 16, np.uint8)
        for tpl, cx, cy in tpls:
            t = cv2.imread(str(TEMPLATE_PATH(tpl)))
            h, w = t.shape[:2]
            x0, y0 = max(0, cx - w // 2), max(0, cy - h // 2)
            reg = img[y0:y0 + h, x0:x0 + w]
            img[y0:y0 + h, x0:x0 + w] = np.where(t > 20, t, reg)
        cv2.imwrite(str(p), img)
        made.append(name)
    if made:
        print(f"[生成] 合成夹具 {', '.join(made)}（深底 + 真模板）")
    return True


def _dialog(sc: kit.Screen, want: str | None):
    for d in DIALOGS:
        if d == "boss_confirm_ok" and want != d:
            continue                      # 确认键只在指定场景检查
        hit = _find_soft(sc, d)
        if hit is not None:
            return d
    return None


def _find_soft(sc: kit.Screen, name: str):
    try:
        return sc.find(name)
    except FileNotFoundError:
        return None


def case_pages(rp):
    """① 判页专场：12 张真帧逐一判定（真匹配、真代码路径）。"""
    sc = _sc()
    bad = []
    avail = [c for c in PAGE_CASES if (SHOTS_DIR / c[0]).is_file()]
    skipped = [c[3] for c in PAGE_CASES if not (SHOTS_DIR / c[0]).is_file()]
    for label in skipped:                # 缺帧只跳过这一条，别的照测（别整场 SKIP）
        print(f"  [SKIP] {label:30s} 缺真帧夹具")
    for k, (f, want_pages, want_dlg, label) in enumerate(avail):
        rp.idx = k                       # 直接指定帧（不靠点击推进；序号按**存在帧**排）
        got_page = bm.page(sc)           # ← 生产代码本体，不是副本
        got_dlg = _dialog(sc, want_dlg)
        ok = got_page in want_pages and (want_dlg is None or got_dlg == want_dlg)
        print(f"  [{'ok  ' if ok else '!!  '}] {label:30s} 页面 {got_page:8s}"
              f"(期望 {'/'.join(want_pages)}) 弹窗 {str(got_dlg):20s}(期望 {want_dlg})")
        if not ok:
            bad.append(label)
    tail = f" (缺帧跳过 {len(skipped)} 条: {', '.join(skipped)})" if skipped else ""
    return not bad, f"判页失败项={bad or '无'}{tail}"


def case_nav(rp):
    """② 导航状态机：首页→关卡页→BOSS列表→站内。"""
    ok = bm.goto_station(_sc(), "pegasus")
    clicks_ok = st.check_clicks("导航", rp.real_clicks, [C_STAGE, C_BOSS, C_PEGASUS])
    return ok and clicks_ok, f"到达={ok} 点击={rp.real_clicks}"


def case_list_fadein(rp):
    """⭐ 2026-12-25 战机站: 点「BOSS模式」后列表页铭牌还在淡入(最高 0.609) → 判 unknown → 整站放弃。

    夹具是当天那张留证帧 + 稳定后的列表页(stuck_prompt)。修法: 点完 BOSS模式 先等列表页、
    unknown 再复查几帧 —— 这里断言能从淡入帧兜到列表页并进站(不再以 unknown 收手)。
    """
    ok = bm.goto_station(_sc(), "pegasus")
    return ok and not rp.shots, f"从淡入帧到达站内={ok} 留证={rp.shots}(期望空)"

def case_nav_from_other_station(rp):
    """③ 已在别站：先「返回」回列表，再选目标站。"""
    ok = bm.goto_station(_sc(), "pegasus")
    clicks_ok = st.check_clicks("别站兜回", rp.real_clicks, [C_BACK, C_PEGASUS])
    return ok and clicks_ok, f"到达={ok} 点击={rp.real_clicks}"


def case_no_attempts(rp):
    """④ 次数用尽：点闪击 → 弹「今日可攻打次数已耗尽」→ 确认关闭 → 跳过本站。"""
    ok = not bm.one_station(_sc(), "pegasus")
    clicks_ok = st.check_clicks("次数用尽", rp.real_clicks,
                                [C_PEGASUS, C_FLASH, C_CONFIRM])
    return ok and clicks_ok, f"跳过={ok} 点击={rp.real_clicks}"


def case_fight_flow(rp):
    """⑤ 局内状态机：点技能 → 复活 → 装备UP确认 → 结算继续，判定优先级。"""
    bm.FIGHT_TIMEOUT = 90          # 预算给足：真匹配耗时也算进循环预算，给窄了会 flaky
    ok, rounds, revives = bm.fight(_sc())
    clicks_ok = st.check_clicks("局内", rp.real_clicks,
                                [C_SKILL, (200, 420), (200, 900), (200, 520)])
    return ok and clicks_ok and rounds == 1 and revives == 1, \
        f"跑完={ok} 复活={revives} 结算={rounds} 点击={rp.real_clicks}"


def case_skill_periodic(rp):
    """⑤b 停在局内页时技能要**按 SKILL_PERIOD 反复点**。

    老写法用 skill_done 只点一次: 进局先过「资源加载中」页，那一下是空点，之后再不会补
    → 表现为「技能没按到」。这里直接测 wb.battle.fight 本体(不是 boss_mode 薄壳)。

    夹具用 845x1521(基准尺寸) 全暗帧: match_adaptive 直接走 identity 单候选(快)，
    所以能在真实 3s 预算里跑出好几轮 → 顺带把「周期确实是 skill_period」也测了
    (若把周期误写成 SKILL_PERIOD=5.2s，3s 内只会有 1 次点击)。
    """
    ok, _r, _v = battle.fight(_sc(), lambda _s: 0, skill_period=0.25, timeout=3.0,
                              label="技能周期")
    skills = [c for c in rp.real_clicks
              if abs(c[0] - C_SKILL[0]) <= 6 and abs(c[1] - C_SKILL[1]) <= 6]
    return (not ok) and len(skills) >= 3, \
        f"超时={not ok} 技能点击={len(skills)}次(期望>=3) 点击={rp.real_clicks}"


def case_station_hits_not_enough(rp):
    """⑥a 站内页停留次数不够**不算**打完（战斗间隙会短暂回站内页）。

    预算取 2s：真匹配耗时也算进循环预算，所以实际只够 1 轮 —— 只要**没能**凑满
    连续 3 次就必须返回 False（正是要防的「战斗间隙误判成打完」）。
    """
    bm.FIGHT_TIMEOUT = 2
    ok, _r, _v = bm.fight(_sc())
    shot = "shot:_bossmode_fight_timeout.png" in rp.shots
    return (not ok) and shot, f"提前判完成={ok}(期望 False) 超时留证={shot} 点击={rp.real_clicks}"


def case_station_hits_enough(rp):
    """⑥b 连续 3 次停留 = 闪击真正打完（预算给足，避免真匹配耗时导致 flaky）。"""
    bm.FIGHT_TIMEOUT = 90
    ok, _r, _v = bm.fight(_sc())
    return ok and not rp.real_clicks, f"判完成={ok}(期望 True) 零点击={not rp.real_clicks}"


def case_dry(rp):
    """⑦ dry: 零点击零写盘。"""
    ok = bm.run(_sc(dry=True), kit.Args(dry=True))
    good = ok and not rp.real_clicks and not rp.shots
    return good, f"dry run={ok} 点击={rp.real_clicks}(期望空) 写盘={rp.shots}(期望空)"


def case_lock(rp):
    name = "boss_mode_selftest_probe"
    with kit.single_instance(name, ttl=60) as g1:
        with kit.single_instance(name, ttl=60) as g2:
            good = g1 is True and g2 is False
    with kit.single_instance(name, ttl=60) as g3:
        good = good and g3 is True
    return good, f"首锁={g1} 二锁={g2}(期望 False) 释放后可拿={g3}"


def case_ref_to_client(rp):
    """⑩ 基准坐标 → 客户区坐标换算（真值来自三次实测，不是反推）。

    三个点分别是：845x1521 原帧、812x1518 模拟帧（游戏窗口实测尺寸）、601x1143 真机帧
    （历史留下的 mh 截图）。窗口比基准小时直接拿基准坐标点会**点到窗口外**
    （601 宽时 x=740 已出界），所以技能兑底必须走这里的换算。
    """
    want = [((755, 1296, 845, 1521), (755, 1296)),   # 基准 → 不变
            ((755, 1296, 812, 1518), (738, 1293)),   # 按钮真值(模板命中量出)
            ((755, 1296, 601, 1143), (546, 977)),    # 按钮真值(颜色环圆心量出)
            ((740, 1300, 845, 1521), (740, 1300))]   # 兑底坐标在基准尺寸下不得动
    bad = [(a, _bot.ref_to_client(*a), b) for a, b in want if _bot.ref_to_client(*a) != b]
    rect_ok = _bot.ref_rect_to_client(331, 791, 34, 34, 601, 1143) == (233, 604, 25, 25)
    if bad:
        return False, f"不符: {bad}"
    if not rect_ok:
        return False, "区域换算不符 (331,791,34,34)@601x1143"
    return True, "基准→客户区换算: 3 个实测尺寸 + 区域换算"


SCENES = [
    ("判页专场(真帧，含提示层优先)", [c[0] for c in PAGE_CASES if (SHOTS_DIR / c[0]).is_file()],
     case_pages),
    ("列表页淡入中途(12-25 实帧)仍能进站", [FADEIN, LIST0, STN_END], case_list_fadein, {0: 2.0}),
    ("导航: 首页→关卡→BOSS列表→站内", ["_guildtest_home.png", STAGE_PAGE, LIST0, STN_END], case_nav),
    ("已在别站: 先返回列表再选站", [STN_CYG, LIST0, STN_END], case_nav_from_other_station),
    ("次数用尽: 提示层确认关闭后跳过本站", [LIST0, STN_END, PRM_REF, LIST0, STN_END], case_no_attempts),
    ("局内状态机: 技能→复活→装备UP→结算", [IDLE, REVIVE, EQUIPUP, RESULT, STN_END, STN_END, STN_END],
     case_fight_flow),
    ("局内技能周期性补点(不只是一次)", [IDLE845], case_skill_periodic),
    ("站内停留 2 次不算打完(防间隙误判)", [STN_END], case_station_hits_not_enough),
    ("站内停留 3 次算打完", [STN_END], case_station_hits_enough),
    ("dry 零点击零写盘", [STN_END], case_dry),
    ("基准→客户区坐标换算(3 个实测尺寸)", [IDLE845], case_ref_to_client),
    ("并发锁互斥", [STN_END], case_lock),
]

if __name__ == "__main__":
    if not ensure_fixtures():
        raise SystemExit(0)
    st.run_one("boss_mode 离线自检（真帧回放：判页/导航/局内状态机）", SCENES)
