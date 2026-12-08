"""微信游戏圈 —— 「社区奖励」跨窗口任务的公共层。

背景（2026-10-12 实探）:
    「社区奖励」的点赞/评论要跳到 **微信游戏** 顶层窗口。它不是微信主程序
    (WeChat.exe) 的窗口，而是与游戏**同一个进程**的独立顶层窗口, 标题就叫
    「微信游戏」, 客户区约 2099x1312。用 bot.find_game_window("微信游戏") 即可定位。

与 kit.Screen 的关系:
    微信窗口本身就直接套 kit.Screen —— 模板匹配/点击/dry/留证 全部复用, 无需另造一套。
    原因: match_adaptive 的候选里含「原生尺寸」一路, 按原生尺度裁的模板(wx_like 30x30)
    会在原生候选上 ~1.00 命中(实测), 而游戏那套 845x1521 基准照常不受影响。

为什么 .lnk 也放这里:
    从微信窗口回游戏最稳的方式是**触发桌面快捷方式**「雷霆战机：集结.lnk」(用户口径),
    而不是去点微信窗口的关闭键 —— 小游戏窗口关掉后未必回到游戏前台。
    收在本模块便于离线自检整体替换(自检时绝不能真的去 startfile)。
"""
from __future__ import annotations

import os
import time

from . import bot as _bot
from . import kit

WX_TITLE = "微信游戏"          # 微信小游戏容器窗口标题
LNK_PATH = r"C:\Users\21908\Desktop\雷霆战机：集结.lnk"
MIN_W = 1200                   # 微信窗口客户区最小宽度(排除小尺寸误命中)


def find_window():
    """定位「微信游戏」窗口；没有返回 None。"""
    return _bot.find_game_window(WX_TITLE, "")


def wait_screen(*, timeout: float = 25.0, th: float = 0.80, prefix: str = "wx_",
                dry: bool = False):
    """等微信游戏窗口出现；超时返回 None。

    点「前往」到窗口真正可交互实测约 3~6 秒，广告/冷启动会更久，故给 25 秒。
    """
    end = kit.now() + timeout
    while True:
        rect = find_window()
        if rect is not None and rect.w >= MIN_W:
            kit.log(f"微信游戏窗口 {rect}")
            return kit.Screen(rect, th=th, dry=dry, prefix=prefix)
        if kit.now() >= end:
            return None
        time.sleep(1.0)


def close_wx(*, dry: bool = False, timeout: float = 8.0) -> bool:
    """关掉「微信游戏」顶层窗口（任务做完后不把第三方窗口留在桌面）。

    ⚠ 该窗口与游戏同进程但 HWND 独立，WM_CLOSE 只关它自己；关完后游戏窗口
      不一定在前台 → 调用方之后照常走 launch_game_lnk() 回游戏。
    没有窗口时幂等返回 True。
    """
    rect = find_window()
    if rect is None:
        return True
    kit.log(f"关闭微信游戏窗口 {rect}")
    ok = _bot.close_window(rect, timeout=timeout, dry=dry)
    if not ok and not dry:
        # ⚠ 2026-11-29 实测: 「微信游戏」容器**无视 WM_CLOSE/SC_CLOSE/WM_QUIT**(2026-11-29
        #   实跑 close_wx 失败), 但 UIA 能枚举出它的「关闭」按钮(右上 (2170,173)-(2251,230))
        #   → Invoke 直接生效。注意: 该窗的「关闭」是**隐藏**不是销毁(IsWindow 仍在但
        #   不可见) —— 微信容器窗的固有行为, 视为关掉。
        kit.log("WM_CLOSE 未生效 → UIA「关闭」按钮兜底")
        ok = _close_by_uia(rect)
    if not ok and not dry:
        kit.log("UIA 未关掉 → 置前点窗口 X 兜底")
        ok = _close_by_x(rect)
    if not ok:
        kit.log("[warn] 微信游戏窗口未关掉")
    return ok


def _close_by_uia(rect) -> bool:
    """用 UIA 找到「微信游戏」窗口的「关闭」按钮并 Invoke(无需前台/可见)。"""
    import ctypes
    import time

    try:
        from pywinauto import Desktop
    except ImportError:
        return False
    u32 = ctypes.windll.user32
    try:
        w = Desktop(backend="uia").window(handle=rect.hwnd)
        for c in w.descendants(control_type="Button"):
            if c.window_text() == "关闭":
                c.invoke()
                time.sleep(2.0)
                return (not u32.IsWindow(rect.hwnd)
                        or not u32.IsWindowVisible(rect.hwnd))
    except Exception:                                    # noqa: BLE001
        return False
    return False


def _close_by_x(rect) -> bool:
    """置前后点「微信游戏」窗口自身的 X(右上, y≈56)。只关自己, 不影响游戏。"""
    import ctypes
    import time

    import pyautogui

    u32 = ctypes.windll.user32
    u32.ShowWindow(rect.hwnd, 9)                     # SW_RESTORE
    u32.SetWindowPos(rect.hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002)
    time.sleep(0.4)
    u32.SetWindowPos(rect.hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002)
    u32.SetForegroundWindow(rect.hwnd)
    time.sleep(0.6)
    if u32.GetForegroundWindow() != rect.hwnd:
        return False                                 # 抢不到前台, 不盲点
    pt = ctypes.wintypes.POINT(0, 0)
    u32.ClientToScreen(rect.hwnd, ctypes.byref(pt))
    pyautogui.click(pt.x + rect.w - 36, pt.y + 56)   # 窗口自身的 X(右上)
    time.sleep(2.0)
    return not u32.IsWindow(rect.hwnd) or not u32.IsWindowVisible(rect.hwnd)


def launch_game_lnk(path: str = LNK_PATH) -> bool:
    """触发桌面快捷方式把游戏窗口调回前台；返回快捷方式是否存在。"""
    if not os.path.exists(path):
        return False
    os.startfile(path)          # noqa: S606 - 用户指定的固定快捷方式
    return True
