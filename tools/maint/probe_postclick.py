#!/usr/bin/env python
"""探针: 当前窗口认不认「消息点击」（`input_mode = "post"`）—— 零消耗。

为什么需要
    点击有两条通道（见 wb/bot.py）：
      cursor = 真实光标  —— 每下都要抢前台、挪鼠标，跑的时候电脑不能用
      post   = 消息点击  —— 把鼠标消息直接发给窗口，不移动光标、不抢前台
    但「消息点击」只对**处理窗口消息**的程序有效（走 RawInput / GetAsyncKeyState
    的收不到）。所以切之前必须实测一下：这个探针点一下，看画面变没变。

怎么判
    点之前留一帧、点之后留一帧，比较**点击点周围**的像素差：
      差异明显 → 窗口认消息点击，可以切 input_mode = "post"
      完全没变 → 不认，只能继续用 cursor（或用 --at 换一个已知会变化的位置复测）
    同时报「光标 / 前台」有没有变 —— 这两项必须都是没变，否则说明走的是旧通道。

用法
    uv run python tools/maint/probe_postclick.py                # 点画面中心
    uv run python tools/maint/probe_postclick.py --at 400,700   # 点指定客户区坐标
    uv run python tools/maint/probe_postclick.py --at 780,120 --repeat 2

⚠ 这是**探针**：只发鼠标消息，不调用例、不写留证、不消耗每日次数。
  但点在哪就是哪 —— 请挑一个安全的位置（例如会打开面板的入口），别点「购买」。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import ctypes  # noqa: E402
from ctypes import wintypes  # noqa: E402

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from wb import bot  # noqa: E402
from wb.cfg import CONF  # noqa: E402

DIFF_RECT = 160          # 只看点击点周围 2*DIFF_RECT 的方块（整屏差会被动画噪声淹掉）
DIFF_PIXELS = 400        # 这块区域里变化像素数超过它才算「画面真的变了」


def rect_of(hwnd: int) -> bot.WinRect | None:
    """按句柄取客户区矩形（口径与 find_game_window 一致：客户区 + 屏幕坐标）。"""
    user32 = ctypes.windll.user32
    if not user32.IsWindow(hwnd):
        return None
    rc = wintypes.RECT()
    if not user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rc)):
        return None
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt))
    return bot.WinRect(pt.x, pt.y, rc.right - rc.left, rc.bottom - rc.top, hwnd)


def _grab(rect: bot.WinRect) -> np.ndarray:
    return bot.grab_window(rect)


def _diff_near(a: np.ndarray, b: np.ndarray, cx: int, cy: int) -> int:
    """点击点周围的变化像素数（灰度差 > 25 记一个）。"""
    x0, x1 = max(0, cx - DIFF_RECT), min(a.shape[1], cx + DIFF_RECT)
    y0, y1 = max(0, cy - DIFF_RECT), min(a.shape[0], cy + DIFF_RECT)
    ga = cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.int16)
    gb = cv2.cvtColor(b[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.int16)
    return int((np.abs(ga - gb) > 25).sum())


def main() -> int:
    ap = argparse.ArgumentParser(description="探针: 窗口认不认消息点击")
    ap.add_argument("--at", default="", help="客户区坐标 x,y（默认画面中心）")
    ap.add_argument("--repeat", type=int, default=1, help="连点几次（默认 1）")
    ap.add_argument("--wait", type=float, default=1.2, help="点后等待秒数（默认 1.2）")
    ap.add_argument("--title", default=CONF.title_keyword, help="窗口标题关键字")
    ap.add_argument("--hwnd", type=int, default=0, help="直接指定窗口句柄（优先于标题）")
    args = ap.parse_args()

    rect = (rect_of(args.hwnd) if args.hwnd
            else bot.find_game_window(args.title, CONF.process_name))
    if not rect:
        print(f"[x] 没找到标题含「{args.title}」的窗口 —— 先把游戏开起来再跑")
        return 2

    cx, cy = rect.w // 2, rect.h // 2
    if args.at:
        try:
            cx, cy = (int(v) for v in args.at.replace("，", ",").split(","))
        except ValueError:
            print(f"[x] --at 要写成 x,y（收到 {args.at!r}）")
            return 2
    if not (0 <= cx < rect.w and 0 <= cy < rect.h):
        print(f"[x] ({cx},{cy}) 落在客户区 {rect.w}x{rect.h} 之外")
        return 2

    print(f"[i] 窗口 {rect.hwnd} 客户区 {rect.w}x{rect.h} @({rect.x},{rect.y})")
    print(f"[i] 试点的位置 (客户区) ({cx},{cy})")
    covered, shown, total = bot.window_covered(rect)
    if total:
        print(f"[i] 窗口可见度: {shown}/{total} 个采样点露在外面"
              + ("  ⚠ 完全被盖住 —— Chromium 系窗口会丢消息点击" if covered else ""))

    before = _grab(rect)
    cursor_before = bot.pyautogui.position()
    fg_before = bot.user32.GetForegroundWindow()

    ok = True
    for i in range(max(1, args.repeat)):
        got = bot.post_click(cx, cy, rect, jitter=0)
        print(f"[i] 第 {i + 1} 次消息点击 → {'已发出' if got else '发送失败'}")
        if not got:
            ok = False
        time.sleep(args.wait)

    cursor_after = bot.pyautogui.position()
    fg_after = bot.user32.GetForegroundWindow()
    after = _grab(rect)
    changed = _diff_near(before, after, cx, cy)

    print()
    print(f"  画面变化（点击点周围 {DIFF_RECT * 2}px）: {changed} 像素 "
          f"（阈值 {DIFF_PIXELS}）")
    print(f"  光标: {tuple(cursor_before)} → {tuple(cursor_after)}"
          f"{'  ✅ 没动' if tuple(cursor_before) == tuple(cursor_after) else '  ❌ 动了'}")
    print(f"  前台: {fg_before} → {fg_after}"
          f"{'  ✅ 没变' if fg_before == fg_after else '  ❌ 变了'}")
    print()

    if not ok:
        print("[x] 消息没发出去（窗口可能已销毁 / 权限被拒）")
        return 1
    if covered:
        print("[!] 窗口此刻**完全**被其他窗口盖着 —— Chromium 内核会直接丢掉鼠标消息，")
        print("    先把游戏窗口露出一点（哪怕一小角）再测，否则结论不可信")
        return 1
    if changed >= DIFF_PIXELS:
        print('[✓] 这个窗口认「消息点击」 —— 可以设 config.toml [bot].input_mode = "post"')
        print("    切过去之后：不移动光标、不抢前台，可以边跑边用电脑")
        return 0
    print("[!] 点击点周围没有变化 —— 两种可能：")
    print("    ① 窗口不认消息点击（走 RawInput / GetAsyncKeyState），只能继续用 cursor")
    print("    ② 这个位置本来就没有可点的东西 → 换一个已知会打开面板的坐标复测：")
    print("       uv run python tools/maint/probe_postclick.py --at <x>,<y>")
    return 1


if __name__ == "__main__":
    sys.exit(main())
