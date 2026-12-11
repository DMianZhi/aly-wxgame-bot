"""用例: 每日首次启动相关模板裁剪（启动页 / 福利面板 / 首充弹窗 / 累计登录）。

四张校准源（全部 2026-12-12 实拍真帧，游戏侧均为 845x1521 = REF_SIZE）:
    snap_20261212_start.png       游戏启动页（「点击立即启动」）
    snap_20261212_newbie.png      每日首充「新手礼包」弹窗（右上 X）
    snap_20261212_login.png       累计登录页（可领状态：金色「领取奖励」）
    snap_20261212_login_done.png  累计登录页（已领状态：灰色「已领取」+ 右上 X）
    snap_20261212_welfare.png     1149x1525 微信侧「福利」面板 + 「有1个礼包可领取」弹窗
                                  （面板/弹窗是**固定像素**的微信 UI，不随窗口缩放 →
                                    这两张模板按**原生 1:1** 匹配，不进 Screen 归一化路径）

用法:
    .venv/Scripts/python.exe tools/crop/crop_start.py [--only=lg_login_claim,...]

产出:
    templates/lg_*.png + shots/start*_crops.csv / start*_crops_montage.png
"""
from __future__ import annotations

import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP))

from wb.croplab import run_crop  # noqa: E402

# 游戏侧（基准 845x1521）: name -> (x, y, w, h, 说明)
CROPS = {
    "start": {
        "lg_splash_title": (200, 175, 460, 100, "启动页「雷霆战机」主标题(判页证据)"),
        "lg_start":        (340, 1158, 230, 52, "启动页「点击立即启动/继续」文字(点击目标)"),
    },
    "newbie": {
        "lg_newbie_x":     (750, 295, 52, 52, "每日首充/新手礼包弹窗右上 X(关闭)"),
    },
    "login": {
        "lg_login_title":  (300, 300, 340, 75, "累计登录页标题(判页证据)"),
        "lg_login_claim":  (300, 1260, 300, 80, "累计登录页「领取奖励」金键(点击目标)"),
    },
    "login_done": {
        "lg_login_done":   (300, 1260, 300, 80, "累计登录页「已领取」灰键(今日已领判据)"),
        "lg_login_x":      (758, 253, 58, 52, "累计登录页右上 X(领取后关闭)"),
    },
}
SHOTS = {
    "start": "snap_20261212_start.png",
    "newbie": "snap_20261212_newbie.png",
    "login": "snap_20261212_login.png",
    "login_done": "snap_20261212_login_done.png",
}
# 微信侧（原生 1149x1525，1:1 匹配）
CROPS_WX = {
    "lg_welfare_title": (175, 150, 140, 34, "福利面板「充值中心」标题(面板在场判据)"),
    "lg_welfare_popup": (300, 500, 215, 45, "福利弹窗「有1个礼包可领取」标题(弹窗在场判据)"),
}
SHOT_WX = "snap_20261212_welfare.png"


def main() -> int:
    argv = sys.argv[1:]
    only: set[str] | None = None
    for a in argv:
        if a.startswith("--only="):
            only = {n.strip() for n in a.split("=", 1)[1].split(",") if n.strip()}

    groups = [(tag, crops, SHOTS[tag]) for tag, crops in CROPS.items()]
    groups.append(("start_wx", CROPS_WX, SHOT_WX))

    all_names = {n for crops in CROPS.values() for n in crops} | set(CROPS_WX)
    if only:
        unknown = only - all_names
        if unknown:
            raise SystemExit(f"--only 里有未知模板: {sorted(unknown)}")

    bad = 0
    for tag, crops, shot in groups:
        use = dict(crops) if not only else {n: v for n, v in crops.items() if n in only}
        if not use:
            continue
        print(f"\n===== {tag} (源 {shot}) =====")
        from PIL import Image
        ref = Image.open(Path(APP) / "shots" / shot).size
        bad += run_crop(use, tag=tag, shot=shot, ref_size=ref)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
