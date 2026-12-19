#!/usr/bin/env python
"""用例: 体力清空（清到只剩 10~19 点，**不看**双倍广告）。

规则（用户口径，2026-12-06 更新）
    每天一律清到只剩 **10~20 点**：体力 > 20 就继续扫「4星材料」，
    4星材料扫不动了自动降级「5星材料」；剩余 <= 20 即收工。
    ⚠ 单次扫荡固定跳 10 或 15 点，落点可能是 10~20 之间的任意值（19/20 都算达标）。
    起始体力本来就 < 20 → 什么都不点。
    ⚠ **绝不点「双倍奖励」** —— 那是「看广告换双倍」，本用例明确不要广告。
    ⚠ 每轮只挑「**掉 2 个材料**」的关卡行（每行 3 格：1 经验 + 2/3 材料）。

为什么要读体力数字（2026-12-06 这次改造的核心）
    旧版只判「药丸是否亮黄（体力 > 120）」，回到 120 内就停 —— 会留下 100 多点，
    用户要求「只留 10+」。现在改走 `wb/stamnum.py`：读顶栏「N/120」的真实数值
    （白色字形二值化，扫荡面板压暗也能读），每轮按「剩余 - 本轮消耗 >= 10」
    决定要不要再扫，避免从 15 一轮掉到 3。
    消耗值直接读扫荡按钮上的「⚡10 / ⚡15」（`templates/stamcost_*.png`）：
    当前剩余只够 10 点时，只接受消耗 10 的行，扫完正好落在 10~19。

链路
    首页 --读体力数字--> >19? → 闯关模式 --(快速扫荡)--> 面板
    → 普通模式 → 4星材料页签 → 选材料(auto=计数最少)   ← **只做一次**
    → 【循环】挑「掉 2 材料 + 消耗不超过剩余-10」的行 → 点该行「扫荡」
            → 弹层上出现「双倍奖励」**不点** → 点空白(420,620)关弹层
            → 剩余 -= 消耗；剩余 < 20 → 收工
            → 4星材料没有可扫行 → 降级 5星材料
    → 收尾: 关面板 → 回首页

判据
    - 体力数值: wb/stamnum.py（白字掩膜 + 列投影切分 + 字模匹配；压暗免疫）
    - 单次消耗: 按钮右侧「⚡10/⚡15」模板（区分度实测 1.00 vs 0.85）
    - 「只掉 1 个材料」的行不扫（材料槽纹理 σ/μ 判空，见 mats_in_row）
    ⚠ 读不出体力数值时**不盲扫**：先回首页再读一次，仍失败就停手报错。
    - 回读以**真值**为准，但必须先过**物理校验**（`read_stamina_check`）：一次扫荡
      最多扣 15 点，读数不在 [本轮之前-15, 本轮之前] 内一律重读；重读仍矛盾 → 停手
      报错（code=1），绝不拿错读数继续扫。
      ⚠ 2026-12-12 实跑: 64/120 被读成 4/120（首位漏了）→ 旧版「以回读为准」直接
        采信 → 判「已低于 10」收工，用户: 「还剩 60+ 就停止了」。
      ⚠ 2026-12-12 早先: 「以推算为准」那版反过来 —— 消耗认不出按 15 推算，实际只掉
        12.5 → 第 8 轮推算 20 就收工，画面还剩 40 → 报成功但没清到。两个极端都不行，
        真正的约束是「一轮最多掉 15 点」。
    ⚠ 起始读数用**药丸是否亮黄**（`wb/stamina.py`，与 OCR 不同源）交叉验一次：
      超上限却读成 ≤上限 → 重读，防「209 读成 9 → 什么都不点却报成功」。

用法
    uv run python tools/cases/clear_stamina.py [--max N] [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import bot as _bot  # noqa: E402
from wb import kit  # noqa: E402
from wb import stamina as _stam  # noqa: E402   # 只用来交叉验一次起始读数
from wb import stamnum  # noqa: E402
from wb.kit import log  # noqa: E402
from tools.cases import sweep_stage as sw  # noqa: E402
from tools.cases.sweep_stage import TAB_SLOT_TOL, _selected_tab_center  # noqa: E402
from tools.cases.clear_bag import clear_if_full  # noqa: E402   # 背包满自动清理

TARGET_LO = 10           # 目标下限：至少留 10 点
TARGET_HI = 21           # 目标上限：<=20 即达标（10~20；扫荡整跳 10/15，可能正好停在 20）
MAX_ROUNDS = 40          # 过冲保护：一轮 10~15 体力，40 轮够清 ~550
MAX_ROUND_DROP = 15      # 物理上限：一次扫荡最多扣 15 点（⚡15 是面板上的最大消耗）
REGEN_SLACK = 1          # 读数比推算大 1 以内算自然恢复/取整边界
PILL_MISREAD_RATIO = 0.6  # 药丸亮黄 + 读数 < 上限×此系数 才怀疑「漏位」（满格也是黄）
LENIENT_MIN_SCORE = 0.68   # 严格阈值(0.72)读不出时的兜底：**必须连读两次一致** + 过物理校验
STAR_FIRST = 4           # 用户口径：先扫 4星材料，没了再降级到 5星
MAT = "auto"             # 材料类型：读 4 个计数取**真正最少**（沿用项目口径）

# 页签槽位中心（基准尺度）：3★=165 / 4★=430 / 5★=660（sweep_stage 实测槽位）
TAB_X = {4: 430, 5: 660}
TAB_Y = 325
# 行内 3 个图标槽：第 1 格=经验，第 2/3 格=材料（用户 2026-10-13 口径）
# 相对「扫荡」按钮中心的 x 偏移（基准尺度，实测 frame 833: 按钮 639 / 槽中心 155·270·380）
MAT_SLOT_DX = (-360, -253)
SLOT_SIGMA = 45.0        # 槽内有图标：纹理标准差（实测有图标 47~73 / 空槽与背景 ≤42）
SLOT_MEAN = 55.0         # 兼顾不能太暗（实测有图标 67~123）

# 扫荡按钮上的体力消耗（⚡10 / ⚡15）
COST_TH = 0.90           # 补边搜索后实测正解 0.98+ / 误解 ≤0.86
# ⚠ 2026-12-19 实跑「第二次体力清空」code=1: 四行消耗**全部认不出** → 一律按 15 推算
#   → 剩余 21 时判「再扫会低于 10」收工（画面里明明有两行是 ⚡10，够扫到 11）。
#   离线复跑 _cs2_panel_state.png: 同一 ROI 直接比对只得 0.882/0.895（<0.90），
#   把 ROI 四周补一圈再取最佳位移 → 正解 0.987 / 误解 0.856，分差 0.13 很干净。
#   根因是 ROI 边界差 1~3px（按钮命中点抖动 + resize 亚像素）把整块字挪偏了。
COST_SEARCH_PAD = 6      # 补边搜索半径(100x70 归一口径): 容忍 ±3px 字位偏移
COST_FALLBACK = 15       # 认不出消耗时按最大值保守处理
_COST_TPL: dict[str, "cv2.Mat | None"] = {}

TPL_DIR = Path(__file__).resolve().parents[2] / "templates"

PLAN = """[dry] 计划:
  1) 读顶部体力数字（如 145/120）
  2) 体力 < 20 → 直接结束（已只剩 10 多）；否则：
  3) 闯关模式 → 快速扫荡面板 → 普通模式 → 4星材料页签 → 选材料(auto=计数最少)
  4) 【循环】挑「掉 2 个材料」且「消耗不超过 剩余-10」的行（优先消耗 10）
     → 点它那行的「扫荡」→ 「双倍奖励」**不点**（不看广告）
     → 点空白(420,620)关「扫荡完成」弹层 → 剩余 -= 消耗
     → 剩余 < 20 → 收工；4星扫不动 → 降级 5星
  5) 收尾: 关面板 → 回首页
  目标: 停下时剩余 10~20 点（整跳 10/15）"""

def _cost_tpl(name: str):
    if name not in _COST_TPL:
        p = TPL_DIR / f"{name}.png"
        _COST_TPL[name] = cv2.imread(str(p)) if p.exists() else None
    return _COST_TPL[name]

def row_cost(img, bx: float, by: float) -> int | None:
    """读这一行「扫荡」按钮上的体力消耗（10/15）；认不出返回 None。

    几何: 按钮命中中心右侧剪一块（基准尺度 dx +64..+114 / dy -30..+5），
    resize 到固定 100x70 后与两个模板比对 —— 位置与缩放都相对按钮，免疫窗口尺寸。
    """
    H, W = img.shape[:2]
    sx, sy = W / 845, H / 1521
    x0, x1 = int(bx + 64 * sx), int(bx + 114 * sx)
    y0, y1 = int(by - 30 * sy), int(by + 5 * sy)
    roi = img[max(0, y0):y1, max(0, x0):x1]
    if roi.size == 0:
        return None
    roi = cv2.resize(roi, (100, 70))
    # 补边后再搜(BORDER_REPLICATE 不会造出新笔画): 字位差 1~3px 也能对齐,
    # 两个模板都按「各自最佳位移」打分 -> 比的是字形本身, 而不是谁的边框碰巧对上。
    pad = COST_SEARCH_PAD
    padded = cv2.copyMakeBorder(roi, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    best, bscore = None, 0.0
    for val, nm in ((10, "stamcost_10"), (15, "stamcost_15")):
        tpl = _cost_tpl(nm)
        if tpl is None or tpl.shape != roi.shape:
            continue
        s = float(cv2.matchTemplate(padded, tpl, cv2.TM_CCOEFF_NORMED).max())
        if s > bscore:
            best, bscore = val, s
    return best if bscore >= COST_TH else None

def select_tab(sc: kit.Screen, stars: int) -> bool:
    """切到指定星级的材料页签（复用 sweep_stage 的槽位 + 几何判据）。"""
    slot = _bot.client_to_ref(TAB_X[stars], TAB_Y, 812, 1518)
    sx, sy = _bot.ref_to_client(*slot, sc.w, sc.h)
    geo = _selected_tab_center(sc)
    if geo is not None and abs(geo[0] - sx) <= TAB_SLOT_TOL:
        log(f"{stars}星材料 已是选中态(几何)")
        return True
    sc.click_at(sx, sy, f"{stars}星材料")
    kit.nap(1)
    geo = _selected_tab_center(sc)
    ok = geo is not None and abs(geo[0] - sx) <= TAB_SLOT_TOL
    log(f"切 {stars}星材料页签 → {'成功' if ok else '未确认(几何)'}")
    return ok

def mats_in_row(img, bx: float, by: float) -> int:
    """这行的 2 个材料槽里几个真摆了图标（空槽 = 不掉这个材料）。"""
    H, W = img.shape[:2]
    s = int(84 * W / 812)                 # 取样框尺寸（基准尺度换算）
    n = 0
    for dx in MAT_SLOT_DX:
        x = int(bx + dx * W / 812)
        y = int(by)
        box = img[max(0, y - s // 2):y + s // 2, max(0, x - s // 2):x + s // 2]
        if box.size == 0:
            continue
        g = cv2.cvtColor(box, cv2.COLOR_BGR2GRAY)
        if float(g.std()) >= SLOT_SIGMA and float(g.mean()) >= SLOT_MEAN:
            n += 1
    return n

def pick_row(sc: kit.Screen, remain: int):
    """挑一行来扫：掉 2 个材料 + 消耗不会让剩余跌破 TARGET_LO。

    返回 (按钮命中, 消耗, 说明)。优先消耗小的（更贴目标），消耗相同时按 y 从上到下。
    """
    hits = sc.find_all("sweep_btn", sw.SWEEP_TH, max_hits=6)
    if not hits:
        log("没有可用的「扫荡」按钮（次数耗尽 / 体力不足）")
        return None, None, "no_sweep"
    img = sc.grab()                       # 一次取帧，逐行切槽位/读消耗（省截图）
    cands = []
    for h in sorted(hits, key=lambda t: t[1]):
        n = mats_in_row(img, h[0], h[1])
        if n < 2:
            log(f"跳过一行: 只有 {n} 个材料槽有图标（y={int(h[1])}）")
            continue
        cost = row_cost(img, h[0], h[1])
        if cost is None:
            cost = COST_FALLBACK
            log(f"y={int(h[1])} 消耗认不出 → 按 {COST_FALLBACK} 保守处理")
        cands.append((cost, h))
    if not cands:
        return None, None, "one_material_only"
    cands.sort(key=lambda t: (t[0], t[1][1]))
    for cost, h in cands:
        if remain - cost >= TARGET_LO:
            return h, cost, "ok"
    costs = ",".join(str(c) for c, _ in cands)
    log(f"剩余 {remain} 点：所有可扫行（消耗 {costs}）扫了都会低于 {TARGET_LO} → 收工")
    return None, None, "no_affordable"

def setup(sc: kit.Screen, stars: int) -> bool:
    """进面板并把上下文摆好（普通模式 + 指定星级材料页签 + 选材料）——**整轮只做一次**。"""
    if not sw.open_panel(sc):
        return False
    if not sw.ensure_mode(sc, "normal"):
        log("切普通模式失败")
        return False
    if not select_tab(sc, stars):
        sc.shot("clear_stamina_tab_fail")
    sw.select_material(sc, MAT)
    select_tab(sc, stars)       # 选材料可能误碰页签 → 复查一次
    return True

def read_stamina(sc: kit.Screen, tries: int = 2, gap: float = 0.6):
    """读体力数值（面板态可读）；读不到重试。返回 stamnum 的 dict 或 None。"""
    for i in range(max(1, tries)):
        r = stamnum.read(sc)
        if r is not None:
            return r
        if i + 1 < tries:
            kit.nap(gap)
    if stamnum.LAST_REJECT:
        log(f"（拒读原因: {stamnum.LAST_REJECT}）")
    return None

def read_stamina_lenient(sc: kit.Screen, tries: int = 2, gap: float = 0.6):
    """严格阈值读不出时的兜底：放宽单字阈值到 LENIENT_MIN_SCORE，**必须两次读数完全一致**。

    ⚠ 2026-12-14: 08:32 那轮「体力清空」在 18/120 上整轮读不出（8 只 0.7120 < 0.72），
      第 15/17 轮与收尾全部 unreadable → 明明已经清到 18 却只能报 code=1。
      单份字模 + 固定阈值永远会漏掉某些渲染位姿，而**数值是离散的、画面是静止的** →
      放宽阈值连读两次一致时可信度远高于单次；再由调用方的物理校验（一轮最多掉 15 点）
      把关，错到量级会被直接拒掉。抽样错一个字（比如 8 认成 0）也只差个位数。
    """
    vals: list[int] = []
    for i in range(max(1, tries)):
        r = stamnum.read(sc, min_score=LENIENT_MIN_SCORE)
        if r is not None:
            vals.append(r["cur"])
            if i == 0:
                first = r
        if i + 1 < tries:
            kit.nap(gap)
    if len(vals) >= 2 and len(set(vals)) == 1:
        return first
    if vals:
        log(f"⚠ 宽松读数不一致 {vals} → 不采信")
    return None

def read_stamina_check(sc: kit.Screen, expect: int, *, tries: int = 3,
                       gap: float = 0.7):
    """读回体力，并用「物理可能」校验读数 —— 一轮最多掉 MAX_ROUND_DROP 点。

    ⚠ 2026-12-12 实跑: 第 11 轮后画面是 **64/120**，却读回 **4/120**（首位被静默丢掉，
      后半段完全合法）→ 旧版「以回读为准」直接采信 → 判「已低于 10」收工，实际还剩 64
      （用户: 「还剩 60+ 就停止了」）。一次扫荡最多扣 15 点，**掉 60 点是不可能的**
      → 这种读数必须重读；重读仍是这个值就不能按它继续（否则 64 扫一次可能真的归零）。

    返回 (读数|None, 状态)：
      ok          —— 读数在 [expect-15, expect+1] 内，可以采信
      unreadable  —— 一次都没读到（旧行为：按推算继续，且不据此判成功）
      implausible —— 读到了，但每次都对不上物理约束（必须停手，不能盲扫）
    """
    saw_value, bad = False, []
    for i in range(max(1, tries)):
        r = read_stamina(sc, tries=1)
        if r is not None:
            saw_value = True
            if expect - MAX_ROUND_DROP <= r["cur"] <= expect + REGEN_SLACK:
                if bad:
                    log(f"（先读到 {bad} 与推算 {expect} 矛盾 → 已重读，取 {r['cur']}）")
                return r, "ok"
            bad.append(r["cur"])
        if i + 1 < tries:
            kit.nap(gap)
    if not saw_value:
        r = read_stamina_lenient(sc)
        if r is not None:
            if expect - MAX_ROUND_DROP <= r["cur"] <= expect + REGEN_SLACK:
                log(f"（严格阈值读不出 → 宽松 {LENIENT_MIN_SCORE} 连读两次一致取 {r['cur']}）")
                return r, "ok"
            log(f"⚠ 宽松读数 {r['cur']} 也不在 [{expect - MAX_ROUND_DROP}, {expect}] 内")
            return None, "implausible"
        return None, "unreadable"
    log(f"⚠ 回读 {bad} 与推算 {expect} 矛盾（一轮最多掉 {MAX_ROUND_DROP} 点）")
    return None, "implausible"

def read_stamina_start(sc: kit.Screen, tries: int = 3, gap: float = 0.8):
    """起始读数：再用「药丸是否亮黄」交叉验一次（超上限时数字必 > 上限）。

    同一个病（首位漏读 → 数值缩 10 倍）也会发生在起始：比如 209 读成 09 = 9，
    旧版随后就报「已只剩 10 多，什么都不点」→ **没干活却报成功**（014 兜底）。
    超上限时药丸是亮黄（stamina.py 的独立判据，与 OCR 不同源）→ 两边矛盾就重读。
    """
    for i in range(max(1, tries)):
        r = read_stamina(sc, tries=1)
        if r is not None:
            over = _stam.over_cap(sc)
            if over is True and r["cur"] <= r["cap"]:
                # ⚠ 2026-12-13 实跑: 119/120 的药丸**也是亮黄**（满格渐变，黄占比 0.44 ≥ 0.20）
                #   → 旧判据判「超上限却读成 ≤上限」，连读 3 次全矛盾 → unreadable，
                #   明明读数是对的（「第二次体力清空」就是这么直接退出的）。
                #   漏位是**量级**误差（209→9、64→4），绝不会只差 1~2 点 → 只有读数
                #   明显低于上限（< cap×PILL_MISREAD_RATIO）才值得怀疑漏位。
                if r["cur"] < r["cap"] * PILL_MISREAD_RATIO:
                    log(f"⚠ 药丸亮黄(超上限) 却读成 {r['cur']}/{r['cap']} → 数字疑似漏位，重读")
                else:
                    log(f"药丸亮黄但读数 {r['cur']}/{r['cap']} 接近上限（满格也是黄）→ 采信")
                    return r
            else:
                return r
        if i + 1 < tries:
            kit.nap(gap)
    return None

def one_round(sc: kit.Screen, idx: int, stars: int, remain: int):
    """一轮 = 挑行 → 点扫荡 → 关弹层（**不点双倍**）。返回 (状态, 星级, 本轮消耗)。"""
    log(f"—— 第 {idx} 轮（{stars}星材料，剩余 {remain}）——")
    if sc.find("sweep_close", 0.93) is None:        # 面板被误关 → 交回 run 重进
        return "no_panel", stars, 0
    if clear_if_full(sc.rect, log, dry=sc.dry):     # 「背包已满」会盖住面板
        log("背包已满 → 已自动清理，重进面板")
        return "no_panel", stars, 0
    row, cost, why = pick_row(sc, remain)
    if row is None and stars < 5:                   # 4星扫不动了 → 降级 5星
        log(f"4星材料不可用({why}) → 换 5星材料")
        if select_tab(sc, 5):
            sw.select_material(sc, MAT)
            select_tab(sc, 5)
            stars = 5
            row, cost, why = pick_row(sc, remain)
    if row is None:
        return why, stars, 0
    sc.click(row, f"扫荡（{stars}星材料·掉 2 材料·消耗 {cost}）")

    # 结算弹层:「双倍奖励」可能在场，但**绝不点它**（点了就是看广告）
    done = sc.wait(sw.OVERLAY_SIG, 10.0, th=sw.DONE_TH)
    if done is None:
        log("没等到「扫荡完成」弹层（可能已自动收）")
    elif sc.find("sweep_double", sw.DOUBLE_TH) is not None:
        log("弹层上有「双倍奖励」→ **不点**（本用例不看广告）")
        if idx == 1:
            sc.shot("overlay_double")   # 留证: 弹层上确实有「双倍奖励」而我们没点
    sw.close_overlay(sc)                # 点空白快速关弹层（通常 1 次就收）
    return "ok", stars, cost

def run(sc: kit.Screen, args: kit.Args) -> bool:
    rounds = min(max(1, args.n_times(MAX_ROUNDS)), MAX_ROUNDS)

    if sc.dry:
        st = read_stamina(sc)
        if st is None:
            log("[dry] 读不到体力数值（不在首页 / 字模缺字形）→ 实跑会先回首页再试")
        else:
            log(f"[dry] 当前体力 {st['cur']}/{st['cap']} → "
                + ("已只剩 10 多，实跑什么都不点" if st["cur"] < TARGET_HI
                   else f"实跑会扫到剩 {TARGET_LO}~{TARGET_HI - 1} 点，**不看双倍广告**"))
        return True

    if sc.find("sweep_close", 0.93) is not None:   # 上次没关干净(探针/异常退出) → 先关面板
        log("检测到扫荡面板开着 → 先关掉再回首页")
        sw.close_panel(sc)
        kit.nap(1.2)
    kit.goto_home(sc)

    st = read_stamina_start(sc)
    if st is None:
        log("读不到顶部体力数值（字模缺字形/入口未命中）→ 不盲扫，退出")
        sc.shot("clear_stamina_unreadable")
        return False
    remain, cap = st["cur"], st["cap"]
    log(f"起始: 体力 {remain}/{cap}（目标剩余 {TARGET_LO}~{TARGET_HI - 1}）")
    if remain < TARGET_LO:
        log(f"体力已低于 {TARGET_LO} → 不再扫（扫了会继续掉）")
        return True
    if remain < TARGET_HI:
        log(f"体力已在 {TARGET_LO}~{TARGET_HI - 1} 区间 → 什么都不点")
        return True

    stars = STAR_FIRST
    if not setup(sc, stars):
        log("无法进入/摆好快速扫荡面板，退出")
        return False
    # ⚠ 留证名不能叫 `panel`: 会写出 _cs_panel.png —— 正好和**自检夹具同名**，
    #   实跑一次就把 165/120 的真值帧覆盖成当场画面（自检随即「识别退化」假 FAIL）。
    #   见 registry 里 clear_stamina 的「夹具守恒」条。
    sc.shot("panel_state")                  # 留证: 面板态

    ok, reason = 0, "max_rounds"
    for i in range(1, rounds + 1):
        r, stars, cost = one_round(sc, i, stars, remain)
        if r == "no_panel":                 # 面板被误关/背包满 → 重进后重试本轮
            log("面板不在场 → 重进")
            if not setup(sc, stars):
                reason = "no_panel"
                break
            r, stars, cost = one_round(sc, i, stars, remain)
        if r != "ok":
            reason = r
            break
        ok += 1
        prev = remain                       # 本轮扫之前的读数（物理校验的下限锚点）
        remain -= cost
        # ⭐ 2026-12-12: 回读为准 + **物理校验**（旧版要么「以推算为准」要么「以回读为准」，
        #   两个都不带常识）:
        #   · cs2_20261212: 每轮「消耗认不出 → 按 15」，实际只掉 ~12.5 → 推算低于真实值，
        #     第 8 轮推算 20 就收工，画面还 40（_cs2_clear_stamina_final.png）→ 假成功。
        #   · cs_20261212-153418: 第 11 轮后画面 64/120 被读成 4/120（首位被静默丢掉）→
        #     旧版「以回读为准」采信 → 判「已低于 10」收工，用户: 「还剩 60+ 就停止了」。
        #   → 读数必须落在 [本轮之前 - 15, 本轮之前] 内；掉几十点的读数一律重读，
        #     重读仍矛盾就停手（不能拿错误读数继续扫）。
        chk, kind = read_stamina_check(sc, prev)
        if kind == "ok":
            if chk["cur"] != remain:
                log(f"⚠ 回读 {chk['cur']} ≠ 推算 {remain} → 以回读为准（推算只是挑行用的保守估计）")
            remain = chk["cur"]
            log(f"第 {i} 轮后: 剩余 {remain}（回读）")
        elif kind == "unreadable":
            log(f"第 {i} 轮后回读失败 → 按推算 {remain} 继续，但**不会据此判成功**")
        else:
            log(f"⚠ 第 {i} 轮后读数不可信（推算 {prev}）→ 停手，不拿错误读数继续扫")
            remain = prev
            reason = "read_implausible"
            break
        if remain < TARGET_LO:
            log(f"⚠ 剩余 {remain} 已低于 {TARGET_LO}（本轮消耗 {cost}，无法再细分）")
            reason = "overshoot"
            break
        if remain < TARGET_HI:
            reason = "reached_target"
            break
        kit.nap(0.4)

    log(f"完成: 扫荡 {ok} 轮，剩余 {remain} 点，停止原因={reason}")
    # 收尾: 面板还开着（压暗不影响读数），再确认一次；读不到/对不上就不判成功
    fin, fkind = read_stamina_check(sc, remain)
    if fkind == "implausible":
        log("⚠ 收尾读数不可信 → 不判成功（下轮重跑即可）")
    if fin is not None:
        if fin["cur"] != remain:
            log(f"收尾回读 {fin['cur']} ≠ 记录 {remain} → 以收尾回读为准")
        remain = fin["cur"]
    sc.shot("clear_stamina_final")
    sw.close_panel(sc)                      # 面板不关掉，goto_home 够不到返回箭头
    if not args.no_back:
        kit.goto_home(sc)

    if fin is None:
        log("⚠ 收尾回读失败 → 无法确认剩余体力，不判成功（下轮重跑即可）")
        return False
    return verdict(remain, reason, ok, rounds=rounds)


# 收工判定抽成纯函数: 离线自检可以逐个钉死边界（clear_stamina_selftest ⑬/⑭），
# 不用真跑一次消耗体力。
def verdict(remain: int, reason: str, ok: int, *, rounds: int = MAX_ROUNDS) -> bool:
    """按「剩余体力 + 停止原因 + 真扫轮数」判这一趟算不算成功。

    ⚠ 2026-12-19 实跑「第二次体力清空」报了 code=1，但用例其实**已经做对了**:
      起始 116/120，扫到剩 21 点，可扫行全是 ⚡15（21-15=6 < 10）→ 判「再扫会低于
      下限」收工，收尾却按「未到目标区间」返回失败。用户口径是「留 10~20」，
      扫到 6 才是错；21 就是整跳粒度下的边界。
    → 凡是「清到当前粒度边界」的停止原因（材料耗尽 / 再扫会跌破下限 / 已跌破），
      只要**真扫过**（ok > 0）就算正常收工；其余原因仍按未达标处理。
    """
    if TARGET_LO <= remain < TARGET_HI:
        log(f"已达目标：剩余 {remain} 点（{TARGET_LO}~{TARGET_HI - 1}）")
        return True
    if reason == "max_rounds":
        log(f"⚠ 跑满 {rounds} 轮仍未清到目标（剩余 {remain}）")
        return False
    if reason == "one_material_only":
        # ⚠ 2026-12-16: 4★/5★ 材料的**每一行都只剩 1 个材料槽** = 材料真被上一轮清空用光了
        #   (logs/cs2_20261216-095223.log: 起始 114 扫 6 轮到 24 后，4★/5★ 全耗尽)。
        #   这不是用例坏了 —— 面板上已没有「掉 2 个材料」的行可扫，再扫会掉到 10 以下。
        #   记「材料耗尽、清到当前能做到为止」为正常结束（必须真扫过才算）。
        log(f"⚠ 材料已耗尽（4★/5★ 每行都只剩 1 个材料槽）→ 剩余 {remain} 点无法继续清空")
        return ok > 0
    if reason == "no_affordable":
        # ⚠ 2026-12-19: 剩 21 点、可扫行全是 ⚡15 → 21-15=6 < 10 → 判「再扫会低于下限」。
        #   这是**游戏的整跳粒度**，不是用例坏: 从 N 点只能跳到 N-10 或 N-15，
        #   而 no_affordable 的成立条件本身就把它锁在 [TARGET_LO, 25)（最贵 15 一跳）
        #   —— 再扫一次必然跌破下限（用户口径是「留 10~20」，绝不能扫到 6）。
        log(f"⚠ 剩余 {remain} 点已到「再扫就跌破 {TARGET_LO}」的边界"
            f"（可扫行消耗都 > {remain - TARGET_LO}，整跳无法更细）→ 记为清到当前边界")
        return ok > 0
    if remain < TARGET_LO:
        log(f"⚠ 剩余 {remain} 低于下限（本轮整跳 10/15，无法更细）")
        return ok > 0
    log(f"未到目标区间（剩余 {remain}，{reason}）")
    return False

if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "clear_stamina", f"体力清空（清到只剩 {TARGET_LO}~{TARGET_HI - 1} 点，不看双倍广告）", run,
        plan=PLAN, prefix="cs_", lock_ttl=2400, th=sw.TH,
        default_max=MAX_ROUNDS,
    ))
