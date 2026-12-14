#!/usr/bin/env python
"""离线自检: free_explore（星际探索）面板淡入判定回放 —— 零消耗，不碰游戏窗口。

做法: 真帧当「每步画面」，点一下就切到下一帧；wb.bot 的取帧/点击、cv2 落盘、
      time.sleep 全换成替身 → 用例自身的等待/判耗尽/留证分支全跑一遍。

背景（2026-12-15 00:08 实跑，用户: 「星际探索案例明明失败了，却报成功」）:
    点开面板后 `wait("exp_close")` 在 t≈1.4s 就命中 —— 右上角的 X 比面板内容**先**
    画出来；旧版随即用**同一帧**判「无领取键 + 无快速探索」→ 记「今日次数已耗尽」
    → 0 轮也返回成功。同一块面板实测: t≈1.4s 只有 exp_close 0.95，
    t≈2.8s 才 exp_quick / exp_claim 0.99（夹具 _explore_fadein / _explore_panel 就是这两帧）。

用法:
    uv run python tools/selftest/free_explore_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit, selftest_kit as st  # noqa: E402
from tools.cases import free_explore as fe  # noqa: E402

# 夹具（真帧，845x1521 = REF_SIZE，零重采样）
F = {
    "fadein": "_explore_fadein.png",     # 面板上滑淡入中: 只有右上角 X(exp_close 0.95)
    "panel": "_explore_panel.png",       # 淡入完成: exp_claim / exp_quick 0.99
}


def sc(dry: bool = False) -> kit.Screen:
    # 845x1521 就是基准尺寸 → 匹配分数与实跑同一口径
    return kit.Screen((0, 0, 845, 1521), th=fe.TH, dry=dry, prefix="ex_")


def case_fadein(rp):
    """淡入中→淡入完成: 必须等到内容键，不能一拍就判「次数耗尽」。

    ⭐ 旧版在这里返回 exhausted=True（0 次点击、0 轮也报成功）；新版要一直等到
      exp_quick/exp_claim 画出来。
    """
    s = sc()
    hits, exhausted = fe.wait_buttons(s)
    good = (not exhausted) and hits["exp_quick"] is not None and hits["exp_claim"] is not None
    return good, (f"exhausted={exhausted}(期望 False) "
                  f"exp_quick={hits['exp_quick']} exp_claim={hits['exp_claim']}"
                  f"  ← 旧版一拍就判耗尽")


def case_never_render(rp):
    """面板内容**一直**没画出来（卡死/被遮住）: 连续多拍后才判耗尽，且必须留证。"""
    s = sc()
    r = fe.one_round(s, 1)
    good = r == "exhausted" and not rp.real_clicks
    good = good and st.expect_shot("判耗尽必须留证", rp, True)
    return good, f"one_round={r!r}(期望 'exhausted') 点击={rp.real_clicks}(期望空) 留证={rp.shots}"


def case_quick_clicked(rp):
    """淡入完成后: 先点「快速探索」，且点空（没弹窗）要判失败 —— 不许再静默成功。"""
    s = sc()
    r = fe.one_round(s, 1)
    clicks = rp.real_clicks
    first_ok = bool(clicks) and abs(clicks[0][0] - 267) <= 8 and abs(clicks[0][1] - 1290) <= 8
    good = first_ok and r == "fail"
    good = good and st.expect_shot("点空要留证", rp, True)
    return good, (f"one_round={r!r}(期望 'fail': 回放里没有弹窗帧) "
                  f"点击={clicks}(期望先点 快速探索 ≈(267,1290))")


if __name__ == "__main__":
    st.run_one("free_explore 离线自检", [
        ("淡入中→淡入完成: 等到内容键", [F["fadein"], F["panel"]], case_fadein,
         {0: 2.0}),                      # 淡入持续 2s（实测 ~2.8s 认全，这里取保守值）
        ("内容一直不出来: 多拍确认+留证", [F["fadein"]], case_never_render),
        ("淡入完成: 点快速探索 / 点空判失败", [F["panel"]], case_quick_clicked),
    ])
