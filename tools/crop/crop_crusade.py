"""从虚空讨伐(集结战斗)链路截图裁剪按钮模板。

产出: templates/cr_*.png + shots/cr_*_crops_montage.png + shots/cr_*_crops.csv
用法: uv run python tools/crop/crop_crusade.py

链路(2026-11-17 实探, 客户区 807x1511):
    首页 --stage_btn--> 关卡页 --stage_rift--> 虚空裂隙页 --rift_crush--> 虚空讨伐页
    --(集结战斗 cr_entry, 底部黄键 (417,1421))--> 队伍列表页
    --(快速加入 cr_join)--> 房间(准备 cr_prep / 取消准备 cr_cancel / 离开队伍 cr_leave)

⚠ 虚空讨伐页的「集结战斗」与房间页的「准备」**同位置同款黄底**(258,1388,318,67),
  只能靠文字区分 → 两个模板都裁文字区，并做互匹配区分度检查。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402

from wb import bot  # noqa: E402
from wb.cfg import SHOTS_DIR  # noqa: E402
from wb.croplab import run_crop  # noqa: E402

REF = (845, 1521)

FRAME = (807, 1511)      # 本批源截图的客户区尺寸（坐标全部在这套帧上量出）


def _b(x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
    """客户区坐标(807x1511) -> 基准坐标(845x1521)，run_crop 再换回源帧。"""
    bx, by = bot.client_to_ref(x, y, *FRAME)
    bx2, by2 = bot.client_to_ref(x + w, y + h, *FRAME)
    return bx, by, bx2 - bx, by2 - by


# ---- 虚空讨伐页（集结战斗入口）
CROPS_CRUSADE = {
    "cr_entry": (*_b(316, 1397, 205, 50), "集结战斗(只裁文字)"),
    "cr_title": (*_b(40, 75, 360, 100), "虚空讨伐(大标题)"),
}

# ---- 队伍列表页
CROPS_LIST = {
    "cr_join": (*_b(540, 1195, 165, 50), "快速加入(只裁文字)"),
    "cr_search": (*_b(150, 285, 400, 70), "输入队伍ID进行搜索"),
}

# ---- 房间页（未准备）
CROPS_ROOM = {
    "cr_prep": (*_b(358, 1397, 115, 50), "准备(只裁文字)"),
    "cr_room": (*_b(300, 1312, 105, 34), "队伍ID(房间标识, 不含数字)"),
}

# ---- 房间页（已准备 / 离开）
CROPS_READY = {
    "cr_cancel": (*_b(316, 1397, 215, 52), "取消准备(只裁文字)"),
    "cr_leave": (*_b(637, 1410, 170, 74), "离开队伍(蓝键全钮)"),
}

# ---- 离开队伍后的「您离开了队伍」确认框
CROPS_LEFT = {
    "cr_ok": (*_b(300, 862, 222, 72), "确认(离开队伍提示框绿键)"),
}

# ---- 战斗内（得分栏 / 左侧空技能框）
# ---- 战斗内（左侧技能框）
CROPS_BATTLE = {
    "cr_skill_frame": (*_b(55, 942, 44, 44), "技能框左上角边框(战斗内标识)"),
    "cr_skill_empty": (*_b(55, 942, 100, 100), "SKILL 空技能框(上框)"),
}
# ---- 结算页（挑战完成 / 退出队伍）
CROPS_DONE = {
    "cr_done": (*_b(190, 155, 400, 80), "挑战完成(结算页标题)"),
    "cr_exit_team": (*_b(85, 1320, 265, 80), "退出队伍(蓝键)"),
}

BATCHES = [
    ("crusade", "_probe_S0_crusade.png", CROPS_CRUSADE),
    ("list", "_probe_G0_closed.png", CROPS_LIST),
    ("room", "_probe_P2_after.png", CROPS_ROOM),
    ("ready", "_probe_L99_end.png", CROPS_READY),
    ("left", "_probe_Y_after_3.png", CROPS_LEFT),
    ("battle", "_probe_BT21.png", CROPS_BATTLE),
    ("done", "_probe_G57.png", CROPS_DONE),
]


def ref_frame(shot: str) -> str:
    """把源截图**拉伸到基准尺寸(845x1521)** 另存，再在基准坐标上直接裁剪。

    ⚠️ 为什么不直接让 croplab 做「基准→源帧」换算（2026-11-17 实测）：
       换算后的裁剪尺寸是 807 帧上的像素尺寸(≈基准宽 ×1.047)，而运行期
       match_adaptive 的首选候选是把**整帧拉伸到 845x1521** —— 模板与候选里
       同一块区域的像素尺寸对不上 → 自匹配掉到 0.83（阈值 0.86 直接漏检）。
       先归一帧再裁，模板尺寸 = 基准尺寸，与首选候选逐像素一致。
    """
    img = cv2.imread(str(SHOTS_DIR / shot))
    if img is None:
        raise SystemExit(f"找不到源截图 {shot}")
    if (img.shape[1], img.shape[0]) == REF:
        return shot
    out = SHOTS_DIR / f"_crsrc_{shot.lstrip('_')}"
    cv2.imwrite(str(out), cv2.resize(img, REF, interpolation=cv2.INTER_AREA))
    return out.name


if __name__ == "__main__":
    weak_total = 0
    for tag, shot, crops in BATCHES:
        src = ref_frame(shot)
        print(f"\n===== {tag}  ({shot} -> {src}) =====")
        weak_total += run_crop(crops, tag=f"cr_{tag}", shot=src,
                               ref_size=REF, min_score=0.90)
    print(f"\n薄弱模板总数={weak_total}")
