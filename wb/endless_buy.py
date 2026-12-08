"""无尽模式-世界竞赛：战前准备买道具（拆自 tools/cases/endless_world.py）。

2026-12-08 整理：原用例 771 行，这里承接「道具列表/批量购买弹窗」这一整块
（行定位 + 弹窗定量 + 每日保底烈火 + 持有数徽标读数）。用例只留流程，
窗口/模板坐标常量按原样搬来（都是 812x1518 实帧归一到基准的口径）。
"""
from __future__ import annotations

import cv2

from wb import bot as _bot, icount, kit
from wb.cfg import SHOTS_DIR
from wb.kit import log

TH_KEY = 0.90        # 绝大多数按键/页签/入口（与用例里的同名常量保持一致）

ROWS = tuple(_bot.client_to_ref(0, y, 812, 1518)[1] for y in (432, 598, 764, 930, 1095))
BUY_X = _bot.client_to_ref(702, 0, 812, 1518)[0]
BUY_COL = tuple(_bot.client_to_ref(x, 0, 812, 1518)[0] for x in (615, 800))
BUY_ANCHORS = (                              # (锚点模板, 说明, 需求数, 阈值)
    ('prep_it_flame', '炽焰冲击💎20', 3, 0.90),
    ('prep_it_fire', '烈火💰200', 3, 0.90),
    # 灰烬用「整行」模板当锚点：prep_it_ash(图标) 本身质量差——
    # 实测已滚动帧只 0.885、未滚动帧完全不命中；prep_row_ash 已滚动 0.987 / 未滚动 0.777，
    # 阈值 0.90 刚好把「滚到能看到」和「被底部面板压住」分开。
    ('prep_row_ash', '灰烬💰800', 3, 0.90),
)
# 不足时的购买数量（2026-12-02 批量弹窗只能买 1 或 10；用户定：钻石道具买 1，金币道具买 10）
BUY_QTY = {'prep_it_flame': 1, 'prep_it_fire': 10, 'prep_row_ash': 10}
BBUY_MINUS = _bot.client_to_ref(298, 838, 811, 1519)     # 「-10」键（10→1；已是 1 时灰键无效，幂等）
BBUY_CONFIRM = _bot.client_to_ref(416, 984, 811, 1519)   # 黄色确认键（显示总价）
BBUY_X = _bot.client_to_ref(749, 541, 811, 1519)         # 右上关闭 X
FIRE_DONE = SHOTS_DIR / '.endless_fire.done'             # 每日保底烈火落盘（口径同 free_turn）


def scroll_list(sc: kit.Screen, dy: int = 300) -> None:
    """战前准备的道具列表是 canvas 自绘：滚轮无效，只能拖拽滑动。

    起点取 x=300（道具名/描述列，不是价格键列），万一被判成点按也不会买到东西。
    拖拽走 sc.drag_base（用例里不直接 import pyautogui，否则离线自检会真动鼠标）。
    """
    if sc.dry:
        kit.nap(0.4)
        return
    sc.drag_base(300, 820, 300, 820 - dy, steps=12, pre=0.12)
    kit.nap(1.2)


def find_buy_btn(sc: kit.Screen, row_y: int, tol: int = 80):
    """价格列里的绿色价格键，取中心 y 最接近 row_y 的那个（返回**客户区** y 或 None）。

    道具模板裁的是图标，垂直中心和价格键不严格对齐（见文件头注释），
    直接拿锚点 y 去点会踩到按钮边缘甚至面板上。
    """
    f = sc.grab()
    bx0, _, bw, _ = _bot.ref_rect_to_client(BUY_COL[0], 0, BUY_COL[1] - BUY_COL[0], 1,
                                            sc.w, sc.h)
    hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (45, 80, 80), (85, 255, 255))[:, bx0:bx0 + bw]
    rows = mask.sum(axis=1)
    runs, st = [], None
    for y, v in enumerate(rows):
        if v > 30 and st is None:
            st = y
        elif v <= 30 and st is not None:
            if y - st > 25:
                runs.append((st + y) // 2)
            st = None
    if not runs:
        return None
    best = min(runs, key=lambda c: abs(c - row_y))
    return best if abs(best - row_y) <= tol else None


def _today() -> str:
    return kit.time.strftime('%Y-%m-%d')


def _fire_done_today() -> bool:
    """每日保底烈火：今天是否已买过（落盘口径同 free_turn）。"""
    try:
        return FIRE_DONE.read_text(encoding='utf-8').strip() == _today()
    except OSError:
        return False


def _mark_fire_done() -> None:
    try:
        FIRE_DONE.write_text(_today(), encoding='utf-8')
    except OSError as e:
        log(f'  ⚠ 保底烈火落盘失败: {e}（明天可能重复买 1 个，仅 💰200）')


def bbuy_open(sc: kit.Screen) -> bool:
    """批量购买弹窗是否在屏（标题模板自匹配 1.0 / 非弹窗页 ≤0.44，阈值 0.90 很干净）。"""
    return sc.find('bbuy_title', TH_KEY) is not None


def buy_via_popup(sc: kit.Screen, label: str, row_y: int, qty: int) -> bool:
    """点价格键 → 批量购买弹窗里定量 → 确认 → 验关窗。qty 只能是 1 或 10（弹窗步进只有 ±10）。

    数量区默认 10：买 10 直接确认；买 1 先点一次「-10」（10→1；若已是 1 则灰键无效，幂等安全）。
    返回是否购买并关窗成功。绝不盲点：弹窗没开就不点任何弹窗内按钮。
    """
    by = find_buy_btn(sc, row_y) or row_y
    # 价格键 x 是基准常量，y 来自帧内检测（已是客户区行）→ 只换算 x
    sc.click_at(_bot.ref_to_client(BUY_X, 0, sc.w, sc.h)[0], by,
                f"{label} 价格键 (y={by})")
    for _ in range(4):                                  # 等弹窗（实测 <1s 即开）
        kit.nap(0.8)
        if bbuy_open(sc):
            break
    if not bbuy_open(sc):
        log(f'  ✗ {label} 批量购买弹窗未开（价格键点击被吞？）→ 放弃本次')
        sc.shot('bbuy_noopen')
        return False
    if qty == 1:
        sc.click_at(*_bot.ref_to_client(*BBUY_MINUS, sc.w, sc.h), f'{label} -10→1')
        kit.nap(0.6)
    sc.click_at(*_bot.ref_to_client(*BBUY_CONFIRM, sc.w, sc.h), f'{label} 确认购买×{qty}')
    for _ in range(4):                                  # 等关窗（确认后弹窗应消失）
        kit.nap(0.8)
        if not bbuy_open(sc):
            return True
    log(f'  ⚠ {label} 确认后弹窗未关 → 点 X 收窗（防盖住道具列表）')
    sc.click_at(*_bot.ref_to_client(*BBUY_X, sc.w, sc.h), f'{label} 关闭X')
    kit.nap(0.8)
    if bbuy_open(sc):
        log(f'  ✗ {label} X 也关不掉弹窗 → 留证')
        sc.shot('bbuy_stuck')
        return False
    return True


def buy_items(sc: kit.Screen) -> int:
    """按 BUY_ANCHORS 补道具（**已有 ≥need 就不买**，省 💎/💰）+ 每日保底 1 个烈火。

    持有数读图标左上角的金色徽标（wb/icount.py，实测该徽标=持有数）。
    找不到徽标 → 当作 0 件照买（旧行为）；徽标认不出 → 保守不买并存图留证。
    数量策略（2026-12-02 批量弹窗只能买 1 或 10，用户定）：不足时钻石件买 1、金币件买 10；
    烈火即使 ≥3 件，每天也保底买 1 个（全场最低价 💰200，FIRE_DONE 落盘，同日再跑跳过）。
    返回成功处理的道具种数。
    """
    ok = 0
    for anchor, label, want, thr in BUY_ANCHORS:
        c = None
        for _ in range(4):
            c = sc.find(anchor, thr)
            if c:
                break
            log(f"  未见 {label} → 拖拽列表上滑（滚轮对该列表无效）")
            scroll_list(sc, 300)
        if not c:
            log(f"✗ 定位不到 {label}（滑到底仍不可见）")
            continue
        n, conf, found = icount.held(sc.grab(), c[1])
        fire_daily = anchor == 'prep_it_fire' and not _fire_done_today()
        if found and n is None and not fire_daily:  # 徽标在但认不出 → 保守不买（图已存 shots/_icount_unknown_*）
            log(f"  ⚠ {label} 徽标认不出（conf={conf:.2f}）→ 保守不买")
            ok += 1
            continue
        qty = 0
        why = ''
        if n is not None and n >= want and not fire_daily:
            pass                                    # 够数且非保底 → 下面 qty==0 不买
        elif fire_daily and n is not None and n >= want:
            qty = 1                             # 每日保底：≥3 也买 1 个最低价烈火
            why = f'每日保底（持有 {n}≥{want} 仍买 1 个）'
        elif fire_daily and found and n is None:
            qty = 1                             # 每日保底：徽标认不出也买（💰200 低风险，规则优先）
            why = f'每日保底（徽标认不出 conf={conf:.2f}，仍买 1 个）'
        else:                                   # n is None(无徽标→按0) 或 n<want
            qty = BUY_QTY.get(anchor, 10)
            why = f'持有 {n if n is not None else "无徽标→按0"} <{want}'
        if qty == 0:
            log(f"  ✔ {label} 已有 {n} 件（≥{want}）→ 不买，省钱")
            ok += 1
            continue
        log(f"  买 {label} ×{qty}（{why}，锚点 y={c[1]}）")
        if not buy_via_popup(sc, label, c[1], qty):
            continue
        if anchor == 'prep_it_fire':
            _mark_fire_done()
        ok += 1
    return ok


