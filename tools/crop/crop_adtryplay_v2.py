#!/usr/bin/env python
"""「试玩已结束」广告页 · **大号药丸**变体裁剪（2026-12-23，1 张）。

为什么需要:
    2026-12-23 08:32 扫荡关卡第 3 轮遇到同一种「试玩已结束 / 前往继续体验」广告页，
    但这一版是**微信原生落地页**渲染：顶部胶囊更高更宽（128x76，旧皮肤 105x66）、
    底色更淡。当日实测（帧 845x1521，基准尺度）:
        ad_close 7 个变体最高 0.701（旧皮肤 ad_close_v5 只有 0.323）→ 全部 < 0.86
        ad_rewarded 3 个变体最高 0.696                       → 全部 < 0.86
    即整套广告判据再次全灭。后果不是「白等」，而是更糟的一条链:
        ① 35s 后走固定位盲点 (w-60,131) —— 该点是按**旧药丸**量的，
           落在新药丸的**右端圆角外**（实测胶囊 bbox x 690..817 / y 115..190，
           圆心 (753,152)、半径 ~37.5；y=131 那一行的可用半宽只剩 30px → x 上限 784）
           → 连点 3 次全空、广告关不掉；
        ② 用例 `run` 仍按「成功翻倍 ≥1 次」判 code=0 退出（假成功），
           游戏停在广告页；
        ③ 后面 23 个用例全撞在广告页上：goto_home 认得广告页但 close_ad_page
           只查 ad_close/ad_rewarded → 全失配 → 「找不到返回键，停手」→ 逐个 code=1。
    现网手工确认（2026-12-23 08:5x，post 通道）：在**胶囊中心 (753,152)** 点一下
    立刻回到快速扫荡面板（且本轮双倍奖励已到账，金币 5950）→ 位置对了就能关，
    病根是「模板失配 + 盲点落在圆角外」。

产出:
    templates/ad_close_v8.png   顶部胶囊右端「关闭」区域（颜色变体，第 8 个槽位）
    shots/adtryplay2_crops.csv / adtryplay2_crops_montage.png

⛔ 同样不裁「关闭」字形变体: 与播放中「🔊|关闭」同构的老坑（见 crop_adtryplay.py）。
⛔ 也不裁「已获得奖励」新变体: 该徽标在播放中以「N 秒后可获得奖励」出现，颜色路径
   容易蹭到 ≤0.93（项目里反复踩过）→ 宁可等 35s 兜底，也不冒「广告没播完就点关闭、
   丢一次翻倍奖励」的险。关闭键认出来之后，AdWatch 的 35s 兜底本来就能关。

反验（2026-12-23 实跑）：其它广告帧/游戏页最高 0.428，远低于 0.84/0.70 口径线。
"""
from __future__ import annotations

import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from wb import bot as _bot  # noqa: E402
from wb.cfg import SHOTS_DIR, TEMPLATES_DIR  # noqa: E402
from wb.croplab import Crop, crop_all, montage, save_csv  # noqa: E402

SRC = "_ad_native_end.png"   # 2026-12-23 08:32 留证帧（845x1521 = 基准，无需换算）
REF = (845, 1521)

CROPS = {
    "ad_close_v8": Crop(690, 115, 128, 76, "原生落地页顶部胶囊右端「关闭」(颜色)"),
}
TEXT: set[str] = set()

NEG_OTHER_AD = ["_ad_tryplay_end.png", "_ad_wxshop_done.png", "_ad_wxshop_playing.png",
                "_ad_zhongan_endcard.png", "_rec_ad_endcard.png", "_adclaim_get.png",
                "_fs_ad_stuck.png", "_ft_ad_pending.png"]
NEG_GAME = ["_start_home.png", "_act2_act2_home.png", "_csstest_pill_ok_home.png",
            "_rec_home_page.png", "_guildtest_home.png", "_fs_home_after_ad.png"]
NEG_LIMIT_AD = 0.84
NEG_LIMIT_GAME = 0.70


def _score(img, tpl, text: bool):
    pre = _bot._bin_glyph if text else None
    hit = _bot.match_adaptive(img, tpl, 0.0, pre=pre)
    return (None if hit is None else (hit[0], hit[1], round(hit[2], 4)))


def main() -> int:
    src = Image.open(SHOTS_DIR / SRC).convert("RGB")
    if src.size != REF:
        src = src.resize(REF, Image.LANCZOS)
    tiles = crop_all(src, CROPS)
    save_csv(CROPS, SHOTS_DIR / "adtryplay2_crops.csv")
    montage(tiles, SHOTS_DIR / "adtryplay2_crops_montage.png")

    bad = 0
    ref_np = cv2.cvtColor(np.array(src), cv2.COLOR_RGB2BGR)
    print(f"--- 自匹配（基准帧 {REF[0]}x{REF[1]}，须 ≥0.99）---")
    for name in CROPS:
        tpl = cv2.imread(str(TEMPLATES_DIR / f"{name}.png"))
        hit = _score(ref_np, tpl, name in TEXT)
        ok = hit is not None and hit[2] >= 0.99
        bad += 0 if ok else 1
        print(f"[{'ok  ' if ok else '!!  '}] {name:20s} {hit}")

    print("--- 反验（其它广告帧 ≤0.84 / 游戏页 ≤0.70）---")
    for shots, limit in ((NEG_OTHER_AD, NEG_LIMIT_AD), (NEG_GAME, NEG_LIMIT_GAME)):
        for shot in shots:
            p = SHOTS_DIR / shot
            if not p.is_file():
                print(f"[skip] 缺 {shot}")
                continue
            img = cv2.imread(str(p))
            for name in CROPS:
                tpl = cv2.imread(str(TEMPLATES_DIR / f"{name}.png"))
                hit = _score(img, tpl, name in TEXT)
                s = 0.0 if hit is None else hit[2]
                ok = s < limit
                bad += 0 if ok else 1
                print(f"[{'ok  ' if ok else '!!  '}] {name:18s} {shot:28s} {hit} (<{limit})")
    print("=== " + ("全部通过" if bad == 0 else f"{bad} 项不合格") + " ===")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
