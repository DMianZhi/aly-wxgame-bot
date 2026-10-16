"""社区奖励面板探针（零消耗）。

只读当前画面，判面板上「点赞 / 评论」两行的任务状态 —— **不点击、不消耗任何次数**。

用法: 手动打开游戏里的「社区奖励」面板，然后
    uv run python tools/maint/probe_panel.py

背景（2026-10-17）: 凌晨连跑两次 community_reward 都判「点赞=已完成」→ 跳过点赞，
而「每日登录礼包」却在 00:00 就刷新了（01:34 那次真领到了）。两种可能:
  A. 点赞任务的刷新时间晚于 00:00（那凌晨判「已完成」是对的）;
  B. row_state 判据误判（cg_go 没落在那行的 y 上）。
本探针把判据的实际输出 + 一张留证图摆出来，一眼可断。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import bot as _bot, kit                       # noqa: E402
from tools.cases import community_reward as cr        # noqa: E402


def main() -> int:
    rect = _bot.find_game_window("雷霆战机", "")
    if rect is None:
        print("✗ 找不到游戏窗口（请先打开游戏并停在首页）")
        return 2
    sc = kit.Screen(rect, th=cr.TH, dry=True, prefix="probe_")
    print(f"窗口 {rect}")
    print(f"面板已打开: {cr.panel_open(sc)}   （False 请先手动打开「社区奖励」面板）")
    for i, name in ((0, "点赞"), (1, "评论")):
        print(f"  第{i + 1}行({name}) @客户区 y={cr._row_y(sc, i)}  "
              f"row_state = {cr.row_state(sc, i)!r}")
    print(f"留证: {sc.shot('probe_panel')}")
    print("提示: 'go'=显示「前往」(待做) / 'claim'=可领取 / None=两种都没命中")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
