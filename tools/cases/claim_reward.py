#!/usr/bin/env python
"""用例: 奖励领取（首页顶栏「奖励」→ 一键领取全部可领奖励，是体力的补给渠道之一）。

链路(2026-10-10 实测定版):
    首页 --(rw_entry 顶栏第③个图标)--> 奖励面板(sweep_close X 在 752,235)
    --(rw_claim 面板内任一行「领取」，x=700 列)-->
      游戏**自动领取全部**可领奖励(实测: 6 行全橙, 点第 1 行 → 6 行全部变灰+恭喜弹窗)
    --(claim_btn 恭喜获得-领取)→ 关面板 → 回首页

    ⚠ 前提: 基础任务完成后才有可领项(用户口述)。无可领时 rw_claim 不命中 →
      留证收工(**不算失败**)—— 可能是任务没做完，也可能真领完了
    ⚠ 「点一个=全领」是游戏机制(实测), 所以只点 find_all 的**第一个**
    ⚠ 顶栏三个图标都带红点(①任务②邮件③奖励, 都探过: ①②不是奖励面板),
      入口用图标本体模板 rw_entry(不含红点, 红点有无不影响命中)

    模板标定(2026-10-10, 812x1518 实帧):
      rw_entry  自匹配 1.000 / 次高 0.582
      rw_claim  自匹配 1.000 (6 行按钮全橙时; 领完变灰 0.00~0.18 → 天然不可再命中)

    ⭐ 2026-12-20 修「面板没开就判死」(logs/rw_20261220-200450.log, code=1):
      现象: 两次点入口都报「面板没开(领取键与 X 都不在)」→ 留证放弃; 但**收尾清障**
      却在 (769,235) score=0.990 点掉了奖励面板的 X —— 面板其实开了, 只是晚了 5 秒。
      取证: 留证帧 _rw_rw_no_panel.png(845x1521) 顶栏带(y185-270,x30-520)
      **max=127 = 255x0.5**、>138 像素 **0** 个 → 整屏盖了一层 50% 黑幕(转场遮罩),
      正常首页同带 max=255。TM_CCOEFF_NORMED 对线性亮度缩放不敏感 → rw_entry 在
      压暗帧上仍命中 0.981, **匹配分数看不出问题, 但点击被黑幕吞**。
      根因不是模板退化(历史成功帧坐标/分数与失败帧完全一致), 是「固定 nap(1.4) 判一次」
      遇上转场延迟就判死。
      改法(照 claim_activity 的成熟做法):
        ① `panel_open` 用**正向判据**(面板 X 命中 且 首页 stage_btn 消失) ——
           旧代码拿「rw_claim 不命中」反推「面板没开」, 而面板淡入时它天然不命中;
        ② `open_panel` 点完**轮询**最多 6s(0.6s 一探), 没出现按新帧重试, 最多 3 轮;
        ③ 顶栏带最高亮度 < DIM_MAX 判为「转场遮罩」→ **不点击**, 只等待并记账
           (压暗时点击会被吞, 点了反而污染判定);
        ④ 留证一律 fresh 帧, 证据帧 = 判定帧;
        ⑤ 面板**确认已开**且无可领 → 返回 True(做到当前边界), 与 registry note
           「留证收工不算失败」对齐 —— 旧代码返回 False → code=1, 与文档自相矛盾。

用法:
    uv run python tools/cases/claim_reward.py [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import bot as _bot  # noqa: E402
from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402

TH = 0.86
ENTRY_TPL = "rw_entry"      # 顶栏「奖励」图标(第③个)
CLAIM_TPL = "rw_claim"      # 面板内「领取」按钮(行式, 同款)
PANEL_X = "sweep_close"     # 奖励面板右上 X（首页假阳性 ≤0.904, 面板 0.990）
PANEL_X_TH = 0.92           # + 首页标志 stage_btn 必须消失, 双条件才认「面板已开」

# 转场遮罩识别: 整屏被乘 0.5 时顶栏带最高亮度恰好 127(=255x0.5), 正常首页 255。
# 取 150 留余量(实测压暗帧 127/134, 正常帧 253~255)。纯暗色页面(如 66/92)也会被判
# 「暗」—— 但那些页 stage_btn/X 本来就不命中, 「继续等」是安全侧。
DIM_MAX = 150
BAND = (30, 185, 490, 85)   # 顶栏三图标带（基准坐标, 845x1521 标定）

OPEN_WAIT = 6.0             # 点入口后等面板出现的总时长（旧版固定 nap 1.4s → 转场就判死）
OPEN_POLL = 0.6

PLAN = """[dry] 计划:
  首页 --(rw_entry 顶栏「奖励」)--> 奖励面板
  --(rw_claim 找到可领行 → 点第一个)--> 游戏自动领取全部 → 恭喜弹窗(claim_btn 领取)
  → 关面板 → 回首页
  无可领: 面板已开但 rw_claim 不命中 → 留证收工(不算失败; 前提=基础任务已完成)"""


def _band_max(sc: kit.Screen) -> int:
    """顶栏图标带的最高亮度 —— 用于识别「转场遮罩」把整屏压暗。

    判据依据(2026-12-20 实测): 50% 黑幕下该带 max 恰好 127(=255x0.5), 正常首页 255。
    ⚠ 换算一律以**这一帧的实际尺寸**为准(不用 sc.w/h): 真跑时两者相等, 而离线自检
      回放的帧尺寸可能与 Screen.rect 不同 —— 用 rect 口径会把 ROI 取偏、判据失效。
    取不到帧/空 ROI 时返回 255（按「正常」处理，不让判据自身把流程卡住）。
    """
    import cv2

    img = sc.grab()
    if img is None or img.size == 0:
        return 255
    h, w = img.shape[:2]
    x, y, bw, bh = _bot.ref_rect_to_client(*BAND, w, h)
    roi = img[y:y + bh, x:x + bw]
    if roi.size == 0:
        return 255
    g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
    return int(g.max())


def panel_open(sc: kit.Screen, *, fresh: bool = True) -> bool:
    """奖励面板是否**真的**打开了（正向判据，别用「找不到领取键」反推）。

    判据: 面板右上 X(sweep_close) 命中 且 首页标志 stage_btn 不见（面板把首页整个盖住）。
    ⚠ 2026-12-20: 旧代码用「rw_claim 与 sweep_close 都不在」反推面板没开 —— 面板正在
      淡入时两者天然不命中, 于是把「开了但慢了 5 秒」误判成「打不开」。
    """
    st = sc.look(PANEL_X, kit.HOME_MARK, fresh=fresh, th=PANEL_X_TH)
    return st[PANEL_X] is not None and st[kit.HOME_MARK] is None


def open_panel(sc: kit.Screen, *, tries: int = 3, wait: float = OPEN_WAIT) -> bool:
    """点顶栏「奖励」并**确认面板真的出现**；没出现就按新帧重试。

    为什么要轮询(2026-12-20 实跑): 点完 1.4s 后抓到的还是转场中的压暗帧, 面板要 5s
    才渲染出来。转场吞点击、PrintWindow 拿到未刷新的旧帧都会长成这样 —— 单次判定不够。
    压暗期间**不点**（点击会被黑幕吞）, 只等。
    """
    for i in range(tries):
        e = sc.find(ENTRY_TPL)
        if e is None:
            log("首页找不到「奖励」图标(rw_entry)")
            return False
        sc.click(e, "顶栏「奖励」图标" + (f"(第{i + 1}次)" if i else ""))
        if sc.dry:
            return False
        end = kit.now() + wait
        dim_noted = False
        while kit.now() < end:
            kit.nap(OPEN_POLL)
            if panel_open(sc):
                return True
            if not dim_noted:
                mx = _band_max(sc)
                if mx < DIM_MAX:
                    log(f"画面被压暗(顶栏亮度上限 {mx} <{DIM_MAX} → 转场遮罩中) "
                        f"→ 不点击, 继续等面板出现")
                    dim_noted = True
        log(f"[warn] 点完「奖励」{wait:.0f}s 内面板没出现(第{i + 1}/{tries}次)")
    return False


def _claim_in_panel(sc: kit.Screen) -> bool:
    """奖励面板**已开**的前提下领取(离线自检也从这进)。返回本次是否达成。

    达成 = 领到了 **或** 面板确认打开但确实无可领（进度 0% / 已领完 = 做到当前边界）。
    """
    # max_hits=8: 面板实测 6 行可领, find_all 默认上限 4 会少报
    hits = sc.find_all(CLAIM_TPL, max_hits=8)
    if not hits:
        log("奖励面板已开但无「领取」行(进度 0% / 已领完) → 留证收工(做到当前边界, 不算失败)")
        sc.shot("rw_nothing", fresh=True)   # 证据帧必须是当前面板，不能吃旧帧
        x = sc.find(PANEL_X, PANEL_X_TH)
        if x:
            sc.click(x, "关面板")
            kit.nap(1.2)
        return True
    sc.click(hits[0], f"领取(第 1 行, 共 {len(hits)} 行可领)")
    kit.nap(1.7)
    # 恭喜弹窗(可能连续多个) → 逐个领取, 最多 4 个
    claimed = 0
    for _ in range(4):
        c = sc.find("claim_btn")
        if c is None:
            break
        sc.click(c, "恭喜获得-领取")
        claimed += 1
        kit.nap(1.1)
    # 关面板
    x = sc.find(PANEL_X, PANEL_X_TH)
    if x:
        sc.click(x, "关奖励面板")
        kit.nap(1.2)
    log(f"领取完成 (恭喜弹窗领取 {claimed} 次)")
    return True


def claim_once(sc: kit.Screen) -> bool:
    """打开奖励面板并领取; 返回本次是否达成（面板打不开 = 未达成）。"""
    e = sc.find(ENTRY_TPL)
    if e is None:
        log("首页找不到「奖励」图标(rw_entry)")
        sc.shot("rw_no_entry", fresh=True)
        return False
    if not open_panel(sc):
        log("[warn] 奖励面板没打开(点击被吞/画面未刷新) → 留证收工")
        sc.shot("rw_no_panel", fresh=True)
        return False
    return _claim_in_panel(sc)


def run(sc: kit.Screen, args: kit.Args) -> bool:
    if sc.dry:
        e = sc.find(ENTRY_TPL)
        log(f"[dry] 计划: 首页顶栏「奖励」({'已找到' if e else '当前页未找到'}) "
            f"→ 面板内点第一个可领行 → 自动全领 → 恭喜领取 → 关面板")
        return True
    if not kit.is_home(sc):
        kit.goto_home(sc)
    ok = claim_once(sc)
    if not kit.is_home(sc):
        kit.goto_home(sc)
    return ok


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "claim_reward", "奖励领取（顶栏「奖励」→ 一键领取全部可领）", run,
        plan=PLAN, prefix="rw_", lock_ttl=300, th=TH,
    ))
