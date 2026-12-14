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

import cv2  # noqa: E402

from wb import selftest_kit as st, stamnum as sn  # noqa: E402
from wb.bot import find_on_frame  # noqa: E402
from wb.cfg import SHOTS_DIR  # noqa: E402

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
    ("_cs_stam66.png", 66, 120),                           # 第二个 6 宽 15 → 6_v2（2026-12-12）
    ("_cs_stam18.png", 18, 120),                           # 8 只 0.7120 → 8_v2（2026-12-14）
]


def scene_read(name: str, expect_cur: int, expect_cap: int):
    """直读 fixtures/ 里的稳定副本（**不走 Screen**）。

    ⚠ 2026-12-14 踩到: 原来用 `kit.open_screen()`（回放从 shots/ 取帧），而
      `_bossmode_flash_dialog_pegasus.png` 正好是 boss_mode 的**留证名** ——
      当天实跑把它覆盖成体力 263 的新截图后，自检就报 235→263 的**假 FAIL**。
      fixtures/ 是入库的稳定副本（hydrate 只补缺、不覆盖），所以这里优先它。
    """
    def _scene(rp):
        p = st.FIXTURES_DIR / name
        if not p.exists():
            p = SHOTS_DIR / name
        img = cv2.imread(str(p))
        hit = find_on_frame(img, "stamina_entry", sn.ENTRY_TH) if img is not None else None
        got = sn.read_frame(img, hit[0], hit[1]) if hit else None
        if got is None:
            return False, f"读不出（{p.name}，拒因={sn.LAST_REJECT}）"
        cur, cap = got.get("cur"), got.get("cap")
        ok = (cur == expect_cur) and (cap == expect_cap)
        return ok, (f"读出 {got.get('raw')!r} → {cur}/{cap}"
                    f"（期望 {expect_cur}/{expect_cap}）")
    return _scene


def scene_veto(rp):
    """结构守卫：首位被认成 '?' 时**必须拒读**，不能静默读成 65。

    2026-12-12 实跑事故的同等形状：cs_20261212-153418 里第 11 轮后画面是 64/120，
    读回 4/120（首位丢了）→ 用例判「已低于 10」提前收工。这里用 165/120 真帧模拟
    「首位 1 认不出」：guard=False 会读出 65/120（10 倍量级误差），guard=True 必须 None。
    """
    img = cv2.imread(str(SHOTS_DIR / "_cs_stam165.png"))
    hit = find_on_frame(img, "stamina_entry", sn.ENTRY_TH)
    if hit is None:
        return False, "夹具里找不到体力入口"
    orig = sn.classify

    def run_once(guard: bool):
        calls = {"n": 0}

        def fake(block):
            calls["n"] += 1
            return ("?", 0.10) if calls["n"] == 1 else orig(block)

        sn.classify = fake
        try:
            got = sn.read_frame(img, hit[0], hit[1], guard=guard)
            return got, sn.LAST_REJECT
        finally:
            sn.classify = orig

    got_veto, reject = run_once(True)
    got_old, _ = run_once(False)
    ok = got_veto is None and got_old is not None and got_old["cur"] == 65
    return ok, (f"守卫生效→{got_veto}（期望 None） / 关守卫→"
                f"{'None' if got_old is None else got_old.get('raw')}（期望 65/120）"
                f" / 拒因={reject}")

if __name__ == "__main__":
    cases = [(f"读 {name} → {cur}/{cap}", [name], scene_read(name, cur, cap))
             for name, cur, cap in CASES]
    cases.append(("首位认不出 → 拒读(不许读成 65)", [], scene_veto))
    st.run_one("stamnum 体力数字读取自检", cases)
