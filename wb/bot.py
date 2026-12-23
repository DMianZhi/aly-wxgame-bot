"""核心实现：窗口截屏、模板匹配、拟人点击。合一模块，方便维护。"""
from __future__ import annotations

import ctypes
import ctypes.wintypes  # noqa: F401  确保 ctypes.wintypes 可用
from ctypes import wintypes
import os
import random
import sys
import time
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np
import pyautogui

user32 = ctypes.windll.user32

# DPI 感知：否则在高分屏缩放下 GetClientRect/ClientToScreen 坐标全部错位
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

pyautogui.FAILSAFE = False   # ⚠ 不能用 pyautogui 的内置急停: 它把**四个角**都当急停点,
#   而**右上角 (W-1, 0) 正是系统「关闭/最大化」按钮的位置** —— 用户用电脑点一下关闭、
#   鼠标停在右上角, 之后 **每次 moveTo 都立即抛 FailSafeException**。
#   （2026-10-14 实测鼠标 (2559,0) 就连崩 4 个用例、每个 ~12s。）
#   → 改用下面 _failsafe_check(): **只认左上角**, 与设计原意（“鼠标甩到左上角”）一致。
pyautogui.MINIMUM_DURATION = 0.08
pyautogui.MINIMUM_SLEEP = 0.03

_WM_INPUTLANGCHANGEREQUEST = 0x0050   # 请求窗口切换输入语言
_KLF_ACTIVATE = 0x0001                # LoadKeyboardLayoutW 标志

WARN_SINK = None      # kit.run_case 注入: 让底层告警也落进用例日志(见 _warn)


def _warn(msg: str) -> None:
    """底层告警统一出口：优先交给 kit 写日志，没有 sink 时退化到 stderr。

    ⚠ 2026-11-02: 前台守卫失败原来只 `print` 到 stderr —— **日志文件里根本没有**。
    而「跑着跑着闪退」的现场恰好断在 click_xy 里（那条 warn 之后），排查时最关键
    的一条线索压根没落盘。现在走 sink 一起进日志。
    """
    if WARN_SINK is not None:
        try:
            WARN_SINK(msg)
            return
        except Exception:  # noqa: BLE001  sink 自己坏了也不能挡住点击路径
            pass
    try:
        print(f"[warn] {msg}", file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001  父进程没了也别抛
        pass


# --------------------------------------------------------------- 窗口与截屏

@dataclass
class WinRect:
    x: int  # 客户区左上角的屏幕坐标（点击换算基准）
    y: int
    w: int  # 客户区尺寸（= 截图尺寸）
    h: int
    hwnd: int = 0  # 窗口句柄（PrintWindow / 前台守卫用）


def find_game_window(title_keyword: str, process_name: str = "") -> Optional[WinRect]:
    """按 标题关键字 + 进程名 找游戏窗口，返回最大可见窗口矩形（物理像素）。

    优先级：标题+进程都命中 > 仅进程命中（标题可能变化）> 仅标题命中。
    过程名过滤可排除浏览器里同名标签页窗口（如 Edge 的 msedge 进程）。
    """
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_bool, ctypes.c_ulong)
    kernel32.QueryFullProcessImageNameW.argtypes = (
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p,
        ctypes.POINTER(ctypes.c_ulong),
    )
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)

    by_title: list[WinRect] = []
    by_proc: list[WinRect] = []
    by_both: list[WinRect] = []
    title_kw = title_keyword or ""
    proc_kw = (process_name or "").lower()

    def _proc_name(hwnd) -> str:
        """取窗口所属进程的 exe 文件名（小写），失败返回空串。"""
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        handle = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            size = ctypes.c_ulong(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return buf.value.replace("\\", "/").rsplit("/", 1)[-1].lower()
        finally:
            kernel32.CloseHandle(handle)
        return ""

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        cr = ctypes.wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(cr)):
            return True
        if cr.right <= 120 or cr.bottom <= 120:  # 过滤工具条等小窗口
            return True
        pt = ctypes.wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        rect = WinRect(pt.x, pt.y, cr.right, cr.bottom, hwnd=hwnd)
        t_hit = bool(title_kw) and title_kw in buf.value
        p_hit = bool(proc_kw) and _proc_name(hwnd) == proc_kw
        if t_hit and p_hit:
            by_both.append(rect)
        elif t_hit:
            by_title.append(rect)
        elif p_hit:
            by_proc.append(rect)
        return True

    user32.EnumWindows(cb, 0)
    pool = by_both or (by_proc if proc_kw else []) or by_title
    if not pool:
        return None
    return max(pool, key=lambda r: r.w * r.h)


def client_frame(hwnd: int) -> tuple[int, int]:
    """窗口外框比客户区多出的宽/高（标题栏 + 边框），用于「按客户区尺寸调窗口」。"""
    if not hwnd or not user32.IsWindow(hwnd):
        return 0, 0
    wr, cr = wintypes.RECT(), wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(wr)):
        return 0, 0
    if not user32.GetClientRect(hwnd, ctypes.byref(cr)):
        return 0, 0
    return (wr.right - wr.left) - cr.right, (wr.bottom - wr.top) - cr.bottom


def window_client_rect(hwnd: int) -> Optional[WinRect]:
    """按句柄取当前客户区矩形（屏幕坐标 + 尺寸）；窗口没了返回 None。"""
    if not hwnd or not user32.IsWindow(hwnd):
        return None
    cr = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(cr)):
        return None
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return WinRect(pt.x, pt.y, cr.right, cr.bottom, hwnd=hwnd)


def set_client_size(rect: WinRect, w: int, h: int, *, x: int = 0, y: int = 0,
                    settle: float = 0.5) -> Optional[WinRect]:
    """把客户区调成 w×h，并把**外框**左上角移到屏幕 (x, y)；返回调整后的客户区矩形。

    为什么要「外框换客户区」: 模板/点击全按客户区标定，而 MoveWindow 吃的是外框尺寸；
    顶部还有 Windows 标题栏与边框，直接传 w×h 会让客户区小一圈（实测差 24x12）。

    ⚠ 微信小游戏窗口有**最小宽度**（「福利」面板展开时 ~1145、收起后 ~427）:
      设不进去不会被拒绝，只是实际尺寸不等于请求值 → 调用方**必须核对返回值**。
    """
    if rect is None or not rect.hwnd:
        return None
    fw, fh = client_frame(rect.hwnd)
    if not user32.MoveWindow(rect.hwnd, int(x), int(y), int(w + fw), int(h + fh), True):
        return None
    time.sleep(settle)
    return window_client_rect(rect.hwnd)


def launch_game(uri: str) -> bool:
    """用协议拉起 PC 微信小游戏（等价双击桌面快捷方式），返回是否成功发起。"""
    if not uri:
        return False
    try:
        os.startfile(uri)          # noqa: S606  协议 URL 交给 ShellExecute
        return True
    except OSError:
        return False


def wait_game_window(title_keyword: str, process_name: str = "", *,
                     timeout: float = 90.0, interval: float = 1.0) -> Optional[WinRect]:
    """等游戏窗口出现（拉起小游戏后要加载十几秒到几十秒）；超时返回 None。"""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rect = find_game_window(title_keyword, process_name)
        if rect is not None:
            return rect
        time.sleep(interval)
    return None


def close_window(rect: WinRect, *, timeout: float = 6.0, dry: bool = False) -> bool:
    """给顶层窗口发 WM_CLOSE 并等它消失；返回是否真的关掉了。

    用于用例收尾关掉自己拉开的第三方顶层窗口（微信游戏圈/工具箱小程序），
    避免执行完后桌面上留着一堆窗口。目标是**独立顶层窗口**（自己的 HWND），
    与游戏窗口同进程也不影响游戏本体。
    """
    if rect is None or not rect.hwnd:
        return True                     # 没有窗口 = 无需关，幂等
    if dry:
        return True
    user32 = ctypes.windll.user32
    if not user32.IsWindow(rect.hwnd):
        return True
    user32.PostMessageW(wintypes.HWND(rect.hwnd), 0x0010, 0, 0)   # WM_CLOSE
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not user32.IsWindow(rect.hwnd):
            return True
        time.sleep(0.3)
    return not user32.IsWindow(rect.hwnd)


def grab_window(rect: WinRect) -> np.ndarray:
    """PrintWindow 抓取窗口客户区画面（窗口被遮挡也能抓到本身内容）。"""
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    w, h = rect.w, rect.h

    # DPI 感知：按窗口句柄取真实物理尺寸（有些系统返回逻辑像素）
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception:
        pass

    hdc = user32.GetWindowDC(rect.hwnd)
    if not hdc:
        raise RuntimeError("GetWindowDC 失败，窗口可能已关闭")
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    # PW_RENDERFULLCONTENT=2: 强制直渲染窗口内容（Chromium/硬件加速窗口必需）
    ok = user32.PrintWindow(rect.hwnd, mem, 2)

    class BMIHEADER(ctypes.Structure):
        _fields_ = [("biSize", ctypes.c_ulong), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", ctypes.c_ushort),
                    ("biBitCount", ctypes.c_ushort), ("biCompression", ctypes.c_ulong),
                    ("biSizeImage", ctypes.c_ulong), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", ctypes.c_ulong),
                    ("biClrImportant", ctypes.c_ulong)]

    class BMI(ctypes.Structure):
        _fields_ = [("bmiHeader", BMIHEADER), ("bmiColors", ctypes.c_ulong * 3)]

    bmi = BMI()
    bmi.bmiHeader.biSize = ctypes.sizeof(BMIHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h  # top-down
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0  # BI_RGB
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bmi), 0)  # DIB_RGB_COLORS

    img = np.frombuffer(buf.raw, dtype=np.uint8).reshape(h, w, 4)
    img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR).copy()

    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(rect.hwnd, hdc)
    if not ok:
        raise RuntimeError("PrintWindow 失败")
    return img


# --------------------------------------------------------------- 模板匹配

def match_template_score(screen: np.ndarray, tpl: np.ndarray):
    """在 screen 中找 tpl 最佳位置，**不做阈值判决**。

    返回 (命中点, 最高分)；模板比画面大时返回 (None, -1.0)。
    给「先拿分数再决定要不要遍历其余候选尺寸」的快判用（见 match_adaptive）。
    """
    if tpl.shape[0] > screen.shape[0] or tpl.shape[1] > screen.shape[1]:
        return None, -1.0
    res = cv2.matchTemplate(screen, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    th, tw = tpl.shape[:2]
    return (max_loc[0] + tw // 2, max_loc[1] + th // 2, float(max_val)), float(max_val)


def match_template(screen: np.ndarray, tpl: np.ndarray, threshold: float):
    """在 screen 中找 tpl 最佳位置。返回 (中心x, 中心y, 置信度) 或 None（窗口内坐标）。"""
    hit, val = match_template_score(screen, tpl)
    return hit if (hit is not None and val >= threshold) else None


# --------------------------------------------------------------- 窗口自适应
# 模板基准客户区：templates/*.png 全部是在这个尺寸的画面里裁出来的。
# 客户区尺寸一变（用户拖窗口 / 显示器缩放变了 / 换机器），游戏画布会按比例缩放，
# 固定 1:1 的模板匹配就会失配甚至静默指错位置。实测：
#   画布缩到 0.8×(676x1217) 时首页模板 1.0 → 0.42~0.58；放到 1.10× 时 → 0.67~0.81（已不能点）。
#   注意“窗口变窄”未必会缩放画布：游戏按高度等比、宽度裁切居中，
#   845x1521 → 813x1519 时画布只缩了 0.13%，裸匹配仍能到 0.96，但落点整体左移约 15px。
# 所以匹配前先把画面重采样回基准尺寸，命中坐标再反映射回真实客户区。
REF_SIZE: tuple[int, int] = (845, 1521)
MEASURED: tuple[int, int] = (812, 1518)   # 项目里绝大多数真帧的尺寸（常量多在此帧上量出）
CLIENT_TITLE_H = 77             # 微信小游戏顶部自绘标题栏高度（固定设备像素，不随窗口缩放）
_GEOM_HINT: dict[tuple[int, int], int] = dict()  # (W,H) -> 上次命中的候选序号（下次先用它）
_SIZE_NOTED: set[tuple[int, int]] = set()     # 已提示过的尺寸，只提示一次

# ⚠️ 2026-10-17 提速: 「缺席快判」参数（见 match_adaptive）。
#   FAST_MISS: 首选候选的最高分低于此值 → 一定不在场（真命中最差也有 0.84+）。
#   FAST_MISS_SPREAD: 只有所有候选尺寸与基准的偏差都 ≤ 此比例（窗口≈基准）时才敢快判。
FAST_MISS = 0.60
FAST_MISS_SPREAD = 0.05
FAST_MISS_MARGIN = 0.20     # 快判线还要比 threshold 低这么多（见 match_adaptive），免得低阈值调用被误杀
#   FAST_MISS_GRAY: 快判线下方这一小段是「说不准」区 —— 长细文本模板被拉伸 4% 时
#     会掉到 0.55~0.59（fr_counter 实测 0.5895），而真缺席只有 0.35~0.45。
#     落在这个带里**再验一次原生候选**（见 match_adaptive 2026-10-25 注释）；
#     更低就直接判缺席，保住快判的性能（真缺席仍是 1 次匹配 + 1 次 resize）。
FAST_MISS_GRAY = 0.12

# ⚠️ 2026-10-18 修「细比例误判」: 粗候选的**采样步长太粗** —— 候选比例只有
#   ①按宽 ②按高 ③折中这几个（相邻差 ~2%），而真比例可能落在两个候选中间。
#   实测 758x1397（用户拖过窗口）上：mh_dlg_title 在最近候选只有 **0.82** →
#   低于 0.85 阈值 → 导弹猎场闪击被误判「对话框不是本卡极难」白白放弃一轮
#   （真帧 _missile_wrong_dialog.png；同帧细扫 0.94）。
#   于是加「灰区细比例精修」：粗候选最高分卡在 GRAY_LO~阈值之间时，
#   围绕该候选的比例 ±REFINE_SPAN 按 REFINE_STEP 细扫一遍；
#   真缺席的模板最高分只有 0.3~0.5（进不了灰区）→ 常见路径耗时不变。
GRAY_LO = 0.65              # 灰区下限（低于它连精修的价值都没有）
REFINE_SPAN = 0.03          # 精修范围 ±3%（实测真比例能偏 2%）
REFINE_STEP = 0.01          # 精修步长 1%
# 每个窗口尺寸**学到一次**的真比例: (w,h) -> k（帧→模板基准的整体缩放）。
# 几何是窗口的属性、与页面无关 → 下次直接把它当首选候选（既准又快，且能继续吃缺席快判）。
_FINE_K: dict[tuple[int, int], float] = {}


def fine_k(w: int, h: int) -> float | None:
    """该窗口尺寸下已学到的真比例（无则 None）。给自检/诊断看用。"""
    return _FINE_K.get((w, h))


def map_point(x: int, y: int, src: tuple[int, int], dst: tuple[int, int]) -> tuple[int, int]:
    """把在 src 尺寸帧上标定的点换算到 dst 尺寸帧（标题栏固定不缩放）。

    全项目**唯一**的几何换算，ref_to_client / client_to_ref / croplab.scale_crops
    都走这里 —— 免得同一个公式在三处各写一遍、改一处忘一处。
        s  = (dst_h - TITLE) / (src_h - TITLE)
        x' = (x - src_w/2) * s + dst_w/2    # 按高等比 + 宽度居中（两边同时留边/裁切）
        y' = TITLE + (y - TITLE) * s
    """
    sw, sh = src
    dw, dh = dst
    s = (dh - CLIENT_TITLE_H) / max(1, sh - CLIENT_TITLE_H)
    return (round((x - sw / 2) * s + dw / 2),
            round(CLIENT_TITLE_H + (y - CLIENT_TITLE_H) * s))


def map_rect(x: int, y: int, w: int, h: int,
             src: tuple[int, int], dst: tuple[int, int]) -> tuple[int, int, int, int]:
    """矩形版的 map_point（宽高按同一 s 缩放，保证不出现 0 宽高）。"""
    s = (dst[1] - CLIENT_TITLE_H) / max(1, src[1] - CLIENT_TITLE_H)
    bx, by = map_point(x, y, src, dst)
    return bx, by, max(1, round(w * s)), max(1, round(h * s))


def scale_delta(dx: int, dy: int, src: tuple[int, int], dst: tuple[int, int]) -> tuple[int, int]:
    """在 src 帧上量的**相对偏移** → dst 帧。

    用于「模板命中 + 偏移」定位（锚点随画面自适应，偏移也得跟着缩放）:
    两帧里两个相邻点的位移只差一个 s，常量项（居中/标题栏）相消，所以只看增量。
    不缩放就是隐形 bug: 812 上量的 300px 偏移，到 601 宽只应该走 222px。
    """
    s = (dst[1] - CLIENT_TITLE_H) / max(1, src[1] - CLIENT_TITLE_H)
    return round(dx * s), round(dy * s)


def ref_to_client(x: int, y: int, w: int, h: int) -> tuple[int, int]:
    """基准坐标（845x1521 下标出来的点）-> 当前客户区坐标。

    为什么不能拿基准坐标当点击坐标：游戏画布是**按高等比 + 宽度居中裁切**渲染的，
    而顶部 77px 标题栏是固定像素、不跟着缩放 —— 窗口越小，基准坐标偏得越离谱。
    实测（真值分别由模板命中 / 颜色环圆心量出），下面三个尺寸误差都 <=1px:
        845x1521 -> (755,1296)    812x1518 -> (738,1293)    601x1143 -> (546, 977)
    """
    return map_point(x, y, REF_SIZE, (w, h))


def client_to_ref(x: int, y: int, w: int, h: int) -> tuple[int, int]:
    """当前客户区坐标 → 基准坐标（与 ref_to_client 互逆；标定常量时用）。

    用于把「在某张实帧上量出来的坐标」归一到基准尺寸：实帧是 812x1518 就用 812x1518 当 (w,h)。
    这样常量进代码前统一成基准口径，click_base/roi 再换到实时窗口 —— 在标定尺寸上往返恒等，
    换到别的窗口尺寸才算得准。
    """
    return map_point(x, y, (w, h), REF_SIZE)


def ref_rect_to_client(x: int, y: int, w: int, h: int,
                       cw: int, ch: int) -> tuple[int, int, int, int]:
    """基准矩形 -> 当前客户区矩形（供像素判态/区域裁剪用），宽高按同一 s 缩放。"""
    return map_rect(x, y, w, h, REF_SIZE, (cw, ch))


def measured_rect(x: int, y: int, w: int, h: int,
                  frame: tuple[int, int]) -> tuple[int, int, int, int]:
    """在 frame 这张实帧上量出的矩形 (x,y,w,h) -> **基准矩形**。

    矩形在全项目只有**一种口径**: `(x, y, 宽, 高)`、基准空间、用 `sc.roi(*r)` 消费。
    以前允许「四角点 (x0,y0,x1,y1)」并存，消费端写 `sc.roi(x0,y0,x1-x0,y1-y0)` ——
    两种写法混用时会算出负数宽高、ROI 静默变空（friend_stamina / star_supply 都踩过）。
    把「取宽高」这一步收进这里，调用点就再也没有手算的机会。
    """
    return map_rect(x, y, w, h, frame, REF_SIZE)


def _resize_candidates(w: int, h: int) -> list[tuple[int, int]]:
    """把当前画面重采样回基准坐标系的候选尺寸（去重；identity 优先）。"""
    rw, rh = REF_SIZE
    if (w, h) == (rw, rh):
        return [(w, h)]
    cands = [(rw, rh)]                                       # ①拉伸铺满
    for s in (rw / w, rh / h):                               # ②③等比缩放(留边)
        cands.append((round(w * s), round(h * s)))
    k = (rw / w + rh / h) / 2                                # ④两者折中
    cands.append((round(w * k), round(h * k)))
    cands.append((w, h))                                     # ⑤原像素不缩放：微信广告「已获得奖励/关闭」
                                                             #   等原生浮层按固定像素渲染，不随游戏画布缩放
    out: list[tuple[int, int]] = []
    for c in cands:
        if c[0] < 32 or c[1] < 32 or c in out:
            continue
        out.append(c)
    return out


_SCALE_CACHE: tuple | None = None      # (img, cw, ch, canvas) —— 见 _scaled_canvas


def _scaled_canvas(img: np.ndarray, cw: int, ch: int, w: int, h: int) -> np.ndarray:
    """整帧重采样结果**单槽缓存**（同一帧 + 同一候选尺寸只算一次）。

    ⚠️ 2026-10-15 性能（用户反馈「没有 loading，为什么每步还要等这么久」）：
       match_adaptive 对**每个候选尺寸**都要 resize 整帧（`_resize_candidates` 有 4~5 个），
       而未命中时要**遍历全部候选** —— 于是同一帧上连续查 N 个模板
       = N × 4~5 次「整帧 resize + 全图匹配」。实测 goto_home 一轮 21 次查询 = **29s**
       （日志里两次「返回」间隔 12~14s 就是这个）。
       同一帧 + 同一目标尺寸的结果是确定的 → 缓存最近一帧的缩放结果，
       命中缓存即可省掉绝大部分 resize 开销。

    ⚠️ 2026-10-18 修 key：**存数组对象本身，不存 id()**。
       旧的 `id(img)` 有两个洞: ① 调用方**原地改写**这一帧（find_all 涂黑做 NMS）后
       id/shape 都不变 → 缓存照旧返回改之前的图，NMS 完全失效（实测同一命中被返回 4 次，
       另外两张同款卡的按键一个都找不到）；② 数组释放后 id 会被新数组复用 → 可能拿到**上一帧**
       的缩放图（静默指错位置）。改成「是同一次取帧的那个对象」既不误命中、也不怕 id 复用。
    """
    global _SCALE_CACHE
    c = _SCALE_CACHE
    if c is not None and c[0] is img and c[1] == cw and c[2] == ch:
        return c[3]
    canvas = cv2.resize(
        img, (cw, ch),
        interpolation=cv2.INTER_AREA if cw < w else cv2.INTER_LINEAR)
    _SCALE_CACHE = (img, cw, ch, canvas)
    return canvas


def invalidate_scale_cache() -> None:
    """帧被**原地改写**后必须调用（缓存只认「还是同一个数组对象」，改内容它看不出来）。

    目前只有 kit.Screen.find_all 会改写帧（涂黑做 NMS）。
    """
    global _SCALE_CACHE
    _SCALE_CACHE = None

# ⭐ 2026-12-10 匹配提速（用户: 每个步骤等太久，自动跑两小时、手打一小时就够）:
#   cv2.matchTemplate 在 841x1507 **三通道** 上实测 ~140ms/次；同样内容转灰度只要 ~30ms。
#   一次 look 要跑 30~60 次匹配（缺席模板 × 变体 × 候选尺寸）→ 单拍 4~8s，日志里
#   「点击入口 → 第一拍 t=」隔 19~22s 全是这个。灰度分数与彩色分数实测差 ≤0.02。
GRAY_SKIP_MARGIN = 0.30     # 灰度分比阈值低这么多 → 直接判缺席，不做彩色复核
#   ⚠ 不能取小值: 颜色才是判据的模板（药丸底色区分皮肤等）灰度分会明显低于彩色
#     （实测 ad_close 某皮肤 彩色 0.90 / 灰度 0.70）→ 0.08 会把它误判缺席，
#     扫荡卡自检当场变成「模板失配 → 盲点」(2026-12-10)。取 0.30 仍能挡住真缺席
#     （真缺席灰度只有 0.3~0.5），只是把「像不像」交由随后的**局部彩色复核**判定。
GRAY_VERIFY_PAD = 8         # 彩色复核的局部窗口外扩像素
GRAY_PEAKS = 8              # 灰度前 K 个峰都做彩色复核（不能只看 top1）
#   ⚠ 为什么是 K 个峰而不是 top1: 彩色分才是判据，灰度峰只当「候选位置」。真实位置
#     常常是灰度第 2~8 个峰（同类按钮/重复结构到处都有），只验 top1 会把它们漏掉；
#     而逐峰复核一个才 ~2ms，比回整图彩色（140ms）便宜两个数量级。
GRAY_PEAK_SEP = 10          # 峰间抑制半径（像素），避免 8 个峰挤在同一处

_GRAY_OF: tuple | None = None       # (canvas, gray) 单槽缓存

def _gray_of(canvas: np.ndarray) -> np.ndarray:
    """整帧/候选画布的灰度图单槽缓存（同一画布对象只转一次）。"""
    global _GRAY_OF
    c = _GRAY_OF
    if c is not None and c[0] is canvas:
        return c[1]
    g = cv2.cvtColor(canvas, cv2.COLOR_BGR2GRAY) if canvas.ndim == 3 else canvas
    _GRAY_OF = (canvas, g)
    return g

def _color_hit_at(canvas: np.ndarray, tpl: np.ndarray, hit, pad: int = GRAY_VERIFY_PAD):
    """在灰度命中的**局部窗口**里找彩色最优（几毫秒，不必重扫整图）。

    ⚠ 返回的是**彩色 argmax 的坐标**（不是灰度那个点）: 灰度的峰与彩色差几像素很常见，
      而 stamnum 拿 stamina_entry 的命中点算 ROI —— 差 3px 就能把数字切歪读成别的数
      （2026-12-10 实测:_cs_panel 165 → 229）。坐标必须保持彩色口径。
    """
    th, tw = tpl.shape[:2]
    x, y = hit[0] - tw // 2, hit[1] - th // 2
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1 = min(canvas.shape[1], x + tw + pad)
    y1 = min(canvas.shape[0], y + th + pad)
    sub = canvas[y0:y1, x0:x1]
    if sub.shape[0] < th or sub.shape[1] < tw:
        return None, -1.0
    res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
    _, mx, _, loc = cv2.minMaxLoc(res)
    return (x0 + loc[0] + tw // 2, y0 + loc[1] + th // 2, float(mx)), float(mx)

def _gray_peaks(res: np.ndarray, k: int = GRAY_PEAKS, sep: int = GRAY_PEAK_SEP):
    """灰度匹配结果里取前 k 个局部峰（互相抑制 sep 像素），交给彩色逐峰复核。"""
    if k <= 1:
        _, v, _, loc = cv2.minMaxLoc(res)
        return [(loc[0], loc[1], float(v))]
    work = res.copy()
    out = []
    for _ in range(k):
        _, v, _, loc = cv2.minMaxLoc(work)
        if v <= -0.999999:
            break
        out.append((loc[0], loc[1], float(v)))
        x0, x1 = max(0, loc[0] - sep), min(work.shape[1], loc[0] + sep + 1)
        y0, y1 = max(0, loc[1] - sep), min(work.shape[0], loc[1] + sep + 1)
        work[y0:y1, x0:x1] = -1.0
    return out

def _match_score(canvas: np.ndarray, tpl: np.ndarray, threshold: float | None = None,
                 pre=None, full_color: bool = True):
    """候选画布上找一次模板：**灰度优先 + 近阈值彩色复核**（见 GRAY_SKIP_MARGIN 注释）。

    * pre 非 None（字形二值化路径）→ 原样走预处理后的彩色/单通道匹配；
    * 灰度分 < 阈值 - 0.08 → 判缺席（绝大多数缺席模板走这条，省掉整图彩色匹配）；
    * 否则先在命中点做局部彩色复核：通过即命中；不通过再回到整图彩色匹配，
      与改之前的行为完全一致 —— 颜色才是判据的模板不会被灰度误杀。
    返回 (画布坐标命中点(含分数) | None, 分数, 是否做过彩色复核)。
    """
    if pre is not None:
        h, v = match_template_score(*(pre(canvas, tpl)))
        return h, v, False
    # 阈值 ≤0 = 诊断口径（裁剪工具/探针要「最像的是哪儿」）→ 必须给**彩色全局最优**，
    #   不能给灰度最优（两者位置可能不同，会把裁剪点带偏）。
    if threshold is None or threshold <= 1e-9:
        h, v = match_template_score(canvas, tpl)
        return h, v, False
    th, tw = tpl.shape[:2]
    if th > canvas.shape[0] or tw > canvas.shape[1]:
        return None, -1.0, False
    g = _gray_of(canvas)
    # 模板很小（几十×几十），现转灰度 ~0.05ms；**不要**用 _gray_of（单槽缓存会被画布顶掉，
    # 反而每次重转整帧）
    gt = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY) if tpl.ndim == 3 else tpl
    res = cv2.matchTemplate(g, gt, cv2.TM_CCOEFF_NORMED)
    _, gmax, _, gloc = cv2.minMaxLoc(res)
    hit = (gloc[0] + tw // 2, gloc[1] + th // 2, float(gmax))
    if threshold is None or gmax < threshold - GRAY_SKIP_MARGIN:
        return hit, float(gmax), False
    # 逐峰彩色复核: 前 K 个灰度峰各做一次局部彩色匹配，取彩色最优的那个点。
    #   （只验 top1 会在「真位置是第 2~8 个峰」时漏命中，如 claim_btn 在无尽结算帧上）
    best_hit, best_cs = None, -1.0
    for px, py, gv in _gray_peaks(res):
        chit, cs = _color_hit_at(canvas, tpl, (px + tw // 2, py + th // 2, gv))
        if cs > best_cs:
            best_hit, best_cs = chit, float(cs)
    if best_hit is None:
        return hit, float(gmax), True
    if best_cs >= threshold - 0.02:
        return best_hit, best_cs, True
    # 局部彩色也明显不像（差 >0.10）→ 判缺席；只有「说不准」才回到整图彩色匹配。
    #   这一步很关键: 缺席模板的灰度分常落在 0.6~0.75（如 ad_close_v4/v7 在首页 0.61/0.72），
    #   若一律复查整图就白花 140ms —— 它们局部彩色只有 0.6x，离阈值还差一大截。
    if best_cs < threshold - 0.10:
        return best_hit, best_cs, True
    # full_color=False: 调用方是「多候选/多比例扫描」的探测轮（不是最终判定），
    #   整图彩色（140ms）要留给首选候选 —— 次选候选只差 1~2% 尺度，峰值复核已覆盖。
    if not full_color:
        return best_hit, best_cs, True
    h, v = match_template_score(canvas, tpl)
    return h, v, True


def match_adaptive(img: np.ndarray, tpl: np.ndarray, threshold: float,
                   pre=None, roi_y: tuple[int, int] | None = None):
    """窗口尺寸≠基准时多候选重采样取最高分，坐标自动映射回真实客户区。

    尺寸一致时走原路径，零额外开销。
    pre: 可选 (canvas, tpl) -> (canvas', tpl') 预处理钩子，在每个重采样候选上
    于匹配前调用（字形二值化等「必须先重采样再处理」的匹配走这里）。
    """
    h, w = img.shape[:2]
    cands = _resize_candidates(w, h)
    if len(cands) == 1 and cands[0] == (w, h):   # 尺寸就是基准尺寸，零重采样
        #   ⚠ 2026-12-10: 这里也走 _match_score（灰度优先）。原先是 match_template 彩色直配，
        #   于是「窗口正好等于基准尺寸」这台机器上完全吃不到提速 —— 现在统一。
        y_off = 0
        sub = img
        if roi_y is not None:
            y_off = int(roi_y[0] * img.shape[0] / REF_SIZE[1])
            sub = img[y_off:int(roi_y[1] * img.shape[0] / REF_SIZE[1])]
        hit, score, _v = _match_score(sub, tpl, threshold, pre)
        if hit is None or score < threshold:
            return None
        return (hit[0], hit[1] + y_off, hit[2])
    # 学过这个窗口尺寸的真比例 → 它当首选候选（几何是窗口的属性，与页面无关；
    # 同时让下面的缺席快判也继续有效）
    fk = _FINE_K.get((w, h))
    if fk is not None and (round(w * fk), round(h * fk)) not in cands:
        cands.insert(0, (round(w * fk), round(h * fk)))
    order = list(range(len(cands)))
    hint = _GEOM_HINT.get((w, h))
    if hint is not None and hint < len(order):   # 上次成功的假设优先，命中即省下其他候选
        order.remove(hint)
        order.insert(0, hint)
    # ⚠️ 2026-10-17 提速（用户: 把每个 ≥3s 的步骤压到 3s 以下）：**缺席快判**。
    #   实跑日志里绝大多数「点击 → 下一步」的间隔是 3~4s，量到根因是判层调用
    #   （如 guild_donate.state()）一次要查 8 个模板，而**缺席**的模板每个都要把
    #   4~5 个候选尺寸全试一遍（实测单模板 0.4s，命中只要 0.08s）→ 一次 state() 2.6s。
    #   真帧实测：缺席模板在基准尺寸附近各候选上的最高分只有 0.35~0.45，而真命中
    #   即便落在次优候选上也有 0.84+（如 gd_title 0.843 / claim_btn 0.863）——
    #   中间隔着一整个 0.6 的鸿沟。于是：**先用首选候选探一次分数，远低于阈值就
    #   直接判缺席**，不再白试其余候选。
    #   安全闸（两道）:
    #     ① 只有「所有候选尺寸彼此只差 ~1~2%（窗口≈基准尺寸）」时才敢这么做。
    #        窗口明显偏小时各候选相差可达 30%，真命中落在错候选上会掉到 0.4 → 会误判，
    #        那种情况保持原样（遍历全部候选）。
    #     ② **带 pre 钩子的匹配（广告白字二值化）不走快判** —— 细字形对缩放的敏感度
    #        高得多，且广告关不掉的代价很大（会把后面所有用例连坐）→ 宁可多花 0.3s。
    fast_miss = pre is None and len(cands) > 1 and all(
        abs(cw - REF_SIZE[0]) <= REF_SIZE[0] * FAST_MISS_SPREAD
        and abs(ch - REF_SIZE[1]) <= REF_SIZE[1] * FAST_MISS_SPREAD
        for cw, ch in cands)
    #   ③ 快判线同时受阈值约束: min(FAST_MISS, threshold-MARGIN)。
    #      生产阈值都是 0.80~0.93 → 0.60；而诊断类调用（crop 工具拿 0.3/0.5 取“最像的是哪张”）
    #      会把线降到 0.10/0.30，基本不会触发，结果与改前一致。
    fast_line = min(FAST_MISS, threshold - FAST_MISS_MARGIN)
    best = None                 # 过阈值的最好命中
    best_i = 0
    top = None                  # **不过阈值**的最高分（灰区精修的依据，见 GRAY_LO）
    top_i = 0
    only_native = False         # 快判后只再试「原像素不缩放」候选（见下面 2026-10-25 注释）
    tried_native = False        # 原生候选是否已试过（提前收工的安全闸，见下）
    for k, i in enumerate(order):
        cw, ch = cands[i]
        native = (cw, ch) == (w, h)
        tried_native = tried_native or native
        if only_native and not native:
            continue
        canvas = img if (cw, ch) == (w, h) else _scaled_canvas(img, cw, ch, w, h)
        # ROI（基准坐标的 y 带）: 只搜该带，命中点再补回偏移。给位置固定的浮层按钮用，
        #   841x1507 全图 → 顶部 320px 只占 21% 像素，单次匹配 ~30ms → ~6ms。
        y_off = 0
        sub = canvas
        if roi_y is not None:
            y_off = int(roi_y[0] * canvas.shape[0] / REF_SIZE[1])
            y1 = int(roi_y[1] * canvas.shape[0] / REF_SIZE[1])
            sub = canvas[y_off:y1]
        # 整图彩色兜底只给首选候选（k==0）: 5 个候选 × 140ms 是「像但不在场」模板
        #   （claim_btn 在无尽结算帧 0.78 / 阈值 0.86）最大的浪费点，实测单模板 4.8s。
        hit, score, verified = _match_score(sub, tpl, threshold, pre, full_color=(k == 0))
        if hit is not None:
            hit = (hit[0], hit[1] + y_off, hit[2])
        if hit is None:          # 模板比该候选还大 → 试下一个候选（尺寸不同，可能放得下）
            continue
        sx, sy = w / cw, h / ch
        got = (round(hit[0] * sx), round(hit[1] * sy), score)   # 反映射回客户区
        if top is None or got[2] > top[2]:
            top, top_i = got, i
        if score < threshold:
            # ⭐ 2026-12-10: 彩色复核已明确判否（差 >0.12）→ 其余候选只差 1~2% 尺度，
            #   不可能把它救回来，直接收工（缺席模板的大头耗时在这里）。
            #   ⚠ 必须等**原生候选也试过**才敢收工: 窗口与基准差 3% 时，拉伸候选只有
            #     0.71 而原生候选 1.00（guild_boss gb_notice 实测）—— 0.12 的鸿沟在
            #     原尺寸上完全能跨过。2026-12-10 第一版没加这道闸，当场把公示期判成 UNKNOWN。
            if k == 0 and fast_miss and verified and score < threshold - 0.12 and tried_native:
                return None
            if k == 0 and fast_miss and score >= fast_line and score < threshold - 0.12:
                # 灰分高于快判线、但离阈值仍差 >0.12 → 只再验**原生候选**（薄文字被拉伸
                #   4% 时真命中会掉到 0.55~0.6、原生候选 0.95+，见下面 2026-10-25 注释）；
                #   其余缩放候选只差 1~2%，救不回来，不再白扫（2026-12-10 提速）。
                only_native = True
            if k == 0 and fast_miss and score < fast_line:
                # ⚠ 2026-10-25 修（friend_stamina 好友页判层失败的真根因）:
                #   快判原本直接 return None。实测窗口 809x1516 时，长细文本页标
                #   fr_counter 在首选拉伸候选 (845,1521) 上只有 **0.5895**（< 快判线 0.60），
                #   而它在**原生候选 (809,1516) 上是 0.958** —— 差 0.01 就被判成"缺席"，
                #   整页认不出 → 用例 zero-click 中止。细字形（页标/计数栏）对 4% 拉伸
                #   极其敏感，而"真缺席"的模板连原生候选也只有 0.35~0.45。
                #   修法: 快判不立刻 return，**再验一次原生候选**（无需 resize，
                #   成本只有一次全图匹配 ≈0.05~0.1s），过了就正常命中。
                #   为了不吃掉快判的性能，只有分数落在「说不准带」
                #   [fast_line-FAST_MISS_GRAY, fast_line) 才多花这一下。
                if score >= fast_line - FAST_MISS_GRAY:
                    only_native = True
                else:
                    return None
            continue
        if best is None or got[2] > best[2]:
            best, best_i = got, i
        # ⚠️ 2026-10-15 性能（用户反馈「没有 loading，为什么每步还要等这么久」）：
        #   旧条件是 `>= max(0.97, threshold+0.07)` —— 而实测命中分常年在
        #   **0.90~0.97**（颜色模板随皮肤漂移），于是**永远不提前结束**，
        #   每个模板都要遍历全部 4~5 个候选尺寸 → 单模板 ~0.2s，goto_home 一轮十几秒。
        #   改成「**命中即停**」：只要能过 threshold 就已经算找到（threshold 本身留了余量，
        #   TEMPLATE_MIN 另有专项下限），分数高低只影响置信**不影响坐标**，继续试探只会
        #   在更低的候选上重复做无用功。
        #   threshold≤0 是诊断口径（裁剪/探针要**全局最优**）: 不能「首个候选即停」，
        #   否则拿到的位置取决于候选顺序（_GEOM_HINT 被别的模板带偏就会指错，2026-12-10）。
        if threshold > 1e-9 and best[2] >= threshold + 0.02:
            break
    if best is None:
        # 灰区（粗候选差一点点就够，如 0.82 < 0.85）→ 细比例再扫一遍（见 GRAY_LO 注释）。
        # ⚠ 窗口 == 基准时不精修: 那时候选就是原尺寸，尺度误差恒为 0，分数已是真值 ——
        #   再对帧做缩放只会把「本来就不在场」的模板救成假阳性（基准路径行为保持不变）。
        # 真缺席的模板最高分只有 0.3~0.5，进不了灰区 → 常见路径耗时不受影响。
        #   精修门槛随阈值走（2026-12-10）: 距阈值 >0.10 的分数靠 ±3% 尺度救不回来
        #   （实测 0.82→0.94 的那类只差 0.03），白扫 6 个候选 ≈0.2s。
        #   2026-12-10 再收: 距阈值 >0.06 就不精修（实测灰区案例只差 0.03；0.78 vs 0.86
        #   这种「像但不在场」的模板白扫 6~12 个比例，单次 0.3~1s）。
        if top is None or top[2] < max(GRAY_LO, threshold - 0.06) or (w, h) == REF_SIZE:
            return None
        best, best_i = _refine_scale(img, tpl, threshold, (top, top_i), cands, w, h, pre)
        if best is None:
            return None
    _GEOM_HINT[(w, h)] = best_i
    if (w, h) not in _SIZE_NOTED:
        _SIZE_NOTED.add((w, h))
        print(f"[窗口自适应] 客户区 {w}x{h} ≠ 模板基准 {REF_SIZE[0]}x{REF_SIZE[1]}，"
              f"按 {cands[best_i]} 归一后匹配（命中坐标已反映射）", file=sys.stderr)
    return best


def _refine_scale(img: np.ndarray, tpl: np.ndarray, threshold: float, top, cands,
                  w: int, h: int, pre=None):
    """灰区细比例精修：围绕「差一点」那个候选的比例，两侧由近及远细扫。

    为什么需要（2026-10-18）：粗候选只有「按宽/按高/折中」三档整比例，相邻差 ~2%，
    而用户拖过窗口后的真比例可能正落在两档之间 —— 实测 758x1397 上
    mh_dlg_title 在最近候选 **0.82**（阈值 0.85）→ 导弹猎场闪击被误判「对话框不是
    本卡极难」而白丢一轮；同帧按真比例细扫是 **0.94**。

    top = (命中, 该命中的候选序号)；返回 (命中, 候选序号)。
    精修出的真比例记进 _FINE_K：同一窗口尺寸的下一次查询直接把它当首选候选。
    """
    got, i = top
    k0 = cands[i][0] / w                      # 该候选的整体缩放比
    n = max(1, round(REFINE_SPAN / REFINE_STEP))
    deltas = [d for j in range(1, n + 1) for d in (j * REFINE_STEP, -j * REFINE_STEP)]
    best = None
    fine_k = None
    for d in deltas:
        k = k0 * (1 + d)
        cw, ch = round(w * k), round(h * k)
        if cw < 32 or ch < 32 or (cw, ch) in cands:
            continue
        canvas = _scaled_canvas(img, cw, ch, w, h)
        hit, score, _verified = _match_score(canvas, tpl, threshold, pre, full_color=False)
        if hit is None or score < threshold:
            continue
        sx, sy = w / cw, h / ch
        cand = (round(hit[0] * sx), round(hit[1] * sy), float(score))
        if best is None or cand[2] > best[2]:
            best, fine_k = cand, k
        if cand[2] >= threshold + 0.02:       # 已足够可信（threshold 另有专项下限）→ 收工
            break
    if best is None:
        return None, i
    _FINE_K[(w, h)] = fine_k                   # 学到了: 这个窗口的真比例
    return best, i


def best_scale_score(img: np.ndarray, tpl: np.ndarray, pre=None) -> tuple[float, tuple[int, int] | None]:
    """全候选里的**最高分**（不计阈值），返回 (分, 取到分的候选尺寸)。

    供闸门余量审计/诊断用。⛔ 别用 `match_adaptive(img, tpl, 0.0, pre=…)` 代替:
    它「命中即停」(threshold+0.02 太低 → 第一个候选就停)，拿到的是**首个候选**的分，
    不是最高分 —— 2026-10-18 前的 TEXT_MATCH 余量审计就是这么被误导的:
    818x1507 帧上量到 0.821（首候选），真值（全候选最高）是 **0.914**，
    于是把本来余量充足的 0.86 闸门报成「调穿」。

    ⚠ 只看粗候选（不含精修/已学真比例）—— 审计要的是**确定性**，
      与 2026-10-13 的标定口径一致；精修带来的误判风险由 `match_adaptive`
      的实测行为（审计里直接跑生产调用）兜底。
    """
    h, w = img.shape[:2]
    best, pos = 0.0, None
    for (cw, ch) in _resize_candidates(w, h):
        canvas = img if (cw, ch) == (w, h) else _scaled_canvas(img, cw, ch, w, h)
        c, t = pre(canvas, tpl) if pre else (canvas, tpl)
        hit, score = match_template_score(c, t)
        if hit is not None and score > best:
            best, pos = float(score), (cw, ch)
    return best, pos


# 「金色字形」判据（2026-10-27）—— 只有极少数判据要求**读特定字形**，典型：
#   hyper_125   : 抗性面板必须显示「超限 125%」（现降级为**诊断用**，不再拦出击）
#   hyper_closed: 详情页排行下必须出现「挑战已截止」（**现役出击前提**，用户 10-27 口径）
# 为什么不能靠整块颜色模板:
#   药丸底/描边占了绝大多数像素，125% 与 106% 整块匹配只差 **0.02** 分
#   （0.945 vs 0.921）→ 阈值无从下手，实跑就是这么一天 24 场全判否的。
#   → 同 _bin_glyph 的思路: 把**金色/白色字形**抠成二值图再匹配，底纹不参与打分。
# 值是 (闸门, y 带): y 带是**参考尺度(845x1521)坐标**，只保留那一行字形。
# ⚠ y 带是必需的，不是保险: 抗性面板「普通 xx%」在上一行，而且**多数时候与超限
#   行同值**(125%/125%、106%/106%) —— 数字字形完全一样，只有 y 带能把两行分开。
#   实测: 把超限行涂黑、只剩「普通 125%」→ 0.445（远低于闸门）。
GLYPH_MATCH: dict[str, tuple[float, tuple[int, int]]] = {
    "hyper_125": (0.80, (612, 700)),
    # 「挑战已截止」= 排行榜底部红金字（详情页左侧面板下沿，y≈620 一行）
    # 正验(7 张实跑真帧) 0.817~1.000 / 全库 fixture 反验最高 0.634 → 闸门 0.75
    "hyper_closed": (0.75, (595, 655)),
}


def _bin_gold(canvas: np.ndarray, band: tuple[int, int] | None = None) -> np.ndarray:
    """金色/白色字形二值化（GLYPH_MATCH 的 pre 钩子主体）。

    金色字（R>195 G>170 B<140）与白色字（RGB 全 >200）都算字形，橙色药丸底
    （R≈230 G≈120 B≈30）被排除；2x2 膨胀补抗锯齿缺口（实测正负余量最均衡）。
    band 给定时只保留该 y 带（按画布高度等比换算），其余涂黑。
    """
    # ⚠ 2026-12-10 提速: 只处理 y 带内的行（带宽 ~40~90px，instead of 整帧 1500 行），
    #   并返回**单通道**掩膜（旧实现转回 BGR，matchTemplate 白花 2/3 时间）。
    #   带外的行本来就是 0（TM_CCOEFF_NORMED 只看模板窗口内）→ 结果与旧实现一致。
    m = np.zeros(canvas.shape[:2], np.uint8)
    if band is not None:
        k = canvas.shape[0] / REF_SIZE[1]
        y0, y1 = max(0, int(band[0] * k)), min(canvas.shape[0], int(band[1] * k))
    else:
        y0, y1 = 0, canvas.shape[0]
    if y1 <= y0:
        return m
    b, g, r = cv2.split(canvas[y0:y1].astype(np.int16))
    m[y0:y1] = cv2.dilate((((r > 195) & (g > 170) & (b < 140))
                           | ((r > 200) & (g > 200) & (b > 200))).astype(np.uint8),
                          np.ones((2, 2), np.uint8)) * 255
    return m


def _gold_pre(band: tuple[int, int]):
    """GLYPH_MATCH 的 pre 钩子：画布带 y 带，模板不带（模板本身就是紧裁字形）。"""
    def pre(canvas: np.ndarray, tpl: np.ndarray):
        return _bin_gold(canvas, band), _bin_gold(tpl)
    return pre


_GLYPH_PRE = {n: _gold_pre(band) for n, (_th, band) in GLYPH_MATCH.items()}


# 位置固定的浮层模板 → 只搜这根 y 带（基准坐标）。收益见 match_adaptive 的 roi_y 注释。
#   ⚠ 只放「一定在顶部条」的: 微信广告浮层的「关闭 / 已获得奖励」实测 y≈100~170，
#     固定位兜底 ad_close_pos 的 y=131。取 520 是给换皮/异形浮层留足余量
#     （离线合成帧把药丸贴在 y=300，320 会把药丸切一半 → 自检当场失配，2026-12-10）。
#     其它模板（领取/跳过卡/业务页标）位置不固定，**不要**加进来。
TEMPLATE_ROI = {
    "ad_close": (0, 520),
    "ad_rewarded": (0, 520),
}

# 部分模板强制最低分：广告「已获得奖励」在广告还在播时会被「N秒后可获得奖励」蹭到 0.87
TEMPLATE_MIN = {
    "ad_rewarded": 0.93,   # 到账 0.97~1.00 / 播放中 0.87，必须分得开
}

# ---------------------------------------------------------------- 文字字形识别
# 微信广告浮层每个广告皮肤都换底色/背景，颜色模板得分漂移 —— 2026-10-13 当日皮肤
# ad_rewarded_v3 只剩 0.91~0.92，被上面 0.93 闸死 → 广告永远关不掉（当天的
# 十几张 *_unknown 留证帧全是这一种病根）。而浮层上的**白色文字**（「关闭」「已
# 获得奖励」）跨皮肤不变，变的只是药丸底色和透出的背景 → 二值化后匹配即免疫换肤。
# 安全属性在文字层依然成立: 播放中「关闭」二字已经在了（左侧带倒计时数字），
# 但左药丸没有「已获得奖励」→ 闸门照样拦住（校准见 tools/selftest/ad_text_selftest.py）:
#   到账帧 ≥0.908 / 播放帧 ≤0.828（关闭）、≤0.802（已获得奖励，"N秒后可获得奖励"蹭分）。
TEXT_MATCH = {
    "ad_close": 0.86,
    "ad_rewarded": 0.86,
}
_TXT_Y_MAX = 300     # 浮层药丸只出现在顶部条（基准坐标 y≈100~170），其余涂黑防误配


def _bin_glyph(canvas: np.ndarray, tpl: np.ndarray):
    """白色字形二值化（match_adaptive 的 pre 钩子）。

    阈值 200 + 3x3 膨胀：留抗锯齿余量，把笔画填实（校准扫描结论 th=200/dilate，
    正负余量两侧最均衡）。画布 y>_TXT_Y_MAX 涂黑 —— 广告浮层之外游戏自己的
    「关闭」文字按钮不该参与匹配。

    ⚠ 2026-12-10 提速: 只对顶部条做二值化/膨胀（其余本来就是 0），并返回**单通道**
      掩膜（旧实现转回 BGR 三通道 → 每次 matchTemplate 多花 2/3 时间）。
      结果与旧实现逐像素一致（TM_CCOEFF_NORMED 只看模板窗口内，窗外恒为 0）。
    """
    k = np.ones((3, 3), np.uint8)
    y1 = min(canvas.shape[0], _TXT_Y_MAX)
    g = cv2.cvtColor(canvas[:y1], cv2.COLOR_BGR2GRAY) if canvas.ndim == 3 else canvas[:y1]
    m = np.zeros(canvas.shape[:2], np.uint8)
    m[:y1] = cv2.dilate((g >= 200).astype(np.uint8), k) * 255
    gt = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY) if tpl.ndim == 3 else tpl
    tm = cv2.dilate((gt >= 200).astype(np.uint8), k) * 255
    return m, tm


def find_on_frame(img: np.ndarray, name: str, threshold: float):
    """在一帧上找 name（Screen.look 与 find_in_game 的共用入口）。

    颜色变体取最高分；TEXT_MATCH 里的名字再走白色字形路径，**文字命中优先**
    （换肤免疫的通用路径），颜色变体兜底非文字皮肤（如 ✕ 图标）。
    GLYPH_MATCH 里的名字**只走金色字形路径**（不跑颜色路径）: 那两个判据
    本质是「读数字」，颜色路径的阈值会变成第二道闸，实测反而会放过数值不对的帧。
    """
    glyph = GLYPH_MATCH.get(name)
    if glyph is not None:
        for t in _template_variants(name):
            hit = match_adaptive(img, t, glyph[0], pre=_GLYPH_PRE[name])
            if hit is not None:
                return hit
        return None
    threshold = max(threshold, TEMPLATE_MIN.get(name, 0.0))
    best = None
    rroi = TEMPLATE_ROI.get(name)
    # ⭐ 2026-12-10 提速: 同一皮肤下「上次命中的变体」优先试（换肤后其余变体照样兜底）。
    #   命中帧从 7 个变体 × 30ms 降到 1 个；缺席帧顺序不变，行为不变。
    tpls = _template_variants(name)
    k0 = _TPL_LAST_HIT.get(name, 0) % len(tpls)
    for idx in [k0] + [i for i in range(len(tpls)) if i != k0]:
        tpl = tpls[idx]
        hit = match_adaptive(img, tpl, threshold, roi_y=rroi)
        if hit is not None and (best is None or hit[2] > best[2]):
            best = hit
            _TPL_LAST_HIT[name] = idx
            # ⚠ 不要「首个高置信变体即停」: 不同变体的裁切边界不同，返回的**坐标**会差几像素，
            #   而 stamnum 用 stamina_entry 的命中点算 ROI（几像素就把数字切歪 → 读成别的数）。
            #   保持「取所有变体里的最高分」，与改之前一致。
    gate = TEXT_MATCH.get(name)
    #   颜色路径已经高置信命中时也不必再跑字形路径（4 个变体 ≈ 0.5s）
    if gate is not None and (best is None or best[2] < threshold + 0.03):
        for t in _txt_variants(name):
            hit = match_adaptive(img, t, gate, pre=_bin_glyph, roi_y=rroi)
            if hit is not None:
                return hit
    return best


def glyph_best_score(img: np.ndarray, name: str) -> float | None:
    """GLYPH_MATCH 判据的**最高分**(不计阈值)，供用例判否时打日志定位。

    模板坏了/换皮了，只有分能看出来（旧版 hyper_125 烂了一个多月，
    日志里只写「非 125%」→ 被误归因成「规则错」两次）。
    """
    if name not in GLYPH_MATCH:
        return None
    best = 0.0
    for t in _template_variants(name):
        s, _ = best_scale_score(img, t, pre=_GLYPH_PRE[name])
        best = max(best, s)
    return best or None


_TXT_CACHE: dict[str, list[np.ndarray]] = {}

def _txt_variants(name: str):
    """白色字形模板的多个变体：<name>_txt.png, <name>_txt_v2.png, ...（首个命中即返回）。

    ⭐ 2026-10-26「众安」皮肤（真帧 fixtures/_ad_zhongan_endcard.png）: 同一句
      「已获得奖励 / 关闭」的字重明显更粗、带黑色描边，旧字形模板在这张到账帧上只剩
      **0.807 / 0.811**（< 0.86 闸门）→ ad_flow 认不出广告层 → 8s 后判「广告层已消失」
      → 免费扫荡卡误报「次数用尽」（logs/sweep_20261026-124944.log）。
      换肤换的是字形的**渲染**、不是文字本身 → 与颜色变体同一思路: 多份字形变体任一命中。
    ⚠ 顺序有意义: 先试基准字形（绝大多数皮肤命中它，代价最低），基准漏检时才多花一次
      全图匹配去试变体；变体的负样本余量见 tools/selftest/ad_text_selftest.py。
    """
    from .cfg import TEMPLATE_PATH

    cached = _TXT_CACHE.get(name)
    if cached is not None:
        return list(cached)
    out = []
    for suffix in ("_txt", "_txt_v2", "_txt_v3", "_txt_v4"):
        p = TEMPLATE_PATH(name + suffix)
        t = cv2.imread(str(p)) if p.is_file() else None
        if t is not None:
            out.append(t)
    _TXT_CACHE[name] = out
    return list(out)


# 模板图内存缓存（2026-12-10 提速）: _template_variants 每次查询都要 cv2.imread 7 个候选文件
#   （实测 ~10ms/次），一次 look 4~8 个模板 → 每拍白花 40~80ms。模板在进程内不会变，
#   直接缓存；裁剪工具是独立进程，不受影响。
_TPL_CACHE: dict[str, list[np.ndarray]] = {}
# name -> 上次命中的变体序号（命中即优先试它）
_TPL_LAST_HIT: dict[str, int] = {}

def _template_variants(name: str):
    """同名模板的多个变体：<name>.png, <name>_v2.png, ...

    有的元素会换皮（典型：微信广告的「已获得奖励 / 关闭」不同广告样式不同），
    保留旧版当兼容、新版加变体，任一命中即可。
    """
    from .cfg import TEMPLATE_PATH

    cached = _TPL_CACHE.get(name)
    if cached is not None:
        return list(cached)
    out, missing = [], False
    # ⚠ 2026-11-04 加 _v5: 「试玩已结束」橙底皮肤（tools/crop/crop_adtryplay.py）。
    # ⚠ 2026-11-05 加 _v6: 「奔奔王国」可玩广告到账页（半透明药丸透树，见 _v6 裁图注释）。
    # ⚠ 2026-12-07 加 _v7: 「微信小店/短视频带货」广告皮肤（浅灰墙背景 + 灰胶囊「🔊|关闭」）。
    #   白字字形二值化被浅背景整片点亮 → 字形路径 0 分（扫荡卡 2026-12-07 code=1 的病根）；
    #   颜色变体 ad_close_v7 在此皮肤上 0.990，负样本首页/商城/备战页 ≤0.80。
    # ⚠ 2026-12-23 加 _v8: 同款「试玩已结束」但**原生落地页**的大号胶囊（128x76 vs 105x66，
    #   底色更淡），旧 7 个变体最高 0.701（见 tools/crop/crop_adtryplay_v2.py）。
    for suffix in ("", "_v2", "_v3", "_v4", "_v5", "_v6", "_v7", "_v8"):
        p = TEMPLATE_PATH(name + suffix)
        t = cv2.imread(str(p)) if p.is_file() else None
        if t is not None:
            out.append(t)
        elif suffix == "":
            missing = True
    if missing:
        raise FileNotFoundError(
            f"模板 {TEMPLATE_PATH(name)} 不存在或无法读取，请先放入模板图"
        )
    _TPL_CACHE[name] = out
    return list(out)


def find_in_game(name: str, rect: WinRect, threshold: float):
    """在游戏窗口截图中找模板 templates/<name>.png（含 _v2/_v3 变体）。

    返回 (cx, cy, score) 或 None，取所有变体里的最高分。
    部分模板强制更高阈值(见 TEMPLATE_MIN)：如广告「已获得奖励」在广告还在播时
    会被「N秒后可获得奖励」蹭到 0.87，若用默认 0.86 会提前点关闭，
    触发「暂未获得奖励 是否继续观看视频」弹窗。
    匹配逻辑统一走 find_on_frame（含白色文字路径）。
    """
    return find_on_frame(grab_window(rect), name, threshold)


# --------------------------------------------------------------- 拟人点击

def configure_mouse(dry_run: bool, *, input_mode: str | None = None) -> None:
    # 自定义急停(只认左上角)已接管 → 保持 pyautogui 内置四角急停**关闭**（见模块顶部说明）。
    # dry-run 本来就不动鼠标，无需特殊处理。
    pyautogui.FAILSAFE = False
    if input_mode is None:                   # 未显式指定 → 读 config.toml [bot].input_mode
        try:
            from .cfg import CONF
            input_mode = CONF.input_mode
        except Exception:                    # 配置缺失/循环导入 → 退化到真实光标
            input_mode = "cursor"
    set_input_mode(input_mode)


FAILSAFE_PX = 4             # 鼠标落在左上角这么大范围内 = 急停手势


def _failsafe_check() -> None:
    """自定义急停：**只认屏幕左上角**（用户约定「鼠标甩到左上角」）。

    ⚠ 为什么不用 pyautogui.FAILSAFE: 它把**四个角**都当急停点, 而右上角 (W-1, 0)
      正是系统「关闭/最大化」按钮的位置 —— 用户用电脑点一下关闭、鼠标停在右上角,
      之后每次 moveTo 都立即抛 FailSafeException（2026-10-14 批量跑**连环崩 4 个用例**
      的真因: 实测鼠标 (2559,0)，每个用例 12s 就崩）。
    """
    try:
        x, y = pyautogui.position()
    except Exception:                        # 取不到位置就当没急停
        return
    if x <= FAILSAFE_PX and y <= FAILSAFE_PX:
        raise pyautogui.FailSafeException(
            f"急停: 鼠标在屏幕左上角 ({x},{y}) → 用户要求停止")


def _ensure_foreground(rect: WinRect) -> bool:
    """前台守卫：游戏窗口不在前台就置前，避免点击落到别的窗口上。

    SetForegroundWindow 对后台进程常静默失败(实测点广告关闭时点了个空)，
    所以先 SetWindowPos 提到 z 序顶再重试几次；窗口最小化才 ShowWindow 还原。
    重试仍失败则升级到 **ALT 键技巧**：Windows 前台锁只允许「刚刚有过输入」的进程
    抢前台，假按一下 ALT 就能骗过它。

    返回是否真的前置成功(2026-10-11 起: 失败时调用方必须拒绝点击, 见 click_xy)。

    ⚠ 2026-10-09 实跑教训：endless 用例老代码自带一版 `_focus()`(就是这个 ALT 技巧)，
    迁移时我一度判定它「冗余（click_xy 已调 _ensure_foreground）」而删掉 —— 结果第 1 轮
    的点击被静默丢掉（日志只有那句 warn，页面没动，白跑一轮）。孤本技巧不能想当然删。
    ⚠ 2026-10-12 实跑教训：用户正在用电脑时(前台锁死)所有重试+ALT 全失败, 旧版只打
    warn 照样点 → 点击全打到无关窗口上(桌面/别的应用)。现在返回 False, click_xy 拦截。
    """
    user32 = ctypes.windll.user32
    if user32.GetForegroundWindow() == rect.hwnd:
        return True
    SW_RESTORE, HWND_TOP = 9, 0
    SWP_NOSIZE, SWP_NOMOVE = 0x0001, 0x0002
    VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x0002
    if user32.IsIconic(rect.hwnd):
        user32.ShowWindow(rect.hwnd, SW_RESTORE)
    user32.SetWindowPos(rect.hwnd, HWND_TOP, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE)
    for i in range(6):
        user32.SetForegroundWindow(rect.hwnd)
        time.sleep(0.2)
        if user32.GetForegroundWindow() == rect.hwnd:
            time.sleep(0.15)
            return True
        if i == 2:                                  # 常规重试已连续失败 → 上 ALT 键技巧
            user32.keybd_event(VK_MENU, 0, 0, 0)
            user32.ShowWindow(rect.hwnd, SW_RESTORE)
            user32.SetForegroundWindow(rect.hwnd)
            user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(0.35)
            if user32.GetForegroundWindow() == rect.hwnd:
                time.sleep(0.15)
                return True
    _warn("游戏窗口未能置于前台，点击可能落在其他窗口上；请手动点一下游戏窗口")
    return False


def _point_on_game(rect: WinRect, sx: int, sy: int) -> bool:
    """点击点 (屏幕坐标) 的最顶层窗口是否仍是游戏窗口（或其子窗口）。"""
    pt = wintypes.POINT(int(sx), int(sy))
    win = user32.WindowFromPoint(pt)
    if not win:
        return False
    root = user32.GetAncestor(win, 2)               # GA_ROOT
    return bool(root) and root == rect.hwnd


def wheel_xy(cx: int, cy: int, notches: int, rect: WinRect, dry_run: bool = False,
             *, pause: float = 0.05) -> None:
    """在窗口内 (cx,cy) 处滚动滚轮（微信游戏圈翻帖/翻右栏用；需逐格, 一次滚太远会跳）。

    notches>0 向上、<0 向下，一格 = WHEEL_DELTA(120)。与 click_xy 共用同一个前台护栏。
    ⚠ 必须走这一层: 用例里直接调 pyautogui 会绕过离线自检的替身, 自检时就会真滚鼠标。
    """
    if dry_run or notches == 0:
        return
    user32 = ctypes.windll.user32
    x, y = cx + rect.x, cy + rect.y
    step = 120 if notches > 0 else -120
    if INPUT_MODE == "post":     # 消息滚轮: 不动光标(WM_MOUSEWHEEL 的 lParam 收**屏幕**坐标)
        target, tx, ty = _deep_child(rect.hwnd, cx, cy)
        pt = wintypes.POINT(tx, ty)
        user32.ClientToScreen(wintypes.HWND(target), ctypes.byref(pt))
        for _ in range(abs(int(notches))):
            _post_msg(target, _WM_MOUSEWHEEL, (step & 0xFFFF) << 16, pt.x, pt.y)
            time.sleep(pause)
        return
    _guard_click(rect, x, y)
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.12)
    for _ in range(abs(int(notches))):
        user32.mouse_event(0x0800, 0, 0, step, 0)      # MOUSEEVENTF_WHEEL
        time.sleep(pause)


def type_text(text: str, rect: WinRect, dry_run: bool = False, *, interval: float = 0.15) -> None:
    """向窗口输入文本（聊天/评论框）。只支持可直接键入的 ASCII；中文需 IME, 用例不涉及。

    调用前会确认窗口在前台（否则键盘输入会打进别的窗口）。与 click_xy 同理,
    必须收在这一层 —— 自检要能整体替换掉它，避免离线回放真的往当前窗口敲字。
    """
    if dry_run:
        return
    _guard_click(rect, rect.x + rect.w // 2, rect.y + rect.h // 2)
    time.sleep(0.25)
    pyautogui.write(text, interval=interval)


def ime_english(rect: WinRect, dry_run: bool = False) -> bool:
    """把目标窗口的输入语言切到「英语(美国)」(HKL 0x0409)，幂等，返回是否成功。

    ⚠ 实测坑（2026-10-13 兑换码用例）：中文输入法下 type_text 可能被抾持成汉字
    （实测输入框出现过 `8SJFTSTY篇N` → 游戏报「无效兑换码」）。
    IMM32 在这里**无效**：ImmGetContext 返回 0（游戏自绘输入框没有 IME 上下文）。
    改用 PostMessage(WM_INPUTLANGCHANGEREQUEST, hkl_en) 请求目标窗口换输入语言
    —— 实测 HKL 0x804 → 0x409，可靠且幂等（不会像单击 Shift 那样反向切回中文）。
    """
    if dry_run:
        return False
    _ensure_foreground(rect)
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.LoadKeyboardLayoutW.argtypes = [wintypes.LPCWSTR, wintypes.UINT]
        user32.LoadKeyboardLayoutW.restype = wintypes.HKL
        hkl = user32.LoadKeyboardLayoutW("00000409", _KLF_ACTIVATE)   # 英语(美国)
        if not hkl:
            return False
        hwnd = user32.GetForegroundWindow()
        user32.PostMessageW(wintypes.HWND(hwnd), _WM_INPUTLANGCHANGEREQUEST,
                            0, ctypes.c_void_p(hkl))
        time.sleep(0.4)
        return True
    except Exception:
        return False


def clear_text(rect: WinRect, dry_run: bool = False) -> None:
    """清空当前输入框（全选 + 删除）。与 type_text 同理，键盘输入只走这一层。

    游戏「输入文字」弹窗**会保留上一轮的文字**（实测：不清空 → 多轮输入累积成乱码），
    所以每轮输入前必须清一次。
    """
    if dry_run:
        return
    _guard_click(rect, rect.x + rect.w // 2, rect.y + rect.h // 2)
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.1)
    pyautogui.press("delete")


def drag_xy(x1: int, y1: int, x2: int, y2: int, rect: WinRect, dry_run: bool = False,
            *, hold: float = 0.0, steps: int = 12, step_pause: float = 0.03,
            duration: float = 0.0, pre: float = 0.0) -> None:
    """按住 (x1,y1) 拖到 (x2,y2)——游戏内坐标（窗口修正同 click_xy）。

    为什么必须放在这里而不是用例里 import pyautogui:
      ① 拖拽是游戏交互，应该和点击一样只有一处（改坐标映射、加护栏时不会漏）；
      ② 用例里直接调 pyautogui 会绕过离线自检的替身 → 自检时**真动鼠标**（很危险）。

    steps/step_pause: 分步挪动（列表滑动用它，游戏要看到连续位移）；
    duration: 单次平滑移动（拖战机用它，保持与实跑一致的手感）。
    无论如何收尾一定会松键（finally）。
    """
    if dry_run:
        return
    if INPUT_MODE == "post":     # 消息拖拽: 不动光标(2026-12-15)
        if pre:
            time.sleep(pre)
        post_drag(x1, y1, x2, y2, rect, steps=steps, step_pause=step_pause)
        if hold:
            time.sleep(hold)
        return
    sx, sy = x1 + rect.x, y1 + rect.y
    ex, ey = x2 + rect.x, y2 + rect.y
    _guard_click(rect, sx, sy)   # 拖拽同样不许点进无关窗口(2026-10-12)
    pyautogui.moveTo(sx, sy, duration=random.uniform(0.1, 0.25))
    if pre:
        time.sleep(pre)
    pyautogui.mouseDown()
    try:
        if duration > 0:
            pyautogui.moveTo(ex, ey, duration=duration)
        else:
            for k in range(1, max(1, steps) + 1):
                pyautogui.moveTo(sx + (ex - sx) * k / steps, sy + (ey - sy) * k / steps)
                time.sleep(step_pause)
        if hold:
            time.sleep(hold)
    finally:
        pyautogui.mouseUp()


def _guard_click(rect: WinRect, sx: int, sy: int) -> None:
    """点击护栏(2026-10-12): 前置失败后再验证点击点最顶层窗口。

    用户正在用电脑时前台锁死, 前置必然失败 —— 旧版只打 warn 照样点,
    实测点击全打到桌面/无关窗口上(差点误点别的东西)。现在直接拒绝点击:
    用例会以未预期异常收场(code=1 + 留证), 绝不点进无关窗口。
    """
    if _ensure_foreground(rect):
        return
    if not _point_on_game(rect, sx, sy):
        raise RuntimeError(
            f"点击护栏: 游戏窗口不在点击点({sx},{sy})的最顶层"
            "(被其它窗口盖住/Windows 前台锁定) → 已拒绝点击, 防止点进无关窗口; "
            "请把游戏窗口置前或等电脑空闲后再跑")


def click_xy(cx: int, cy: int, jitter: int, delay: tuple[float, float],
             rect: WinRect, dry_run: bool) -> None:
    """拟人单击：随机偏移 + 随机时长移动 + 随机停顿。坐标含窗口修正。

    2026-10-10 用户两轮要求加快, 现为「真人快速点击」风格: 移动 0.08~0.16s、
    点前停顿 0.02~0.05s —— 随机区间保留(防「过于规律」的风控), 只压时长。
    2026-12-15: `INPUT_MODE == "post"` 时改走消息通道(见 post_click), 不动光标、
    不抢前台; 默认仍是真实光标 —— 只有实机验证过「消息点击游戏认」才该切过去。
    """
    if dry_run:
        return
    if INPUT_MODE == "post":
        post_click(cx, cy, rect, jitter=jitter)
        time.sleep(random.uniform(*delay))
        return
    jx = cx + rect.x + random.randint(-jitter, jitter)
    jy = cy + rect.y + random.randint(-jitter, jitter)
    _failsafe_check()                        # 自定义急停(只认左上角, 见模块顶部说明)
    _guard_click(rect, jx, jy)
    pyautogui.moveTo(jx, jy, duration=random.uniform(0.08, 0.16))
    time.sleep(random.uniform(0.02, 0.05))
    pyautogui.click()
    time.sleep(random.uniform(*delay))


# ------------------------------------------------- 消息点击（不动光标 / 不抢前台）
# 2026-12-15: 原来「窗口被遮挡也能跑」只在**截屏**上成立 —— 点击走 pyautogui +
#   _ensure_foreground, 每一下都要把游戏提到前台并挪走真实光标(用户实测: 抢鼠标,
#   跑起来没法用电脑)。这里补一条**消息通道**: 把 WM_MOUSEMOVE/LBUTTONDOWN/UP
#   直接发给点击点下最深一层子窗口, 既不移动光标也不抢前台。
#
#   ⚠ 为什么必须发给子窗口: 微信小游戏是 Chromium 内核, 真正的输入目标是
#   Chrome_RenderWidgetHostHWND 这一层; 发给顶层窗口会被直接丢掉(点了没反应)。
#   ⚠ 坐标要逐层换算到目标子窗口的客户区（见 _deep_child）。
#
#   ⚠ 遮挡（2026-12-15 实测）: Chromium **浏览器**窗口被完全盖住时会把 WebContents
#   判成不可见并丢掉鼠标消息（全遮 0/1 次、半遮 1/1 次）；但微信小游戏窗口(WeChatAppEx)
#   全遮时**照样能点**（全遮下点「闯关模式」→ 进了关卡页, 三次都成立）。
#   所以这条通道的语义就是「不抢前台、不动鼠标，窗口盖不盖住都行」；
#   万一某个版本开始丢点击, 先拿 probe_postclick.py 看可见度。
#   ⚠ 消息点击只对「处理窗口消息」的界面有效。走 RawInput / GetAsyncKeyState
#   的程序收不到 —— 用 tools/maint/probe_postclick.py 点一下就知道当前窗口行不行。

INPUT_MODE = "cursor"            # "cursor" = 真实光标(默认) / "post" = 消息点击

_WM_MOUSEMOVE, _WM_LBUTTONDOWN, _WM_LBUTTONUP, _WM_MOUSEWHEEL = 0x0200, 0x0201, 0x0202, 0x020A
_MK_LBUTTON = 0x0001
_SMTO_ABORTIFHUNG = 0x0002
_CWP_ALL = 0x0000                        # ⚠ 不能用 CWP_SKIP*: Chromium 的渲染子窗口
#   被过滤掉了(实测 SKIP 系列返回 NULL → 退化成发给顶层, y 整个偏 251px)


def set_input_mode(mode: str) -> None:
    """设置点击通道：`post` = 消息点击（后台/遮挡可用），其余 = 真实光标。"""
    global INPUT_MODE
    INPUT_MODE = "post" if str(mode or "").strip().lower() == "post" else "cursor"


def _client_to_client(src: int, dst: int, cx: int, cy: int) -> tuple[int, int]:
    """把点从 src 的客户区坐标换算到 dst 的客户区坐标。"""
    pt = wintypes.POINT(int(cx), int(cy))
    user32.ClientToScreen(wintypes.HWND(int(src)), ctypes.byref(pt))
    user32.ScreenToClient(wintypes.HWND(int(dst)), ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def _deep_child(hwnd: int, cx: int, cy: int) -> tuple[int, int, int]:
    """客户区坐标 (cx,cy) 下最深一层子窗口 + 该点在**它**客户区里的坐标。

    ⚠ 坐标必须逐层换算（2026-12-15 实测）：Chromium 的顶层客户区包含标签栏/地址栏，
      真正的渲染窗口 Chrome_RenderWidgetHostHWND 是一个子窗口 —— 把顶层的 y 直接
      发给子窗口，点击会往上偏整个工具栏的高度（实测 175% DPI 下偏 251px，
      x 恰好不变所以很容易只看到「y 不准」）。
    """
    cur, px, py = int(hwnd), int(cx), int(cy)
    for _ in range(8):                       # 防止异常窗口树死循环
        child = user32.ChildWindowFromPointEx(wintypes.HWND(cur),
                                              wintypes.POINT(px, py), _CWP_ALL)
        if not child or int(child) == cur or not user32.IsWindowVisible(child):
            break
        px, py = _client_to_client(cur, int(child), px, py)
        cur = int(child)
    return cur, px, py


def _post_msg(hwnd: int, msg: int, wparam: int, cx: int, cy: int,
              timeout_ms: int = 300) -> None:
    """发一条鼠标消息（同步发送 + 超时，避免卡在无响应的窗口上）。

    ⚠ 用 SendMessageTimeout 而不是 PostMessage: 同步发送保证「移动 → 按下 → 抬起」
      的顺序，Chromium 对乱序的 posted 消息会当成无效输入丢掉。
    """
    lparam = ((int(cy) & 0xFFFF) << 16) | (int(cx) & 0xFFFF)
    user32.SendMessageTimeoutW(wintypes.HWND(int(hwnd)), int(msg), wparam, lparam,
                               _SMTO_ABORTIFHUNG, int(timeout_ms), None)


def window_covered(rect: WinRect, samples: int = 3) -> tuple[bool, int, int]:
    """窗口被盖住的程度：返回 (是否**完全**盖住, 露出点数, 采样点数)。

    完全盖住时 Chromium 系窗口会丢掉消息点击（见上方说明），所以 post 通道
    要先判一声 —— 否则表现为「点了没反应」，很难查。
    """
    if not user32.IsWindowVisible(wintypes.HWND(int(rect.hwnd))):
        return False, 0, 0                   # 本身不可见（自检的靶窗口）→ 不算被遮挡
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    total = shown = 0
    for i in range(samples):
        for j in range(samples):
            sx = rect.x + int(rect.w * (i + 0.5) / samples)
            sy = rect.y + int(rect.h * (j + 0.5) / samples)
            win = user32.WindowFromPoint(wintypes.POINT(sx, sy))
            if not win:
                continue
            total += 1
            if int(user32.GetAncestor(win, 2) or 0) == int(rect.hwnd):   # GA_ROOT
                shown += 1
    return (total > 0 and shown == 0), shown, total


_WARNED_COVERED = False


def post_click(cx: int, cy: int, rect: WinRect, *, jitter: int = 0) -> bool:
    """消息点击客户区坐标 (cx,cy)：不动光标、不抢前台，返回是否发出。

    先发 WM_MOUSEMOVE（很多按钮靠 hover 态点亮），再按下、抬起。
    ⚠ 窗口被**完全**盖住时 Chromium 会丢掉消息（见模块上方）, 此时告警一次。
    """
    global _WARNED_COVERED
    covered, shown, total = window_covered(rect)
    if covered and not _WARNED_COVERED:
        _WARNED_COVERED = True
        _warn("游戏窗口被完全盖住 —— 若接下来点击没反应, 请把窗口露出一点。"
              "（2026-12-15 实测: 微信小游戏窗口全遮也能点, 但 Chromium 浏览器窗口会丢; "
              "本来就不该报错的位置如果开始报错, 先看这一条）")
    x = int(cx) + (random.randint(-jitter, jitter) if jitter else 0)
    y = int(cy) + (random.randint(-jitter, jitter) if jitter else 0)
    x = max(0, min(x, max(0, rect.w - 1)))
    y = max(0, min(y, max(0, rect.h - 1)))
    target, tx, ty = _deep_child(rect.hwnd, x, y)
    if tx < 0 or ty < 0:
        # 点在子窗口之外（如 Chromium 的标签栏/地址栏区域）→ 子窗口坐标非法，
        # 改发给顶层（顶层自己会处理这块区域）。
        target, tx, ty = rect.hwnd, x, y
    try:
        _post_msg(target, _WM_MOUSEMOVE, 0, tx, ty)
        time.sleep(random.uniform(0.02, 0.05))
        _post_msg(target, _WM_LBUTTONDOWN, _MK_LBUTTON, tx, ty)
        time.sleep(random.uniform(0.03, 0.08))
        _post_msg(target, _WM_LBUTTONUP, 0, tx, ty)
    except Exception as exc:                 # 窗口销毁 / 无权限 → 让上层按失败处理
        _warn(f"消息点击 ({tx},{ty}) 失败: {exc}")
        return False
    return True


def post_drag(x1: int, y1: int, x2: int, y2: int, rect: WinRect, *,
              steps: int = 12, step_pause: float = 0.03) -> None:
    """消息拖拽：按下 → 分步移动 → 抬起（列表滑动用）。同样不碰光标。"""
    sx = max(0, min(int(x1), max(0, rect.w - 1)))
    sy = max(0, min(int(y1), max(0, rect.h - 1)))
    ex = max(0, min(int(x2), max(0, rect.w - 1)))
    ey = max(0, min(int(y2), max(0, rect.h - 1)))
    target, sx, sy = _deep_child(rect.hwnd, sx, sy)
    ex, ey = _client_to_client(rect.hwnd, target, ex, ey)   # 终点也要换算到同一坐标系
    _post_msg(target, _WM_MOUSEMOVE, 0, sx, sy)
    _post_msg(target, _WM_LBUTTONDOWN, _MK_LBUTTON, sx, sy)
    try:
        for k in range(1, max(1, steps) + 1):
            _post_msg(target, _WM_MOUSEMOVE, _MK_LBUTTON,
                      sx + (ex - sx) * k / steps, sy + (ey - sy) * k / steps)
            time.sleep(step_pause)
    finally:
        _post_msg(target, _WM_LBUTTONUP, 0, ex, ey)
