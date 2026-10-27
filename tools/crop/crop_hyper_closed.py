"""裁剪「挑战已截止」模板(hyper_closed) —— boss_hyper 的**出击前提**判据。

判据口径（用户 2026-10-27）: 详情页出现「挑战已截止」就出击（原来要求抗性「超限 125%」，
那套现在只当诊断日志）。

标志在哪: 左侧「超限挑战排行」面板**下沿那一行红金字**，基准 y≈620 一行；
        压在渐变面板 + 星空背景上 → 整块颜色模板会随背景漂移，所以判据走
        **金色字形二值化 + y 带**（wb/bot.py::GLYPH_MATCH）。

⚠ 验证必须**换帧**（这是 hyper_125 的教训）: 旧脚本拿裁剪源帧自己贴自己验，
   天然接近满分 → 模板烂了一个多月没人发现。本脚本:
     正验 = 另外 6 张真帧（含 2 张 812x1518 旧帧，非等比缩放，分数最低的那类）
     反验 = 全库 fixtures 逐张打分（除已知含该标志的帧），报最高分
     另验 = 同帧涂掉该行后必须不命中（防串到相邻行/面板边框）

用法:
    uv run python tools/crop/crop_hyper_closed.py            # 裁剪 + 交叉验证
    uv run python tools/crop/crop_hyper_closed.py --dry      # 只验证不写文件

源帧: shots/_hb_probe_1_drago.png（2026-10-27 零消耗探针真帧 818x1507，装甲·白银之狐）
      probe 帧不在 fixtures 里（一次性采集），重跑需 tools/maint/gscout_hyper.py 重采。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from wb import bot  # noqa: E402
from wb.cfg import SHOTS_DIR, TEMPLATE_PATH  # noqa: E402
from wb.selftest_kit import FIXTURES_DIR  # noqa: E402
from tools.cases import boss_hyper as bh  # noqa: E402

DST = TEMPLATE_PATH("hyper_closed")
# 「挑战已截止」五个字（源帧坐标 818x1507；上下各留 4px，避开面板分隔金线 y≈609）
BBOX = (44, 615, 172, 645)
TH = bh.CLOSED_TH

SRC = "_hb_probe_1_drago.png"
# 正验（都不是裁剪源帧）: 同次探针的另一站 + 10-27 实跑帧 + 两张 812 宽旧帧
POS = [
    ("_hb_probe_2_cygnus.png", "副武器同一帧族"),
    ("_hb_probe_3_pegasus.png", "战机同一帧族"),
    ("_hb_probe_4_andro.png", "僚机同一帧族"),
    ("_hyp125_pos_a.png", "10-27 实跑(另一 boss)"),
    ("_hyp125_pos_b.png", "10-27 实跑(又一个)"),
    ("_hyp125_neg106.png", "10-27 实跑(106% 的 boss，标志照样在)"),
    ("_hyp_04_detail.png", "旧真帧 812x1518(非等比, 分数最低档)"),
    ("__hyp3_02_detail.png", "旧真帧 812x1518(同上)"),
]
# 反验: 同一面板同一行、但写的是「挑战截止时间 1天12小时」(排行榜还没截止)
NEG = [
    ("_hb_probe_neg_countdown.png", "同位置但「挑战截止时间…」倒计时态"),
]
# 这些帧里就有该标志 → 全库反验时跳过
HAS_MARK = {n for n, _ in POS} | {SRC}


def _frame(name: str):
    for d in (SHOTS_DIR, FIXTURES_DIR):
        p = d / name
        if p.is_file():
            return cv2.imread(str(p))
    return None


def _scorer(tpl):
    """打分器: 用**刚裁出来的 tpl** 在帧上多尺度搜（不读磁盘上的旧模板）。

    ⚠ 不能用 bot.find_on_frame: 它会去读 templates/hyper_closed.png ——
      首次运行时那还是**上一版（甚至不存在）**的模板，"验证"就成了验旧模板。
    """
    band = bot.GLYPH_MATCH["hyper_closed"][1]
    pre = bot._gold_pre(band)

    def score(img) -> float:
        return float(bot.best_scale_score(img, tpl, pre=pre)[0])
    return score


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只验证，不写模板")
    args = ap.parse_args()

    img = _frame(SRC)
    if img is None:
        print(f"[skip] 源帧缺失: {SRC}（shots/ 与 fixtures/ 都没有；重采: "
              f"uv run python tools/maint/gscout_hyper.py）")
        return 0
    x0, y0, x1, y1 = BBOX
    tpl = img[y0:y1, x0:x1]
    print(f"裁剪 {tpl.shape[1]}x{tpl.shape[0]}  bbox=({x0},{y0},{x1},{y1})  阈值 TH={TH}")
    _score = _scorer(tpl)

    bad: list[str] = []
    pos: list[float] = []

    for name, what in POS:
        im = _frame(name)
        if im is None:
            print(f"[skip] 正验缺帧 {name}")
            continue
        s = _score(im)
        pos.append(s)
        ok = s >= TH
        bad += [] if ok else [name]
        print(f"[{'ok  ' if ok else 'FAIL'}] 正验 {name:24s} {what:<28s} {s:.3f}")

    for name, what in NEG:
        im = _frame(name)
        if im is None:
            print(f"[skip] 反验缺帧 {name}")
            continue
        s_ = _score(im)
        ok = s_ < TH
        bad += [] if ok else [name]
        print(f"[{'ok  ' if ok else 'FAIL'}] 反验 {name:24s} {what:<28s} {s_:.3f}")

    # 反验 1: 同帧把该行涂掉 → 必须不命中（防靠相邻行/边框蹭分）
    masked = img.copy()
    masked[y0 - 6:y1 + 6, x0 - 6:x1 + 6] = 0
    s = _score(masked)
    ok = s < TH
    bad += [] if ok else ["同帧涂掉该行"]
    print(f"[{'ok  ' if ok else 'FAIL'}] 反验 {'同帧涂掉该行':<24s} {'必须不命中':<28s} {s:.3f}")

    # 反验 2: 全库 fixtures（逐张打分，报最高 5 张）
    neg: list[tuple[float, str]] = []
    for p in sorted(FIXTURES_DIR.glob("*.png")):
        if p.name in HAS_MARK:
            continue
        im = cv2.imread(str(p))
        if im is None:
            continue
        neg.append((_score(im), p.name))
    neg.sort(reverse=True)
    for s, n in neg[:5]:
        print(f"[info] 反验全库最高 {n:28s} {s:.3f}")
    if neg and neg[0][0] >= TH:
        bad.append(f"全库反验 {neg[0][1]}")
        print(f"[FAIL] 全库反验有帧越过闸门: {neg[0][1]} {neg[0][0]:.3f}")

    if pos and neg:
        print(f"\n余量: 正验最低 {min(pos):.3f} / 反验最高 {neg[0][0]:.3f} "
              f"→ 阈值 {TH}: 上余 {min(pos) - TH:+.3f} / 下余 {TH - neg[0][0]:+.3f}")

    if bad:
        print(f"\n[FAIL] 验证未通过 {bad} → 不写模板")
        return 1
    if args.dry:
        print("\n[dry] 验证通过，未写文件")
        return 0
    cv2.imwrite(str(DST), tpl)
    print(f"\n[ok] 已写 {DST.relative_to(ROOT)}（TH={TH}，判据在 wb/bot.py::GLYPH_MATCH）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
