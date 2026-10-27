#!/usr/bin/env python
"""零消耗探针: 寻宝→兑换页 **只看不点**，报星辉金币模板分数 + 留证截图。

用途（2026-10-22）: 批量跑 free_star 报「没找到红点四角金币(ex_shoptext=True)」时，
分清是「今日真的已领」还是「金币还在、但模板认不出」（界面换皮/位置变了）。
本探针**绝不点金币/领取**，只做导航（首页·寻宝 → 底部·兑换页签）。

用法:
    uv run python tools/maint/probe_star.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402
from tools.cases import free_star  # noqa: E402


def main() -> int:
    try:
        sc = kit.open_screen(timeout=None)
    except RuntimeError as e:
        log(f"✗ {e}")
        return 2
    kit.settle(sc)
    log(f"首页判定={kit.is_home(sc)}")

    if sc.find("ex_shoptext") is None:            # 已经停在兑换页就别再导航
        nav = sc.find("nav_treasure")
        if nav is None:
            log("✗ 找不到首页「寻宝」入口")
            return 1
        sc.click(nav, "首页·寻宝(探针)")
        if sc.wait("treasure_help", 6.0, interval=0.5) is None:
            log("✗ 没进寻宝页")
            return 1
        tab = sc.wait("ex_tab", 6.0, interval=0.5)
        if tab is None:
            log("✗ 找不到底部「兑换」页签")
            return 1
        sc.click(tab, "底部·兑换页签(探针)")
        if sc.wait("ex_shoptext", 6.0, interval=0.5) is None:
            log("✗ 没进兑换页")
            return 1

    # 跑用例**本体**的金币检测（多帧轮询），只测不点
    hit, which, best = free_star.find_coin(sc)
    log(f"find_coin → {'MISS' if hit is None else f'{which} {hit[2]:.3f} @({hit[0]},{hit[1]})'}"
        f"  最高分={best:.3f}  阈值={sc.th:.2f}")
    shot = sc.shot("probe_star", force=True)
    if shot:
        log(f"留证 → {shot}")
        print(f"OUTPUT={shot}")

    if hit is None:
        log(f"结论: {free_star.COIN_WAIT:.1f}s 内金币始终没过阈值(最高 {best:.3f}) "
            f"→ 今日已领 或 模板失效")
    else:
        log("结论: 金币**在场** → 今日免费星辉仍可领（用例应能点进去）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
