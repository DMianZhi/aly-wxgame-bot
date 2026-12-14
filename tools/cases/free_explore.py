#!/usr/bin/env python
"""用例: 星际探索（快速探索免费/看广告领取，默认 3 轮）。

链路:
    首页 → 点星际探索(star_explore) → 打开面板(exp_close)
    → 若已探索满: 点绿色领取(exp_claim) → 恭喜弹窗(claim_btn) 领取
    → 点快速探索(exp_quick) → 快速探索弹窗
    → 弹窗内领取按钮两种形态:
          第1次: 绿色「免费领取」(exp_free) → 直接弹恭喜获得
          之后:  蓝色「▶领取」(exp_video)  → 播广告 → ad_rewarded → ad_close → 恭喜获得
    → 点恭喜弹窗领取(claim_btn) → 回弹窗(次数-1) → 重复 n 次
    → 关弹窗(exp_popup_close) → 关面板(exp_close) → 回首页

    ⚠ 阈值 0.90 起步: exp_claim(绿「领取」) 在「免费领取」上有 0.86 误匹配 → 抬到 0.93
    ⚠ 次数耗尽的特征: 弹窗开着但没有领取按钮 → 判定 exhausted 而不是失败

用法:
    uv run python tools/cases/free_explore.py [--max=3] [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402

TH = 0.90               # 本用例整页阈值高于默认 0.86
CLAIM_TH = 0.93         # exp_claim 需高阈值(与「免费领取」区分)
REWARD_TIMEOUT = 60     # 点领取后等广告+恭喜的最长时间（2026-12-10: 120→60，广告 ≤30s）
# 面板**上滑淡入**: 右上角 X(exp_close) 比内容先画出来 → 只拍一帧必把「还没画完」
# 当成「次数耗尽」（2026-12-15 假成功事故，见 wait_buttons）
BTN_SETTLE = 4.0        # 至少等这么久（实测内容键 t≈2.8s 才认全）
BTN_CONFIRM = 3         # 且连续这么多拍都认不出任何入口键
BTN_INTERVAL = 0.8      # 每拍间隔（每拍强制重截，绕开 0.45s 帧缓存）
BTN_TIMEOUT = 10.0      # 兜底：再慢也不白等
PAGE = "exp_popup_close"  # 领取弹窗的框（判「业务页已回」用；只做保护，不当判据）
# 广告层的判层策略（35s 上限 / 固定位兜底 / 确认框放弃 / 关闭重试间隔）全在 kit.AdWatch

PLAN = """[dry] 计划:
  首页 --(star_explore 星际探索)--> 面板(exp_close)
  --> 等面板内容画出来（上滑淡入 ~2.8s，右上角 X 先出现）
  --> 若已探索满: exp_claim 领取 → 恭喜(claim_btn)
  --> exp_quick 快速探索 → 弹窗 → 绿 exp_free(直接发) / 蓝 exp_video(看广告) → 恭喜领取
  --> 重复 n 轮(默认 3) → 关弹窗(exp_popup_close) → 关面板(exp_close) → 回首页
  ⚠ exp_claim 阈值须 ≥0.93（在「免费领取」上会 0.86 误匹配）
  ⚠ 弹窗开着但无领取按钮 = 次数耗尽（不是失败）——但必须**连续多拍**都认不出才算"""

def wait_buttons(sc: kit.Screen) -> tuple[dict, bool]:
    """等面板上的入口键画出来；连续多拍都没有才返回 (st, exhausted=True)。

    ⭐ 2026-12-15 假成功事故: 点开面板后 `wait("exp_close")` 在 t≈1.4s 就命中 ——
       右上角的 X 比内容**先**画出来；随后用**同一帧**判「无领取键且无快速探索」→
       记「今日次数已耗尽」→ 0 轮也返回成功（用户: 明明失败了却报成功，当天 4~6 次白丢）。
       同一块面板实测: t≈1.4s 只有 exp_close 0.95，t≈2.8s 才 exp_quick/exp_claim 0.99。
    → 每拍强制重截；连续 BTN_CONFIRM 拍、且已等够 BTN_SETTLE 秒仍认不出，才算真没有，
      并把各模板最高分打出来（分清「真没有」和「没认出来」）。
    """
    names = ("exp_free", "exp_video", "exp_quick", "exp_claim")
    top = dict.fromkeys(names, 0.0)
    t0 = kit.now()
    misses = 0
    while True:
        st = sc.look(*names, fresh=True)
        for n in names:
            if st[n] is not None:
                top[n] = max(top[n], st[n][2])
        if any(st[n] is not None for n in names):
            return st, False
        misses += 1
        waited = kit.now() - t0
        detail = " ".join(f"{n}={top[n]:.3f}" for n in names)
        if misses >= BTN_CONFIRM and waited >= BTN_SETTLE:
            log(f"面板已连拍 {misses} 拍({waited:.1f}s)仍认不出入口键: {detail}")
            return st, True
        if waited >= BTN_TIMEOUT:
            log(f"等面板入口键超时({waited:.1f}s): {detail}")
            return st, True
        kit.nap(BTN_INTERVAL)

def claim_hit(st: dict):
    """面板上「已探索满」的绿领取键；分数不够 0.93 的一律不当领取键。"""
    v = st.get("exp_claim")
    if v is None:
        return None
    if v[2] < CLAIM_TH:
        log(f"exp_claim 只到 {v[2]:.3f} < {CLAIM_TH}（疑似「免费领取」误匹配）→ 不当领取键")
        return None
    return v


def claim_button(sc: kit.Screen):
    """弹窗内当前领取按钮: 绿「免费领取」或 蓝「看广告领取」→ (名字, 命中)。

    ⚠ find_any 返回的是 (命中, 名字)，本函数按调用方约定换成 (名字, 命中)。
    2026-10-09 实跑事故: 返回顺序写反 → 调用方拿到 name=(x,y,score)、hit="exp_free"，
    `if hit is None` 判不出、随后 sc.click(hit) 把字符串当命中结果 → ValueError 崩溃。
    """
    hit, name = sc.find_any(("exp_free", "exp_video"))
    return name, hit


def handle_reward(sc: kit.Screen, idx: int) -> bool:
    """等广告/恭喜弹窗并完成领取（判层策略在 kit.AdWatch，2026-11-04 抽出）。

    ⚠ 2026-10-15 实跑卡死(第2轮 等 120s 超时): 旧条件要求「已获得奖励」也命中才点关闭
      → 换肤/分数偏低时一次都不点 → 空转到超时。现在由 AdWatch 统一处理「看到关闭就点」
      + 「35s 到点仅凭关闭关」+ 「一个都认不出就固定位盲点」。
    ⭐ 2026-11-04 新皮肤（「试玩已结束」橙底）实测这里**曾经**连「关闭」都拿不到 →
      现在多了固定位兜底；同时补上 AdWatch 里的「暂未获得奖励」确认框分支（原来没有，
      那种模态框一弹只会傻等到超时）。
    """
    w = kit.AdWatch()
    while w.elapsed < REWARD_TIMEOUT:
        st = sc.look(*w.flags(), PAGE)
        log(f"  第{idx}轮 t={w.elapsed:5.1f} 跳过卡={st[kit.AD_SKIP] is not None} "
            f"确认框={st[kit.AD_GIVEUP] is not None} 已获奖励={st[kit.AD_REWARDED] is not None} "
            f"广告关闭={st[kit.AD_CLOSE] is not None} 恭喜领取={st[kit.CLAIM] is not None}")
        # 弹窗框已在（右上角 X 命中）= 业务页已回 → 别让 35s 固定位盲点去点那个 X
        act = w.step(sc, st, page_here=st.get(PAGE) is not None)
        if act == "claim":
            return True
        if act == "giveup":
            # 广告没播完就被点了关闭 → 本轮拿不到奖励，别在原地空转
            log(f"第{idx}轮 广告未播完（出现「暂未获得奖励」确认框）→ 本轮判失败")
            sc.shot(f"explore_noreward{idx}")
            return False
        if w.overrun():          # 2026-12-10: 广告 ≤30s，过预算即是卡死，别再傻等
            log(f"第{idx}轮 广告流程超预算（t={w.elapsed:.0f}s）→ 提前收手")
            sc.shot(f"explore_overrun{idx}")
            return False
        kit.nap(0.8)

    log(f"第{idx}轮 等待奖励超时")
    sc.shot(f"explore_fail_reward{idx}")
    return False


def one_round(sc: kit.Screen, idx: int, st: dict | None = None) -> str:
    """一轮。返回 \"done\" / \"exhausted\" / \"fail\"。

    st: 调用方已经等稳的面板命中表（省一次 4s 白等）；None 则本函数自己等。
    """
    if st is None:
        st, _ = wait_buttons(sc)
    name = "exp_free" if st["exp_free"] is not None else (
        "exp_video" if st["exp_video"] is not None else None)
    hit = st[name] if name else None
    if hit is None:
        q = st["exp_quick"]
        if q is None:
            log(f"第{idx}轮: 面板已稳定仍无领取按钮/快速探索 → 今日次数已耗尽")
            sc.shot(f"explore_exhausted{idx}")
            return "exhausted"
        if sc.dry:
            log(f"[dry] 第{idx}轮: 计划点快速探索 {q} → 等弹窗领取按钮 → 领取")
            return "done"
        sc.click(q, "快速探索")
        if not sc.wait("exp_free", 12) and not sc.wait("exp_video", 1):
            if sc.find("exp_popup_close") is not None:
                log(f"第{idx}轮: 弹窗已开但无领取按钮 → 今日次数已耗尽")
                return "exhausted"
            log(f"第{idx}轮: 快速探索未弹出弹窗")
            sc.shot(f"explore_fail_popup{idx}")
            return "fail"
        name, hit = claim_button(sc)

    what = "免费领取(绿)" if name == "exp_free" else "看广告领取(蓝)"
    log(f"第{idx}轮 领取按钮: {name} {hit}")
    if sc.dry:
        log(f"[dry] 第{idx}轮: 计划点 {what} → 等广告/恭喜弹窗 → 领取")
        return "done"

    sc.click(hit, what)
    return "done" if handle_reward(sc, idx) else "fail"


def close_panels(sc: kit.Screen) -> bool:
    """关弹窗 → 关面板 → 确认回首页。"""
    h = sc.find("exp_popup_close")
    if h is not None:
        sc.click(h, "快速探索弹窗X")
        kit.nap(0.8)
    h = sc.find("exp_close")
    if h is not None:
        sc.click(h, "星际探索面板X")
        kit.nap(1.1)
    back = sc.find("star_explore") is not None
    log("已回首页" if back else "未确认回到首页")
    return back


def run(sc: kit.Screen, args: kit.Args) -> bool:
    rounds = max(1, args.max or 1)
    log(f"计划 {rounds} 轮")

    if sc.find("star_explore") is None:
        log("当前不在首页，先清理遗留弹窗/面板")
        close_panels(sc)
    if sc.find("star_explore") is None:
        kit.goto_home(sc)
    if sc.find("star_explore") is None:
        log("仍不在首页(找不到星际探索入口)")
        sc.shot("explore_fail_home")
        return False
    if sc.dry:
        log(f"[dry] 计划: 星际探索 → 快速探索 → 免费/看广告领取 → 恭喜领取 × {rounds}")
        return True

    if sc.find("exp_close") is None:
        entry = sc.find("star_explore")
        sc.click(entry, "星际探索")
        if not sc.wait("exp_close", 12):
            log("星际探索面板未打开")
            sc.shot("explore_fail_panel")
            return False

    st, _ = wait_buttons(sc)        # 面板上滑淡入: X 比内容早 ~1.4s 命中, 必须等内容
    done = 0
    exhausted = False
    ready = claim_hit(st)           # 已探索满 → 先领掉一桶收益
    if ready is not None:
        log("已探索满，先领取收益")
        sc.click(ready, "领取(已探索收益)")
        c = sc.wait("claim_btn", 12)
        if c is not None:
            sc.click(c, "恭喜弹窗-领取")
            kit.nap(1.4)
        st = None                   # 画面已变 → 第 1 轮重新探测

    for i in range(1, rounds + 1):
        r = one_round(sc, i, st if i == 1 else None)
        if r == "done":
            done += 1
            log(f"第{i}轮 完成 ({done}/{rounds})")
            kit.nap(0.8)
        elif r == "exhausted":
            exhausted = True
            log(f"停止: 今日快速探索次数已耗尽(共完成 {done} 轮)")
            break
        else:
            log(f"第{i}轮 失败 → 停止")
            break

    back = close_panels(sc)
    log(f"共完成 {done}/{rounds} 轮, {'已回首页' if back else '需人工确认页面'}")
    # ⭐ 2026-12-11: 「次数已耗尽」不是失败（与免费体力/扫荡卡同一口径）——
    #   旧版 done=0 直接返回 False，于是每天 00:26 批量跑时（此时还没到游戏刷新点）
    #   本用例天天报失败，用户看到的就是「星际探索这个案例也失败了」。
    # ⚠ 2026-12-15: 这条口径的前提是「耗尽」判得准 —— wait_buttons 多拍确认后，
    #   剩下的 done=0 才是真耗尽；此前的假成功都是面板还在淡入就被判了耗尽。
    if done == 0 and exhausted:
        log("本次一轮都没领到（今日次数已耗尽，留证见 explore_exhausted*）")
    return done > 0 or exhausted


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "free_explore", "星际探索（快速探索，循环到次数耗尽）", run,
        # 上限 6 只是防呆: 「次数耗尽」检测(弹窗无领取键/入口键全无)会提前停 ——
    # 2026-10-10 用户抓到: 默认 3 轮打满就收工, 其实还剩 1 次没领
    plan=PLAN, prefix="explore_", lock_ttl=600, th=TH, default_max=6,
    ))
