#!/usr/bin/env python
"""离线自检: 广告全链路（入口→关闭→领取）+ 收尾自愈（2026-10-14 病根回归）。

病根（真跑实测，用户口径 + 留证帧双证）:
    微信广告**每次换背景图**，而「已获得奖励」在**部分皮肤上压根不出现**。
    free_stamina 旧逻辑把它当唯一出口 → 傻等 55s、判定失败、**从不点「关闭」**
    → 卡在广告页（既不是首页、也没有游戏返回键）→ goto_home「找不到返回键，停手」
    → **后面 2~5 号用例全报「找不到商城入口/不在首页」，一个广告连坐一整轮**。

关键事实（真帧实测）:
    * 「关闭」文字**播放中就已经在**（_run/_adstart_10.png: ad_close=0.98），
      变的只是背景图 → 文字层匹配（TEXT_MATCH 0.86）跨皮肤可用 → 应当以它为准。
    * 「已获得奖励」只在播完后出现、且**有的皮肤不显示** → 只能当「提前知道播完」
      的加分项（_adstart_10 播放中 = None / _ad_state 播完 = 0.9137）。

覆盖:
    ① 广告播完页   → close_ad_page 点「关闭」(且点击落在顶部浮层)
    ② 播放中页     → 同样能关（「关闭」一直都在）且**只点浮层**、不碰广告内容
    ③ 首页帧       → **零点击**（安全属性: 不能把首页元素误当广告）
    ④ goto_home 遇广告页 → 先关广告页、再回首页（防「连坐一整轮」的回归）
    ⑤ 纯广告页     → 必须点「关闭」而不是直接「停手」（旧行为就是停手）
    ⑥ 「恭喜获得」结算页 → 点「领取」（漏了这步同样卡死: 该页没返回键）
    ⑦ goto_home 遇结算页 → 先领取、再回首页
    ⑧ play_ad 全链路（通用入口） → 点入口 → 广告 → 点关闭 → 领取 → 回业务页
    ⑨ 入口不存在     → 'no_entry' 且零点击（次数用尽时不乱点）
    ⑩ 点了入口没广告 → 'no_ad' fail fast（不白等到超时）
    ⑪ 广告未满点关闭 → 「暂未获得奖励」确认框 → 点「放弃」退出（不再死点关闭键）
    ⑫ goto_home 遇「无尽限时小组赛」结算页 → 点页底「领取奖励」再回首页
       （该页没有任何返回键；不点就空转 57s 后停手 → act/rw/cr 三连 code=1）
       并验证两跳链路: 领取奖励 → 「恭喜获得」页再领取 → 首页

夹具（真帧；缺了 → SKIP）:
    _diag_explore_stuck.png    2026-10-15 真帧：广告页 + 「暂未获得奖励/是否继续观看视频」
                               确认框（free_explore 卡死现场）
    _fs_fs_timeout2.png        2026-10-14 真跑留证（广告播完待关闭, 833x1515）
    _run/_adstart_10.png       2026-10-11 实跑广告播放中帧（818x1507）
    _run/_ad_state.png         2026-10-11 实跑广告播完帧（另一皮肤）
    _csstest_pill_ok_home.png  首页真帧（非广告页）
    _adclaim_get.png         「恭喜获得(扫荡卡×3)」结算页（2026-10-14 真帧，
                             关掉广告页后就会出现；点「领取」后 stamina_entry 0.973 回首页）

用法:
    uv run python tools/selftest/ad_close_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit, selftest_kit as st  # noqa: E402

AD_DONE = "_fs_fs_timeout2.png"        # 广告播完待关闭（今日真跑留证）
AD_PLAY = "_run/_adstart_10.png"       # 广告播放中（当日皮肤）
AD_DONE2 = "_run/_ad_state.png"        # 广告播完（旧皮肤）
HOME = "_csstest_pill_ok_home.png"     # 首页（非广告）
AD_CLAIM = "_adclaim_get.png"          # 「恭喜获得」结算页（广告页关掉之后的下一层）
AD_GIVEUP_F = "_diag_explore_stuck.png"  # 广告页 + 「暂未获得奖励」确认框（2026-10-15 真帧）
GRP_RANK = "_grp_rank_page.png"       # 「无尽限时小组赛」结算排行页（2026-10-28 三连挂现场）
AD_TRYPLAY = "_ad_tryplay_end.png"    # 2026-11-04 新皮肤「试玩已结束/前往继续体验」橙底页
AD_NATIVE = "_ad_native_end.png"      # 2026-12-23 同款「试玩已结束」但**原生落地页**大号胶囊
AD_BENBEN = "_fs_fs_timeout4.png"
AD_WXSHOP = "_ad_wxshop_playing.png"
AD_WXSHOP_DONE = "_ad_wxshop_done.png"   # 2026-12-14 同皮肤「已获得奖励」到账页（深色药丸小字）
# ⚠ 2026-12-23 换成独立夹具名: 旧名字 `_act_act_no_panel.png` 是**运行留证**，
#   今天 08:41 act 用例被广告页卡住时把它覆盖成了广告页帧 → 本场景在 shots/ 里拿到的
#   已不是「收益衰减框」，基线跑红（goto_home 零点击卡住）其实是夹具漂移，不是用例错。
#   夹具一律用不会被实跑覆盖的名字（docs/developing.md「留证命名」）。
LOWCAP = "_lowcap_cancel.png"          # 无尽闪击后「本次挑战只能获得 N 挑战币 → 取消/继续」框
FLOAT_Y = 260                          # 顶部广告浮层下界（真实浮层在基准 y≈100~170）


def _all_in_float(rp) -> tuple[bool, str]:
    """所有点击都落在顶部浮层（y 小）—— 保证不会点到广告正文（「立即体验」）。"""
    bad = [(x, y) for x, y, _ in rp.events if y > FLOAT_Y]
    return (not bad), f"浮层点击={len(rp.events) - len(bad)} 越界={bad[:3]}"


def scene_close_done(rp):
    """① 广告播完页 → 点「关闭」。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    got = kit.close_ad_page(sc, settle=0.0)
    lay, note = _all_in_float(rp)
    ok = got and len(rp.events) == 1 and lay
    return ok, f"close_ad_page={got} 事件={rp.events} {note}"


def scene_close_done2(rp):
    """①b 另一皮肤的播完页 → 也要能关（跨皮肤）。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    got = kit.close_ad_page(sc, settle=0.0)
    lay, note = _all_in_float(rp)
    ok = got and len(rp.events) == 1 and lay
    return ok, f"close_ad_page={got} {note}（另一皮肤）"


def scene_close_playing(rp):
    """② 播放中页 → 也必须能关，且只点浮层（不碰广告内容）。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    got = kit.close_ad_page(sc, settle=0.0)
    lay, note = _all_in_float(rp)
    ok = got and len(rp.events) == 1 and lay
    return ok, f"close_ad_page={got} 事件={rp.events} {note}（「关闭」播放中就在）"


def scene_home_noop(rp):
    """③ 首页帧 → 零点击（不能把首页元素误当广告关）。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    got = kit.close_ad_page(sc, settle=0.0)
    ok = (not got) and len(rp.events) == 0
    return ok, f"close_ad_page={got} 点击={len(rp.events)}（期望 False / 0 次）"


def scene_goto_home_recovers(rp):
    """④ goto_home 遇广告页: 先关广告页、再回首页（不是「停手」）。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    ok = kit.goto_home(sc)
    lay, note = _all_in_float(rp)
    good = ok and len(rp.events) >= 1 and lay
    return good, f"goto_home={ok} 点击={len(rp.events)} {note}（期望 True 且先关广告页）"


def scene_goto_home_lowcap(rp):
    """⑮ 收益衰减提示框 → goto_home 点「取消」清障（2026-12-08 act/rw/cr 四连挂）。

    病根: 无尽第 2 次闪击弹「本次挑战只能获得 N 挑战币，是否继续挑战?」，该框没有右上 X，
      只有「取消/继续」；旧清障把同屏的闪击面板 X 当体力弹窗 X，连点 200 次无效 →
      框一直留在屏上，紧随的活跃度/奖励领取/社区奖励三条全被压暗挡住。
    """
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    ok = kit.goto_home(sc)
    ev = rp.events
    good = ok and len(ev) >= 1 and abs(ev[0][0] - 263) <= 40 and abs(ev[0][1] - 906) <= 40
    return good, f"goto_home={ok} 事件={ev}（期望首击≈(263,906)「取消」后回首页）"


def scene_goto_home_not_stuck(rp):
    """⑤ 一直停在广告页 → 必须点「关闭」，而不是直接「找不到返回键，停手」。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    ok = kit.goto_home(sc)
    lay, note = _all_in_float(rp)
    good = (not ok) and len(rp.events) >= 1 and lay
    return good, f"goto_home={ok}(期望 False: 广告页永远回不去) 点击={len(rp.events)} {note}"


def scene_claim_settle(rp):
    """⑥「恭喜获得」结算页 → 点「领取」（不领也是死路: 该页无返回键）。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    got = kit.claim_if_present(sc)
    ok = got and len(rp.events) == 1
    return ok, f"claim_if_present={got} 事件={rp.events}"


def scene_goto_home_claim(rp):
    """⑦ goto_home 遇结算页 → 先领取、再回首页（旧行为: 直接停手）。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    ok = kit.goto_home(sc)
    good = ok and len(rp.events) >= 1
    return good, f"goto_home={ok} 点击={len(rp.events)}（期望 True 且先点领取）"


def scene_play_ad_ok(rp):
    """⑧ play_ad 全链路: 点入口 → 广告 → 点「关闭」→ 领取 → 回业务页。

    序列: 广告页 →(点入口) 恭喜获得页 →(点领取) 首页。
    """
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    res = kit.play_ad(sc, page="stage_btn", pos=(700, 1200), label="测试", timeout=20.0)
    ok = res == "ok" and len(rp.events) >= 2
    return ok, f"res={res} 事件={rp.events}（期望 ok 且至少点入口+领取两次）"


def scene_play_ad_no_entry(rp):
    """⑨ 入口不存在 → 'no_entry' 且零点击（次数用尽时不能乱点）。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    res = kit.play_ad(sc, page="stage_btn", entry="stamina_free")
    ok = res == "no_entry" and len(rp.events) == 0
    return ok, f"res={res} 点击={len(rp.events)}（期望 no_entry / 0 次）"


def scene_play_ad_no_ad(rp):
    """⑩ 点了入口但既无广告层、业务页也没动 → 'no_ad'（fail fast, 不白等超时）。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    res = kit.play_ad(sc, page="stage_btn", pos=(700, 1200), label="测试",
                      timeout=20.0, appear=2.0)
    ok = res == "no_ad" and len(rp.events) == 1
    return ok, f"res={res} 点击={len(rp.events)}（期望 no_ad / 1 次入口点击）"


def scene_giveup_dialog(rp):
    """⑪ 广告未满就点关闭 → 「暂未获得奖励」确认框 → 必须点「放弃」退出。

    ⭐ 2026-10-15 现场: goto_home 在广告页上连点右上「关闭」13 次全无效
      （确认框盖着）→ 卡死 83.8s。修复后应只点一下左格「放弃」。
    """
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    done = kit.close_ad_page(sc)
    clicks = list(rp.real_clicks)
    near = [(x, y) for x, y in clicks if abs(x - 299) <= 15 and abs(y - 871) <= 15]
    return (done is True) and len(clicks) == 1 and len(near) == 1, \
        f"close_ad_page={done}（期望 True）点击={clicks}（期望仅「放弃」@≈(299,871)）"


def scene_goto_home_group_rank(rp):
    """⑫ goto_home 遇「无尽限时小组赛」结算页 → 点「领取奖励」再回首页。

    ⭐ 2026-10-28 现场: 无尽模式收尾回首页后游戏自动弹出本页，而该页**没有任何返回键**
      （stage_btn 0.378 / ral_back 0.667 / nav_home 0.513 / grp_x 0.797<0.93）
      → 旧行为是空转 5 轮(~57s)后「找不到返回键，停手」→ 游戏留在该页
      → **act/rw/cr 三连 code=1**。修复后应点页底「领取奖励」→ 回首页。
    """
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    ok = kit.goto_home(sc)
    good = ok and len(rp.events) >= 1
    return good, f"goto_home={ok} 点击={len(rp.events)}（期望 True 且先点「领取奖励」）"


def scene_close_tryplay(rp):
    """①c 「试玩已结束」新皮肤 → 也能点「关闭」（2026-11-04 换皮回归）。

    当日病根: 这套橙底皮肤的 ad_close 颜色变体只有 0.556、文字变体 0.720，
    ad_rewarded 同理（0.41 / 0.713）→ 整套广告判据全灭 → close_ad_page 拿不到出口
    → 广告页永远关不掉（而它既不是首页也没游戏返回键）。
    现由 ad_close_v5（颜色）+ ad_rewarded_txt_v3（字形）覆盖；另加与皮肤无关的 35s
    固定位盲点兜底（⑭）。「关闭」的字形变体特意**不裁**: 与播放中那串「🔊|关闭」
    字形同构，播放帧 0.863 ≥ 0.86 闸门 → 会「没看完就关」白丢奖励。
    """
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    got = kit.close_ad_page(sc, settle=0.0)
    lay, note = _all_in_float(rp)
    ok = got and len(rp.events) == 1 and lay
    return ok, f"close_ad_page={got} 事件={rp.events} {note}（新皮肤）"


def scene_close_native(rp):
    """①h 「试玩已结束」原生落地页（大号胶囊）→ 点「关闭」（2026-12-23 回归）。

    当日病根：顶部胶囊 128x76（旧皮肤 105x66）、底色更淡，ad_close 七个变体最高 0.701、
    ad_rewarded 最高 0.696 → 整套判据全灭；35s 盲点 (w-60,131) 又正好落在**右端圆角外**
    （胶囊 x 690..817，y=131 那一行可用半宽只剩 ~31px → x 上限 784，盲点 785）
    → 连点 3 次全空、广告关不掉 → 后面 23 个用例连坐。
    现由 ad_close_v8（同帧裁、自匹配 1.000、负样本 ≤0.428）覆盖，命中中心 (754,153)。
    """
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    got = kit.close_ad_page(sc, settle=0.0)
    lay, note = _all_in_float(rp)
    ok = got and len(rp.events) == 1 and lay
    if ok:
        x, y = rp.events[0][0], rp.events[0][1]
        ok = abs(x - 754) <= 8 and abs(y - 153) <= 8
    return ok, f"close_ad_page={got} 事件={rp.events} {note}（期望点胶囊中心 ≈(754,153)）"

def scene_close_retry(rp):
    """①d 「奔奔王国」可玩广告: 第一次点「关闭」被吞 → 2.5s 后**换点重试**。

    ⭐ 2026-11-05 现场（logs/fs_20261105-084122.log）: 这套皮肤的药丸半透明透树，
      ad_close 颜色变体全灭（0.712），唯一过闸的是 ad_close_v4 —— 一张 20x28 的
      单字「闭」裁图，中心 (798,134) 比各皮肤实测可点的 764~784 偏右 16~34px
      → 连点 **8 次全被吞**、白转 3 分钟才 timeout。
    两个修复点这里一起验:
      1) 新裁 ad_close_v6（本帧 1.000）把落点拉回药丸中心；
      2) 与坐标无关的保险: 点完「关闭」过 AD_RETRY_AFTER 秒广告层还在 →
         判「点空」→ 换**另一个点**再点（固定位），最多 AD_RETRY_TRIES 次。
    """
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    w = kit.AdWatch(settle=0.0)
    # 复现当日那次被吞的点击: _v4（单字「闭」）的落点 (798,134)，比药丸中心右 16~34px
    w._click_close(sc, (798, 134, 0.0), "广告关闭")
    kit.time.sleep(kit.AD_RETRY_AFTER + 0.2)         # 等过复查窗口（虚拟时钟）
    acts = [w.step(sc, sc.look(*w.flags()))]         # 广告层还在 → 换点重试
    clicks = rp.real_clicks
    lay, note = _all_in_float(rp)
    moved = len(clicks) == 2 and clicks[0] != clicks[1]
    ok = acts == ["close_retry"] and moved and lay
    return ok, (f"动作={acts} 点击={clicks}（期望换点重试且落点变到药丸中心）{note}")


def scene_close_wxshop(rp):
    """①e 微信小店/短视频带货皮肤（浅灰底 + 灰胶囊白字「关闭」）→ 也能点「关闭」。

    2026-12-07 现场（sweep_20261207-135923.log）: 该皮肤的字形路径 **0 分** ——
    浅灰背景被 _bin_glyph 的 >=200 二值化整片点亮；颜色模板最好只有 0.751
    → ad_flow 只看到「已获得奖励」→ 广告还在播就被判「广告层已消失」→ 免费扫荡卡
    code=1、收尾还误点了带货「查看」。修: 新裁颜色变体 ad_close_v7（本帧 0.990，
    负样本首页/商城/备战页 ≤0.80）。
    """
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    got = kit.close_ad_page(sc, settle=0.0)
    lay, note = _all_in_float(rp)
    ok = got and len(rp.events) == 1 and lay
    return ok, f"close_ad_page={got} 事件={rp.events} {note}（浅底白字皮肤）"


def scene_close_wxshop_done(rp):
    """①f 微信小店「已获得奖励」到账页（深色药丸 + 小字号「关闭」）→ 也能点掉。

    2026-12-14 现场（logs/fs_20261214-081838.log）: 该帧上颜色变体最高只有 0.607、
    旧字形模板 0.49~0.54（均 < 0.86）→ ad_flow 一个标志都认不出 → 20s 后按
    「广告层已消失」收手、判成「今日免费次数用尽」，广告页留在屏幕上，收尾
    goto_home 又找不到返回键（shots/_fs_goto_home_stuck.png）。
    修: 新裁字形变体 ad_close_txt_v4 / ad_rewarded_txt_v4（本帧 0.944 / 0.957，
    负样本首页/体力弹窗/旧广告帧 ≤0.36）。
    """
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    got = kit.close_ad_page(sc, settle=0.0)
    lay, note = _all_in_float(rp)
    ok = got and len(rp.events) == 1 and lay
    return ok, f"close_ad_page={got} 事件={rp.events} {note}（微信小店到账页）"

def scene_ad_flow_wxshop_done(rp):
    """①g 到账页上 ad_flow 必须**点一次「关闭」**（旧代码零点击就判 gone = 今天的事故）。"""
    sc = kit.open_screen(th=0.86, prefix="_adc_self")
    res = kit.ad_flow(sc, page="stamina_free", timeout=20.0, gone_grace=0.5)
    clicks = list(rp.real_clicks)
    lay, note = _all_in_float(rp)
    ok = len(clicks) >= 1 and lay
    return ok, f"ad_flow={res} 点击={clicks} {note}（期望至少点一次浮层「关闭」）"

def scene_blind_pos(rp):
    """⑭ 35s 兜底「固定位」必须落在「关闭」药丸内（各皮肤）。

    模板全失配时只能盲点 kit.ad_close_pos()。盲点位置错了 = 要么关不掉广告、
    要么点到广告正文。这里拿各皮肤的实测帧验:
      A) 常量口径: AD_FALLBACK_AT == 35（用户口径广告 ≤35s）
      B) 对每个帧: ad_close 模板的命中框（≈药丸）里是否包含固定位
    另外验旧写法(w-55,125)不会被退回（距离右边缘太近的皮肤会点到边框外）。
    """
    import cv2  # noqa: PLC0415
    from wb.bot import match_adaptive  # noqa: PLC0415
    from wb.cfg import SHOTS_DIR, TEMPLATES_DIR  # noqa: PLC0415
    bad = []
    if abs(kit.AD_FALLBACK_AT - 35.0) > 1e-6:
        bad.append(f"AD_FALLBACK_AT={kit.AD_FALLBACK_AT}(期望 35)")
    tpl = cv2.imread(str(TEMPLATES_DIR / "ad_close.png"))
    for f in (AD_TRYPLAY, AD_DONE, AD_DONE2):
        img = cv2.imread(str(SHOTS_DIR / f))
        if img is None:
            continue
        h, w = img.shape[:2]
        fx, fy = kit.ad_close_pos(w)
        got = match_adaptive(img, tpl, 0.0)
        if got is None:
            continue
        cx, cy, _ = got
        half_w, half_h = tpl.shape[1] / 2, tpl.shape[0] / 2
        inside = (abs(fx - cx) <= half_w and abs(fy - cy) <= half_h)
        if not inside:
            bad.append(f"{f}: 固定位({fx},{fy}) 不在药丸命中框中心({cx},{cy})±({half_w:.0f},{half_h:.0f})")
    return (not bad), f"AD_FALLBACK_AT={kit.AD_FALLBACK_AT} 授权位校验={bad or '全部落在药丸内'}"


if __name__ == "__main__":
    st.run_one("广告页兜底关闭 + 收尾自愈自检", [
        ("① 播完页 → 点「关闭」(今日皮肤)", [AD_DONE], scene_close_done),
        ("①b 播完页 → 点「关闭」(旧皮肤)", [AD_DONE2], scene_close_done2),
        ("①c 「试玩已结束」新皮肤 → 点「关闭」", [AD_TRYPLAY], scene_close_tryplay),
        ("①h 「试玩已结束」原生落地页(大号胶囊) → 点「关闭」", [AD_NATIVE], scene_close_native),
        ("①d 奔奔王国皮肤 → 关闭点空后换点重试", [AD_BENBEN, AD_BENBEN], scene_close_retry),
        ("①e 微信小店浅底皮肤 → 点「关闭」", [AD_WXSHOP], scene_close_wxshop),
        ("①f 微信小店到账页(深色药丸) → 点「关闭」", [AD_WXSHOP_DONE], scene_close_wxshop_done),
        ("①g 到账页上 ad_flow 不得零点击判 gone", [AD_WXSHOP_DONE], scene_ad_flow_wxshop_done),
        ("② 播放中页 → 也能关且只点浮层", [AD_PLAY], scene_close_playing),
        ("③ 首页帧 → 零点击", [HOME], scene_home_noop),
        ("④ goto_home 遇广告页 → 自愈回首页", [AD_DONE, HOME], scene_goto_home_recovers),
        ("⑤ 纯广告页 → 点关闭, 不「停手」", [AD_DONE], scene_goto_home_not_stuck),
        ("⑥「恭喜获得」页 → 点「领取」", [AD_CLAIM], scene_claim_settle),
        ("⑦ goto_home 遇结算页 → 自愈回首页", [AD_CLAIM, HOME], scene_goto_home_claim),
        ("⑧ play_ad 全链路 → 入口/关闭/领取/回业务页",
         [AD_DONE, AD_CLAIM, HOME], scene_play_ad_ok),
        ("⑨ 入口不存在 → no_entry 零点击", [HOME], scene_play_ad_no_entry),
        ("⑩ 点了没广告 → no_ad fail fast", [HOME], scene_play_ad_no_ad),
        ("⑪ 确认框 → 点「放弃」退出(不再死点关闭键)", [AD_GIVEUP_F], scene_giveup_dialog),
        ("⑫ goto_home 遇小组赛结算页 → 点「领取奖励」自愈",
         [GRP_RANK, HOME], scene_goto_home_group_rank),
        ("⑬ 小组赛结算页 → 领取奖励 → 「恭喜获得」→ 领取 → 首页",
         [GRP_RANK, AD_CLAIM, HOME], scene_goto_home_group_rank),
        ("⑭ 35s 兜底固定位落在「关闭」药丸内", [HOME], scene_blind_pos),
        ("⑮ 收益衰减提示框 → goto_home 点「取消」清障", [LOWCAP, HOME], scene_goto_home_lowcap),
    ])
