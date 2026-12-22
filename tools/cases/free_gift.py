#!/usr/bin/env python
"""用例: 商城免费礼包（首页 → 商城 → 礼包页 → 免费 → 领取）。

实测两种形态都要兼容:
    A. 免广告直发: 点免费 → 立即弹「恭喜获得」→ 点领取 → 到账
    B. 看广告形态: 点免费 → [跳过卡弹窗→不使用] → 广告页(ad_close/ad_rewarded) → 关闭
       → 恭喜弹窗 → 领取

成功判据: 领取后回到礼包页且 gift_free 消失(→ 0/1)。
每日限购 1/1，当天再跑会走「已领完」分支（不点任何东西）。

用法:
    uv run python tools/cases/free_gift.py [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402

FLOW_TIMEOUT = 60       # 点免费后的总超时（2026-12-10: 120→60，广告最长 30s）
SETTLE_MAX = 2.0        # 点前等「免费」按钮位置稳定的最长等待
SETTLE_TOL = 6          # 相邻两帧位置差 ≤ 该值视为已稳定(px)
REACT_WAIT = 3.5        # 点完「免费」后等反应(广告层/弹窗/离开礼包页)的窗口
FREE_GONE = 0.75        # gift_free 最高分低于此值 → 认「今日已领完」(在场时实测 ≥0.93)

PLAN = """[dry] 计划:
  首页 --(shop 商城)--> 商城页 --(gift_tab 礼包页签)--> 礼包页(gift_page)
  --> 免费按钮(gift_free) --> 形态A: 立即「恭喜获得」 / 形态B: 广告(ad_rewarded+ad_close)
  --> 点领取(claim_btn) --> 校验 gift_free 消失(→0/1)
  ⚠ 领取后免费按钮消失 = 成功；按钮还在 = 未成功
  ⚠ 每日限购 1/1，已领完则不走流程"""


def goto_gift_page(sc: kit.Screen) -> bool:
    """从任意状态导航到礼包页；已在礼包页直接返回 True。"""
    if sc.find("gift_page") is not None:
        log("已在礼包页")
        return True
    kit.close_stamina_popup(sc)      # 遗留体力弹窗会盖住商城入口(2026-12-06 连带失败)

    if sc.find("gift_tab") is None:                 # 不在商城页 → 从首页进商城
        shop = sc.wait("shop", 10)
        if shop is None:
            # 2026-11-26 实踩(gift_20261126-090459.log): 上一个用例把游戏留在广告页，
            # 首页标志全灭 → 直接判失败。先尽力回首页（goto_home 会顺手关广告页/
            # 活动弹窗）再重试一次，救不回来才认输。
            log("找不到商城入口 → 先试回首页再重试（可能被广告页/弹窗挡住）")
            kit.goto_home(sc)
            shop = sc.wait("shop", 10)
        if shop is None:
            log("找不到商城入口，可能不在首页")
            return False
        sc.click(shop, "商城入口(shop)")
        if not sc.wait("gift_tab", 15):
            log("未进入商城/找不到礼包页签")
            return False

    tab = sc.find("gift_tab")
    if tab is None:
        log("找不到礼包页签(gift_tab)")
        return False
    sc.click(tab, "礼包页签")
    if not sc.wait("gift_page", 15):
        log("未进入礼包页")
        return False
    log("礼包页就绪")
    return True


def free_stable(sc: kit.Screen, *, timeout: float = SETTLE_MAX) -> tuple | None:
    """等「免费」按钮位置稳下来再返回命中点(超时则返回最后一帧的命中)。

    2026-12-22 (logs/gift_20261222-131412.log): 点完「礼包页签」**立刻**定位就点 —— 那一刻
      卡片还在上滑入场动画里，模板在动画中途命中 (176,1148) score=0.968；41s 后的留证帧上
      同一个按钮实际在 (176,1095) 0.994 → 点在了按钮下方约 53px 的空处，页面毫无反应，
      只能等超时收工(code=1)。2026-12-18 点 (176,1172) 也 code=1；成功那几天都是 1085~1135。
      → 点前先等「相邻两帧位置差 ≤ SETTLE_TOL」再重新取一次坐标。
    """
    prev = None
    best = None
    end = kit.time.time() + timeout
    while True:
        hit = sc.look("gift_free", fresh=True)["gift_free"]
        if hit is not None:
            best = hit
            if prev is not None and abs(hit[0] - prev[0]) <= SETTLE_TOL and abs(hit[1] - prev[1]) <= SETTLE_TOL:
                return hit
            prev = hit
        if sc.dry or kit.time.time() >= end:
            return best
        kit.nap(0.35)


def took_effect(sc: kit.Screen, *, timeout: float = REACT_WAIT) -> bool:
    """点完「免费」后 timeout 内有没有反应：广告层/跳过卡/领取/放弃 出现，或礼包页让位。"""
    end = kit.time.time() + timeout
    while True:
        st = sc.look("ad_close", "ad_rewarded", "jump_no", "claim_btn", "ad_giveup", "gift_page")
        if any(st[n] is not None for n in ("ad_close", "ad_rewarded", "jump_no", "claim_btn", "ad_giveup")):
            return True
        if st["gift_page"] is None:
            return True
        if sc.dry or kit.time.time() >= end:
            return False
        kit.nap(0.4)


def one_round(sc: kit.Screen) -> bool:
    if not goto_gift_page(sc):
        log("未能就绪到礼包页")
        sc.shot("gift_fail_nav")
        return False

    free = free_stable(sc)
    if free is None:
        # 2026-12-22: 「已领完」不再当失败 —— 与 free_star 的「今日已领」同口径。
        #   但为了不掩盖模板失效(按钮其实还在、只是 match 不到)，要求最高分明显低于
        #   在场时的 0.93+ 才算已领完；分数尴尬就照旧报未完成并留证。
        top = sc.look("gift_free", th=0.0)["gift_free"]
        best = top[2] if top else 0.0
        if sc.find("gift_page") is not None and best < FREE_GONE:
            log(f"已在礼包页、免费按钮不存在(最高分 {best:.3f}) → 今日免费礼包已领完(0/1)，不算失败")
            sc.shot("gift_already")
            return True
        if sc.find("gift_page") is not None:
            log(f"已在礼包页，但 gift_free 分数尴尬({best:.3f}) → 疑似模板失效，不敢报已领完")
            sc.shot("gift_free_weak")
            return False
        log("未找到免费按钮")
        return False

    if sc.dry:
        log(f"[dry] 计划: 点免费礼包 {free} → 等广告/恭喜弹窗 → 领取 → 校验 gift_free 消失")
        return True

    sc.click(free, "免费")
    if not took_effect(sc):
        # 点击被吞/点空(见 free_stable 的 2026-12-22 复盘) → 按新坐标补点一次，
        # 省下旧版「白等 40s 才判超时」。
        again = free_stable(sc, timeout=1.2)
        if again is not None:
            log(f"点「免费」后 {REACT_WAIT:.1f}s 无任何反应(仍在礼包页) → 重新定位补点 @({again[0]},{again[1]})")
            sc.click(again, "免费(补点)")
    res = kit.ad_flow(sc, page="gift_page", timeout=FLOW_TIMEOUT)
    if res == "timeout":
        log("流程超时")
        sc.shot("gift_fail_timeout")
        return False

    sc.wait_gone("claim_btn", 6)
    if sc.find("gift_free") is None and sc.find("ad_close") is None:
        log("领取完成，免费按钮消失(→0/1) ✓")
        return True
    log("⚠ 已点领取，但免费按钮仍在 → 可能未成功")
    sc.shot("gift_afterclaim")
    return False


def run(sc: kit.Screen, args: kit.Args) -> bool:
    ok = one_round(sc)
    log(("成功" if ok else "未完成") + " / 免费礼包每日限购 1/1")
    return ok


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "free_gift", "商城免费礼包（每日 1/1）", run,
        plan=PLAN, prefix="gift_", lock_ttl=300,
    ))
