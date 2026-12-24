#!/usr/bin/env python
"""用例: 2026-12-24 版本更新的模板裁剪（商城入口换皮 / 快速进阶 4538 字模 / 自动填充键）。

用法:
    uv run python tools/crop/crop_upd20261224.py
产出:
    templates/shop_v2.png       首页「商城」入口(横幅版) —— 旧 shop.png 是方图标, 新版换成
                                橙金横幅 → 按铁律**加 _v2 变体**(不降阈值), 所有用 shop 的
                                用例(free_gift / free_sweep …)自动吃到
    templates/qa_cost4538.png   快速进阶详情页「消耗资源」金币白字 —— 新版「绿基材+2绿」
                                从 5538 降到 **4538**(经验需求 843540 → 223500)
    templates/qa_autofill.png   详情页右侧「自动」绿键(新版功能入口: 自动填充经验)
    templates/qa_af_save.png    「自动填充经验」面板的绿「保存」键(面板标志 + 关面板路径)

校准源(真机真帧, 845x1521, 已进 fixtures/):
    _upd24_home.png       首页
    _upd24_qa_detail.png  快速进阶详情页(消耗装备 0/0/绿2/0, 金币 4538, EXP 自动填满)
    _upd24_qa_panel.png   「自动填充经验」面板(开关=关)

⚠ 本组坐标直接在 845x1521 基准帧上量, 不缩放(ref_size 即基准尺寸)。
⚠ 「+ / − / 数量牌 / 四槽位置」这次**不重裁也不改坐标**: 旧坐标在新布局里仍落在按钮上
   (实测见 quick_advance.py 里 SLOT_X / tile_rect 的注释), 改了反而打爆老夹具。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402

from wb.cfg import SHOTS_DIR  # noqa: E402
from wb.croplab import TEMPLATES_DIR, _match_one, run_crop  # noqa: E402

HOME = "_upd24_home.png"
QADET = "_upd24_qa_detail.png"
QAPANEL = "_upd24_qa_panel.png"

REF = (845, 1521)                  # 三张帧都是标准客户区

# (x, y, w, h) —— 845x1521 实测
SHOP_V2 = (44, 292, 116, 66)       # 商城横幅左半(「商城」字 + 左金边框, 避开右侧红点)
QA_COST = (428, 800, 82, 32)       # 「4538」四个白字(实测 bbox 437..503 / 805..828 + 边距)
QA_AUTOFILL = (686, 886, 112, 48)  # 「自动」绿键(实测绿块 bbox 688,888,110,45)
QA_AF_SAVE = (316, 1109, 240, 72)  # 「保存」绿键(实测绿块 bbox 318,1111,236,68)

# 跨页核验: (模板, 帧, 说明, 期望命中[, 负样本上限])
CROSS = [
    ("shop_v2", HOME, "首页商城入口(必须命中)", True),
    ("qa_autofill", QADET, "详情页「自动」键(必须命中)", True),
    ("qa_af_save", QAPANEL, "自动填充面板「保存」键(必须命中)", True),
    ("qa_af_save", QADET, "详情页不该有面板保存键", False),
    ("shop_v2", QADET, "快速进阶详情页不该有商城入口", False),
]
NEG_LIMIT = 0.80


def cross_check() -> int:
    """跨页区分度核验: 打印关键分数, 返回失败数。"""
    print("--- 跨页核验 ---")
    bad = 0
    for name, shot, note, want_hit, *lim in CROSS:
        img = cv2.imread(str(SHOTS_DIR / shot))
        if img is None:
            print(f"!! 缺校准源 {shot}")
            bad += 1
            continue
        score, cx, cy = _match_one(img, TEMPLATES_DIR / f"{name}.png")
        cap = lim[0] if lim else NEG_LIMIT
        ok = (score >= 0.90) if want_hit else (score <= cap)
        bad += 0 if ok else 1
        print(f"[{'ok  ' if ok else '!!  '}] {name:12s} vs {shot:22s} {score:.4f} "
              f"center=({cx},{cy}) ({note})")
    return bad


def main() -> int:
    bad = 0
    bad += run_crop(
        {"shop_v2": (*SHOP_V2, "首页「商城」入口(横幅版)")},
        tag="upd24_home", shot=HOME, ref_size=REF, min_score=0.90,
    )
    bad += run_crop(
        {"qa_cost4538": (*QA_COST, "详情页金币白字 4538(成本闸门字模)"),
         "qa_autofill": (*QA_AUTOFILL, "详情页「自动」(自动填充经验入口)")},
        tag="upd24_qadetail", shot=QADET, ref_size=REF, min_score=0.90,
    )
    bad += run_crop(
        {"qa_af_save": (*QA_AF_SAVE, "「自动填充经验」面板「保存」绿键")},
        tag="upd24_qapanel", shot=QAPANEL, ref_size=REF, min_score=0.90,
    )
    bad += cross_check()
    print(f"\n薄弱/失败 {bad} 张")
    return 0 if bad == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
