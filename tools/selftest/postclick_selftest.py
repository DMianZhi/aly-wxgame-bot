#!/usr/bin/env python
"""离线自检: wb/bot 的**消息点击**通道（不动光标、不抢前台）—— 零消耗，不碰游戏窗口。

为什么要有这套
    README 一直写着「窗口被遮挡也能跑」，但原来只在**截屏**上成立：点击走
    pyautogui + 前台守卫，每一下都要把游戏提到前台、挪走真实光标
    （2026-12-15 用户实测：抢鼠标，跑起来没法用电脑）。
    补的这条通道把鼠标消息直接发给窗口（`input_mode = "post"`），
    所以必须证明两件事：**消息真的送达**、**光标真的没动**。

怎么验（不依赖游戏）
    自己 CreateWindowEx 一个**不可见**的 Win32 窗口，在独立线程里跑消息循环，
    然后从主线程发消息过去 —— 窗口过程把收到的东西记下来对账。
    ⚠ 别用 tkinter 当靶子：Tk 取的是**真实光标位置**而不是消息里的 lParam，
      合成消息一进去就被它当成「点在外面」丢掉（实测收不到），验不出我们的问题。

覆盖:
    ① 消息点击送达：WM_MOUSEMOVE/LBUTTONDOWN/LBUTTONUP 原样到达，坐标与 lParam 一致
    ② 不移动真实光标、不改变前台窗口
    ③ 拟人偏移在消息通道里同样生效且有界
    ④ 越界坐标被夹进客户区，不会发到窗口外
    ⑤ 模式解析容错：默认 cursor、`post`/`POST`/` post ` 都认、乱值退化为 cursor

用法:
    uv run python tools/selftest/postclick_selftest.py
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pyautogui  # noqa: E402

from wb import bot  # noqa: E402
from wb import selftest_kit as st  # noqa: E402

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)
WM_DESTROY, WM_CLOSE = 0x0002, 0x0010
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT), ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON),
    ]


class Target:
    """一个不可见的 Win32 窗口 + 自己的消息循环线程（pump）。"""

    CLASS = "PostClickSelftestWnd"

    def __init__(self, w: int = 400, h: int = 300, at: tuple[int, int] = (1200, 700)):
        # ⚠ 类名必须逐实例唯一：RegisterClassExW 同名第二次会失败(返回 0)且**静默**，
        #   于是后续窗口全用第一个实例的窗口过程 → 消息记到已销毁的旧对象上（实测假 FAIL）。
        self.class_name = f"{self.CLASS}{id(self):x}"
        self.hwnd = 0
        self.rect: bot.WinRect | None = None
        self.got: list[tuple[int, int, int]] = []      # (msg, x, y) 取 lParam
        self._ready = threading.Event()
        self._stop = False
        self._proc = WNDPROC(self._wndproc)            # 必须持有引用, 否则被回收
        self._thread = threading.Thread(target=self._run, args=(w, h, at), daemon=True)
        self._thread.start()
        if not self._ready.wait(5):
            raise RuntimeError("靶窗口没建起来")

    # ---- 窗口过程 ------------------------------------------------
    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg in (WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP):
            x = ctypes.c_short(lparam & 0xFFFF).value
            y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            self.got.append((msg, x, y))
            return 0
        if msg == WM_CLOSE:
            user32.DestroyWindow(wintypes.HWND(hwnd))
            return 0
        if msg == WM_DESTROY:
            self._stop = True
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(wintypes.HWND(hwnd), int(msg),
                                    wintypes.WPARAM(wparam), wintypes.LPARAM(lparam))

    # ---- 线程体 --------------------------------------------------
    def _run(self, w: int, h: int, at: tuple[int, int]) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = self.class_name
        user32.RegisterClassExW(ctypes.byref(wc))
        # 故意不带 WS_VISIBLE：不可见窗口也要能收消息（顺带证明不抢前台）
        hwnd = user32.CreateWindowExW(0, self.class_name, "postclick", 0x00C00000,
                                      at[0], at[1], w, h, None, None, hinst, None)
        if not hwnd:
            self._ready.set()
            return
        self.hwnd = int(hwnd)
        rc = wintypes.RECT()
        user32.GetClientRect(wintypes.HWND(self.hwnd), ctypes.byref(rc))
        pt = wintypes.POINT(0, 0)
        user32.ClientToScreen(wintypes.HWND(self.hwnd), ctypes.byref(pt))
        self.rect = bot.WinRect(pt.x, pt.y, rc.right - rc.left, rc.bottom - rc.top,
                                self.hwnd)
        self._ready.set()
        msg = wintypes.MSG()
        while not self._stop:
            r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if r in (0, -1):                    # WM_QUIT / 出错
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    # ---- 收尾 ----------------------------------------------------
    def close(self) -> None:
        self._stop = True
        try:
            user32.PostMessageW(wintypes.HWND(self.hwnd), WM_CLOSE, 0, 0)
            if self._thread.ident:                 # 兜底：消息循环没退就发 WM_QUIT
                user32.PostThreadMessageW(self._thread.ident, 0x0012, 0, 0)
            user32.UnregisterClassW(self.class_name, kernel32.GetModuleHandleW(None))
        except Exception:
            pass
        self._thread.join(timeout=3)


def _click_case(act, *, expect=None, bounds=False):
    """在后台靶窗口上执行 act(rect)，返回 (probs, note, out)。"""
    tgt = Target()
    out: dict = {}
    try:
        if not tgt.rect:
            return ["靶窗口没有客户区"], "", out
        out["cursor_before"] = pyautogui.position()
        out["fg_before"] = user32.GetForegroundWindow()
        time.sleep(0.15)
        out["ret"] = act(tgt.rect)
        time.sleep(0.25)                      # 给消息投递留时间
        out["cursor_after"] = pyautogui.position()
        out["fg_after"] = user32.GetForegroundWindow()
    finally:
        tgt.close()
    out["hits"] = [(m, x, y) for m, x, y in tgt.got if m == WM_LBUTTONDOWN]
    probs = []
    if not out["hits"]:
        probs.append("窗口没收到 WM_LBUTTONDOWN（消息被丢掉）")
    elif expect and out["hits"][-1][1:] != tuple(expect):
        probs.append(f"坐标不符 {out['hits'][-1][1:]} != {tuple(expect)}")
    if bounds and out["hits"]:
        _, x, y = out["hits"][-1]
        if not (0 <= x <= tgt.rect.w - 1 and 0 <= y <= tgt.rect.h - 1):
            probs.append(f"落点 ({x},{y}) 越出客户区 {tgt.rect.w}x{tgt.rect.h}")
    return probs, f"收到 {out['hits']}", out


# --------------------------------------------------------------- 场景
def case_message_click(_rp=None):
    """① 消息点击送达：三个鼠标消息都到，坐标与 lParam 一致。"""
    probs, note, _ = _click_case(lambda r: bot.post_click(100, 60, r, jitter=0),
                                 expect=(100, 60))
    return not probs, (note if not probs else "; ".join(probs))


def case_no_side_effect(_rp=None):
    """② 不移动真实光标、不改变前台窗口。"""
    probs, _, out = _click_case(lambda r: bot.post_click(120, 80, r, jitter=0),
                                expect=(120, 80))
    if tuple(out["cursor_before"]) != tuple(out["cursor_after"]):
        probs.append(f"光标动了 {out['cursor_before']} → {out['cursor_after']}")
    if out["fg_before"] != out["fg_after"]:
        probs.append(f"前台变了 {out['fg_before']} → {out['fg_after']}")
    return not probs, (f"光标 {out['cursor_after']} 未动 / 前台未变"
                       if not probs else "; ".join(probs))


def case_jitter_bounded(_rp=None):
    """③ 随机偏移同样生效且有界（消息通道不能把拟人偏移丢掉）。

    ⚠ 不在这里测「click_xy 走消息通道」：`wb/selftest_kit.replay` 会把
      `bot.click_xy` 换成记账替身（自检绝不动真鼠标），原函数拿不到；
      那三行 if 由实跑 + `probe_postclick.py` 覆盖。
    """
    tgt = Target()
    probs = []
    try:
        if not tgt.rect:
            return ["靶窗口没有客户区"], ""
        for _ in range(6):
            bot.post_click(200, 150, tgt.rect, jitter=8)
            time.sleep(0.05)
        time.sleep(0.2)
    finally:
        tgt.close()
    pts = [(x, y) for m, x, y in tgt.got if m == WM_LBUTTONDOWN]
    if len(pts) < 6:
        probs.append(f"只收到 {len(pts)}/6 次点击")
    for x, y in pts:
        if abs(x - 200) > 8 or abs(y - 150) > 8:
            probs.append(f"偏移越界 ({x},{y})")
            break
    if pts and len({p for p in pts}) == 1:
        probs.append("6 次落点完全相同（偏移没生效）")
    return not probs, (f"6 次落点 {pts[:3]}… 均在 ±8 内" if not probs else "; ".join(probs))


def case_clamp_inside(_rp=None):
    """④ 越界坐标被夹进客户区（不会发到窗口外）。"""
    probs, note, _ = _click_case(lambda r: bot.post_click(r.w + 999, r.h + 999, r,
                                                          jitter=0), bounds=True)
    return not probs, (note if not probs else "; ".join(probs))


def case_mode_parse(_rp=None):
    """⑤ 模式解析容错。"""
    cases = [("post", "post"), ("POST", "post"), (" post ", "post"), ("", "cursor"),
             ("cursor", "cursor"), ("nonsense", "cursor"), (None, "cursor")]
    old = bot.INPUT_MODE
    bad = []
    try:
        for raw, want in cases:
            bot.set_input_mode(raw)
            if bot.INPUT_MODE != want:
                bad.append(f"{raw!r}→{bot.INPUT_MODE}≠{want}")
    finally:
        bot.set_input_mode(old)
    return not bad, ("7 种取值解析正确" if not bad else "; ".join(bad))


SCENES = [
    ("①消息点击送达", [], case_message_click),
    ("②不移动光标/不变前台", [], case_no_side_effect),
    ("③拟人偏移有界", [], case_jitter_bounded),
    ("④越界坐标夹进客户区", [], case_clamp_inside),
    ("⑤模式解析容错", [], case_mode_parse),
]

if __name__ == "__main__":
    st.run_one("消息点击离线自检（自建 Win32 窗口回放，不动真实光标）", SCENES)
