#!/usr/bin/env python
"""离线自检: 「挑战完成」结算页 —— goto_home 自愈 + 结算键延迟淡入。

背景（2026-12-09 当天 10:10~10:38 五连挂）:
    战队 BOSS 征讨打完停在结算页（挑战完成 / 确定结算 / 放弃本局），该页**没有任何
    返回键**；而结算页是「先出标题、按钮再淡入」（实测 ~15s 才齐）。
    guild_boss.finish_result 旧版 `if ok is None: break` —— 按钮没淡入就一次都不点，
    白等 15s 判失败；goto_home 又只认返回键 → 空转 5 轮后停手，游戏被留在结算页，
    紧随的 cs/star/endless/act/rw/cr 全部 code=1。

夹具:
    `_gb_1204_done.png`           真帧: 结算页（确定结算已齐）
    `_ts_gbb_result_nobtn.png`    合成: 同帧把右下按钮涂成背景色（模拟按钮未淡入）
    `_gb_1204_page_pending.png`   真帧: 征讨页（离开结算页后的落点）
    `_guildtest_home.png`         真帧: 首页

覆盖:
    ① goto_home 在结算页 → 点「确定结算」离开，不空转停手
    ② goto_home 遇到按钮未淡入 → 等一拍再来，不误点别处
    ③ finish_result 按钮延迟淡入 → 仍在时间窗内点到，回征讨页
    ④ 全程**绝不点「放弃本局」**（该键在左下; cr_exit_team 在 gb 帧上只有 0.709）

用法:
    uv run python tools/selftest/result_page_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit, selftest_kit as st  # noqa: E402
from tools.cases import guild_boss as gb  # noqa: E402

DONE = "_gb_1204_done.png"              # 真帧: 结算页(按钮已齐)
NOBTN = "_ts_gbb_result_nobtn.png"      # 合成: 同帧按钮未淡入
PAGE = "_gb_1204_page_pending.png"      # 真帧: 征讨页
HOME = "_guildtest_home.png"            # 真帧: 首页

RECT = (0, 0, 825, 1507)                # 与夹具帧同尺寸 → 帧坐标 == 客户区坐标
C_OK = (598, 1397)                      # 结算页「确定结算」命中中心(帧上实测)
C_ABANDON = (261, 1405)                 # 「放弃本局」大致中心 —— 绝不允许出现在点击序列


def _sc() -> kit.Screen:
    return kit.Screen(RECT, th=0.86, prefix="ts")


def _hit_ok(clicks: list[tuple[int, int]], tol: int = 8) -> bool:
    return any(abs(x - C_OK[0]) <= tol and abs(y - C_OK[1]) <= tol for x, y in clicks)


def _hit_abandon(clicks: list[tuple[int, int]], tol: int = 12) -> bool:
    return any(abs(x - C_ABANDON[0]) <= tol and abs(y - C_ABANDON[1]) <= tol for x, y in clicks)


def case_goto_home(rp) -> tuple[bool, str]:
    ok = kit.goto_home(_sc())
    clicks = rp.real_clicks
    good = ok and _hit_ok(clicks) and not _hit_abandon(clicks)
    return good, f"goto_home={ok} 点击={clicks}"


def case_goto_home_wait_fade(rp) -> tuple[bool, str]:
    ok = kit.goto_home(_sc())
    clicks = rp.real_clicks
    good = ok and _hit_ok(clicks) and not _hit_abandon(clicks)
    return good, f"goto_home={ok} 点击={clicks}（首帧无按钮，2s 后才淡入）"


def case_finish_result(rp) -> tuple[bool, str]:
    ok = gb.finish_result(_sc())
    clicks = rp.real_clicks
    good = ok and _hit_ok(clicks) and not _hit_abandon(clicks)
    return good, f"finish_result={ok} 点击={clicks}（首帧无按钮，2s 后才淡入）"


if __name__ == "__main__":
    raise SystemExit(st.run("结算页自愈 · goto_home / finish_result（2026-12-09）", [
        ("① goto_home 在结算页 → 点确定结算离开", [DONE, HOME], case_goto_home),
        ("② goto_home 按钮未淡入 → 等一拍再点", [NOBTN, DONE, HOME], case_goto_home_wait_fade,
         {0: 2.0}),
        ("③ finish_result 按钮延迟淡入 → 仍能点到", [NOBTN, DONE, PAGE], case_finish_result,
         {0: 2.0}),
    ]))
