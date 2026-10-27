"""零消耗探针: 把 4 站超限**详情页**各存 1 帧 —— 给裁模板/补自检夹具取证。

**绝不点「超限挑战」**（只导航 + 截图 + 只读判据），跑完回首页。
2026-10-27 采集的首批 4 帧 `_hb_probe_{1..4}_*.png` 就是 `hyper_closed`(「挑战已截止」)
判据的正验样本与裁剪源（见 tools/crop/crop_hyper_closed.py）。

用法: uv run python tools/maint/probe_hyper_detail.py
之后: uv run python tools/maint/sync_fixtures.py   # 把新帧固化进 fixtures/
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from wb import kit  # noqa: E402
from wb.cfg import CONF, SHOTS_DIR  # noqa: E402
from wb.kit import nap  # noqa: E402
from wb.bot import find_game_window  # noqa: E402
from tools.cases import boss_hyper as bh  # noqa: E402


def back_to_hyper(sc) -> bool:
    """详情页 → 超限页(点底部返回键, 最多 3 次)。"""
    for _ in range(3):
        if bh.on_hyper(sc):
            return True
        back = bh._find(sc, kit.BACK_KEY, 0.90)
        if back is None:
            return bh.goto_hyper(sc)
        sc.click(back, "返回")
        nap(0.9)
    return bh.on_hyper(sc)


def main() -> int:
    rect = find_game_window(CONF.title_keyword, CONF.process_name)
    if rect is None:
        print("[fail] 未找到游戏窗口")
        return 2
    print(f"[ok] 窗口 ({rect.x},{rect.y}) {rect.w}x{rect.h}")
    sc = kit.Screen(rect, th=0.86, prefix="gscout_")
    if not bh.goto_hyper(sc):
        print("[fail] 进不了超限页")
        return 1
    for i, key in enumerate(bh.DEFAULT_STATIONS):
        tpl, name = bh.STATIONS[key]
        if not bh.open_detail(sc, tpl, name):
            print(f"[skip] {name} 详情页打不开")
            continue
        img = sc.grab()
        p = SHOTS_DIR / f"_hb_probe_{i + 1}_{key}.png"
        cv2.imwrite(str(p), img)
        done = bh.already_done(sc)
        ok, why = bh.nuke_125_ok(sc)
        print(f"[{i + 1}] {name}: 已击败={'是' if done else '否'} 125%={'是' if ok else '否'} | {why}")
        print(f"OUTPUT={p.resolve()}")
        if not back_to_hyper(sc):
            print("[warn] 回不到超限页")
            break
    kit.goto_home(sc)
    print("[完成] 已回首页")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
