#!/usr/bin/env python
"""离线自检: wb/stamnum（顶部体力数字读取）—— 零消耗、不碰游戏窗口。

为什么要有这套
    clear_stamina 的口径在 2026-12-06 从「药丸是否亮黄（>120）」改成
    「一律清到只剩 10~20 点」→ 必须真的**读出数字**，不能只判布尔量。
    顶部「N/120」是第 5 套字形（与既有 4 套都不同源），所以自带 templates/stamdigits/。

覆盖的坑（每条都真踩过）
    ① 面板压暗免疫：面板态背景是纯亮度缩放（~0.26 倍），色相/饱和度不变
       → 掩膜 S<70 & V>=45 在两种亮度下都稳，读数必须一致。
    ② 「0」与「/」粘连：210 的「10」在列投影下是一整块 → 靠 `_split_wide`
       拆分（切点必须靠右，否则切在 0 的中间）+ 拆后重裁高度；不做就返回 None。
    ②b 2026-12-12 追加: 「40/120」是 4|0 与 0|/ **同时**粘连（0|/ 在 30 列、4|0 在 13 列），
       单刀 + 右偏区间只能切到一处 → 整行 None → clear_stamina 直接 code=1。
       现在全块找最低谷（并列取最右）+ 切完的两半递归再切。
    ③ 6 与 8、0 与 5 字形相近：字模取自实机采样并放大目视确认过。

夹具是真帧（原尺寸 832/840x1507），重采必须把客户区改回同一尺寸。

用法
    uv run python tools/selftest/stamnum_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit, selftest_kit as st, stamnum as sn  # noqa: E402

# (帧名, 期望当前体力, 期望上限)
CASES: list[tuple[str, int, int]] = [
    ("_cs_pill_over.png", 145, 120),                       # 首页 超上限
    ("_cs_pill_ok.png", 75, 120),                          # 首页 上限内
    ("_fs_home_after_ad.png", 14, 120),                    # 两位数·贴着区间下沿
    ("_bossmode_flash_dialog_pegasus.png", 235, 120),      # 三位数
    ("_guildboss_tries_exhausted.png", 79, 120),
    ("_cs_panel.png", 165, 120),                           # 面板压暗态（压暗免疫）
    ("_cs_stam210.png", 210, 120),                         # 「10」粘连 → _split_wide
    ("_cs_stam195.png", 195, 120),
    ("_cs_stam180.png", 180, 120),                         # 8 字形
    ("_cs_stam165.png", 165, 120),                         # 6 字形
    ("_cs_stam40.png", 40, 120),                           # 4|0 与 0|/ **同时**粘连（2026-12-12）
]


def scene_read(expect_cur: int, expect_cap: int):
    def _scene(rp):
        sc = kit.open_screen(th=0.86, prefix="_sn_self")
        got = sn.read(sc)
        cur, cap = got.get("cur"), got.get("cap")
        ok = (cur == expect_cur) and (cap == expect_cap)
        return ok, (f"读出 {got.get('raw')!r} → {cur}/{cap}"
                    f"（期望 {expect_cur}/{expect_cap}）")
    return _scene


if __name__ == "__main__":
    cases = [(f"读 {name} → {cur}/{cap}", [name], scene_read(cur, cap))
             for name, cur, cap in CASES]
    st.run_one("stamnum 体力数字读取自检", cases)
