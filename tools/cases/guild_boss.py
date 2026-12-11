#!/usr/bin/env python
"""用例: 战队 BOSS 征讨（前提「奖励等级 MAX」，领 50M 档物资，**固定打满 3 次/天**）。

    链路:
    首页 --(gd_entry 战队)--> 战队页 --(gb_entry BOSS征讨)--> 征讨页
    -->【弹窗】每期征讨开启时(如新的一周)会弹「本期战术武装」推荐 → 点「知道了」关掉
        ⚠ 它遮住 gb_max(奖励等级 MAX)那行、但底部「出击」露在外 → 不识别就会误判非 MAX 停手
    -->【公示期】每期结束后有一段「公示期」: 出击键变灰不可点、50M 奖励槽整排消失,
        原位换成一行「公示期无法进行战队BOSS征讨」 → 今日无仗可打, 记收工(不算失败)
        ⚠ 2026-10-27 踩到: 灰键让 gb_go 彻底不命中 → 旧判层判 UNKNOWN → 白点两次返回 + exit=1
    -->【前提】gb_max 命中(奖励等级 MAX)；不命中 → 立即停手(非 MAX 的号按约定要手打)
    --> 50M 档已可领(黄线过图标)? → 先领下(领奖不占出击次数)，再继续打满
    --> 出击(gb_go) → 局内(wb.battle.fight) → 结算页「挑战完成」(gb_done)
        → 确定结算(gb_ok；2026-12-04 改版按钮文案变了, 走 gb_ok_v2 变体)
        → 回征讨页
    --> 每轮出击后看 50M 档三态: 黄线已过图标=可领 → 点 20钻石 icon → 恭喜获得 → claim_btn 领取
                              绿勾=今日已领 / 黄线未到(未达 50M) → 都继续下一次出击
    --> **今日固定打满 3 次出击**(2026-11-13 用户口径: 出击 1 次改 3 次, 领到 50M 也不提前收工)
        ⚠ 旧版「可领/已领就 return」→ 多数号第 1 次出击就收工, 剩 2 次白留;
          现改为打满次数(伤害继续累计「奖励等级」进度), 只有公示期/次数用尽才提前收工
    收尾: run_case 统一 goto_home

局内复用 wb.battle.fight: 进局等 0.5s → 每 5.2s 点右下角技能 → 阵亡钻石复活 → 装备UP
→ 结算页。**本模式的技能 icon 换皮(红色旋涡)但位置一致**，所以 battle_skill 模板若不命中
会自动退到兜底坐标(基准 740,1300)，无需另裁技能模板。

⚠ 前提「奖励等级 MAX」是用户硬要求: 等级非 MAX 时该行是数字 → gb_max 天然不命中。
   结算页也有「MAX 100%」进度条(gb_max 在结算页实测 0.79 假命中) → 只在**已确认是征讨页**
   之后才查前提，且阈值抬到 TH_MAX=0.90。
⚠ 50M 档三态用**颜色像素**判，不用模板: 领完的图标被绿勾盖住，未领态裁的模板必然退化。
   2026-12-04 改版后：未达 = 图标左侧没有进度黄线(0 像素) / 可领 = 黄线已过(1116) /
   已领 = 图标区绿勾 485 像素。旧判据「槽右上红点」改版后恒为 0，已作废。
   判据取**通道无关**写法(不依赖帧是 RGB 还是 BGR): 红=最高通道>190 且与次高差>110;
   绿=中间通道比另两个都高 40 以上(蓝进度条/粉底都不会落进这两条)。
⚠ 结算页「确定」必须用本用例自己的 gb_ok: 旧模板 wc_settle_go 会在征讨页「100% 进度条」
   上 0.970 假命中(差点点到进度条上)，gb_ok 同场景只有 0.418。
   ⚠ 2026-12-04 改版: 结算页按钮从「确定」变成「确定结算」、且从居中挪到右下(与
     「放弃本局」并排) → 旧 gb_ok 在结算页只剩 0.612(阈值 0.86) → 点不动、卡在结算页
     白等 15s 后 exit=1(当日实跑 10:03 的失败根因)。补 gb_ok_v2.png(裁自改版后真帧)。
⚠ 点「出击」后可能**仍停在征讨页**(次数用尽/网络慢) → 必须等「离开征讨页」才算开打，
   不能直接进局内循环(否则会在征讨页上白等一整个 FIGHT_TIMEOUT)。

用法:
    uv run python tools/cases/guild_boss.py [--tries N] [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import battle, bot as _bot, kit  # noqa: E402
from wb.kit import log  # noqa: E402

TH = 0.86                # 通用阈值
TH_MAX = 0.90            # 「奖励等级 MAX」: 结算页有 MAX 100% 进度条(0.79) → 抬高
TH_CLAIM = 0.92          # 「领取」键: 多页同款，抬到 0.92 防串台(弹层实测 0.945)
TH_ARMED = 0.86          # 「本期战术武装」推荐弹窗标题(弹窗帧实测 0.966~0.985 / 无弹窗帧 None)
TH_NOTICE = 0.86         # 公示期提示行「公示期无法进行战队BOSS征讨」(真帧自匹配 0.912 / 其余帧 None)
ARMED_OK_DY = 730        # 「知道了」键相对标题中心的纵向偏移(量自 831x1506 实帧)
FIGHT_TIMEOUT = 300      # 单次出击局内最长等待(自检会改小)
MAX_TRIES = 3            # 今日固定打完的次数(游戏侧 3 次/天; 2026-11-13 起打满, 不因 50M 已领提前收工)
BAR_MIN = 400            # 50M 图标左侧进度黄线像素阈值(实测 未达 0 / 可领&已领 1116)
GREEN_MIN = 50           # 50M 图标绿勾像素阈值(实测 已领 485 / 其余 0)
START_WAIT = 20.0        # 点出击后等离开征讨页
SORTIE_CLICKS = 3        # 出击被吞（点空/动画期点击）时的重点次数（真实进局后不会再点）
BACK_WAIT = 15.0         # 领奖/点确定后等回征讨页
CLAIM_WAIT = 10.0        # 点钻石 icon 后等「恭喜获得」弹层
CLICK_TRIES = 3          # 确定键丢点击重试(重试前先查是否还在结算页)
BUTTON_WAIT = 20.0       # 结算页「确定结算」键**延迟淡入**(实测标题一出、按钮还要 ~15s 才齐)
TH_NOCNT = 0.86          # 「战队BOSS挑战次数不足」弹窗标题(2026-12-04 新增)
NOCNT_OK_DY = 157        # 该弹窗「确认」键相对标题中心的纵向偏移(825x1507 实帧: 748→905)

# 50M 奖励档的判态区(不是点击区)与点击点。
# ⚠ 2026-12-04 改版: 奖励槽换皮 —— 三档奖励(15M 白银钥匙 / 30M 黄金钥匙 / 50M 钻石20)
#   排在同一行、进度黄线横穿图标, **右上角红点没了**, 图标下移到 y≈1162..1250。
#   量自 825x1507 实帧: 50M 图标 x 643..731 / y 1162..1250, 中心 (686,1205)。
D50_ICON = _bot.measured_rect(643, 1162, 88, 88, (825, 1507))    # 50M 图标盘面(看绿勾)
BAR_50M = _bot.measured_rect(575, 1190, 62, 32, (825, 1507))     # 图标**左侧**的进度黄线
D50_XY = _bot.client_to_ref(686, 1205, 825, 1507)                # 点击点(基准口径)

HOME, GUILD, PAGE, DONE, POPUP, UNKNOWN = ("HOME", "GUILD", "PAGE", "DONE", "POPUP", "?")
ARMED = "ARMED"          # 每期开了弹的「本期战术武装」推荐弹窗(2026-10-14 新增)
NOTICE = "NOTICE"        # 公示期(每期结束后): 出击灰键 + 「公示期无法进行战队BOSS征讨」(2026-10-27 新增)

PLAN = """[dry] 计划:
  首页 --(gd_entry 战队)--> 战队页 --(gb_entry BOSS征讨)--> 征讨页
  -->【弹窗】每期开启会有「本期战术武装」推荐 → 点「知道了」关掉(gb_armed_title + 偏移)
  -->【公示期】出击灰键 + 「公示期无法进行战队BOSS征讨」→ 今日无仗可打, 直接收工(不算失败)
  -->【前提】gb_max 命中「奖励等级 MAX」(不命中则停手，非 MAX 的号要手打)
  --> 50M 档已可领(黄线已过图标) → 先领掉(领奖不占出击次数), 再打满今日次数
  --> 出击(gb_go) → 局内每 5.2s 点右下角技能(换皮但同位置) → 阵亡钻石复活 → 装备UP
      → 结算页「挑战完成」(gb_done) → 确定结算(gb_ok) → 回征讨页
  --> 每轮出击后看 50M 档: 黄线已过=可领 → 点 20钻石 icon(686,1205) → 恭喜获得 → 领取(claim_btn)
      绿勾=今日已领 / 黄线未到(未达 50M) → 都继续下一次出击
  --> **今日固定打满 3 次出击**(领到 50M 也不提前收工; 只有公示期/次数用尽才提前收)
  收尾: 统一回首页"""


def _find(sc: kit.Screen, name: str, th: float = TH):
    """模板缺失时返回 None(不炸)，便于逐步补模板。"""
    try:
        return sc.find(name, th)
    except FileNotFoundError:
        return None


def _hit(st: dict, name: str, th: float = TH) -> bool:
    h = st.get(name)
    return h is not None and h[2] >= th


def page(sc: kit.Screen) -> str:
    """当前页面: armed(武装推荐) > popup(恭喜获得) > notice(公示期) > done(结算页) > page(征讨页)
    > guild > home > unknown。

    判层顺序要紧: 「恭喜获得」是全屏暗幕, 会把底下的页面标志压掉(gb_go 掉到 0.407、
    gb_max 0.755) —— 用 claim_btn 命中且 gb_go 不命中来认它。
    首页标志只能用 stage_btn(闯关模式)；gd_entry 只当点击目标(首页 1.000)。

    ⚠ 2026-10-14 新增 ARMED: 每期征讨开启时(如新的一周)进页会弹「本期战术武装」推荐，
      它**遮住 gb_max(奖励等级 MAX)那一行**，但底部「出击」还露在外(gb_go 0.985) ——
      旧判层会判成 PAGE → 接着 gb_max 不命中 → 误判「奖励等级不是 MAX」直接停手。
      留证 _guildboss_page_state.png / _guildboss_not_max.png 实测 title=0.98/0.97 就是它。
      判据**必须在 PAGE 之前**（弹窗在场时 gb_go 照样命中）。

    ⚠ 2026-10-27 新增 NOTICE(公示期): 每期征讨结束到下一期开启之间有一段「公示期」,
      此时**出击键变灰不可点**(gb_go 彻底不命中)、50M 奖励槽整排消失, 原位换成一行
      「公示期无法进行战队BOSS征讨」(留证 _guildboss_unknown_page.png)。
      旧判层在这种帧上判 UNKNOWN → enter_page 白等两次「返回」后 exit=1。
      双保险: ① 提示行模板 gb_notice; ② 兜底 —— **gb_max 命中(确实是征讨页那行 MAX)
         但 gb_go/gb_done 都不在** → 判 NOTICE(模板被缩放拖到阈值下也不会再判 UNKNOWN)。
         兜底放在 DONE 之后: 结算页的「MAX 100%」进度条实测 0.79 < TH_MAX 0.90, 不会误伤。
      ⚡ 这两个判据**排在最后单独 look 一次**(同一帧缓存里查, 不额外截屏):
         首页/战队页/正常征讨页都在前面命中就返回, 常规路径不付这两次「缺席匹配」的钱
         (实测全塞进第一次 look 会让每次判页多 ~2s)。
    """
    st = sc.look("gb_armed_title", "claim_btn", "gb_done", "gb_go", "gb_entry",
                 "gd_entry", "stage_btn")
    if _hit(st, "gb_armed_title", TH_ARMED):
        return ARMED
    if _hit(st, "claim_btn", TH_CLAIM) and not _hit(st, "gb_go"):
        return POPUP
    if _hit(st, "gb_done"):
        return DONE
    if _hit(st, "gb_go"):
        return PAGE
    if _hit(st, "gb_entry"):
        return GUILD
    if _hit(st, "stage_btn"):
        return HOME
    # 前面全不中 → 可能正是「公示期征讨页」: 没有出击键、没有入口卡、也不是首页/局内。
    # 局内/结算帧实测 gb_max <= 0.78 < TH_MAX 0.90、gb_notice 全不中 → 仍判 UNKNOWN。
    st2 = sc.look("gb_notice", "gb_max")
    if _hit(st2, "gb_notice", TH_NOTICE) or _hit(st2, "gb_max", TH_MAX):
        return NOTICE
    return UNKNOWN


def _count(roi, kind: str) -> int:
    """ROI 里符合「黄」/「绿」的像素数。写法与帧的通道顺序无关。

    黄(进度线): 红绿两通道都亮、蓝通道暗 —— 通道 1 恒为绿(两种通道顺序都成立)，
               另两个通道取大者当「红」、取小者当「蓝」。
    绿(绿勾):   中间通道(绿)比另两个都高 40+ —— 紫底/蓝进度条都不会落进这条。
    """
    if roi is None or roi.size == 0:
        return 0
    a, b, c = (roi[:, :, i].astype(int) for i in range(3))
    if kind == "yellow":
        return int(((np.maximum(a, c) > 190) & (b > 150) & (np.minimum(a, c) < 120)).sum())
    return int(((b > a + 40) & (b > c + 40)).sum())


def reward_state(sc: kit.Screen) -> str:
    """50M 奖励档三态: claim(可领) / claimed(今日已领) / pending(未达 50M)。

    ⚠ 2026-12-04 游戏改版: 奖励槽换皮 —— **右上角红点没了**(旧判据恒为 0, 可领态会被
      误判 pending → 50M 档永远不领、3 次打满后按「未达」报失败)。新判据换两个不会
      被换皮影响的信号:
        ① 未达: 50M 图标**左侧**没有进度黄线(今日伤害 < 50M 时黄线到不了这里)
                 实测 未达 0 像素 / 可领 & 已领 1116 像素 → 阈值 BAR_MIN=400
        ② 已领: 图标被绿勾盖住(与旧版一致, 实测 485 像素 / 其余 0)
        ③ 都不是 = 可领(图标高亮描边 + 黄线已过)
      顺序要紧: 先判黄线再判绿勾 —— 已领时黄线也在(今日伤害已达标)。
      三态各有真帧(2026-12-04 改版后): 未达 _guildboss_page_state.png(今日伤害 0)
      / 可领 shots/_gb_1204_claimable.png / 已领 shots/_gb_1204_claimed.png。
    """
    img = sc.grab()
    if _count(sc.roi(*BAR_50M, img=img), "yellow") < BAR_MIN:
        return "pending"
    if _count(sc.roi(*D50_ICON, img=img), "green") >= GREEN_MIN:
        return "claimed"
    return "claim"


def enter_page(sc: kit.Screen) -> bool:
    """从任意页进到征讨页: 首页→战队页→征讨页；残留弹层/结算页/武装推荐顺手收掉。"""
    for _ in range(6):                       # 首页→战队→征讨→(弹窗) 最多 4 步, 留余量
        p = page(sc)
        log(f"当前页面: {p}")
        if p == PAGE:
            return True
        if p == NOTICE:                      # 已到征讨页, 只是公示期打不了 → 交给 run 收工
            return True
        if p == ARMED:                       # 每期开启的「本期战术武装」推荐弹窗
            t = _find(sc, "gb_armed_title", TH_ARMED)
            if t is None:
                log("武装推荐弹窗在场但找不到标题(异常)")
                sc.shot("fail_armed")
                return False
            # 「知道了」按钮与「恭喜获得」的「领取」**同款**(在 _claimprobe_t0 上 0.946
            #   假命中) → 不裁按钮模板, 用标题位置 + 固定偏移点(同 free_sweep 的 FREE_BTN_DY)
            sc.click_at(t[0], t[1] + ARMED_OK_DY, "知道了(武装推荐)")
            kit.nap(1.1)
            continue
        if p == POPUP:                       # 残留「恭喜获得」: 先领掉
            c = _find(sc, "claim_btn", TH_CLAIM)
            if c is None:
                log("恭喜获得弹层上找不到「领取」键")
                return False
            sc.click(c, "领取(残留弹层)")
            kit.nap(1.7)
            continue
        if p == DONE:                        # 残留结算页: 点确定
            ok = _find(sc, "gb_ok")
            if ok is None:
                log("结算页上找不到「确定结算」键(gb_ok/gb_ok_v2)")
                return False
            sc.click(ok, "确定结算(残留结算页)")
            kit.nap(1.7)
            continue
        if p == HOME:
            e = _find(sc, "gd_entry")
            if e is None:
                log("首页找不到「战队」入口(gd_entry)")
                sc.shot("fail_entry")
                return False
            sc.click(e, "战队入口(gd_entry)")
            kit.nap(1.7)
            continue
        if p == GUILD:
            b = _find(sc, "gb_entry")
            if b is None:
                log("战队页找不到「BOSS征讨」入口(gb_entry)")
                sc.shot("fail_gb_entry")
                return False
            sc.click(b, "BOSS征讨(gb_entry)")
            kit.nap(1.9)
            continue
        # ⚠ 2026-12-04 实跑踩到: 首页被「无尽限时小组赛」自动弹窗(半透明)盖住 →
        #   stage_btn 掉到阈值下、page() 判 ? → enter_page 直接放弃、exit=1。
        #   这类弹窗 kit 已有现成判据(右上 X + 立即参加/稍后参与 双证据 /
        #   周一「本周超频装备」双层 / 小组赛结算页「领取奖励」)，先关掉再重判一轮。
        if kit.dismiss_group_popup(sc) or kit.claim_group_rank(sc):
            log("未知页面 → 已关掉首页活动弹窗/离开小组赛结算页, 重新判页")
            kit.nap(1.0)
            continue
        log("未知页面(非首页/战队页/征讨页)，请人工确认")
        sc.shot("unknown_page")
        return False
    return False


def claim(sc: kit.Screen) -> bool:
    """点 20钻石 icon → 等「恭喜获得」→ 点「领取」→ 等回征讨页。"""
    sc.click_base(D50_XY[0], D50_XY[1], "20钻石 icon(50M 档)")
    t0 = kit.time.time()
    got = False
    while kit.time.time() - t0 < CLAIM_WAIT:
        c = _find(sc, "claim_btn", TH_CLAIM)
        if c is not None:
            sc.click(c, "领取(恭喜获得)")
            got = True
            break
        kit.nap(1.0)
    if not got:
        log("点了钻石 icon 但没等到「恭喜获得」弹层 → 断定领取失败(留证)")
        sc.shot("claim_nopopup")
        return False
    kit.nap(1.7)
    t0 = kit.time.time()
    while kit.time.time() - t0 < BACK_WAIT:
        if _find(sc, "gb_go") is not None:
            log("领取完成 → 已回征讨页")
            return True
        kit.nap(1.0)
    log("领取后没回到征讨页(留证)")
    sc.shot("claim_noback")
    return False


def out_of_battle(sc: kit.Screen) -> int:
    """局内退出判据: 结算页「挑战完成」1 次即收工；征讨页需连续 2 次(防点出击后短暂停留)。

    结算页是全屏接管页，不存在「战斗间隙闪过」的问题 → 1 次即可；
    征讨页要走「确定结算」这一步，正常不会在局内出现，留 2 次防抖。
    """
    if _find(sc, "gb_done") is not None:
        return 1
    if _find(sc, "gb_go") is not None:
        return 2
    return 0


def fight(sc: kit.Screen) -> bool:
    """局内一轮(等价 BOSS 闪击的局内): 技能/复活/装备UP/结算页。"""
    ok, rounds, revives = battle.fight(sc, out_of_battle,
                                       timeout=FIGHT_TIMEOUT, label="本轮征讨")
    log(f"局内结束: {'完成' if ok else '超时'} (结算页 {rounds} 张 / 复活 {revives} 次)")
    return ok


def finish_result(sc: kit.Screen) -> bool:
    """结算页「挑战完成」→ 点「确定结算」→ 等回征讨页。

    ⚠ 2026-12-09 修（当天 10:08 卡死后 cs/star/endless/act/rw/cr 六连挂的根因）:
      结算页是**先出标题、按钮再淡入**（实测 ~15s 才齐，与 void_raid 一致）。
      旧版 `if ok is None: break` —— 刚结束战斗按钮还没淡入，一次都不点就退出，
      白等 BACK_WAIT 后判失败，游戏留在结算页（该页无返回键）→ 后面用例全连坐。
      现改为在「按钮淡入 + 回页」整个时间窗内反复探/点，点了没反应也重试。
    """
    t0 = kit.time.time()
    deadline = t0 + BUTTON_WAIT + BACK_WAIT
    clicked = 0
    while kit.time.time() < deadline:
        if _find(sc, "gb_go") is not None:
            if clicked:
                log("已回征讨页")
            return True
        ok = _find(sc, "gb_ok")
        if ok is None:                  # 按钮还没淡入 / 已经离开本页 → 再探一拍
            kit.nap(0.8)
            continue
        if clicked >= CLICK_TRIES:      # 点过足够次数仍在本页 → 只等，不盲点
            kit.nap(1.0)
            continue
        sc.click(ok, "确定结算(挑战完成)")
        clicked += 1
        kit.nap(1.7)
    log(f"点确定结算 {clicked} 次后没回到征讨页(留证)")
    try:                                # 交给 kit 的结算页自愈兜底(与 goto_home 同一套判据)
        kit.close_result_page(sc)
    except Exception as e:
        log(f"[warn] kit 结算页自愈失败: {type(e).__name__}: {e}")
    sc.shot("noback_after_result")
    return False


def _close_nocnt(sc: kit.Screen) -> bool:
    """「战队BOSS挑战次数不足」弹窗 → 点「确认」关掉；返回是否关过(关过=今日次数已用尽)。

    弹窗只有标题模板(按钮是通用绿「确认」，单裁会和装备UP/复活同款串台) →
    用标题位置 + 固定偏移点，同 ARMED_OK_DY 的做法。
    """
    t = _find(sc, "gb_nocnt", TH_NOCNT)
    if t is None:
        return False
    log("⚠ 弹出「战队BOSS挑战次数不足」→ 今日出击次数已用尽")
    sc.click_at(t[0], t[1] + NOCNT_OK_DY, "确认(次数不足)")
    kit.nap(1.2)
    sc.shot("tries_exhausted")
    return True


def sortie(sc: kit.Screen) -> bool:
    """点「出击」→ 等真的离开征讨页(次数用尽/网络慢会停在原页) → 跑完局内。"""
    # ⚠ 2026-12-11 用户抓到「还有一次机会没出击」: 第 2 次出击日志 3 秒就走完
    #   「已离开征讨页 → 进局内 → 本轮征讨结束」，实际那一仗根本没开打 —— 点「出击」的
    #   瞬间正压在上一屏（50M 领取弹窗）的收场动画上，点击被吞，而 gb_go 恰好在动画中间
    #   帧里检不到 → 旧版只看**一拍**就认定「已进局内」，白记一次出击。
    #   现在要求「连续两拍都不在」才算进局内；中途又出现 → 认定点空，重点一次。
    for attempt in range(1, SORTIE_CLICKS + 1):
        g = _find(sc, "gb_go")
        if g is None:
            log("征讨页找不到「出击」键(gb_go)")
            return False
        if attempt > 1:
            log(f"↻ 出击重点(第 {attempt} 次) —— 上一次点击被吞")
        sc.click(g, "出击")
        t0 = kit.time.time()
        gone = 0
        while kit.time.time() - t0 < START_WAIT:
            if _close_nocnt(sc):         # ⚠ 次数用尽时**不留在征讨页**: 游戏弹「次数不足」模态框
                return False
            #   fresh=True: 帧缓存 0.45s，两拍之间必须真的重截，否则「连续两拍」
            #   可能读的是同一张图（等于又退回「一拍定生死」）。
            if sc.look("gb_go", fresh=True)["gb_go"] is None:
                gone += 1
                if gone >= 2:
                    break
            else:
                if gone:                 # 消失一拍又回来 = 点空（动画中间帧），不是进局内
                    log("  征讨页又出现 → 判定点空，重来")
                    break
                gone = 0
            kit.nap(0.55)
        else:
            log("点了出击但仍在征讨页 → 今日挑战次数可能已用尽(留证)")
            sc.shot("sortie_stuck")
            return False
        if gone < 2:
            continue
        # ⚠ 2026-12-04 实跑踩到: 次数用尽弹窗会把征讨页整页压暗 → gb_go 掉到阈值下，
        #   「出击后 gb_go 不在」被当成「已进局内」，于是在弹窗上白跑 10s 局内循环，
        #   最后拿被压暗的帧判 50M 三态 → 误报 pending → 3 次打满后 exit=1。
        #   所以「确认已离开征讨页」之后还要再查一次次数不足弹窗。
        if _close_nocnt(sc):
            return False
        log("已离开征讨页 → 进局内")
        return fight(sc)
    log(f"出击连点 {SORTIE_CLICKS} 次都没进局内(留证)")
    sc.shot("sortie_swallowed")
    return False


def run(sc: kit.Screen, args: kit.Args) -> bool:
    tries = int(args.extra.get("tries") or MAX_TRIES)
    p = page(sc)
    log(f"起点页面 {p}")

    if sc.dry:
        for n, note in (("gd_entry", "首页「战队」入口"), ("gb_entry", "战队页「BOSS征讨」"),
                        ("gb_max", "前提「奖励等级 MAX」"), ("gb_go", "征讨页「出击」"),
                        ("gb_done", "结算页「挑战完成」"), ("gb_ok", "结算页「确定结算」"),
                        ("gb_notice", "公示期提示行"), ("claim_btn", "「恭喜获得」领取键"),
                        ("gb_nocnt", "次数不足弹窗标题")):
            h = _find(sc, n)
            log(f"[dry] {n:10s} {note:16s} "
                + (f"命中 {h[:2]} score={h[2]:.3f}" if h else "未命中"))
        log(f"[dry] 50M 档判态区 黄线区={BAR_50M} 图标区={D50_ICON} 点击点(基准)={D50_XY}")
        log(f"[dry] 固定打满 {tries} 次出击(领到 50M 也不提前收工); 前提不满足则停手")
        log("[dry] 计划输出完毕(未点击)")
        return True

    if not enter_page(sc):
        return False
    sc.shot("page_state")            # 留证: 今日伤害 / 今日挑战次数剩余 / 公示期提示

    if page(sc) == NOTICE:
        log("⚠ 征讨页处于「公示期」(出击灰键 / 提示「公示期无法进行战队BOSS征讨」)")
        log("   → 今日无仗可打, 直接收工(不算失败); 页面顶部有「公示结束倒计时」，"
            "公示结束+新一期开启后再跑本用例")
        sc.shot("gongshi")
        return True

    if _find(sc, "gb_max", TH_MAX) is None:
        log("⚠ 奖励等级不是 MAX → 按约定停手(非 MAX 的号请手打，自动化不适用)")
        sc.shot("not_max")
        return False

    st0 = reward_state(sc)
    log(f"开局 50M 槽三态={st0}")
    if st0 == "claim":
        log("50M 档已可领 → 先领掉(领奖不占出击次数), 再打满今日次数")
        if not claim(sc):
            return False

    for i in range(1, tries + 1):
        log(f"===== 第 {i}/{tries} 次出击 =====")
        if not sortie(sc):
            if page(sc) == NOTICE:       # 出击灰键被点/刚好进入公示期 → 无仗可打, 不算失败
                log("出击不可用(公示期) → 今日无仗可打, 收工(不算失败)")
                sc.shot("gongshi_stuck")
                return True
            if i > 1 or st0 == "claimed":
                log(f"第 {i} 次出击未开打 → 今日出击次数可能已用尽, 收工(不算失败)")
                sc.shot("tries_exhausted")
                return True
            log(f"第 {i} 次出击未开打 → 停手(次数用尽/超时)")
            return False
        if not finish_result(sc):
            return False
        st = reward_state(sc)
        log(f"第 {i} 次出击后 50M 槽三态={st}")
        if st == "claim":
            log("50M 档可领 → 领掉(领完继续打满今日次数)")
            if not claim(sc):
                return False
        elif st == "claimed":
            log("50M 档今日已领 → 继续下一次出击")
        else:
            log("伤害未达 50M → 继续下一次出击")
    log(f"今日 {tries} 次出击已打满")
    if reward_state(sc) == "claimed":
        log("50M 档今日已领 → 收工")
        return True
    log(f"⚠ {tries} 次打满后 50M 档仍未领到 → 伤害不够(留证), 明日再战")
    sc.shot("not_reached")
    return False


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "guild_boss", "战队 BOSS 征讨（前提奖励等级 MAX，领 50M 档物资）", run,
        plan=PLAN, prefix="guildboss_", lock_ttl=3600, th=TH,
        need_home=True, extra_kv=("--tries",), default_timeout=1800,
    ))
