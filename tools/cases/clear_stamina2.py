#!/usr/bin/env python
"""用例: 第二次体力清空（每日清单的**最后一步**）。

为什么要有这一条
    前面的每日用例（好友体力 +150 可超上限、奖励领取 / 活跃度奖励 / 社区奖励、
    免费体力、逐星补给…）会**陆续补进体力**。第 21 号 `clear_stamina` 清完之后，
    这些用例又把体力抬上去了，一天结束时顶栏会剩一堆体力过夜（溢出浪费）。
    所以在清单**末尾**再清一次，口径与 `clear_stamina` 完全一致：
    清到只剩 10~20 点，**绝不点「双倍奖励」**（不看广告）。

实现
    纯复用：直接调用 `tools/cases/clear_stamina.py::run`，参数 / 判据 / 留证逻辑
    一份源码维护（落地数值、消耗读数、只扫掉 2 个材料的行、4星→5星降级、
    背包满自动清理、读不到体力数字就不盲扫……全部继承）。
    差异只有两处：
      ① 注册名 `clear_stamina2` → 独立单实例锁（不会与第 21 号互斥）、
         独立日志 `logs/cs2_*.log`、独立留证 `shots/_cs2_*.png`（不覆盖第一次的证据）；
      ② 用例标题带「第二次」，在清单/TUI 汇总里一眼分得清。

边界（与第一次清空共用同一套口径）
    - 起始体力已在 10~20 → 什么都不点，code=0（当天补给很少时就是这种正常情况）。
    - 起始体力 < 10 → 不扫（扫了会继续掉），code=0。
    - 只掉 1 个材料的行、扫了会跌破 10 的行 → 跳过；4星材料扫不动自动降级 5星。
    - 读不到顶部体力数字 → 不盲扫，回首页重试一次后停手报失败（code=1）。

用法
    uv run python tools/cases/clear_stamina2.py [--max N] [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402
from tools.cases import clear_stamina as cs  # noqa: E402
from tools.cases import sweep_stage as sw  # noqa: E402

PLAN = """[dry] 计划（与第 21 号「体力清空」同口径，放在每日清单最后跑）:
  1) 读顶部体力数字（前面的奖励领取/好友体力可能又把体力抬上去了）
  2) 体力 < 20 → 直接结束（已只剩 10 多，什么都不点）
  3) 闯关模式 → 快速扫荡面板 → 普通模式 → 4星材料页签 → 选材料(auto=计数最少)
  4) 【循环】挑「掉 2 个材料」且「消耗不超过 剩余-10」的行（优先消耗 10）
     → 点它那行的「扫荡」→ 「双倍奖励」**不点**（不看广告）
     → 点空白(420,620)关「扫荡完成」弹层 → 剩余 -= 消耗
     → 剩余 < 20 → 收工；4星扫不动 → 降级 5星
  5) 收尾: 关面板 → 回首页
  目标: 停下时剩余 10~20 点（整跳 10/15）"""


def run(sc: kit.Screen, args: kit.Args) -> bool:
    log("第二次体力清空：复用第 21 号用例的完整流程（只换了锁/日志/留证前缀）")
    return cs.run(sc, args)


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "clear_stamina2",
        f"第二次体力清空（把奖励领取补齐的体力再清到只剩 "
        f"{cs.TARGET_LO}~{cs.TARGET_HI - 1} 点，不看双倍广告）",
        run, plan=PLAN, prefix="cs2_", lock_ttl=2400, th=sw.TH,
        default_max=cs.MAX_ROUNDS,
    ))
