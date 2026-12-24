#!/usr/bin/env python
"""用例: 战队捐献（金币 2000 / 钻石 50 各 3 次/天）。

链路:
    首页 --(gd_entry 战队入口)--> 战队页 --(gd_donate_entry 捐献)--> 捐献页
    --> 点卡片底部按钮（2026-12-24 新版每张卡 **两个键**: 蓝「捐献1次」/ 黄「一键捐献」）
          金币: 直接「恭喜获得」
          钻石: 弹「确定要进行钻石捐献吗?」--> (勾「今日不再提示」) --> 确定
    -->「恭喜获得」--> claim_btn 领取 --> 回捐献页
    次数用完: 点后弹「XX捐献次数不足」(绿「确认」) --> 收掉 + 立即停手

    ⭐ 2026-12-24 版本更新新增「一键捐献」: 一次点完当日剩余次数(3 次) → 用户口径
      **改走一键捐献**, 循环到「次数不足」为止(次数上限仍由 times/--all 兜着);
      找不到一键键(旧版本/换皮)时自动退回逐次「捐献1次」。
    ⚠ 按钮**不裁模板**: 两张卡的按钮在同一条带上, 蓝/黄只差字色, 模板之间互命中
      0.85~0.92(实测) → 改成「颜色 + 位置」判: 同色块左=金币卡、右=钻石卡
      (标定见 BTN_BAND / _btn_centers 注释, 与 gd_chk 的勾选框判态同一思路)。
    ⚠ 入口是卡片**底部按钮**，不是卡片正中（点正中打在插画/EXP 条上，毫无反应）
    ⚠ 确认弹窗与「次数不足」提示层都是**半透明遮罩**: 底下捐献页标志照样满血命中
      (gd_title 1.000 / gd_gold_btn 0.999) → 判层必须先把这两层挑出来，否则在模态上瞎点
    ⚠ 点击会丢（实测约一半首次点击被吞、页面毫无变化）→ 点后先等结果，
      **确认仍停在捐献页且没有任何弹层**才重试，最多 3 次 ⇒ 不会重复花钱
    ⚠ 勾选框用**颜色判态**（纯色小方块模板在捐献页会误命中 0.81+）:
      未勾=靛蓝(B≈219) / 已勾=整块黄(R≈255) / 无弹窗=深底(R≈73)

用法:
    uv run python tools/cases/guild_donate.py [--type gold|diamond|both] [--times N] [--all]
                                              [--no-back] [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import bot as _bot  # noqa: E402
from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402

TH = 0.86            # 通用阈值
TH_CLAIM = 0.92      # 「领取」键: 很多页面都有同款，抬到 0.92 防串台
TH_BACK = 0.85       # 「返回」: 弹层/子页分数略降，用 0.85
TH_DLG = 0.88        # 确认弹窗标志「确定要进行」
TH_NOCNT = 0.88      # 提示层「捐献次数不足」/绿「确认」键
POPUP_WAIT = 4.5     # 点支付键后等「恭喜获得」/确认弹窗的最长秒数
                     # (2026-10-12 从 10s 收紧: 弹层动画实测 1~3s, 丢点击时
                     #  旧值每次白等满 10s 才重试 —— 3 次捐献多耗 ~20s)
PAGE_WAIT = 18.0     # **页间切换**的等待上限(实测上限 13.5s + 余量)。2026-10-18 零消耗探针实测(758x1397 窗口):
                     #   首页→战队页 13.1s / 捐献页→战队页 13.5s / 战队页→首页 11.0s
                     #   (这次不是点击偏了 —— 探针里「战队入口」命中 (650,976) 0.982、
                     #   「捐献」命中 (649,930) 0.963，点后页面都确实切了 ✓)
                     #   ⚠ 切换期间画面是过渡帧 → state() 判 UNKNOWN，旧值 6.0s 恰好
                     #   撞在过渡段里 → wait_state 返回 ? → `if st == UNKNOWN` 直接退场,
                     #   日志就变成「→ ? / 未能进入捐献页」(2026-10-18 13:05 那次)
BACK_WAIT = PAGE_WAIT  # 点领取后等回捐献页(同一类页间切换, 别再单开一个小值)
CLICK_TRIES = 3      # 支付键最多点几次(丢点击重试; 重试前必查状态, 不会重复捐)
# 勾选框内框(颜色判态)。坐标是在 812x1518 实帧 _guildtest_dialog{,_chk}.png 上量的:
# 两帧唯一差异连通块 = 53x53 中心(345,809)，框内 34x34 即 (331,791)。
CHK = _bot.measured_rect(331, 791, 34, 34, (812, 1518))
ALL_MAX = 9          # --all 的上限(真上限由「点后没弹层」兜住, 这里只防死循环)

HOME, GUILD, DONATE, POPUP, DIALOG, NOCNT, UNKNOWN = ("HOME", "GUILD", "DONATE", "POPUP",
                                                      "DIALOG", "NOCNT", "?")

BTN = {
    "gold": ("gd_gold_btn", "金币捐献 2000"),
    "diamond": ("gd_diamond_btn", "钻石捐献 50"),
}

# ---- 2026-12-24 新版按钮判据(颜色 + 位置, 不裁模板) ----
# 实测(845x1521 真帧 shots/_upd24_donate.png):
#   蓝「捐献1次」 bbox(86,1103,146,58) c(159,1131) / bbox(474,1103,145,57) c(546,1131)
#   黄「一键捐献」 bbox(252,1103,145,57) c(322,1131) / bbox(639,1103,145,59) c(710,1131)
#   → 同一行, 左=金币卡、右=钻石卡; 蓝=1 次、黄=一键。
#   为什么不用模板: 两张卡的按钮只差卡片底色, 实测「带价格行」的模板互命中 0.85~0.92,
#   模板阈值 0.86 分不开(会点错卡 → 花错货币)。颜色 + 左右位置是硬判据。
BTN_BAND = (55, 1075, 745, 115)   # 按钮行(基准坐标): x,y,w,h
BTN_MIN_AREA = 4000               # 按钮实测 ~7000~7900; 卡边橙色装饰条 1506 → 排除
BTN_MIN_H = 40                    # 同上(装饰条 h=15)
BTN_V = 120                       # 亮度下限(两色共用)


def _btn_centers(sc: kit.Screen, img=None) -> dict[str, tuple[int, int]]:
    """捐献页两张卡的按钮中心: {gold_single, gold_one, diamond_single, diamond_one}。

    按颜色找连通块(蓝=捐献1次 / 黄=一键捐献), 同色按 x 排序: 左=金币卡, 右=钻石卡。
    判不出/缺色返回空字典(调用方据此报错或退回旧的逐次路径)。
    """
    import numpy as np  # 局部导入: 本用例其余部分不需要 numpy

    x0, y0, w, h = _bot.ref_rect_to_client(*BTN_BAND, sc.w, sc.h)
    reg = (sc.grab() if img is None else img)[y0:y0 + h, x0:x0 + w]
    if reg.size == 0:
        return {}
    hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
    hh, ss, vv = (hsv[:, :, i].astype(int) for i in range(3))
    masks = {
        "single": (hh > 95) & (hh < 115) & (ss > 120) & (vv > BTN_V),      # 蓝
        "one": (hh > 15) & (hh < 35) & (ss > 140) & (vv > 150),            # 黄
    }
    out: dict[str, tuple[int, int]] = {}
    for kind, mask in masks.items():
        n, _lab, st, ce = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
        blobs = [(int(ce[i][0]), int(ce[i][1]), int(st[i, 4]), int(st[i, 3]))
                 for i in range(1, n)
                 if st[i, 4] >= BTN_MIN_AREA and st[i, 3] >= BTN_MIN_H]
        blobs.sort()
        if len(blobs) < 2:
            log(f"⚠ 按钮行里 {kind} 色块只有 {len(blobs)} 个(期望 2): {blobs}")
            continue
        out[f"gold_{kind}"] = (blobs[0][0] + x0, blobs[0][1] + y0)
        out[f"diamond_{kind}"] = (blobs[-1][0] + x0, blobs[-1][1] + y0)
    return out

PLAN = """[dry] 计划:
  首页 --(gd_entry 战队入口)--> 战队页 --(gd_donate_entry 捐献)--> 捐献页
  --> 点卡片底部按钮: 优先黄「一键捐献」(2026-12-24 新版, 一次捐完当日剩余次数),
      没有该键才退回蓝「捐献1次」(金币 2000 / 钻石 50)
          金币: 直接「恭喜获得」
          钻石: 弹「确定要进行钻石捐献吗?」--> (勾「今日不再提示」) --> 确定
  -->「恭喜获得」--> claim_btn 领取 --> 回捐献页
  次数用完: 点后弹「XX捐献次数不足」(绿「确认」) --> 收掉 + 立即停手
  点后无任何弹窗且仍在捐献页 = 丢点击 => 最多重试 3 次(重试前必查状态，不会重复捐)
  重试后仍无弹窗 = 次数用尽/货币不足 => 立即停手
  收尾: 捐献页 X(gd_close) --> 战队页 返回(ral_back) --> 首页"""


def _chk_checked(sc: kit.Screen) -> bool | None:
    """「今日不再提示」是否已勾选(颜色判态，比纯色方块模板稳)。

    实测: 未勾 = 靛蓝空格(B≈219 G≈136 R≈18); 已勾 = 整块黄(R≈255 G≈252 B=0);
    没有弹窗时该处是深底(B≈122 R≈73) -> 返回 None。
    """
    x, y, w, h = CHK
    # 邻域扫描判态: 真机上弹窗落点会随会话漂 5~15px → 只按固定点采样会**漏判**。
    # 在 CHK 周围 ±28px 内找特征色块（该范围内不会碰到其它黄 UI: 确认键 ~200px 外）。
    # 先返回最强的「整块黄=已勾」；没黄但有靛蓝空格=未勾；都没有=无弹窗。
    # 一次抓帧复用（roi 不传 img 会每格抓一次整屏 → 慢 5 倍以上）。
    img = sc.grab()
    hit_blue = False
    for dy in range(-28, 29, 4):
        for dx in range(-28, 29, 4):
            roi = sc.roi(x + 8 + dx, y + 8 + dy, w - 16, h - 16, img=img)
            if roi.size == 0:
                continue
            b, g, r = (float(roi[:, :, i].mean()) for i in range(3))
            if r > 180 and g > 180:
                return True
            if b > 150 and r < 90:
                hit_blue = True
    if hit_blue:
        return False
    return None


def state(sc: kit.Screen) -> str:
    """按页面标志判层: 确认弹窗/不足提示 > 恭喜获得弹层 > 捐献页 > 战队页 > 首页 > 未知。

    判层顺序要紧: 确认弹窗与「次数不足」提示层都只是**半透明遮罩**，底下捐献页的标志依然
    满血命中(gd_title 1.000 / gd_gold_btn 0.999) -> 必须先把这两层挑出来；
    「恭喜获得」是全屏暗幕(标题被压到 0.446)，用 claim_btn 命中且 gd_title 不命中判定。
    首页专属标志只能用 stage_btn(闯关模式)；nav_home 在子页也有(不可用)。
    """
    st = sc.look("gd_confirm_title", "gd_no_cnt_title", "gd_no_cnt_ok", "claim_btn",
                 "gd_title", "gd_donate_entry", "gd_entry", "stage_btn")
    d = st["gd_confirm_title"]
    if d is not None and d[2] >= TH_DLG:
        return DIALOG
    nt, no = st["gd_no_cnt_title"], st["gd_no_cnt_ok"]
    if (nt is not None and nt[2] >= TH_NOCNT) or (no is not None and no[2] >= TH_NOCNT):
        return NOCNT
    c = st["claim_btn"]
    if c is not None and c[2] >= TH_CLAIM and st["gd_title"] is None:
        return POPUP
    if st["gd_title"] is not None:
        return DONATE
    if st["gd_donate_entry"] is not None:
        return GUILD
    if st["stage_btn"] is not None:
        return HOME
    return UNKNOWN


def wait_state(sc: kit.Screen, want: str, timeout: float = BACK_WAIT,
               interval: float = 0.35, honest: bool = False) -> str:
    """等到达 want。honest=True 表示「真的到了」: 连续两次间隔 1.5s 都命中才算，
    避开弹层淡出动画期(状态已在捐献页、但底下还有隐形遮罩吞点击)。"""
    end = kit.time.time() + timeout
    while True:
        st = state(sc)
        if st == want:
            if not honest:
                return st
            kit.nap(0.8)
            if state(sc) == want:
                return st
        if kit.time.time() >= end:
            return st
        kit.nap(interval)


def _click_wait_result(sc: kit.Screen, hit, label: str) -> str:
    """点一次并等「有新弹层出现」，返回 POPUP/DIALOG/NOCNT/其它状态。

    丢点击对策: 支付键点击可能被吞(实测)，因此只在「点击后彻底没变化、且确认仍在捐献页」
    时才交给上层重试。若已出现任何弹层则立刻返回，绝不重点。
    """
    sc.click(hit, label)
    end = kit.time.time() + POPUP_WAIT
    while kit.time.time() < end:
        st = state(sc)
        if st in (POPUP, DIALOG, NOCNT):
            return st
        if st != DONATE:      # 跑到了别的层 -> 立即上报，不重试
            return st
        kit.nap(0.35)          # 2026-10-17: 0.6→0.35（state() 已提速，密一点更快捕捉弹层）
    return state(sc)


def dismiss_nocnt(sc: kit.Screen) -> bool:
    """收掉「XX捐献次数不足」提示层(绿「确认」)—— 这是个明确的停止信号。"""
    hit = sc.find("gd_no_cnt_ok", TH_NOCNT)
    if hit is None:
        log("[warn] 提示层里找不到绿「确认」")
        sc.shot("fail_nocnt_ok")
        return False
    sc.click(hit, "确认(次数不足提示)")
    st = wait_state(sc, DONATE, timeout=PAGE_WAIT)
    log(f"  → {st}")
    return True


def handle_dialog(sc: kit.Screen, confirm: bool) -> bool:
    """确认弹窗: 把「今日不再提示」勾上(下次跳过)，然后确定/取消。

    没勾上就点一下勾选框 -> 后续轮次不再弹窗；已勾选/识别不到则直接继续。
    """
    st = _chk_checked(sc)
    if st is False:
        sc.click_base(CHK[0] + CHK[2] // 2, CHK[1] + CHK[3] // 2, "勾选「今日不再提示」")
        kit.nap(0.8)
    elif st is True:
        log("「今日不再提示」已勾选")
    else:
        log("[warn] 勾选框颜色判不出态，跳过勾选")
    key = "gd_confirm_ok" if confirm else "gd_cancel"
    hit = sc.find(key, TH)
    if hit is None:
        log(f"确认弹窗里找不到 {key}")
        sc.shot("fail_dialog_key")
        return False
    sc.click(hit, "确定" if confirm else "取消")
    return True


def enter_donate(sc: kit.Screen) -> bool:
    """从任意页进到捐献页: 首页→战队页→捐献页；已在捐献页/弹层则原路收拢。"""
    st = state(sc)
    log(f"当前状态 {st}")
    for _ in range(1, 5):
        if st == DONATE:
            return True
        if st == UNKNOWN:
            # ⚠ 2026-10-22（批量跑实测）: 回首页后游戏会**自动弹**「无尽限时小组赛」，
            #   半透明遮罩把首页标志 stage_btn 压到 0.49（nav_home 仍 0.96）→ 判层变 '?'。
            #   旧版对 UNKNOWN 没有任何分支 → 循环空转 4 次直接「进捐献页失败」。
            # ⚠ 2026-12-16: 同一活动的**结算排行页**(页标「无尽限时小组赛」+ 页底「领取奖励」)
            #   既不是弹窗也不是首页, 没有任何返回键 → 必须点「领取奖励」离页, 否则
            #   dismiss_group_popup 判否 → 「回不到首页」中止(logs/guild_20261216-093126.log,
            #   留证帧 _guild_fail_unknown.png 就是该页)。
            if kit.claim_group_rank(sc):
                log("检出「无尽限时小组赛」结算页 → 点「领取奖励」离开后重判")
                st = wait_state(sc, HOME, timeout=PAGE_WAIT)
                log(f"  → {st}")
                continue
            if kit.dismiss_group_popup(sc):
                log("发现首页活动弹窗（无尽限时小组赛）→ 先关掉")
                st = wait_state(sc, HOME, timeout=PAGE_WAIT)
                log(f"  → {st}")
                continue
            # 只有**真的看得见**返回/回首页键才动（未知页上盲点=乱点，自检⑤要求零点击）
            nav = sc.look(kit.HOME_NAV, kit.BACK_KEY, *kit.BACK_KEY_MORE)
            if any(v is not None for v in nav.values()):
                log("未知页但还有返回/回首页键 → 先回首页再继续")
                if kit.goto_home(sc):
                    st = state(sc)
                    log(f"  → 回首页后 {st}")
                    continue
            log("当前是未知页面且回不到首页 → 中止")
            sc.shot("fail_unknown")
            return False
        if st == DIALOG:      # 残留弹窗: 取消掉(不花钱)，免得后面在弹窗上瞎点
            log("发现残留确认弹窗 → 先取消")
            handle_dialog(sc, confirm=False)
            st = wait_state(sc, DONATE, timeout=PAGE_WAIT)
            log(f"  → {st}")
            continue
        if st == NOCNT:       # 残留「次数不足」提示: 收掉
            log("发现残留「次数不足」提示层 → 收掉")
            dismiss_nocnt(sc)
            st = state(sc)
            continue
        if st == HOME:
            e = sc.find("gd_entry")
            if e is None:
                log("首页找不到「战队」入口(gd_entry)")
                sc.shot("fail_entry")
                return False
            sc.click(e, "战队入口")
            st = wait_state(sc, GUILD, timeout=PAGE_WAIT)
            log(f"  → {st}")
            if st == UNKNOWN:
                sc.shot("fail_after_entry")
                return False
            if st == HOME:          # 没点动(红点位置/动画)，再试一次
                continue
        if st == GUILD:
            d = sc.find("gd_donate_entry")
            if d is None:
                log("战队页找不到「捐献」(gd_donate_entry)")
                sc.shot("fail_donate_entry")
                return False
            sc.click(d, "捐献")
            st = wait_state(sc, DONATE, timeout=PAGE_WAIT)
            log(f"  → {st}")
            if st == UNKNOWN:
                sc.shot("fail_after_donate")
                return False
        if st == POPUP:
            c = sc.find("claim_btn", TH_CLAIM)
            if c is None:
                return False
            sc.click(c, "领取(残留弹层)")
            st = wait_state(sc, DONATE, timeout=PAGE_WAIT)
            log(f"  → {st}")
    log(f"进捐献页失败(停在 {st}, 步数用尽)")
    sc.shot("fail_enter")
    return False


def _pick_button(sc: kit.Screen, kind: str,
                 *, one_shot: bool = True) -> tuple["tuple[int, int] | None", str, bool]:
    """选这一次要点的按钮: 返回 (坐标, 说明, 是否认出四键新版)。

    四键新版(颜色全认得出) → 一键优先; 认不出 → 退回旧模板 `gd_gold_btn`/`gd_diamond_btn`。
    拆成独立函数是为了让自检能只验「选哪个键」而不跑整条广告/领取链路。
    """
    tpl, _label = BTN[kind]
    centers = _btn_centers(sc)
    new_ui = all(f"{k}_{v}" in centers for k in BTN for v in ("one", "single"))
    if new_ui:
        order = ((f"{kind}_one", "一键捐献"), (f"{kind}_single", "捐献1次")) if one_shot \
            else ((f"{kind}_single", "捐献1次"),)
        for key, name in order:
            if centers.get(key):
                return centers[key], name, True
    h = sc.find(tpl)
    if h is None:
        return None, "", new_ui
    return (h[0], h[1]), "捐献1次", new_ui


def donate_once(sc: kit.Screen, kind: str, *, one_shot: bool = True) -> tuple[bool, str]:
    """点一次按钮 → (钻石:确认弹窗→确定) → 「恭喜获得」→ 领取 → 回捐献页。

    入口选取(2026-12-24 新版)：
      ① 页面能按颜色认出**四键新版**(蓝「捐献1次」×2 + 黄「一键捐献」×2)
         → 优先黄「一键捐献」(one_shot=True, 一次捐完当日剩余次数); 该键缺失时退蓝「捐献1次」
      ② 认不出新版(只有旧两键) → 退回模板 `gd_gold_btn` / `gd_diamond_btn`(旧行为不变)
    ⚠ 必须有「四键齐全」才走颜色路径: 旧版页面的黄键就是唯一按钮, 只按颜色
      会把旧页当成新版一键键(自检回放已复现) → 老页面走老模板。

    返回 (是否成功, 原因)。丢点击最多重试 CLICK_TRIES 次；
    一旦弹出「次数不足」提示层 → 立即收掉并停手(次数用尽的确切信号)。
    """
    tpl, label = BTN[kind]
    pos, how, new_ui = _pick_button(sc, kind, one_shot=one_shot)
    if pos is None:
        return False, f"找不到按钮({tpl}; 新版色块={'齐' if new_ui else '不全'})"
    label = f"{how}({label})"
    hit = (pos[0], pos[1], 1.0)          # 坐标入口: 与模板命中同形, 下游 sc.click 照用

    st = UNKNOWN
    for attempt in range(1, CLICK_TRIES + 1):
        where = "" if attempt == 1 else f"(第 {attempt} 次)"
        st = _click_wait_result(sc, hit, f"{label} 支付键{where}")
        if st == DIALOG:
            log(f"  → 确认弹窗(第 {attempt} 次点击生效)")
            if not handle_dialog(sc, confirm=True):
                return False, "dialog"
            st = wait_state(sc, POPUP, POPUP_WAIT)
            break
        if st == NOCNT:
            log(f"  → 「捐献次数不足」提示层(第 {attempt} 次点击生效) = 今日次数已用完")
            dismiss_nocnt(sc)
            sc.shot(f"nocnt_{kind}")
            return False, "nocnt"
        if st == POPUP:
            break
        log(f"  点后无任何弹层且仍在捐献页 → 判定丢点击{where}")
        kit.nap(1.2)
    if st != POPUP:
        if st == NOCNT:
            dismiss_nocnt(sc)
            return False, "nocnt"
        log(f"点后未出现「恭喜获得」(现在 {st}) → 判定次数用尽/货币不足，停手")
        sc.shot(f"nopopup_{kind}")
        return False, "nopopup"

    # wait_state 的 POPUP 判定本身就是 claim_btn≥TH_CLAIM 命中(state()), 到这里
    # 键必然在场 —— 旧版再 wait 6s 是纯冗余(最多再白耗 6s/次)
    pop = sc.find("claim_btn", TH_CLAIM)
    if pop is None:
        log("弹层里找不到「领取」(claim_btn)")
        sc.shot(f"fail_claim_{kind}")
        return False, "claim"
    sc.click(pop, "领取(恭喜获得)")
    st = wait_state(sc, DONATE, BACK_WAIT, honest=True)
    if st != DONATE:
        log(f"[warn] 领取后没回到捐献页({st})")
        sc.shot(f"stuck_{kind}")
        return False, "stuck"
    return True, "ok"


def back_home(sc: kit.Screen) -> bool:
    """捐献页 → 战队页 → 首页。"""
    for _ in range(4):
        st = state(sc)
        if st == HOME:
            return True
        if st == DIALOG:
            handle_dialog(sc, confirm=False)
            kit.nap(0.8)
            continue
        if st == NOCNT:
            dismiss_nocnt(sc)
            kit.nap(1.0)
            continue
        if st == DONATE:
            c = sc.find("gd_close", TH_BACK) or sc.find("ral_back", TH_BACK)
            if c is None:
                log("捐献页找不到关闭/返回键")
                sc.shot("fail_back")
                return False
            sc.click(c, "关闭 X")
        elif st == POPUP:
            c = sc.find("claim_btn", TH_CLAIM)
            if c is None:
                return False
            sc.click(c, "领取(残留弹层)")
        elif st in (GUILD, UNKNOWN):
            b = sc.find("ral_back", TH_BACK)
            if b is None:
                log(f"{st}: 找不到「返回」")
                sc.shot("fail_back")
                return False
            sc.click(b, "返回")
        kit.nap(1.2)
    st = state(sc)
    log(f"收尾结束状态 {st}")
    return st == HOME


def parse_kinds(arg: str) -> list[str]:
    if arg == "both":
        return ["gold", "diamond"]
    if arg in BTN:
        return [arg]
    raise SystemExit(f"未知 --type {arg} (gold/diamond/both)")


def run(sc: kit.Screen, args: kit.Args) -> bool:
    # 默认 = both × 各 3 次(金 3/日 + 钻 3/日, 与额度一致)。
    # ⚠ 2026-10-11 实测: 旧默认 `type or "gold"` + times=1 只捐一次金币、
    #   钻石压根不碰 —— 每日 6 次捐献漏掉 5 次。
    kinds = parse_kinds(args.type or "both")
    times = ALL_MAX if args.all else args.n_times(3)
    log(f"计划: {args.type or 'both'} x{times} 次")

    st = state(sc)
    log(f"当前状态 {st}")
    if sc.dry:
        for k in kinds:
            _n, label = BTN[k]
            if st == DONATE:
                centers = _btn_centers(sc)
                log(f"[dry] {label}: 一键捐献键="
                    f"{centers.get(f'{k}_one') or '未命中'} / 捐献1次键="
                    f"{centers.get(f'{k}_single') or '未命中'}")
            else:
                log(f"[dry] {label}: 不在捐献页，需先进入(首页→战队→捐献)")
        log("[dry] 计划输出完毕(未点击)")
        return True

    if not enter_donate(sc):
        log("未能进入捐献页")
        return False

    done = 0
    for k in kinds:
        for i in range(1, times + 1):
            if state(sc) != DONATE:
                log(f"[warn] 第 {i} 次前状态 {state(sc)} ≠ 捐献页 → 停手")
                break
            _n, label = BTN[k]
            log(f"{label} 第 {i}/{times} 次(一键优先)")
            ok, why = donate_once(sc, k, one_shot=True)
            if not ok and why.startswith("找不到按钮"):
                log("⚠ 画面里没有「一键捐献」键(旧版本?) → 退回逐次「捐献1次」")
                ok, why = donate_once(sc, k, one_shot=False)
            if ok:
                done += 1
                log(f"  ✓ 捐献成功(累计 {done})")
            else:
                log(f"  停止: {why}")
                if why == "stuck":
                    back_home(sc)
                    log("异常中止(状态错位)，已尝试收尾")
                    return False
                break
        # 金币次数用尽不该拦着钻石 → 继续下一种
    log(f"本次成功捐献 {done} 次")
    ok = back_home(sc)
    log("收尾" + ("完成(已回首页)" if ok else "未确认回到首页，见日志"))
    return done > 0


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "guild_donate", "战队捐献（金币 2000 / 钻石 50，各 3 次/日）", run,
        plan=PLAN, prefix="guild_", lock_ttl=300, th=TH,
        default_max=3,     # 默认各 3 次/日(2026-10-11 修: 旧默认 1 只捐一次金币, 钻石不碰)
    ))
