#!/usr/bin/env python
"""用例: 扫荡关卡（快速扫荡，普通 5/5 + 英雄 5/5，吃「双倍奖励」广告）。

链路:
    首页 --(stage_btn 闯关模式)--> 关卡页 --(stage_sweep 快速扫荡)--> 扫荡面板
    --> 切模式(普通/英雄) --> 普通模式选「4星材料」页签 --> 选材料类型
    --> 点最上面的可用行「扫荡」(sweep_btn) --> 「双倍奖励」(sweep_double)
    --> 看广告(ad_rewarded 出现才关) --> 关「扫荡完成」弹层(点空白) --> 下一轮

    ⚠ 面板顶部 4 个材料图标 —— 旧前提「按计数升序，点第 1 个=最少」**2026-10-11 实测已
      不成立**(273/289/268/304 非升序) → 已改为**直接读 4 个计数取真正最小值**
      (wb/mcount.py，金底描边数字第 4 套字形)。默认 --material=auto；
      --material=0 保持「全部」，--material=1..4 人工指定。读不出时退化为「全部」。
    ⚠ 材料图标行紧贴页签栏下方：旧坐标 y=345 已失效（它现在**正落在**「3星/4星/5星材料」
      页签栏上，select_material 盲点会把刚选好的 4星 又切成 3星）→ 已重测为 y=429，
      且先 client_to_ref 归一；选完材料再复查一次页签。
    ⚠ 「双倍奖励」是**每关每日限次** → 某关没翻倍机会时**换下一关继续**，
      连续 3 关都没有才收工（额度耗尽当天验不满是正常的，先看额度再判脚本好坏）
    ⚠ 关结算弹层点空白可能**连带关掉整个面板** → 每轮开跑前 ensure_context 复查并重进
    ⚠ 「背包已满」会盖住面板 → 先 clear_bag 清理再重进面板
    ⚠ 4星材料「已选中」态阈值须 ≥0.95（3星 会误匹配到 0.942）

用法:
    uv run python tools/cases/sweep_stage.py [--max N] [--material auto|0|1-4] [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2  # noqa: F401  (_selected_tab_center 的灰度/阈值用)
import numpy as np  # noqa: F401  (同上, 行相对亮度)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import bot as _bot  # noqa: E402
from wb import kit  # noqa: E402
from wb import mcount  # noqa: E402
from wb.kit import log  # noqa: E402
from tools.cases.clear_bag import clear_if_full  # noqa: E402   # 背包满自动清理

MAT_ICONS = [_bot.client_to_ref(x, 429, 814, 1507) for x in (178, 299, 420, 541)]
# ↑ 2026-10-11 在 814x1507 实帧重测（旧值 y=345 已失效！那时材料图标行在 y=345，
#   但现在 y=345 正落在「3星/4星/5星材料」**页签栏**上 → select_material 的盲点会
#   点中「3星材料」页签，把刚选好的 4星 又切回 3星，整轮扫成 3星（用户实测反馈的 bug）。
#   图标行实际中心 y=429，x 因新增「全部」按钮整体左移：178/299/420/541（绿色方框实测）。
#   先 client_to_ref 归一成基准口径，点击时再由 click_base 换到当时的窗口。
# 选哪个图标：旧做法「点第 1 个(假设计数最少)」已废 → 现由 wb/mcount.py 读 4 个计数取最小。
TH = 0.88            # 通用
SWEEP_TH = 0.93      # 「扫荡」按钮（橙色，只有可用/未耗尽的行才会命中）
TOGGLE_TH = 0.93     # 切换器 label
TAB_TH = 0.96        # 4星材料「已选中」态（仅作旧夹具回退; 2026-10-10 起 3星选中态也会
                     # 随渲染漂移到 ≥0.96 假阳性 → 主判据改为几何, 见 select_tab4）
TABBAR_TH = 0.90     # 整条页签栏（任意选中态都该命中）
# 4星页签的**槽位中心**(2026-10-10 在 812x1518 真帧实测): 三个页签 3星/4星/5星 的槽位
# 中心固定(≈165/430/660), 选中的页签只是在原槽位**变宽**(实测 4星选中时展开为 290..536,
# 中心 ≈413 仍在槽位上) —— 点槽位幂等(已选中再点=无操作), 几何判定免疫美术漂移。
TAB4_SLOT = _bot.client_to_ref(430, 325, 812, 1518)
TAB_SLOT_TOL = 70    # 选中块中心与 4星槽位中心的判定容差(px, 客户区)
DOUBLE_TH = 0.93     # 「双倍奖励」按钮
DONE_TH = 0.90       # 「扫荡完成」弹层
BLANK = _bot.client_to_ref(420, 620, 812, 1518)   # 「扫荡完成」弹层上的空白点（点它关弹层）
OVERLAY_SIG = "sweep_done"
BLANK_LIMIT = 3      # 连续几关无翻倍机会就收工

PLAN = """[dry] 计划:
  首页 --(stage_btn 闯关模式)--> 关卡页 --(stage_sweep 快速扫荡)--> 扫荡面板
  --> 切模式: sweep_to_hero(切英雄) / sweep_to_normal(切普通)
  --> 普通模式选「4星材料」页签(sweep_tab4 / 点页签栏中心+20px)
  --> 选材料类型: 读面板顶部 4 个计数 → 点计数最少的那个 [--material=auto 默认 / 0=全部 / 1..4=指定]
  --> 点最上面可用行「扫荡」(sweep_btn, 阈值 0.93)
  --> 「双倍奖励」(sweep_double) → 看广告(jump_no 不使用跳过卡 → ad_rewarded 才关)
  --> 关「扫荡完成」弹层(点空白 420,620)  ← 可能连带关掉面板 → 下轮 ensure_context 复查重进
  无翻倍机会: 换下一关继续；连续 3 关都没有才收工
  背包已满(bag_full 盖住面板): 先清理 → 重新进面板 → 继续
  收尾: normal / hero 两模式各跑 N 轮 → 回首页"""


def detect_mode(sc: kit.Screen):
    """"normal" = 普通模式，"hero" = 英雄模式，None = 不在扫荡面板/识别失败。"""
    if sc.find("sweep_to_hero", TOGGLE_TH) is not None:
        return "normal"
    if sc.find("sweep_to_normal", TOGGLE_TH) is not None:
        return "hero"
    return None


def ensure_mode(sc: kit.Screen, mode: str) -> bool:
    for i in range(3):
        cur = detect_mode(sc)
        if cur == mode:
            log(f"模式已是 {mode}（第 {i} 次确认）")
            return True
        # 目标模式的 label 只会以「未激活」态存在，所以点它必然是切换
        tgt = "sweep_to_normal" if mode == "normal" else "sweep_to_hero"
        hit = sc.find(tgt, TOGGLE_TH)
        if hit is None:
            log(f"未找到切换器目标 {tgt}（当前模式={cur}）")
            return False
        sc.click(hit, f"切换器 → {mode}")
        kit.nap(1.4)
    return detect_mode(sc) == mode


def open_panel(sc: kit.Screen) -> bool:
    """从首页或关卡选择页进入到「快速扫荡」面板。

    ⚠ 2026-10-25 实跑翻车（用户: 「每次到英雄模式都会失败，还剩几个双倍奖励没用」）:
      英雄模式第 3 轮开跑前，活动弹窗**「无尽限时小组赛」自动弹出、盖住扫荡面板**
      → stage_sweep / stage_btn 一并被挡（实测 0.68 / 0.49），旧版**一帧找不到就直接
      "导航失败" 退场**，只剩 7/10 次翻倍。
      修法: ① 找不到导航元素时先试 `kit.dismiss_group_popup`（该弹窗会周期性自动弹，
             不只出现在首页）；② 不再一帧定生死 —— 转场/弹窗淡入中给几拍重试。
    """
    for i in range(6):
        if panel_here(sc):
            log("已在快速扫荡面板")
            return True
        hit = sc.find("stage_sweep", 0.90)
        if hit is not None:
            sc.click(hit, "快速扫荡")
            kit.nap(1.4)
            continue
        hit = sc.find("stage_btn", 0.90)
        if hit is not None:
            sc.click(hit, "闯关模式")
            kit.nap(1.7)
            continue
        if kit.dismiss_group_popup(sc):
            log("活动弹窗挡住导航 → 已关闭，重试")
            kit.nap(0.9)
            continue
        if i < 5:
            kit.nap(1.2)          # 转场/弹层淡入中，等一拍再看（别一帧就判死）
            continue
        log("既不在首页也不在关卡页，导航失败")
        return False
    return panel_here(sc)


# 扫荡面板的**专属**元素（任一命中即认为面板在场）。
# ⚠ 2026-10-22（批量跑 sweep_stage 直接判负）: 旧判据用的是 sweep_close —— 它只是
#   一张 40x40 的**通用蓝 X**，设置面板右上角的 X 实测 **0.991** 命中 → 兑换码用例
#   用完设置页残留时，本用例误判「已在快速扫荡面板」→ 接着找不到模式切换器
#   (sweep_to_normal/hero 只有 0.69/0.53) → mode_fail ×2 收场。
#   改用面板内才有的控件（模式切换器/页签栏/扫荡键/双倍键）判定，X 只用于**关闭**。
PANEL_MARKS = ("sweep_to_normal", "sweep_to_hero", "sweep_tabbar",
               "sweep_btn", "sweep_double")


def panel_here(sc: kit.Screen, th: float = 0.90) -> bool:
    """当前是不是「快速扫荡」面板（用专属控件判定，不用通用 X）。"""
    st = sc.look(*PANEL_MARKS, th=th)
    return any(st[n] is not None for n in PANEL_MARKS)


def _selected_tab_center(sc: kit.Screen):
    """页签条上「选中」的那个宽亮块中心(客户区坐标); 找不到返回 None。

    选中页签 = 条带里唯一的**半透明白 overlay**(实测比同行背景亮 +40~90, 绝对灰度
    只有 115~180 且向下渐变 —— 绝对阈值会漏, 必须用**行相对亮度**)。
    条带 y 用 sweep_tab4 模板的**原始命中**(0 阈值, 它总会命中某个页签文字)锚定,
    band 向上偏(亮顶边在文字上方 ~30px), 不写死 —— 面板布局漂移时跟着走。
    """
    anchor = sc.find("sweep_tab4", 0.0)
    if anchor is None:
        return None
    img = sc.grab()
    y = int(anchor[1])
    x0 = max(20, int(sc.w * 0.02))
    x1 = min(sc.w - 20, int(sc.w * 0.93))
    band = img[max(0, y - 30):min(img.shape[0], y + 8), x0:x1]
    if band.size == 0:
        return None
    g = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY).astype(np.int16)
    rel = g - np.median(g, axis=1, keepdims=True)     # 每像素相对本行背景的亮度
    col = (rel > 25).mean(axis=0)                     # 显著亮于背景的行占比
    solid = col >= 0.6
    runs: list[tuple[int, int]] = []                  # 实心段
    run_start = None
    for i, v in enumerate(list(solid) + [False]):
        if v and run_start is None:
            run_start = i
        elif not v and run_start is not None:
            runs.append((run_start, i))
            run_start = None
    if not runs:
        return None
    # 合并小断口(≤50px): 选中块上的**文字笔触**会把连续亮区切成几段(实测 3 段 95/41/87),
    # 页签之间的真间隙 ≥96px —— 按断口宽度区分两者
    merged = [list(runs[0])]
    for a, b in runs[1:]:
        if a - merged[-1][1] <= 50:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    best = max(merged, key=lambda r: r[1] - r[0])
    if best[1] - best[0] < 120:                       # 选中态实测宽 ~246px; 太窄的不是
        return None
    return (x0 + (best[0] + best[1]) // 2, y)


def select_tab4(sc: kit.Screen) -> bool:
    """确保 4星材料 页签处于选中态。

    2026-10-10 重写: 旧法只看 sweep_tab4(选中态)≥0.96, 但 3星选中态与 4星选中态
    只差一个数字, 分数随渲染漂移(3星选中态一度 ≥0.96 假阳性 → 整轮扫了 3星)。
    新判据以**几何**为准: 选中页签 = 条带上唯一的宽实心亮块, 其中心必须落在
    4星槽位(TAB4_SLOT)上; 不是就点槽位(幂等: 已选中再点=无操作), 点完复查。
    sweep_tab4 模板命中只作「几何失效时」的旧夹具回退。
    """
    slot_x, _slot_y = _bot.ref_to_client(*TAB4_SLOT, sc.w, sc.h)
    geo = _selected_tab_center(sc)
    if geo is not None:
        if abs(geo[0] - slot_x) <= TAB_SLOT_TOL:
            log("4星材料 已是选中态(几何)")
            return True
    elif sc.find("sweep_tab4", TAB_TH) is not None:
        log("4星材料 已是选中态")
        return True
    # 未选中(或几何说选中的是别的星) → 点 4星 槽位(点已选中的页签=无操作, 幂等)
    sc.click_at(slot_x, _bot.ref_to_client(*TAB4_SLOT, sc.w, sc.h)[1], "4星材料")
    kit.nap(1.1)
    geo = _selected_tab_center(sc)
    ok = geo is not None and abs(geo[0] - slot_x) <= TAB_SLOT_TOL
    if not ok:
        ok = geo is None and sc.find("sweep_tab4", TAB_TH) is not None
    log(f"4星材料 选中 → {ok} (选中块中心 {geo})")
    return ok


def handle_ad(sc: kit.Screen, timeout: float = 60.0) -> bool:
    """等广告看完（ad_rewarded 出现）再关。遇跳过卡弹窗选「不使用」不消耗道具。

    广告是微信**原生浮层**（按固定像素渲染，不随游戏画布缩放），且不同广告商会换皮
    → 模板走变体匹配（ad_close / _v2 / _v3 / _v4 / _v5…，任一变体命中即可）。若所有变体都
    命中不了（又换皮，实测 2026-10-11 千问广告就是黑底→深蓝底换皮；2026-11-04
    又出一种「试玩已结束」橙底皮肤），「关闭」按钮仍在**右上角固定像素位**
    → 兑底盲点该位置（kit.ad_close_pos）并复查是否已回到游戏。

    ⚠ 2026-11-04: 原来只有「超时(100s)才盲点」，且能不能关完全取决于 ad_rewarded
      （新皮肤压根不显示它）→ 现在用户口径的 **35s 上限**直接生效: 过 35s 就盲点关闭。
    ⭐ 2026-11-04 判层策略整体交给 kit.AdWatch（与 free_explore / free_treasure /
      ad_flow 共用同一份: 确认框放弃 / 跳过卡 / 35s 兜底 / 固定位盲点 / 关闭阈值）。
      本函数只剩「关完有没有回到面板」这一步业务判断。
    """
    w = kit.AdWatch()

    def back_on_page() -> bool:
        return (panel_here(sc) or sc.find("sweep_done", DONE_TH) is not None)

    while w.elapsed < timeout:
        st = sc.look(*w.flags())
        # page_here 只在能触发盲点的时段才算（<$AD_FALLBACK_AT 时 AdWatch 不用它，
        #   而 panel_here 要多匹配几个模板，没必要每拍都付这个成本）
        page_here = back_on_page() if w.elapsed >= kit.AD_FALLBACK_AT else False
        act = w.step(sc, st, page_here=page_here)
        if act in ("close", "close_force", "blind"):
            kit.nap(0.9)
            if back_on_page():
                log("关闭广告成功（已回到游戏）")
                return True
            if act == "blind" and w.blind_exhausted:
                # 点满 3 次都没回去 → 不再盲点，交给后续判层报错
                return False
            continue
        if act in ("giveup", "skip"):
            if act == "giveup":
                # 广告没播完就被点了关闭（或皮肤把「关闭」认成了播放中状态）→
                #   这一次没有翻倍奖励，别再空等；交给上层换关。
                log("广告未播完（出现「暂未获得奖励」确认框）→ 本轮没拿到翻倍奖励")
                return False
            kit.nap(0.8)
            continue
        if sc.dry:
            return False
        if w.overrun():             # 2026-12-10: 广告 ≤30s，过预算即卡死，别傻等
            log(f"广告流程超预算（t={w.elapsed:.0f}s）→ 提前收手")
            sc.shot("ad_overrun")
            return False
        kit.nap(1.1)
    log("广告等待超时")
    if back_on_page():          # 已经回到面板了就别再盲点（会点到面板右上角的 X）
        return True
    # 超时兑底：所有变体都没命中（广告又换皮）时，盲点右上角关闭位，复查是否已回到游戏
    for i in range(2):
        if back_on_page():
            log("已达业务页，不再盲点")
            return True
        # 2026-12-23: 连点换落点（主点可能落在药丸圆角外，见 kit.AD_CLOSE_FIXED_ALTS）
        sc.click_at(*kit.ad_close_pos_alt(sc.w, i), "广告超时兑底→右上关闭")
        kit.nap(0.8)
        if back_on_page():
            log("兑底关闭广告成功（已回到游戏）")
            return True
    return False


def close_overlay(sc: kit.Screen) -> bool:
    """关掉「扫荡完成」弹层：在弹层空白处点一下。"""
    for _ in range(4):
        if sc.find(OVERLAY_SIG, DONE_TH) is None:
            return True
        sc.click_base(BLANK[0], BLANK[1], "弹层空白处(关弹层)")
        kit.nap(0.8)
    ok = sc.find(OVERLAY_SIG, DONE_TH) is None
    log(f"弹层关闭 → {ok}")
    return ok


def select_material(sc: kit.Screen, mat) -> bool:
    """选材料类型。

    mat: "auto"(默认) = 读面板顶部 4 个计数取**真正最少**的那个；
         0 = 保持「全部」；1..4 = 直接指定图标序号(留给人工覆盖)。
    读不出（无模板/取帧失败/字形认不出）时**退化为「全部」**（安全：全扫不掉料），
    不再回退到旧假设「第 1 个最少」（以 2026-10-11 实测已证不成立）。
    """
    idx = None
    if mat in (None, "", "auto"):
        if sc.dry:
            return True
        frame = None
        try:
            frame = sc.grab()
        except Exception:  # noqa: BLE001  取帧失败不该中断用例
            frame = None
        if frame is not None:
            counts = mcount.read_row(frame)
            idx = mcount.argmin_material(frame)
            log(f"材料计数 {counts} → 最少的是第 {idx} 个" if idx else
                f"材料计数读不出({counts}) → 退化为「全部」")
        else:
            log("取帧失败 → 材料筛选退化为「全部」")
    else:
        idx = int(mat or 0)

    if not idx or idx < 1:
        log("材料筛选: 保持全部")
        return True
    x, y = MAT_ICONS[min(idx, 4) - 1]
    log(f"选材料类型 #{idx}（计数最少）({x},{y})")
    sc.click_base(x, y, f"材料类型#{idx}")
    kit.nap(1.1)
    return True


def one_round(sc: kit.Screen, idx: int, mode: str) -> str:
    log(f"—— 第 {idx} 轮 ——")
    if kit.dismiss_group_popup(sc):    # 弹窗半盖面板时 panel_here 仍可能为真 → 点扫荡会被吃掉
        log("活动弹窗盖住扫荡面板 → 已关闭")
        kit.nap(0.8)
    if clear_if_full(sc.rect, log, dry=sc.dry):    # 「背包已满」会盖住面板 → 先清理再重进
        log("背包已清理，重新进入扫荡面板")
        if open_panel(sc):
            ensure_mode(sc, mode)
            if mode == "normal":
                select_tab4(sc)
        kit.nap(1.0)
    hit = sc.find("sweep_btn", SWEEP_TH)
    if hit is None:
        log("没有可用的「扫荡」按钮（次数耗尽/体力不足）")
        return "no_sweep"
    sc.click(hit, "扫荡（最上面的可用行）")

    # ⚠ 2026-10-25: 旧版直接 sc.wait("sweep_double", 14) —— 这 14s 里活动弹窗
    #   「无尽限时小组赛」若自动弹出，会把「双倍奖励」整个盖住 → 误判成 "no_double"
    #   → 白丢一次翻倍机会（正是用户抱怨的「剩几个双倍奖励没用」）。改成边等边清弹窗。
    dbl = None
    if sc.dry:
        log("[dry] 等「双倍奖励」14s")
    else:
        end = kit.now() + 14.0
        while True:
            dbl = sc.find("sweep_double", DOUBLE_TH)
            if dbl is not None or kit.now() >= end:
                break
            if kit.dismiss_group_popup(sc):
                log("活动弹窗打断翻倍确认 → 已关闭，继续等")
                continue
            kit.nap(0.5)
    if dbl is None:
        log("未出现「双倍奖励」（可能本轮无翻倍机会）")
        close_overlay(sc)
        return "no_double"
    sc.click(dbl, "双倍奖励")

    ok_ad = handle_ad(sc)
    close_overlay(sc)
    if not ok_ad:
        sc.shot(f"sweep_stage_ad_fail{idx}")
        return "ad_timeout"
    log(f"第 {idx} 轮完成（奖励已翻倍）")
    return "ok"


def close_panel(sc: kit.Screen) -> None:
    """收尾: 关「扫荡完成」弹层 → 关快速扫荡面板。

    ⚠ 面板是 modal，普通返回箭头够不到（stage_back 在面板下只有 0.495）→ 不关就会
    卡在面板上，run_case 收尾的 goto_home 只能打印「找不到返回键，停手」就退出。
    2026-10-09 实跑收尾实测（面板开着、stage_back 0.495 / nav_home 0.577）。
    """
    close_overlay(sc)
    kit.dismiss_group_popup(sc)      # 活动弹窗盖着面板时 X 点不到（点在弹窗上=无效）
    for _ in range(3):
        hit = sc.find("sweep_close", 0.93)
        if hit is None:
            break
        sc.click(hit, "关闭扫荡面板(收尾)")
        kit.nap(1.1)
    # ⚠ 2026-10-25: 旧版只报 `not panel_here(sc)` —— 弹窗盖着面板时专属控件全被挡，
    #   panel_here 恒 False → 打印「收尾关面板 → True」而面板其实还开着（假成功）。
    still_popup = (sc.find(kit.GROUP_POPUP_X, 0.93) is not None
                   and (sc.find(kit.GROUP_POPUP_JOIN, 0.90) is not None
                        or sc.find(kit.GROUP_POPUP_LATER, 0.90) is not None))
    log(f"收尾关面板 → {not panel_here(sc) and not still_popup}"
        + ("（仍有活动弹窗挡住）" if still_popup else ""))


def ensure_context(sc: kit.Screen, mode: str, mat) -> bool:
    """确保身处「快速扫荡」面板，且模式 / 材料筛选都对。

    面板会被误关(点弹层空白可能连带关掉面板)，所以每轮开跑前都要确认一次。
    """
    if not panel_here(sc):
        log("不在扫荡面板，重新进入")
        if not open_panel(sc):
            return False
    if not ensure_mode(sc, mode):
        log(f"切换到 {mode} 模式失败")
        return False
    if mode == "normal" and not select_tab4(sc):
        sc.shot("sweep_stage_tab4_fail")
    select_material(sc, mat)
    # 材料图标行紧贴页签栏正下方，盲点若有偏差会落到页签上把 4星 切走 → 选完再复查一次
    if mode == "normal":
        select_tab4(sc)
    return True


def run_phase(sc: kit.Screen, mode: str, n: int, mat) -> dict:
    log(f"===== {mode} 模式 ×{n} =====")
    stat: dict[str, int] = {}
    if not ensure_context(sc, mode, mat):
        return {"mode_fail": 1}
    blank = 0                            # 连续无翻倍关数(翻倍是每关每日限次)
    for i in range(1, n + 1):
        if not panel_here(sc) and not ensure_context(sc, mode, mat):
            stat["ctx_fail"] = stat.get("ctx_fail", 0) + 1
            log("面板重进失败，结束本模式")
            break
        r = one_round(sc, i, mode)
        stat[r] = stat.get(r, 0) + 1
        if r == "no_sweep":
            sc.shot(f"sweep_stage_{mode}_stop{i}")
            log(f"{mode} 模式结束：没有可用关卡(次数/体力耗尽)")
            break
        if r == "no_double":
            blank += 1                   # 该关翻倍已用完 → 换下一关继续，连续 3 关都没有才收工
            if blank >= BLANK_LIMIT:
                sc.shot(f"sweep_stage_{mode}_stop{i}")
                log(f"{mode} 模式结束：连续 {blank} 关无翻倍机会")
                break
            log(f"该关无翻倍机会，换下一关继续 ({blank}/{BLANK_LIMIT})")
        else:
            blank = 0
        kit.nap(1.0)
    return stat


def run(sc: kit.Screen, args: kit.Args) -> bool:
    n = args.n_times(5)
    mat = args.extra.get("material", "auto")

    if sc.dry:
        log("== 侦查模式 ==")
        log(f"当前模式: {detect_mode(sc)}")
        for name, th in (("sweep_close", 0.93), ("stage_sweep", 0.90), ("stage_btn", 0.90),
                         ("sweep_tabbar", TABBAR_TH), ("sweep_tab4", TAB_TH),
                         ("sweep_to_hero", TOGGLE_TH), ("sweep_to_normal", TOGGLE_TH),
                         ("sweep_btn", SWEEP_TH), ("sweep_done", DONE_TH)):
            log(f"  {name:16s} {sc.find(name, th)}")
        log(f"[dry] 计划: 普通 ×{n} + 英雄 ×{n}，材料筛选 {mat}"
            f"（auto = 读 4 个计数取真正最少；0 = 全部；1..4 = 指定）")
        log("[dry] 会留证截图 sweep_stage_dry（dry 不写盘）")
        return True

    if not open_panel(sc):
        log("无法打开快速扫荡面板，退出")
        return False

    total: dict[str, int] = {}
    for mode in ("normal", "hero"):
        stat = run_phase(sc, mode, n, mat)
        for k, v in stat.items():
            total[k] = total.get(k, 0) + v

    log(f"===== 汇总: {total} =====")
    sc.shot("sweep_stage_final")
    close_panel(sc)                      # 收尾：面板不关掉，goto_home 够不到返回箭头
    ok = total.get("ok", 0)
    log(f"成功翻倍 {ok} 次（目标 {n * 2} 次）")
    return ok > 0


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "sweep_stage", "扫荡关卡（普通 5/5 + 英雄 5/5，吃双倍奖励）", run,
        plan=PLAN, prefix="", lock_ttl=3600, th=TH,
        default_max=5, extra_kv=("--material",),
    ))
