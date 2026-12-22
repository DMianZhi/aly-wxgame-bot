#!/usr/bin/env python
"""用例: 寻宝 → 转盘 → 每日首次免费抽奖。

链路:
    首页 --(nav_treasure)--> 寻宝页 --(turn_tab 底部页签)--> 转盘页
    → 中心键「每日首次免费」→ 轮盘转 ~5s → 「恭喜获得」+ 领取 → 回转盘页
    → 中心键变为「购买 💎30」+ 右下倒计时（冷却开始，实测约 5h 一轮）
      读到这个形态 = 今天的免费次数已经用掉了 → 记「今日已完成」(code=0)，绝不点(红线)

⚠ 安全红线: 中心键有两种形态且**背景金菱形完全相同**，只靠文字区分 ——
    「每日首次免费」= 可白嫖;  「购买 💎30」= 冷却中，点了白花 30 钻石。
    实测区分度: 免费态 turn_daily 0.978 / turn_paid 0.466；冷却态 0.450 / 0.991。
    所以只在 turn_daily 命中且**明显高于** turn_paid 时才点，否则一律只记录不乱动。

用法:
    uv run python tools/cases/free_turn.py                 # 抽每日首次免费
    uv run python tools/cases/free_turn.py --max=2         # 最多试 2 轮（第 2 轮会被冷却态挡住）
    uv run python tools/cases/free_turn.py --dry           # 只出计划、零点击
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402

# ⚠ 2026-11-20 用户反馈: 批量任务一天跑多轮，本用例每轮都"完成 1 次"，白扣钻石
#   (免费只有每日 1 次，之后每次点击都按 30💎 扣)。模板护栏挡不住游戏回弹免费态 →
#   加「当日一次」落盘护栏: 成功转过 1 次后记日期，当日后续运行一律跳过；--force 可覆盖。
DONE_FILE = kit.APP_DIR / "shots" / ".free_turn.done"


def _today() -> str:
    return kit.time.strftime("%Y-%m-%d")


def _done_today() -> bool:
    try:
        return DONE_FILE.read_text(encoding="utf-8").strip() == _today()
    except OSError:
        return False


def _mark_done() -> None:
    try:
        DONE_FILE.parent.mkdir(parents=True, exist_ok=True)
        DONE_FILE.write_text(_today(), encoding="utf-8")
    except OSError as e:
        log(f"⚠ 写当日完成标记失败: {e}")

FLOW_TIMEOUT = 90          # 单次抽奖（点击 → 动画 → 领取）总超时
CENTER_PROBE = 3.0         # 中心键多帧轮询上限（脉动动画会踩低谷，见 probe_center）
CENTER_OK = 0.93           # 「已稳定命中」的判定线（实测峰值 0.963~0.966）
NAV_WAIT = 3.5             # 点完等页面出现（转场/丢点击都靠它兜住）

PLAN = """[dry] 计划:
  首页 --(nav_treasure 寻宝)--> 寻宝页 --(turn_tab 底部页签)--> 转盘页
  --> 中心键「每日首次免费」(turn_daily) --> 轮盘转运 ~5s --> 「恭喜获得」--> 领取
  --> 回转盘页(中心键变 turn_paid 付费态 = 免费次数 -1，冷却开始)
  ⚠ 中心键两形态美术相同: turn_daily=免费可嫖 / turn_paid=购买💎30(冷却期，绝不点)
  ⚠ 付费态更高分或两形态同时命中 → 保守放弃，一次都不点"""


def goto_turn_page(sc: kit.Screen) -> bool:
    """首页 → 寻宝 → 底部「转盘」页签；已在转盘页则直接返回。"""
    if sc.find("turn_refresh") is not None:
        log("已在转盘页")
        return True

    if sc.find("treasure_help") is None:            # 不在寻宝系页面 → 先点首页「寻宝」
        nav = sc.find("nav_treasure")
        if nav is None:
            log("既不在转盘页，也找不到首页「寻宝」入口")
            return False
        if sc.dry:
            log("[dry] 计划: 点首页「寻宝」→ 点底部「转盘」页签")
            return True
        sc.click(nav, "首页·寻宝")
        if sc.wait("treasure_help", NAV_WAIT) is None:
            # ⭐ 2026-11-05 (logs/turn_20261105-101525.log): 连跑时上一条(寻宝)刚点完返回，
            #   游戏还在入场动画里，第一下「寻宝」被**吞掉** —— 留证帧 _turn_turn_fail_nav.png
            #   里游戏明明停在首页（stage_btn 0.999 / nav_treasure 0.947），旧代码 nap(1.1)
            #   后单帧找不到 turn_tab 就判死。与 free_star 2026-10-22 同一个病根 → 重点一次。
            again = sc.find("nav_treasure")
            if again is None:
                log("点「寻宝」后没进寻宝页，且首页入口也不在了")
                return False
            log(f"点「寻宝」后 {NAV_WAIT:.1f}s 没进寻宝页 → 疑似丢点击，重点一次")
            sc.click(again, "首页·寻宝(重试)")
            if sc.wait("treasure_help", NAV_WAIT) is None:
                log("点「寻宝」后没进寻宝页（重试后仍失败）")
                return False

    tab = sc.find("turn_tab")
    if tab is None:
        log("寻宝页上找不到「转盘」页签")
        return False
    if sc.dry:
        log("[dry] 计划: 点底部「转盘」页签 → 进转盘页")
        return True
    sc.click(tab, "底部·转盘页签")
    ok = sc.wait("turn_refresh", NAV_WAIT) is not None
    if not ok:
        tab2 = sc.find("turn_tab")
        if tab2 is not None:                        # 还在寻宝页 = 页签点击被吞
            log("点「转盘」页签没进转盘页 → 疑似丢点击，重点一次")
            sc.click(tab2, "底部·转盘页签(重试)")
            ok = sc.wait("turn_refresh", NAV_WAIT) is not None
    log("已进入转盘页" if ok else "未进入转盘页")
    return ok


def claim_if_any(sc: kit.Screen, timeout: float = FLOW_TIMEOUT) -> str:
    """等「恭喜获得」→ 点领取（顺带兜住跳过卡弹窗/看广告形态）。

    返回 'ok' | 'bag_full'(背包满拦截) | 'fail'。
    """
    # 2026-12-02: blind=False —— 免费抽奖没有广告层，轮盘结果弹层若 claim 模板失配，
    #   固定位盲点 (w-60,131) 正好落在弹层右上 X 上，会把没领的奖励弹层直接关掉
    #   (logs/turn_20261202-100633.log: 盲点后果然回到免费态、剩余次数仍是 10)。
    #   宁可等 timeout 把弹层留在原地（留证帧能拍到它，便于补裁 claim 模板）。
    r = kit.ad_flow(sc, page="turn_refresh", timeout=timeout, blind=False)
    if r == "timeout":
        # 2026-10-11 实测: 背包满时转盘奖励发不出 → 弹「背包已满」拦截层,
        # 「恭喜获得」永不来(免费次数已耗)。
        # ⚠ 2026-12-16: 旧版只清包**不重试**, 当天直接 code=1
        #   (logs/turn_20261216-092832.log 留证帧 504/500)。现交回上层清包后重试一轮 ——
        #   免费次数若真已耗掉, probe_center 会读到付费态并保守放弃, 不会白扣钻石。
        if sc.find("bag_full") is not None:
            log("⚠ 「背包已满」拦截了转盘奖励(恭喜弹窗不会来) → 交回上层清背包后重试")
            return "bag_full"
        log("未等到「恭喜获得」/未点到领取")
        return "fail"
    return "ok"


def probe_center(sc: kit.Screen):
    """多帧轮询中心键，返回 (turn_daily, turn_paid) 各自的最高分命中。

    ⚠ 2026-11-09 (logs/turn_20261109-083254.log): 连跑时单帧 look 两形态**全 None**
      → 误报「页面未就绪，不点」→ 白丢当天免费次数 (code=1)。
      现场复测同一页: turn_daily 在 0.864~0.966 之间摆动 (中心菱形呼吸光),
      单帧一旦踩到低谷就漏检。与 free_star 2026-10-22「单帧判已领」同一个病根
      → 改多帧取最高分; 命中稳定线就提前收手, 冷却态最多多等 CENTER_PROBE 秒。
    """
    best: dict = {"turn_daily": None, "turn_paid": None}
    t0 = kit.time.time()
    while True:
        st = sc.look("turn_daily", "turn_paid", fresh=True)
        for name, hit in st.items():
            if hit is not None and (best[name] is None or hit[2] > best[name][2]):
                best[name] = hit
        if best["turn_daily"] is not None and best["turn_daily"][2] >= CENTER_OK:
            break
        if kit.time.time() - t0 >= CENTER_PROBE:
            break
        kit.nap(0.3)
    return best["turn_daily"], best["turn_paid"]

def one_turn(sc: kit.Screen, *, bag_retried: bool = False) -> str:
    """一轮抽奖。返回 'ok'(真用掉免费次数) / 'cooldown'(今日免费已用过) / 'fail'。

    被「背包已满」拦住时清背包 → 重进转盘页重试一轮(bag_retried 防死循环)。
    """
    daily, paid = probe_center(sc)
    log(f"中心键: turn_daily={'%.3f' % daily[2] if daily else None}  "
        f"turn_paid={'%.3f' % paid[2] if paid else None}")

    if daily is None:
        if paid is not None:
            # 2026-12-22 (logs/turn_20261222-134440.log): 首次运行读到 paid=0.996/daily=None,
            #   本用例当天并没有真转成过(.free_turn.done 还是 12-21) → 实为**当天免费早已
            #   被用掉**(游戏按日重置、当日 1 次)，旧逻辑却报 code=1「完成 0 次」。
            #   与 free_star 的「今日已领」同口径 → 交回 run() 记成功，但依然一次都不点。
            log(f"冷却中（中心键=购买💎30 score={paid[2]:.3f}，距下次免费见右下倒计时）→ 不点")
            return "cooldown"
        log("中心键两种形态都没命中 → 页面未就绪，不点")
        return "fail"
    if paid is not None and paid[2] > daily[2]:
        log(f"⚠ 两形态同时命中且付费态更高（daily={daily[2]:.3f} paid={paid[2]:.3f}）→ 保守放弃")
        return "fail"
    if sc.dry:
        log(f"[dry] 计划: 点中心键「每日首次免费」@({daily[0]},{daily[1]}) → 等「恭喜获得」→ 点领取")
        return "ok"

    sc.click(daily, "中心键·每日首次免费")
    res = claim_if_any(sc)
    if res == "bag_full":
        if bag_retried:
            log("清完背包仍被「背包已满」拦住 → 收工(留证)")
            sc.shot("turn_bag_full_still")
            return "fail"
        if not kit.clear_bag_if_full(sc):
            log("背包清理未成功 → 收工(留证)")
            sc.shot("turn_bag_clear_fail")
            return "fail"
        log("背包已清 → 重新进转盘页重试一轮")
        if not goto_turn_page(sc):
            return "fail"
        kit.nap(0.8)
        return one_turn(sc, bag_retried=True)
    if res == "fail":
        sc.shot("turn_fail_noclaim")
        return "fail"

    after = sc.look("turn_daily", "turn_paid", "turn_refresh")
    if after["turn_paid"] is not None and after["turn_daily"] is None:
        log(f"抽奖完成: 中心键已变付费态({after['turn_paid'][2]:.3f})，免费次数 -1，冷却开始 ✓")
        return "ok"
    if after["turn_daily"] is not None:
        log(f"⚠ 领取后中心键仍是免费态({after['turn_daily'][2]:.3f}) → 可能未成功")
        sc.shot("turn_after_claim_still_free")
        return "fail"
    log("领取后中心键判不出形态（动画/弹窗遮罩?），记留证")
    sc.shot("turn_after_claim_unknown")
    return "ok"


def run(sc: kit.Screen, args: kit.Args) -> bool:
    force = bool(args.extra.get("force"))
    if not sc.dry and not force and _done_today():
        log(f"今日已转过免费转盘（{_today()}）→ 跳过，防重复扣钻；确需重跑加 --force")
        return True
    if not goto_turn_page(sc):
        log("未就绪到转盘页")
        sc.shot("turn_fail_nav")
        return False
    done = 0
    cooldown = False
    for _ in range(max(1, args.max or 1)):
        r = one_turn(sc)
        if r == "ok":
            done += 1
        elif r == "cooldown":
            cooldown = True
            break
        else:
            break
        kit.nap(0.8)
    if done > 0 and not sc.dry:
        _mark_done()
    log(f"收尾: 完成 {done} 次; 状态={'转盘页' if sc.find('turn_refresh') else '非转盘页'}")
    if done == 0 and cooldown:
        # 2026-12-22: 冷却态 = 今天的免费次数早就被别人用掉了(人工/更早的运行)。
        #   没得抽不等于失败 —— 按「今日已完成」收工(code=0)，同时留证备查。
        log("今日免费转盘已用过（冷却中）→ 视为今日目标已达成，不算失败")
        sc.shot("turn_already_used")
        return True
    return done > 0


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "free_turn", "寻宝·转盘（每日首次免费）", run,
        plan=PLAN, prefix="turn_", lock_ttl=600, extra=("--force",),
    ))
