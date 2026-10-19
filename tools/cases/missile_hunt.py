#!/usr/bin/env python
"""用例: 导弹猎场「闪击」（活动关卡页，每日免费次数，消耗体力）。

链路:
    首页 --(stage_btn 闯关模式)--> 关卡页 --(stage_event_lv 活动关卡)--> 活动关卡页
    --(选中该卡「极难」页签 lm_hard，取离本卡标题最近的那个)-->
    --(导弹猎场卡片右下「闪击」mh_flash)--> 闪击对话框(mh_dlg_title)
    --(mh_dlg_go「闪击」)--> 局内 --(每 5.2s 点技能 → 阵亡复活 → 装备UP → 结算继续)-->
    回到活动关卡页

    ⚠ 「当前关卡今日可攻打次数已耗尽 明日再来吧」弹窗会叠在活动关卡页上 → 判层 prompt 最优先
    ⚠ 活动关卡页有**三张卡**(陨石陷阱/激光迷宫/导弹猎场)，「闪击」键**同款** →
      用导弹猎场卡标题 mh_title 做锚点 + 偏移(在 601x1143 实帧上量得 301,176)，取最近的那个
    ⚠ 「极难」页签三张卡也同款(lm_hard 模板) → 同样取「离 mh_title 最近」的那个命中；
      页签点击**无消耗且幂等**(已选中再点=无操作)
    ⚠ 对话框打开时背后那张卡的 mh_flash 仍能命中(0.997) → 判层必须 dialog 先于 actpage
    ⚠ 对话框里「闪击 N 次」的次数**不动**(游戏默认 2 次/⚡80)：改次数=改消耗，交给玩家决定
    ⚠ 0 次降级: 点闪击 → 弹「次数已耗尽」→ 关掉即算跳过，**不算失败**
      关弹窗只在「看到次数已耗尽文案」时才点绿确认，避免把付费确认当成它点掉
    ⚠ 局内结束判据: 回到活动关卡页(mh_title) 连续 3 次 —— 战斗间隙会短暂闪过
    ⚠ 对话框标题闸门(dlg_tpl)只认**卡名**(模板里没有难度字)，认不出「简单/普通」——
      难度靠上面那次「极难」页签点击兜底，别把闸门当难度校验

用法:
    uv run python tools/cases/missile_hunt.py [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import actcard, kit  # noqa: E402
from wb.kit import log  # noqa: E402

TH = 0.85
FIGHT_TIMEOUT = 480         # 单轮(对话框里默认 2 次闪击)最长等待(自检会改小)
NAV_WAIT = 3.0              # 导航点击后等画面稳定
MH_TITLE = "mh_title"        # 卡标题(定位本卡的闪击)
MH_DLG_TPL = "mh_dlg_title"  # 对话框标题(「闪击-导弹猎场」)
HARD_TPL = "lm_hard"         # 「极难」页签(选中态；三张卡同款)
UNKNOWN_TOLERATE = 3        # 连续几次 unknown 才认输(关卡页空载帧可达数秒)
NAV_WAIT = 2.5              # 点完导航键等页面切换
FLASH_OFF = (301, 176)      # 导弹猎场卡标题 → 该卡「闪击」键的偏移(量自 601x1143 实帧)
FLASH_CALIB = (601, 1143)   # 上面那个偏移的标定帧尺寸
FLASH_TOL = 60              # 模板命中与锚点预测的最大距离(超过就认为命中的是另一张卡)
# 卡标题 → 本卡「极难」页签的偏移: 量自 758x1397 实帧(_mtrap_hard_tab_unverified.png，
# 该帧三张卡的极难都已选中)。与 FLASH_OFF 各用各的标定帧 —— 两个常量都是实测值，
# 本来就不在同一张帧上量(闪击那个是 601 老帧)，换算到同一帧后互相吻合(差 0.3px)。
HARD_OFF = (532, -39)
HARD_CALIB = (758, 1397)    # 上面那个偏移的标定帧尺寸

PLAN = """[dry] 计划:
  首页 --(stage_btn 闯关模式)--> 关卡页 --(stage_event_lv 活动关卡)--> 活动关卡页
  --> 导弹猎场卡: 先点「极难」页签(lm_hard，取离 mh_title 最近的命中)
  --> 该卡「闪击」(mh_title 锚定 + 偏移 301,176，mh_flash)
  --> 闪击对话框(mh_dlg_title): 次数=游戏默认(2 次/⚡80，**不擅改**)
  --> 点「闪击」(mh_dlg_go) → 局内: 每 5.2s 点一次技能(battle_skill / 坐标兜底)
      → 阵亡复活 → 装备UP选择 → 结算页继续，直到回到活动关卡页(连续 3 次)
  次数已耗尽: 弹「当前关卡今日可攻打次数已耗尽」(叠在活动关卡页) → 确认关闭 → 跳过(不算失败)
  收尾: 回首页"""


def _find(sc: kit.Screen, name: str, th: float = TH):
    """模板缺失时返回 None(不炸)，便于逐步补模板。"""
    try:
        return sc.find(name, th)
    except FileNotFoundError:
        return None


def on_actpage(sc: kit.Screen) -> bool:
    """活动关卡页: 导弹猎场卡标题在(闪击键/对话框都不足以单独判层)。"""
    return actcard.on_card(sc, MH_TITLE)


def page(sc: kit.Screen) -> str:
    """当前页面: prompt / dialog / actpage / stage / home / unknown(顺序即优先级)。"""
    return actcard.page(sc, MH_TITLE, MH_DLG_TPL)


def close_prompt(sc: kit.Screen) -> bool:
    """关掉「次数已耗尽」提示(只在确认看到该文案后才调用)。"""
    return actcard.close_prompt(sc)


def pick_flash(sc: kit.Screen):
    """导弹猎场那张卡的「闪击」键: 卡标题锚定 + 缩放偏移 → 最近命中。"""
    return actcard.pick_flash(sc, MH_TITLE, FLASH_OFF, FLASH_CALIB)


def pick_hard(sc: kit.Screen):
    """导弹猎场那张卡的「极难」页签: 同款页签取离本卡标题最近的那个。"""
    t = actcard.find(sc, MH_TITLE)
    if t is None:
        return None
    pred = actcard.predict(sc, t, HARD_OFF, HARD_CALIB)
    return actcard.pick_near(sc, HARD_TPL, pred, "极难页签")


def click_hard(sc: kit.Screen) -> bool:
    """点「极难」页签。定位不到就只告警、**不中止**(极难本就是该卡的默认选中态)。

    ⚠ 为什么要这一步: 对话框标题闸门(dlg_tpl)只认卡名、认不出难度 —— 上次留在
      「简单/普通」的话会默默按低难度闪击(照样扣次数与体力)。点页签无消耗且幂等。
    """
    h = pick_hard(sc)
    if h is None:
        log("[warn] 定位不到「极难」页签 → 沿用当前难度(留证截图，事后可核对)")
        sc.shot("hard_tab_missing")
        return True
    # pick_near 只返回真命中(或 None) —— 不像 pick_flash 会退预测点，所以这里没有「预测点」分支
    sc.click(h, "导弹猎场·极难页签")
    if not sc.dry:
        kit.nap(1.1)          # 等页签选中生效再去找闪击键
    return True


def goto_actpage(sc: kit.Screen) -> bool:
    """从首页/关卡页/已在活动关卡页都能到活动关卡页。"""
    return actcard.goto_card(sc, MH_TITLE, MH_DLG_TPL)


def fight(sc: kit.Screen):
    """局内(循环见 wb.battle.fight): 点技能 → 复活 → 装备UP → 结算继续。

    退出条件 = 回到活动关卡页，连续 3 次(~6s)仍停留才算真打完。
    """
    return actcard.fight(sc, MH_TITLE, FIGHT_TIMEOUT, label="本轮闪击")


def one_round(sc: kit.Screen) -> bool:
    """一轮闪击: 到活动关卡页 → 点极难 → 点闪击 → 对话框 → 局内。"""
    return actcard.one_round(sc, title_tpl=MH_TITLE, dlg_tpl=MH_DLG_TPL,
                             flash_off=FLASH_OFF, flash_calib=FLASH_CALIB,
                             timeout=FIGHT_TIMEOUT, before_flash=click_hard)


def run(sc: kit.Screen, args: kit.Args) -> bool:
    if sc.dry:
        p = page(sc)
        log(f"当前页面 {p}")
        if p in ("actpage", "dialog"):
            h = pick_hard(sc)
            fl = pick_flash(sc)
            log("[dry] 极难页签: " + (f"会点 {h[:2]} (score={h[2]:.3f})" if h
                                    else "未命中(沿用当前难度)"))
            log("[dry] 导弹猎场闪击键: "
                + (f"会点 {fl[:2]} (score={fl[2]:.3f})" if fl else "需先导航到活动关卡页"))
        else:
            log("[dry] 需先导航到活动关卡页(首页→闯关模式→活动关卡)")
        log("[dry] 计划输出完毕(未点击)")
        return True
    return one_round(sc)


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "missile_hunt", "导弹猎场闪击（活动关卡页，每日免费次数）", run,
        plan=PLAN, prefix="missile_", lock_ttl=3600, th=TH,
    ))
