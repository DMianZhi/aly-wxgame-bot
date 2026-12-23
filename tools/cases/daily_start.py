#!/usr/bin/env python
"""用例: 每日首次启动（冷启动 → 调窗口 → 进首页 → 关首充 → 领每日登录 → 清活动弹窗）。

链路（2026-12-12 冷启动逐步实测）:
    没窗口 --(weixin://launchapplet/…)--> 拉起小游戏（窗口中白屏几秒 → 启动页）
    --(福利面板/「有1个礼包可领取」弹窗，**概率出现、不是每天都有**)--> 左上角关掉
    --(窗口客户区调成 845x1521、外框贴屏幕左侧遮)--> 启动页 lg_splash_title
    --(点「点击立即启动 / 继续」)--> 读条「获取数据 %」--> 首页
    --(每日首充「新手礼包」弹窗 → 右上 X)-->
    --(累计登录页 lg_login_title → 金色「领取奖励」)--> 恭喜获得(claim_btn 领取)
    --> 累计登录(灰「已领取」) → 右上 X 关闭 --> 首页
    --> 顺手清「无尽限时小组赛」「本周超频装备」「体力购买」「收益衰减」等活动弹窗

判定:
    * 停在首页(stage_btn) 即达成；首充/累计登录**不是每天都有**（当天已领、或重复运行），
      看不到就跳过，不算失败
    * 累计登录页**只能靠领完后的 X 出去**（该页没有返回键）→ 领不到就关不掉，
      循环超时报 code=1 并留证
    * 微信侧「福利」面板是固定像素的微信 UI，不随窗口缩放 → 这两张模板按**原生 1:1**
      匹配（不进 Screen 的归一化路径）；游戏侧模板仍走 Screen 自适应

窗口的两处坑（2026-12-12 实测）:
    ⚠ 微信小游戏窗口有**最小宽度**：福利面板展开时 ~1145 收不起来 → 必须先收面板再调尺寸；
      面板收起后窗口会自己缩成游戏视口（实测 427x1527），这时才能调成 845x1521
    ⚠ 启动页按钮文字会随版本/状态变化（「点击立即启动」/「继续」）→ 模板找不到时按
      845 基准固定位 (445,1182) 点（启动页只有这一个动作）

用法:
    .venv/Scripts/python.exe tools/cases/daily_start.py [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402

from wb import bot as _bot  # noqa: E402
from wb import kit  # noqa: E402
from wb.cfg import CONF, TEMPLATE_PATH  # noqa: E402
from wb.kit import log  # noqa: E402

TH = 0.86

SPLASH = "lg_splash_title"        # 启动页「雷霆战机」主标题（判页证据）
START = "lg_start"                # 启动页「点击立即启动」（点击目标；失配走固定位）
NEWBIE_X = "lg_newbie_x"          # 每日首充/新手礼包弹窗右上 X
LOGIN_TITLE = "lg_login_title"    # 累计登录页标题
LOGIN_CLAIM = "lg_login_claim"    # 累计登录页金色「领取奖励」
LOGIN_DONE = "lg_login_done"      # 累计登录页灰色「已领取」
LOGIN_X = "lg_login_x"            # 累计登录页右上 X（领完后才有）
WX_PANEL = "lg_welfare_title"     # 微信侧福利面板「充值中心」（原生 1:1）
WX_POPUP = "lg_welfare_popup"     # 微信侧「有1个礼包可领取」弹窗标题（原生 1:1）

# ⚠ 2026-12-20 实跑全量失败真因: 点完「点击立即启航」后游戏先弹**更新公告**
#   (12-03 版), 把首页整块盖住。旧版 _game_ui_present 只认 stage_btn/累计登录/新手礼包
#   X → 公告页三样全不在 → 一直判「还没到启动页(白屏/加载中)」空转 30 拍, 收 code=1;
#   后面 30 个用例全部连带失败(每个都停在公告页认不出页面 → 找不到返回键)。
#   留证 _start_start_fail_no_splash.png 就是公告页。两个模板已全库 154 张帧反验:
#   标题 正例 1.000 / 最高 0.457, 我知道了 正例 1.000 / 最高 0.652。
NOTICE_TITLE = "lg_notice_title"  # 更新公告弹窗标题「公告」(判页证据)
NOTICE_OK = "lg_notice_ok"        # 更新公告「我知道了」蓝键(关闭目标)
# 判据/点击实现集中在 kit.dismiss_update_notice（goto_home 也用它兜底整批用例）

START_POS = (445, 1182)           # 845x1521 下启动按钮文字中心（实测）
# ⚠ 2026-12-23 08:07 首次实跑失败真因: 点「立即启航」→ 先弹(热更)公告 → 点「我知道了」关掉后
#   游戏**退回启动页**, 而 clear_start_popups 只认 首页/公告/累计登录/首充 四类 → 认不出,
#   20s 后留证收手 code=1。留证 _start_start_unknown_popup.png 上 lg_splash_title=1.000 /
#   lg_start=1.000（同一帧 stage_btn=0.350、公告双模板 0.327/0.460 → 确实是启动页, 不是公告没关）。
#   → 清弹窗循环必须能「再点一次启航」, 且限次防止死循环。
RESTART_TRIES = 3                 # 启动页最多再点几次启航（正常 1 次，留余量给热更重开）
COLLAPSE_ICON = (54, 37)          # 微信小游戏窗口左上角「收起侧栏」图标（固定像素）
WX_X_FROM_TITLE = (-245, -7)      # 福利弹窗标题中心 → 左上角 X 中心（2026-12-13 实测 419,520 → 174,513）
WX_POPUP_TH = 0.80
WX_PANEL_TH = 0.85
# ⚠ 2026-12-20 14:38 「今日启动失败」真因: 这一层以前**一次没命中就 break**, 静默返回
#   False —— 日志里连一行「福利层」都没有, 只能事后量留证帧才看出「当时其实在场」。
#   实测(2026-12-20 19:00 真机复现): 同帧 popup=1.000, 点 (174,513) 后 1.6s 弹窗掉到
#   0.43(已关)、面板仍 1.000; 再点「收起侧栏」→ 窗口 1145x1521 → 423x1523, 随后
#   set_client_size 一次就到位 845x1521。所以「点不动」是假象, 坑在
#   「没探到就放过 + 无日志」。
WX_PROBE = 3                     # 一次没命中时多探几帧(弹窗淡入 / 微信正在改尺寸的中间态)
WX_PROBE_GAP = 0.4
WX_GRAB_TRIES = 3                # 抓帧尺寸与窗口矩形不符 → 重抓(1:1 匹配对尺寸零容忍)
WX_ROUNDS = 7                    # 面板/弹窗最多处理几轮(每轮一次动作)
WX_X_TRIES = 3                   # X 最多点几次(第 2 次起换落点), 点不掉就降级收面板
WX_X_JITTER = ((0, 0), (-5, 0), (5, -3))   # X 落点微调(浮层动画中可能吃掉某一点)
WX_VERIFY = 0.9                  # 点完 X 等多久再看弹窗还在不在
# 福利面板展开时微信给的最小客户区宽度(实测 1145~1329)。调窗口后宽度仍 >= 它,
# 就说明面板还开着 —— 此时那个「收起侧栏」图标位置是微信固定像素, 可以盲点。
WX_MIN_W = 900
LAUNCH_TIMEOUT = 90.0             # 拉起后等窗口出现的上限（微信要转十几秒）
SPLASH_WAIT = 60.0                # 等启动页出现 / 点掉启动按钮的上限
POPUP_WAIT = 60.0                 # 启动后清弹窗的循环上限（含累计登录领取）
POPUP_IDLE = 20.0                 # 认不出的弹窗挡住时，这么久没有任何动作就留证收手
HOME_HOLD = 4.0                   # 首页连续稳定这么久才算「清干净」（首充/活动弹窗常在进门后 2~3s 才弹）
CLICK_GRACE = 8.0                 # 点启动页后给读条的时间，期间不补点
# ⚠ 2026-12-20 02:32 第二次全量失败: 游戏**没退出**、直接停在内页(闯关模式页, 留证
#   _start_start_fail_no_splash.png 上是「第十九章 仙后座」+ 底部返回/仓库/BOSS模式)。
#   prepare 只保证「窗口存在」→ 判「已在 → 不重复拉起」; 而 enter_game 只等启动页,
#   内页既无 lg_splash_title 也无 lg_start → 空转 46 拍后 code=1, 本批又全挂。
#   内页必须**主动导航回首页**, 不能等启动页。
BACK_KEY = "ral_back"             # 游戏内页通用返回键(闯关页 0.986 / 战斗帧不中)
# ⚠ 不能用 nav_home 判内页: 实测**战斗帧** __mh19_battle758.png 上 nav_home=0.971 也命中
#   → 拿它判会以为「停在战斗内页」并去点返回, 直接把正在打的局退掉。
#   ral_back 在内页帧 0.986 / 战斗帧 None, 才是干净的判据。
NAV_HOME = "nav_home"             # 仅注释保留: 见上, 不得用于内页判定

PLAN = """[dry] 计划:
  没窗口 → weixin://launchapplet/ 拉起 → （福利面板/礼包弹窗，概率出现）左上角关掉
  → 客户区 845x1521 + 贴屏幕左侧 → 启动页(点「点击立即启动/继续」) → 首页
  → 每日首充「新手礼包」右上 X → 累计登录「领取奖励」→ 恭喜领取 → 右上 X
  → 清活动弹窗（无尽小组赛/超频装备/体力购买/收益衰减）→ 停在首页
  ⚠ 首充/累计登录当天已领过就不再出现（跳过不算失败）"""


# ---------------------------------------------------------------- 原生 1:1 匹配（微信侧 UI）
def _raw_find(img, name: str, th: float):
    """在**原始帧**上做 1:1 匹配：微信侧固定像素 UI 不随游戏画布缩放，不能走归一化。"""
    tpl = cv2.imread(str(TEMPLATE_PATH(name)))
    if tpl is None or tpl.shape[0] > img.shape[0] or tpl.shape[1] > img.shape[1]:
        return None
    res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if score < th:
        return None
    return (loc[0] + tpl.shape[1] // 2, loc[1] + tpl.shape[0] // 2, float(score))


def _sync_rect(sc: kit.Screen) -> bool:
    """把 sc.rect 同步成窗口**当前**客户区；窗口没了返回 False。

    ⚠ 2026-12-13 实跑失败根因: 冷启动时微信先把窗口开成 600x1142（白屏），加载完
      （福利面板/礼包弹窗弹出）后自己变成 1329x1145、再变成 1145x1521，而 Screen.rect
      是 open_screen 那一刻的旧值 → grab 出来的位图尺寸与窗口对不上（留证帧
      600x1142，而 find_game_window 同一秒报 1329x1145）→ 微信侧模板 1:1 全失配
      → close_welfare 零点击、窗口永远收不回 845。
      → 凡是抓帧/点击之前、窗口尺寸可能变过的地方，都先调这个。
    """
    rect = _bot.find_game_window(CONF.title_keyword, CONF.process_name)
    if rect is None:
        return False
    if (rect.w, rect.h, rect.x, rect.y) == (sc.w, sc.h, sc.rect.x, sc.rect.y):
        return True
    old = f"{sc.w}x{sc.h}"
    sc.rect = rect
    sc._invalidate()
    log(f"窗口已变 {old} → {rect.w}x{rect.h} @({rect.x},{rect.y})"
        "（微信自己改的，先同步坐标系）")
    return True


def _scroll_onscreen(sc: kit.Screen) -> None:
    """把跑到屏幕左侧外面的窗口挪回 x=0（微信展开福利面板时会**向左长出去**）。

    ⚠ 2026-12-12 实测: 845 宽的窗口点开福利面板后变成 1571x1523 @(-713,0) ——
      面板整块在屏幕外，按客户区坐标算出来的点击点落在负坐标上，
      轻则点空、重则点到别的窗口 → 必须先把窗口挪回来。
    """
    if not _sync_rect(sc):
        return
    rect = sc.rect
    if rect.x >= 0:
        return
    if sc.dry:
        log(f"[dry] 窗口在屏幕外（x={rect.x}）→ 会挪回 x=0")
        return
    new = _bot.set_client_size(rect, rect.w, rect.h, x=0, y=rect.y)
    if new is not None:
        sc.rect = new
        sc._invalidate()
        log(f"窗口在屏幕外(x={rect.x}) → 已挪到 ({new.x},{new.y})")


def _grab_synced(sc: kit.Screen):
    """抓一帧，且保证位图尺寸 == 当前窗口矩形；做不到就重试几次，最后返回 None。

    ⚠ 2026-12-20: 微信在面板展开/淡入时会**自己改窗口尺寸**（实测 602x1143 →
      1329x1145 → 1145x1521）。微信侧 UI 固定像素、走原生 1:1 匹配，位图与
      find_game_window 报的矩形差一点就必然失配 —— 旧版把它当成「模板不在场」，
      于是零点击、窗口永远收不回 845。尺寸不符不能算「不在场」，只能算「没抓到」。
    """
    for i in range(WX_GRAB_TRIES):
        if not _sync_rect(sc):
            log("游戏窗口不见了")
            return None
        img = sc.grab(fresh=True)
        if img is not None:
            gw, gh = img.shape[1], img.shape[0]
            if (gw, gh) == (sc.w, sc.h):
                return img
            log(f"抓帧 {gw}x{gh} 与窗口 {sc.w}x{sc.h} 不符 → 重抓({i + 1}/{WX_GRAB_TRIES})")
        else:
            log(f"抓帧为空 → 重抓({i + 1}/{WX_GRAB_TRIES})")
        kit.nap(0.3)
    return None

def close_welfare(sc: kit.Screen) -> bool:
    """关掉微信侧「福利」面板 + 「有1个礼包可领取」弹窗；返回是否动过手。

    ⚠ 这层是**概率出现**（用户口径：不是每天都有），所以判据要能干净地「不在场 → 零点击」。
    先点弹窗自己的左上角 X（用户明确要求），再点窗口左上角「收起侧栏」把面板收起来 ——
    面板不收，窗口最小宽度 ~1145，根本调不到 845。

    2026-12-20 三条改动（针对 14:38 那次「零日志零点击就放过」）:
      1. **每轮必落日志**（帧尺寸 + 弹窗/面板分数），不再有黑箱；
      2. **没命中不是终局**：还没动过手时先多探 WX_PROBE 帧（弹窗在淡入 / 微信正在改
         尺寸），探完仍不在场才干净地判「不在场 → 不点」；
      3. **X 点不掉要有降级**：连点 WX_X_TRIES 次（第 2 次起换落点）弹窗还在，就改点
         「收起侧栏」—— 它会把整块面板连弹窗一起收掉（实测窗口 1145→423）。
    """
    touched = False
    miss = 0
    x_tries = 0
    for rnd in range(1, WX_ROUNDS + 1):
        _scroll_onscreen(sc)
        img = _grab_synced(sc)
        if img is None:
            log("福利层: 抓不到与窗口同尺寸的帧 → 停手（请手动看一眼微信侧）")
            break
        popup = _raw_find(img, WX_POPUP, WX_POPUP_TH)
        panel = _raw_find(img, WX_PANEL, WX_PANEL_TH)
        log(f"福利层第{rnd}轮: 帧 {img.shape[1]}x{img.shape[0]} · "
            + (f"弹窗 {popup[2]:.3f}@{popup[0]},{popup[1]}" if popup
               else "弹窗 无(0.000)")
            + " · "
            + (f"面板 {panel[2]:.3f}@{panel[0]},{panel[1]}" if panel
               else "面板 无(0.000)"))

        if popup is None and panel is None:
            if touched:
                break                        # 已经处理干净
            if miss + 1 < WX_PROBE:          # 还没动过手: 可能在淡入, 再探几帧
                miss += 1
                kit.nap(WX_PROBE_GAP)
                continue
            log(f"福利面板/弹窗不在场（探了 {miss + 1} 帧均未命中）→ 不点")
            break
        miss = 0

        # 1) 弹窗自己的左上角 X（首选；点不掉才降级去收面板）
        if popup is not None and x_tries < WX_X_TRIES:
            dx, dy = WX_X_JITTER[min(x_tries, len(WX_X_JITTER) - 1)]
            x = popup[0] + WX_X_FROM_TITLE[0] + dx
            y = popup[1] + WX_X_FROM_TITLE[1] + dy
            if sc.dry:
                log(f"[dry] 会点福利弹窗左上角 X @({x},{y})")
                return True
            sc.click_at(x, y, "福利弹窗左上角 X（关闭）"
                        + (f"·第{x_tries + 1}次" if x_tries else ""))
            touched = True
            x_tries += 1
            kit.nap(WX_VERIFY)
            continue
        if popup is not None:
            log(f"X 已点 {x_tries} 次弹窗仍在 → 降级改点「收起侧栏」（连面板一起收）")

        # 2) 收起侧栏：弹窗关了 / 本来没弹窗 / X 点不掉时的降级
        if sc.dry:
            log(f"[dry] 会点左上角收起福利面板 @{COLLAPSE_ICON}")
            return True
        sc.click_at(*COLLAPSE_ICON, "福利面板左上角「收起」")
        touched = True
        kit.nap(1.0)
    else:
        log(f"福利层处理 {WX_ROUNDS} 轮仍未清干净 → 留给调窗口重试")
    return touched

# ---------------------------------------------------------------- 窗口
def fit_window(sc: kit.Screen) -> bool:
    """客户区调成标准 845x1521 + 外框贴屏幕左侧；被最小宽度卡住时先收面板再试。

    ⚠ 2026-12-20 14:38 失败: 只给了 2 次机会, 而第 1 次失败后调的 close_welfare 当时
      静默零点击(见其注释) → 第 2 次必然还是 1145x1521 → 直接 code=1。
      现在: 3 次机会 + 失败后先 close_welfare, 仍收不住就**盲点一次「收起侧栏」**
      （窗口还 >= WX_MIN_W 宽就说明面板一定展开着, 那个图标位置是微信固定像素, 不会误点）。
    """
    want = (CONF.standard_w, CONF.standard_h)
    for attempt in (1, 2, 3):
        if not _sync_rect(sc):      # ⚠ 必须用窗口**当前**矩形，别拿 open_screen 的旧值
            log("游戏窗口不见了")
            return False
        rect = sc.rect
        if (rect.w, rect.h) == want and rect.x <= 24:
            sc.rect = rect
            sc._invalidate()
            log(f"窗口已就位: 客户区 {rect.w}x{rect.h} @({rect.x},{rect.y})")
            return True
        log(f"第{attempt}次调窗口: 现在 {rect.w}x{rect.h} → 目标 {want[0]}x{want[1]} + 贴左侧")
        if sc.dry:
            log("[dry] 会调窗口尺寸/位置（dry 不动窗口）")
            return True
        new = _bot.set_client_size(rect, *want, x=0, y=0)
        if new is not None and (new.w, new.h) == want:
            sc.rect = new
            sc._invalidate()
            log(f"窗口已调好: 客户区 {new.w}x{new.h} @({new.x},{new.y})")
            return True
        got_w = new.w if new else 0
        log(f"调完实际是 {new.w if new else '?'}x{new.h if new else '?'}"
            "（微信最小宽度卡住 → 福利面板还没收掉？）")
        if new is not None:
            sc.rect = new
            sc._invalidate()
        if not close_welfare(sc) and got_w >= WX_MIN_W:
            # 福利层一个都没探到, 但窗口仍是最小宽度态 → 面板确实展开着, 盲点收起图标
            log(f"窗口仍有 {got_w} 宽但没探到面板 → 盲点一次「收起侧栏」@{COLLAPSE_ICON}")
            sc.click_at(*COLLAPSE_ICON, "福利面板左上角「收起」（盲点兜底）")
            kit.nap(1.0)
    log("窗口调不到 845x1521（微信侧福利面板可能还开着）")
    return False

# ---------------------------------------------------------------- 启动页
def _game_ui_present(sc: kit.Screen) -> bool:
    """启动页已经过去（首页 / 启动弹窗 / 更新公告在场）。

    ⚠ 2026-12-20: 必须把**更新公告**算进来 —— 它在启动页之后、首页之前, 三样旧判据
      一样都不在, 不算的话整个用例就空转在「还没到启动页」(见 NOTICE_TITLE 注释)。
    """
    st = sc.look("stage_btn", LOGIN_TITLE, NEWBIE_X, NOTICE_TITLE)
    return any(st.values())


def _inner_page(sc: kit.Screen) -> bool:
    """游戏已经在内页（非启动页、非首页）→ 该主动退回首页，而不是等启动页。

    判据: 有内页返回键(ral_back/nav_home) **且** 不是首页(**无 stage_btn**)、
    也没有启动页标题。首页上 nav_home 也命中, 所以必须用 stage_btn 排除掉。
    """
    st = sc.look(BACK_KEY, "stage_btn", SPLASH)
    if st.get(SPLASH) is not None or st.get("stage_btn") is not None:
        return False
    return st.get(BACK_KEY) is not None

def enter_game(sc: kit.Screen) -> bool:
    """等启动页并点掉「点击立即启动 / 继续」，直到进入首页或出现启动弹窗。

    ⚠ 2026-12-12 实跑: 点下去后游戏要读条（「获取数据 %」）**几秒**，这期间启动页的
      背景图还在 → 旧版每 2s 补点一次，白点了 2 下。现在点完先给 CLICK_GRACE 秒，
      只有启动页还在才补点（最多 3 次）。
    """
    end = kit.now() + SPLASH_WAIT
    next_click = 0.0
    clicks = 0
    inner_tried = False
    while kit.now() < end:
        if _game_ui_present(sc):
            log("已过启动页（首页/启动弹窗已在）")
            return True
        # ⚠ 游戏没退出、停在内页(2026-12-20 02:32): 启动页永远等不来 → 主动退回首页。
        #   不这么做就是空转到 SPLASH_WAIT 收 code=1, 整批用例连坐。
        if not inner_tried and _inner_page(sc):
            inner_tried = True
            log("游戏停在内页（非启动页/首页）→ 先退回首页")
            if sc.dry:
                log("[dry] 会点内页返回键回首页")
                return True
            if kit.goto_home(sc):
                log("已从内页回到首页 → 跳过启动页流程")
                return True
            log("内页自动回首页失败 → 继续等启动页（可能正在重开）")
        if kit.now() < next_click:
            kit.nap(0.6)
            continue
        st = sc.look(SPLASH, START, th=0.80)
        if st.get(SPLASH) is None:
            log("还没到启动页（白屏/加载中）→ 等一拍")
            kit.nap(1.0)
            continue
        hit = st.get(START)
        pos = (hit[0], hit[1], hit[2]) if hit is not None else (START_POS[0], START_POS[1], 0.0)
        if sc.dry:
            log(f"[dry] 会点启动页按钮 @({pos[0]},{pos[1]})")
            return True
        sc.click_at(pos[0], pos[1],
                    "启动页「点击立即启动/继续」" if hit is not None else "启动页按钮(固定位兜底)")
        clicks += 1
        next_click = kit.now() + CLICK_GRACE
        if clicks >= 3:
            # 点了 3 次还不走 → 交给下面的 home/弹窗判定 + 留证
            break
    # 读条时间：等它自己进游戏（实测「获取数据 %」要几秒，慢的时候十几秒）
    while kit.now() < end:
        if _game_ui_present(sc):
            return True
        kit.nap(0.8)
    sc.shot("start_fail_no_splash")
    log("启动页点了多拍仍没进首页")
    return False


# ---------------------------------------------------------------- 启动后的弹窗
def clear_start_popups(sc: kit.Screen) -> bool:
    """清掉每日首充/累计登录/恭喜获得/活动弹窗，直到**稳定**停在首页。"""
    t0 = kit.now()
    end = t0 + POPUP_WAIT
    last_act = t0
    home_since: float | None = None
    claimed = 0
    closed_newbie = 0
    closed_login = 0
    closed_notice = 0
    restarts = 0

    while kit.now() < end:
        # 认不出的弹窗把首页挡住：20s 没有任何可识别动作就留证收手（别干等到 60s）
        if kit.now() - last_act > POPUP_IDLE and kit.now() - t0 > 8.0:
            sc.shot("start_unknown_popup")
            log(f"有认不出的弹窗挡住首页 {POPUP_IDLE:.0f}s → 留证收手")
            break
        # 1) 恭喜获得（累计登录/其它奖励的领取页）—— 不领没有返回键
        if kit.claim_if_present(sc):
            claimed += 1
            last_act = kit.now()
            kit.nap(0.9)
            home_since = None
            continue

        st = sc.look(LOGIN_TITLE, LOGIN_CLAIM, LOGIN_DONE, LOGIN_X, NEWBIE_X, "stage_btn",
                     NOTICE_TITLE, NOTICE_OK, SPLASH, START)

        # 2) 累计登录（每日首次登录奖励）：先领，领完用右上 X 关
        if st.get(LOGIN_TITLE) is not None:
            home_since = None
            if st.get(LOGIN_CLAIM) is not None:
                sc.click(st[LOGIN_CLAIM], "累计登录「领取奖励」")
                last_act = kit.now()
                kit.nap(1.2)
                continue
            if st.get(LOGIN_X) is not None:
                sc.click(st[LOGIN_X], "关闭累计登录页")
                closed_login += 1
                last_act = kit.now()
                kit.nap(1.0)
                continue
            log("累计登录页在场，但领取键/关闭 X 都还没淡入 → 下一拍")
            kit.nap(0.8)
            continue

        # 3) 每日首充（新手礼包）弹窗：右上 X 关闭
        if st.get(NEWBIE_X) is not None:
            home_since = None
            sc.click(st[NEWBIE_X], "关闭每日首充/新手礼包弹窗")
            closed_newbie += 1
            last_act = kit.now()
            kit.nap(0.9)
            continue

        # 3.5) 更新公告（启动后第一层，整屏盖住首页）→ 点「我知道了」
        #      判据与点击都走 kit.dismiss_update_notice，只在一处定义（goto_home 也用它兜底）
        if st.get(NOTICE_TITLE) is not None:
            home_since = None
            if kit.dismiss_update_notice(sc):
                closed_notice += 1
                last_act = kit.now()
            else:
                log("更新公告在场，但「我知道了」还没淡入 → 下一拍")
                kit.nap(0.6)
            continue

        # 3.8) 又见启动页 → 再点一次「点击立即启航」（2026-12-23 首次实跑真因，见 RESTART_TRIES）
        #      放在公告之后: 公告页也可能带启动页背景, 先关公告再判启动页才不会点空。
        if st.get(SPLASH) is not None or st.get(START) is not None:
            home_since = None
            if restarts >= RESTART_TRIES:
                sc.shot("start_splash_loop")
                log(f"启动页反复出现 {restarts} 次仍未进首页 → 留证收手")
                break
            hit = st.get(START)
            pos = ((hit[0], hit[1], hit[2]) if hit is not None
                   else (START_POS[0], START_POS[1], 0.0))
            sc.click_at(pos[0], pos[1],
                        "启动页按钮（关公告后重进）" if hit is not None
                        else "启动页按钮(固定位兜底·关公告后重进)")
            restarts += 1
            last_act = kit.now()
            kit.nap(CLICK_GRACE)      # 给读条时间, 读完可能又弹公告/登录
            continue

        # 4) 首页常驻活动弹窗（半透明遮罩会把 stage_btn 压下去，必须先清）
        if kit.dismiss_group_popup(sc):
            home_since = None
            last_act = kit.now()
            continue
        if kit.dismiss_lowcap_popup(sc):
            home_since = None
            last_act = kit.now()
            continue
        if kit.close_stamina_popup(sc):
            home_since = None
            last_act = kit.now()
            continue

        # 5) 首页且没弹窗 → 连续稳定一段才算收工（弹窗之间有 1~2s 空档）
        if st.get("stage_btn") is not None:
            if home_since is None:
                home_since = kit.now()
            elif kit.now() - home_since >= HOME_HOLD:
                log(f"首页稳定 · 首充弹窗关 {closed_newbie} 次 / 累计登录关 {closed_login} 次 "
                    f"/ 更新公告关 {closed_notice} 次 / 重进游戏 {restarts} 次 "
                    f"/ 恭喜领取 {claimed} 次")
                return True
        else:
            home_since = None
        kit.nap(0.7)

    log(f"清弹窗循环超时（{POPUP_WAIT:.0f}s）· 首充 {closed_newbie} / 登录页 {closed_login} "
        f"/ 公告 {closed_notice} / 重进 {restarts} / 领取 {claimed}")
    return kit.is_home(sc)


# ---------------------------------------------------------------- prepare（run_case 开屏前）
def prepare(args) -> bool:
    """开屏前确保游戏窗口在：没开就用微信协议拉起（dry 只报告、不拉起）。"""
    rect = _bot.find_game_window(CONF.title_keyword, CONF.process_name)
    if rect is not None:
        log(f"游戏窗口已在 {rect} → 不重复拉起")
        return True
    if not CONF.launch_uri:
        log("没有游戏窗口，且 config.toml 没配 [launch].uri")
        return False
    if args.dry:
        log(f"[dry] 会拉起游戏: {CONF.launch_uri}")
        return True
    log(f"游戏没开 → 拉起: {CONF.launch_uri}")
    if not _bot.launch_game(CONF.launch_uri):
        log("拉起失败（协议没注册？检查桌面快捷方式「雷霆战机：集结」）")
        return False
    rect = _bot.wait_game_window(CONF.title_keyword, CONF.process_name,
                                 timeout=LAUNCH_TIMEOUT)
    if rect is None:
        log(f"等 {LAUNCH_TIMEOUT:.0f}s 仍没出现游戏窗口")
        return False
    log(f"游戏窗口出来了: {rect}")
    return True


# ---------------------------------------------------------------- 主流程
def run(sc: kit.Screen, args: kit.Args) -> bool:
    if sc.dry:
        log("[dry] 计划: 拉起(如需) → 关福利面板/弹窗 → 845x1521 贴左 → 启动页点继续 "
            "→ 关每日首充 → 累计登录领取 → 清活动弹窗 → 停在首页")
        close_welfare(sc)
        return True

    # 1) 微信侧福利面板/弹窗（概率出现）：先关掉，否则窗口收不到 845 宽
    if close_welfare(sc):
        log("福利面板/弹窗已关")

    # 2) 窗口标准尺寸 + 贴屏幕左侧
    if not fit_window(sc):
        sc.shot("start_fail_window")
        return False

    # 3) 启动页 → 首页
    if not enter_game(sc):
        return False

    # 4) 首充 + 每日登录 + 活动弹窗
    ok = clear_start_popups(sc)
    if not ok:
        sc.shot("start_fail_popups")
    return ok


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "daily_start", "每日首次启动（拉起→调窗口→进首页→关首充→领每日登录）", run,
        plan=PLAN, prefix="start_", lock_ttl=300, th=TH,
        prepare=prepare, default_timeout=420,
    ))
