"""裁剪「超限 125%」模板(hyper_125) —— boss_hyper 的**出击前提**判据。

判据口径（用户要求，2026-10-15 恢复）: 抗性面板必须显示「超限 125%」才出击。

⚠ 2026-10-27 第三次重裁（用户: "BOSS 超限挑战也失败了"）:
   前一版模板裁自更早的帧、bbox 还偏了 54px（左边 1/3 是背景、右边把「%」切掉），
   真帧上只有 **0.72~0.74**，和「106%」「10%」一个分数档 → 4 个真·125% 的 boss 全判否、
   24 场一场没打。**它为什么没被发现**: 旧脚本拿「裁剪源帧」自己验自己（同位置贴图后
   再匹配），天然接近满分 → 烂了也永远绿。所以本脚本的验证**不用源帧**:
     正验 / 反验全部换帧，且带「值不同(106%/10%)」「同一面板另一行(普通 125%)」
     「无关页面」三类反例。

模板口径变更: 从「整行」改成「**数字块**」+ 金色字形二值化(wb/bot.py::GLYPH_MATCH)。
   原因: 药丸底占了绝大多数像素，整行匹配时 125% 与 106% 只差 0.02 分，阈值无从下手。
   二值化后只剩字形可比 → 125% 0.89~0.92 / 106% 0.71 / 10% 0.65。

用法:
    uv run python tools/crop/crop_hyper125.py            # 裁剪 + 交叉验证
    uv run python tools/crop/crop_hyper125.py --dry      # 只验证不写文件

源帧: fixtures/_hyp125_pos_a.png（2026-10-27 实跑真帧 818x1507, 抗性 普通125%/超限125%）
      shots/ 缺失时 wb.selftest_kit 会从 fixtures/ 自动补回。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from wb import bot  # noqa: E402
from wb.cfg import SHOTS_DIR  # noqa: E402
from wb.selftest_kit import FIXTURES_DIR  # noqa: E402
from tools.cases import boss_hyper as bh  # noqa: E402

SRC = "_hyp125_pos_a.png"
DST = ROOT / "templates" / "hyper_125.png"
# 「超限 125%」药丸里的**数字块**（源帧坐标 818x1507）
BBOX = (760, 624, 795, 654)
TH = bh.NUKE_125_TH

# 交叉验证集（都**不是**裁剪源帧）
POS = [
    ("_hyp125_pos_b.png", "125% 实跑真帧(另一个 boss)"),
    ("_hyp_04_detail.png", "125% 旧真帧(2026-10-19)"),
    ("__hyp3_02_detail.png", "125% 旧真帧(更早)"),
]
NEG = [
    ("_hyp125_neg106.png", "106% 实跑真帧"),
    ("_hyp125_neg10.png", "10% 实跑真帧"),
]
OTHER = ["_sweep_stage_final.png", "_guildboss_page_state.png"]   # 无关页面(有则验)


def _frame(name: str):
    """shots/ 优先，缺了读 fixtures/（裁剪源与验证帧都入库了）。"""
    for d in (SHOTS_DIR, FIXTURES_DIR):
        p = d / name
        if p.is_file():
            return cv2.imread(str(p))
    return None


def _score(img) -> float | None:
    hit = bot.find_on_frame(img, "hyper_125", TH)
    if hit is not None:
        return hit[2]
    return bot.glyph_best_score(img, "hyper_125")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只验证，不写模板")
    args = ap.parse_args()

    img = _frame(SRC)
    if img is None:
        print(f"[skip] 源帧缺失: {SRC}（shots/ 与 fixtures/ 都没有）")
        return 0
    x0, y0, x1, y1 = BBOX
    tpl = img[y0:y1, x0:x1]
    print(f"裁剪 {tpl.shape[1]}x{tpl.shape[0]}  bbox=({x0},{y0},{x1},{y1})  阈值 TH={TH}")

    bad: list[str] = []
    pos_scores: list[float] = []
    neg_scores: list[float] = []

    for name, what in POS:
        im = _frame(name)
        if im is None:
            print(f"[skip] 正验缺帧 {name}")
            continue
        s = _score(im) or 0.0
        pos_scores.append(s)
        ok = s >= TH
        bad += [] if ok else [name]
        print(f"[{'ok  ' if ok else 'FAIL'}] 正验 {name:22s} {what:<26s} {s:.3f}")

    for name, what in NEG:
        im = _frame(name)
        if im is None:
            print(f"[skip] 反验缺帧 {name}")
            continue
        s = _score(im) or 0.0
        neg_scores.append(s)
        ok = s < TH
        bad += [] if ok else [name]
        print(f"[{'ok  ' if ok else 'FAIL'}] 反验 {name:22s} {what:<26s} {s:.3f}")

    # 反验: 「普通 125%」独占 —— 上一行同为 125% 时必须被 y 带挡住
    masked = img.copy()
    masked[620:660, 660:818] = 0
    s = _score(masked) or 0.0
    ok = s < TH
    bad += [] if ok else ["普通行独占"]
    print(f"[{'ok  ' if ok else 'FAIL'}] 反验 {'普通 125% 独占(超限行涂黑)':<32s} {s:.3f}")

    for name in OTHER:
        im = _frame(name)
        if im is None:
            continue
        s = _score(im) or 0.0
        ok = s < TH
        bad += [] if ok else [name]
        print(f"[{'ok  ' if ok else 'FAIL'}] 反验 {name:22s} {'无关页面':<26s} {s:.3f}")

    if pos_scores and neg_scores:
        print(f"\n余量: 正验最低 {min(pos_scores):.3f} / 反验最高 {max(neg_scores):.3f} "
              f"→ 阈值 {TH}: 上余 {min(pos_scores) - TH:+.3f} / 下余 {TH - max(neg_scores):+.3f}")

    if bad:
        print(f"\n[FAIL] 验证未通过 {bad} → 不写模板（bbox / y 带 / 阈值需调整）")
        return 1
    if args.dry:
        print("\n[dry] 验证通过，未写文件")
        return 0
    cv2.imwrite(str(DST), tpl)
    print(f"\n[ok] 已写 {DST.relative_to(ROOT)}（TH={TH}，判据在 wb/bot.py::GLYPH_MATCH）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
