#!/usr/bin/env python
"""用例: 活跃度奖励（首页顶栏「活跃度」→ 一键领取）。

链路(2026-10-10 实测定版):
    首页 --(act_entry 顶栏第②个图标「活跃度」)--> 活跃度面板(宽橙条=活跃度进度条)
    --(act_claim 面板「领取」钮 (700,593))--> 恭喜弹窗(claim_btn 领取) → 关面板 → 回首页

    ⚠ 顶栏四图标实测定版(2026-10-10): ①每日任务 ②活跃度 ③每日奖励 ④贵族 ——
      之前把①当活跃度是**错的**(①的面板标题 4-5 字, 且用户确认②才是; 面板帧比对
      ②面板 vs 用户手开面板差异仅 0.9 实锤)
    ⚠ 活跃度面板顶部那条 570px 宽橙条是**进度条**(等距斜刻度纹理), 不是按钮!
    ⚠ 无可领时「领取」钮变灰 → act_claim 不命中 → 留证收工(**不算失败**)
    ⚠ 恭喜弹窗可能连续多个 → 逐个领取, 最多 4 个
    ⚠ 面板**没有右上 X**: 只有右下「返回」(ral_back 实测 0.96, sweep_close 完全不命中)。
      旧版收尾只试 sweep_close → 关不掉 → 面板被留给下一个用例
      (2026-10-27 10:21 实跑: act 说「无可领」收工后, 下一条 rw 先点了一次「返回」
       才回首页, 白耗一拍)。
    ⚠ 「act_claim 不命中」**不能**单独当「无可领」的证据 —— 面板压根没打开时也一样不命中。
      2026-10-27 10:21 就是这样: 留证截图拍到的是首页(点击后 1.4s 还是旧帧/转场),
      日志却写「无可领」; 同一时刻游戏实际已在面板上。现在改成
      **先正向确认面板**(有「返回」且首页标志 stage_btn 不见了) → 再判按钮, 并
      点完图标后按新帧轮询最多 3s、最多重试 3 次, 留证一律用 fresh 帧。

    模板标定(2026-10-10, 812x1518 实帧):
      act_entry  自匹配 1.000 / 次高 0.573
      act_claim  自匹配 1.000 / 次高 0.585

用法:
    uv run python tools/cases/claim_activity.py [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402

TH = 0.86
ENTRY_TPL = "act_entry"     # 顶栏「活跃度」图标(第②个: 首页/消息/活跃度/奖励)
CLAIM_TPL = "act_claim"     # 面板「一键领取」大橙钮
PANEL_BACK_TPL = "ral_back"  # 面板右下「返回」(面板没有 X)
PANEL_TH = 0.90             # 面板判据阈值(ral_back 实测 0.96~0.97)
PLAN = """[dry] 计划:
  首页 --(act_entry 顶栏「活跃度」第②个图标)--> 活跃度面板
  (确认面板: 有「返回」且首页标志 stage_btn 不见；没出现就按新帧重试点图标)
  --(act_claim 「领取」钮)--> 恭喜弹窗(claim_btn 领取) → 关面板 → 回首页
  无可领: 领取钮变灰(act_claim 不命中) → 留证收工(不算失败)"""


def panel_open(sc: kit.Screen, *, fresh: bool = True) -> bool:
    """活跃度面板是否**真的**打开了（正向判据，别用「找不到按钮」反推）。

    判据: 右下「返回」命中 且 首页标志 stage_btn 不见（面板把首页整个盖住）。
    ⚠ 面板没有 X，sweep_close / 通用 X 在这一页都不命中 —— 只能靠「返回」认门。
    """
    st = sc.look(PANEL_BACK_TPL, kit.HOME_MARK, fresh=fresh, th=PANEL_TH)
    return st[PANEL_BACK_TPL] is not None and st[kit.HOME_MARK] is None


def open_panel(sc: kit.Screen, *, tries: int = 3, wait: float = 3.0) -> bool:
    """点顶栏「活跃度」并**确认面板真的出现**；没出现就按新帧重试。

    为什么要重试(2026-10-27 实跑): 点完图标 1.4s 后抓到/匹配到的还是首页帧，
    日志因此误判成「无可领」，而游戏其实已经进了面板(下一条用例被留在面板上)。
    转场吞点击、PrintWindow 拿到未刷新的旧帧都会长成这样 —— 单次判定不够，轮询才靠得住。
    """
    for i in range(tries):
        e = sc.find(ENTRY_TPL)
        if e is None:
            log("首页找不到「活跃度」图标(act_entry)")
            return False
        sc.click(e, "顶栏「活跃度」图标" + (f"(第{i + 1}次)" if i else ""))
        if sc.dry:
            return False
        end = kit.now() + wait
        while kit.now() < end:
            kit.nap(0.6)
            if panel_open(sc):
                return True
        log(f"[warn] 点完「活跃度」{wait:.0f}s 内面板没出现(第{i + 1}/{tries}次)")
    return False


def close_panel(sc: kit.Screen) -> bool:
    """关活跃度面板：点右下「返回」（面板没有 X），不行再走 goto_home 兜底。"""
    if kit.is_home(sc):
        return True
    b = sc.find(PANEL_BACK_TPL, PANEL_TH)
    if b is not None:
        sc.click(b, "关活跃度面板(右下返回)")
        kit.nap(1.2)
    if kit.is_home(sc):
        return True
    return kit.goto_home(sc)


def claim_once(sc: kit.Screen) -> bool:
    """打开活跃度面板并一键领取; 返回是否领到了。"""
    if not open_panel(sc):
        log("[warn] 活跃度面板没打开(点击被吞/画面未刷新) → 留证收工")
        sc.shot("act_no_panel", fresh=True)
        close_panel(sc)
        return False
    btn = sc.find(CLAIM_TPL)
    if btn is None:
        log("面板已确认，「一键领取」灰着(无可领/已领完) → 留证收工")
        sc.shot("act_nothing", fresh=True)   # 证据帧必须是当前面板，不能吃旧帧
        close_panel(sc)
        return False
    sc.click(btn, "一键领取")
    kit.nap(1.7)
    claimed = 0
    for _ in range(4):
        c = sc.find("claim_btn")
        if c is None:
            break
        sc.click(c, "恭喜获得-领取")
        claimed += 1
        kit.nap(1.1)
    close_panel(sc)
    log(f"一键领取完成 (恭喜弹窗领取 {claimed} 次)")
    return True


def run(sc: kit.Screen, args: kit.Args) -> bool:
    if sc.dry:
        e = sc.find(ENTRY_TPL)
        log(f"[dry] 计划: 首页顶栏「活跃度」({'已找到' if e else '当前页未找到'}) "
            f"→ 面板「一键领取」→ 恭喜领取 → 关面板")
        return True
    if not kit.is_home(sc):
        kit.goto_home(sc)
    ok = claim_once(sc)
    if not kit.is_home(sc):
        kit.goto_home(sc)
    return ok


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "claim_activity", "活跃度奖励（顶栏「活跃度」→ 一键领取）", run,
        plan=PLAN, prefix="act_", lock_ttl=300, th=TH,
    ))
