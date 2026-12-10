#!/usr/bin/env python
"""离线自检: 窗口缩放下的模板匹配（灰区细比例精修 + 同款多命中）—— 零消耗、**不要真帧夹具**。

为什么单独一个套件（2026-10-18 事故）:
    用户把窗口拖到 758x1397（模板基准是 845x1521）后，导弹猎场闪击被判「对话框不是本卡」
    白丢一轮（明明就是极难）。根因**不在用例**，在 wb/bot.py 的窗口自适应:
      粗候选只有「按宽 / 按高 / 折中 / 原尺寸」几档整比例，相邻差 ~2%；真比例若落在两档之间，
      细字模板（mh_dlg_title 258x52）在最近候选上只剩 **0.82**（阈值 0.85）→ 判「不在场」。
      同一张真帧按真比例细扫是 **0.94**。于是加了「灰区细比例精修」（见 bot.py 的 GRAY_LO）。
    还有一处 wb/kit.py 的 find_all: 缩放图缓存按 `id(帧)` 命中，涂黑做 NMS 后缓存照旧返回
    旧图 → 同一命中被返回 4 次，另外两张同款卡的键一个都找不到（导弹猎场也吃这个亏）。

为什么不用真帧: shots/ 不入库、清理过就整份 SKIP（本机 601 那批真帧已丢）。
    这里改用**替身匹配器**把几何放大成确定性的可断言信号 ——
    换掉 bot._match_score（白盒: 实现改名/改结构时这里要跟着改；2026-12-10 灰度匹配
    上线后，它才是「一次候选匹配」的唯一接缝），
    让「分数」只由「模板在该候选画布上的实际比例」决定，
    斜率取真帧实测值（比例偏 1.26% → 0.94 掉到 0.82，即 0.98-14×误差）。
    这样不依赖 cv2 版本 / 机器 / 截图，但仍完整走生产代码的
    「候选生成 → 阈值判定 → 灰区 → 精修 → 坐标反映射 → 比例学习」全链路。

覆盖:
    ① 真比例落在粗候选之间时: 粗候选**全不过阈值**（断言，否则本用例失去意义）
       → 灰区精修必须救回来，落点正确、且把真比例学进 bot.fine_k
    ② 真缺席的模板不被救: 离所有候选(含精修范围)都太远 → 灰区门都不进，判缺席、零额外探测
    ③ 学到的真比例成为该窗口尺寸的首选候选（下一次一次探测就命中）
    ④ find_all 同款多命中: 合成帧贴两份同款模板 → 必须返回两个**不同位置**
       （旧代码 4 次都返回同一位置）
    ⑤ 窗口 == 基准时仍走 identity 原路径（零重采样、不写 hint/不学比例）

用法:
    uv run python tools/selftest/scale_window_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from wb import bot, kit, selftest_kit as st  # noqa: E402
from wb.cfg import TEMPLATE_PATH  # noqa: E402
from wb.selftest_kit import FakeRect  # noqa: E402

TH = 0.85
WIN = (758, 1397)          # 事故窗口尺寸（用户拖过窗口后的尺寸）
TRUE_S = 0.93              # 该尺寸下画布的真缩放（= 真帧实测: 模板在帧里是 0.93 倍）
SLOPE = 14.0               # 分数对比例误差的斜率（真帧: 误差 1.26% → 0.94→0.82）
BASE = 0.98                # 比例完全吻合时的分数
TPL_NAME = "mh_dlg_title"  # 事故模板（细字，对缩放最敏感）


def _score_at(true_s: float, k: float) -> float:
    """替身评分: 粗候选 k 下模板实际比例 = true_s×k，偏离 1 越多分越低。"""
    return max(0.0, BASE - SLOPE * abs(true_s * k - 1.0))


def _reset_cache() -> None:
    """清掉三个进程级缓存（测试钩子）—— 否则上一个用例学到的比例会串场。

    一律用 getattr 取（缺了就跳过）：这样在**修之前**的代码上跑，失败会落在
    「命中=None / 命中只有一处」这种**行为**上，而不是一个 AttributeError 把真信号盖住。
    """
    for nm in ("_FINE_K", "_GEOM_HINT", "_SIZE_NOTED"):
        d = getattr(bot, nm, None)
        if d is not None:
            d.clear()


def _learned_k(w: int, h: int):
    """该窗口尺寸已学到的真比例（旧代码没有 _FINE_K → None）。"""
    d = getattr(bot, "_FINE_K", None)
    return None if d is None else d.get((w, h))


class _ScaleProbe:
    """替身匹配器: 只按「模板在该候选画布上的比例」给分，并把命中钉在画布正中。

    命中钉在正中 → match_adaptive 反映射回客户区后必然落在 (W/2, H/2)，
    于是「坐标有没有跟着候选尺寸正确换算」也能一并断言。
    """

    def __init__(self, true_s: float, frame_w: int):
        self.true_s = true_s
        self.frame_w = frame_w
        self.calls: list[tuple[int, int]] = []      # 每次探测的 (cw, ch)
        self.full_color: list[bool] = []            # 探测轮是否允许整图彩色兜底

    def __call__(self, canvas, tpl, threshold=None, pre=None, full_color=True):   # noqa: ARG002
        # ⚠ 2026-12-10: 生产侧的「一次候选匹配」已收口到 bot._match_score（灰度优先 +
        #   彩色复核），不再直接调 match_template_score —— 替身要挂在新接缝上。
        #   返回三元组 (命中, 分数, 是否彩色复核)，与生产一致。
        ch, cw = canvas.shape[:2]
        self.calls.append((cw, ch))
        self.full_color.append(full_color)
        score = _score_at(self.true_s, cw / self.frame_w)
        return (cw // 2, ch // 2, score), score, True


def _with_probe(probe, img, tpl):
    real = bot._match_score
    bot._match_score = probe
    try:
        return bot.match_adaptive(img, tpl, TH)
    finally:
        bot._match_score = real


def _blank(size, tpl_shape=(52, 258)):
    return np.zeros((size[1], size[0], 3), np.uint8), np.zeros((*tpl_shape, 3), np.uint8)


def case_gray_refine(_rp):
    """① 灰区细比例精修: 真比例落在粗候选之间时必须仍命中，且学到真比例。"""
    _reset_cache()
    cands = bot._resize_candidates(*WIN)
    coarse = {cs: _score_at(TRUE_S, cs[0] / WIN[0]) for cs in cands}
    worst = max(coarse.values())
    if worst >= TH:
        # 前提被破坏 → 这个用例就证明不了「修的是真问题」，必须显式报出来
        return False, f"前提不成立: 粗候选最高分 {worst:.3f} 已过阈值 {TH}（候选={sorted(coarse)}）"
    probe = _ScaleProbe(TRUE_S, WIN[0])
    img, tpl = _blank(WIN)
    got = _with_probe(probe, img, tpl)
    exp_k = 1.0 / TRUE_S                        # 1.0753 —— 真比例
    k_got = _learned_k(*WIN)
    ok = (got is not None
          and abs(got[0] - WIN[0] // 2) <= 1 and abs(got[1] - WIN[1] // 2) <= 1
          and k_got is not None and abs(k_got - exp_k) <= 0.012)
    note = (f"粗候选最高 {worst:.3f} < {TH}（真候选=预修）→ 命中={got and (got[0], got[1])}"
            f" score={got and round(got[2], 3)} 学到比例={k_got and round(k_got, 4)}"
            f"(期望≈{exp_k:.4f}) 探测 {len(probe.calls)} 次")
    return ok, note


def case_no_false_positive(_rp):
    """② 真缺席的模板: 离所有候选都太远 → 灰区门都不进，判缺席且零额外探测。"""
    _reset_cache()
    true_s = 0.80                                # 真比例 1.25，粗候选最高只到 1.1148
    cands = bot._resize_candidates(*WIN)
    probe = _ScaleProbe(true_s, WIN[0])
    img, tpl = _blank(WIN)
    got = _with_probe(probe, img, tpl)
    ok = got is None and len(probe.calls) == len(cands)   # 一个候选一次，没进精修
    note = (f"真比例≈{1 / true_s:.3f}(各候选最高分 {max(_score_at(true_s, cs[0] / WIN[0]) for cs in cands):.3f}"
            f" < 灰区下限 {getattr(bot, 'GRAY_LO', 0.65)}) → 判缺席={got is None}，探测 {len(probe.calls)} 次"
            f"(=候选数 {len(cands)}，未进精修)")
    return ok, note


def case_fine_k_first(_rp):
    """③ 学到的真比例成为首选候选: 下一次只探测一次就命中。"""
    _reset_cache()
    if getattr(bot, "_FINE_K", None) is None:
        return False, "wb.bot 里没有 _FINE_K —— 比例学习（灰区精修）没装"
    bot._FINE_K[WIN] = 1.0 / TRUE_S               # 假装「上一次已经学到」
    probe = _ScaleProbe(TRUE_S, WIN[0])
    img, tpl = _blank(WIN)
    got = _with_probe(probe, img, tpl)
    first = probe.calls[0] if probe.calls else None
    exp_cw = round(WIN[0] / TRUE_S)
    ok = (got is not None and len(probe.calls) == 1
          and first is not None and abs(first[0] - exp_cw) <= 1)
    note = f"首选候选={first}(期望≈{exp_cw}px=学到的真比例) 探测次数={len(probe.calls)} 命中={got is not None}"
    return ok, note


def case_find_all(_rp):
    """④ find_all 同款多命中: 同帧两份同款模板必须都找到（旧代码只返回第一份 4 次）。

    ⚠ 模板要**预先缩到 q 倍**再贴: 这样命中的是「按高归一」那档非原尺寸候选，
      才会经过 `_scaled_canvas` 缓存（原尺寸那档短路，绕开缓存 → 旧 bug 暴露不出来）。
    """
    _reset_cache()
    tpl = cv2.imread(str(TEMPLATE_PATH(TPL_NAME)))
    assert tpl is not None, f"缺模板 {TPL_NAME}"
    # 取「按高归一」候选（REF 高 / 本窗高）—— 命中必须由它给出
    cw_c = round(WIN[0] * bot.REF_SIZE[1] / WIN[1])
    if (cw_c, bot.REF_SIZE[1]) not in bot._resize_candidates(*WIN):
        return False, f"前提不成立: 候选集里没有按高归一档 ({cw_c}, {bot.REF_SIZE[1]})"
    q = WIN[0] / cw_c                               # 0.9185 —— 贴进帧里时要缩到这么大
    tpl_q = cv2.resize(tpl, (round(tpl.shape[1] * q), round(tpl.shape[0] * q)),
                       interpolation=cv2.INTER_AREA)
    th, tw = tpl_q.shape[:2]
    img = np.full((WIN[1], WIN[0], 3), 24, np.uint8)
    spots = [(300, 200), (300, 1000)]             # 相距 800px，远大于抑制半径(206px)
    for x, y in spots:
        img[y:y + th, x:x + tw] = tpl_q
    want = sorted((x + tw // 2, y + th // 2) for x, y in spots)
    sc = kit.Screen(FakeRect(0, 0, WIN[0], WIN[1]), th=TH, dry=True, prefix="sw_")
    real_grab = bot.grab_window
    bot.grab_window = lambda rect, _i=img: _i     # 回放: 取帧固定返回合成帧
    try:
        hits = sc.find_all(TPL_NAME, th=TH, max_hits=4)
    finally:
        bot.grab_window = real_grab
    got = sorted((h[0], h[1]) for h in hits)
    ok = len(hits) == 2 and all(abs(g[0] - w[0]) <= 3 and abs(g[1] - w[1]) <= 3
                                for g, w in zip(got, want, strict=False))
    note = f"命中 {len(hits)} 处 {got}（期望 2 处 {want}；旧代码=同一处×4）"
    return ok, note


def case_identity(_rp):
    """⑤ 窗口 == 基准: 仍走 identity 原路径（单候选、零重采样、不学比例）。"""
    _reset_cache()
    w, h = bot.REF_SIZE
    probe = _ScaleProbe(1.0, w)
    img, tpl = _blank((w, h))
    got = _with_probe(probe, img, tpl)
    ok = (got is not None and len(probe.calls) == 1 and probe.calls[0] == (w, h)
          and _learned_k(w, h) is None and (w, h) not in getattr(bot, "_GEOM_HINT",))
    note = (f"探测={probe.calls}(期望仅 [{w}x{h}] 一次) 命中={got and (got[0], got[1])}"
            f" 学到比例={_learned_k(w, h)}(期望 None)")
    return ok, note


if __name__ == "__main__":
    st.run_one("窗口缩放匹配自检（灰区精修 / 同款多命中 / 基准恒等）", [
        ("① 灰区细比例精修(真比例夹在粗候选之间)", [], case_gray_refine),
        ("② 真缺席不被救(不制造假阳性)", [], case_no_false_positive),
        ("③ 学到的真比例成为首选候选", [], case_fine_k_first),
        ("④ find_all 同款多命中(两份都要找到)", [], case_find_all),
        ("⑤ 窗口==基准走 identity 原路径", [], case_identity),
    ])
