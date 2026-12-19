#!/usr/bin/env python
"""离线自检: clear_stamina（体力清空）—— 零消耗，不碰游戏窗口。

覆盖
    ① 药丸判据: 超上限真帧 → True（黄占比 ≥0.35）
    ② 药丸判据: 上限内真帧 → False（黄占比 ≤0.18）—— 两档分得开才敢用
    ③ **压暗免疫**: 扫荡面板态真帧（背景被压暗到 ~0.26 倍亮度）→ 仍判 True
       —— 这是「面板里就地回读、不用每轮进出面板」的前提（用户 2026-10-13 提速要求）
    ④ **压暗免疫(上限内)**: 面板态 + 上限内 → 仍须判 False
       —— 与③成对：只测「面板=超上限」会漏掉「面板态把正常态也算成超上限」的假阳
          （这正是每轮回读的判据，漏了会一直扫不停 → 实跑过冲 175→70）
    ⑤ **已在目标区间就不动**: 14/120 首页帧回放 → run() 返回 True 且**零点击**
    ⑥ **硬约束**: 用例源码里不存在对 sweep_double（双倍奖励）的 click
       —— 用户口径「没有看广告双倍奖励」，这条是回归护栏（改坏了立刻红）

⚠ **夹具独立命名 `_csstest_*`，绝不用例留证名 `_cs_*`**（2026-10-13 踩到）:
  用例每次实跑会重写 `_cs_pill_ok.png` 等留证；自检若直接读它们，就会被实跑
  悄悄换掉语义（上回它被写成「面板态 70/120」）→ 自检拿错样本、报**假 FAIL**
  （实测 ②读数 0.1452 超 0.10 门限、⑤还在面板帧上被误判成要关面板）。

为什么用「药丸底色」而不是 OCR
    顶部「292/120」是第 5 套字形（与既有 4 套都不同源，归一后仅 0.18~0.46）。
    超上限时药丸是**亮黄**、上限内是**暗棕**（实测 47% vs 12%）→ 判布尔量足够。
    注: 「上限内」现已归零（实测 0.0~0.037）—— 取样框落在体力**数字右侧**的空底区；
    旧框罩在数字上（数字本身是金黄色）时上限内仍有 0.12~0.15 且随体力升高而涨
    → 接近上限时假阳 → 实跑过冲 175→70（2026-10-13 定位并修复）。

夹具（真帧，零成本可复现：跑一次实跑后从 shots/ 拷成 _csstest_*）
    _csstest_pill_over_home.png  首页药丸**亮黄**（超上限 175/120 → 0.4815）
    _csstest_pill_ok_home.png    首页药丸**暗棕**（上限内 70/120 → 0.0000）
    _csstest_panel_over.png      扫荡面板态（压暗）+ 超上限 → 0.4974
    _csstest_panel_ok.png        扫荡面板态（压暗）+ 上限内 → 0.0370

用法
    uv run python tools/selftest/clear_stamina_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit, selftest_kit as st, stamina as stam  # noqa: E402
from tools.cases import clear_stamina as cs  # noqa: E402

OVER = "_csstest_pill_over_home.png"        # 首页 超上限（亮黄 0.4671）
OK = "_csstest_pill_ok_home.png"          # 首页 上限内（暗棕 0.1194）
LOW = "_fs_home_after_ad.png"            # 首页 14/120 —— 已在「10~20」目标区间（新口径）
PANEL = "_csstest_panel_over.png"         # 面板态 超上限（压暗 0.4759）
PANEL_OK = "_csstest_panel_ok.png"        # 面板态 上限内（压暗 0.1452）
OK_FRAC_MAX = 0.18                        # 上限内黄占比上界（实测 0.1194~0.1452，阀值 0.20）


def _pill(sc) -> tuple[float | None, bool | None]:
    hit = sc.find("stamina_entry", stam.ENTRY_TH)
    if hit is None:
        return None, None
    return stam.yellow_frac(sc.grab(), hit[0], hit[1]), stam.over_cap(sc)


def scene_over(rp):
    """① 超上限真帧：黄占比高 + over_cap=True。"""
    sc = kit.open_screen(th=0.86, prefix="_cs_self")
    fr, got = _pill(sc)
    ok = (got is True) and (fr is not None) and fr >= 0.35
    return ok, (f"黄占比={fr if fr is None else round(fr, 4)} over_cap={got}"
                f"（期望 True，黄占比 ≥0.35 = 亮黄药丸）")


def scene_ok(rp):
    """② 上限内真帧：黄占比低 + over_cap=False。"""
    sc = kit.open_screen(th=0.86, prefix="_cs_self")
    fr, got = _pill(sc)
    ok = (got is False) and (fr is not None) and fr <= OK_FRAC_MAX
    return ok, (f"黄占比={fr if fr is None else round(fr, 4)} over_cap={got}"
                f"（期望 False，黄占比 ≤{OK_FRAC_MAX} = 暗棕药丸）")


def scene_panel_ok(rp):
    """④ 压暗免疫(上限内): 面板态 + 上限内 → 必须仍读 False。

    ⚠ 与③成对。这是**每轮回读真正依赖**的方向：面板态把正常态误判成超上限
      → 就会一直扫下去（实跑 175→70 的过冲就是这个形状）。
    """
    sc = kit.open_screen(th=0.86, prefix="_cs_self")
    fr, got = _pill(sc)
    ok = (got is False) and (fr is not None) and fr <= OK_FRAC_MAX
    return ok, (f"面板态 黄占比={fr if fr is None else round(fr, 4)} over_cap={got}"
                f"（期望 False —— 压暗不改色相/饱和度，读数应与首页一致）")


def scene_panel(rp):
    """③ 压暗免疫：面板态（背景压暗）仍须读出「超上限」。"""
    sc = kit.open_screen(th=0.86, prefix="_cs_self")
    fr, got = _pill(sc)
    ok = (got is True) and (fr is not None) and fr >= 0.35
    return ok, (f"面板态 黄占比={fr if fr is None else round(fr, 4)} over_cap={got}"
                f"（期望 True —— 压暗不改色相/饱和度，读数应与首页一致）")


def scene_noop(rp):
    """⑤ 已在目标区间就不动：体力 14/120 时应当**一次都不点**。

    ⭐ 2026-12-06 口径改为「清到只剩 10~20」后，判据从「药丸亮黄」换成读数值
      （wb/stamnum.py）→ 用一帧 14/120 的首页真帧锁住「已在区间就零点击」。
    """
    sc = kit.open_screen(th=0.86, prefix="_cs_self")
    res = cs.run(sc, kit.Args())
    clicks = list(rp.real_clicks)
    ok = (res is True) and not clicks
    return ok, (f"run()={res}（期望 True）点击={clicks}（期望空：体力没超上限就什么都不点）")


def _with_stub_read(seq, fn, over=None):
    """把 stamnum.read 换成按序列返回（over 非 None 时连带桩住 over_cap）。"""
    it = iter(seq)
    orig_read, orig_over = cs.stamnum.read, cs._stam.over_cap
    cs.stamnum.read = lambda _sc, **_k: next(it)
    if over is not None:
        cs._stam.over_cap = lambda _sc: over
    try:
        return fn()
    finally:
        cs.stamnum.read, cs._stam.over_cap = orig_read, orig_over

def scene_read_retry(rp):
    """⑦ 误读（64 → 4）必须重读，重读对了就以真值为准。"""
    got, kind = _with_stub_read(
        [{"cur": 4, "cap": 120}, {"cur": 64, "cap": 120}],
        lambda: cs.read_stamina_check(object(), 79, gap=0))
    ok = kind == "ok" and got is not None and got["cur"] == 64
    return ok, (f"首次读 4（推算 79，不可能）→ kind={kind} "
                f"cur={None if got is None else got['cur']}（期望 ok / 64）")

def scene_read_implausible(rp):
    """⑧ 连着都读成 4 → 判不可信，停手（不能拿错读数继续扫）。"""
    got, kind = _with_stub_read(
        [{"cur": 4, "cap": 120}] * 3,
        lambda: cs.read_stamina_check(object(), 79, gap=0))
    ok = kind == "implausible" and got is None
    return ok, f"三次都读 4 → kind={kind}（期望 implausible，绝不采信）"

def scene_read_unreadable(rp):
    """⑨ 一次都读不到 → unreadable（保持旧行为: 按推算走，但不据此判成功）。"""
    # 3 次严格 + 2 次宽松（2026-12-14 加了宽松兜底）都应读不到
    got, kind = _with_stub_read([None] * 5,
                               lambda: cs.read_stamina_check(object(), 79, gap=0))
    ok = kind == "unreadable" and got is None
    return ok, f"三次都读不到 → kind={kind}（期望 unreadable）"

def scene_start_pill(rp):
    """⑩ 起始读数与「药丸亮黄」矛盾时必须重读（209 读成 9 的假成功）。"""
    got = _with_stub_read([{"cur": 9, "cap": 120}, {"cur": 209, "cap": 120}],
                          lambda: cs.read_stamina_start(object(), gap=0), over=True)
    ok = got is not None and got["cur"] == 209
    return ok, (f"药丸亮黄却先读成 9 → 重读得 "
                f"{None if got is None else got['cur']}（期望 209）")

def scene_start_pill_full(rp):
    """⑪ 满格药丸也是黄的: 119/120 必须直接采信（2026-12-13 实跑卡死回归）。"""
    got = _with_stub_read([{"cur": 119, "cap": 120}] * 3,
                          lambda: cs.read_stamina_start(object(), gap=0), over=True)
    ok = got is not None and got["cur"] == 119
    return ok, f"药丸亮黄但读数 119/120（满格）→ {None if got is None else got['cur']}（期望 119）"

def scene_lenient(rp):
    """⑫ 严格阈值全灭 + 宽松连读两次一致 + 过物理校验 → 采信（2026-12-14 18/120 回归）。"""
    def run(seq):
        return _with_stub_read(seq, lambda: cs.read_stamina_check(object(), 33, gap=0))
    got, kind = run([None, None, None, {"cur": 18, "cap": 120}, {"cur": 18, "cap": 120}])
    ok1 = kind == "ok" and got is not None and got["cur"] == 18
    got2, kind2 = run([None, None, None, {"cur": 18, "cap": 120}, {"cur": 17, "cap": 120}])
    ok2 = kind2 == "unreadable" and got2 is None
    got3, kind3 = run([None, None, None, {"cur": 4, "cap": 120}, {"cur": 4, "cap": 120}])
    ok3 = kind3 == "implausible" and got3 is None
    ok = ok1 and ok2 and ok3
    return ok, (f"一致 18 → {kind}/{None if got is None else got['cur']}（期望 ok/18）"
                f" · 不一致 → {kind2}（期望 unreadable）"
                f" · 宽松 4 也不合理 → {kind3}（期望 implausible）")

def scene_no_ad(rp):
    """⑥ 硬约束：源码里不许出现对「双倍奖励」的点击。"""
    src = Path(cs.__file__).read_text(encoding="utf-8")
    bad = [ln.strip() for ln in src.splitlines()
           if "sweep_double" in ln and "click" in ln and not ln.strip().startswith("#")]
    plan_ok = ("不点" in cs.PLAN) and ("双倍奖励" in cs.PLAN)
    ok = (not bad) and plan_ok
    return ok, ("源码/计划均无「点双倍奖励」，PLAN 明示不点" if ok
                else f"发现点击双倍奖励: {bad} / PLAN 说明缺失")


def scene_cost_read(rp):
    """⑬ row_cost 读消耗: 2026-12-19 漏读回归（字位差 1~3px → 一律按 15 保守）。

    实跑 cs2_20261219-160752.log 每行都打「消耗认不出 → 按 15 保守处理」→ 剩 21 点
    时把可扫行全当 ⚡15 → 判「再扫跌破 10」收工。真因: 固定 ROI 直接 matchTemplate
    只得 0.882/0.895(< 0.90)，因为剪片边界与真帧差 1~3px。改成「补边 + 各自取最佳
    位移分数」后正解升到 0.98+。
    → 这里用**当天四张真留证帧**逐行复读，钉死「10/15 都能读出来」。
    """
    import cv2

    shots = Path(__file__).resolve().parents[2] / "shots"
    # 每张帧的期望消耗（按面板行 y 从上到下；由人工核对留证图得出）。
    # ⚠ 夹具独立命名 `_csstest_*`，绝不直接用 `_cs_*`/`_cs2_*` 留证名 —— 实跑会重写
    #   那些文件，自检就会拿错样本报假 FAIL（见本文件头的「夹具独立命名」条）。
    want = {
        "_csstest_cost_panel_4s.png": [10, 15, 10, 15],
        "_csstest_cost_panel_5s.png": [15, 10, 15, 10],
        "_csstest_cost_final_4s.png": [15, 15, 15, 15],
        "_csstest_cost_final_5s.png": [15, 15, 15, 15],
    }
    probs, notes = [], []
    for fn, exp in want.items():
        img = cv2.imread(str(shots / fn))
        if img is None:
            probs.append(f"缺留证帧 {fn}")
            continue
        btn = cv2.imread(str(Path(__file__).resolve().parents[2] / "templates" / "sweep_btn.png"))
        res = cv2.matchTemplate(img, btn, cv2.TM_CCOEFF_NORMED)
        rows = []
        work = res.copy()
        for _ in range(6):
            mn, mx, mnl, mxl = cv2.minMaxLoc(work)
            if mx < 0.95:
                break
            cx, cy = mxl[0] + btn.shape[1] // 2, mxl[1] + btn.shape[0] // 2
            rows.append((cy, cs.row_cost(img, cx, cy)))
            work[max(0, mxl[1] - 20):mxl[1] + 20,
                 max(0, mxl[0] - 30):mxl[0] + 30] = 0
        got = [c for _, c in sorted(rows)]
        notes.append(f"{fn.replace('_', '', 1)[:18]}={got}")
        if got != exp:
            probs.append(f"{fn} 读出 {got}, 期望 {exp}")
    return not probs, ("四张真帧的 10/15 全部读出: " + " | ".join(notes)
                       if not probs else "; ".join(probs))

def scene_verdict_boundary(rp):
    """⑭ 收工判定边界: 「清到整跳粒度边界」必须算正常收工(2026-12-19 code=1 回归)。

    实跑第二次体力清空: 起始 116/120 → 扫到剩 21，可扫行全是 ⚡15(21-15=6 < 10)
    → no_affordable 收工，却按「未到目标区间」返回 False。用户口径是「留 10~20」，
    扫到 21 就是粒度边界、扫到 6 才是错。
    """
    cases = [
        # (剩余, 原因, 真扫轮数, 期望, 说明)
        (21, "no_affordable", 12, True, "21 点全是 15 一跳 → 边界, 算成功"),
        (15, "reached_target", 5, True, "落在 10~20 → 成功"),
        (24, "one_material_only", 6, True, "材料耗尽且真扫过 → 成功"),
        (7, "overshoot", 3, True, "已跌破下限且真扫过 → 成功"),
        (21, "no_affordable", 0, False, "一次都没扫 → 不许白拿成功"),
        (24, "one_material_only", 0, False, "材料耗尽但零轮次 → 不算"),
        (40, "max_rounds", 20, False, "跑满仍未达标 → 失败"),
        (40, "read_implausible", 4, False, "读数不可信停手 → 失败"),
        (35, "no_panel", 2, False, "面板丢失 → 失败"),
    ]
    probs, notes = [], []
    for remain, reason, ok, exp, why in cases:
        got = cs.verdict(remain, reason, ok)
        notes.append(f"{remain}/{reason}/{ok}→{got}")
        if got != exp:
            probs.append(f"{why}: 得 {got}, 期望 {exp}")
    return not probs, (" / ".join(notes) if not probs else "; ".join(probs))


if __name__ == "__main__":
    st.run_one("clear_stamina 体力清空自检", [
        ("① 超上限真帧(首页) → over_cap=True", [OVER], scene_over),
        ("② 上限内真帧(首页) → over_cap=False", [OK], scene_ok),
        ("③ 面板压暗态 + 超上限 → 仍判 True", [PANEL], scene_panel),
        ("④ 面板压暗态 + 上限内 → 仍判 False(盲区回归)", [PANEL_OK], scene_panel_ok),
        ("⑤ 已在 10~20 区间 → 零点击", [LOW], scene_noop),
        ("⑥ 硬约束：绝不点双倍奖励", [], scene_no_ad),
        ("⑦ 回读 64→4 这类误读要重读", [], scene_read_retry),
        ("⑧ 误读持续 → 停手不采信", [], scene_read_implausible),
        ("⑨ 完全读不到 → unreadable(不判成功)", [], scene_read_unreadable),
        ("⑩ 起始读数与药丸亮黄矛盾 → 重读", [], scene_start_pill),
        ("⑪ 满格药丸也黄: 119/120 直接采信", [], scene_start_pill_full),
        ("⑫ 严格读不出 → 宽松连读一致才采信", [], scene_lenient),
        ("⑬ row_cost 读消耗: 四张真帧 10/15 全读出", [], scene_cost_read),
        ("⑭ 收工判定边界: 粒度边界算正常收工", [], scene_verdict_boundary),
    ])
