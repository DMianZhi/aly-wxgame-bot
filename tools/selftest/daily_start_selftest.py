#!/usr/bin/env python
"""离线自检: daily_start（每日首次启动）—— 零消耗，不碰真实窗口。

夹具（2026-12-12 真帧，全部 845x1521 = REF_SIZE）:
    _start_splash.png      启动页（「点击立即启动」）
    _start_newbie.png      每日首充「新手礼包」弹窗（右上 X）
    _start_login.png       累计登录页（金色「领取奖励」）
    _start_claim.png       「恭喜获得」页（底部「领取」）
    _start_login_done.png  累计登录页（灰色「已领取」+ 右上 X）
    _start_home.png        首页（stage_btn 可见）

覆盖:
    ① 全链路回放: 启动页 → 首充弹窗 → 累计登录领取 → 恭喜领取 → 关累计登录 → 首页
    ⑬ 关公告后退回启动页 → 必须再点一次启航(2026-12-23 实跑真因)
    ② 当天已领过（首页直接开跑）: 零点击、直接成功（可重复运行）
    ③ dry 零点击零写盘
    ④ 启动页单击: 只点一次「点击立即启动」（读条期间不补点）
    ⑤ 福利面板不在场（845 游戏帧）→ 原生 1:1 判据零误击

用法:
    .venv/Scripts/python.exe tools/selftest/daily_start_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import bot as _bot  # noqa: E402
from wb import kit, selftest_kit as st  # noqa: E402
from wb.cfg import SHOTS_DIR  # noqa: E402
from wb.selftest_kit import FakeRect  # noqa: E402
from tools.cases import daily_start as ds  # noqa: E402

SPLASH = "_start_splash.png"
NEWBIE = "_start_newbie.png"
LOGIN = "_start_login.png"
CLAIM = "_start_claim.png"
LOGIN_DONE = "_start_login_done.png"
HOME = "_start_home.png"
NOTICE = "_start_notice.png"           # 更新公告整屏弹窗(2026-12-20 实跑留证真帧)
SPLASH2 = "_start_splash_v2.png"       # 关掉公告后**退回启动页**(2026-12-23 08:07 实跑留证真帧)
WX_POPUP = "_start_welfare_popup.png"  # 福利弹窗+面板都在(1145x1521, 2026-12-20 14:38 留证帧)
WX_PANEL = "_start_welfare_panel.png"  # 弹窗已关、只剩面板(1145x1521, 点掉 X 后真帧)
INNER = "_start_inner_stage.png"       # 游戏停在内页: 闯关模式页(2026-12-20 02:33 留证)
BATTLE = "__mh19_battle758.png"        # 战斗帧(反例: nav_home 也命中, 不许判成内页)

W, H = 845, 1521                       # 夹具帧尺寸 = REF_SIZE

C_START = (455, 1184)                  # 启动页「点击立即启动」文字中心
C_NEWBIE_X = (776, 321)                # 首充弹窗右上 X
C_LOGIN_CLAIM = (450, 1300)            # 累计登录「领取奖励」
C_REWARD_CLAIM = (432, 1292)           # 恭喜获得「领取」(claim_btn)
C_LOGIN_X = (787, 279)                 # 累计登录右上 X
C_NOTICE_OK = (427, 1329)              # 更新公告「我知道了」蓝键中心
C_WX_X = (174, 513)                    # 福利弹窗左上角 X（标题中心 (419,520) + (-245,-7)）
C_WX_X2 = (169, 513)                   # 同上·第 2 次换落点 (-5,0)
C_WX_X3 = (179, 510)                   # 同上·第 3 次换落点 (+5,-3)
C_WX_COLLAPSE = (54, 37)               # 福利面板左上角「收起侧栏」


def _pin_window() -> None:
    """把窗口替身按 **845x1521** 报（replay 默认 814x1507，和夹具口径不符）。"""
    _bot.find_game_window = lambda *a, **k: FakeRect(0, 0, W, H, hwnd=1)


def _pin_by_frame(rp) -> None:
    """窗口替身按**当前帧的真实尺寸**报。

    福利层夹具是 1145x1521（面板展开态），首页夹具是 845x1521 —— 收面板后微信会把窗口
    缩回 423~845，所以窗口尺寸必须跟着帧走，否则 close_welfare 的抓帧尺寸预检会一直重抓。
    """
    import cv2

    sizes = []
    for p in rp.paths:
        im = cv2.imread(str(p))
        sizes.append((im.shape[1], im.shape[0]) if im is not None else (W, H))
    _bot.find_game_window = lambda *a, **k: FakeRect(
        0, 0, *sizes[min(rp.idx, len(sizes) - 1)], hwnd=1)

def case_full(rp):
    """① 全链路: 启动页 → 首充 → 累计登录 → 恭喜领取 → 关页 → 首页。"""
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=False, prefix="start_")
    ok = ds.run(sc, kit.Args())
    got = rp.real_clicks
    want = [C_START, C_NEWBIE_X, C_LOGIN_CLAIM, C_REWARD_CLAIM, C_LOGIN_X]
    good = ok and st.check_clicks("全链路", got, want, tol=8)
    return good, f"run={ok} 点击={got} 帧={rp.click_frames}"


def case_already_done(rp):
    """② 当天已领过: 首页直接开跑 → 零点击成功。"""
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=False, prefix="start_")
    ok = ds.run(sc, kit.Args())
    good = ok and not rp.real_clicks and not rp.shots
    return good, f"run={ok} 点击={rp.real_clicks}(期望空) 写盘={rp.shots}(期望空)"


def case_dry(rp):
    """③ dry: 零点击、零写盘。"""
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=True, prefix="start_")
    ok = ds.run(sc, kit.Args(dry=True))
    good = ok and not rp.real_clicks and not rp.shots
    return good, f"dry run={ok} 点击={rp.real_clicks}(期望空) 写盘={rp.shots}(期望空)"


def case_start_once(rp):
    """④ 启动页: 只点一次（读条期间不补点）。"""
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=False, prefix="start_")
    ok = ds.enter_game(sc)
    good = ok and st.check_clicks("启动页", rp.real_clicks, [C_START], tol=8)
    return good, f"enter_game={ok} 点击={rp.real_clicks}(期望 1 次 {C_START})"


def case_no_welfare(rp):
    """⑤ 福利面板不在场: 原生 1:1 判据必须零误击。"""
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=False, prefix="start_")
    touched = ds.close_welfare(sc)
    good = (not touched) and not rp.real_clicks
    return good, f"touched={touched}(期望 False) 点击={rp.real_clicks}(期望空)"


def case_notice(rp):
    """⑥ 更新公告挡住首页 → 点「我知道了」继续, 不许把它当成「还没到启动页」。

    回归 2026-12-20 全量失败: 点完「点击立即启航」后游戏先弹整屏更新公告,
    旧版 _game_ui_present 三样判据全不在 → 空转 30 拍收 code=1, 后面 30 例连环失败
    (留证 _start_start_fail_no_splash.png 就是这一帧)。
    """
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=False, prefix="start_")
    ok = ds.run(sc, kit.Args())
    got = rp.real_clicks
    good = ok and st.check_clicks("公告→首页", got, [C_NOTICE_OK], tol=8)
    return good, f"run={ok} 点击={got}(期望只点「我知道了」{C_NOTICE_OK}) 帧={rp.click_frames}"

def case_notice_then_splash(rp):
    """⑬ 关掉公告后游戏退回启动页 → 必须再点一次「点击立即启航」。

    回归 2026-12-23 08:07 首次实跑失败(当天第一个用例就 code=1):
      点启航 → 弹(热更)公告 → 点「我知道了」→ **画面又回到启动页**, 而 clear_start_popups
      只认 首页/公告/累计登录/首充 四类 → 认不出 → 20s 后留证收手, 整批 30 例连坐。
      留证帧 _start_splash_v2.png 上 lg_splash_title=1.000 / lg_start=1.000
      (同一帧 stage_btn=0.350、公告双模板 0.327/0.460 → 确实是启动页, 不是公告没关)。
    """
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=False, prefix="start_")
    ok = ds.run(sc, kit.Args())
    got = rp.real_clicks
    good = ok and st.check_clicks("公告→启动页→首页", got, [C_NOTICE_OK, C_START], tol=8)
    return good, f"run={ok} 点击={got}(期望 公告{C_NOTICE_OK} → 启航{C_START}) 帧={rp.click_frames}"


def case_inner_page(rp):
    """⑧ 游戏没退出、停在内页(闯关模式页) → 主动回首页, 不许空等启动页。

    回归 2026-12-20 02:32 第二次全量失败: prepare 只保证「窗口存在」→ 判「已在, 不重复
    拉起」; enter_game 只等启动页(lg_splash_title), 内页两样都没有 → 空转 46 拍收 code=1,
    整批又全挂。留证帧 _start_start_fail_no_splash.png 就是闯关模式页(第十九章 仙后座)。
    """
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=False, prefix="start_")
    tried = ds._inner_page(sc)
    ok = ds.enter_game(sc)
    got = rp.real_clicks
    good = tried and ok and len(got) >= 1
    return good, f"_inner_page={tried}(期望 True) enter_game={ok} 点击={got}(期望先退回首页, 不点启动键)"

def case_inner_not_battle(rp):
    """⑩ 战斗帧不算内页 —— 判错就会把正在打的局退掉。

    ⚠ 实测 fixtures/__mh19_battle758.png 上 nav_home=0.971 也命中, 所以内页判据**不能**
      用 nav_home, 只用 ral_back(内页 0.986 / 战斗帧 None)。
    """
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=False, prefix="start_")
    got = ds._inner_page(sc)
    good = not got and not rp.real_clicks
    return good, f"_inner_page={got}(期望 False, 战斗帧 ral_back 不中) 点击={rp.real_clicks}(期望空)"

def case_inner_not_on_home(rp):
    """⑨ 首页不算内页(否则会把首页当内页反复点返回)。"""
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=False, prefix="start_")
    got_inner = ds._inner_page(sc)
    good = not got_inner and not rp.real_clicks
    return good, f"_inner_page={got_inner}(期望 False, 首页有 stage_btn)"

def case_notice_goto_home(rp):
    """⑦ goto_home 也认公告: 公告页 → 关掉 → 回首页(整批用例的兜底路径)。"""
    _pin_window()
    sc = kit.Screen(FakeRect(0, 0, W, H), th=ds.TH, dry=False, prefix="start_")
    ok = kit.goto_home(sc)
    got = rp.real_clicks
    good = ok and st.check_clicks("goto_home 关公告", got, [C_NOTICE_OK], tol=8)
    return good, f"goto_home={ok} 点击={got}(期望先点「我知道了」)"

def case_welfare_close(rp):
    """⑪ 福利弹窗+面板在场 → 点 X 关弹窗 → 点「收起側栏」收面板（正常路径）。

    回归 2026-12-20 14:38「今日启动失败」: 那一跑 close_welfare **零日志零点击**就
    静默返回 False → 窗口一直卡在微信最小宽度 1145x1521 → 两次调窗口都失败 → code=1。
    这里用当时的两张留证帧回放: popup=1.000 / panel=0.875 的帧必须点 X，
    X 关掉后的面板帧（panel=1.000）必须点收起。
    """
    _pin_by_frame(rp)
    sc = kit.Screen(FakeRect(0, 0, 1145, 1521), th=ds.TH, dry=False, prefix="start_")
    touched = ds.close_welfare(sc)
    got = rp.real_clicks
    good = touched and st.check_clicks("福利层", got, [C_WX_X, C_WX_COLLAPSE], tol=8)
    return good, f"touched={touched} 点击={got}(期望 X {C_WX_X} → 收起 {C_WX_COLLAPSE})"

def case_welfare_x_fallback(rp):
    """⑫ X 连续点不掉 → 降级改点「收起側栏」（连面板带弹窗一起收）。

    兜底链的最后一道: 弹窗一直不消失时不能死盯 X 点（旧版就是点到超时为止），
    WX_X_TRIES 次之后必须换动作。
    """
    _pin_by_frame(rp)
    sc = kit.Screen(FakeRect(0, 0, 1145, 1521), th=ds.TH, dry=False, prefix="start_")
    touched = ds.close_welfare(sc)
    got = rp.real_clicks
    want = [C_WX_X, C_WX_X2, C_WX_X3, C_WX_COLLAPSE]
    good = touched and st.check_clicks("X 点不掉→降级收面板", got, want, tol=8)
    return good, f"touched={touched} 点击={got}(期望 3 次 X 后收起 {C_WX_COLLAPSE})"

SCENES = [
    ("①全链路(启动→首充→累计登录→领取→关页→首页)", [SPLASH, NEWBIE, LOGIN, CLAIM,
                                                        LOGIN_DONE, HOME], case_full),
    ("②当天已领过(零点击成功)", [HOME], case_already_done),
    ("③dry 零点击零写盘", [HOME], case_dry),
    ("④启动页只点一次", [SPLASH, HOME], case_start_once),
    ("⑤福利面板不在场不误击", [HOME], case_no_welfare),
    ("⑥更新公告挡住首页 → 点「我知道了」", [NOTICE, HOME], case_notice),
    ("⑦goto_home 兜底也认公告", [NOTICE, HOME], case_notice_goto_home),
    ("⑧停在内页(闯关模式页) → 主动回首页", [INNER, HOME], case_inner_page),
    ("⑨首页不算内页(不误点返回)", [HOME], case_inner_not_on_home),
    ("⑩战斗帧不算内页(否则退掉正在打的局)", [BATTLE], case_inner_not_battle),
    ("⑪福利弹窗+面板 → 点 X → 收起側栏", [WX_POPUP, WX_PANEL, HOME], case_welfare_close),
    ("⑫X 点不掉 → 降级收面板",
     [WX_POPUP, WX_POPUP, WX_POPUP, WX_PANEL, HOME], case_welfare_x_fallback),
    ("⑬关公告后退回启动页 → 再点启航", [NOTICE, SPLASH2, HOME], case_notice_then_splash),
]

NEED = [SPLASH, SPLASH2, NEWBIE, LOGIN, CLAIM, LOGIN_DONE, HOME, NOTICE, INNER, BATTLE,
        WX_POPUP, WX_PANEL]

if __name__ == "__main__":
    missing = [f for f in NEED if not (SHOTS_DIR / f).is_file()]
    if missing:
        print(f"[SKIP] 缺真帧夹具: {missing}（跑 tools/maint/sync_fixtures.py 补）")
        raise SystemExit(0)
    st.run_one("daily_start 离线自检（启动/首充/累计登录/幂等/dry）", SCENES)
