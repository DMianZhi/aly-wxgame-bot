#!/usr/bin/env python
"""用例: 「奔奔王国」可玩广告到账页模板裁剪（2026-11-05，1 张）。

为什么需要:
    2026-11-05 免费体力第 4 轮的留证帧（shots/_fs_fs_timeout4.png，832x1507）是一种
    **新的可玩广告到账页**: 整页绿色森林试玩画面、顶部「广告 ⌄ | 😊已获得奖励 |
    🔊 关闭」半透明药丸（**药丸透出树影**，颜色变体全灭）:
        ad_close（4 个颜色变体）最高 0.712（命中在「已获得奖励」的左上角，假阳性）
        ad_close 文字变体 0.823 / 播放变体 0.657          → 全部 < 0.86 闸门
    唯一过闸的是 **ad_close_v4** —— 一张 20x28 的单字「闭」裁图（另一套深蓝皮肤），
    本帧上 0.876 蹭过去，中心落在 (798,134)，比各皮肤实测可点的 764~784 偏右
    16~34px → 那一轮连点 **8 次全被吞**、白转 3 分钟才 timeout。

产出:
    templates/ad_close_v6.png   右上「关闭」药丸（颜色路径，第 6 个变体槽位）
    shots/adbenben_crops.csv / adbenben_crops_montage.png

⛔ 为什么不裁「关闭」的字形变体:
    本帧「关闭」字形与**播放中**那串「🔊|关闭」字形同构（同 ad_close_v5 的结论）→
    播放帧会蹭过 0.86 闸门 →「广告没看完就关」白丢奖励。只有颜色变体（整块药丸
    背景 + 树影）在这里有区分度。

⚠ 裁的是**基准尺寸(845x1521)归一后**的帧 —— 与运行期 match_adaptive 的做法一致
  （它先把整帧 resize 到基准再匹配），所以模板自匹配 = 1.000、跨窗口尺寸余量最大。
⚠ 必跑反验: 其它广告帧 ≤0.84、游戏页面 ≤0.70（见 NEG_*）。

坐标基于 832x1507 实帧，换算到基准 845x1521 后写进 CROPS。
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

SRC = "_fs_fs_timeout4.png"     # 2026-11-05 免费体力第 4 轮留证（832x1507）
REF = (845, 1521)               # 模板基准（match_adaptive 会把整帧归一到这里）

# 基准坐标（由 832x1507 实帧坐标 × 845/832、× 1521/1507 换算，取整）
CROPS = {
    "ad_close_v6": Crop(731, 100, 114, 69, "奔奔王国药丸右上「关闭」(颜色)"),
}

NEG_OTHER_AD = ["_fs_fs_timeout2.png", "_ad_zhongan_endcard.png",
                "_ad_tryplay_end.png", "_rec_ad_endcard.png",
                "_run/_adstart_10.png"]
NEG_GAME = ["_csstest_pill_ok_home.png", "_fs_home_after_ad.png", "_adclaim_get.png"]
NEG_LIMIT_AD = 0.84      # 其它广告帧（播放中/其它皮肤到账帧）上限
NEG_LIMIT_GAME = 0.70    # 游戏页面上限（命中就说明会误关/误点）


def _score(img, tpl) -> tuple[int, int, float] | None:
    return _bot.match_adaptive(img, tpl, 0.0)


def main() -> int:
    src = Image.open(SHOTS_DIR / SRC).convert("RGB")
    ref_img = src.resize(REF, Image.LANCZOS)
    tiles = crop_all(ref_img, CROPS)
    cpath = SHOTS_DIR / "adbenben_crops.csv"
    mpath = SHOTS_DIR / "adbenben_crops_montage.png"
    save_csv(CROPS, cpath)
    montage(tiles, mpath)

    bad = 0
    ref_np = cv2.cvtColor(np.array(ref_img), cv2.COLOR_RGB2BGR)
    print(f"--- 自匹配（基准帧 {REF[0]}x{REF[1]}，须 ≥0.99）---")
    for name in CROPS:
        tpl = cv2.imread(str(TEMPLATES_DIR / f"{name}.png"))
        hit = _score(ref_np, tpl)
        ok = hit is not None and hit[2] >= 0.99
        bad += 0 if ok else 1
        print(f"[{'ok  ' if ok else '!!  '}] {name:20s} {hit}")

    print("--- 反验（其它广告帧 / 游戏页面不得命中）---")
    for shot in NEG_OTHER_AD + NEG_GAME:
        img = cv2.imread(str(SHOTS_DIR / shot))
        if img is None:
            print(f"[skip] {shot} 不存在")
            continue
        limit = NEG_LIMIT_AD if shot in NEG_OTHER_AD else NEG_LIMIT_GAME
        for name in CROPS:
            tpl = cv2.imread(str(TEMPLATES_DIR / f"{name}.png"))
            hit = _score(img, tpl)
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
