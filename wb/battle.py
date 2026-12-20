#!/usr/bin/env python
"""局内战斗循环（boss_mode / missile_hunt 共用）。

闪击类玩法进局后的通用流程:
    点右下角技能 → 阵亡复活(钻石) → 装备UP选择(取默认项) → 结算页继续

各用例只决定「什么算战斗结束」，传一个 out_of_battle(sc) 回调即可:
    - BOSS 闪击: 回到 BOSS 列表页(立即) / 连续 3 次停在站内页
    - 导弹猎场: 回到活动关卡页

⚠ 战斗间隙会短暂闪过「战斗外」页面，所以连续 N 次仍判定为真才算收工
⚠ 技能优先用模板 battle_skill(窗口尺寸变化后仍自适应)，没命中再退坐标兜底
⚠ 技能要**周期性**点(默认每 5.2s 一次)，不是进局点一下:
    进局先过「资源加载中」页，此时盲点一次技能是空点；只点一次的老写法就再也不会补点
    → 表现为「技能没按到」。周期点击天然把这一下补回来。
⚠ 爆弹(battle_nuke, 左下角)是**可选第二技能**: 传 nuke_period 才启用(BOSS 超限用,
   CD 由调用方给: boss_hyper 传 20s, 2026-10-11 反馈把默认 30 改成 20)。
   同样周期点、同样避让弹窗；第一发先试一次模板(0.942 实测命中)，
   不中永久走 NUKE_XY 兜底 —— 与技能同一套缓存策略，但该周期内 0.8s 匹配可忽略，
   不用两拍优化
⚠ **进局必须先确认**(2026-12-20, boss_hyper): 点「挑战」后画面会在出击页/进场动画上
   停 3~8s，这期间出击页的按钮照样能匹配 → 若此时就判「已离开战斗」，整场 2s
   就"完成"，技能/爆弹/复活一下都不点。传 `in_battle` 让循环等真进局再起节拍。
⚠ 节拍必须**拆成两拍**，否则追不上 5.2s(2026-10-09 实测):
    实测**单个模板匹配 ~0.8s**(多尺度)，而一轮要判「复活/装备UP/结算/技能/离开」≈ 9 个模板
    ≈ 6.9s > 5.2s 周期 → 旧写法(先全部识别完再看要不要点技能)实际间隔被拖到 12s。
    现在：
      ① **技能节拍优先**：到点就直接点(纯点击 ~0.05s)，不先做识别；
      ② 技能键位置**缓存**(局内固定)，只试一次匹配，不中就永久走兜底坐标；
      ③ `out_of_battle` **隔轮做**(它一次要查 5 个模板)；弹窗判定每轮都做，一项不漏。
    → 单轮开销降到 ~4.2s < 5.2s，节拍才真按 5.2s 走。
⚠ 进局后先等 SKILL_FIRST(0.5s) 再点第一下: 开局还在「资源加载中」页，早点是空点。
⚠ 自检会临时改小 FIGHT_TIMEOUT 来控预算，所以用例侧要留同名模块常量、调用时读取
"""
from __future__ import annotations

from typing import Callable

from wb.kit import log, nap, now

TH = 0.85
SKILL_XY = (740, 1300)      # 局内右下角技能键(与 battle_watch.py 同源标定)
SKILL_PERIOD = 5.2          # 技能点击间隔(秒): 技能冷却约 5s，按 5.2s 卡节奏连点
SKILL_FIRST = 0.5           # 进局后先等 0.5s 再点第一下(等「资源加载中」页翻过去)
SKILL_TH = 0.90             # battle_skill 的阈值(比 TH 严一点，少误命中)
SKILL_RETRY = 15.0          # 技能键模板**没命中**时, 每隔这么久再复查一次(见 fight 缓存注释)
NUKE_XY = (116, 1307)       # 局内左下角爆弹键(基准坐标): 811x1516 实帧命中(100,1303)
                            # 经 bot.client_to_ref 反推；BOSS 超限 boss 很难打，
                            # 除右下技能外还要周期放爆弹(实测 2026-10-10)
NUKE_FIRST = 3.0            # 进局后先等 3s 再放第一发爆弹(等加载页翻过去+开局站定)
NUKE_TH = 0.88              # battle_nuke 的阈值
BATTLE_TPLS = ("boss_revive_diamond", "boss_equipup_title", "boss_result_next")
#   ↑ 技能要**按周期反复点**，不是进局点一下: 进局先过「资源加载中」页，那一下是空点。
#   templates/battle_skill.png 裁自《导弹猎场》局内真帧(601x1143 → 按画布高比归一到 845 基准)，
#   845/812 两种窗口下实测 1.000 / 0.998，且全 shots 库无≥ 0.85 的误命中；
#   万一其他模式换皮→匹配不到就用 SKILL_XY 兜底(实测落在按钮半径 52px 内)。
FIGHT_TIMEOUT = 480         # 单轮最长等待: 每轮 40~80s + 加载缓冲
POLL = 2.0                  # 基础轮询间隔(判弹窗/判离开战斗的粒度)
ENTER_TIMEOUT = 30.0        # 传 in_battle 时: 点出击后多久仍未进局就当「没开打」收工
ENTER_POLL = 1.0            # 等进局的取帧间隔(进场动画 3~8s，不用太密)


def find(sc, name: str, th: float = TH):
    """模板缺失时返回 None(不炸)，便于逐步补模板。"""
    try:
        return sc.find(name, th)
    except FileNotFoundError:
        return None


def look_battle(sc) -> dict:
    """一次抓帧批量匹配局内的 3 个弹窗模板(复活/装备UP/结算)。

    逐个 find 要抓 3 次屏；look 只抓一次。缺模板时退回逐个查(慢但不炸)。
    注意: 不把 battle_skill 放进来 —— 它只试一次并缓存(见 fight)，
    否则每轮多花 ~0.8s，单轮超过 5.2s 周期就追不上节拍了。
    """
    try:
        return sc.look(*BATTLE_TPLS)
    except FileNotFoundError:
        return {n: find(sc, n) for n in BATTLE_TPLS}


def fight(sc, out_of_battle: Callable, *, skill_xy: tuple = SKILL_XY,
          skill_period: float = SKILL_PERIOD, skill_first: float | None = None,
          nuke_period: float | None = None, nuke_first: float | None = None,
          timeout: float = FIGHT_TIMEOUT, label: str = "局内",
          in_battle: Callable | None = None,
          enter_timeout: float | None = None) -> tuple[bool, int, int]:
    """跑完一轮局内，直到 out_of_battle(sc) 连续命中够次数。

    skill_first/nuke_first: 进局到第一发节拍的延迟(秒)，None=用模块默认
    (SKILL_FIRST/NUKE_FIRST)。boss_hyper 实测开局前 3~4s 是进场动画+计分板，
    早点是空点 → 传入 +3s。

    in_battle(sc) -> bool: **进局确认**(可选)。传了就先把节拍和离场判定都挂起，
    等它第一次报 True 才开始(之后不再问)：
      · 不给 → 老行为(点击后立刻按节拍点技能 + 判离场)，只适合「出击页点完立刻消失」的玩法；
      · 给了但 enter_timeout 内一直不 True → 当**没开打**收工(留证 battle_not_entered)，
        绝不把「还停在出击页」当成「打完」。
    ⚠ 2026-12-20 boss_hyper 真机事故: 点确认后 1.7s 开跑，此刻画面还停在详情页/
      进场动画，「超限挑战」按钮照样命中 → out_of_battle 报「已离开战斗」→ 一场 2s
      "完成"，技能/爆弹/复活**一下都没点**(日志: 结算 0 张 / 复活 0 / 爆弹 0 发)，
      打不过 BOSS 却天天虚报完成。根因就是「没进局就判离场」，靠 in_battle 掐掉。

    out_of_battle(sc) 返回「看着已离开战斗时需要的连续命中次数」：
        0 = 还在战斗里；1 = 确认无疑(如回到列表页，立即收工)；3 = 需连续 3 次
        （战斗间隙会短暂闪过战斗外页面，所以要防抖）

    局内每 skill_period 秒点一次右下角技能(不是只点一次)；复活/结算后 0.5s 补点。
    nuke_period 给定则在局内每 nuke_period 秒点一次左下角爆弹(CD 30s)，
    复活/结算弹窗期间与收尾期同样避让(不重置节拍——爆弹 CD 按真实时间走)。
    返回 (是否跑完, 结算页轮次, 复活次数)；超时返回 (False, 轮次, 复活次数)。
    超时会留证截图 fight_timeout。爆弹发数只进日志(不改三元组返回，兼顾旧调用方)。

    节拍与识别的分工(单模板匹配 ~0.8s，一轮预算 <5.2s):
        ① 技能: 到点先点(纯点击)，位置缓存在 sk_hit，首试不中退兜底坐标，
           但**每 SKILL_RETRY 秒复查一次模板**(进场动画/换皮期会假失败，旧版一锤定音)
        ② 弹窗: 每轮都判(复活/装备UP/结算)，一项不漏
        ③ 离开战斗: 隔轮判(out_of_battle 一次要查 5 个模板 ~3.7s)
    """
    rounds = revives = equipups = nukes = 0
    hits = 0
    sf = SKILL_FIRST if skill_first is None else skill_first
    nf = NUKE_FIRST if nuke_first is None else nuke_first
    sk_hit = None                            # None=未试 / ""=试过没中(退兜底坐标, 仍复查)
    nk_hit = None                            # 爆弹同款: None=未试 / ""=永久兜底
    next_sk_probe = 0.0
    last_dialog = False
    tick = 0                                 # 离开战斗判定隔轮做的开关
    entered = in_battle is None              # 没给 in_battle 就是「点完即进局」
    et = ENTER_TIMEOUT if enter_timeout is None else enter_timeout   # 调用时读(自检可调小)
    t0 = now()
    # ⚠ 老调用方(不给 in_battle)的节拍必须照样**从开跑就起算** —— 这两个 if 只服务
    #   in_battle 分支(进局那一刻才重设)；漏了它们，没传 in_battle 的用例就再也不点技能。
    next_skill = t0 + sf
    next_nuke = (t0 + nf) if nuke_period is not None else None
    while now() - t0 < timeout:
        t = now()
        # ⓪ 进局确认: 只问一次；等不到就按「没开打」退，别拿出击页当打完
        if not entered:
            if in_battle(sc):
                entered = True
                log(f"{label}: 已进局 → 开始点技能/爆弹")
                next_skill = t + sf
                if nuke_period is not None:
                    next_nuke = t + nf
                continue                     # 这一拍只看不点，下一拍才动鼠标
            if t - t0 > et:
                log(f"{label}: 等进局 {et:.0f}s 仍未进局 → 按未开打收工")
                sc.shot("battle_not_entered")
                return False, rounds, revives
            nap(ENTER_POLL)
            continue
        # ① 技能节拍优先: 到点且「上轮没见弹窗、也没判到已离开战斗」→ 直接点
        #    (not hits 很关键: 一旦 out_of_battle 报过 1 次，就别再往 (721,1288) 盲点 ——
        #     自检 2026-10-09 抓到: 战斗已结束还多点两下，而那个点压在邻近按钮上)
        if next_skill is not None and t >= next_skill and not last_dialog and not hits:
            if sk_hit:
                sc.click(sk_hit, "右下角技能(模板·缓存)")
            else:
                # 兜底坐标是基准坐标: 窗口小于基准时会点到窗口外(601 宽时 x=740 直接出界)
                sc.click_base(skill_xy[0], skill_xy[1], "右下角技能(坐标兜底)")
            # 从**本次点击时刻**递推: 识别耗时不再一期一期累积进间隔
            next_skill = t + skill_period
        # ①b 爆弹节拍(可选): 慢节拍，匹配开销可忽略；避让条件同技能
        if next_nuke is not None and t >= next_nuke and not last_dialog and not hits:
            if nk_hit:
                sc.click(nk_hit, "左下角爆弹(模板·缓存)")
            elif nk_hit is None:                 # 第一发试一次模板，之后永久二选一
                nk_hit = find(sc, "battle_nuke", NUKE_TH) or ""
                if nk_hit:
                    log(f"爆弹键模板命中 {nk_hit[:2]}(缓存)")
                    sc.click(nk_hit, "左下角爆弹(模板)")
                else:
                    sc.click_base(NUKE_XY[0], NUKE_XY[1], "左下角爆弹(坐标兜底)")
            else:
                sc.click_base(NUKE_XY[0], NUKE_XY[1], "左下角爆弹(坐标兜底)")
            nukes += 1
            next_nuke = t + nuke_period
        # ② 弹窗判定(每轮 1 次抓帧、3 个模板)
        st = look_battle(sc)
        rv = st["boss_revive_diamond"]
        eq = st["boss_equipup_title"]       # 用标题判定: 两个弹窗的绿「确认」长得像
        nx = st["boss_result_next"]
        last_dialog = rv is not None or eq is not None or nx is not None
        if rv is not None:
            revives += 1
            log(f"阵亡 → 复活(钻石20) {rv}")
            sc.click(rv, "复活")
            nap(1.2)
            next_skill = now() + SKILL_FIRST   # 复活后 0.5s 补一次技能
            hits = 0
            tick = 0                                # 下轮必须复查是否还在局内，才允许再点技能
        elif eq is not None:
            equipups += 1
            ok = find(sc, "boss_equipup_ok") or eq
            log(f"装备UP选择弹窗 → 确认(取默认选中项) {ok}")
            sc.click(ok, "装备UP-确认")
            nap(1.4)
            hits = 0
            tick = 0                                # 同上: 弹窗处理后先复查是否还在局内
        elif nx is not None:
            rounds += 1
            log(f"结算页 → 继续 {nx}  (第 {rounds} 轮)")
            sc.click(nx, "继续")
            nap(1.9)
            next_skill = now() + SKILL_FIRST   # 新一轮开始，0.5s 后点技能
            hits = 0                            # 防抖计数清零
            tick = 0                            # 同上: 结算后先复查是否还在局内，别盲点技能
        else:
            if sk_hit is None:                  # 首试: 记住位置，不中退兜底坐标
                sk_hit = find(sc, "battle_skill", SKILL_TH) or ""
                next_sk_probe = t + SKILL_RETRY
                log("技能键模板" + (f"命中 {sk_hit[:2]}(缓存)" if sk_hit
                                  else "首试没中 → 走兜底坐标(每 "
                                       f"{SKILL_RETRY:.0f}s 复查模板)"))
            elif not sk_hit and t >= next_sk_probe:
                # 进场动画/资源加载/技能换皮期首试必然不中 → 定期复查，
                # 中了以后改点模板位置(比兜底坐标准)，别再一锤定音
                hit = find(sc, "battle_skill", SKILL_TH)
                next_sk_probe = t + SKILL_RETRY
                if hit:
                    sk_hit = hit
                    log(f"技能键模板复查命中 {sk_hit[:2]}(缓存)")
            tick ^= 1
            if tick:                            # 隔轮判「是否已离开战斗」(这步最贵)
                need = out_of_battle(sc)
                if need:
                    hits += 1
                    if hits >= need:
                        log(f"{label}结束 (结算页 {rounds} 张 / 复活 {revives} / 装备UP {equipups}"
                            + (f" / 爆弹 {nukes} 发" if nuke_period is not None else "") + ")")
                        return True, rounds, revives
                else:
                    hits = 0
        # ≤一个基础轮询间隔，且不越过下次点技能的时点
        nap(min(POLL, max(0.4, (next_skill or t) - now())))
    log(f"{label}等待超时(结算 {rounds} / 复活 {revives} / 装备UP {equipups}"
        + (f" / 爆弹 {nukes} 发" if nuke_period is not None else "") + ")")
    sc.shot("fight_timeout")
    return False, rounds, revives
