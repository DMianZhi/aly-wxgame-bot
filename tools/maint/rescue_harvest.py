"""局内采帧: 为「救援中/靠近救援」文字模板重收割采集真机战斗帧。

背景(2026-11-27):
    原 templates/cr_rescue.png(纯星空) / cr_near.png(爆炸特效) 收割错位、无文字,
    局内误命中不断 → 战机被拖向随机位置, 从不真正复活队友。坏模板已隔离到
    templates/_bad/, 虚空讨伐用例的救援检测暂时停用(见 void_raid.py RESCUE_OK)。

用法(项目根目录, 游戏窗口前台且**已进入集结战斗局内**):
    uv run python tools/maint/rescue_harvest.py            # 采 300s, 每 2s 一帧
    uv run python tools/maint/rescue_harvest.py 600 1.5    # 采 600s, 每 1.5s 一帧
    队友阵亡出现「救援中/靠近救援」标记时什么也不用做, 采完 Ctrl+C 或直接结束,
    然后在 shots/rescue_harvest/ 里挑含标记的帧裁剪文字区, 覆盖回
    templates/cr_rescue.png / cr_near.png 即恢复救援。

只截屏、零点击零拖拽(零消耗), 急停: Ctrl+C。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402

from wb.bot import find_game_window, grab_window  # noqa: E402
from wb.cfg import CONF, SHOTS_DIR  # noqa: E402

OUT = SHOTS_DIR / "rescue_harvest"


def main() -> None:
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 300.0
    interval = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0
    rect = find_game_window(CONF.title_keyword, CONF.process_name)
    if rect is None:
        raise RuntimeError("找不到游戏窗口（游戏没开或标题变了）")
    OUT.mkdir(parents=True, exist_ok=True)
    end = time.time() + secs
    n = 0
    print(f"采帧 {secs:.0f}s / 每 {interval}s → {OUT}")
    while time.time() < end:
        img = grab_window(rect)
        n += 1
        cv2.imwrite(str(OUT / f"rh_{time.strftime('%H%M%S')}_{n:04d}.png"), img)
        time.sleep(interval)
    print(f"采了 {n} 帧 → {OUT}")


if __name__ == "__main__":
    main()
