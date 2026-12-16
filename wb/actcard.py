#!/usr/bin/env python
"""活动关卡页公共流程 —— 陨石陷阱 / 激光迷宫 / 导弹猎场 三张卡共用一套。

链路:
    首页 --(stage_btn 闯关模式)--> 关卡页 --(stage_event_lv 活动关卡)--> 活动关卡页
    --> 选卡(卡标题锚点) ± 选难度(简单/普通/困难/极难 页签)
    --> 卡上橙色「闪击」--> 闪击对话框(底部橙键 mh_dlg_go；次数/⚡ = 游戏默认)
    --> 局内(与 BOSS 闪击同一套 wb.battle.fight: 每 5.2s 点技能 → 阵亡复活
        → 装备UP默认项 → 结算继续) --> 回到活动关卡页(卡标题在，连续 3 次算打完)

三张卡美术同款，只有两处模板不同 → 所以整条流程写成一份，用例只传三个参数:
    title_tpl  卡标题(用它定位该卡的「闪击」/「极难」)
    dlg_tpl    对话框标题(「闪击-<关卡名>」)
    tag        日志与证据前缀

⚠ 三张卡的「闪击」键**同款**(命中 0.998/0.978) → 必须用卡标题锚点 + 偏移取
  **最近的**那个命中，否则会点到别的卡(点错卡 = 花错资源的真事故)。
⚠ 难度页签(简单..极难)三张卡也同款 → 同样靠「离本卡标题最近」来归属。
⚠ 对话框打开时背后那张卡的「闪击」仍能命中(0.997) → 判层里 dialog 必须先于 actpage。
⚠ 「今日可攻打次数已耗尽」提示会叠在活动关卡页上 → prompt 优先级最高。
⚠ 关卡页判定用 stage_event_lv(只框按钮本体)；旧的 act_entry 把会变的关卡编号也框了
  进去，换一关就从 0.99 掉到 0.833 → 判层 unknown、导航失败(2026-10-09 实踩)。
"""
from __future__ import annotations

from wb import battle, bot, kit  # noqa: F401  (bot 供 scale_delta)
from wb.kit import log

TH = 0.85
NAV_WAIT = 1.4              # 点完导航键等页面切换（2026-10-17: 2.5→1.4，判层会复查）
UNKNOWN_TOLERATE = 3        # 连续几次 unknown 才认输(关卡页空载帧可达数秒)
NEAR_TOL = 60               # 命中点与锚点预测的最大距离(超过认为是别的卡)
DIALOG_WAIT = 15.0          # 点闪击后等对话框/次数提示
ENTER_WAIT = 15.0           # 点对话框「闪击」后等真的进局(离开卡页+对话框)


def find(sc: kit.Screen, name: str, th: float = TH):
    """模板缺失时返回 None(不炸)，便于逐步补模板。"""
    try:
        return sc.find(name, th)
    except FileNotFoundError:
        return None


def on_card(sc: kit.Screen, title_tpl: str) -> bool:
    """该卡所在的活动关卡页(用卡标题判定；闪击键/对话框都不足以单独判层)。"""
    return find(sc, title_tpl) is not None


def page(sc: kit.Screen, title_tpl: str, dlg_tpl: str | None = None) -> str:
    """当前页面: prompt / dialog / actpage / stage / home / unknown。

    顺序即优先级，两条都是踩过的坑:
      * prompt 最优先 —— 次数已耗尽提示叠在活动关卡页上，不先认它就会误判 actpage
      * dialog 先于 actpage —— 对话框背后那张卡的「闪击」仍能命中
    """
    if find(sc, "boss_noattempts") is not None:
        return "prompt"
    if dlg_tpl and find(sc, dlg_tpl) is not None:
        return "dialog"
    if on_card(sc, title_tpl):
        return "actpage"
    if find(sc, "stage_event_lv") is not None:
        return "stage"
    if find(sc, "stage_btn") is not None:
        return "home"
    return "unknown"


def close_prompt(sc: kit.Screen) -> bool:
    """关掉「次数已耗尽」提示。

    ⚠ 只在确认看到该文案后才调用 —— 绿确认键与付费确认长得像(0.898)，
      盲点有把付费框点掉的风险。
    """
    ok = find(sc, "boss_confirm_ok")        # 提示层上它是唯一的绿键(实测 0.96)
    if ok is None:
        log("提示层上没看到确认键(可能在淡入/淡出)，稍后再看")
        kit.nap(0.8)
        ok = find(sc, "boss_confirm_ok")
    if ok is None:
        log("提示层上始终没有确认键 → 放弃关闭")
        sc.shot("prompt_noclose")
        return False
    sc.click(ok, "确认(关掉次数已耗尽提示)")
    if not sc.dry:
        kit.nap(1.1)
    return True


def predict(sc: kit.Screen, anchor, off: tuple[int, int], calib: tuple[int, int]):
    """锚点中心 + 缩放后的偏移 → 目标预测点。"""
    dx, dy = bot.scale_delta(*off, calib, (sc.w, sc.h))
    return anchor[0] + dx, anchor[1] + dy


def pick_near(sc: kit.Screen, tpl: str, pred, what: str, tol: float = NEAR_TOL,
              max_hits: int = 12):
    """取离 pred 最近且在 tol 内的命中；都不够近就返回 None(绝不瞎猜坐标)。

    ⚠ 2026-12-16: max_hits 4→12。三张卡的「极难」页签同款，NMS 按**分数**从高到低
      涂黑消耗配额 —— 4 个配额全被别的卡的页签占满，本卡那个(分数 0.941 排第 5)
      根本进不了候选，于是「最近命中 370px > 60 → 放弃」→ 误报「点完仍验不到页签选中」
      (logs/mtrap_20261216-092550.log，同一帧离线复匹配: 本卡页签 (757,307) 0.941 与预测
      点 (756,308) 只差 1px，而 find_all 前 4 个全是别的卡)。
    """
    hits = sc.find_all(tpl, max_hits=max_hits)
    if not hits:
        log(f"{what}: 模板 {tpl} 未命中")
        return None
    best = min(hits, key=lambda h: (h[0] - pred[0]) ** 2 + (h[1] - pred[1]) ** 2)
    d = ((best[0] - pred[0]) ** 2 + (best[1] - pred[1]) ** 2) ** 0.5
    if d > tol:
        log(f"{what}: 最近命中 {best[:2]} 离预测 {d:.0f}px > {tol} → 放弃"
            f"(很可能命中的是别的卡)")
        return None
    log(f"{what}: 命中 {best[:2]} (s={best[2]:.3f}, 距锚点预测 {d:.0f}px)")
    return best


def flash_greyed(sc: kit.Screen, pt, *, half_w: int = 40, half_h: int = 12) -> bool:
    """预测点处的「闪击」键是否**灰置**（该卡今日关闭/未到开放日，按钮整体变灰）。

    2026-11-26 实踩(laser_20261126-095225.log): 激光迷宫每周二/周四关闭，
      卡上的闪击/挑战键变灰、模板 mh_flash 不命中 → 退回预测点盲点灰键，
      弹不出对话框 → 误报「未出现闪击对话框」code=1。
    实测(同日留证帧 _laser_nodialog.png): 灰置键 BGR≈(114,124,122)、通道极差均值≈17；
      可点橙键 ≈(15,91,203)、极差≈187。阈值 60 两侧余量充足。
    """
    img = sc.grab(fresh=True)
    if img is None:
        return False
    x, y = int(pt[0]), int(pt[1])
    h, w = img.shape[:2]
    x0, x1 = max(0, x - half_w), min(w, x + half_w)
    y0, y1 = max(0, y - half_h), min(h, y + half_h)
    if x1 <= x0 or y1 <= y0:
        return False
    p = img[y0:y1, x0:x1].astype(int)
    sat = float((p.max(axis=2) - p.min(axis=2)).mean())
    log(f"闪击键预测点颜色通道极差 {sat:.0f}（<60 = 灰置关闭）")
    return sat < 60

def pick_flash(sc: kit.Screen, title_tpl: str, off, calib,
               flash_tpl: str = "mh_flash"):
    """该卡的「闪击」键: 卡标题锚点 + 偏移 → 最近命中；无命中才退回预测点。

    ⚠ 三张卡同款按键，靠「离锚点最近」归属；模板全空则退回预测点 ——
      因此**必须先有标题命中**，否则不给预测点(乱猜坐标比不点更糟)。
    """
    t = find(sc, title_tpl)
    if t is None:
        return None
    pred = predict(sc, t, off, calib)
    hit = pick_near(sc, flash_tpl, pred, "闪击键")
    if hit is not None:
        return hit
    log(f"闪击键: 模板未命中 → 用锚点+偏移的预测点 {pred}")
    return (pred[0], pred[1], 0.0)


def goto_card(sc: kit.Screen, title_tpl: str, dlg_tpl: str | None = None) -> bool:
    """从首页/关卡页/已在目标卡页 都能到该卡所在的活动关卡页。"""
    unknown = 0
    for _ in range(8):
        p = page(sc, title_tpl, dlg_tpl)
        log(f"当前页面: {p}")
        if p == "prompt":
            close_prompt(sc)
            unknown = 0
        elif p in ("actpage", "dialog"):        # 对话框=已经过了这一页
            return True
        elif p == "stage":
            e = find(sc, "stage_event_lv")
            if e is None:
                log("关卡页找不到「活动关卡」入口(stage_event_lv)")
                sc.shot("no_entry")
                return False
            sc.click(e, "活动关卡(stage_event_lv)")
            kit.nap(NAV_WAIT)
            unknown = 0
        elif p == "home":
            b = find(sc, "stage_btn")
            if b is None:
                log("首页找不到「闯关模式」入口(stage_btn)")
                return False
            sc.click(b, "闯关模式(stage_btn)")
            kit.nap(NAV_WAIT)
            unknown = 0
        else:
            # ⚠ 关卡页/首页资源未加载完时有数秒「空载帧」: 单帧判层必误判 unknown。
            #   2026-10-09 实测: 点「闯关模式」7s 后仍判 unknown，但同一刻的留证截图
            #   已完整渲染(章节/入口全在)。→ unknown 不当终局，等一轮重判。
            # 2026-10-11 再修: 前一个用例可能把游戏留在**任意遗留页**(实测: 寻宝 hub),
            # 干等救不回来 → 第 2 次仍 unknown 就尽力回首页再重新导航
            # (第 1 次只等待, 避免在「加载慢」场景乱点返回键)。
            unknown += 1
            if unknown >= UNKNOWN_TOLERATE:
                log("未知页面(非首页/关卡页/活动关卡页) → 请人工确认")
                sc.shot("unknown")
                return False
            if unknown == 2 and kit.goto_home(sc):
                unknown = 0
                continue
            log(f"页面未就绪(unknown 第 {unknown} 次) → 等 {NAV_WAIT}s 重判")
            kit.nap(NAV_WAIT)
        if sc.dry:
            log("[dry] 计划: 闯关模式 → 活动关卡 → 选卡选难度 → 闪击 → 对话框 → 局内")
            break
    return False


def fight(sc: kit.Screen, title_tpl: str, timeout: float,
          label: str = "本轮闪击"):
    """局内(循环见 wb.battle.fight): 点技能 → 复活 → 装备UP → 结算继续。

    退出条件 = 回到活动关卡页(卡标题在)，**连续 3 次**(~6s)仍停留才算真打完 ——
    战斗间隙会短暂闪过活动关卡页。
    """
    def out_of_battle(s: kit.Screen) -> int:
        return 3 if on_card(s, title_tpl) else 0

    return battle.fight(sc, out_of_battle, timeout=timeout, label=label)


def _close_dialog_quiet(sc: kit.Screen) -> None:
    """关掉闪击对话框(**不确认**, 零消耗)。X = sweep_close/gd_close 同款。"""
    x = find(sc, "sweep_close", 0.90) or find(sc, "gd_close", 0.90)
    if x is not None:
        sc.click(x, "关闭闪击对话框")
        kit.nap(0.8)
    else:
        log("[warn] 对话框上找不到关闭 X → 留证(可能残留, 下轮 ensure 会处理)")
        sc.shot("dialog_no_x")


def run_or_dry(sc: kit.Screen, *, page_fn, pick_hard, pick_flash, one_round_fn) -> bool:
    """用例统一入口: --dry 只报「会点什么」(不点击)，否则真跑一轮。

    抽自 laser_maze / meteor_trap 逐字重复的 run()（2026-12-08 整理）。
    page_fn/pick_hard/pick_flash 由用例传入（各自的模板名不同）。
    """
    if not sc.dry:
        return one_round_fn(sc)
    p = page_fn(sc)
    log(f"当前页面 {p}")
    if p in ("actpage", "dialog"):
        h = pick_hard(sc)
        fl = pick_flash(sc)
        log("[dry] 极难页签: " + (f"会点 {h[:2]} (score={h[2]:.3f})" if h
                                else "未命中(沿用当前难度)"))
        log("[dry] 闪击键: " + (f"会点 {fl[:2]} (score={fl[2]:.3f})" if fl
                               else "未命中(需先导航到活动关卡页)"))
    else:
        log("[dry] 需先导航到活动关卡页(首页→闯关模式→活动关卡)")
    log("[dry] 计划输出完毕(未点击)")
    return True

def one_round(sc: kit.Screen, *, title_tpl: str, dlg_tpl: str,
              flash_off, flash_calib, timeout: float = 480.0,
              before_flash=None, bag_retries: int = 1) -> bool:
    """一轮闪击；被「背包已满」拦住时**清背包后重试**(2026-12-16)。

    ⚠ 背包满(50x/500)时点「闪击」弹的是「背包已满」拦截层，闪击对话框永不来 ——
      旧版干等 15s 后误报「未出现闪击对话框」，陨石陷阱/激光迷宫当天全挂
      (logs/mtrap_20261216-092550.log / laser_20261216-092626.log，留证帧都是 502/500 弹窗)。
      清包是收益动作(卖矿/合成)、零消耗，且清完游戏回首页 → 重新导航再点一次即可。
    """
    for attempt in range(bag_retries + 1):
        r = _one_round_once(sc, title_tpl=title_tpl, dlg_tpl=dlg_tpl,
                            flash_off=flash_off, flash_calib=flash_calib,
                            timeout=timeout, before_flash=before_flash)
        if r != "bag_full":
            return bool(r)
        if attempt >= bag_retries:
            log("⚠ 清完背包仍被「背包已满」拦住 → 放弃本轮(留证)")
            sc.shot("bag_full_still")
            return False
        if not kit.clear_bag_if_full(sc):
            log("⚠ 背包清理未成功 → 放弃本轮(留证)")
            sc.shot("bag_clear_fail")
            return False
        log("背包已清 → 重新导航到活动关卡页重试本轮")
        kit.nap(1.0)
    return False

def _one_round_once(sc: kit.Screen, *, title_tpl: str, dlg_tpl: str,
                    flash_off, flash_calib, timeout: float = 480.0,
                    before_flash=None) -> bool | str:
    """一轮闪击: 到卡页(+可选地先选难度) → 点闪击 → 对话框 → 点闪击 → 局内。

    返回 True/False；被「背包已满」拦住时返回 "bag_full"(交给 one_round 清包重试)。
    before_flash: 可选回调(sc) -> bool，在点「闪击」前执行(如先点「极难」页签)。
    """
    # 上一条用例留下的「背包已满」会盖住整页 → 先清掉再判层
    if kit.clear_bag_if_full(sc):
        log("开场清掉上一条遗留的「背包已满」→ 重新导航")
    p = page(sc, title_tpl, dlg_tpl)
    if p == "prompt":
        log("开局就见「次数已耗尽」→ 关掉，跳过(不算失败)")
        close_prompt(sc)
        return True
    if p != "dialog":                           # 残留对话框: 那一步已经过了，直接进局
        if not goto_card(sc, title_tpl, dlg_tpl):
            return False
        if before_flash is not None and not before_flash(sc):
            log("前置步骤(难度页签等)未完成 → 为安全起见不闪击")
            return False
        fl = pick_flash(sc, title_tpl, flash_off, flash_calib)
        if fl is None:
            log(f"活动关卡页找不到该卡标题({title_tpl}) → 跳过")
            sc.shot("no_card")
            return False
        if fl[2] == 0.0 and flash_greyed(sc, fl):
            # 模板未命中退回预测点时，先确认不是「灰置关闭日」再盲点 ——
            # 灰键点了没反应，干等 15s 只会误报「未出现闪击对话框」(2026-11-26 实踩)
            log("闪击键灰置（该卡今日关闭/未到开放日）→ 跳过(不算失败)")
            return True
        sc.click(fl, "闪击(打开对话框)")
        if sc.dry:
            return False

        # 点闪击后有两条路: 正常出闪击对话框；或次数用尽弹「可攻打次数已耗尽」
        go = na = None
        deadline = kit.time.time() + DIALOG_WAIT
        while kit.time.time() < deadline:
            na = find(sc, "boss_noattempts")
            go = find(sc, "mh_dlg_go")
            if na is not None or go is not None:
                break
            # ⚠ 2026-12-16: 背包已满时点「闪击」弹的是「背包已满」拦截层，不是闪击对话框
            if find(sc, "bag_full") is not None:
                log("⚠ 「背包已满」拦截了闪击对话框 → 交回上层清背包后重试")
                return "bag_full"
            # ⚠ 体力不足时点「闪击」可能弹**体力补充弹窗**(stamina_free/弹窗X 在场):
            #   2026-10-12 批量实测(laser 52.6s 失败): 弹窗的橙键与闪击确认键同位,
            #   mh_dlg_go 假命中 0.97 不消失 → 干等超时误报「没进局」。识别它 →
            #   关掉弹窗, 跳过本轮(体力不够打不了, 跳过不算失败)。
            if find(sc, "stamina_free", 0.90) is not None and \
                    find(sc, "sweep_close", 0.90) is not None:
                log("⚠ 体力不足弹窗(体力不够本次闪击) → 关掉并跳过本轮")
                x = find(sc, "sweep_close", 0.90)
                if x is not None:
                    sc.click(x, "关闭体力不足弹窗")
                    kit.nap(0.8)
                return True
            kit.nap(1.0)
        if na is not None:
            log("「今日可攻打次数已耗尽」→ 关掉提示，跳过(不算失败)")
            close_prompt(sc)
            return True
        if go is None:
            log("未出现闪击对话框，放弃本轮")
            sc.shot("nodialog")
            return False
        # ⚠ 对话框闸门: 标题必须是**本卡的**(如「闪击-陨石陷阱 极难」) —— 点错卡时弹的是
        #   别的卡的对话框, 闪了就是白花体力。
        #   实测(758x1397 三张对话框真帧): 本卡 0.93~0.94 / 别的卡 0.59~0.65, 分得很开。
        #   ☠ 但**它认不出难度**: 模板里只有卡名(「闪击-导弹猎场」)，没有「简单/普通/困难/极难」
        #   那几个字 —— 所以难度必须在点闪击**之前**自己选好并校验(before_flash)，
        #   别把这里当难度闸门(2026-10-18 纠正: 旧注释这么写过，是错的)。
        dt = find(sc, dlg_tpl, TH)
        if dt is None:
            log(f"⚠ 对话框标题不是本卡({dlg_tpl} 未命中) → 关掉放弃(不闪错卡)")
            sc.shot("wrong_dialog")
            _close_dialog_quiet(sc)
            return False
    else:
        log("已是闪击对话框(上次留下/刚打开的) → 直接闪击")

    # 留证: 对话框里选了几次闪击/花多少体力 —— 事后可回看截图核对消耗
    sc.shot("flash_dialog")
    go = find(sc, "mh_dlg_go")
    if go is None:
        log("闪击对话框上找不到「闪击」键(mh_dlg_go)")
        return False
    sc.click(go, "闪击(确认，次数/体力=游戏默认)")
    kit.nap(1.7)

    # ⚠ 必须等「真的进局」再开打: 点了闪击但被吞/被拒时仍停在卡页 —— 直接进
    #   fight() 会在卡页上盲点技能坐标, 且 out_of_battle 立刻数满「连续 3 次在卡页」
    #   → 假完成(2026-10-10 导弹猎场: 结算页 0 张, 次数根本没消耗)。同 guild_boss.sortie。
    deadline = kit.time.time() + ENTER_WAIT
    entered = False
    while kit.time.time() < deadline:
        if find(sc, "mh_dlg_go") is None and not on_card(sc, title_tpl):
            entered = True
            break
        # ⚠ 点确认后弹**体力不足弹窗**(2026-10-12 批量实测: laser 点确认 → 弹体力
        #   弹窗, 其橙键与确认键同位 → mh_dlg_go 假命中不消失 → 误报「没进局」)。
        #   弹窗在场 = 本次未被放行(次数没扣) → 关掉, 跳过本轮(不算失败)。
        if find(sc, "stamina_free", 0.90) is not None and \
                find(sc, "sweep_close", 0.90) is not None:
            log("⚠ 体力不足弹窗(体力不够本次闪击, 次数未扣) → 关掉并跳过本轮")
            x = find(sc, "sweep_close", 0.90)
            if x is not None:
                sc.click(x, "关闭体力不足弹窗")
                kit.nap(0.8)
            return True
        # ⚠ 2026-12-16: 确认后弹「背包已满」= 本次未被放行(次数未扣) → 清包后重试
        if find(sc, "bag_full") is not None:
            log("⚠ 确认后弹「背包已满」(次数未扣) → 交回上层清背包后重试")
            return "bag_full"
        kit.nap(1.0)
    if not entered:
        log("点了闪击但没进局(对话框/卡页还在) → 本轮失败(留证, 不算完成)")
        sc.shot("flash_noenter")
        return False

    ok, rounds, revives = fight(sc, title_tpl, timeout)
    log(f"本轮闪击{'完成' if ok else '未完成'} (结算页 {rounds} 张 / 复活 {revives} 次)")
    return ok
