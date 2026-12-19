"""kit 的首页层：首页判定 / 体力与组队弹窗清障 / goto_home

2026-12-08 从 wb/kit.py 拆出（原单文件 1767 行）。对外统一从 `wb.kit` 使用，
子模块名带下划线不对外；kit.py 只做门面 re-export。
"""
from __future__ import annotations


try:
    from pyautogui import FailSafeException
except Exception:                        # 无 GUI 环境(离线自检/CI) 的占位，永不抛出
    class FailSafeException(Exception):  # type: ignore[no-redef]
        pass


from . import _kit_core as _c
from . import nextup
from ._kit_core import *  # noqa: F401,F403  TH/log/nap/now/Result/CaseTimeout 等公共件

# goto_home 收尾时要能自愈「卡在广告页」：只用到 ads 里的两个纯读/点关函数。
# ads 不反向依赖 home（只在注释里提到 goto_home），不会循环。
from ._kit_ads import claim_if_present, close_ad_page  # noqa: E402
# ---------------------------------------------------------------- 首页


HOME_MARK = "stage_btn"     # 首页专属标志（nav_home 在寻宝/兑换/转盘子页也命中，不能用）
BACK_KEY = "ral_back"       # 子页通用返回键
HOME_CLOSE = "gd_close"     # 子页面板右上 X（面板类页面）
HOME_NAV = "nav_home"       # 「回首页」直达键（寻宝 hub 等页没有 ral_back, 只有它）
# 子页返回键同款兄弟(2026-10-11 补): 仓库/装备系页面**没有** ral_back/nav_home,
# 只有自己那款返回键 —— quick_advance 收尾因此被留在背包页, 连累下一个用例
# (friend_stamina 起点错乱)。goto_home 的后续候选。
BACK_KEY_MORE = ("eq_back", "wc_res_back", "vk_back", "cg_close", "gd_close")

# ⚠ 2026-10-25 新增: 「没有返回键的模态框」的通用右上 X。
#   实况: 快速进阶面板上点错弹「所选经验材料不足，无法快速进阶」(只有「选择经验」/
#   「快速扫荡」两个键 + 右上 X)，用例收尾时 goto_home 找不到真返回键 → 点了 0.906 的
#   假阳性(页面纹丝不动) → 停手把游戏**留在这个模态框上** → 后面 6 个用例一开跑就
#   「认不出的页面 → 中止」(2026-10-25 02:12~02:21 整批 code=1 就是这么来的)。
#   该 X 实测被 boss_flash_close 0.990 / sweep_close 0.992 命中。
POPUP_X = ("boss_flash_close", "sweep_close")
POPUP_X_TH = 0.93            # 偏高: 只在真有 X 图标时才点，免得把普通页面戳坏
# ⚠ 2026-10-15: 补 vk_back(秘钥工坊/虚空裂隙链) / cg_close(社区奖励面板X) /
#   gd_close(子页面板X) —— 这些子页/面板**有自己的**返回键或关闭键,
#   ral_back/nav_home 都不命中 → goto_home 无键可点 → 「找不到返回键, 停手」
#   → 游戏被留在该页 → **后续所有用例连坐**(用户反馈"一个用例又把后续的全部卡了")。


def _sig_of(img):
    """一帧的粗指纹(降采样均值, 只用来判断"画面有没有变")。"""
    if img is None or img.size == 0:
        return None
    h, w = img.shape[:2]
    step_y, step_x = max(1, h // 24), max(1, w // 24)
    return img[::step_y, ::step_x].astype("float32").mean(axis=(0, 1))


def _page_sig(sc: Screen):
    """页面粗指纹(仅用于判断"有没有换页", 不追求精确)。

    ⚠ 用途: goto_home 的 stuck 判定。旧版"点过 BACK_KEY 但没回首页"就算 stuck,
       但**逐层返回**(秘钥工坊→虚空裂隙→关卡页→首页)中间每一层都"没到首页",
       于是第一次点击后就被判假阳性、后面只用 nav_home —— 而那些子页 nav_home
       不生效 → 死循环 5 次、白耗 40s 后停手。(2026-10-15 用户日志实测)
    """
    return _sig_of(sc.grab())


def _sig_changed(a, b, tol: float = 6.0) -> bool:
    """两个页面指纹是否明显不同(阈值经验值: 同页噪声 <2, 换页 >15)。"""
    if a is None or b is None:
        return False
    return float(abs(a - b).max()) > tol


def is_home(sc: Screen) -> bool:
    return sc.find(HOME_MARK) is not None


# ------------------------------------------------ 体力购买弹窗（遗留弹窗的通用清障）
# ⚠ 2026-12-06: fs(免费体力)跑完后把「体力购买」弹窗留在了首页 —— 该弹窗**不压暗**首页,
#   stage_btn 满血可见 → is_home 判 True, 但弹窗把首页左侧「商城」入口整个盖住,
#   于是紧随其后的 free_sweep / free_gift 全报「找不到商城入口」
#   (logs/sweep_20261206-150330.log / gift_20261206-150346.log, 两张留证帧是同一张弹窗首页)。
#   收尾 close_popup 之所以漏掉: 广告层刚消失时弹窗还在淡入, X 模板得分没到闸门
#   → popup_open 判 False → 既不关弹窗, 也不认「业务页已回」。
#   现补一条只认标题的强判据(正样本 1.000 / 无弹窗帧 0.364, 2026-12-06 实测),
#   并让 goto_home 顺手清掉它 —— 任何用例的收尾/导航都能自愈, 不再连坐下一条。
STAMINA_TITLE = "stamina_title"   # 弹窗标题条「体力购买」
STAMINA_CLOSE = "stamina_close"   # 弹窗右上 X（美术轮换后实测 0.894）
STAMINA_AUX_X = "sweep_close"     # 同款蓝 X（弹窗内 0.993, 首页假阳性 ≤0.904）
STAMINA_TITLE_TH = 0.93
STAMINA_CLOSE_TH = 0.95
STAMINA_AUX_TH = 0.90
# 标题中心 → X 中心的固定偏移（2026-12-06 真帧: 标题中心(423,421), X 中心(725,414)）
STAMINA_X_FROM_TITLE = (302, -7)


# ⚠ 2026-12-08 新增: 「本次挑战只能获得 N 挑战币 / 是否继续挑战?」收益衰减提示框（真帧
#   shots/_act_act_no_panel.png）。无尽第 2 次闪击时弹出；它**没有右上 X**，只有「取消/继续」，
#   而闪击面板的 X 与该框同屏 → 旧清障（stamina_popup_open 单独认 X）把面板 X 当体力弹窗，
#   连点 200 次都无效 → 无尽 code=1，框一直留在屏上，紧随的 act/rw/cr 三条全被压暗挡住
#   （2026-12-08 09:57~10:19 晨跑四连挂）。
LOWCAP_TITLE = "wc_lowcap_title"   # 「本次挑战只能获得」/「是否继续挑战?」（变体 _v2）
LOWCAP_TH = 0.90                   # 该帧 0.953；首页/准备页/商城/其它弹窗均未命中
LOWCAP_GO = "cap_go"               # 「继续」（绿键，与挑战币上限框同款）
LOWCAP_CANCEL = "cap_cancel"       # 「取消」（蓝键）


def lowcap_popup_open(sc: Screen) -> bool:
    """「本次挑战只能获得 N 挑战币，是否继续挑战?」收益衰减提示框是否在场。"""
    return sc.find(LOWCAP_TITLE, th=LOWCAP_TH) is not None


def dismiss_lowcap_popup(sc: Screen, *, allow: bool = False, settle: float = 0.8) -> bool:
    """关掉收益衰减提示框：默认点「取消」（省钱），allow=True 点「继续」。

    返回是否处理过（点了按钮）。绝不盲点：标题在但按钮认不出 → 返回 False 并留证。
    """
    if not lowcap_popup_open(sc):
        return False
    if sc.dry:
        log(f"[dry] 会点「{'继续' if allow else '取消'}」关掉收益衰减提示框")
        return True
    hit = sc.find(LOWCAP_GO if allow else LOWCAP_CANCEL)
    if hit is None:
        log("收益衰减提示框在，但「取消/继续」没认出来 → 不盲点（留证）")
        sc.shot("lowcap_no_btn")
        return False
    sc.click(hit, f"收益衰减提示框-{'继续' if allow else '取消'}")
    _c.time.sleep(settle)
    return True


# ⚠ 2026-12-13 新增: 「快速进阶」详情页上的「尚未选择经验材料，无法进行快速进阶，
#   请先选择足够的经验材料。」弹窗（真帧 shots/_quickadv_fail_tab_armor.png）。
#   它盖在详情页上、**没有右上 X**（只有蓝「取消进阶」/ 绿「选择经验」两个键），
#   却带一枚通用蓝 X —— stamina_popup_open 的辅助判据(sweep_close)会把它误认成
#   「体力购买」→ 清障连点 X 20 次空转，quickadv 之后 star/endless/act/rw/cr/cs2
#   全部 code=1（2026-12-13 01:08~01:17 整批，留证帧逐像素相同 = 一直停在这个弹窗上）。
NOPICK_TITLE = "qa_nopick"     # 弹窗两行固定文案（真帧正验 1.000 / 141 张夹具帧 ≤0.75）
NOPICK_TH = 0.92
NOPICK_CANCEL = (281, 903)     # 蓝「取消进阶」中心（基准 845x1521 真帧实测）

def nopick_popup_open(sc: Screen) -> bool:
    """「尚未选择经验材料」弹窗在场？（盖在快速进阶详情页上、没有 X）"""
    return sc.find(NOPICK_TITLE, th=NOPICK_TH) is not None

def close_nopick_popup(sc: Screen, *, settle: float = 0.7) -> bool:
    """点蓝「取消进阶」关掉「尚未选择经验材料」弹窗（零消耗、不动任何材料选择）。

    返回是否处理过。⛔ 绝不点绿「选择经验」（会把流程推进到选料面板）。
    """
    if sc.dry:
        if nopick_popup_open(sc):
            log("[dry] 会点「取消进阶」关闭「未选经验材料」弹窗")
            return True
        return False
    if not nopick_popup_open(sc):
        return False
    sc.click_base(*NOPICK_CANCEL, "关闭「未选经验材料」弹窗(取消进阶)")
    _c.time.sleep(settle)
    return True

def stamina_popup_open(sc: Screen) -> bool:
    """「体力购买」弹窗是否在场：标题(强) / X(强) / 通用蓝 X(辅助)。"""
    if lowcap_popup_open(sc):
        # 收益衰减提示框的 X 与体力弹窗同款（都是面板右上 X）→ 不排除就会死点 X 空转到收尾
        return False
    if nopick_popup_open(sc):
        # 「未选经验材料」弹窗同样带通用蓝 X(sweep_close 0.99 命中) → 不清除排除条件
        # 就会被当成体力弹窗，死点被弹窗遮住的 X（2026-12-13 整批连坐的直接原因）
        return False
    if sc.find(STAMINA_TITLE, th=STAMINA_TITLE_TH) is not None:
        return True
    if sc.find(STAMINA_CLOSE, th=STAMINA_CLOSE_TH) is not None:
        return True
    return sc.find(STAMINA_AUX_X, th=STAMINA_AUX_TH) is not None


def close_stamina_popup(sc: Screen, *, retries: int = 2, settle: float = 0.7) -> bool:
    """关掉「体力购买」弹窗（零消耗）。返回是否点了关闭。

    ⚠ 弹窗不压暗首页 → 不关掉就会在 is_home 为 True 的情况下盖住商城入口,
      把后续用例连坐（见上面 2026-12-06 的教训）。
    """
    if sc.dry:
        if stamina_popup_open(sc):
            log("[dry] 会点 X 关闭「体力购买」弹窗")
            return True
        return False
    clicked = False
    for _ in range(max(1, retries)):
        if not stamina_popup_open(sc):
            return clicked
        x = sc.find(STAMINA_CLOSE, th=STAMINA_CLOSE_TH)
        if x is None:
            x = sc.find(STAMINA_AUX_X, th=STAMINA_AUX_TH)
        if x is None:                      # 标题在、X 没认出来 → 按标题固定偏移取 X
            t = sc.find(STAMINA_TITLE, th=STAMINA_TITLE_TH)
            if t is None:
                return clicked
            x = (t[0] + STAMINA_X_FROM_TITLE[0], t[1] + STAMINA_X_FROM_TITLE[1], t[2])
        sc.click(x, "关闭体力弹窗(清障)")
        clicked = True
        _c.time.sleep(settle)
    return clicked


# ⚠ 2026-12-16 新增: 「背包已满 50x/500」拦截层。
#   实况(2026-12-16 晨跑): 背包满时点「闪击」/转盘中心键都**不会**走正常流程 ——
#   弹的是「背包已满」拦截层，而三个闪击用例(boss_mode / laser_maze / meteor_trap)
#   和 free_turn 只认各自的对话框 → 干等 15~40s 全部 code=1
#   (logs/mtrap_20261216-092550.log / laser_20261216-092626.log / bossmode_20261216-091154.log /
#    turn_20261216-092832.log，四张留证帧是同一张 502/500 弹窗)。
#   清包是**收益动作**(卖矿/合成)，不消耗体力与次数 → 用例里可以直接跑，跑完回首页。
BAG_FULL = "bag_full"          # 「背包已满」大弹窗标题条

def clear_bag_if_full(sc: Screen, *, dry: bool | None = None) -> bool:
    """「背包已满」弹窗在场 → 跑仓库三步清理。返回是否真的清过。

    调用方约定: 清完游戏会回**首页**，原来所在的面板/卡页都会丢 → 必须重新导航。
    ⚠ 延迟导入 tools.cases.clear_bag: 它反向 import wb.kit，模块级导入会循环。
    """
    if sc.find(BAG_FULL) is None:
        return False
    from tools.cases.clear_bag import clear_if_full      # noqa: PLC0415  延迟导入防循环
    log("⚠ 检出「背包已满」→ 自动清背包(仓库三步)")
    st = clear_if_full(sc.rect, log, dry=sc.dry if dry is None else dry)
    log(f"背包清理结果: {st}")
    return st == "ok"

GROUP_POPUP_JOIN = "grp_join"   # 首页常显弹窗「无尽挑战赛」的「立即参加」（黄键）
GROUP_POPUP_X = "grp_x"         # 其右上角 X（等同「稍后参与」，不花钱、不消耗次数）
GROUP_POPUP_LATER = "grp_later" # 其左下「稍后参与」

# ⚠ 2026-10-28 新增: 「无尽限时小组赛」结算排行页（真帧 fixtures/_grp_rank_page.png）。
#   该页**既不是首页、也没有任何返回键**（实测 stage_btn 0.378 / ral_back 0.667 /
#   nav_home 0.513 / eq_back 0.532 / cg_close 0.732 / gd_close 0.633 / grp_x 0.797<0.93）
#   —— 唯一出口是页底「领取奖励」黄键。不点它 → goto_home 空转 5 轮(~57s)后
#   「找不到返回键，停手」，游戏被留在该页 → **后面所有用例连坐**。
#   2026-10-28 09:10~09:19 实测: 无尽模式收尾回首页后游戏自动弹出本页，
#   act/rw/cr 三条用例全部 code=1（5 张留证帧逐像素差 <1%，确认停在同一页）。
GROUP_RANK_TITLE = "grp_rank_title"   # 本页页标「无尽限时小组赛」（判页证据）
GROUP_RANK_CLAIM = "grp_rank_claim"   # 本页页底「领取奖励」（唯一出口 + 点击目标）
# ⚠ 2026-11-23 新增: 周一「本周超频装备」弹窗（真帧 shots/_wk_hyper_popup.png）。
#   周一随无尽挑战赛刷新，游戏会**叠两层**弹窗：底层「无尽挑战赛」（稍后参与/立即参加，
#   与小组赛同一壳），上层再压一张「本周超频装备」装备预告 —— 它把 grp_x 的位置
#   整个盖住，dismiss_group_popup 旧的「点 grp_x」够不到也关不掉 → 扫荡被双层弹窗卡死。
WK_HYPER_TITLE = "wk_hyper_title"   # 弹窗标题「本周超频装备」（判层证据，白字紫底）
WK_HYPER_GOTIT = "wk_hyper_gotit"   # 「知道了」黄键（点击目标）
# ↑ 2026-10-25 补: 弹窗**盖在快速扫荡面板上**时，「立即参加」的底色跟首页版不同，
#   实测分数掉到 0.83（模板含按钮周围的原背景）→ 旧的「立即参加 + X 双条件」判否，
#   于是 sweep_stage 英雄模式第 3 轮导航失败退场，当天还剩 3 次双倍奖励没用掉。
#   「稍后参与」是纯渐变蓝钮，跨底色稳定（同一帧 0.97+）→ 三选一的第二个身份证据。

# 2026-12-13 用户口径: 遇到「无尽挑战赛」自动弹窗**不再关掉**，改为当场点「立即参加」
#   参加掉；当前用例跑完后由批量跑器**插队**先跑这条用例（请求经 wb/nextup.py 落盘交给
#   父进程，见 wbtui.__main__._try_jump_endless）。
ENDLESS_CASE = "endless_world"
# 「立即参加」相对「稍后参与」的固定偏移（845 基准真帧实测 (602,1363)-(230,1365)=372,-2 /
#   (605,1356)-(236,1358)=369,-2）—— 弹窗盖在扫荡面板上时黄键会被压暗到 0.83~0.86 认不出，
#   而「稍后参与」是纯渐变蓝钮跨底色稳定 → 用它的命中点 + 偏移兜底定位黄键。
GROUP_POPUP_JOIN_OFF = (372, -2)
# 参加成功后游戏跳到的小组赛排行榜页（真帧 shots/_endless_grp_join.png: 页标
#   grp_rank_title 0.955 + 右上 X 0.962）—— 必须把它关掉，否则调用方（扫荡面板/首页）
#   被这层盖住，反而变成新的连坐源。
GROUP_JOIN_PAGE_PROBES = (GROUP_RANK_TITLE, GROUP_RANK_CLAIM, GROUP_POPUP_X,
                           GROUP_POPUP_JOIN, GROUP_POPUP_LATER, "claim_btn")


NOTICE_TITLE = "lg_notice_title"   # 更新公告标题「公告」
NOTICE_OK = "lg_notice_ok"         # 更新公告「我知道了」

def dismiss_update_notice(sc: Screen) -> bool:
    """「更新公告」弹窗 → 点「我知道了」关掉。

    ⚠ 2026-12-20 全量 31 例连环失败的真因: 点完启动页「点击立即启航」后, 游戏先弹一层
      **整屏更新公告**(12-03 版), 把首页整块盖住。它不在任何既有判据里 →
      ① daily_start 判「还没到启动页」空转 30 拍收 code=1;
      ② 其余 30 个用例死后继: 判层 unknown → goto_home 找不到返回键 → 逐个 code=1。
      留证 shots/_start_start_fail_no_splash.png 就是公告页。
    为什么放 kit 而不是只塞进 daily_start: 公告只在**当天第一次启动**之后出现一次, 但
      批量跑时哪个用例第一个撞上并不固定(daily_start 没跑/跑失败时也一样会撞)。
      放进 goto_home 才能对整批兜住。
    判据(双证据, 防止误点其它蓝键): 标题「公告」≥TH **且**「我知道了」≥TH 才算。
      已全库 154 张真帧反验: 标题 正例 1.000 / 最高 0.457; 按钮 正例 1.000 / 最高 0.652。
    """
    st = sc.look(NOTICE_TITLE, NOTICE_OK)
    if st.get(NOTICE_TITLE) is None or st.get(NOTICE_OK) is None:
        return False
    sc.click(st[NOTICE_OK], "更新公告「我知道了」")
    _c.time.sleep(0.9)
    return True

def dismiss_group_popup(sc: Screen, *, join: bool = True) -> bool:
    """首页常显的「无尽挑战赛（无尽限时小组赛）」自动弹窗 → **当场参加**（join=True）。

    ⚠ 这不是可选优化：该弹窗会盖住首页标志(stage_btn)与通用返回键，导致
      is_home() 判否 + goto_home() 找不到返回键直接 "停手" —— 2026-10-09 实测
      boss_mode 收尾与 sweep_stage 收尾都因此卡住（活动开启后会周期性自动弹）。
    判据（避免误关其它弹窗）：右上角 X ≥0.93，**且**「立即参加 / 稍后参与」任一 ≥0.90。
    「且」不能省：X 是一张通用白 ✕，单看它会误关设置页/详情页。
    ⚠ 2026-10-25：弹窗盖在扫荡面板上时「立即参加」只 0.83 → 加「稍后参与」当第二证据
      （见 GROUP_POPUP_LATER 注释）。

    2026-12-13 用户口径: 以前遇到就点 X（=「稍后参与」，当天参赛次数白扔），现在改成
      **点「立即参加」**；参加成功后落两份状态（wb/nextup.py）:
        ① .endless_join.done 记今天的日期 —— 同一活动每日只自动参加一次，之后遇到只关窗
        ② .endless_next.json 插队请求 —— 父进程（wbtui 批量跑器）在本用例结束后
           先把「无尽模式-世界竞赛」提到队列下一位
      当前用例本身就是 endless_world 时不写请求（它已经在跑，插队只会白烧 💎20/次）。
      join=False 只给「明确只想清障」的调用方用，保持旧行为。
    """
    # ⚠ 2026-11-23（周一实测）：周一随无尽挑战赛刷新会**先叠一层「本周超频装备」**，
    #   它把 grp_x 盖住 → 必须先点「知道了」剥掉上层，再回到原判据关下层
    #   （标题+黄键双证据：「知道了」与「领取奖励」等黄键同构，单看会串台）。
    hyper = sc.look(WK_HYPER_TITLE, WK_HYPER_GOTIT, th=0.90)
    if hyper.get(WK_HYPER_TITLE) is not None and hyper.get(WK_HYPER_GOTIT) is not None:
        sc.click(hyper[WK_HYPER_GOTIT], "关闭「本周超频装备」弹窗(知道了)")
        _c.time.sleep(0.8)
        return True            # 下层「无尽挑战赛」留给调用方的重试循环按原判据关
    st = sc.look(GROUP_POPUP_JOIN, GROUP_POPUP_LATER, GROUP_POPUP_X, th=0.90)
    x = st.get(GROUP_POPUP_X)
    if x is None or x[2] < 0.93:
        return False
    if st.get(GROUP_POPUP_JOIN) is None and st.get(GROUP_POPUP_LATER) is None:
        return False
    day = _c.time.strftime("%Y-%m-%d")
    if sc.dry:
        if join:
            log("[dry] 遇到「无尽挑战赛」弹窗 → 计划点「立即参加」"
                "（当前用例结束后插队跑 无尽模式-世界竞赛）")
        else:
            log("[dry] 会点 X 关闭「无尽挑战赛」弹窗")
        return True
    if not join:
        sc.click(x, "关闭「无尽挑战赛」弹窗(稍后参与)")
        _c.time.sleep(0.8)
        return True
    if nextup.joined_today(day):
        # 今天已自动参加过 → 再点「立即参加」只是白占「今日剩余次数」，只关窗
        sc.click(x, "关闭「无尽挑战赛」弹窗(今日已参加)")
        _c.time.sleep(0.8)
        return True
    hit = _popup_join_hit(sc, st)
    if hit is None:                       # 黄键与蓝键都没认出来 → 不盲点
        return False
    if _join_group_popup(sc, hit):
        nextup.mark_joined(day)
        _request_endless(day)
        return True
    # 参加没成功（点击被吞/淡入未齐）→ 退回关闭，别让弹窗继续盖住调用方的页面
    log("⚠ 参加没成功 → 退回点 X 关闭（不记参加状态、不插队）")
    x2 = sc.find(GROUP_POPUP_X, 0.90)
    if x2 is not None and x2[2] >= 0.93:
        sc.click(x2, "关闭「无尽挑战赛」弹窗(参加失败退路)")
        _c.time.sleep(0.8)
        return True
    return False


def _popup_join_hit(sc: Screen, st: dict):
    """取「立即参加」的点击点：模板命中优先；被压暗认不出时用「稍后参与」+固定偏移兜底。"""
    j = st.get(GROUP_POPUP_JOIN)
    if j is not None:
        return j
    later = st.get(GROUP_POPUP_LATER)
    if later is None:
        return None
    k = sc.w / 845.0                     # 偏移量按基准 845 宽标定 → 换到当前客户区
    return (round(later[0] + GROUP_POPUP_JOIN_OFF[0] * k),
            round(later[1] + GROUP_POPUP_JOIN_OFF[1] * k), later[2])


def _join_group_popup(sc: Screen, join_hit) -> bool:
    """点「立即参加」→ 关掉参加后弹出的排行榜页。返回是否真的参加上了。

    参加成功后游戏从弹窗跳到「无尽限时小组赛」排行榜页（真帧 shots/_endless_grp_join.png）。
    该页只是排行榜：页标 grp_rank_title + 右上 X 双证据才点（单看 X 会误关设置页/详情页）。
    弹窗仍在屏 = 这一下被吞/淡入未齐 → 返回 False（由调用方退回点 X，不写任何状态）。
    """
    sc.click(join_hit, "立即参加（无尽挑战赛）")
    joined = False
    last = None
    for _ in range(5):
        _c.time.sleep(1.3)
        st = sc.look(*GROUP_JOIN_PAGE_PROBES, th=0.90)
        last = st
        if st.get("claim_btn") is not None:            # 参加后若弹「恭喜获得」→ 领取
            sc.click(st["claim_btn"], "领取（参加无尽挑战赛）")
            joined = True
            continue
        if st.get(GROUP_RANK_CLAIM) is not None:       # 结算排行页无返回键 → 领取奖励离页
            sc.click(st[GROUP_RANK_CLAIM], "领取奖励（离开小组赛结算页）")
            joined = True
            continue
        if st.get(GROUP_RANK_TITLE) is not None and st.get(GROUP_POPUP_X) is not None:
            sc.click(st[GROUP_POPUP_X], "关闭小组赛排行榜（参加完成）")
            joined = True
            continue
        if st.get(GROUP_POPUP_JOIN) is not None or st.get(GROUP_POPUP_LATER) is not None:
            continue                                   # 弹窗还在 → 再等一拍（点击被吞/淡入）
        joined = True                                  # 弹窗消失 = 参加成功（页面已推进）
        break
    if not joined and last is not None and (last.get(GROUP_POPUP_JOIN) is None
                                            and last.get(GROUP_POPUP_LATER) is None):
        # 最后一拍弹窗已不在屏（只是没认出排行榜页）→ 也算参加上了
        joined = True
    if joined:
        sc.shot("endless_joined")
    if not joined:
        log("✗ 点了「立即参加」但弹窗没消失（点击被吞/淡入未齐？）")
    return joined


def _request_endless(day: str) -> None:
    """落一条插队请求：本用例结束后先跑「无尽模式-世界竞赛」。

    当前用例本身就是它时不写 —— 已经在跑，再排一次只会白烧 💎20/次。
    """
    cur = getattr(_c.CURRENT, "case", None)
    if cur == ENDLESS_CASE:
        log("已是「无尽模式-世界竞赛」本身 → 不再请求插队")
        return
    ts = nextup.request(ENDLESS_CASE, day=day, by=cur or "")
    log(f"已请求插队: 本用例结束后先跑「无尽模式-世界竞赛」(ts={ts:.0f})")


def claim_group_rank(sc: Screen, *, th: float = TH_STRICT) -> bool:
    """「无尽限时小组赛」结算排行页 → 点页底「领取奖励」离开该页。

    为什么必须单列一条（不能靠通用返回键）:
      该页没有 stage_btn(0.378)/ral_back(0.667)/nav_home(0.513)/grp_x(0.797<0.93)
      → goto_home 无键可点，空转 5 轮后「停手」，把游戏留在该页 →
      **后面所有用例连坐**（2026-10-28 09:10~09:19 act/rw/cr 三连 code=1 的根因）。
      触发时机: 无尽模式收尾回到首页后，游戏会**自动弹出**本页（小组赛结算）。

    判据是**双证据**（页标 + 页底黄键）: 「领取奖励」四个字在活动页/奖励中心也有，
      单看它会误点；页标「无尽限时小组赛」是该页独有（负例最高 0.643）。
    单击是纯领奖，不消耗次数、不花钱；领完通常会弹「恭喜获得」，
      由 goto_home 的 claim_if_present 接手。
    """
    st = sc.look(GROUP_RANK_TITLE, GROUP_RANK_CLAIM, th=th)
    title, btn = st.get(GROUP_RANK_TITLE), st.get(GROUP_RANK_CLAIM)
    if title is None or btn is None or title[2] < th or btn[2] < th:
        return False
    sc.click(btn, "领取小组赛奖励(离开结算页)")
    return True


def close_result_page(sc: Screen, *, th: float = 0.86) -> bool:
    """「挑战完成」结算页 → 点确定键离开；返回**该页是否在场**（是否处理过）。

    ⚠ 2026-12-09 新增（当天 10:10~10:38 五连挂的根因）:
      战队 BOSS 征讨打完停在结算页（挑战完成 / 确定结算 / 放弃本局），该页
      **没有任何返回键** → 旧 goto_home 空转 5 轮后「找不到返回键，停手」，
      游戏被留在这页 → 紧随的 cs/star/endless/act/rw/cr 全部 code=1。
      用例自己收尾失手（点空/按钮淡入未齐）就会把整批连坐，所以收尾层必须有兜底。

    分流（按**页标**，不按按钮）:
      gb_done（战队 BOSS）→ gb_ok「确定结算」
      cr_done（虚空讨伐）  → cr_exit_team「退出队伍」→（下一拍由 cr_ok 收尾）
      只有「继续」键的闪击结算页 → boss_result_next
    阈值 0.86 能分清两套皮（gb 帧上 cr_done 0.72 / cr 帧上 gb_done 0.43，实测）。
    绝不点「放弃本局」：cr_exit_team 在 gb 帧上只 0.709 < 0.86，串不到那个键。
    """
    st = sc.look("gb_done", "cr_done", "gb_ok", "cr_exit_team", "cr_ok",
                 "boss_result_next", th=th)
    gb = st.get("gb_done")
    cr = st.get("cr_done")
    if gb is None and cr is None:
        return False
    if sc.dry:
        log("[dry] 会点 结算页确定键 离开结算页")
        return True
    order = ("gb_ok",) if gb is not None else ("cr_exit_team", "cr_ok")
    if gb is None:
        order = order + ("boss_result_next",)
    for nm in order:
        if st.get(nm) is not None:
            sc.click(st[nm], f"结算页确定键({nm}，离开结算页)")
            return True
    # 标题已出、按钮还在淡入（实测结算页按钮比标题晚 ~15s 才齐）→ 不算处理完，等下一拍
    log("结算页在场但确定键还没淡入 → 下一拍再看")
    return True

def _popup_x(sc: Screen):
    """找「没有返回键的模态框」右上角 X（见 POPUP_X 注释）；没有就返回 None。"""
    st = sc.look(*POPUP_X)
    best = None
    for nm in POPUP_X:
        h = st.get(nm)
        if h is not None and h[2] >= POPUP_X_TH and (best is None or h[2] > best[2]):
            best = h
    return best


def goto_home(sc: Screen, *, tries: int = 5, wait: float = 0.7) -> bool:
    """尽力回首页：点通用返回键，直到首页标志出现。dry 模式只记录。

    2026-10-10 补 nav_home 回退: 寻宝 hub 等页**没有** ral_back(只有「回首页」直达键)
    → 旧版回不去、游戏被留在半路，下一个用例起点错乱(free_rally/ free_treasure 全被
    连累)。ral_back 找不到就试 nav_home(子页 0.975+, 首页标志 stage_btn 已先行拦截)。
    2026-10-11: 找不到返回键不再立即放弃 —— 领取/转场动画期间所有键都检不到
    (claim_reward 收尾实测: 2s 后页面自己就回首页了) → 等一拍再找, 连续找不到才停手。
    2026-10-11 再修: BACK_KEY 点击无效就换 nav_home —— 寻宝 hub 的底部页签布局
    没有真返回键, ral_back 在 (728,1439) 假命中 0.967 实际是页签栏(free_treasure
    收尾连点 5 次全在切页签, 死活出不去; nav_home (86,216) 0.980 才是正路)。
    """
    stuck = False     # 上层键点过但**页面毫无变化**(命中可能是当前页的假阳性)
    last_sig = None   # 上次点击**前**的页面指纹(用于判断这次点击是否真起作用)
    for i in range(tries):
        # 收益衰减提示框（无尽闪击后遗留）会压暗整页 → 先点「取消」清掉（2026-12-08）
        if not sc.dry and dismiss_lowcap_popup(sc):
            stuck = False
            _c.time.sleep(wait)
            continue
        # 遗留的「体力购买」弹窗**不压暗**首页(is_home 照样 True)却盖住商城入口 → 必须先清
        if not sc.dry and close_nopick_popup(sc):
            # 「未选经验材料」弹窗盖在快速进阶详情页上、没有 X → 先点「取消进阶」回详情页，
            # 下一拍才能找到详情页 X / 返回键（不清它就会一直卡到 tries 用完、连坐后续用例）
            stuck = False
            _c.time.sleep(wait)
            continue
        if not sc.dry and close_stamina_popup(sc):
            stuck = False
            _c.time.sleep(wait)
            continue
        if is_home(sc):
            if i:
                log("已回首页")
            return True
        if dismiss_group_popup(sc):
            stuck = False
            continue
        if close_ad_page(sc):      # 广告页(看完没关) → 点「关闭」；不处理就找不到返回键、直接停手
            stuck = False
            continue
        if claim_if_present(sc):   # 「恭喜获得」结算页 → 点「领取」(不领也是死路: 没返回键)
            stuck = False
            continue
        if claim_group_rank(sc):   # 「无尽限时小组赛」结算页 → 点「领取奖励」(该页无任何返回键)
            stuck = False
            _c.time.sleep(wait)
            continue
        if dismiss_update_notice(sc):   # 更新公告(整屏盖住首页) → 点「我知道了」
            stuck = False
            _c.time.sleep(wait)
            continue
        if close_result_page(sc):  # 「挑战完成」结算页 → 点确定键(该页无任何返回键，卡住就连坐后续用例)
            stuck = False
            _c.time.sleep(wait)
            continue
        if sc.dry:
            log(f"[dry] 会点 返回键({BACK_KEY}) 回首页")
            return True
        # ⚠ 关键(2026-10-15): 只要**页面变了**就说明上一下点击有效 ——
        #   逐层返回时中间每一层都"不在首页", 不能因此判成假阳性而弃用 BACK_KEY。
        sig = _page_sig(sc)
        if _sig_changed(last_sig, sig):
            stuck = False
        if stuck:
            # 上一拍点了页面**毫无变化** → 大概率是「既没返回键、页面也认不出」的模态框
            # (如「所选经验材料不足」) → 试通用右上 X（只在卡住时才多花这一次抓屏匹配）
            x = _popup_x(sc)
            if x is not None:
                last_sig = sig
                sc.click(x, "关闭弹窗(通用 X)")
                _c.time.sleep(wait)
                continue
        # ⚠ 性能: sc.find 每次都会**重新抓屏**, 旧版这里 5 个候选各抓一次 × 5 轮
        #   = 25 次全图匹配 → 实测每个用例开头白耗 **50s**。改用 look 一次抓屏批量查。
        cands = (HOME_NAV, *BACK_KEY_MORE) if stuck else (BACK_KEY, HOME_NAV, *BACK_KEY_MORE)
        st = sc.look(*cands)
        back = None
        for nm in cands:          # 按优先级取第一个命中(BACK_KEY 优先)
            if st.get(nm) is not None:
                back = st[nm]
                break
        if back is None:
            if i >= tries - 1:
                sc.shot("goto_home_stuck")     # ⭐ 留证: 下次能看清到底卡在哪页
                log("[warn] 找不到返回键，停手（请手动回首页）")
                return False
            _c.time.sleep(wait)
            continue
        last_sig = sig       # 记住"点击前"的指纹
        sc.click(back, f"返回(第{i + 1}次)")
        stuck = True
        _c.time.sleep(wait)
    return is_home(sc)


