#!/usr/bin/env python
"""用例: 虚空讨伐（集结战斗 · 快速加入 · 全自动局内）。

链路(2026-11-17 实探测图定版, 模板 cr_* 裁自 _probe_* 真帧):
    首页 --(stage_btn)--> 关卡页 --(stage_rift)--> 虚空裂隙页
    --(rift_crush)--> 虚空讨伐页(cr_title) --(cr_entry 集结战斗)--> 队伍列表
    --(cr_join 快速加入, **绝不创建队伍**)--> 房间 --(cr_prep 准备)--> 等房主出击
    等待 60s 仍未进局 → **先点「取消准备」**(cr_cancel) → 离开队伍(cr_leave→cr_ok)
    → 回到虚空讨伐页(只回上一级, **不回首页**) → 重复集结/加入/准备, 最多 5 轮

局内(~1s 一决策, 全部判据共用一帧):
    ① 开局摆位: **只横移/上移, 绝不往下拖**(2026-12-17 用户口径, 见 _enter_position)
    ② 特殊技能: 左下**上下两个技能框**(cr_skill_empty 定位槽位), 框内亮起(灰度均值>60)
       = 获取到 → 立刻点该框释放
    ③ 护盾技能: 右下角圆钮 —— **遇到危险就放**(2026-12-17 用户口径):
       中屏弹幕爆表(红色密度≥10) 或 **弹幕压到战机周围**(机周密度≥3) 都算危险,
       5.2s 冷却期间不重复点; 左下角爆弹(826 计数钮)绝不碰
    ④ 队友阵亡: 「救援中」标记(cr_rescue) → 把战机拖到标记下方(贴近复活)
    ⑤ 结算: cr_done 挑战完成 → 退出队伍(cr_exit_team→cr_ok) → 回虚空讨伐页收工

⚠ 战机位移是**相对拖拽**(雷霆战机系: 按住任意处拖动即移动战机) → 位移 = 目标 - 起点,
  起点必须落在此刻真实的战机上。**看不到战机就本拍不拖**(等下一拍重查) —— 用固定点
  当起点 = 每拍按同一个偏差偏移, 实跑 08:28 连 3 拍各向下 90px, 屏幕上就是「一直往
  下方拖动」。单次位移还截断到 MOVE_MAX_STEP, 起点偏一点也不会甩飞。
⚠ 槽位判据用**亮度**不用模板分: 空框是半透明深底(灰度 22~35), 填充后是白光/黄弹
  (104~255), 中间隔 3 倍; 模板分在动态背景上 0.52~0.94 摆动, 不可用。
⚠ 房间/队伍列表是压在虚空讨伐页上的**面板**(右上 X = cr_x, 阈值 0.92 ——
  0.833 会误中集结战斗黄键)。

用法:
    uv run python tools/cases/void_raid.py [--dry] [--max=N(覆盖今日场次目标)]
                                      [--timeout=秒(默认 5400, 最多 6 场)]
出击目标: 每天 3 场; 周六 6 场(--max 可覆盖)。每场之间最多 5 轮集结重试。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import bot  # noqa: E402
from wb import kit  # noqa: E402
from wb.kit import log, nap  # noqa: E402

TH = 0.86
TH_X = 0.92            # 面板 X: 0.833 会误中集结战斗黄键 → 抬高
TH_RESCUE = 0.82       # 救援中: 战斗内真命中 0.844~0.999 / 非战斗 ≤0.749
TH_SHIP = 0.72         # 战机: 静止 0.94~1.0 / 移动模糊 0.59~0.74 → 找不到就算了
TH_DONE = 0.85

REF = (845, 1521)
SRC = (807, 1511)      # 本批模板的量测帧

# ---- 局内槽位/按钮(基准坐标, 由 807x1511 实帧经 client_to_ref 换算)
SLOT_UP_TL = (68, 947)      # 上技能框左上(100x100 客户区裁片)
SLOT_GAP = 149              # 上下框间距(基准 px)
SKILL_XY = (754, 1272)      # 右下护盾技能键(局内圆钮中心) —— 只在导弹来袭时放
HOME_XY = (422, 1270)       # 「中间下方」目标点(战机停靠位)
SHIP_TPL = "cr_ship"
RESCUE_TPL = "cr_rescue"    # 绿字「救援中」(正在救)
RESCUE_NEAR = "cr_near"     # 红字「靠近救援」(等待救, 2026-11-17 实跑补充)

# ⚠ 2026-11-27 实锤: 原 cr_rescue/cr_near 模板 11-17 收割时裁错了区域 —— 一张是
#   纯星空背景、一张是粉色爆炸特效, **都没有文字**。暗色星空在战斗画面里到处
#   都是 → 局内「救援中」误命中不断(日志: 命中点 x 恒在 ~628、y 乱跳), 战机被
#   拖向随机天区, 永远贴不到真正阵亡队友, 还白白丢了驻位静止增伤。
#   坏模板已隔离 templates/_bad/; 同日实跑用 tools/maint/rescue_harvest.py 采帧
#   342 张, 从 rh_132011_0067.png 重收割真「救援中」绿字模板:
#     正例(含被弹幕半遮) 0.80~1.000 / 阴性帧(无标记) ≤0.778 → 阈值仍取 0.82,
#     偶漏一拍无碍(3s 后重查, 标记全程都在), 但绝不许误中乱拖机。
#   cr_near(红字「靠近救援」) 当日 3 场未出现样本, 仍停用; 两张模板各自独立启用。
from wb.cfg import TEMPLATE_PATH  # noqa: E402
RESCUE_OK = TEMPLATE_PATH(RESCUE_TPL).is_file()
NEAR_OK = TEMPLATE_PATH(RESCUE_NEAR).is_file()
_rescue_warned = False
BACK_SLOT = (727, 1448)     # 底部「返回」通用槽位(虚空裂隙链同源)

SKILL_PERIOD = 5.2          # 普通技能冷却节拍
SKILL_FIRST = 3.0           # 开场动画 3s 内点是空点
RED_MASS_TH = 10.0          # 中屏红色导弹密度「爆表」阈值(0~100 口径, 实测 0.8~12.8)
DANGER_NEAR_TH = 3.0        # 战机**周围**红色密度 → 弹幕已经压到脸上(危险)
DANGER_BOX_W = 460          # 机周检测框: 横向宽(基准 px)
DANGER_BOX_H = 300          # 机周检测框: 战机上方高度(基准 px)
DANGER_LOG_EVERY = 10.0     # 危险读数落日志的最小间隔(秒) —— 供下次实跑标定阈值
NUDGE_X = 28                # 开局预动: 纯横向轻推(基准 px), 纵向不动
MOVE_DEADZONE = 12          # 位移小于它就不拖(避免无意义拖拽)
MOVE_MAX_STEP = 160         # 单次拖拽最大位移(基准 px): 相对拖拽按起点算, 截断防甩飞
RESCUE_DY = 90              # 救援: 停在标记下方这么多(基准 px)
TICK = 1.0                  # 决策节拍: 每秒一次
WAIT_HOST = 60              # 等房主出击的最长秒数(面板收起前)
RAID_HANDOVER = 120         # 出击后过渡期预算(三选一/加载 → 进局)
PICK_XY = (423, 687)        # 三选一页中间卡中心(基准坐标, 2026-11-17 实拍量得)
FIGHT_TIMEOUT = 720         # 单局最长秒数
JOIN_ROUNDS = 5             # 每一场之间「集结→加入→准备」的最多重试轮数
BATTLES_WEEKDAY = 3         # 每日目标出击场次(周一~周五/周日)
BATTLES_SATURDAY = 6        # 周六翻倍


def _target_battles() -> int:
    """今天的出击目标场次: 周六 6, 其余 3(--max 可覆盖)。"""
    import datetime
    n = BATTLES_SATURDAY if datetime.date.today().weekday() == 5 else BATTLES_WEEKDAY
    log(f"今日出击目标: {n} 场" + ("(周六)" if n == BATTLES_SATURDAY else ""))
    return n

RED_LO = np.array((0, 150, 150), np.uint8)
RED_HI = np.array((12, 255, 255), np.uint8)


def _red_density(roi) -> float:
    """一块 ROI 内的红色像素密度(0~100)。"""
    if roi is None or roi.size == 0 or roi.shape[0] < 4 or roi.shape[1] < 4:
        return 0.0
    m = cv2.inRange(cv2.cvtColor(roi, cv2.COLOR_BGR2HSV), RED_LO, RED_HI)
    return float(m.mean()) * 100 / 255


def _red_mass(img) -> float:
    """中屏红色像素密度(0~100): 导弹弹幕越密越高。实测 0.8~12.8 摆动。"""
    h = img.shape[0]
    return _red_density(img[int(h * 0.20):int(h * 0.72)])


def _danger(img, ship_ref, w: int, h: int) -> tuple[bool, str]:
    """危险判定 → (是否危险, 读数说明)。危险 = 该放护盾技能了。

    2026-12-17 用户口径「遇到危险要点击技能」。旧版只有中屏红色密度 ≥10 才放,
    而实跑实测区间是 0.8~12.8 —— 10 几乎就是上限, 两场实跑**一次都没触发**,
    护盾全程没放。现在加**机周**判据: 以战机当前位置为中心取一块竖框(上方
    DANGER_BOX_H 高), 弹幕压进来就放 —— 远处弹幕不关我的事, 压到脸上才是危险。
    """
    red = _red_mass(img)
    if red >= RED_MASS_TH:
        return True, f"中屏弹幕爆表 {red:.1f}≥{RED_MASS_TH}"
    if ship_ref is None:
        return False, f"中屏 {red:.1f} / 机周 n/a(战机不可见)"
    sx = ship_ref[0] * w / REF[0]
    sy = ship_ref[1] * h / REF[1]
    bw, bh = DANGER_BOX_W * w / REF[0], DANGER_BOX_H * h / REF[1]
    x0, x1 = int(sx - bw / 2), int(sx + bw / 2)
    y0, y1 = int(sy - bh), int(sy + 40 * h / REF[1])
    near = _red_density(img[max(0, y0):max(0, y1), max(0, x0):max(0, x1)])
    if near >= DANGER_NEAR_TH:
        return True, f"机周弹幕 {near:.1f}≥{DANGER_NEAR_TH}(中屏 {red:.1f})"
    return False, f"中屏 {red:.1f} / 机周 {near:.1f}"


def _slot_filled(img, tl_client, wh_client) -> bool:
    """技能框是否已填充(获取到特殊技能): 框内心区灰度均值 > 60。

    空框 22~35 / 白光填充 255 / 黄弹填充 104 —— 判据余量 3 倍以上。
    """
    x, y = tl_client
    w, h = wh_client
    H, W = img.shape[:2]
    ix, iy, iw, ih = int(x + w * 0.12), int(y + h * 0.12), int(w * 0.76), int(h * 0.76)
    if ix < 0 or iy < 0 or ix + iw > W or iy + ih > H:
        return False
    inner = img[iy:iy + ih, ix:ix + iw]
    return float(cv2.cvtColor(inner, cv2.COLOR_BGR2GRAY).mean()) > 60


def _anchor_slots(sc: kit.Screen):
    """进局时定位两个技能框的**客户区**左上角。

    优先 cr_skill_empty / cr_skill_frame 模板锚定(窗口缩放免疫);
    模板不中 → 按基准坐标换算兜底。返回 [(tl, wh), ...] 上/下两框。
    """
    w, h = sc.w, sc.h
    wh = (max(8, int(100 * w / SRC[0])), max(8, int(100 * h / SRC[1])))
    # ⚠ 2026-11-17 实跑翻车: 空框模板可能命中的是**下框**(上框正被技能占用时),
    #   旧版直接拿它当上框 → 整体下移一棆8, 「下框」落到爆弹钮附近狂点。
    #   修: find_all 取**纵最上**的命中; 且与坐标法预期差超过一棆8格才采信, 否则走坐标兑底。
    hits = sc.find_all("cr_skill_empty", 0.85, max_hits=2)
    if not hits:
        hits = sc.find_all("cr_skill_frame", 0.85, max_hits=2)
    up = None
    if hits:
        top = min(hits, key=lambda t: t[1])
        cand = (int(top[0] - wh[0] / 2), int(top[1] - wh[1] / 2))
        expect = bot.ref_to_client(*SLOT_UP_TL, w, h)
        tol = int(wh[1] * 0.8)
        if abs(cand[1] - expect[1]) <= tol and abs(cand[0] - expect[0]) <= tol:
            up = cand
            log(f"技能框锚定(模板) 上框左上={up}")
        else:
            log(f"⚠ 模板锚点 {cand} 偏离预期 {expect} 超过 {tol}px → 不采信, 走坐标兑底")
    if up is None:
        up = bot.ref_to_client(*SLOT_UP_TL, w, h)
        log(f"技能框锚定(坐标兑底) 上框左上={up}")
    return [(up, wh), ((up[0], up[1] + int(wh[1] * 1.48)), wh)]
    up = bot.ref_to_client(*SLOT_UP_TL, w, h)
    log(f"技能框锚定(坐标兜底) 上框左上={up}")
    return [(up, wh), ((up[0], up[1] + int(SLOT_GAP * h / REF[1])), wh)]


def _find_ship(sc: kit.Screen, img=None):
    """找自己的战机(基准坐标); 找不到返回 None。

    img 传入时复用当前帧(局内每拍已经截了一张) —— 省一次全屏匹配。
    """
    hit = (bot.find_on_frame(img, SHIP_TPL, TH_SHIP) if img is not None
           else sc.find(SHIP_TPL, TH_SHIP))
    if hit is None:
        return None
    return bot.client_to_ref(hit[0], hit[1], sc.w, sc.h)


def _drag_to(sc: kit.Screen, src, tx: int, ty: int, why: str) -> bool:
    """把战机从 src 拖向基准坐标 (tx, ty); 返回是否真的拖了。

    ⚠ 战机是**相对拖拽**: 位移 = 目标 - 起点, 起点必须是此刻真实的战机位置。
      死区(≤MOVE_DEADZONE)不拖 —— 已经在目标附近就不动, 「非必要不移动」
      (停驻不动伤害更高); 单次位移截断到 MOVE_MAX_STEP —— 起点差一点也不会甩飞。
    """
    dx, dy = int(tx - src[0]), int(ty - src[1])
    dist = max(abs(dx), abs(dy))
    if dist <= MOVE_DEADZONE:
        log(f"{why}: 已在目标附近(Δ={dx},{dy} ≤ {MOVE_DEADZONE}px) → 不动")
        return False
    if dist > MOVE_MAX_STEP:
        k = MOVE_MAX_STEP / dist
        dx, dy = int(round(dx * k)), int(round(dy * k))
        log(f"{why}: 目标距 {dist}px 超过单步 {MOVE_MAX_STEP}px → 本拍只走 ({dx},{dy})")
    sx, sy = int(src[0]), int(src[1])
    log(f"{why}: 战机在 ({sx},{sy}) → 拖向 ({sx + dx},{sy + dy})")
    sc.drag_base(sx, sy, sx + dx, sy + dy)
    nap(0.4)
    return True


def _enter_position(sc: kit.Screen) -> None:
    """进局摆位: **只横移/上移, 绝不往下拖**(2026-12-17 用户口径)。

    实跑 08:27 战机在 (574,1209) 被拖到 (422,1298) —— 向下 89px; 08:35 更狠
    (370,970) → 1270 向下 300px。屏幕上就是「一进游戏就一直往下方拖」。现在:
      ① 预动只做**横向** ±NUDGE_X 轻推(触发「静止增伤」判定, 纵向位置不动);
      ② 驻位纵向取 min(当前 y, HOME_Y) —— 战机已经在下方就只横移, 不再往更下方去;
      ③ 战机模板找不到(开场动画/运动模糊) → **不拖**, 重试 3 次仍找不到就原地待命。
    """
    ship = None
    for _ in range(3):
        ship = _find_ship(sc)
        if ship is not None:
            break
        nap(0.6)
    if ship is None:
        log("开局: 战机不可见(开场动画/运动模糊) → 不拖拽, 原地待命")
        return
    # ① 预动: 纯横向轻推(朝屏幕中间那侧), 触发「停止不动伤害更高」的判定
    dirx = 1 if ship[0] < sc.w / 2 else -1
    _drag_to(sc, ship, ship[0] + dirx * NUDGE_X, ship[1], "开局预动(仅横向, 触发静止增伤)")
    # ② 驻位: 纵向只许上不许下
    cur = _find_ship(sc) or (ship[0] + dirx * NUDGE_X, ship[1])
    _drag_to(sc, cur, HOME_XY[0], min(HOME_XY[1], cur[1]), "开局驻位(中间下方·只上不下)")


PLAN = """[dry] 计划:
  首页→闯关模式→虚空裂隙→虚空讨伐→集结战斗→快速加入(绝不创建队伍)→准备
  → 等房主出击 60s; 超时: 取消准备→离开队伍→回虚空讨伐页(上一级)→重试, 最多 5 轮
  进局: 战机只**横移/上移**摆位(绝不往下拖) → 每秒决策:
    左下两技能框亮起→点框释放 | 救援中标记→拖战机贴近复活(看不到战机就不拖)
    遇到危险(中屏弹幕爆表/弹幕压到机周)→放右下护盾技能 | 战机停驻不动(伤害更高, 非必要不移动)
  结算: 挑战完成→退出队伍→回虚空讨伐页收工(不回首页)"""


def goto_crusade(sc: kit.Screen) -> bool:
    """任意页 → 虚空讨伐页(cr_title 在屏)。"""
    for _ in range(12):
        if sc.find("cr_title", TH) is not None:
            return True
        hit = sc.find("rift_crush", TH)
        if hit is not None:
            sc.click(hit, "虚空讨伐入口")
            nap(2.0)
            continue
        if sc.find("stage_rift", TH) is not None:
            sc.tap("stage_rift", th=TH, wait=2.0, label="虚空裂隙")
            continue
        if sc.find("vk_entry", 0.90) is not None:
            sc.tap("vk_entry", th=0.90, wait=2.0, label="虚空裂隙卡")
            continue
        if kit.is_home(sc):
            if not sc.tap("stage_btn", th=0.90, wait=2.5, label="闯关模式"):
                return False
            continue
        if not kit.goto_home(sc):
            return False
    return sc.find("cr_title", TH) is not None


def back_to_crusade(sc: kit.Screen) -> bool:
    """从房间/列表/结算退回虚空讨伐页(上一级), 绝不回首页。

    面板用右上 X 关; 页面用底部「返回」; 都不中再按返回槽位兜底。
    """
    for i in range(10):
        if sc.find("cr_title", TH) is not None:
            return True
        # 2026-11-17 实跑: 退出队伍后可能**直接回首页**(不是回到虚空讨伐页)
        # → 在首页别再按返回(槽位点的是闯关模式附近), 改走正向导航
        if kit.is_home(sc):
            log("退队后已回首页 → 走正向导航回虚空讨伐页")
            return goto_crusade(sc)
        x = sc.find("cr_x", TH_X)
        if x is not None:
            sc.click(x, f"面板 X ({i})")
            nap(1.2)
            continue
        b = sc.find("vk_back", 0.90)
        if b is not None:
            sc.click(b, "返回")
            nap(1.2)
            continue
        sc.click_base(*BACK_SLOT, "返回(槽位兜底)")
        nap(1.2)
    sc.shot("raid_back_fail")
    return sc.find("cr_title", TH) is not None


def dismiss_fast(sc: kit.Screen) -> bool:
    """关掉「操作过快，请稍后再进行尝试」弹窗(点它的绿色「确认」)。

    ⚠ 2026-11-27 实跑: 集结/准备/离队动作太密会弹这个模态, 挡住「准备」
    「离开队伍」「确认离开」全部键 —— 不点掉它, 后面的点击全打在遮罩上,
    还会被误判成「房主视角房间」。模板 cr_fast 从当日留证收割(自匹配 1.000,
    最差反例 0.481)。
    """
    f = sc.find("cr_fast", 0.85)
    if f is None:
        return False
    log("弹「操作过快」→ 点「确认」关掉")
    sc.click(f, "操作过快·确认")
    nap(1.2)
    return True


def leave_room(sc: kit.Screen) -> None:
    """离开队伍: 取消准备(若在准备态) → 离开队伍 → 确认 → 回虚空讨伐页。

    ⚠ 2026-11-27 实跑: 旧版离队**不验证结果** —— 「操作过快」弹窗挡掉
    「离开队伍」/确认键后人还在房里(甚至已被转让成房主), 后续轮次找不到
    「集结战斗」直接收工。现在最多 3 轮: 关弹窗 → 离队 → 确认 → 校验
    房间标识真的消失才算走掉。
    """
    for i in range(3):
        dismiss_fast(sc)
        # 2026-11-22: 房间可能被个人信息面板盖住 → 先关 X 再摸「离开队伍」
        x = sc.find("cr_x", TH_X)
        if x is not None:
            log("先关覆盖面板(X)")
            sc.click(x, "关闭覆盖面板")
            nap(1.2)
        c = sc.find("cr_cancel", TH)
        if c is not None:
            log("先点「取消准备」")
            sc.click(c, "取消准备")
            nap(1.2)
        lv = sc.wait("cr_leave", 6)
        if lv is None:
            break                       # 已不在房间
        sc.click(lv, "离开队伍")
        nap(1.0)
        dismiss_fast(sc)                # 离队也可能顶出「操作过快」
        ok = sc.wait("cr_ok", 6)
        if ok is not None:
            sc.click(ok, "确认离开")
            nap(1.5)
        ui = sc.look("cr_leave", "cr_room", fresh=True)
        if ui["cr_leave"] is None and ui["cr_room"] is None:
            break                       # 房间标识消失 = 真走掉了
        log(f"离队未生效(仍在房间) → 第 {i + 1} 轮重试")
    back_to_crusade(sc)


def _in_battle(sc: kit.Screen) -> bool:
    """进局判据: 局内技能框出现或已直接在结算页。"""
    if sc.find("cr_skill_frame", 0.85) is not None or sc.find("cr_skill_empty", 0.85) is not None:
        return True
    return sc.find("cr_done", TH_DONE) is not None


def wait_host(sc: kit.Screen) -> bool:
    """已点准备 → 等房主出击。

    ⚠ 2026-11-17 实跑修正: 房主出击**不是直接进战斗** —— 房间面板先收起,
    然后弹「三选一战机加成」页(三张卡, 卡面每轮都不同, 只认固定布局)。
    旧版只等局内技能框, 被这个过渡页坑到误判 60s 超时 → 在过渡页上点取消准备
    (无效) → 后续全乱。现在:
      ① 出击信号 = 准备/取消准备/房间标识同时消失(面板收起);
      ② 过渡期(120s)内若技能框迟迟不出现, 盲点中间卡(423,687)至多 3 次
        (卡面内容每轮变, 不做模板; 加载页/战斗场地上盲点无副作用);
      ③ 仍等不到进局才算超时 → 取消准备 + 离开队伍。
    """
    end = time.time() + WAIT_HOST
    seen_room = False
    launched = False
    gone = 0                 # 房间标识连续消失拍数
    host_gone = 0            # 准备/取消准备连续消失拍数(房主跑路转让)
    pick_left = 3
    next_pick = 0.0
    while time.time() < end:
        if _in_battle(sc):
            log("房主已出击 → 进局")
            return True
        dismiss_fast(sc)     # 「操作过快」会挡住全部房间键
        # cr_leave(离开队伍)在房间里常驻, 加入房间标识最稳
        ui = sc.look("cr_prep", "cr_cancel", "cr_room", "cr_leave", fresh=True)
        # ⚠ 2026-11-27 实跑: 等出击期间房主自己跑了, 房间转手给本号 —— 底部
        # 变「开始战斗」, 准备/取消准备都消失但房间还在, 白等满 60s; 更糟的是
        # 随后离队被「操作过快」挡掉, 人留在房主房间里直接收工。
        # 连续 3 拍: 房间还在 且 准备/取消准备都不在 → 被转让成房主 → 直接离队重排
        if seen_room and not launched:
            if ((ui["cr_room"] is not None or ui["cr_leave"] is not None)
                    and ui["cr_prep"] is None and ui["cr_cancel"] is None):
                host_gone += 1
                if host_gone >= 3:
                    log("房主已跑路, 房间转让给本号(无准备键) → 离队重排")
                    sc.shot("raid_host_transferred")
                    leave_room(sc)
                    return False
            else:
                host_gone = 0
        if (ui["cr_room"] is not None or ui["cr_cancel"] is not None
                or ui["cr_leave"] is not None):
            seen_room = True
            gone = 0
        elif seen_room and not launched:
            gone += 1
            # ⚠ 2026-11-22 实跑: 单帧全员未命中就判「面板收起」是假出击 —— 其实
            #   还在房间, 随后的三选一盲点正中玩家头像弹出个人信息面板, 后面全卡死。
            #   必须连续 3 拍(≈3s)房间标识全消失才算真出击。
            if gone >= 3:
                launched = True
                end = time.time() + RAID_HANDOVER   # 出击后另给过渡期预算
                log("房间面板已收起(连续3拍确认) → 房主已出击(等待进局/三选一)")
        if launched and pick_left > 0 and time.time() >= next_pick:
            # 盲点只许打在纯三选一/加载页; 房间或任何面板还在绝不盲点
            if ui["cr_leave"] is None and sc.find("cr_x", TH_X) is None:
                sc.click_base(*PICK_XY, "三选一·中间卡(盲点)")
                pick_left -= 1
                next_pick = time.time() + 6.0
        nap(1.0)
    log(f"等待 {WAIT_HOST}s 房主仍未出击 → 取消准备并退出重排")
    sc.shot("raid_host_timeout")
    leave_room(sc)
    return False


def battle_loop(sc: kit.Screen) -> bool:
    """局内 ~1s 一决策, 直到 cr_done(挑战完成)。超时 False。"""
    slots = _anchor_slots(sc)
    next_skill = time.time() + SKILL_FIRST
    last_ship = None      # 战机停下不动伤害更高 → 非必要绝不移动
    slot_cd = [0.0, 0.0]  # 每框释放后的冷却(秒戳)
    rot = 0
    t0 = time.time()
    last_danger_log = t0   # 危险读数落日志的上一次时刻(供下次实跑标定阈值)
    while time.time() - t0 < FIGHT_TIMEOUT:
        now = time.time()
        img = sc.grab(fresh=True)
        # 本拍战机位置(找不到就沿用上次已知位置) —— 危险判定与救援拖拽共用同一帧
        ship_now = _find_ship(sc, img) or last_ship
        if ship_now is not None:
            last_ship = ship_now
        acted = False
        # ① 特殊技能: 框亮即点(一拍只放一个); 每框释放后 6s 冷却, 防止亮帧未消退时狂点
        for i, (tl, wh) in enumerate(slots):
            if now < slot_cd[i]:
                continue
            if _slot_filled(img, tl, wh):
                sc.click_at(tl[0] + wh[0] // 2, tl[1] + wh[1] // 2,
                            f"特殊技能框释放({'上' if i == 0 else '下'})")
                slot_cd[i] = now + 6.0
                acted = True
                break
        # ② 护盾技能(右下): **遇到危险就放**(2026-12-17 用户口径)。危险 =
        #    中屏弹幕爆表 或 弹幕压到战机周围(见 _danger); 平时空过不点,
        #    也不重置冷却 —— 冷却好了正好接住下一波导弹。
        #    (2026-11-17 用户更正: 右下角是护盾, 不是普通技能; 左下角爆弹绝不能碰)
        if not acted and now >= next_skill:
            danger, why = _danger(img, ship_now, sc.w, sc.h)
            if danger:
                log(f"⚠ 危险({why}) → 放护盾技能(右下)")
                sc.click_base(*SKILL_XY, "护盾技能(右下)")
                next_skill = now + SKILL_PERIOD
                acted = True
            elif now - last_danger_log >= DANGER_LOG_EVERY:
                # 读数定期落日志: 阈值只能在真机上标定(离线没有真弹幕帧)
                last_danger_log = now
                log(f"危险读数: {why} (阈值 中屏{RED_MASS_TH}/机周{DANGER_NEAR_TH})")
        # ③ 轮值重查(一拍一个重活): 结算 / 救援 / 弹窗
        if not acted:
            rot = (rot + 1) % 3
            if rot == 0:
                if sc.find("cr_done", TH_DONE) is not None:
                    log("挑战完成 → 进结算")
                    return True
            elif rot == 1:
                r, which = None, None
                if RESCUE_OK:
                    r, which = sc.find(RESCUE_TPL, TH_RESCUE), RESCUE_TPL
                if r is None and NEAR_OK:
                    r, which = sc.find(RESCUE_NEAR, 0.88), RESCUE_NEAR
                if not RESCUE_OK and not NEAR_OK:
                    global _rescue_warned
                    if not _rescue_warned:
                        _rescue_warned = True
                        log("救援模板缺失 → 跳过救援检测, 待在驻位")
                if r is not None:
                    # ⚠ 2026-12-17 实跑: 战机模板找不到时旧版从固定点(中间下方)起拖 ——
                    #   相对拖拽 = 每拍按同一个偏差偏移(连 3 拍各向下 90px), 屏幕上就是
                    #   「一直往下方拖动」。现在看不到战机就**本拍不拖**(下一拍重查),
                    #   看得到才按真实起点拖; 目标点也封在屏幕内(别拖出底部)。
                    if ship_now is None:
                        log(f"队友阵亡({which}) → 战机不可见, 本拍不拖(等下一拍重查)")
                    else:
                        rx, ry = bot.client_to_ref(r[0], r[1], sc.w, sc.h)
                        ty = min(ry + int(RESCUE_DY * sc.h / REF[1]), int(REF[1] * 0.94))
                        _drag_to(sc, ship_now, rx, ty, f"队友阵亡({which})→贴近复活")
                    acted = True
            else:
                st = sc.look("boss_equipup_title", "boss_result_next", "boss_revive_diamond")
                if st["boss_equipup_title"] is not None:
                    ok = sc.find("boss_equipup_ok") or st["boss_equipup_title"]
                    sc.click(ok, "装备UP-确认")
                    acted = True
                elif st["boss_revive_diamond"] is not None:
                    sc.click(st["boss_revive_diamond"], "自己阵亡→复活")
                    nap(1.2)
                    acted = True
                elif st["boss_result_next"] is not None:
                    sc.click(st["boss_result_next"], "结算-继续")
                    nap(1.9)
                    acted = True
        # 保持 ~1s 节拍
        nap(max(0.2, TICK - (time.time() - now)))
    log(f"局内等待超时({FIGHT_TIMEOUT}s)")
    sc.shot("raid_fight_timeout")
    return False


def settle(sc: kit.Screen) -> bool:
    """结算页: 挑战完成 → 退出队伍(蓝键) → 确认 → 回虚空讨伐页(上一级, 不回首页)。"""
    done = sc.find("cr_done", TH_DONE)
    if done is None:
        log("不在结算页(无「挑战完成」)")
        return False
    sc.shot("raid_settle")
    # 2026-11-17 实跑: 结算页先出「挑战完成」标题, 按钮**延迟淡入**(实测 ~15s 后才齐)
    # → 必须等, 不能点完标题立刻找按钮
    ext = sc.wait("cr_exit_team", 20)
    if ext is None:
        log("结算页找不到「退出队伍」")
        sc.shot("raid_no_exit")
        return False
    sc.click(ext, "退出队伍")
    ok = sc.wait("cr_ok", 6)
    if ok is not None:
        sc.click(ok, "确认退出")
        nap(1.5)
    if not back_to_crusade(sc):
        log("[warn] 退出后未能回到虚空讨伐页")
        return False
    log("已回到虚空讨伐页(上一级) ✓")
    sc.shot("raid_done")
    return True


def one_attempt(sc: kit.Screen) -> bool | None:
    """一轮「集结→快速加入→准备→等出击→打完整局→退出」。

    返回 True=完整打完; False=局内失败(超时等); None=没进局(重排)。
    """
    ent = sc.wait("cr_entry", 8)
    if ent is None:
        # ⚠ 2026-11-22 实跑: 可能被个人信息面板盖住(cr_x_v2)或人还留在房间里
        # → 先走通用返回(关X/离房/回虚空讨伐页)自救一轮, 回不来才认赔
        log("找不到「集结战斗」→ 先尝试关面板/退房自救")
        if back_to_crusade(sc):
            ent = sc.wait("cr_entry", 5)
    if ent is None:
        log("虚空讨伐页找不到「集结战斗」")
        sc.shot("raid_no_entry")
        return None
    sc.click(ent, "集结战斗")
    join = sc.wait("cr_join", 10)
    if join is None:
        log("队伍列表未出现「快速加入」→ 关面板重试")
        sc.shot("raid_no_join")
        back_to_crusade(sc)
        return None
    sc.click(join, "快速加入(不创建队伍)")
    nap(2.0)
    dismiss_fast(sc)         # 连点集结/加入可能顶出「操作过快」挡住准备键
    # 可能直接被拉进对局(技能框出现) / 进房间 / 面板没变化
    if sc.find("cr_skill_frame", 0.85) is not None or sc.find("cr_skill_empty", 0.85) is not None:
        log("快速加入直接进局")
    else:
        prep = sc.wait("cr_prep", 8)
        if prep is None:
            dismiss_fast(sc)  # 「操作过快」弹窗会挡住准备键 → 关掉再摸一次
            prep = sc.wait("cr_prep", 4)
        if prep is None:
            # 2026-11-22 实跑: 快速加入有时被分进「房主视角」房间 —— 底部是
            # 「开始战斗」+「离开队伍」而非「准备」。此时点返回出不去房间,
            # 后续轮次会卡在房里找不到「集结战斗」→ 必须走「离开队伍」退出。
            if sc.find("cr_leave", TH) is not None or sc.find("cr_room", TH) is not None:
                log("进房但无「准备」键(房主视角·开始战斗) → 离开队伍重试")
                sc.shot("raid_host_room")
                leave_room(sc)
            else:
                log("未进入房间(无「准备」键) → 退出重试")
                sc.shot("raid_no_room")
                back_to_crusade(sc)
            return None
        sc.click(prep, "准备")
        nap(1.0)
        if not wait_host(sc):
            return None
    # 进局: 摆位(只横移/上移, 绝不往下拖 —— 见 _enter_position)
    nap(2.0)                      # 等开场动画/加载
    _enter_position(sc)
    if not battle_loop(sc):
        log("局内未正常打完 → 退出面板止损")
        back_to_crusade(sc)
        return False
    return settle(sc)


def run(sc: kit.Screen, args: kit.Args) -> bool:
    # --max 覆盖今日目标场次; 未传则按星期: 周六 6 场, 其余 3 场
    target = args.n_times(0) or _target_battles()
    if sc.dry:
        log(PLAN)
        log(f"[dry] 今日目标场次: {target}")
        log(f"[dry] 模板自检: entry={sc.find('cr_entry') is not None} "
            f"join={sc.find('cr_join') is not None} prep={sc.find('cr_prep') is not None} "
            f"cancel={sc.find('cr_cancel') is not None} title={sc.find('cr_title') is not None}")
        return True
    # 2026-11-17 实跑: 上次中断可能把游戏留在结算页(挑战完成), goto_home 不认 → 先清理
    if sc.find("cr_done", TH_DONE) is not None:
        log("启动时发现遗留结算页 → 先退出队伍清理")
        if settle(sc) and sc.find("cr_title", TH) is not None:
            log("已回到虚空讨伐页 → 直接续跑")
            if _raid_flow(sc, target):
                return True
            return False
    if not kit.is_home(sc):
        kit.goto_home(sc)
    if not goto_crusade(sc):
        log("未能到达虚空讨伐页")
        sc.shot("raid_nav_fail")
        return False
    return _raid_flow(sc, target)


def _raid_flow(sc: kit.Screen, target: int) -> bool:
    """打到 target 场出击为止; 每场之间最多 JOIN_ROUNDS 轮集结重试。"""
    fought = 0
    ok = True
    for battle in range(1, target + 1):
        log(f"—— 目标 {target} 场, 已打 {fought} 场 → 第 {battle} 场集结 ——")
        r = None
        for i in range(1, JOIN_ROUNDS + 1):
            log(f"  第 {battle} 场 · 集结重试 {i}/{JOIN_ROUNDS}")
            r = one_attempt(sc)
            if r is not None:
                break
            # 没进局 → 回到虚空讨伐页继续重试
            if sc.find("cr_title", TH) is None and not back_to_crusade(sc):
                log("重排前已脱离虚空讨伐页 → 中止")
                return False
        if r is None:
            log(f"第 {battle} 场经 {JOIN_ROUNDS} 轮都未能进局(房主一直不出击?) → 收工")
            sc.shot("raid_no_battle")
            return False
        fought += 1
        ok = ok and bool(r)
        if battle < target:
            # 回虚空讨伐页准备下一场(退出队伍后可能在首页)
            if sc.find("cr_title", TH) is None and not back_to_crusade(sc):
                log("场间未能回虚空讨伐页 → 中止")
                return False
    log(f"共出击 {fought}/{target} 场完成")
    return ok


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "void_raid", "虚空讨伐(集结战斗·快速加入·全自动局内)", run,
        plan=PLAN, prefix="vraid_", lock_ttl=1800, th=TH,
        default_max=0, default_timeout=5400.0,
    ))