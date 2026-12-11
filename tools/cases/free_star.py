#!/usr/bin/env python
"""用例: 寻宝 → 兑换 → 每日免费「红点四角金币」= 星辉。

链路(10-08 实测):
    寻宝页底部「兑换」页签 → 兑换页(星辉商店, 标志=「每周一0点重置星辉商店兑换次数」)
    → 左上插画里**带红点的四角金币**(星辉) → 点击 → 「恭喜获得 星辉」+ 领取
    → 回兑换页: 星辉 1089→1090、金币与红点**一起消失**

⚠ 判定用「金币在场」而不是「红点在场」: 实测领取后金币整颗消失(不是只掉红点)，
   所以金币检测做成双模板 —— ex_coin(本体, 无红点也认) + ex_coin_v2(含红点, 红点在时更独特)，
   任一变体命中即算未领。实测区分度: 未领 0.999 / 已领实机 0.443、0.366(阈值 0.85)。
⚠ 底栏「转盘」的红点 = 免费转盘次数可用(领完即消失)，与兑换/星辉无关，别被它带偏 ——
   本用例只看金币模板，不看红点。
⚠ 页面标志只能用 ex_shoptext: treasure_help(「说明」)在寻宝/转盘/兑换三页都有，区分不了。

用法:
    uv run python tools/cases/free_star.py [--max=1] [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402

CLAIM_TIMEOUT = 60      # 2026-12-10: 90→60，广告 ≤30s
NAV_WAIT = 3.5                           # 点完等页面出现(转场/丢点击都靠它兜住)
COIN_WAIT = 3.0                          # 找金币的轮询窗口(页内淡入/金币在动, 单帧会低于阈值)
COIN_WAIT_CLAIMED = 8.0                  # 判「今日已领」前必须再多等的窗口(见 one_claim 2026-12-11)
COIN_POLL = 0.4
COIN_NAMES = ("ex_coin", "ex_coin_v2")   # 本体优先(红点没了也认)
COIN_DEC = "ex_coin_dec"                 # 插画里那颗**不带角标**的金币(装饰用, 只用来判"已领")
COIN_DEC_TH = 0.85

PLAN = """[dry] 计划:
  首页 --(nav_treasure 寻宝)--> 寻宝页 --(ex_tab 底部页签)--> 兑换页(星辉商店)
  --> 插画里带红点的四角金币(ex_coin / ex_coin_v2, 本体优先) --> 「恭喜获得 星辉」--> 领取
  --> 校验: 金币+红点一起消失、仍在兑换页(still ex_shoptext)
  ⚠ 判「金币在场」而不是「红点在场」: 领取后整颗金币消失
  ⚠ 底栏「转盘」的红点与本用例无关"""


def goto_exchange_page(sc: kit.Screen) -> bool:
    """首页 → 寻宝 → 底部「兑换」页签；已在兑换页则直接返回。"""
    if sc.find("ex_shoptext") is not None:
        log("已在兑换页")
        return True

    if sc.find("treasure_help") is None:            # 不在寻宝系页面 → 先点首页「寻宝」
        nav = sc.find("nav_treasure")
        if nav is None:
            log("既不在兑换页，也找不到首页「寻宝」入口")
            return False
        if sc.dry:
            log("[dry] 计划: 点首页「寻宝」→ 等寻宝页 → 点底部「兑换」页签")
            return True
        sc.click(nav, "首页·寻宝")
        hit = sc.wait("treasure_help", NAV_WAIT)
        if hit is None:
            # ⭐ 2026-10-22: 连跑时上一条用例刚点完返回，游戏还在入场动画里，
            #   第一下点击会被**吞掉**（留证截图里游戏停在首页）→ 重点一次。
            again = sc.find("nav_treasure")
            if again is not None:
                log(f"点「寻宝」后 {NAV_WAIT:.0f}s 没进寻宝页 → 疑似丢点击，重点一次")
                sc.click(again, "首页·寻宝(重试)")
                hit = sc.wait("treasure_help", NAV_WAIT)
        if hit is None:
            log("点「寻宝」后没进寻宝页")
            return False

    tab = sc.find("ex_tab")
    if tab is None:
        log("寻宝页上找不到底部「兑换」页签")
        return False
    if sc.dry:
        log("[dry] 计划: 点底部「兑换」页签 → 进兑换页")
        return True
    sc.click(tab, "底部·兑换页签")
    ok = sc.wait("ex_shoptext", NAV_WAIT) is not None
    if not ok:
        tab2 = sc.find("ex_tab")
        if tab2 is not None:
            log("点「兑换」页签没进兑换页 → 疑似丢点击，重点一次")
            sc.click(tab2, "底部·兑换页签(重试)")
            ok = sc.wait("ex_shoptext", NAV_WAIT) is not None
    log("已进入兑换页" if ok else "未进入兑换页")
    return ok


def find_coin(sc: kit.Screen, timeout: float = COIN_WAIT,
              interval: float = COIN_POLL, best0: float = 0.0):
    """在 COIN_WAIT 秒内**多帧**找金币；返回 (hit|None, 模板名|None, 见过的最高分)。

    ⚠ 2026-10-22（批量跑 09:08 这次日志直读）: 判「今日已领」用了**单帧**——
      刚点完「兑换」页签时页面还在淡入，金币只到 **0.43**（阈值 0.86）；
      0.5s 后的同一画面实测 **0.977**。于是金币明明在屏上(带红点 !)却被判「已领」，
      白白丢掉当天唯一一次免费星辉。→ 改成轮询 + 报最高分，日志能一眼看穿是
      「真没有」还是「没认出来」。
    """
    end = kit.now() + timeout
    best = best0
    while True:
        st = sc.look(*COIN_NAMES, th=0.0, fresh=True)     # th=0 拿到真实分数(诊断用)
        for n in COIN_NAMES:                              # 本体优先
            hit = st[n]
            if hit is None:
                continue
            best = max(best, hit[2])
            if hit[2] >= sc.th:
                return hit, n, best
        if sc.dry or kit.now() >= end:
            return None, None, best
        kit.nap(interval)


def one_claim(sc: kit.Screen) -> bool:
    """一次领取。返回 True=领到 / "claimed"=今日已领 / False=没戏。"""
    coin, which, best = find_coin(sc)
    if coin is None:
        # ⭐ 2026-12-11 用户抓到「星辉没领到却报今日已领」: 进兑换页后插画有 ~7s 开场动画,
        #   带红点的金币要动画走完才画出来。旧版只等 COIN_WAIT=3s(进页立刻数 8 拍)，
        #   2026-12-11 01:07 实拍: 那 3s 里 8 拍全 <0.86, 3s 后同一画面 0.95 ——
        #   于是判「今日已领」返回 code=0，当天唯一一次免费星辉白丢。
        #   → 先等画面静下来，再补一轮长等；拿到金币就照常点。
        kit.settle(sc, timeout=1.6, min_wait=0.4)
        coin, which, best = find_coin(sc, timeout=COIN_WAIT_CLAIMED, best0=best)

    if coin is None:
        on_page = sc.find("ex_shoptext") is not None
        # ⚠ 2026-10-22 09:08 实拍: 领取后**整颗带角标的金币消失**, 但插画里那颗
        #   装饰金币还在(星辉 ×1145)。旧版只报"最高分 0.436 → 今日已领/模板失效",
        #   既没留证也把"已领"当成失败(code=1)。
        dec = sc.find(COIN_DEC, th=COIN_DEC_TH)
        if on_page and dec is not None:
            log(f"金币无红点角标(装饰金币在场 score={dec[2]:.3f}, "
                f"金币本轮最高分={best:.3f}) → 今日已领, 不点")
            sc.shot("star_claimed")
            return "claimed"
        log(f"等了 {COIN_WAIT + COIN_WAIT_CLAIMED:.1f}s 仍没找到红点四角金币"
            f"(ex_shoptext={on_page}, 本轮最高分={best:.3f}) → "
            f"{'今日已领/红点已清' if on_page else '不在兑换页?'}, 不点, 收工")
        sc.shot("star_nocoin")
        return False
    if sc.dry:
        log(f"[dry] 计划: 点 {which} @({coin[0]},{coin[1]}) (score={coin[2]:.3f}) "
            f"→ 等「恭喜获得 星辉」→ 点领取 → 校验金币消失")
        return True

    # 刚跳出金币时页面可能还在淡入(0.4~0.5s 内金币从 0.40 爬到 0.99)，这期间点击会被
    # 入场动画吃掉 → 先等画面静一下，再**重新定位**一次（金币是浮动元素，位置会微动）
    kit.settle(sc, timeout=1.2, min_wait=0.3)
    st = sc.look(*COIN_NAMES, fresh=True)
    coin2 = st[which] or st[COIN_NAMES[0]] or st[COIN_NAMES[1]] or coin
    sc.click(coin2, f"红点四角金币({which})")
    if kit.ad_flow(sc, page="ex_shoptext", timeout=CLAIM_TIMEOUT) == "timeout":
        log("未等到「恭喜获得」/未点到领取 → 判定未成功")
        sc.shot("star_fail_noclaim")
        return False

    after = sc.look("ex_coin", "ex_coin_v2", "ex_shoptext", fresh=True)
    gone = after["ex_coin"] is None and after["ex_coin_v2"] is None
    if gone and after["ex_shoptext"] is not None:
        log("领取成功: 金币+红点已消失、仍在兑换页(星辉 +1) ✓")
        return True
    if gone:
        log("金币已消失, 但页面标志也丢了(可能弹出别的界面?) → 留证")
        sc.shot("star_after_unknown")
        return True
    log(f"⚠ 领取后金币仍在(ex_coin={after['ex_coin']}) → 可能未成功")
    sc.shot("star_after_still_there")
    return False


def run(sc: kit.Screen, args: kit.Args) -> bool:
    if not goto_exchange_page(sc):
        log("未就绪到兑换页")
        sc.shot("star_fail_nav")
        return False
    done = 0
    claimed = False
    for _ in range(max(1, args.max or 1)):
        r = one_claim(sc)
        if r == "claimed":
            claimed = True
            break
        if r:
            done += 1
        else:
            break
        kit.nap(0.8)
    log(f"收尾: 完成 {done} 次" + ("; 今日已领" if claimed else "")
        + f"; 状态={'兑换页' if sc.find('ex_shoptext') else '非兑换页'}")
    return done > 0 or claimed        # 已领 = 今日目标本来就达成, 不算失败


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "free_star", "寻宝·兑换星辉（每日免费）", run,
        plan=PLAN, prefix="ex_", lock_ttl=600,
    ))
