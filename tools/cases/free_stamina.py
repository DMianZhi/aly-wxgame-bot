#!/usr/bin/env python
"""用例: 免费体力（体力入口 → 弹窗 → 免费 → 广告 → 循环到次数耗尽）。

实测链路（2026-10-07）:
    - 跳过卡弹窗「是否使用PC端广告跳过卡」: 偶现，点「不使用」走真实广告
    - 广告在游戏窗口内全屏播放；**右上角「关闭」文字在播放中就已经在了**
      （2026-10-14 实测 _run/_adstart_*.png 文字层 0.86~0.98），点了即回体力弹窗
    - 「免费」按钮消失 = 点击被游戏接受(进入广告流程)；按钮重现 = 本轮完成

    ⚠ **广告全流程有两步旧代码都没有**（2026-10-14 真帧实测定的病根）:
      ① 广告页要**点「关闭」** —— 有的皮肤压根不显示「已获得奖励」(ad_rewarded)，
         而「关闭」**播放中就已经在**（_run/_adstart_10.png 文字层 0.98）→ 旧代码
         把 ad_rewarded 当唯一出口，傻等 55s 后判定失败、**从不点关闭**；
      ② 关掉广告页后还有一张「**恭喜获得**(扫荡卡×3)」结算页，必须**点「领取」**
         （_claimprobe_t0→t1 真帧验证: 点领取后 stamina_entry 0.973 回首页）。
      两步漏掉 → 收尾时既不是首页、也没有游戏返回键 → goto_home「找不到返回键，
      停手」→ **后面 2~5 号用例全报「找不到商城入口/不在首页」，一个广告连坐一整轮**。
      现在整段交给 kit.ad_flow（跳卡/关广告/领取三态；它另有「仅凭关闭」的 40s 兜底）。
    ⚠ 点「免费」后先等按钮消失(12s)确认点击生效
    ⚠ 弹窗已在场时不重复点入口(避免把弹窗点掉)；判「弹窗在场」必须用 POPUP_TH=0.95
      —— 默认 0.86 时首页右侧轮播区偶尔能让 stamina_close 配到 0.904（真弹窗 0.998）
    ⚠ 次数用尽特征: 弹窗开着但没有「免费」按钮 → 收尾关弹窗；或广告后弹窗直接被游戏收掉
      （免费额度 0 时实测如此）→ 立即收尾，不去点首页
    ⚠ 灰色「免费」按钮只匹配 0.73（<0.86）→ 天然满足「没有免费按钮」判据

用法:
    uv run python tools/cases/free_stamina.py [--max=4] [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402

MAX_ROUNDS = 4            # 每日免费次数上限
# 广告全链路超时（点「免费」→ 关闭 → 领取；广告 ≤35s）。
# ⚠ 2026-10-14 由 90 降到 60: ad_flow 已加「广告层消失即早退」(GONE_GRACE=8s),
#   次数用尽不再空转(实测曾白等 ~67s)；这里只当极端情况的保险。
AD_TIMEOUT = 60.0
# 弹窗在场判据阈值：真弹窗里 stamina_close=0.998（实测 2026-10-09），
# 但首页右侧轮播区偶尔能让它配到 0.904（≥默认 0.86）→ 会用默认阈值会误判
# 「弹窗已开」而跳过点入口、并在收尾时盲点首页。两边分得开，取 0.95。
POPUP_TH = 0.95
# 2026-10-10 美术轮换: 真弹窗上 stamina_close 实测掉到 0.905(位置不变) ——
# 与首页轮播假阳性 0.904 完全重叠, X 单模板再也分不开。
# 辅助判据 sweep_close(弹窗右上角同款 X, (750,415)): 弹窗两版实测 0.970/0.994, 首页 <0.90。
POPUP_TH_LOOSE = 0.88
POPUP_AUX_TH = 0.90
# 点体力入口的尝试次数 / 每次等弹窗的时间
# ⚠ 2026-12-14: 首页刚进场后第一次点击可能被吞（见 goto_popup 注释），补点一次兜住。
ENTRY_TRIES = 2
ENTRY_WAIT = 6.0
ENTRY_WAIT_RETRY = 4.0

PLAN = """[dry] 计划:
  首页 --(stamina_entry 体力入口)--> 体力购买弹窗(stamina_close)
  --> 点「免费」(stamina_free) --> [偶现跳卡弹窗 → 不使用(jump_no)]
  --> [kit.play_ad: 广告 → 点「关闭」→ 「恭喜获得」领取]
  --> 等「免费」重现 = 本轮完成；最多 4 轮
  ⚠ 「关闭」播放中就已经在（文字层 0.86~0.98）；「已获得奖励」部分皮肤不显示
     → 不能当唯一出口；关掉广告页后还有「恭喜获得」要**点领取**（2026-10-14 病根）
  ⚠ 次数用尽特征: 弹窗开着但没有「免费」按钮 → 关弹窗收尾
  ⚠ 2026-10-14: 广告层消失后 8s 内业务页没回 → 按次数用尽收尾(不再傻等超时)
  ⚠ 弹窗已在场则不重复点入口(否则会把弹窗点掉)"""


def popup_open(sc: kit.Screen) -> bool:
    """弹窗是否真在场：标题(最强) / X 主判据(0.95) / 美术轮换辅助判据(sweep_close ≥0.90)。

    ⭐ 2026-12-06 补标题判据: 广告层刚消失、弹窗还在淡入时 X 模板得分不到闸门
      → 旧判据认为「弹窗被游戏收掉」→ **既不关弹窗、也不认业务页已回**，
      弹窗留在首页盖住商城入口, 紧随其后的 free_sweep / free_gift 全挂
      (logs/sweep_20261206-150330.log)。标题条实测正样本 1.000 / 无弹窗帧 0.364。
    """
    if sc.find(kit.STAMINA_TITLE, th=kit.STAMINA_TITLE_TH) is not None:
        return True
    if sc.find("stamina_close", th=POPUP_TH) is not None:
        return True
    return sc.find("sweep_close", th=POPUP_AUX_TH) is not None


def _popup_x(sc: kit.Screen):
    """弹窗的关闭 X: 主模板(≥0.88, 美术轮换后真弹窗 0.905) → 通用 X(sweep_close)。"""
    x = sc.find("stamina_close", th=POPUP_TH_LOOSE)
    if x is not None:
        return x
    return sc.find("sweep_close", th=POPUP_AUX_TH)


def goto_popup(sc: kit.Screen, idx: int) -> bool:
    """确保体力弹窗开着；已在场则不再点入口。

    ⭐ 2026-12-14 补「点了没反应」的补点重试:
      logs/fs_20261214-081336.log —— 08:13:37 点中体力入口(score=0.977) 后
      弹窗 6s 内没出来, 留证帧(_fs_fs_fail_entry1.png) 仍是干净首页;
      同一帧离线复匹配仍是 (47,135)/0.981 → 不是模板或坐标问题。
      该用例紧跟 daily_start 之后 3 秒启动(窗口刚被改过尺寸), 而紧随其后的
      free_sweep 一切正常 → 判为「首页刚进场, 第一次点击被吞」。
      旧代码点一次就放弃, 当天免费体力整条报失败; 现在最多补点一次。
    ⚠ 补点前必须确认「弹窗还没开 且 仍在首页」: 否则可能点在弹窗内部(买到体力)
      或点在别的页面上。
    """
    if popup_open(sc):
        return True
    for attempt in range(1, ENTRY_TRIES + 1):
        entry = sc.find("stamina_entry")
        if entry is None:
            if popup_open(sc):          # 判据没读到但弹窗其实已开
                return True
            log(f"第{idx}轮: 找不到体力入口，放弃")
            return False
        what = ("体力入口(stamina_entry)" if attempt == 1
                else f"体力入口(第{attempt}次补点)")
        sc.click(entry, what)
        wait_s = ENTRY_WAIT if attempt == 1 else ENTRY_WAIT_RETRY
        deadline = kit.now() + wait_s
        while kit.now() < deadline:
            if popup_open(sc):
                return True
            # ⚠ 2026-12-16: 点体力入口后游戏会周期性弹「无尽限时小组赛」(无尽挑战赛自动弹窗),
            #   它把体力弹窗与首页标志整个盖住 → 旧代码走「画面已不在首页但读不到弹窗」
            #   直接放弃, 当天免费体力整条 code=1(logs/fs_20261216-083103.log,
            #   留证帧 _fs_fs_fail_entry1.png 就是该弹窗)。
            #   dismiss_group_popup 按当日状态点「立即参加」或 X(同一天不重复参加), 关掉再等。
            if kit.dismiss_group_popup(sc):
                log(f"第{idx}轮: 弹出「无尽挑战赛」自动弹窗 → 已处理，继续等体力弹窗")
                continue
            kit.nap(0.5)
        if sc.dry:
            break
        log(f"第{idx}轮: 点了体力入口没反应（第{attempt}次）")
        if attempt < ENTRY_TRIES and not kit.is_home(sc):
            # 已经离开首页 → 可能是弹窗淡入中/跳到别处, 别盲点第二次
            kit.nap(0.5)
            if popup_open(sc):
                return True
            log(f"第{idx}轮: 画面已不在首页但读不到弹窗 → 不再补点")
            break
    log(f"第{idx}轮: 弹窗没开出来")
    sc.shot(f"fs_fail_entry{idx}")
    return False


def close_popup(sc: kit.Screen) -> None:
    """收尾关弹窗(别把弹窗留给下一个用例)。

    ⚠ 必须先过 popup_open 这道门(强判据)再点 X: _popup_x 的松阈值 0.88 在首页
    轮播假阳性帧上也会命中(0.897) —— 直接点就复发了「盲点首页」老 bug(自检②锁的)。
    点了之后复查, 还开着就换另一个 X 再点(丢点击重试)。

    2026-12-06: 实现收敛到 kit.close_stamina_popup —— 判据换成标题条 stamina_title
    (正样本 1.000 / 无弹窗帧 0.364) + X 双阈值 + 标题偏移兜底, 并且带重试;
    只靠 X 模板时「弹窗淡入中」会漏判, 弹窗就会留在首页盖住商城入口。
    """
    # 2026-12-06: 收敛到 kit.close_stamina_popup（标题强判据 + X 重试 + 标题偏移兜底）。
    kit.close_stamina_popup(sc)


def one_round(sc: kit.Screen, idx: int) -> str:
    """跑一轮。返回 'ok' | 'exhausted'(次数已用完) | 'fail'(异常)。

    ⭐ 区分 exhausted 与 fail: 批量跑时「今天次数已用完」是**正常结束**，
      不该报成未达成（2026-10-14: 次数用尽被算成 code=1，看上去像用例坏了）。
    """
    log(f"== 第 {idx} 轮 ==")
    if not goto_popup(sc, idx):
        return "fail"
    log("弹窗已开")

    free = sc.find("stamina_free")
    if free is None:
        log("没有「免费」按钮(次数用尽?) → 收尾")
        close_popup(sc)
        return "exhausted"

    if sc.dry:
        log(f"[dry] 轮{idx}: 会点「免费」→ 广告 → 关闭/领取 → 等「免费」重现")
        return "ok"

    # 广告全链路（点「免费」→ 跳卡弹窗 → 关广告页 → 「恭喜获得」领取 → 回体力弹窗）
    #   2026-10-14 抽成公共封装 kit.play_ad：free_stamina / free_sweep 原先各写一套，
    #   都漏了「关闭」和「领取」两步（病根: 只等 ad_rewarded，部分广告皮肤压根不显示它）。
    res = kit.play_ad(sc, entry="stamina_free", page="stamina_free",
                      label="免费体力", timeout=AD_TIMEOUT)
    log(f"广告流程: {res}")
    if res == "ok":
        log("「免费」按钮重现，本轮完成 ✓")
        return "ok"
    # 次数用尽: 入口已不存在 或 弹窗被游戏自己收掉(play_ad 的 'gone' 也归到 no_entry)
    if res == "no_entry":
        # ⭐ 2026-12-14: 两种形态日志要分开（判据不变，免得把「广告没播完」误报成成功）:
        #   A) 广告层关掉后游戏直接回首页 —— 这一轮其实走完了（真跑实测体力 +50），
        #      只是弹窗没回来 → 仍按次数用尽收尾，但日志别说成「没有入口」。
        #   B) 弹窗还在、只是没有「免费」按钮 → 才是真的额度用完。
        if kit.is_home(sc):
            log("广告已关闭、游戏已回首页 → 本轮广告走完（奖励已到账），按次数用尽收尾")
        else:
            log("没有「免费」入口（次数用尽）→ 收尾")
        close_popup(sc)
        return "exhausted"
    # ⚠ 2026-12-06: 广告层刚消失时弹窗可能仍在淡入, 单帧读不到 → 等一拍再判,
    #   否则会把「弹窗马上要出来」误判成「被游戏收掉」, 弹窗留在首页连坐后续用例
    kit.nap(1.0)
    if not popup_open(sc) and kit.is_home(sc):
        log("弹窗已被游戏收掉（次数用尽）→ 收尾")
        close_popup(sc)
        return "exhausted"
    # 次数用尽(另一种形态, 2026-10-14 实测): 弹窗还在, 但「免费」已变灰
    #   —— 灰按钮只匹配 0.73(<0.86) → find 不到; 不判这里会掉进下面的 fail 分支报成用例坏了
    if popup_open(sc) and sc.find("stamina_free") is None:
        log("弹窗在但「免费」按钮已灰（次数用尽）→ 收尾")
        close_popup(sc)
        return "exhausted"
    log(f"广告流程异常({res}) → 收尾")
    kit.close_ad_page(sc)                    # 兜底: 广告页/结算页先清掉, 否则 goto_home 会停手
    close_popup(sc)
    sc.shot(f"fs_timeout{idx}")
    return "fail"


def run(sc: kit.Screen, args: kit.Args) -> bool:
    rounds = min(max(1, args.max or 1), MAX_ROUNDS)
    if sc.dry:
        entry = sc.find("stamina_entry")
        log(f"[dry] 计划: 体力入口({'已找到' if entry else '当前页未找到'}) → 免费 → "
            f"[跳卡弹窗/广告] → 等「免费」重现 × 最多 {rounds} 轮（上限 {MAX_ROUNDS}）")
        return True

    ok = 0
    exhausted = False
    for i in range(1, rounds + 1):
        r = one_round(sc, i)
        if r == "ok":
            ok += 1
            kit.nap(1.2)                          # 领取动画缓冲
        elif r == "exhausted":
            log("今日免费次数已用完 → 正常结束")
            exhausted = True
            break
        else:
            break                                 # 异常 → 停
    kit.close_ad_page(sc)   # ⚠ 广告页必须先关: 否则 goto_home 找不到返回键、直接停手
                            #   （2026-10-14 实测: 一个广告连坐后面 4 个用例）
    kit.nap(0.8)        # ⚠ 2026-12-06: 最后一轮若广告刚结束, 弹窗可能还在淡入 → 先等一拍
    close_popup(sc)     # ⚠ 没打满额度就退出时弹窗还开着(2026-10-10: 不压暗、stage_btn 满血,
                        #   is_home 照样判 True → 后续用例的商城入口全被盖住)
    if popup_open(sc):  # 还开着 = 丢了点击 → 再关一次(kit 内部有重试)
        close_popup(sc)
    log(f"完成: 成功 {ok} 轮" + ("（次数已用尽）" if exhausted else ""))
    return ok > 0 or exhausted      # 次数已用尽 = 正常结束, 不算未达成


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "free_stamina", "免费体力（最多 4 轮）", run,
        plan=PLAN, prefix="fs_", lock_ttl=600,
        default_max=4,     # 4 次/日全领(2026-10-11 批量实测: 旧默认 1 只领 1 次剩 3 次)
    ))
