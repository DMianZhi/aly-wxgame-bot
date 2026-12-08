#!/usr/bin/env python
"""用例: 兑换码（工具箱小程序批量复制今日失效码 → 游戏内「设置/兑换」逐个兑换）。

链路（用户口径 2026-10-13）
    ① 工具箱小程序「Yang昜工具箱」→ 确保停在「兑换码」列表页
    ② 底部「批量复制」→ 弹窗里「新增」与「今日失效」**默认已勾选** → 点「复制所选内容」
    ③ 读剪贴板（形如 `今日新增兑换码： A, B` + `今日失效兑换码： C, D`）→ 解析出码列表
    ④ 回游戏：首页 → 齿轮(设置) → 兑换 → 【逐码】输入框输入 → 点「兑换」→ 关结果弹层
    ⑤ 关设置面板 → 回首页

⚠ 硬约束 / 踩过的坑（都实测过）
  - 小程序窗口**加载期宽度不稳**（实测 728 → 稳定后 1455）：必须等尺寸连续两次一致
    再动手，否则点击全落在错位画布上（第一次点「雷霆兑换码」没反应就是这个原因）。
  - 小程序是**页面栈**：当前页渲染在客户区**右半**（内容 728 宽，落在 x≈728..1455），
    左半是上一个页面的残留帧。所以「兑换码页」上的按钮坐标带 +728 的偏移。
  - 小程序与游戏**同一进程**（pid 相同，两个 HWND）→ 每次点击前必须切前台，
    wb.bot._guard_click 已内建（SetWindowPos 提 z 序 + 重试 SetForegroundWindow）。
  - 剪贴板是唯一数据通道：点「复制所选内容」后**轮询**剪贴板变化，不能写死 sleep。
  - 2026-12-05 起取码全程改「模板定位 + 判弹窗 + 重试」：工具栏「批量复制」、弹窗标题、
    蓝钮三件套模板（templates/rd_tool_batch|rd_batch_title|rd_copy_btn.png，由
    tools/crop/crop_rdbatch.py 裁）。死坐标 + 固定 0.8s 等待会把「弹窗没渲染完」当成
    「点击未生效」，一下打空就整轮取码失败（rd_20261205-140233.log）。
  - 窗口尺寸与实测不一致时按比例换算（本机实测：游戏 826x1503 / 小程序 1455x1369）。
  - 兑换结果弹层未知：成功/失败/重复都要兜住并关掉，不因单个码失败中断整轮。

坐标来源: 本机实测客户区坐标（2026-10-13），随窗口尺寸按比例换算。
    NOTE 游戏侧坐标为「比例换算」口径（x·w/826, y·h/1503），已与 wb.bot.ref_to_client 一致。
"""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

# ⚠ 必须插在 import wb 之前: 批量跑器用「脚本路径」方式启动(python tools/cases/x.py)，
#   此时 sys.path[0]=tools/cases → 不加这行会 ModuleNotFoundError: No module named 'wb'
#   (2026-10-14 批量跑 [10/10] 实测炸在这里；用 -m 方式跑不会暴露)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import bot, kit  # noqa: E402
from wb.kit import log, nap  # noqa: E402

# ---- 实测基准尺寸 ------------------------------------------------
GAME_W, GAME_H = 826, 1503          # 游戏客户区（实测）
# ⚠ 2026-10-14 复测更正: 小程序**真实窗口宽 731**（≈ TOOL_PANE 728）。旧值 1455 把
#   「小程序窗口 + 右侧游戏区」一起抓进来了（grab_window 拓超）→ 按 1455 换算时 x 被
#   缩掉一半（365 → 183），点入口打在空白上、永远进不了兑换码页（用户实跑多次失败的真因）。
#   实测：窗口稳定在 (731, 1369) at (917, 70)，且 100s 内不再变化。
TOOL_W, TOOL_H = 731, 1369          # 小程序客户区（实测，稳定态）
TOOL_PANE = 728                     # 小程序内容画布宽

TOOL_TITLE = "Yang昜工具箱"
TOOL_LNK = Path(r"C:\Users\21908\Desktop\Yang昜工具箱.lnk")   # 小程序桌面快捷方式
TOOL_WAIT = 75.0                    # 冷启动等待上限(微信拉起小程序 10~40s, 留足余量)

# ---- 小程序坐标（客户区实测，已含右半偏移）------------------------
# ⚠ 2026-10-14 全部重标（小程序真实窗口 731×1369）：旧值按误测的 1455 基准标注，
#   除 XY_HOME_CODE_ENTRY 恰好落在窗口内，其余 x 均 >731 → 永远点不到。
XY_HOME_CODE_ENTRY = (283, 707)     # 首页「雷霆兑换码」入口（单屏基准；仅模板未命中时兜底）
# ⚠ 2026-12-05 重标：工具栏是**横向排布的文字条**（提醒管理/批量复制/显使用/失效/设置/分享），
#   旧的 (268,1330) 落在「批量复制」右边缘、y 压在字底边（字形 1308..1331）→ 稍有抖动/换高度
#   就点空（rd_20261205-140233.log 就是点了半天没弹出批量复制层）。现在改由模板
#   rd_tool_batch 命中中心来点，这里的常量只作兜底，取实测字形中心。
XY_BATCH_COPY = (250, 1321)         # 底部工具栏「批量复制」字形中心（兜底）
XY_COPY_SELECTED = (377, 764)       # 弹窗「复制所选内容」蓝钮中心（兜底）
XY_BATCH_CLOSE = (377, 857)         # 弹窗「关闭」中心（兜底）

# ---- 游戏坐标（客户区实测 @826x1503）------------------------------
XY_SETTING = (745, 1226)            # 首页右下角齿轮(设置)
XY_EXCHANGE = (553, 908)            # 设置面板「兑换」
XY_INPUT = (422, 766)               # 兑换码输入框
XY_INPUT_DONE = (316, 864)          # 「输入文字」弹窗的「完成」（确认文字，弹窗关闭）
XY_CONFIRM = (424, 895)             # 绿色「兑换」键（弹窗关闭后原位）
XY_DLG_X = (724, 665)               # 兑换码弹窗右上 X（**模态**：必须先关，否则遮罩吃掉面板 X）
XY_PANEL_X = (750, 347)             # 设置面板右上 X

CODE_RE = re.compile(r"[0-9A-Za-z]{6,12}")
CLIP_MARK = "兑换码"
SENTINEL = "__rd_sentinel__"       # 复制前写入剪贴板的哨兵（见 batch_copy 注释）


# ---------------------------------------------------------------- 工具
def _px(xy: tuple[int, int], w: int, h: int, bw: int, bh: int) -> tuple[int, int]:
    """实测客户区坐标 → 当前客户区坐标（按比例换算）。"""
    return round(xy[0] * w / bw), round(xy[1] * h / bh)


# ---- 小程序布局自适应（单屏 / 左右分屏）------------------------------
# ⚠ 2026-10-14 用户说明：小程序**有时左右分屏、有时单屏**。内容画布位置会变：
#     · 单屏  ：窗口 ≈731 宽，内容铺满窗口              → 基准坐标直接用（偏移 0）
#     · 分屏  ：窗口 ≈1455 宽，内容只占窗口的**某一半**  → 整体平移 ±728
#   旧常量把两种布局混在一起（入口按左半标、底部按钮按右半标）→ 换模式就失效。
#   这里改成**运行时探测 + 统一平移**，并打日志便于事后核对真实模式。
RD_TW, RD_TH = 128, 98              # 「雷霆兑换码」入口模板尺寸（2026-10-15 重裁：小程序改版换位）
RD_ENTRY_CXY = (283, 707)           # 该模板在**单屏**下的命中中心（基准）
_OFF: tuple[int, int] = (0, 0)      # 内容画布相对基准的平移量（setup_layout 里定）


def _t(xy: tuple[int, int]) -> tuple[int, int]:
    """内容画布基准坐标 → 当前实测坐标（加上布局平移）。"""
    return xy[0] + _OFF[0], xy[1] + _OFF[1]


def detect_pane(sc) -> tuple[int, int]:
    """探测**工具页坐标**的平移量 (dx, dy)。

    2026-10-15 实测澄清（小程序**单屏/双栏两种布局都存在**，此前两版注释互相矛盾）：
      · 单屏 731   ：内容铺满窗口，入口与工具页同栏 → 偏移 (0,0)
      · 双栏 1455  ：**左栏=首页**（入口 283,707 ✓ 不变）、**右栏=内容页**
                     （实测「今晚失效」标签在 (1093,484)）→ 工具页坐标整体 +728
    ⚠ 入口点击已改**模板驱动**，不受这里偏移影响；本函数只管工具页坐标。
    """
    if sc.w >= 1300:                      # 双栏：内容页在右栏
        log(f"[layout] 窗口 {sc.w}x{sc.h} 双栏(左栏首页/右栏内容页) → 工具侧偏移({TOOL_PANE},0)")
        return TOOL_PANE, 0
    hit = sc.find("rd_home_entry", 0.92)
    if hit is not None:
        cx, cy = hit[0], hit[1]        # ⚠ find 返回的是**中心**坐标
        dx, dy = cx - RD_ENTRY_CXY[0], cy - RD_ENTRY_CXY[1]
        log(f"[layout] 窗口 {sc.w}x{sc.h} 单屏 入口模板命中中心({cx},{cy}) → 偏移({dx},{dy})")
        return dx, dy
    log(f"[layout] 窗口 {sc.w}x{sc.h} 单屏(模板未命中) → 偏移(0,0)")
    return 0, 0


def setup_layout(sc) -> tuple[int, int]:
    """进入小程序后调一次：定下 _OFF，后续工具侧坐标全部走 _t()。"""
    global _OFF
    _OFF = detect_pane(sc)
    return _OFF


def tool_screen(dry: bool = False, wait: float = 20.0):
    """找小程序窗口；等它**稳定在就绪尺寸**（加载期会从窄变宽：728 → 1455）。

    wait: 最多等多少秒 —— 冷启动（刚拉起微信小程序）比就绪态久得多，故可调大。

    ⚠ 2026-10-14 踩坑（自动启动小程序后**必失败**的真因）：旧逻辑「尺寸连续两次一致就
      返回」会在**加载中间态 728 宽**上提前返回（728 能稳定好几秒且尺寸前后一致），
      于是坐标按 728 换算 → 点 (183,699) 打到空白（正确应 365）→ 永远进不了兑换码页。
      → 改为**必须达到就绪宽度**（TOOL_W 的 95%）才认，且仍需连续两次一致。
    """
    rect = None
    deadline = time.monotonic() + max(wait, 2.0)
    while time.monotonic() < deadline:
        cur = bot.find_game_window(TOOL_TITLE)
        if cur is None:
            if dry:
                break
            nap(1.0)
            continue
        # ⭐ 2026-10-15「明明有今晚失效」实跑失败真因：
        #   旧判据 cur.w >= TOOL_W*0.95(=694) 会把**加载中间态 728** 当就绪
        #   （双栏完整宽 1455）→ 只抓到左栏首页、永远看不到右栏的「今晚失效」标签。
        #   → 改为「尺寸稳定两次 **且内容可识别**」：认出首页入口或兑换码页标签才算就绪。
        if rect is not None and (cur.w, cur.h) == (rect.w, rect.h):
            probe = kit.Screen(cur, dry=True, prefix="rd_")
            if (probe.find("rj_expire_tag", 0.90) is not None
                    or probe.find("rd_home_entry", 0.92) is not None):
                return kit.Screen(cur, dry=dry, prefix="rd_")
        rect = cur
        nap(1.0)
    return kit.Screen(rect, dry=dry, prefix="rd_") if rect else None


def launch_tool(dry: bool = False) -> bool:
    """自动拉起工具箱小程序（双击桌面快捷方式）—— 用例应自己启动，别让人先手动开。

    ⚠ 2026-10-14 用户要求：批量跑时小程序没开就 code=1 失败，应自己启动。
    dry 模式只打印计划不真启动；快捷方式不存在则提示手动打开。
    """
    if not TOOL_LNK.exists():
        log(f"⚠ 桌面快捷方式不存在: {TOOL_LNK} → 请手动打开小程序")
        return False
    log(f"小程序未开 → 自动启动: {TOOL_LNK.name}")
    if dry:
        log("[dry] 跳过实际启动")
        return True
    try:
        os.startfile(str(TOOL_LNK))          # Windows: 交 shell 关联打开 .lnk
    except Exception as e:                   # noqa: BLE001
        log(f"⚠ 启动失败: {e}")
        return False
    return True


def close_tool(*, dry: bool = False) -> bool:
    """关掉工具箱小程序顶层窗口（取完码后不把第三方窗口留在桌面）。

    2026-11-27 用户要求: 会拉开第三方窗口的用例执行完要关掉。小程序窗口与游戏
    同进程但 HWND 独立，WM_CLOSE 只关它自己；没有窗口时幂等返回 True。
    """
    rect = bot.find_game_window(TOOL_TITLE)
    if rect is None:
        return True
    log(f"关闭工具箱小程序窗口 {rect}")
    ok = bot.close_window(rect, timeout=8.0, dry=dry)
    if not ok:
        log("⚠ 小程序窗口未关掉")
    return ok


def parse_codes(text: str) -> list[str]:
    """从剪贴板文本解析兑换码（去重、保序）。需要含「兑换码」标记。

    2026-12-05 实测：小程序弹窗默认**同时勾选「新增」与「今日失效」**，剪贴板变成
        今日新增兑换码： A, B
        今日失效兑换码： C, D
        #小程序:Yang昜工具箱
    旧实现只按首个「兑换码」切一刀取尾段（碰巧也能捞到两段，但两段标签混在一截里）；
    现在按「兑换码」逐段扫描，段内只取 6~12 位字母数字（中文段标题/#小程序尾巴自然滤掉）。
    """
    if CLIP_MARK not in text:
        return []
    out: list[str] = []
    for seg in text.split(CLIP_MARK)[1:]:
        for m in CODE_RE.findall(seg):
            if m not in out:
                out.append(m)
    return out


def codes_from_text(text: str) -> list[str]:
    """从任意文本取兑换码：优先按「兑换码」标记解析；否则按分隔符切分整段。

    两种写法都支持：
      - `今日失效兑换码： A, B, C`（小程序剪贴板原文）
      - `A, B, C`（--codes 直传的纯列表）
    """
    codes = parse_codes(text)
    if codes:
        return codes
    out: list[str] = []
    for tok in re.split(r"[,\s，、;；|]+", text):
        tok = tok.strip()
        if CODE_RE.fullmatch(tok) and tok not in out:
            out.append(tok)
    return out


def _open_batch_dialog(sc, tries: int = 3) -> bool:
    """点底部「批量复制」并**等弹窗真的出来**；没出来就再点（模板优先，坐标兜底）。

    ⚠ 2026-12-05 修（rd_20261205-140233.log / rd_20261204-090946.log）：
      旧实现点完批量复制只 sleep 0.8s 就去点「复制所选内容」。弹窗还在动画/未渲染完时
      这一下落在遮罩上 → 把弹窗关掉，剪贴板始终是哨兵 → 日志只能含糊地写「点击未生效」。
      现在：① 工具栏按钮走模板 rd_tool_batch 命中字形中心（旧死坐标压在字形右/下边缘，
      窗口高度抖一点就点空）；② 点完轮询 rd_batch_title / rd_copy_btn 确认弹窗出现，
      最多 3 轮，失败留证。
    """
    for i in range(1, tries + 1):
        hit = sc.find("rd_tool_batch", 0.88)
        if hit is not None:
            sc.click(hit, f"批量复制(模板·第{i}次)")
        else:
            sc.click_at(*_t(XY_BATCH_COPY), f"批量复制(坐标·第{i}次)")
        for _ in range(8):                       # 最多等 ~4s（小程序渲染慢时够用）
            nap(0.5)
            if (sc.find("rd_batch_title", 0.88) is not None
                    or sc.find("rd_copy_btn", 0.88) is not None):
                return True
        log("⚠ 批量复制弹窗没弹出来 → 再点一次")
    return False


def _poll_clip(pyperclip, wait: float) -> tuple[list[str], str]:
    """轮询剪贴板直到出现非哨兵内容；返回 (解析出的码, 最后读到的文本)。"""
    end = time.time() + wait
    last = ""
    while time.time() < end:
        nap(0.5)
        now = pyperclip.paste()
        if now and now != SENTINEL:
            last = now
            codes = parse_codes(now)
            if codes:
                return codes, last
    return [], last


def _close_batch_dialog(sc) -> None:
    """关「批量复制」弹窗：点「关闭」（兜底坐标）→ 用弹窗标题复查 → 没关掉就补点。

    ⚠ 「关闭」紧贴蓝钮下方、弹窗又是窗口居中布局，它的位置随窗口尺寸稳定，不值得单独
      裁模板；真正的风险是「没关掉」把小程序留在弹窗态，所以关完必须复查一次。
    """
    sc.click_at(*_t(XY_BATCH_CLOSE), "关闭批量复制弹窗")
    nap(0.8)
    if sc.find("rd_batch_title", 0.88) is not None:
        sc.click_at(*_t(XY_BATCH_CLOSE), "关闭批量复制弹窗(补)")
        nap(0.6)


def batch_copy(sc, wait: float = 8.0) -> list[str] | None:
    # 返回 None = 今日无失效码(正常)；[] = 复制失败；list = 拿到的码
    """批量复制「今日失效」码：开弹窗 → 点复制 → 轮询剪贴板 → 解析。

    ⚠ 判据**不能**用「内容 != 上一次」：同一天重跑时上轮已把同一批码写进剪贴板，
    内容相同 → 会被误判成「复制失败」直接退出（2026-10-13 实测踩到）。
    改法：先把剪贴板写成**哨兵值**，只要之后出现「含『兑换码』标记且能解析出码」
    的内容就认成功 —— 无论它是否与历史内容相同。

    ⚠ 2026-12-05 再加：点「复制所选内容」也要**验证 + 重试**（蓝钮走模板命中）。
      弹窗可能晚到、点击可能被吞；此时再点一次即可，不再一次定生死。
    """
    try:
        import pyperclip
    except Exception:                                   # pragma: no cover
        log("✗ 缺 pyperclip，无法读剪贴板")
        return []
    try:
        pyperclip.copy(SENTINEL)                        # 清场：屏蔽旧内容干扰
    except Exception:
        pass
    if not _open_batch_dialog(sc):
        log("✗ 连点 3 次也没弹出「批量复制」层（小程序 UI 可能改版）")
        sc.shot("batch_copy_no_dialog")
        return []
    codes: list[str] = []
    last = ""
    for attempt in range(1, 4):
        hit = sc.find("rd_copy_btn", 0.88)
        if hit is not None:
            sc.click(hit, f"复制所选内容(蓝钮·第{attempt}次)")
        else:
            sc.click_at(*_t(XY_COPY_SELECTED), f"复制所选内容(坐标·第{attempt}次)")
        codes, last = _poll_clip(pyperclip, wait)
        if codes:
            log(f"剪贴板拿到 {len(codes)} 个码: {', '.join(codes)}")
            break
        if last and CLIP_MARK in last:          # 复制成功但列表为空，不用再重试
            break
        log(f"⚠ 剪贴板还是哨兵（第{attempt}次复制没生效）→ 再点一次")
    _close_batch_dialog(sc)
    if codes:
        return codes
    # 2026-11-26 区分两种结局(rd_20261126-090914.log 前一律算失败):
    #   剪贴板已被小程序改写、带「兑换码」标记但解不出码 → 复制动作成功了，
    #     只是列表为空 → 今日无码可兑，正常结束(返回 None)；
    #   剪贴板仍是哨兵 → 复制压根没生效 → 留证，仍算失败。
    if last and CLIP_MARK in last:
        log("今日无失效兑换码（剪贴板已拿到列表头、列表为空）→ 跳过，不算失败")
        return None
    log("✗ 剪贴板未拿到兑换码（复制所选内容点击未生效）")
    sc.shot("batch_copy_fail")
    return []


def ensure_code_page(sc) -> bool:
    """确保小程序停在「兑换码」列表页：用「今晚失效」标签模板判页。

    ⚠ 2026-10-14 用户要求「用例自己启动小程序」后跏到的坑：自动启动后窗口很快出现，
      但**内容还在加载** —— 旧代码只点一次、只等 3s 就判失败（实跑点完只隔 2s 就报
      「看不到今晚失效标签」）。改为「点入口 → 轮询等标签就绪 → 没出来就再点」。
    """
    if sc.find("rj_expire_tag") is not None:
        log("小程序已在兑换码页")
        return True
    for attempt in range(3):
        tag = "雷霆兑换码" + ("" if attempt == 0 else f"·重试{attempt + 1}")
        # ⭐ 2026-10-15 用户反馈「点击错了，点到了活动时间线」：
        #   小程序改版后首页图标顺序变了（「雷霆兑换码」由第 3 位挪到第 2 位），
        #   硬编码 (365,700) 恰好压在「活动时间线」上 → 点进去 24s 找不到「今晚失效」→ 反复重试。
        #   改为**模板驱动**：命中入口模板就点模板中心；再用 x 区间校一遍，命中位置
        #   不在「第 2 格」范围内直接拒绝（宁可不点，也不能点错）。
        hit = sc.find("rd_home_entry", 0.92)
        if hit is not None:
            cx, cy = hit[0], hit[1]        # find 返回**中心**坐标
            if not (180 <= cx <= 400):
                log(f"⚠ 入口模板命中中心 x={cx} 不在首页第 2 格区间[180,400] → 拒绝点击(防点错)")
                return False
            sc.click_at(cx, cy, tag)
        else:
            log("⚠ 入口模板未命中 → 用基准坐标兜底")
            # ⚠ 入口恒在**左栏**，不能用 _t()（双栏时 _t 会加 +728 跑到右栏）
            sc.click_at(*XY_HOME_CODE_ENTRY, tag + "(基准)")
        for _ in range(12):                  # 最多等 ~24s（冷启动后小程序还在渲染）
            nap(1.1)
            if sc.find("rj_expire_tag") is not None:
                return True
        log("⚠ 已点入口但 24s 内没看到「今晚失效」标签 → 再试一次")
    return False


# ---------------------------------------------------------------- 游戏
def _g(xy: tuple[int, int], sc) -> tuple[int, int]:
    return _px(xy, sc.w, sc.h, GAME_W, GAME_H)


def open_redeem(sc) -> bool:
    """首页 → 齿轮(设置) → 兑换。返回是否打开兑换码弹窗。"""
    sc.click_at(*_g(XY_SETTING, sc), "设置(齿轮)")
    nap(1.4)
    sc.click_at(*_g(XY_EXCHANGE, sc), "兑换")
    nap(1.4)
    return True


def close_popups(sc) -> None:
    """处理兑换结果弹层。

    - 成功 → 全屏「恭喜获得」页，底部「领取」(claim_btn) → 点它收奖励；
    - 失败 → 提示弹层，绿「确认」与「兑换」同槽位 (424,895) → 点它关掉；
      ⚠ 失败文案**不止一种**（实测：「无效兑换码」/「无法重复使用同一个兑换码」）→ 两个模板都判；
    - 其他（稀有提示）→ popup_blue_x 兜底。

    ⚠ 漏判的后果是**连环失效**（2026-10-13 实测踩到）：弹层没被关掉，模态遮罩会把
      后续**每一轮**的点击全部吃掉 —— 表现为第 4~5 个码集体哑火、收尾回不了首页。
    本函数在无弹层时**幂等**（什么都不点），所以 redeem_one 开头也调一次清残层。
    """
    hit = sc.find("claim_btn", 0.90)
    if hit:
        sc.click(hit, "结果：领取(恭喜获得)")
        nap(0.8)
        return
    if sc.find_any(("rd_invalid_tag", "rd_repeat_tag"), 0.85)[0]:
        sc.click_at(*_g(XY_CONFIRM, sc), "结果：确认(兑换失败提示层)")
        nap(1.2)
        return
    hit = sc.find("popup_blue_x", 0.90)
    if hit:
        sc.click(hit, "结果：popup_blue_x")
        nap(1.2)


def redeem_one(sc, code: str, idx: int) -> bool:
    """输入一个码并点兑换；返回是否兑换成功（有「恭喜获得」页）。

    ⚠ 开头先 close_popups 清残层：上轮万一漏关（新文案/丢点击），模态遮罩会让本轮
      所有点击失效；无弹层时该函数幂等 → 安全。
    """
    close_popups(sc)                                # 清上一轮残留弹层（幂等）
    sc.click_at(*_g(XY_INPUT, sc), "兑换码输入框")
    nap(0.8)
    if not sc.dry and not bot.ime_english(sc.rect, sc.dry):
        log("⚠ 未能切换英文输入法（若输入冒出汉字，先手动切英文再跑）")
    bot.clear_text(sc.rect, sc.dry)                 # 弹窗会保留上一轮文字 → 必须先清
    bot.type_text(code, sc.rect, sc.dry, interval=0.08)
    nap(0.5)
    sc.click_at(*_g(XY_INPUT_DONE, sc), "输入弹窗「完成」")
    nap(1.0)
    sc.click_at(*_g(XY_CONFIRM, sc), f"兑换「{code}」")
    nap(1.4)
    ok = sc.dry or sc.find("claim_btn", 0.90) is not None
    sc.shot(f"redeem_{idx}_{code}_result")          # 留证结果弹层（成功/无效）
    close_popups(sc)
    sc.shot(f"redeem_{idx}_{code}_after")            # 关完成后补一张：可见输入框内容
    log(f"{'✓' if ok else '✗'} {code} → {'已兑换' if ok else '无效/重复'}")
    return ok


def close_panel(sc) -> None:
    """收尾：清结果弹层 → 关兑换码弹窗（模态）→ 关设置面板 → 复查弹层。

    ⚠ 两条实测教训（2026-10-13）:
      ① **顺序**：兑换码弹窗是模态，遮罩会把「设置面板 X」的点击吃掉 → 必须先关弹窗；
      ② 「无法重复」弹层漏判会连锁失效 → 收尾前先 close_popups 兜底清一次。
    ⚠ 不能拿 stage_btn 判「已回首页」：弹层是半透明遮罩，底下的「闯关模式」照样
      命中（实测 0.971 vs 正常 0.996）→ 会把残留弹层误判成已收尾。
    """
    close_popups(sc)                                # 兜底：清掉可能残留的结果弹层
    sc.click_at(*_g(XY_DLG_X, sc), "关兑换码弹窗")
    nap(1.0)
    sc.click_at(*_g(XY_PANEL_X, sc), "关设置面板")
    nap(1.2)
    still = (sc.find_any(("claim_btn", "rd_invalid_tag", "rd_repeat_tag"), 0.85)[0]
             or sc.find("popup_blue_x", 0.90) is not None)
    if still:
        log("⚠ 收尾仍见弹层 → 再关一轮")
        close_popups(sc)
        sc.click_at(*_g(XY_PANEL_X, sc), "关设置面板(补)")
        nap(1.2)


# ---------------------------------------------------------------- 主流程
def run(sc, args) -> bool:                              # noqa: C901
    # ① 取码：--codes 直传 优先；否则走小程序批量复制
    given = str(args.extra.get("codes") or "").strip()
    if given:
        codes = codes_from_text(given)
        log(f"--codes 直传 → {len(codes)} 个码: {', '.join(codes)}")
        if not codes:
            log("✗ --codes 里没解析出有效兑换码")
            return False
    else:
        # 2026-11-27: 取码路径无论成败都在 finally 里关掉小程序窗口
        failed = None
        try:
            tsc = tool_screen(args.dry)
            if tsc is None and not args.dry:
                if launch_tool(dry=False):
                    tsc = tool_screen(dry=False, wait=TOOL_WAIT)
            if tsc is None:
                if args.dry:
                    log("[dry] 小程序未开（实跑时会自动启动）→ 计划模式直接结束")
                    return True
                log("✗ 找不到工具箱小程序窗口（Yang昜工具箱）→ 请确认微信已登录")
                failed = "no_window"
            else:
                setup_layout(tsc)
                if not ensure_code_page(tsc):
                    log("✗ 未能进入小程序兑换码页（看不到「今晚失效」标签）")
                    failed = "no_code_page"
                else:
                    codes = batch_copy(tsc)
        finally:
            if not args.dry:
                close_tool()
        if failed is not None:
            return False
        if codes is None:
            return True                     # 今日无失效码，正常结束
        if not codes:
            return False
    if not args.all and len(codes) > args.max:
        log(f"仅处理前 {args.max} 个（共 {len(codes)} 个，--max/--all 可调）")
        codes = codes[:args.max]

    # ② 回游戏：设置 → 兑换 → 逐码
    if sc.find("stage_btn") is None and not getattr(args, "no_home", False):
        kit.goto_home(sc)
    open_redeem(sc)
    codes = codes[:args.max] if not args.all else codes
    ok = 0
    for i, code in enumerate(codes, 1):
        log(f"[{i}/{len(codes)}] 兑换 {code}")
        if redeem_one(sc, code, i):
            ok += 1
    close_panel(sc)
    if not args.no_back:
        kit.goto_home(sc)
    log(f"兑换流程完成：{ok}/{len(codes)} 个码兑换成功")
    return ok > 0


PLAN = """
取码: --codes 直传直接用；否则小程序「Yang昜工具箱」: 确保在兑换码页
底部「批量复制」→「复制所选内容」(今日失效默认勾选) → 读剪贴板解析码
回游戏: 首页 → 齿轮(设置) → 兑换
逐个码: 点输入框 → 输入 → 点「兑换」→ 关结果弹层
关设置面板 → 回首页
"""


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "redeem_code", "兑换码（小程序批量复制今日失效码 → 游戏内兑换）", run,
        plan=PLAN, prefix="rd_", lock_ttl=1800, default_max=20,
        extra_kv=("--codes",),
    ))
