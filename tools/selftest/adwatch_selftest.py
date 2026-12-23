#!/usr/bin/env python
"""离线自检: 广告层判层策略（kit.AdWatch）—— 纯策略，零夹具、零消耗。

为什么单独一份: 2026-11-04 把原本抄在四处（kit.ad_flow / free_explore / free_treasure /
sweep_stage）的广告判层抽成 AdWatch。抽的时候最怕的不是「抽错一行」，而是**策略本身
的先后顺序**被悄悄改动 —— 那些分支要真跑一次广告才能看出来，而免费次数一天一次。
所以这里把「这一拍该点哪」当成纯函数来验: 用假的 hit 元组喂进去，用虚拟时钟推时间，
一次跑完所有边界（34.9s / 35.0s、三次盲点、间隔不足）。

覆盖:
    ① 到账（已获得奖励 + 关闭）→ 立刻点「关闭」
    ② 弱到账（0.885，众安皮肤真帧的分数）→ 仍要立刻关
       ⚠ 回归: 抽 AdWatch 时曾把 0.93 写成默认闸门 → 这一帧被判成「还没播完」，
         真跑会白等 8s（_ad_zhongan_endcard.png 实测 0.885）
    ③ 播放中（已获得奖励 0.80 / 关闭 0.98）且未满 35s → 零点击
    ④ 只有「关闭」、满 35s → 点关闭（这皮肤不显示「已获得奖励」）
    ⑤ 一个标志都认不出 → 35s 前零点击、到点盲点、最多 3 次、间隔 ≥3s，且**三次换落点**
       （2026-12-23: 药丸圆角会把「贴右上角」的主点让到按钮外，同点 3 次 = 只试了 1 个位置）
    ⑥ 「暂未获得奖励」确认框 → 点「放弃」，且优先级高于「关闭」
    ⑦ 跳过卡弹窗 → 点「不使用」（保道具）
    ⑧ 领取优先: claim_first=True 时「领取」先点；False（free_treasure）时先关广告
    ⑨ 结束卡「已获得奖励」挂着、关闭键认不出 → 35s + AD_END_HOLD 后盲点**一次**（2026-12-10）
    ⑩ 安全闸: 「领取」在场 + 广告层全失配 → 不盲点（盲点会点到弹窗右上角的 X）
    ⑪ 安全闸: 业务页已经在 → 不盲点
    ⑫ 早退 gone(): 见过广告层 → 静默满 grace 才收手；没见过 → 不收手（防误伤没广告的次数耗尽）
    ⑬ 超预算 overrun(): 见过广告层 60s 仍常驻 / 从没见过 40s → 收手（2026-12-10）

用法:
    uv run python tools/selftest/adwatch_selftest.py
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit  # noqa: E402
from wb import selftest_kit as st  # noqa: E402

# 假命中（x, y, score）—— 坐标用基准口径，只用来断言「点的是哪个键」
CLOSE = (762, 131, 0.99)        # 右上「关闭」药丸
REWARDED = (700, 130, 0.97)     # 「已获得奖励」高置信
WEAK = (700, 130, 0.885)        # 众安皮肤到账帧的实测分数
PLAYING = (700, 130, 0.80)      # 播放中被「N秒后可获得奖励」蹭到
CLAIM = (425, 1278, 0.98)       # 「恭喜获得」领取
GIVEUP = (299, 871, 0.97)       # 「暂未获得奖励」确认框的「放弃」
SKIP = (300, 900, 0.96)         # 跳过卡弹窗「不使用」
# w=828 时的盲点落点序列（2026-12-23 起连续盲点**换点**，见 kit.AD_CLOSE_FIXED_ALTS）
BLIND_SEQ = [(828 - 60, 131), (828 - 78, 140), (828 - 92, 152)]


class StubScreen:
    """只记账的 Screen 替身（AdWatch 只用到 .w / .click / .click_at）。"""

    def __init__(self, w: int = 828) -> None:
        self.w = w
        self.clicks: list[tuple[int, int]] = []

    def click(self, hit, label: str = "") -> None:      # noqa: ARG002
        self.clicks.append((hit[0], hit[1]))

    def click_at(self, x: int, y: int, label: str = "") -> None:   # noqa: ARG002
        self.clicks.append((x, y))


def _st(*, giveup=None, skip=None, claim=None, rewarded=None, close=None) -> dict:
    return {kit.AD_GIVEUP: giveup, kit.AD_SKIP: skip, kit.CLAIM: claim,
            kit.AD_REWARDED: rewarded, kit.AD_CLOSE: close}


def _run(name: str, fn) -> str:
    try:
        ok, note = fn()
    except Exception as e:                              # 自检要把异常当 FAIL
        traceback.print_exc()
        ok, note = False, f"异常 {type(e).__name__}: {e}"
    print(f"[{'ok  ' if ok else 'FAIL'}] {name} —— {note}")
    return "pass" if ok else "fail"


# ---------------------------------------------------------------- 场景
def case_close_on_rewarded():
    """① 到账帧 → 点「关闭」。"""
    with st.fake_clock():
        sc, w = StubScreen(), kit.AdWatch()
        act = w.step(sc, _st(rewarded=REWARDED, close=CLOSE))
        return (act == "close" and sc.clicks == [(CLOSE[0], CLOSE[1])]), \
            f"act={act} 点击={sc.clicks}"


def case_weak_rewarded():
    """② 弱到账(0.885) 也必须立刻关 —— 0.93 不能当默认闸门。"""
    with st.fake_clock():
        sc, w = StubScreen(), kit.AdWatch()
        act = w.step(sc, _st(rewarded=WEAK, close=CLOSE))
        return (act == "close" and len(sc.clicks) == 1), f"act={act} 点击={sc.clicks}"


def case_playing_no_click():
    """③ 播放中（只有「关闭」可见）+ 未满 35s → 一次都不点。

    ⚠ 这里喂的是 `rewarded=None`: 播放中「已获得奖励」的真实分数在 **0.80 左右**，
      会被 look() 的 0.86 闸门拦掉（闸门两侧余量由 ad_text_selftest 审计），
      所以到达 AdWatch 的就是 None。别在这里塞一个 0.80 的假 hit —— 生产不会出现，
      塞了只会测出「闸门形同虚设」的假 FAIL。
    """
    with st.fake_clock() as clk:
        sc, w = StubScreen(), kit.AdWatch()
        acts = []
        for _ in range(4):
            acts.append(w.step(sc, _st(close=CLOSE)))
            clk.sleep(8)                                # 累计 32s < 35s
        return (not sc.clicks and acts == ["idle"] * 4), \
            f"点击={sc.clicks}(期望空) act={set(acts)} t={w.elapsed:.0f}s"


def case_close_only_35s():
    """④ 只有「关闭」（皮肤不显示已获得奖励）→ 满 35s 才点，之前不点。"""
    with st.fake_clock() as clk:
        sc, w = StubScreen(), kit.AdWatch()
        a1 = w.step(sc, _st(close=CLOSE))               # t=0
        clk.sleep(kit.AD_FALLBACK_AT - 0.2)
        a2 = w.step(sc, _st(close=CLOSE))               # t=34.8 → 还不点
        clk.sleep(0.4)
        a3 = w.step(sc, _st(close=CLOSE))               # t=35.2 → 点
        return (a1 == "idle" and a2 == "idle" and a3 == "close_force"
                and sc.clicks == [(CLOSE[0], CLOSE[1])]), \
            f"{a1}/{a2}/{a3} 点击={sc.clicks}"


def case_blind_three_tries():
    """⑤ 全失配 → 35s 起盲点，最多 3 次、间隔 ≥3s，三次落点必须不同。"""
    with st.fake_clock() as clk:
        sc, w = StubScreen(), kit.AdWatch()
        empty = _st()
        a0 = w.step(sc, empty)
        clk.sleep(kit.AD_FALLBACK_AT - 0.1)
        a1 = w.step(sc, empty)                          # t≈34.9 → 不点
        clk.sleep(0.2)
        a2 = w.step(sc, empty)                          # t≈35.1 → 盲点 #1
        a3 = w.step(sc, empty)                          # 间隔不足 → 不点
        clk.sleep(kit.AD_BLIND_GAP)
        a4 = w.step(sc, empty)                          # 盲点 #2
        clk.sleep(kit.AD_BLIND_GAP)
        a5 = w.step(sc, empty)                          # 盲点 #3
        clk.sleep(kit.AD_BLIND_GAP)
        a6 = w.step(sc, empty)                          # 用尽 → 不再点
        ok = (a0 == "idle" and a1 == "idle" and a2 == "blind" and a3 == "idle"
              and a4 == "blind" and a5 == "blind" and a6 == "idle"
              and sc.clicks == BLIND_SEQ and len(set(sc.clicks)) == 3
              and w.blind_exhausted)
        return ok, f"{a0}/{a1}/{a2}/{a3}/{a4}/{a5}/{a6} 点击={sc.clicks}(期望 {BLIND_SEQ})"


def case_giveup_first():
    """⑥ 确认框优先于「关闭」—— 确认框盖住一切。"""
    with st.fake_clock():
        sc, w = StubScreen(), kit.AdWatch()
        act = w.step(sc, _st(giveup=GIVEUP, rewarded=REWARDED, close=CLOSE))
        return (act == "giveup" and sc.clicks == [(GIVEUP[0], GIVEUP[1])]), \
            f"act={act} 点击={sc.clicks}(期望仅「放弃」)"


def case_skip_card():
    """⑦ 跳过卡弹窗 → 点「不使用」，绝不点关闭（保道具）。"""
    with st.fake_clock():
        sc, w = StubScreen(), kit.AdWatch()
        act = w.step(sc, _st(skip=SKIP, close=CLOSE))
        return (act == "skip" and sc.clicks == [(SKIP[0], SKIP[1])]), \
            f"act={act} 点击={sc.clicks}"


def case_claim_order():
    """⑧ claim_first: 默认先「领取」；free_treasure 反过来先关广告。"""
    with st.fake_clock():
        sc1, w1 = StubScreen(), kit.AdWatch()
        a1 = w1.step(sc1, _st(claim=CLAIM, rewarded=REWARDED, close=CLOSE))
        sc2, w2 = StubScreen(), kit.AdWatch(claim_first=False)
        a2 = w2.step(sc2, _st(claim=CLAIM, rewarded=REWARDED, close=CLOSE))
        return (a1 == "claim" and sc1.clicks == [(CLAIM[0], CLAIM[1])]
                and a2 == "close" and sc2.clicks == [(CLOSE[0], CLOSE[1])]), \
            f"默认={a1}{sc1.clicks} treasure={a2}{sc2.clicks}"


def case_rewarded_hold_then_blind():
    """⑨ 结束卡「已获得奖励」挂着、关闭键认不出 → 再等 AD_END_HOLD 才盲点，且只一次。

    2026-12-10 改: 旧策略是「已获得奖励在场绝不盲点」，实测结束卡会挂 30~40s 不消失，
    单轮白拖到 62~77s。新策略: 35s + 4s 缓冲后允许盲点**一次**。
    """
    with st.fake_clock() as clk:
        sc, w = StubScreen(), kit.AdWatch()
        w.step(sc, _st(rewarded=PLAYING))                   # seen_ad=True, t=0
        clk.sleep(kit.AD_FALLBACK_AT - 1)
        a1 = w.step(sc, _st(rewarded=PLAYING))              # 34s → 不点
        clk.sleep(2)
        a2 = w.step(sc, _st(rewarded=PLAYING))              # 36s < 39s → 还不点
        clk.sleep(kit.AD_END_HOLD)
        a3 = w.step(sc, _st(rewarded=PLAYING))              # ≥39s → 盲点 #1
        clk.sleep(kit.AD_BLIND_GAP)
        a4 = w.step(sc, _st(rewarded=PLAYING))              # 徽标仍在 → 不再点
        ok = (a1 == "idle" and a2 == "idle" and a3 == "blind" and a4 == "idle"
              and sc.clicks == [BLIND_SEQ[0]])
        return ok, f"{a1}/{a2}/{a3}/{a4} 点击={sc.clicks}(期望 {BLIND_SEQ[0]}×1)"


def case_no_blind_when_claim():
    """⑩ 安全闸: 「领取」在场 + 广告层全失配 → 不盲点（会点到弹窗右上角的 X）。"""
    with st.fake_clock() as clk:
        sc, w = StubScreen(), kit.AdWatch()
        clk.sleep(kit.AD_FALLBACK_AT + 5)
        act = w.step(sc, _st(claim=CLAIM))
        return (act == "claim" and sc.clicks == [(CLAIM[0], CLAIM[1])]), \
            f"act={act} 点击={sc.clicks}(期望仅领取)"


def case_no_blind_on_page():
    """⑪ 安全闸: 业务页已经在 → 过 35s 也不盲点。"""
    with st.fake_clock() as clk:
        sc, w = StubScreen(), kit.AdWatch()
        clk.sleep(kit.AD_FALLBACK_AT + 5)
        act = w.step(sc, _st(), page_here=True)
        return (act == "idle" and not sc.clicks), f"act={act} 点击={sc.clicks}(期望空)"


def case_gone_grace():
    """⑫ 早退: 见过广告层后静默满 grace → 'page'/'gone'；没见过 → 不收手。"""
    with st.fake_clock() as clk:
        # 见过：先喂一拍广告层，再静默
        sc, w = StubScreen(), kit.AdWatch()
        w.step(sc, _st(close=CLOSE))                    # seen_ad=True, last_action=t0
        clk.sleep(kit.GONE_GRACE - 1)
        g1 = w.gone(page_here=True)                     # 还差 1s → 不收手
        clk.sleep(2)
        g2 = w.gone(page_here=True)                     # 业务页在 → 'page'
        g3 = w.gone(page_here=False)                    # 业务页不在 → 'gone'
        # 没见过（次数用尽: 压根没广告层）→ 永远不收手
        w2 = kit.AdWatch()
        clk.sleep(kit.GONE_GRACE + 5)
        g4 = w2.gone(page_here=False)
        return (g1 is None and g2 == "page" and g3 == "gone" and g4 is None), \
            f"{g1}/{g2}/{g3} 未见过={g4}"


def case_overrun():
    """⑬ 超预算早退: 广告 ≤30s —— 见过广告层 60s 仍常驻 / 从没见过 40s → 收手。"""
    with st.fake_clock() as clk:
        # 见过广告层、标志一直挂着 → 60s 才判卡死
        sc, w = StubScreen(), kit.AdWatch()
        w.step(sc, _st(close=CLOSE))
        clk.sleep(kit.AD_HARD_OVER - 5)
        w.step(sc, _st(close=CLOSE))
        o1 = w.overrun()                                    # 55s → False
        clk.sleep(6)
        w.step(sc, _st(close=CLOSE))
        o2 = w.overrun()                                    # 61s → True
        # 见过广告层、但广告已关（层不在了）→ 不算卡死（正在等业务页/开箱）
        w3 = kit.AdWatch()
        w3.step(sc, _st(close=CLOSE))
        clk.sleep(kit.AD_HARD_OVER + 5)
        o3 = w3.overrun()                                   # last_layer 已过期 → False
        # 从没见过广告层 → AD_NOAD_CEILING 收手
        w4 = kit.AdWatch()
        clk.sleep(kit.AD_NOAD_CEILING - 5)
        o4 = w4.overrun()
        clk.sleep(6)
        o5 = w4.overrun()
        # 从没见过、但盲点 3 次已耗尽 → 不必等到 60s（≈ 35 + 3×4.5 = 48.5s）
        w5, sc5 = kit.AdWatch(), StubScreen()
        clk.sleep(kit.AD_FALLBACK_AT + 0.1)
        for _ in range(kit.AD_BLIND_TRIES):
            w5.step(sc5, _st())
            clk.sleep(kit.AD_BLIND_GAP + 1.6)
        o6 = w5.overrun()
        ok = (o1 is False and o2 is True and o3 is False and o4 is False and o5 is True
              and w5.blind_exhausted and o6 is True)
        return ok, f"见过{o1}/{o2} 层已消失{o3} 没见过{o4}/{o5} 盲点耗尽{o6}"

SCENES = [
    ("到账 → 立刻关闭", case_close_on_rewarded),
    ("弱到账(0.885) → 仍立刻关", case_weak_rewarded),
    ("播放中(32s) → 零点击", case_playing_no_click),
    ("只有关闭 → 满 35s 才关", case_close_only_35s),
    ("全失配 → 35s 盲点×3(间隔≥3s)", case_blind_three_tries),
    ("确认框优先 → 放弃", case_giveup_first),
    ("跳过卡 → 不使用", case_skip_card),
    ("领取/关闭先后(claim_first)", case_claim_order),
    ("结束卡徽标挂着 → 39s 后盲点×1", case_rewarded_hold_then_blind),
    ("超预算早退 overrun()", case_overrun),
    ("安全闸: 领取在 → 不盲点", case_no_blind_when_claim),
    ("安全闸: 业务页在 → 不盲点", case_no_blind_on_page),
    ("早退 gone(): grace 与「没见过」", case_gone_grace),
]


def main() -> int:
    print("=== adwatch 离线自检（纯策略：零夹具、零消耗）===")
    res = [_run(name, fn) for name, fn in SCENES]
    p, f = res.count("pass"), res.count("fail")
    print(f"=== 结果: PASS {p} / FAIL {f} / SKIP 0 (分母排除 SKIP) ===")
    return 1 if f else 0


if __name__ == "__main__":
    raise SystemExit(main())
