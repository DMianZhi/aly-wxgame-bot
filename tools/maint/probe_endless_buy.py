#!/usr/bin/env python
"""维护工具: 无尽模式「批量购买弹窗」探针（2026-12-02 新版购买流程）。

背景
----
2026-12-02 游戏改版：战前准备页点道具「购买」不再直接扣款，而是弹出**批量购买弹窗**
（数量加减 + 确认）。当日实跑（logs/endless_20261202-102519.log）暴露：
  - 对「炽焰冲击」连点 3 次价格键 = 第 1 下开弹窗、后 2 下落在弹窗上（效果未知）；
  - 弹窗未关 → 道具列表被盖住 → 烈火/灰烬「滑到底仍不可见」。
本探针目的：只开一次弹窗、连拍留证、**绝不点确认/加减**（零购买消耗），
供离线分析弹窗布局（数量区 / +/- / 确认键 / 关闭X 的位置与样式）后回头改用例。

成本说明
--------
到达战前准备页必须经过「参赛💎20」（正常日跑也要付的门票）。若今日挑战币已达上限，
探针直接放弃（不扣💎），改天再探。弹窗内**零点击**，买完界面的任何按钮都不碰。

用法（游戏窗口前台）:
    uv run python tools/maint/probe_endless_buy.py            # 开到战前准备 → 点烈火购买 → 连拍
    uv run python tools/maint/probe_endless_buy.py --item flame   # 改探炽焰冲击

产出: shots/probe_bbuy_*.png + stdout 报告锚点/徽标读数。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from wb import bot as _bot  # noqa: E402
from wb import icount, kit  # noqa: E402
from wb.bot import find_game_window  # noqa: E402
from wb.cfg import CONF, SHOTS_DIR  # noqa: E402
from wb.kit import log, nap  # noqa: E402

# 复用用例里已实跑验证的导航/定位函数（只导入只读与导航，不导入 buy_items/do_flash）
sys.path.insert(0, str(ROOT / 'tools' / 'cases'))
import endless_world as ew  # noqa: E402

ITEMS = {
    'fire': ('prep_it_fire', '烈火💰200'),
    'flame': ('prep_it_flame', '炽焰冲击💎20'),
    'ash': ('prep_row_ash', '灰烬💰800'),
}


def main() -> int:
    item = 'fire'
    for i, a in enumerate(sys.argv):
        if a == '--item' and i + 1 < len(sys.argv):
            item = sys.argv[i + 1]
    anchor, label = ITEMS[item]

    rect = find_game_window(CONF.title_keyword, CONF.process_name)
    if rect is None:
        print('[fail] 未找到游戏窗口（先打开游戏）')
        return 1
    sc = kit.Screen(rect, th=0.86, prefix='probe_')
    log(f'游戏窗口 ({rect.x},{rect.y}) {rect.w}x{rect.h}；目标道具: {label}')

    # 1) 导航到战前准备页（复用用例导航；挑战币达上限则放弃，不扣💎）
    st = ew.enter_arena(sc, allow_capped=False)
    if st == 'capped':
        log('今日挑战币已上限 → 放弃探针（未扣💎）；改天再探或手动确认后改用 --allow-capped 逻辑')
        return 2
    if not st:
        log('✗ 进不了选择机友页')
        return 1
    if not ew.pick_mate(sc):
        log('✗ 选机友/出击失败')
        return 1
    nap(2.0)
    if not sc.find('prep_title', ew.TH_KEY):
        log('✗ 未到战前准备页')
        sc.shot('bbuy_noprep')
        return 1
    sc.shot('bbuy_prep')

    # 2) 定位目标道具行（不够就拖列表，复用用例的拖拽）
    c = None
    for _ in range(4):
        c = sc.find(anchor, 0.90)
        if c:
            break
        log(f'  未见 {label} → 拖拽列表上滑')
        ew.scroll_list(sc, 300)
    if not c:
        log(f'✗ 定位不到 {label}')
        return 1
    n, conf, found = icount.held(sc.grab(), c[1])
    log(f'  {label} 锚点 y={c[1]} 徽标: 持有={n} found={found} conf={conf:.2f}')

    # 3) 点一次价格键 → 连拍记录弹窗出现过程（之后零点击）
    by = ew.find_buy_btn(sc, c[1]) or c[1]
    x = _bot.ref_to_client(ew.BUY_X, 0, sc.w, sc.h)[0]
    log(f'  点价格键 @({x},{by})（只此一下，弹窗内不再点）')
    f0 = sc.grab()
    cv2.imwrite(str(SHOTS_DIR / 'probe_bbuy_before.png'), f0)
    sc.click_at(x, by, f'{label} 价格键（探针）')
    for i, wait in enumerate((0.6, 0.8, 1.2, 2.0)):
        nap(wait)
        f = sc.grab(fresh=True)
        p = SHOTS_DIR / f'probe_bbuy_pop{i}.png'
        cv2.imwrite(str(p), f)
        d = float(abs(f.astype(int) - f0.astype(int)).mean())
        log(f'  留证 {p.name}（与点前均差 {d:.1f}）')
        print(f'OUTPUT={p.resolve()}')
    log('探针结束：弹窗保持打开状态，未点任何弹窗内按钮（零购买消耗）。')
    log('下一步：离线分析 probe_bbuy_pop*.png 确定 数量/+/-/确认/关闭X 布局后改 buy_items。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
