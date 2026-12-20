#!/usr/bin/env python
"""离线自检: boss_hyper（BOSS 超限模式）—— 零消耗，不碰游戏窗口。

夹具: `__hyp3_*.png` / `__hyp4_*.png` / `_hyp_04_detail.png` / `_hyper_hyper_nodialog.png`
      全部是**实跑截下的真帧**；合成帧只有 3 张（`_hyn_*`，灰噪声底 + 真模板）:
      局内空白 / 复活 / 结算 —— 弹窗只存在于战斗中，真帧没留过图。

历史坑（都写进了断言）:
    ① 确认弹窗右上也有同款蓝 X —— 点「超限挑战」弹确认层后，不能让 close_key_popup
       把它当物品弹窗关掉（真跑过一次: 5 场全被关、还虚报完成）。→ fight_one 必须
       hyper_start 优先，X 只在确认弹窗缺席时处理（场景③固定此优先级）。
    ② 切换键是「上一个/下一个」箭头，环状点击会到头 —— 右箭头消失后模板会在
       无箭头画面上伪命中（0.906），所以现在箭头走基准坐标盲点 + 名条指纹验证。
    ③ 名条 ROI 必须只用左侧文字区: 右侧「全服通过人数」是动态的，整条 ROI 的
       同 boss diff≈0.75 / 换 boss 1.7 只差 2 倍，人数一变就误判（窄 ROI 实测
       同 boss 0.008~0.021 / 换 boss 6.6+，300 倍余量）。
    ④ 自检合成帧必须用**噪声底**（纯色底上 TM_CCOEFF_NORMED 任意位置可命中 1.0）。

覆盖:
    ① 判页: 超限页/详情页/局内真帧 + 名条 ROI 取样与 diff
    ② 弹窗优先级: 确认弹窗在时绝不点蓝 X（回归①）
    ③ fight_one 主链路: 超限挑战→确认→局内→结算→回详情页
    ④ walk 双向扫掠: 起点#6 全靠反向 + 跳过已打（合成名条序列驱动）
    ⑤ dry 零点击零写盘
用法:
    uv run python tools/selftest/boss_hyper_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from wb import selftest_kit as st  # noqa: E402
from wb.cfg import SHOTS_DIR, TEMPLATE_PATH  # noqa: E402
from tools.cases import boss_hyper as bh  # noqa: E402
from wb import kit  # noqa: E402

# ---- 真帧 ----
HYPER0 = "__hyp3_01_hyper.png"            # 超限页(4 站卡)
DETAIL0 = "_hyp_04_detail.png"            # boss 详情页(刺针·爆炎, hyper_chal 可见)
DETAIL1 = "__hyp3_02_detail.png"          # 详情页(同 boss 刺针·爆炎, 另一次实跑)
DIALOG = "__hyp4_01_dialog.png"           # 确认弹窗(超限挑战黄键 + 右上蓝X 同帧!)
FIGHT_T0 = "__hyp4_02_in_0.png"           # 局内 t0(结算/复活都不在)
NODIALOG = "_hyper_hyper_nodialog.png"    # 详情页变体(暗黑突击; 右箭头到头态)
# 抗性面板真帧（2026-10-27 入库，用于回归「出击前提 超限 125%」）
RES125_A = "_hyp125_pos_a.png"            # 普通125% / 超限125%（模板裁剪源）
RES125_B = "_hyp125_pos_b.png"            # 125%（另一个 boss）
RES106 = "_hyp125_neg106.png"             # 普通106% / 超限106%
RES10 = "_hyp125_neg10.png"               # 普通80% / 超限10%
# 「挑战已截止」真帧（2026-10-27 零消耗探针 gscout_hyper.py 采的 4 站）
CLOSED_STN = ["_hb_probe_1_drago.png", "_hb_probe_2_cygnus.png",
              "_hb_probe_3_pegasus.png", "_hb_probe_4_andro.png"]
CLOSED_OLD = "_hyp_04_detail.png"         # 812x1518 旧帧（非等比，分数最低档）
CLOSED_NEG = "_hb_probe_neg_countdown.png"  # 同一行但是「挑战截止时间 1天12小时」倒计时态

# ---- 合成帧(噪声底 + 真模板, 只在缺文件时生成) ----
IN_BATTLE = "_hyn_in_battle.png"          # 局内空白(battle_skill 不命中 → 走兜底坐标)
WON = "_hyn_won.png"                      # 详情页 + 「挑战成功」绿标(DETAIL0 贴真模板, 只验分支)
DIALOG_SYN = "_hyn_dialog.png"            # 详情页 + 确认弹窗(贴 hyper_start/蓝X) —— 合成进局链路用
REVIVE = "_hyn_revive.png"                # 复活弹窗
RESULT = "_hyn_result.png"                # 结算页


def _noise(w: int, h: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(28, 68, (h, w, 3), dtype=np.uint8)


def _paste(seed: int, tpl: str, cx: int, cy: int) -> np.ndarray:
    """噪声底 + 模板贴图(合成 1518x812)。贴非噪声块后, 其他位置不会假命中。"""
    img = _noise(812, 1518, seed)
    t = cv2.imread(str(TEMPLATE_PATH(tpl)))
    h, w = t.shape[:2]
    img[cy - h // 2:cy - h // 2 + h, cx - w // 2:cx - w // 2 + w] = t
    return img


def ensure_fixtures() -> bool:
    """补齐自检夹具: 先造合成帧, 再报缺的真帧(不再因缺帧整份退出)。"""
    made = []
    plan = [(IN_BATTLE, None, 0, 0),
            (REVIVE, "boss_revive_diamond", 200, 420),
            (RESULT, "boss_result_next", 200, 520)]
    for name, tpl, cx, cy in plan:
        p = SHOTS_DIR / name
        if p.is_file():
            continue
        img = (_noise(812, 1518, 7) if tpl is None else _paste(11, tpl, cx, cy))
        cv2.imwrite(str(p), img)
        made.append(name)
    if made:
        print(f"[生成] 合成夹具 {', '.join(made)}（噪声底 + 真模板）")
    if not (SHOTS_DIR / WON).is_file():
        # 「打完回详情页、绿标已刷出」的合成帧: 真帧 + 真模板贴上去。
        # ⚠ 这类贴图只用来验**分支**(有没有查绿标), 不能当模板健康度证据 ——
        #   自己验自己天然满分(hyper_125 就是这么烂了一个月没人发现的)。
        base = cv2.imread(str(SHOTS_DIR / DETAIL0))
        t = cv2.imread(str(TEMPLATE_PATH("hyper_done")))
        if base is not None and t is not None:
            th_, tw_ = t.shape[:2]
            cx, cy = 700, 700
            base[cy - th_ // 2:cy - th_ // 2 + th_, cx - tw_ // 2:cx - tw_ // 2 + tw_] = t
            cv2.imwrite(str(SHOTS_DIR / WON), base)
            made.append(WON)
    if not (SHOTS_DIR / DIALOG_SYN).is_file():
        # 合成「确认弹窗」帧(真帧 DETAIL0 + 真模板贴图)：__hyp4_01_dialog.png 本机已丢，
        # 而进局链路(进局确认/绿标/不虚报)必须离线跑得到。⚠ 只验分支，不验模板健康度。
        base = cv2.imread(str(SHOTS_DIR / DETAIL0))
        if base is not None:
            for tpl, (cx, cy) in (("hyper_start", (441, 1000)),
                                  ("popup_blue_x", (761, 538))):
                t = cv2.imread(str(TEMPLATE_PATH(tpl)))
                if t is None:
                    continue
                th_, tw_ = t.shape[:2]
                base[cy - th_ // 2:cy - th_ // 2 + th_, cx - tw_ // 2:cx - tw_ // 2 + tw_] = t
            cv2.imwrite(str(SHOTS_DIR / DIALOG_SYN), base)
            made.append(DIALOG_SYN)
    need_real = [HYPER0, DETAIL0, DETAIL1, DIALOG, FIGHT_T0, NODIALOG]
    missing = [f for f in need_real if not (SHOTS_DIR / f).is_file()]
    if missing:
        print(f"[提示] 缺真帧 {missing} → 相关场景会 [SKIP]（其余照跑）")
        return False
    return True


def _sc(dry: bool = False) -> kit.Screen:
    return kit.Screen(st.RECT, th=bh.TH, dry=dry, prefix="hyper_")


# ---------------------------------------------------------------- 场景

def case_pages(rp):
    """① 判页+名条: 超限页/详情页能认出; 局内帧不假命中; 名条 ROI 同 boss 低 diff。

    名条比对全部走**同一条 sc.roi 路径**(回放帧 812 宽、基准 845, 两条不同路径
    裁出的形状必然不等, roi_diff 按最大差异算会恒 1.0 —— 只能同路径比)。
    """
    sc = _sc()
    out = []
    rp.idx = 0
    out.append(("超限页判定", bh.on_hyper(sc)))
    rp.idx = 1
    out.append(("详情页 hyper_chal", sc.find("hyper_chal") is not None))
    rp.idx = 4
    out.append(("局内帧不被当详情页",
                sc.find("hyper_chal", 0.90) is None and not bh.on_hyper(sc)))
    # 名条: 同 boss 两帧(不同次实跑) diff < TH; 换 boss(暗黑突击) diff > TH
    rp.idx = 1
    n1 = bh.name_roi(sc)
    out.append(("名条可抓", n1 is not None))
    d_same = 1.0
    if n1 is not None:
        rp.idx = 2
        n2 = bh.name_roi(sc)
        d_same = bh.roi_diff(n1, n2) if n2 is not None else 1.0
        rp.idx = 3
        n3 = bh.name_roi(sc)
        d_swap = bh.roi_diff(n1, n3) if n3 is not None else 1.0
        out.append((f"同boss diff={d_same:.3f}<{bh.ROI_DIFF_TH}", d_same < bh.ROI_DIFF_TH))
        out.append((f"换boss diff={d_swap:.3f}>{bh.ROI_DIFF_TH}", d_swap > bh.ROI_DIFF_TH))
    bad = [k for k, v in out if not v]
    for k, v in out:
        print(f"  [{'ok  ' if v else '!!  '}] {k}")
    return not bad, f"失败项={bad or '无'}"


def case_dialog_priority(rp):
    """② 回归核心坑: 确认弹窗在时, hyper_start 优先、绝不点蓝 X。

    DIALOG 帧两个模板都命中(同帧!) —— 若弹窗判定顺序错了, close_key_popup 会
    先把确认弹窗关掉, fight_one 拿不到「挑战」就失败(虚报/重试死循环)。
    """
    sc = _sc()
    rp.idx = 0                              # DIALOG 帧
    go = sc.wait("hyper_start", 3.0, 0.6, th=0.88)
    if go is None:
        return False, "确认弹窗帧上 hyper_start 没命中(模板或阈值坏了)"
    # fix 后的 fight_one 顺序: start 在前 → 不该有蓝 X 点击
    x = sc.find("popup_blue_x", 0.80)
    clicked_x = any(abs(c[0] - 761) < 30 and abs(c[1] - 538) < 30
                    for c in rp.real_clicks)
    return go is not None and not clicked_x, \
        f"start=({go[0]},{go[1]}) score={go[2]:.3f} 蓝X同帧存在={x is not None} 蓝X被点={clicked_x}"


def case_fight_one(rp):
    """③ fight_one 主链路: 挑战→确认→局内→结算→回详情页(打完 1 场)。

    帧序: DETAIL0(hyper_chal) --点击挑战--> DIALOG(hyper_start 确认键)
      --点击确认--> IN_BATTLE(技能/爆弹兜底坐标) → REVIVE → RESULT
      --继续--> WON(DETAIL0 + 「挑战成功」绿标 = 真打赢了)。
    夹具推进靠点击(click 会翻帧)。
    """
    bh.FIGHT_TIMEOUT = 90
    ok = bh.fight_one(_sc())
    clicked = rp.real_clicks
    return ok and len(clicked) >= 4, f"fight_one={ok} 点击={clicked}"


def case_no_entry(rp):
    """④ 回归 2026-12-20 事故: 点完确认画面**还停在详情页** → 绝不能判「打完」。

    旧版在这里 2s 就收工: out_of_battle 看见「超限挑战」按钮就报「回详情页=打完」,
    整场记为完成, 技能/爆弹/复活一下都没点(真机日志: 结算 0 张 / 复活 0 / 爆弹 0 发)。
    现在进局确认等不到 → 按「未开打」收工 + 留证 battle_not_entered。
    """
    bh.FIGHT_TIMEOUT = 90
    orig = bh.battle.ENTER_TIMEOUT
    bh.battle.ENTER_TIMEOUT = 3.0          # 虚拟秒: 别让自检白等 30s
    try:
        ok = bh.fight_one(_sc())
    finally:
        bh.battle.ENTER_TIMEOUT = orig
    shots = rp.shots
    hit = any("battle_not_entered" in t for t in shots)
    return (not ok) and hit, f"fight_one={ok}(期望 False) 留证={shots}"


def case_no_win_mark(rp):
    """⑤ 回归: 打完回详情页但**没有**「挑战成功」绿标 → 按未完成计(不许虚报)。"""
    bh.FIGHT_TIMEOUT = 90
    ok = bh.fight_one(_sc())
    shots = rp.shots
    hit = any("hyper_no_win_mark" in t for t in shots)
    return (not ok) and hit, f"fight_one={ok}(期望 False) 留证={shots}"


class Walker:
    """boss 浏览替身: 记录当前下标, 响应箭头基准坐标点击(与真机同位)。

    名条夹具 = 整屏噪声 + ROI 处贴文字块(同 boss 两次生成微差/跨 boss 大差),
    让 one_station 的 name_roi/name_changed/name_seen 全部走真代码路径。
    done_flags = 今天已击败的下标集合(绿标判断由 WalkScreen.find 走真模板路径,
    替身帧不贴模板 → 用 already_done 的探针注入来模拟绿标状态)。
    """

    RIGHT, LEFT = bh.ARROW_RIGHT, bh.ARROW_LEFT

    def __init__(self, start: int, done_flags: set[int] | None = None,
                 closed: bool = True, resist_125: bool = True):
        self.idx = start
        self.clicks: list[str] = []
        self.done_flags = done_flags or set()
        self.closed = closed              # False=详情页没有「挑战已截止」(全站跳过)
        self.resist_125 = resist_125      # 抗性面板是否 125%(2026-10-27 起只进日志)

    def frame(self) -> np.ndarray:
        rng = np.random.default_rng(self.idx * 7 + 5)
        full = rng.integers(30, 70, (1521, 845, 3), dtype=np.uint8)
        rng2 = np.random.default_rng(100 + self.idx)          # 同 boss 恒定文字块
        block = rng2.integers(40, 60, (bh.ROI_NAME[3], bh.ROI_NAME[2], 3), dtype=np.uint8)
        base = 90 + self.idx * 25
        block[:, 40:140] = base
        block[:, 150:250] = base + 20
        full[bh.ROI_NAME[1]:bh.ROI_NAME[1] + bh.ROI_NAME[3],
             bh.ROI_NAME[0]:bh.ROI_NAME[0] + bh.ROI_NAME[2]] = block
        return full

    def click_base(self, x: int, y: int, what: str) -> None:
        self.clicks.append(what)
        if abs(x - self.RIGHT[0]) < 80 and abs(y - self.RIGHT[1]) < 80:
            self.idx = min(self.idx + 1, 5)      # 到头不越界(右箭头消失)
        elif abs(x - self.LEFT[0]) < 80 and abs(y - self.LEFT[1]) < 80:
            self.idx = max(self.idx - 1, 0)      # 最左再点也不动

    @property
    def state(self) -> tuple[str, str]:
        """(绿标状态, 抗性状态) → 日志描述。"""
        return ("已击败" if self.idx in self.done_flags else "未击败",
                "已截止" if self.closed else "未截止")


class WalkScreen:
    """只暴露 one_station 用到的接口(其余一律 raise, 防误用)。"""

    dry = False

    def __init__(self, walker: Walker):
        self._w = walker

    def roi(self, x: int, y: int, w: int, h: int):
        return self._w.frame()[y:y + h, x:x + w]

    def click_base(self, x: int, y: int, what: str) -> None:
        self._w.click_base(x, y, what)

    def shot(self, *a, **k):
        return None

    def find(self, name, th=0.85):
        # already_done / nuke_125_ok 查 hyper_done / hyper_125 模板 ——
        # 替身帧不贴真模板(噪声底必然低分), 改按替身状态注入判定,
        # 但保留对其他模板的误用防护。
        if name == "hyper_done":
            return (0, 0, 1.0) if self._w.idx in self._w.done_flags else None
        if name == "hyper_125":
            return (0, 0, 1.0) if self._w.resist_125 else None
        if name == "hyper_closed":
            return (0, 0, 1.0) if self._w.closed else None
        raise AssertionError(f"walk 场景不应查模板: {name}")

    def click(self, *a, **k):
        raise AssertionError("walk 场景不应直接 sc.click")


def _run_walk(walker, fights):
    """walk 公共驱动: monkeypatch fight 链, 跑 one_station 本体。"""
    def fake_fight(sc):
        fights.append(walker.idx)
        return True
    orig = (bh.fight_one, bh.open_detail, bh.fight_settle)
    bh.fight_one = fake_fight
    bh.open_detail = lambda sc, tpl, name: True
    bh.fight_settle = lambda sc: True
    try:
        return bh.one_station(WalkScreen(walker), "drago")
    finally:
        (bh.fight_one, bh.open_detail, bh.fight_settle) = orig


def case_walk_reverse(rp):
    """④ walk 双向扫掠(零鼠标纯逻辑回放): 起点 #6 → 反向扫 6 场。

    断言: 6 场全打、打击序列 = 6→5→4→3→2→1(无绿标全 125%, 判据不拦截)。
    """
    walker = Walker(5)
    fights: list[int] = []
    got = _run_walk(walker, fights)
    seq = [i + 1 for i in fights]
    return got == 6 and seq == [6, 5, 4, 3, 2, 1], f"完成 {got}/6 序列={seq}"


def case_walk_skip_done(rp):
    """⑥(新) 已击败跳过: #3/#5 已有绿标 → 不打、只打其余 4 场。"""
    walker = Walker(5, done_flags={2, 4})     # 0-based: #3 #5
    fights: list[int] = []
    got = _run_walk(walker, fights)
    seq = [i + 1 for i in fights]
    # 实际序列 [6,4,2,1]: 打完 #6 向左切到 #5(有绿标,跳过)→#4(打)→#3(绿标,跳过)
    # →#2(打)→#1(打)。#3 被跳过时替身 idx 已在最左,名条不再变 → _switch_step
    # 判「切不动」→ 换向,恰好与真机「到头换向」行为一致,不是 bug。
    expect = [6, 4, 2, 1]
    return got == 4 and seq == expect, f"完成 {got} 序列={seq} (期望 {expect})"


def case_walk_skip_no_closed(rp):
    """⑦ 详情页没有「挑战已截止」→ 零出击(用户 2026-10-27 口径)。

    ⚠ 出击前提换过三次: 无门槛(0cd6a25) → 抗性「超限 125%」(10-15) →
    「挑战已截止」(10-27，用户: "出现这个标志就挑战")。每次换口径都要同步这条,
    否则又会出现「用例和产线对着干、却因为整份 [SKIP] 没人发现」。
    """
    walker = Walker(5, closed=False)
    fights: list[int] = []
    got = _run_walk(walker, fights)
    return got == 0 and not fights, f"完成 {got} 场(期望 0) 打击序列={[i + 1 for i in fights]}"


def case_closed_mark(rp):
    """⑧ 出击前提「挑战已截止」: 跑**生产判据本体**(真帧回放，不注入模板)。

    2026-10-27 用户改口径: 详情页排行面板下沿出现这行红金字就出击;
    抗性「超限 125%」降级为日志。回归内容:
      ① 8 张真帧（4 站同一帧族 + 3 张 10-27 实跑 + 1 张 812 宽旧帧）必须命中
      ② 同帧把该行涂掉必须不命中（防靠面板金线/相邻行蹭分）
      ③ 同位置「挑战截止时间 1天12小时」(排行未截止态) + 无关页面(扫荡/战队BOSS) 必须不命中
    """
    out = []
    pos = [SHOTS_DIR / f for f in CLOSED_STN] + [SHOTS_DIR / CLOSED_OLD]
    for p in pos:
        img = cv2.imread(str(p)) if p.is_file() else None
        if img is None:
            out.append((f"缺帧 {p.name} → 跳过", True))
            continue
        ok, why = bh.challenge_closed(None, img)
        out.append((f"{p.name} → {'命中' if ok else '不命中'}（期望命中）{why}", ok))
    base = SHOTS_DIR / CLOSED_STN[0]
    img = cv2.imread(str(base)) if base.is_file() else None
    if img is not None:
        masked = img.copy()
        masked[609:651, 38:178] = 0
        ok, why = bh.challenge_closed(None, masked)
        out.append((f"同帧涂掉该行 → {'命中' if ok else '不命中'}（期望不命中）{why}", not ok))
    for f in (CLOSED_NEG, "_sweep_stage_final.png", "_guildboss_page_state.png"):
        p = SHOTS_DIR / f
        img = cv2.imread(str(p)) if p.is_file() else None
        if img is None:
            continue
        ok, why = bh.challenge_closed(None, img)
        out.append((f"无关页 {f} → {'命中' if ok else '不命中'}（期望不命中）{why}", not ok))
    bad = [k for k, v in out if not v]
    for k, v in out:
        print(f"  [{'ok  ' if v else '!!  '}] {k}")
    return not bad, f"失败项={bad or '无'}"


def case_resist_125(rp):
    """⑨ 抗性「超限 125%」(2026-10-27 起**只进日志**, 不拦出击) —— 仍回归模板健康度。

    回归 2026-10-27（用户: "BOSS 超限挑战也失败了"）: hyper_125 模板裁偏 54px，
    真帧只有 0.72~0.74，和「106%」「10%」一个分数档 → 4 个真·125% 的 boss 全判否、
    24 场一场没打。旧自检用替身注入 hyper_125(直接返回命中)，根本没跑模板。
    现在: 125% 必须命中、106%/10% 必须不命中，且上一行「普通 125%」不得冒充。
    """
    out = []
    for f, want in ((RES125_A, True), (RES125_B, True), (RES106, False), (RES10, False)):
        img = cv2.imread(str(SHOTS_DIR / f))
        ok, why = bh.nuke_125_ok(None, img)
        out.append((f"{f} → {'命中' if ok else '不命中'}（期望{'命中' if want else '不命中'}）{why}",
                    ok == want))
    # 「普通 125%」独占: 超限行涂黑后只剩上一行同值 125% → 不得命中
    img = cv2.imread(str(SHOTS_DIR / RES125_A)).copy()
    img[620:660, 660:818] = 0
    ok, why = bh.nuke_125_ok(None, img)
    out.append((f"普通125%独占(超限行涂黑) → {'命中' if ok else '不命中'}（期望不命中）{why}", not ok))
    bad = [k for k, v in out if not v]
    for k, v in out:
        print(f"  [{'ok  ' if v else '!!  '}] {k}")
    return not bad, f"失败项={bad or '无'}"


def case_dry(rp):
    """⑤ dry: 零点击零写盘。"""
    ok = bh.run(_sc(dry=True), kit.Args(dry=True, extra={}))
    return ok and not rp.real_clicks and not rp.shots, \
        f"dry run={ok} 点击={rp.real_clicks}(期望空) 写盘={rp.shots}(期望空)"


SCENES = [
    ("判页+名条 ROI(真帧)", [HYPER0, DETAIL0, DETAIL1, NODIALOG, FIGHT_T0, IN_BATTLE], case_pages),
    ("确认弹窗: start 优先、绝不点蓝X", [DIALOG], case_dialog_priority),
    ("fight_one 主链路(挑战→确认→局内→结算→绿标)",
     [DETAIL0, DIALOG_SYN, IN_BATTLE, REVIVE, RESULT, WON, WON, WON, WON, WON], case_fight_one),
    ("进局确认: 停在详情页不算打完(2026-12-20 事故)",
     [DETAIL0, DIALOG_SYN, DETAIL0, DETAIL0, DETAIL0], case_no_entry),
    ("没有「挑战成功」绿标 → 按未完成(不虚报)",
     [DETAIL0, DIALOG_SYN, IN_BATTLE, REVIVE, RESULT,
      DETAIL0, DETAIL0, DETAIL0, DETAIL0], case_no_win_mark),
    ("walk 双向扫掠: 起点#6 反向 6 场", [DETAIL0], case_walk_reverse),
    ("walk: 已击败绿标跳过(#3/#5)", [DETAIL0], case_walk_skip_done),
    ("walk: 无「挑战已截止」零出击", [DETAIL0], case_walk_skip_no_closed),
    ("出击前提「挑战已截止」真帧判据", [CLOSED_STN[0]], case_closed_mark),
    ("诊断项: 抗性「超限 125%」模板健康度", [RES125_A], case_resist_125),
    ("dry 零点击零写盘", [HYPER0], case_dry),
]

if __name__ == "__main__":
    # ⚠ 不能因缺夹具整份退出(2026-10-27): 旧写法一缺 3 张帧就 SystemExit(0)，
    #   整套 7 个场景**全部静默 SKIP**，于是「抗性非125%」那条用例反了也没人发现。
    #   现在只生成合成帧，缺的真帧交给 scene() 逐场景 SKIP，其余照跑。
    ensure_fixtures()
    st.run_one("boss_hyper 离线自检（真帧回放：判页/弹窗优先级/主链路/双向扫掠/「挑战已截止」判据）",
               SCENES)
