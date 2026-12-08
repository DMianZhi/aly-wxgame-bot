#!/usr/bin/env python
"""维护工具: 批量购买弹窗交互探针（第二步，仍零购买消耗）。

前置: 批量购买弹窗**已打开**（由 probe_endless_buy.py 留下）。
做三件事并全程留证:
  1) 点一次「-10」→ 抓帧看数量变成多少（默认 10，验证步进与下限）；
  2) 再点一次「-10」→ 抓帧（到下限就不应再减）；
  3) 点右上「X」→ 抓帧确认弹窗关闭、回到战前准备页。
绝不点黄色「确认购买」键。

用法: uv run python tools/maint/probe_endless_buy2.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from wb import kit  # noqa: E402
from wb.bot import find_game_window  # noqa: E402
from wb.cfg import CONF, SHOTS_DIR  # noqa: E402
from wb.kit import log, nap  # noqa: E402

# 811x1519 实帧上量取（probe_bbuy_pop1.png）；运行时按窗口归一
XY_MINUS = (298, 838)
XY_PLUS = (537, 838)
XY_CONFIRM = (416, 984)
XY_X = (749, 541)
REF = (811, 1519)


def _t(xy, sc: kit.Screen):
    from wb import bot as _bot
    return _bot.ref_to_client(xy[0], xy[1], sc.w, sc.h)


def _confirm_visible(f) -> bool:
    """黄色确认键在屏 ⇒ 弹窗还开着。"""
    hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (15, 150, 150), (40, 255, 255))
    ys, xs = np.where(m)
    if not len(ys):
        return False
    return 900 < float(np.median(ys)) < 1100


def main() -> int:
    rect = find_game_window(CONF.title_keyword, CONF.process_name)
    if rect is None:
        print('[fail] 未找到游戏窗口')
        return 1
    sc = kit.Screen(rect, th=0.86, prefix='probe_')

    f = sc.grab()
    if not _confirm_visible(f):
        log('✗ 弹窗不在屏（黄色确认键不可见）→ 先跑 probe_endless_buy.py 开弹窗')
        return 1
    log('弹窗在屏 ✓')

    for i in (1, 2):
        x, y = _t(XY_MINUS, sc)
        sc.click_at(x, y, f'-10 第{i}次（探针）')
        nap(1.0)
        f = sc.grab(fresh=True)
        p = SHOTS_DIR / f'probe_bbuy_minus{i}.png'
        cv2.imwrite(str(p), f)
        log(f'  留证 {p.name}')
        print(f'OUTPUT={p.resolve()}')

    x, y = _t(XY_X, sc)
    sc.click_at(x, y, '关闭X（探针）')
    nap(1.2)
    f = sc.grab(fresh=True)
    p = SHOTS_DIR / 'probe_bbuy_closed.png'
    cv2.imwrite(str(p), f)
    log(f'  留证 {p.name}；弹窗还在={_confirm_visible(f)}')
    print(f'OUTPUT={p.resolve()}')
    log('探针结束：未点确认购买，零消耗。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
