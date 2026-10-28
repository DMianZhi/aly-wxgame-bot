"""用例: 「无尽限时小组赛」结算排行页模板裁剪（2 张）。

为什么需要:
    2026-10-28 08:53 无尽模式收尾回到首页后，游戏**自动弹出**小组赛结算排行页
    （真帧 fixtures/_grp_rank_page.png）。该页**既不是首页、也没有任何返回键**:
        stage_btn 0.378 / ral_back 0.667 / nav_home 0.513 / eq_back 0.532 /
        cg_close 0.732 / gd_close 0.633 / grp_join 0.269 / grp_x 0.797(需 ≥0.93)
    唯一出口是页底「领取奖励」黄键。不点它 → kit.goto_home 空转 5 轮（约 57s）
    → 「找不到返回键，停手」→ 游戏被留在该页 → 后面 act/rw/cr 三条用例
    **全部 code=1**（09:10~09:19 实测，5 张留证帧逐像素差 <1%，确认同一页）。

产出:
    templates/grp_rank_title.png   页标「无尽限时小组赛」(判页证据)
    templates/grp_rank_claim.png   页底「领取奖励」黄键(唯一出口，点击目标)
    shots/grp_rank_crops.csv / grp_rank_crops_montage.png

⚠ 必须**双证据**才点（见 wb/kit.py::claim_group_rank）:
   「领取奖励」这四个字在活动页/奖励中心都可能出现，单看它会串台误点；
   页标「无尽限时小组赛」是该页独有 → 两者同时命中才动手。
⚠ 该页只能靠「领取奖励」离开，因此**底部黄键本体要裁进去**（含黄底渐变），
   只裁文字会在换皮/描边变化时掉分。

坐标基于 822x1507 实测帧（同 845x1521 基准的等比客户区）。
"""
from __future__ import annotations

import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP))

import cv2  # noqa: E402

from wb.cfg import SHOTS_DIR, TEMPLATES_DIR  # noqa: E402
from wb.croplab import _match_one, run_crop  # noqa: E402

PAGE = "_grp_rank_page.png"     # 小组赛结算排行页（2026-10-28 失败现场真帧）
HOME = "_cs_pill_ok.png"        # 首页（同 822x1507 尺寸，负例）
RESULT = "_endless_result.png"  # 无尽战绩页（同尺寸，负例）

# 页标: 「无尽限时小组赛」红字（左上，含少量火纹底 -> 但文字主体占比大）
TITLE = (12, 150, 430, 64)
# 页底「领取奖励」黄键（黄底 + 深红描边文字；避开上下金属边框）
CLAIM = (270, 1366, 270, 52)

NEG_LIMIT = 0.80

CROSS = [
    ("grp_rank_title", PAGE, "本页 -> 该命中", True),
    ("grp_rank_claim", PAGE, "本页 -> 该命中", True),
    ("grp_rank_title", HOME, "首页 -> 不该命中", False),
    ("grp_rank_title", RESULT, "无尽战绩页 -> 不该命中", False),
    ("grp_rank_claim", HOME, "首页 -> 不该命中", False),
    ("grp_rank_claim", RESULT, "无尽战绩页 -> 不该命中", False),
]

REGION = [
    # 首页底部黄键（「闯关模式」/「无尽模式」）与「领取奖励」同为黄底深字 -> 必须分开
    ("grp_rank_claim", HOME, (30, 1320, 350, 170), "首页「无尽模式」黄键区域"),
    ("grp_rank_claim", HOME, (450, 1320, 350, 170), "首页「闯关模式」黄键区域"),
    ("grp_rank_title", HOME, (150, 240, 520, 140), "首页 banner 区域"),
]


def _region_score(shot: str, box: tuple[int, int, int, int], name: str) -> float:
    img = cv2.imread(str(SHOTS_DIR / shot))
    x, y, w, h = box
    region = img[y:y + h, x:x + w]
    tpl = cv2.imread(str(TEMPLATES_DIR / f"{name}.png"))
    if tpl is None or region.size == 0 or tpl.shape[0] > h or tpl.shape[1] > w:
        return -1.0
    return float(cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED).max())


def cross_check() -> int:
    """跨页核验: 打印关键分数, 返回失败数。"""
    print("--- 跨页核验 ---")
    bad = 0
    for name, shot, note, want_hit in CROSS:
        img = cv2.imread(str(SHOTS_DIR / shot))
        score, cx, cy = _match_one(img, TEMPLATES_DIR / f"{name}.png")
        ok = (score >= 0.90) if want_hit else (score <= NEG_LIMIT)
        bad += 0 if ok else 1
        print(f"[{'ok  ' if ok else '!!  '}] {name:16s} vs {shot:22s} {score:.4f} ({note})")
    for name, shot, box, note in REGION:
        score = _region_score(shot, box, name)
        ok = score <= NEG_LIMIT
        bad += 0 if ok else 1
        print(f"[{'ok  ' if ok else '!!  '}] {name:16s} in {note:24s} {score:.4f} (区域内不该命中)")
    return bad


def main() -> int:
    weak = run_crop(
        {"grp_rank_title": (*TITLE, "结算排行页页标「无尽限时小组赛」"),
         "grp_rank_claim": (*CLAIM, "页底「领取奖励」(唯一出口)")},
        tag="grp_rank", shot=PAGE, ref_size=(822, 1507),
        # ⚠ 不传 reuse: 本页**没有任何可复用键**（stage_btn 0.378 / claim_btn 0.381），
        #   这正是必须新裁模板的原因，不是「需另裁」的警示。
    )
    bad = cross_check()
    print(f"=== 薄弱模板 {weak} / 跨页核验失败 {bad} ===")
    return weak + bad


if __name__ == "__main__":
    raise SystemExit(1 if main() else 0)
