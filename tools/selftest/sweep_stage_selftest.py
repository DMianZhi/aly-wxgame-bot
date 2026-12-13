#!/usr/bin/env python
"""离线自检: sweep_stage（扫荡关卡）—— 零消耗，不碰游戏窗口。

夹具:
    真帧 —— 首页(`_guildtest_home.png`) / 关卡页(`snap_20261008_091133.png`，只有 stage_sweep)
            / 扫荡面板+背包已满(`_diag_now.png`)
    合成 —— 面板各状态 = 深底 + `templates/` 里的**真模板**（面板帧历史上没留过图）。
            注意 `sweep_tabbar` 模板本身就是在「4星已选中」时截的（`sweep_tab4` 在它内部命中 1.000），
            所以贴了 tabbar 的帧 = tab4 已选中态。
            合成帧一律用 `_ts_sweep_` 前缀 —— 各自检共用 shots/，重名会被别的自检覆盖（踩过）。

覆盖:
    ① 模式识别/切换（normal ↔ hero 的 label 互斥，已实测无交叉误命中）
    ② 导航: 首页→关卡页→扫荡面板
    ③ 4星页签: 已选中=零点击 / 未选中=点「页签栏中心+20px」后再确认
    ④ 材料最少优先: 默认 idx=1 → 点第 1 个图标(812 下(178,429))；--material=0 → 零点击
    ⑤ 单轮成功: 扫荡 → 双倍奖励 → 跳过卡弹窗选「不使用」→ 广告看完关掉 → 关结算弹层
    ⑥ 无翻倍机会 → 换下一关（no_double，不误判成完成）
    ⑦ 连续 3 关无翻倍 → 收工（不空转到 N 轮）
    ⑧ 背包已满 → 清理后重进面板 → 本轮照常完成
    ⑨ 面板被误关 → ensure_context 复查并重进
    ⑩ dry 零点击零写盘；⑪ 并发锁互斥；⑫ 小窗口(601x1143)下基准坐标必须换算
    ⑬ 换皮广告（深蓝底原生浮层）被 ad_close/ad_rewarded 的 _v3 变体命中
    ⑭ 活动弹窗（「无尽限时小组赛」）盖住面板 → 关弹窗后照常重进
    ⑮ 广告页弹「暂未获得奖励」确认框 → 点「放弃」并判本轮没拿到（2026-11-04 抽
       kit.AdWatch 时补的分支: 三个自写广告循环原来都没有它，会空转到超时）

已知缺口（诚实标注）:
    「4星页签未选中」没有真帧（tabbar 模板只截过选中态），场景 ③b 用桩让 tab4 首次检查落空，
    验的是**点击坐标与二次确认逻辑**，未验未选中态的像素差异。
    「弹窗在**英雄模式轮次之间**自动弹出」的时序无法离线复现 —— ⑭ 只验「弹窗已盖住面板」
    这一静态起点下的关弹窗+重进；触发时机靠实跑观察。

用法:
    uv run python tools/selftest/sweep_stage_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import time  # noqa: E402

from wb import bot as _bot, kit, nextup, selftest_kit as st  # noqa: E402
from wb.cfg import SHOTS_DIR, TEMPLATE_PATH  # noqa: E402
from tools.cases import sweep_stage as sw  # noqa: E402

HOME = "_guildtest_home.png"                     # 真帧: 首页
STAGE_PAGE = "snap_20261008_091133.png"          # 真帧: 关卡页(只有 stage_sweep)
BAGFULL = "_diag_now.png"                        # 真帧: 扫荡面板 + 背包已满弹窗
AD_QWEN = "_qwen_ad_native.png"                 # 真帧: 换皮广告（深蓝底原生浮层，已获得奖励态）
AD_GIVEUP_F = "_diag_explore_stuck.png"         # 真帧: 广告页 + 「暂未获得奖励」确认框
MCOUNT_REAL = "_ts_sweep_mcount.png"            # 合成帧: 真数字条带(gmc_2=273/289/268/304 → 最少=第 3)
POPUP_BLOCK = "_sweep_popup_block.png"          # 真帧: 活动弹窗「无尽限时小组赛」盖在扫荡面板上
#   ↑ 2026-10-25 实跑留证: 英雄模式第 3 轮开跑前弹窗自动弹出, 旧 open_panel 一帧找不到
#     stage_btn/stage_sweep 就判「导航失败」退场 → 当天剩 3 次双倍奖励没用掉。

# 合成面板帧（深底 + 真模板）
BR, BH = 400, 140          # 页签栏中心
P_NORMAL = "_ts_sweep_normal.png"       # 普通模式 + 页签栏(4星已选中) + 关闭键
P_HERO = "_ts_sweep_hero.png"           # 英雄模式 + 同上
P_BTN = "_ts_sweep_btn.png"             # P_NORMAL + 「扫荡」可用行
P_DOUBLE = "_ts_sweep_double.png"       # P_BTN + 「双倍奖励」
P_DONE = "_ts_sweep_done.png"           # P_NORMAL + 「扫荡完成」弹层
AD_JUMPNO = "_ts_sweep_ad_jumpno.png"         # 跳过卡弹窗
AD_DONE = "_ts_sweep_ad_done.png"             # 广告看完(已获得奖励) + 关闭键
BTN_XY = (400, 500)                     # 合成帧里 sweep_btn 的位置
DBL_XY = (400, 900)
CLOSE_XY = (752, 60)
TOGGLE_XY = (700, 1400)
JUMP_XY = (400, 620)
ADCLOSE_XY = (700, 300)

# 金标准坐标（真帧上实测）
C_STAGE_BTN = (616, 1372)               # stage_btn@首页（2026-10-19 按实帧重标定; 旧 620,1383）
C_STAGE_SWEEP = (80, 1333)              # stage_sweep@关卡页（2026-10-09 模板只裁按钮本体 143x62
                                        #   → 中心由 93 左移到 80，落点仍在按钮面内 25..150）
MAT1 = (178, 429)                       # MAT_ICONS[0] 在 RECT=812x1518 下的落点
                                        # (2026-10-11 重测：材料图标行下移到 y=429；
                                        #  旧值 (156,345) 已落在「3星/4星/5星材料」页签栏上)


def _sc(dry: bool = False) -> kit.Screen:
    return kit.Screen(st.RECT, th=sw.TH, dry=dry, prefix="sweep_")


def _blank() -> np.ndarray:
    """深底 + 轻微噪声。

    纯平底色会让归一化相关变得病态(TM_CCOEFF_NORMED 在平坦区域可任意位置命中 1.0)，
    真截图从不会完全平坦 —— 加可复现的噪声，让峰值唯一落在贴图位置。
    """
    rng = np.random.default_rng(20261008)
    return (16 + rng.integers(0, 7, (1518, 812, 3))).astype(np.uint8)


def _paste(img, tpl: str, cx: int, cy: int):
    t = cv2.imread(str(TEMPLATE_PATH(tpl)))
    h, w = t.shape[:2]
    x0, y0 = max(0, cx - w // 2), max(0, cy - h // 2)
    img[y0:y0 + h, x0:x0 + w] = t
    return img


def _panel(name: str, toggle: str, extra: tuple[tuple[str, int, int], ...] = ()) -> None:
    img = _blank()
    _paste(img, "sweep_close", *CLOSE_XY)
    _paste(img, toggle, *TOGGLE_XY)
    _paste(img, "sweep_tabbar", BR, BH)          # tabbar 自带「4星已选中」态
    for tpl, cx, cy in extra:
        _paste(img, tpl, cx, cy)
    cv2.imwrite(str(SHOTS_DIR / name), img)


def ensure_fixtures() -> bool:
    for f in (HOME, STAGE_PAGE, BAGFULL, POPUP_BLOCK):
        if not (SHOTS_DIR / f).is_file():
            print(f"[SKIP] 缺真帧夹具 {f}")
            return False
    made = []

    def need(name: str) -> bool:
        return not (SHOTS_DIR / name).is_file()

    if need(P_NORMAL):                           # to_hero 在场 = 当前 normal
        _panel(P_NORMAL, "sweep_to_hero")
        made.append(P_NORMAL)
    if need(P_HERO):                             # to_normal 在场 = 当前 hero
        _panel(P_HERO, "sweep_to_normal")
        made.append(P_HERO)
    if need(P_BTN):
        _panel(P_BTN, "sweep_to_hero", (("sweep_btn", *BTN_XY),))
        made.append(P_BTN)
    if need(P_DOUBLE):
        _panel(P_DOUBLE, "sweep_to_hero", (("sweep_btn", *BTN_XY), ("sweep_double", *DBL_XY)))
        made.append(P_DOUBLE)
    if need(P_DONE):
        _panel(P_DONE, "sweep_to_hero", (("sweep_done", 400, 700),))
        made.append(P_DONE)
    if need(AD_JUMPNO):
        cv2.imwrite(str(SHOTS_DIR / AD_JUMPNO), _paste(_blank(), "jump_no", *JUMP_XY))
        made.append(AD_JUMPNO)
    if need(AD_DONE):
        cv2.imwrite(str(SHOTS_DIR / AD_DONE),
                    _paste(_paste(_blank(), "ad_rewarded", 400, 200), "ad_close", *ADCLOSE_XY))
        made.append(AD_DONE)
    if need(MCOUNT_REAL):                        # 真数字条带贴进合成帧 → 验 auto 选材料全链路
        strip = cv2.imread(str(SHOTS_DIR / "gmc_2.png"))
        if strip is None:
            print("[SKIP] 缺材料计数条带夹具 gmc_2.png")
            return False
        img = _blank()
        img[437:481, :] = cv2.resize(strip, (812, 44), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(SHOTS_DIR / MCOUNT_REAL), img)
        made.append(MCOUNT_REAL)
    if made:
        print(f"[生成] 合成面板夹具 {', '.join(made)}（深底 + 真模板）")
    return True


# ------------------------------------------------------------------ 场景

def case_mode(rp):
    """① 模式识别 + 切换（hero → normal）。"""
    sc = _sc()
    rp.idx = 0                                # P_HERO 帧
    hero = sw.detect_mode(sc)
    rp.idx = 1                                # P_NORMAL 帧
    normal = sw.detect_mode(sc)
    print(f"  [{'ok  ' if hero == 'hero' else '!!  '}] 英雄帧识别={hero} (期望 hero)")
    print(f"  [{'ok  ' if normal == 'normal' else '!!  '}] 普通帧识别={normal} (期望 normal)")
    rp.idx = 0
    ok = sw.ensure_mode(sc, "normal")         # hero 帧上点 to_normal → 切到 normal(P_NORMAL)
    clicks_ok = st.check_clicks("切换器", rp.real_clicks, [(TOGGLE_XY[0], TOGGLE_XY[1])])
    return hero == "hero" and normal == "normal" and ok and clicks_ok, \
        f"识别 {hero}/{normal} 切换={ok} 点击={rp.real_clicks}"


def case_nav(rp):
    """② 导航: 首页→关卡页→扫荡面板。"""
    ok = sw.open_panel(_sc())
    clicks_ok = st.check_clicks("导航", rp.real_clicks, [C_STAGE_BTN, C_STAGE_SWEEP])
    return ok and clicks_ok, f"到达面板={ok} 点击={rp.real_clicks}"


def case_tab4_selected(rp):
    """③a 4星页签已选中 → 零点击直接通过。"""
    ok = sw.select_tab4(_sc())
    return ok and not rp.real_clicks, f"通过={ok} 点击={rp.real_clicks}(期望空)"


def case_tab4_unselected(rp):
    """③b 4星页签未选中 → 几何判「选中块不在 4星槽位」→ 点槽位 → 复查通过。

    2026-10-10 起页签选择改为「选中宽亮块中心 == 4星槽位」几何判定(旧 tabbar+20px
    随美术改版失效; 3星选中态还会假阳性 tab4 模板 ≥0.96, 真机扫错一整轮 3星)。
    桩: 首次几何返回 3星槽位位置(=未选中 4星) → 应点 4星槽位 → 复查(真几何, 夹具
    本身是 4星选中态)通过。
    """
    sc = _sc()
    real_geo, first = sw._selected_tab_center, {"done": False}

    def fake_geo(s):
        if not first["done"]:
            first["done"] = True
            return (100, 140)                 # 桩: 选中块在 3星槽位 → 4星未选中
        return real_geo(s)

    sw._selected_tab_center = fake_geo
    try:
        ok = sw.select_tab4(sc)
    finally:
        sw._selected_tab_center = real_geo
    h, w = rp.imgs[min(rp.idx, len(rp.imgs) - 1)].shape[:2]
    exp = _bot.ref_to_client(*sw.TAB4_SLOT, w, h)
    clicks_ok = st.check_clicks("页签", rp.real_clicks, [exp])
    return ok and clicks_ok, f"通过={ok} 点击={rp.real_clicks}(期望 4星槽位 {exp})"


def case_material_least(rp):
    """④ 材料指定 #1: --material=1 → 点第 1 个图标（人工覆盖路径）。"""
    sw.select_material(_sc(), 1)
    clicks_ok = st.check_clicks("材料#1", rp.real_clicks, [MAT1])
    return clicks_ok, f"点击={rp.real_clicks}(期望 {MAT1} = --material=1 的第 1 个图标)"


def case_material_auto(rp):
    """④a 材料最少优先: --material=auto(默认) 读 4 个计数 → 点计数最少的第 3 个。

    基准帧真值 273/289/268/304 → 最少是第 3 个（旧假设「第 1 个最少」会点错）。
    """
    ok = sw.select_material(_sc(), "auto")
    exp = _bot.ref_to_client(*sw.MAT_ICONS[2], st.RECT[2], st.RECT[3])
    clicks_ok = st.check_clicks("材料#auto", rp.real_clicks, [exp])
    return ok and clicks_ok, (f"点击={rp.real_clicks}(期望 {exp} = 读数 273/289/268/304 → 第 3 个最少)")


def case_mcount_read(rp):
    """④c 材料计数读数: 5 帧真值条带 → read_row 全对（金底描边数字 = 第 4 套字形）。"""
    from wb import mcount
    tpls = mcount.load_templates()
    if not tpls:
        return False, "没有数字模板（先跑 tools/maint/build_mcount_digits.py）"
    bad = []
    for name, truth in mcount.GOLDEN:
        band = cv2.imread(str(SHOTS_DIR / name))
        if band is None:
            return None, f"缺条带夹具 {name}"
        got = [mcount.read_badge(band, xc, tpls) for xc in mcount.ICON_XS]
        if tuple(got) != tuple(truth):
            bad.append(f"{name}:{got}!={list(truth)}")
    n = len(mcount.GOLDEN)
    return not bad, (f"{n} 帧真值读数全对" if not bad else " ".join(bad))


# 同一基准点(现为 812 实帧的 (178,429) 归一来的) 在 601x1143 窗口下的落点。
C_MAT1_601 = (130, 339)


def case_small_window(rp):
    """⑫ 小窗口下基准坐标**必须**换算（否则 601 宽时 x=740 会点到窗口外）。

    这个尺寸不是编的：shots 里就存在 601x1143 的真帧（标题栏同样是 77px → 原生截图），
    说明游戏窗口会被改小。这里把 RECT 临时改成它，验的是「用例的基准常量确实过了换算」。
    """
    old = st.RECT
    st.RECT = (0, 0, 601, 1143)
    try:
        sw.select_material(_sc(), 1)
    finally:
        st.RECT = old
    ok = st.check_clicks("小窗口换算", rp.real_clicks, [C_MAT1_601])
    return ok, f"点击={rp.real_clicks}(期望 {C_MAT1_601} = 基准(156,345) 换算到 601x1143)"


def case_material_all(rp):
    """④b --material=0 → 保持「全部」，零点击。"""
    sw.select_material(_sc(), 0)
    return not rp.real_clicks, f"点击={rp.real_clicks}(期望空)"


def case_round_ok(rp):
    """⑤ 单轮成功: 扫荡 → 双倍 → 跳过卡「不使用」→ 关广告 → 关弹层。"""
    r = sw.one_round(_sc(), 1, "normal")
    clicks_ok = st.check_clicks("单轮", rp.real_clicks,
                                [BTN_XY, DBL_XY, JUMP_XY, ADCLOSE_XY])
    return r == "ok" and clicks_ok, f"结果={r}(期望 ok) 点击={rp.real_clicks}"


def case_round_no_double(rp):
    """⑥ 无翻倍机会 → 换下一关（不误判成完成）。"""
    r = sw.one_round(_sc(), 1, "normal")
    clicks_ok = st.check_clicks("无翻倍", rp.real_clicks, [BTN_XY])
    return r == "no_double" and clicks_ok, f"结果={r}(期望 no_double) 点击={rp.real_clicks}"


def case_phase_stop(rp):
    """⑦ 连续 3 关无翻倍 → 收工（不空转到 N 轮）。"""
    stat = sw.run_phase(_sc(), "normal", 5, 1)
    ok = stat.get("no_double") == 3 and len(stat) == 1
    n_btn = sum(1 for c in rp.real_clicks if abs(c[0] - BTN_XY[0]) <= 6
                and abs(c[1] - BTN_XY[1]) <= 6)
    print(f"  [{'ok  ' if ok else '!!  '}] stat={stat} (期望 {{'no_double': 3}})")
    print(f"  [{'ok  ' if n_btn == 3 else '!!  '}] 「扫荡」只点了 {n_btn} 次 (期望 3，第 4 轮不再点)")
    return ok and n_btn == 3, f"stat={stat} 扫荡键点击={n_btn} 全部点击={rp.real_clicks}"


def case_bagfull(rp):
    """⑧ 背包已满 → 清理后重进面板 → 本轮照常完成。"""
    sc = _sc()
    called = {"n": 0}
    real = sw.clear_if_full

    def stub(rect, log=print, dry=False):
        called["n"] += 1
        rp.idx += 1                  # 桩: 清理会换页（真逻辑会把游戏带回首页再导航）
        return True

    sw.clear_if_full = stub
    try:
        r = sw.one_round(sc, 1, "normal")
    finally:
        sw.clear_if_full = real
    ok = called["n"] == 1 and r == "ok"
    print(f"  [{'ok  ' if called['n'] == 1 else '!!  '}] 清理被调用 {called['n']} 次 (期望 1)")
    return ok, f"清理={called['n']} 结果={r}(期望 ok) 点击={rp.real_clicks}"


def case_panel_lost(rp):
    """⑨ 面板被误关 → ensure_context 复查并重进。"""
    ok = sw.ensure_context(_sc(), "normal", 1)     # 起始帧是首页 → 应先重进面板
    clicks_ok = st.check_clicks("重进", rp.real_clicks, [C_STAGE_BTN, MAT1])
    return ok and clicks_ok, f"就位={ok} 点击={rp.real_clicks}"


def case_dry(rp):
    """⑩ dry: 零点击零写盘。"""
    ok = sw.run(_sc(dry=True), kit.Args(dry=True, max=5))
    good = ok and not rp.real_clicks and not rp.shots
    return good, f"dry run={ok} 点击={rp.real_clicks}(期望空) 写盘={rp.shots}(期望空)"


def case_lock(rp):
    name = "sweep_stage_selftest_probe"
    with kit.single_instance(name, ttl=60) as g1:
        with kit.single_instance(name, ttl=60) as g2:
            good = g1 is True and g2 is False
    with kit.single_instance(name, ttl=60) as g3:
        good = good and g3 is True
    return good, f"首锁={g1} 二锁={g2}(期望 False) 释放后可拿={g3}"


def case_ad_newstyle(rp):
    """⑬ 换皮广告（深蓝底）能被 ad_close / ad_rewarded 变体命中。

    2026-10-11 踩坑: 千问广告把「关闭 / 已获得奖励」底色从纯黑换成深蓝, 旧模板（黑底）
    全部失效 → handle_ad 等满 100s 超时 → 用例卡死在广告页（实测确认）。修法 = 补 _v3
    变体（广告是**原生浮层**、按固定像素渲染，匹配走 `_resize_candidates` 的原生候选⑤）。
    """
    f = SHOTS_DIR / AD_QWEN
    if not f.is_file():
        return None, f"缺真帧夹具 {AD_QWEN}"
    img = cv2.imread(str(f))
    det, ok = [], True
    for name in ("ad_rewarded", "ad_close"):
        t = cv2.imread(str(TEMPLATE_PATH(name + "_v3")))
        h = _bot.match_adaptive(img, t, 0.93) if t is not None else None
        det.append(f"{name}_v3={h[2]:.2f}" if h else f"{name}_v3=MISS")
        ok = ok and h is not None
    return ok, " ".join(det)


def case_ad_giveup(rp):
    """⑮ 广告页弹「暂未获得奖励」确认框 → 点「放弃」并判本轮没拿到。

    ⭐ 2026-11-04 抽 kit.AdWatch 时补的分支: sweep_stage/free_explore/free_treasure 三个
      自写循环原来**都没有**它（只有 kit.ad_flow 有）→ 确认框一弹，循环只会看到
      「全 None」，然后一路空转到 timeout（free_explore 现场 83.8s 卡死、整轮失效）。
      这里验: 只点一下「放弃」、立刻返回「本轮没拿到」，不再死等 100s。
    """
    ok = sw.handle_ad(_sc())
    clicks = rp.real_clicks
    near = [(x, y) for x, y in clicks if abs(x - 299) <= 20 and abs(y - 871) <= 20]
    return (ok is False and len(clicks) == 1 and len(near) == 1),         f"handle_ad={ok}(期望 False) 点击={clicks}(期望仅「放弃」@≈(299,871))"


def case_popup_block(rp):
    """⑭ 活动弹窗盖住扫荡面板 → 处理弹窗后照常进面板（2026-10-25 丢 3 次双倍的根因）。

    帧 0 = 弹窗盖面板（真帧，809x1516）: 面板专属控件全被挡（sweep_btn 0.48 /
    sweep_to_hero 0.57）→ 必须靠 kit.dismiss_group_popup 处理掉这层。
    帧 1 = 面板 → 点击后 panel_here 成立。

    ⚠ 2026-12-13 口径变更: 遇到这个弹窗**不再点右上 X**，而是点【立即参加】（黄键）。
      所以断言也随之改：首击必须落在【立即参加】(≈602,1363)、且**绝不能**是 X(733,321)；
      并验两份落盘状态（wb/nextup.py）: 今日已参加 + 插队请求（请求由批量跑器消费）。
      回放只有两帧，点完就是面板帧 → 没有排行榜页可关，joined 判定靠「弹窗消失」成立。
    """
    sc = _sc()
    ok = sw.open_panel(sc)
    clicks = rp.real_clicks
    join_ok = bool(clicks) and abs(clicks[0][0] - 602) <= 25 and abs(clicks[0][1] - 1363) <= 25
    not_x = all(not (abs(x - 733) <= 25 and abs(y - 321) <= 25) for x, y in clicks)
    req = nextup.read()
    state_ok = (nextup.joined_today(time.strftime("%Y-%m-%d")) and req is not None
                and req.get("case") == "endless_world")
    print(f"  [{'ok  ' if ok else '!!  '}] 处理弹窗后进面板={ok}")
    print(f"  [{'ok  ' if join_ok else '!!  '}] 首击是「立即参加」: {clicks}")
    print(f"  [{'ok  ' if not_x else '!!  '}] 没有点右上 X（旧行为）")
    print(f"  [{'ok  ' if state_ok else '!!  '}] 已参加+插队请求落盘: {req}")
    good = ok and join_ok and not_x and state_ok
    return good, (f"重进={ok} 首击={clicks[:1]}(期望≈(602,1363)「立即参加」) "
                  f"未点X={not_x} 插队请求={bool(req)}")


def case_popup_joined_today(rp):
    """⑮ 今天已自动参加过 → 再遇到只点右上 X，不重复占次数、不再插队。

    与 ⑭ 同一帧，差别只在预置「今日已参加」状态（同一天只自动参加一次）。
    """
    day = time.strftime("%Y-%m-%d")
    nextup.mark_joined(day)
    sc = _sc()
    ok = sw.open_panel(sc)
    clicks = rp.real_clicks
    x_ok = bool(clicks) and abs(clicks[0][0] - 733) <= 25 and abs(clicks[0][1] - 321) <= 25
    no_req = nextup.read() is None
    print(f"  [{'ok  ' if ok else '!!  '}] 进面板={ok}")
    print(f"  [{'ok  ' if x_ok else '!!  '}] 首击是右上 X: {clicks}")
    print(f"  [{'ok  ' if no_req else '!!  '}] 没再写插队请求")
    good = ok and x_ok and no_req
    return good, f"进面板={ok} 首击={clicks[:1]}(期望≈(733,321) X) 无新请求={no_req}"

def case_popup_join_page(rp):
    """⑯ 参加后落到小组赛排行榜页 → 用「页标+右上 X」双证据关回去，再进面板。

    帧序: 弹窗 → 排行榜页(_endless_grp_join.png 真帧) → 扫荡面板。
    验: 首击=立即参加、次击=排行榜页 X（不是弹窗 X，也不误关别的层）、末了能进面板。
    ⚠ 排行榜帧含其他玩家昵称，按项目口径**不入库**（不在 fixtures/）→ 新克隆会 SKIP。
    """
    sc = _sc()
    ok = sw.open_panel(sc)
    clicks = rp.real_clicks
    join_ok = bool(clicks) and abs(clicks[0][0] - 602) <= 25 and abs(clicks[0][1] - 1363) <= 25
    rank_x = len(clicks) > 1 and abs(clicks[1][0] - 763) <= 30 and abs(clicks[1][1] - 184) <= 30
    print(f"  [{'ok  ' if ok else '!!  '}] 进面板={ok}")
    print(f"  [{'ok  ' if join_ok else '!!  '}] 首击「立即参加」: {clicks[:1]}")
    print(f"  [{'ok  ' if rank_x else '!!  '}] 次击排行榜页 X: {clicks[1:2]}")
    good = ok and join_ok and rank_x
    return good, f"进面板={ok} 点击={clicks}(期望 参加→排行榜X)"

SCENES = [
    ("模式识别/切换", [P_HERO, P_NORMAL], case_mode),
    ("导航: 首页→关卡页→扫荡面板", [HOME, STAGE_PAGE, P_NORMAL], case_nav),
    ("4星页签已选中(零点击)", [P_NORMAL], case_tab4_selected),
    ("4星页签未选中(点中心+20，桩)", [P_NORMAL], case_tab4_unselected),
    ("材料最少(auto 读计数→第 3 个)", [MCOUNT_REAL], case_material_auto),
    ("材料指定 #1(--material=1)", [P_NORMAL], case_material_least),
    ("材料全部(--material=0 零点击)", [P_NORMAL], case_material_all),
    ("材料计数读数(5 帧真值条带)", [MCOUNT_REAL], case_mcount_read),
    ("小窗口(601x1143)基准坐标换算", [P_NORMAL], case_small_window),
    ("单轮成功(双倍+跳过卡不使用+关弹层)", [P_BTN, P_DOUBLE, AD_JUMPNO, AD_DONE, P_NORMAL],
     case_round_ok),
    ("无翻倍机会 → 换关", [P_BTN, P_NORMAL], case_round_no_double),
    ("连续 3 关无翻倍 → 收工", [P_BTN] * 6 + [P_NORMAL] * 2, case_phase_stop),
    ("背包已满 → 清理后重进(桩)", [BAGFULL, P_BTN, P_DOUBLE, AD_DONE, P_NORMAL], case_bagfull),
    ("面板被误关 → 复查重进", [HOME, P_NORMAL], case_panel_lost),
    ("换皮广告被新变体命中", [AD_QWEN], case_ad_newstyle),
    ("活动弹窗 → 当场参加+插队后重进", [POPUP_BLOCK, P_NORMAL], case_popup_block),
    ("活动弹窗 → 今日已参加只关 X", [POPUP_BLOCK, P_NORMAL], case_popup_joined_today),
    ("活动弹窗 → 参加后关排行榜页", [POPUP_BLOCK, "_endless_grp_join.png", P_NORMAL],
     case_popup_join_page),
    ("广告确认框 → 放弃(不空等)", [AD_GIVEUP_F], case_ad_giveup),
    ("dry 零点击零写盘", [P_NORMAL], case_dry),
    ("并发锁互斥", [P_NORMAL], case_lock),
]

if __name__ == "__main__":
    if not ensure_fixtures():
        raise SystemExit(0)
    st.run_one("sweep_stage 离线自检（真帧+合成面板：材料优先/双倍/背包满/重进）", SCENES)
