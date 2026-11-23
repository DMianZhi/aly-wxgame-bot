"""用例: 周一「本周超频装备」弹窗模板裁剪（2 张）。

为什么需要:
    2026-11-23（周一）实跑发现：扫荡面板开跑时游戏自动弹出**两层**活动弹窗——
    底层是「无尽挑战赛」（稍后参与/立即参加，与「无尽限时小组赛」同一壳），
    上层还压着一张「本周超频装备」周更装备预告（真帧 shots/_wk_hyper_popup.png）。
    kit.dismiss_group_popup 只会点 grp_x，而上层弹窗的 X 与「知道了」键把 grp_x
    的位置整个盖住 → 旧逻辑点不到、也关不掉，扫荡被两层弹窗卡死。
    该弹窗**只在周一随无尽挑战赛刷新出现**，平时回归不到。

产出:
    templates/wk_hyper_title.png   弹窗标题「本周超频装备」(判层证据，白字紫底)
    templates/wk_hyper_gotit.png   「知道了」黄键(点击目标，含黄底渐变)

⚠ 必须**双证据**才点（与 grp_rank 同理）: 「知道了」黄键与「领取奖励」等
   黄底深字按钮同构，单看它会串台；标题「本周超频装备」是该弹窗独有。

坐标基于 844x1509 实测帧（含 77px 标题栏，与 845x1521 基准同客户区等比）。
"""
from __future__ import annotations

import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP))

import cv2  # noqa: E402

from wb.cfg import SHOTS_DIR, TEMPLATES_DIR  # noqa: E402
from wb.croplab import _match_one, run_crop  # noqa: E402

PAGE = "_wk_hyper_popup.png"   # 周一「本周超频装备」+「无尽挑战赛」双层弹窗（2026-11-23 现场帧）
HOME = "_cs_pill_ok.png"       # 首页（负例）
PANEL = "_cs_panel.png"        # 扫荡面板·无弹窗（负例）

# 标题: 「本周超频装备」白字（紫底，文字主体占比大）
TITLE = (210, 392, 420, 60)
# 「知道了」黄键（黄底 + 深红描边文字；含黄底渐变，避开边缘高光）
GOTIT = (292, 1076, 264, 56)

NEG_LIMIT = 0.80

CROSS = [
    ("wk_hyper_title", PAGE, "本页 -> 该命中", True),
    ("wk_hyper_gotit", PAGE, "本页 -> 该命中", True),
    ("wk_hyper_title", HOME, "首页 -> 不该命中", False),
    ("wk_hyper_title", PANEL, "扫荡面板 -> 不该命中", False),
    ("wk_hyper_gotit", HOME, "首页 -> 不该命中", False),
    ("wk_hyper_gotit", PANEL, "扫荡面板 -> 不该命中", False),
]

REGION = [
    # 「领取奖励」黄键与「知道了」同为黄底深字 -> 必须分开（结算页/首页底部黄键区域）
    ("wk_hyper_gotit", HOME, (30, 1320, 350, 170), "首页「无尽模式」黄键区域"),
    ("wk_hyper_gotit", HOME, (450, 1320, 350, 170), "首页「闯关模式」黄键区域"),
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
        {"wk_hyper_title": (*TITLE, "弹窗标题「本周超频装备」"),
         "wk_hyper_gotit": (*GOTIT, "「知道了」黄键(点击目标)")},
        tag="wk_hyper", shot=PAGE, ref_size=(844, 1509),
        # ⚠ 不传 reuse: 该弹窗把 grp_x 整个盖住，无可复用键，正是必须新裁的原因。
    )
    bad = cross_check()
    print(f"=== 薄弱模板 {weak} / 跨页核验失败 {bad} ===")
    return weak + bad

if __name__ == "__main__":
    raise SystemExit(1 if main() else 0)
