#!/usr/bin/env python
"""用例: 「试玩已结束 / 前往继续体验」新广告皮肤模板裁剪（2026-11-04，3 张）。

为什么需要:
    2026-11-04 用户截图（shots/_ad_tryplay_end.png，828x1509）是一种**没见过的广告皮肤**:
    整页橙色、左上「广告 ⌄ | 🕐 已获得奖励」、右上「关闭」药丸、正中「试玩已结束 /
    前往继续体验」+「前往小游戏」白键。当日实跑量到的分数:
        ad_close（4 个颜色变体）最高 0.556 / 文字变体 0.720  → 全部 < 0.86
        ad_rewarded 颜色 0.41 / 文字 0.713                 → 全部 < 0.86
    即**整套广告判据在这一皮肤上全灭** → ad_flow 认不出广告层 → 只能一路空等到
    timeout，随后 goto_home 也找不到返回键（广告页没有游戏返回键）→ 后面用例连坐。

产出:
    templates/ad_close_v5.png        右上「关闭」药丸（颜色路径，第 5 个变体槽位）
    templates/ad_rewarded_txt_v3.png 「已获得奖励」白色字形（文字路径，换肤免疫）
    shots/adtryplay_crops.csv / adtryplay_crops_montage.png

⛔ 为什么不裁「关闭」的字形变体（ad_close_txt_v3，试过又删了）:
  该皮肤药丸里的「关闭」字形与**播放中**那串「🔊|关闭」里的字形**完全同构** ——
  裁出来在播放帧上 match_adaptive 能到 **0.863/0.865 ≥ 0.86 闸门**（ad_text_selftest
  的余量审计当场报「播放误命中」）→ 生产上会「广告还没看完就点关闭」→ 弹
  「暂未获得奖励」确认框、白丢一次奖励。
  所以本皮肤只给**颜色**变体（播放帧上只有 0.40~0.45，绝对安全）: 它就是一块完整药丸
  背景，颜色路径的区分度比字形高得多；就算以后色值漂了，还有 35s 固定位兜底。

⚠ 裁的是**基准尺寸(845x1521)归一后**的帧 —— 与运行期 match_adaptive 的做法一致
  （它先把整帧 resize 到基准再匹配），所以模板自匹配 = 1.000、跨窗口尺寸余量最大。
  旧模板是直接从实帧裁的（差 2% 靠候选尺寸硬扛），这里不沿用。
⚠ 两张模板都**必跑反验**: 其它皮肤播放帧/首页/其它游戏页不得命中（见 NEG_*）。
  录验线: 其它广告帧 ≤0.84、游戏页面 ≤0.70。

坐标基于 828x1509 用户截图，换算到基准 845x1521 后写进 CROPS。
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
from wb.cfg import CONF, SHOTS_DIR, TEMPLATES_DIR  # noqa: E402
from wb.croplab import Crop, crop_all, montage, save_csv  # noqa: E402

SRC = "_ad_tryplay_end.png"     # 2026-11-04 用户截图（828x1509）：新皮肤「试玩已结束」页
REF = (845, 1521)               # 模板基准（match_adaptive 会把整帧归一到这里）

# 基准坐标（由 828x1509 截图坐标 × 845/828、× 1521/1509 换算，取整）
CROPS = {
    "ad_close_v5": Crop(726, 102, 105, 66, "新皮肤右上「关闭」药丸(颜色)"),
    "ad_rewarded_txt_v3": Crop(194, 115, 133, 40, "「已获得奖励」白色字形(文字路径)"),
}

# 文字路径（二值化）与颜色路径分开验
TEXT = {"ad_rewarded_txt_v3"}

NEG_OTHER_AD = ["_run/_adstart_0.png", "_run/_adstart_5.png",
                "_run/_adstart_9.png", "_rec_ad_endcard.png"]
NEG_GAME = ["_csstest_pill_ok_home.png", "_act2_act2_home.png", "_adclaim_get.png"]
NEG_LIMIT_AD = 0.84      # 其它广告帧（播放中/其它皮肤到账帧）上限
NEG_LIMIT_GAME = 0.70    # 游戏页面上限（命中就说明会误关/误点）


def _score(img, tpl, text: bool):
    pre = _bot._bin_glyph if text else None
    hit = _bot.match_adaptive(img, tpl, 0.0, pre=pre)
    return (None if hit is None else (hit[0], hit[1], round(hit[2], 4)))


def main() -> int:
    src = Image.open(SHOTS_DIR / SRC).convert("RGB")
    ref_img = src.resize(REF, Image.LANCZOS)
    tiles = crop_all(ref_img, CROPS)
    cpath = SHOTS_DIR / "adtryplay_crops.csv"
    mpath = SHOTS_DIR / "adtryplay_crops_montage.png"
    save_csv(CROPS, cpath)
    montage(tiles, mpath)

    bad = 0
    ref_np = cv2.cvtColor(np.array(ref_img), cv2.COLOR_RGB2BGR)
    print(f"--- 自匹配（基准帧 {REF[0]}x{REF[1]}，须 ≥0.99）---")
    for name in CROPS:
        tpl = cv2.imread(str(TEMPLATES_DIR / f"{name}.png"))
        hit = _score(ref_np, tpl, name in TEXT)
        ok = hit is not None and hit[2] >= 0.99
        bad += 0 if ok else 1
        print(f"[{'ok  ' if ok else '!!  '}] {name:20s} {hit}")

    print("--- 实时窗口（模板必须能当场认出来）---")
    rect = _bot.find_game_window(CONF.title_keyword, CONF.process_name)
    if rect is None:
        print("[skip] 游戏窗口未打开")
    else:
        live = _bot.grab_window(rect)
        for name in CROPS:
            tpl = cv2.imread(str(TEMPLATES_DIR / f"{name}.png"))
            hit = _score(live, tpl, name in TEXT)
            ok = hit is not None and hit[2] >= _bot.TEXT_MATCH.get(
                "ad_close" if "close" in name else "ad_rewarded", 0.86)
            bad += 0 if ok else 1
            print(f"[{'ok  ' if ok else '!!  '}] {name:20s} {hit} (实时画面 {live.shape[1]}x{live.shape[0]})")

    print("--- 反验（其它广告帧 / 游戏页面不得命中）---")
    for shot in NEG_OTHER_AD + NEG_GAME:
        img = cv2.imread(str(SHOTS_DIR / shot))
        if img is None:
            print(f"[skip] {shot} 不存在")
            continue
        limit = NEG_LIMIT_AD if shot in NEG_OTHER_AD else NEG_LIMIT_GAME
        for name in CROPS:
            tpl = cv2.imread(str(TEMPLATES_DIR / f"{name}.png"))
            hit = _score(img, tpl, name in TEXT)
            score = -1.0 if hit is None else hit[2]
            ok = score <= limit
            bad += 0 if ok else 1
            print(f"[{'ok  ' if ok else '!!  '}] {name:20s} vs {shot:26s} {score:.4f} (须 ≤{limit})")

    print(f"=== 失败项 {bad} ===")
    print(f"OUTPUT={mpath.resolve()}")
    print(f"OUTPUT={cpath.resolve()}")
    for name in CROPS:
        print(f"OUTPUT={(TEMPLATES_DIR / f'{name}.png').resolve()}")
    return bad


if __name__ == "__main__":
    raise SystemExit(1 if main() else 0)
