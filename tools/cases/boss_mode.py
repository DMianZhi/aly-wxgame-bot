#!/usr/bin/env python
"""用例: BOSS 闪击（四站轮转，每站 3 次/轮，阵亡钻石复活）。

    链路:
    首页 --(stage_btn 闯关模式)--> 关卡页 --(stage_boss)--> BOSS 列表
    --> 选空间站(boss_stn_*) --> 站内点「出击」(boss_flash/boss_flash_v2)
        → 确认弹窗(boss_confirm_ok；旧版先出橙「闪击」对话框 boss_flash_go)

    ⚠ 每站闪击 3 次是**游戏默认次数**(对话框里就是 3，不用传)→ 「2 站 × 3 次 = 6 次/天」
      默认只跑「战机 + 装甲」两站(日常够用)；副武器/僚机用 --station 显式指名再跑。
    --> 钻石确认(boss_confirm_ok) --> 局内: 每 5.2s 点一次右下角技能 → 阵亡复活(钻石20)
        → 装备UP选择(取默认) → 结算页继续，直到回到站内页/列表页

    ⚠ 「今日可攻打次数已耗尽」提示弹窗可叠在任意页面上 → 判层时 prompt 必须最优先
    ⚠ 「装备UP」键在列表页会误命中仓库键(0.866) → 站内页判定把阈值抬到 0.92
    ⚠ 装备UP弹窗的绿「确认」与钻石确认弹窗的绿「确认」长得很像(0.898) → 用标题
      boss_equipup_title 判层；钻石确认键阈值抬到 0.90
    ⚠ 战斗间隙会短暂回站内页 → 连续 3 次(~6s)仍停留才算闪击真正打完
    ⚠ 技能要每 5.2s 点一次(不是进局点一下): 进局先过「资源加载中」页，那一下是空点
    ⚠ 站内页判定里「闪击键消失」= 次数用尽，用站内独有的「装备UP」键兑现(而非当成失败)
    ⚠ 2026-11-09 站内按钮换皮：橙键文字「闪击」→「出击 ⚡x1」(815x1507 实帧,
      logs/bossmode_20261109-081134.log 两站全「站内找不到闪击按钮」误判次数用尽)。
      新裁 templates/boss_flash_v2.png(只含「出击」两字, 不含 ⚡/次数) —— 颜色变体
      任一份命中即可, 旧模板保留兼容(超限挑战页仍是另一套 hyper_start, 不冲突)。
      同一版本还把确认弹窗**前移**了: 点「出击」直接弹「是否使用 ⚡x1 进入战斗?」
      (绿确认 0.911 / 蓝取消)，不再先出橙「闪击」对话框 → one_station 现在把
      boss_confirm_ok 也当作“已弹窗”的判据(旧版两段式仍保留)。

用法:
    uv run python tools/cases/boss_mode.py [--station 战机,装甲|cygnus,andro|all] [--dry]

    默认 = 战机 + 装甲(6 次/天)；--station 逗号分隔，key 或中文名都行，
    all / default 为便捷值。副武器/僚机留给以后按需跑。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import battle, kit  # noqa: E402
from wb.kit import log  # noqa: E402

TH = 0.85
FIGHT_TIMEOUT = 480         # 单站(闪击3次)最长等待: 每轮 40~80s + 加载缓冲(自检会改小)
STATION_WAIT = 1.7          # 点空间站后等进站（2026-10-17: 3.0→1.7，判层会复查）
# ⭐ 2026-12-25 点「BOSS模式」后列表页有淡入动画：1.7s 单帧判页撞在半透明中途 →
#   page()=unknown → 整站放弃（logs/bossmode_20261225-093019.log 战机站，留证帧上
#   铭牌最高 boss_stn_pegasus 0.609、同画面 1s 后装甲站就判出 bosslist）。
#   现在点完 BOSS模式 先等列表页出现，再进主循环判页。
LIST_WAIT = 6.0            # 点「BOSS模式」后等列表页出现（淡入/加载）
LIST_PROBE = 0.8           # 等列表页时的复查间隔
UNKNOWN_RETRY = 3          # 判出 unknown 时额外复查几次（转场/淡入/加载中途）
UNKNOWN_RETRY_WAIT = 1.2   # 每次复查间隔
STATIONS = {
    "pegasus": ("boss_stn_pegasus", "战机"),
    "drago":   ("boss_stn_drago",   "装甲"),
    "cygnus":  ("boss_stn_cygnus",  "副武器"),
    "andro":   ("boss_stn_andro",   "僚机"),
}
# 每天默认只跑这两站(每站 3 次 → 共 6 次/天)；副武器/僚机用 --station 显式指名。
DEFAULT_STATIONS = ("pegasus", "drago")
# 中文名/便捷值 → key
_STATION_ALIAS = {name: key for key, (_, name) in STATIONS.items()}
BOSS_LIST_MARKS = ("boss_stn_pegasus", "boss_stn_drago", "boss_hyper")


def parse_stations(raw: str | None) -> list[str]:
    """解析 --station: 逗号/顿号/空格分隔，支持 key 与中文名；空/ default → 默认两站。

    例: --station cygnus,andro / --station 副武器,僚机 / --station all
    """
    txt = (raw or "").strip()
    if not txt or txt.lower() in ("default", "默认"):
        return list(DEFAULT_STATIONS)
    if txt.lower() in ("all", "*", "全部"):
        return list(STATIONS)
    keys: list[str] = []
    bad: list[str] = []
    for tok in txt.replace("，", ",").replace("、", ",").replace(" ", ",").split(","):
        tok = tok.strip()
        if not tok:
            continue
        k = tok if tok in STATIONS else _STATION_ALIAS.get(tok)
        if k is None or k in keys:
            if k is None:
                bad.append(tok)
            continue
        keys.append(k)
    if bad:
        raise SystemExit(
            f"未知 --station {bad[0]}（可选: {', '.join(STATIONS)} / 中文名 "
            f"{'/'.join(_STATION_ALIAS)} / all / default）")
    return keys or list(DEFAULT_STATIONS)

PLAN = """[dry] 计划:
  首页 --(stage_btn 闯关模式)--> 关卡页 --(stage_boss)--> BOSS 列表
  --> 选空间站(默认 战机+装甲 两站 = 6 次/天；--station 可指名 副武器/僚机 或 all)
  --> 站内「出击」(boss_flash/v2) --> 确认弹窗(boss_confirm_ok；旧版先出 boss_flash_go)
  --> 钻石确认(boss_confirm_ok) --> 局内
  --> 每 5.2s 点一次右下角技能(battle_skill / 坐标兜底 740,1300) → 阵亡复活(钻石20)
      → 装备UP选择(boss_equipup_title → 默认项确认) → 结算页继续(boss_result_next)
  --> 回到站内页(连续 3 次停留才算打完) / 列表页
  次数用尽: 「今日可攻打次数已耗尽」提示(叠在任意页) → 确认关闭 → 跳过本站
  收尾: 本站完成即下一站，全部完成回首页"""


def _find(sc: kit.Screen, name: str, th: float = TH):
    """模板缺失时返回 None(不炸)，便于逐步补模板。"""
    try:
        return sc.find(name, th)
    except FileNotFoundError:
        return None


def on_boss_list(sc: kit.Screen) -> bool:
    return any(_find(sc, m) is not None for m in BOSS_LIST_MARKS)


def wait_boss_list(sc: kit.Screen, timeout: float = LIST_WAIT) -> bool:
    """多帧等 BOSS 列表页出现（淡入/加载中途铭牌只有 0.6 分，单帧判会判成 unknown）。"""
    end = kit.time.time() + timeout
    while True:
        if on_boss_list(sc):
            return True
        if sc.dry or kit.time.time() >= end:
            return False
        kit.nap(LIST_PROBE)


def wait_station(sc: kit.Screen, tpl: str, timeout: float = LIST_WAIT):
    """多帧等某空间站铭牌浮现。

    ⭐ 2026-12-25 战机站: 列表页「超限模式」键(活动期)先浮现、铭牌后浮现 —— 实测同一帧上
    boss_hyper 0.993 而 boss_stn_pegasus 只有 0.609(<0.85)，page() 判 bosslist 却找不到目标站,
    旧版当场「列表页找不到××空间站」放弃整站(留证 _bossmode_nostation_*)。铭牌浮上来再判。
    """
    end = kit.time.time() + timeout
    while True:
        hit = _find(sc, tpl)
        if hit is not None:
            return hit
        if sc.dry or kit.time.time() >= end:
            return None
        kit.nap(LIST_PROBE)


def on_station(sc: kit.Screen) -> bool:
    """站内挑战页: 有「闪击/出击」键；或次数用尽时闪击键消失，用站内独有的「装备UP」键兑现。

    ⚠ 2026-11-09 起站内橙键文字是「出击」(boss_flash_v2)，旧模板仍是「闪击」。

    「装备UP」键在列表页会误命中仓库键(0.866)，所以阈值抬到 0.92。
    """
    if _find(sc, "boss_flash") is not None:
        return True
    return _find(sc, "boss_equipup_btn", 0.92) is not None


def page(sc: kit.Screen) -> str:
    """当前页面: prompt(模态提示) / bosslist / station / stage / home / unknown。

    prompt 优先: 提示弹窗可叠在任何页面上(列表页/站内页都见过)，模态优先处理。
    先判列表页再判站内页: 列表页有空间站铭牌(boss_stn_*)，站内页没有，两者互斥。
    """
    if _find(sc, "boss_noattempts", 0.92) is not None:
        return "prompt"
    if on_boss_list(sc):
        return "bosslist"
    if on_station(sc):
        return "station"
    if _find(sc, "stage_boss") is not None:
        return "stage"
    if _find(sc, "stage_btn") is not None:
        return "home"
    return "unknown"


def goto_station(sc: kit.Screen, key: str) -> bool:
    """从任意状态导航到目标空间站页(首页/关卡页/列表页/已在别站都能兜回来)。"""
    tpl, name = STATIONS[key]
    for _ in range(5):
        p = page(sc)
        log(f"当前页面: {p}")
        if p == "prompt":                        # 次数耗尽提示(含上次残留) → 关掉
            ok = _find(sc, "boss_confirm_ok", 0.80)   # 弹窗已在=确认键必是它，阈值可放宽
            if ok is None:                             # 弹窗淡入淡出中，再观察一轮
                log("提示弹窗上没看到确认键(可能在淡出)，继续观察")
                kit.nap(0.8)
                continue
            sc.click(ok, "确认(关掉提示弹窗)")
            if sc.dry:
                break
            kit.nap(1.1)
        elif p == "station":                       # 已在某站内 → 先返回列表再选目标站
            back = _find(sc, "boss_back")
            if back is None or back[0] < 0.6 * sc.w:
                log("站内找不到「返回」键")
                return False
            sc.click(back, "返回(BOSS列表)")
            if sc.dry:
                break
            kit.nap(1.4)
        elif p == "bosslist":
            st = _find(sc, tpl)
            if st is None:                       # 铭牌可能还在淡入 → 等它浮现
                st = wait_station(sc, tpl)
            if st is None:
                log(f"列表页找不到「{name}」空间站")
                sc.shot(f"nostation_{key}")
                return False
            sc.click(st, f"{name}空间站")
            if sc.dry:
                break
            kit.nap(STATION_WAIT)
            if on_station(sc):
                return True
            log("点了空间站但未进入站内页")
        elif p == "stage":
            sb = _find(sc, "stage_boss")
            if sb is None:
                log("关卡页找不到 BOSS 模式入口")
                return False
            sc.click(sb, "BOSS模式(stage_boss)")
            if not sc.dry:
                if wait_boss_list(sc):
                    log("已进入 BOSS 列表页")
                else:
                    log(f"点「BOSS模式」后 {LIST_WAIT:.1f}s 未见列表页 → 复查判页")
        elif p == "home":
            btn = _find(sc, "stage_btn")
            if btn is None:
                log("首页找不到「闯关模式」入口")
                return False
            sc.click(btn, "闯关模式(stage_btn)")
            kit.nap(1.4)
        else:
            # 2026-12-02 (logs/bossmode_20261202-093412.log): 跨夜后回首页游戏会
            #   自动弹出「无尽限时小组赛」结算页（无返回键、非首页，page()=unknown），
            #   旧分支直接放弃，战机/装甲两站全未完成 code=1。收尾 goto_home 本来就会
            #   点「领取奖励」自愈(claim_group_rank)，把同样的自愈前移到入口判层。
            if kit.claim_group_rank(sc):
                log("检出小组赛结算页，点「领取奖励」离开后重判")
                kit.nap(1.1)
                continue
            if kit.dismiss_group_popup(sc):
                log("检出首页活动弹窗，关掉后重判")
                continue
            # ⭐ 2026-12-25 战机站: 点 BOSS模式 后列表页铭牌还在淡入 → page()=unknown →
            #   整站直接放弃(同画面 1s 后就能判出 bosslist)。unknown 不立刻收手: 多探几帧。
            nxt = "unknown"
            for _ in range(UNKNOWN_RETRY):
                kit.nap(UNKNOWN_RETRY_WAIT)
                nxt = page(sc)
                if nxt != "unknown":
                    break
            if nxt != "unknown":
                log(f"复查为 {nxt} → 按真实页面重走")
                continue
            log("未知页面(非首页/关卡页/BOSS列表/站内)，请人工确认")
            sc.shot(f"unknown_{key}")
            return False
        if sc.dry:                 # dry 不真点击，页面不会变，看一步就够
            log("[dry] 计划: 闯关模式 → BOSS模式 → 空间站 → 闪击 → 对话框确认 → 钻石确认"
                " → 局内每 5.2s 点技能 → 阵亡复活 → 装备UP → 结算继续")
            break
    return False


def fight(sc: kit.Screen) -> tuple[bool, int, int]:
    """局内(逻辑见 wb.battle.fight): 点技能 → 阵亡复活 → 装备UP → 结算继续。

    退出条件 —— BOSS 列表页=确认无疑(1 次即收工)；站内页要连续 3 次(~6s)仍停留
    才算打完(战斗间隙会短暂回站内页)。
    """
    def out_of_battle(s: kit.Screen) -> int:
        if on_boss_list(s):
            return 1                            # 列表页 = 真的收工了
        if on_station(s):
            return 3                            # 站内页可能是战斗间隙，需连续 3 次
        return 0

    return battle.fight(sc, out_of_battle, timeout=FIGHT_TIMEOUT, label="本轮闪击")


def one_station(sc: kit.Screen, key: str) -> bool | str:
    """一站闪击。被「背包已满」拦住时返回 "bag_full"（交给 run 清包后重试）。"""
    tpl, name = STATIONS[key]
    log(f"===== {name}空间站 ({tpl}) =====")
    # 上一条用例留下的「背包已满」会盖住整页 → 先清掉再判层
    if kit.clear_bag_if_full(sc):
        log("开场清掉上一条遗留的「背包已满」→ 重新导航")
    if not goto_station(sc, key):
        return False

    fl = _find(sc, "boss_flash")
    if fl is None:
        log(f"站内找不到「出击/闪击」按钮 → {name} 今日次数可能已用尽，跳过")
        sc.shot(f"noflash_{key}")
        return False
    sc.click(fl, "出击(打开确认弹窗)")
    if sc.dry:
        return False

    # 点「出击」后有三种路（2026-11-09 起确认弹窗前移）:
    #   ① 新版: 直接弹「是否使用 ⚡x1 进入战斗?」绿确认 (boss_confirm_ok)
    #   ② 旧版: 橙「闪击」对话框 (boss_flash_go) → 再出钻石确认
    #   ③ 次数用尽: 「今日可攻打次数已耗尽」提示 (boss_noattempts)
    go = na = confirm = None
    deadline = kit.time.time() + 15
    while kit.time.time() < deadline:
        st = sc.look("boss_flash_go", "boss_noattempts")
        go, na = st["boss_flash_go"], st["boss_noattempts"]
        confirm = _find(sc, "boss_confirm_ok", 0.90)   # 0.90 排除装备UP弹窗那个绿键(0.898)
        if go is not None or na is not None or confirm is not None:
            break
        # ⚠ 2026-12-16: 背包已满(50x/500)时点「出击」弹的是「背包已满」拦截层,
        #   闪击/确认弹窗永不来 → 旧版干等 15s 后误报「未出现闪击/确认对话框」,
        #   战机+装甲两站全挂(logs/bossmode_20261216-091154.log)。
        if _find(sc, "bag_full") is not None:
            log(f"{name}: ⚠ 「背包已满」拦截了闪击弹窗 → 清背包后重试本站")
            sc.shot(f"bagfull_{key}")
            return "bag_full"
        kit.nap(1.0)
    if na is not None:
        ok = _find(sc, "boss_confirm_ok", 0.90)
        log(f"{name}: 「今日可攻打次数已耗尽」→ 关掉提示，跳过本站")
        if ok is not None:
            sc.click(ok, "确认(次数耗尽提示)")
            kit.nap(1.1)
        return False
    if go is None and confirm is None:
        log("未出现闪击/确认对话框，放弃本站")
        sc.shot(f"nodialog_{key}")
        return False
    # 留证: 对话框里的消耗/次数 —— 事后可回看截图核对场次
    sc.shot(f"flash_dialog_{key}")
    if go is not None:                          # 旧版两段式: 先点橙「闪击」，再等钻石确认
        log(f"{name}: 旧版「闪击」对话框 → 点确认，等钻石确认")
        sc.click(go, "闪击(确认，次数=游戏默认)")
        kit.nap(1.4)
        confirm = _find(sc, "boss_confirm_ok", 0.90)

    if confirm is not None:
        log(f"确认弹窗「是否使用 ⚡x1 进入战斗?」→ 确认 {confirm}")
        sc.click(confirm, "确认(进入战斗)")
        kit.nap(1.7)
    else:
        log("未出现确认弹窗(可能免费/次数已含)")

    # 保险: 确认后应离开站内页进入战斗，否则多半是次数已用尽
    t0 = kit.time.time()
    started = False
    while kit.time.time() - t0 < 20:
        if _find(sc, "boss_flash") is None:
            started = True
            break
        # 确认后弹「背包已满」= 本次未被放行(次数未扣) → 清包后重试本站
        if _find(sc, "bag_full") is not None:
            log(f"{name}: ⚠ 确认后弹「背包已满」(次数未扣) → 清背包后重试本站")
            sc.shot(f"bagfull_{key}")
            return "bag_full"
        kit.nap(0.8)
    if not started:
        log(f"{name}: 确认后仍在站内页 → 判定未进入战斗(次数已用尽?)，跳过")
        sc.shot(f"nostart_{key}")
        return False

    ok2, rounds, revives = fight(sc)
    log(f"{name}: {'完成' if ok2 else '未完成'} (结算页 {rounds} 张 / 复活 {revives} 次)")
    return ok2


def run(sc: kit.Screen, args: kit.Args) -> bool:
    keys = parse_stations(args.extra.get("station"))
    log(f"本次站点({len(keys)}): " + "、".join(STATIONS[k][1] for k in keys)
        + f" → 最多 {len(keys) * 3} 次闪击")

    if sc.dry:
        p = page(sc)
        log(f"当前页面 {p}")
        for k in keys:
            tpl, name = STATIONS[k]
            hit = _find(sc, tpl)
            log(f"[dry] {name}空间站({tpl}): "
                + (f"命中 {hit[:2]} score={hit[2]:.3f} → 会点它" if hit
                   else "未命中(需先导航到 BOSS 列表)"))
        log("[dry] 计划输出完毕(未点击)")
        return True

    ok: dict[str, bool] = {}
    for k in keys:
        r = one_station(sc, k)
        if r == "bag_full":
            # 背包满 = 根本没打(次数未扣) → 清包后同站重试一次
            if not kit.clear_bag_if_full(sc):
                log(f"{STATIONS[k][1]}: 背包清理未成功 → 跳过本站(留证)")
                sc.shot(f"bagclear_{k}")
                ok[k] = False
                continue
            log("背包已清 → 重新导航重试本站")
            kit.nap(1.0)
            r = one_station(sc, k)
        ok[k] = bool(r)
        kit.nap(1.1)
    log("汇总: " + ", ".join(f"{STATIONS[k][1]}={'完成' if v else '未完成'}" for k, v in ok.items()))
    return all(ok.values())


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "boss_mode", "BOSS 闪击（四站轮转，每站 3 次/轮）", run,
        plan=PLAN, prefix="bossmode_", lock_ttl=3600, th=TH,
        extra_kv=("--station",),
    ))
