"""wbtui 取证层 —— 把 **TUI 自己的死因** 写进 logs/tui_*.log。

2026-11-02 现场: wbtui 跑批量时**整个终端窗口消失**, 而 quick_advance 子进程的日志停在
半句点击里(10:13:05「点击 第2槽 − @(212,688)」), 游戏进程却一直活着、没重启。
Windows 事件日志(Application, 10:00~10:25)一条记录都没有 → 不是崩溃转储;
两种可能只剩: TUI 自己退了(未捕获异常/SystemExit) 或 **控制台被关**。
旧版 TUI 既不写日志也不用 atexit → 事后完全无法定性。这个模块补上五件事:

    ① logs/tui_<时间>.log   启动横幅(pid/控制台尺寸/argv) + 用例起止 + 退出标记
    ② faulthandler          原生崩溃时把 C 栈写进同一份文件
    ③ excepthook            未捕获异常(主线程/子线程)留全栈
    ④ SetConsoleCtrlHandler 窗口被关/注销时**先掐掉正在跑的子进程**再退出
                            （否则终端没了、游戏还在被盲点 —— 这比闪退本身更危险）
    ⑤ 异常退出后留窗等人按键（双击启动的窗口秒关, 什么都看不见）

设计约束: **取证绝不能反过来把 TUI 搞坏** —— 所有写入都吞异常, 且可在无 TTY 环境跑。
"""
from __future__ import annotations

import atexit
import ctypes
import faulthandler
import os
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Callable

_FH = None                      # 日志文件句柄（faulthandler 共用）
_PATH: Path | None = None
_STARTED = False
_CTRL_INSTALLED = False
_ORIG_HOOKS: list[Callable] = []          # 原 excepthook(链式保留)
_CTRL_CB = None                           # 必须留引用, 否则回调被 GC → 崩
on_console_close: Callable[[int], None] | None = None   # 由 entry 注入(掐子进程)

# SetConsoleCtrlHandler 事件码
CTRL_C, CTRL_BREAK, CTRL_CLOSE, CTRL_LOGOFF, CTRL_SHUTDOWN = 0, 1, 2, 5, 6


def log_path() -> Path | None:
    """当前 TUI 日志路径（没 start 过就是 None）。"""
    return _PATH


def note(msg: str, *, echo: bool = True) -> None:
    """往 TUI 日志里追加一行（echo=True 时同时打到 stderr）。"""
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    if _FH is not None:
        try:
            _FH.write(line + "\n")
            _FH.flush()
        except Exception:  # noqa: BLE001
            pass
    if not echo:
        return
    try:
        print(line, file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001  控制台没了也不许抛
        pass


def start(log_dir: Path, *, argv: list[str] | None = None) -> Path | None:
    """开 TUI 取证（幂等）。返回日志路径；失败返回 None 且绝不抛。"""
    global _FH, _PATH, _STARTED
    if _STARTED:
        return _PATH
    _STARTED = True
    try:
        log_dir = Path(log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        _PATH = log_dir / f"tui_{time.strftime('%Y%m%d-%H%M%S')}.log"
        _FH = open(_PATH, "a", encoding="utf-8", buffering=1)
        note(f"=== wbtui 启动 pid={os.getpid()} python={sys.version.split()[0]} ===")
        note(f"argv={argv if argv is not None else sys.argv} cwd={os.getcwd()}")
        note(f"控制台 {_console_size()}  双击窗口={_is_own_console()}")
    except Exception:  # noqa: BLE001
        _FH, _PATH = None, None
    try:
        if _FH is not None:
            faulthandler.enable(file=_FH, all_threads=True)
            note(f"faulthandler 已开 → {_PATH}")
    except Exception:  # noqa: BLE001
        pass
    try:
        atexit.register(lambda: note("··· TUI 进程退出 atexit（有这行=自己退的）"))
    except Exception:  # noqa: BLE001
        pass
    _install_excepthooks()
    _install_ctrl_handler()
    return _PATH


def _console_size() -> str:
    try:
        sz = os.get_terminal_size()
        return f"{sz.columns}x{sz.lines}"
    except Exception:  # noqa: BLE001
        return "?"


def _is_own_console() -> bool:
    """粗判「双击启动的独立控制台」（这种一退窗口就没了，必须留窗）。"""
    try:
        return (ctypes.windll.kernel32.GetConsoleProcessList(
            (ctypes.c_uint * 8)(), 8) <= 1)
    except Exception:  # noqa: BLE001
        return False


def _record_exception(exc_type, exc, tb, *, where: str = "主线程") -> None:
    """把未捕获异常的完整栈落进 TUI 日志（可单独调用，便于自检）。"""
    try:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
    except Exception:  # noqa: BLE001
        text = f"{exc_type!r} {exc!r}\n"
    note(f"✗✗ 未捕获异常（{where}）\n{text.rstrip()}")


def _install_excepthooks() -> None:
    """链式安装 excepthook：先记录，再交给原 hook（不改变退出行为）。"""
    global _ORIG_HOOKS
    if _ORIG_HOOKS:
        return
    try:
        orig = sys.excepthook
        _ORIG_HOOKS.append(orig)

        def _hook(exc_type, exc, tb):
            if not issubclass(exc_type, KeyboardInterrupt):
                _record_exception(exc_type, exc, tb)
            try:
                orig(exc_type, exc, tb)
            except Exception:  # noqa: BLE001
                pass

        sys.excepthook = _hook
    except Exception:  # noqa: BLE001
        pass
    try:
        orig_t = threading.excepthook

        def _thook(args):
            _record_exception(args.exc_type, args.exc_value, args.exc_traceback,
                              where=f"线程 {getattr(args.thread, 'name', '?')}")
            try:
                orig_t(args)
            except Exception:  # noqa: BLE001
                pass

        threading.excepthook = _thook
    except Exception:  # noqa: BLE001
        pass


def _install_ctrl_handler() -> None:
    """注册控制台事件钩子：窗口被关/注销 → 记一笔 + 掐掉子进程（别留孤儿乱点游戏）。"""
    global _CTRL_INSTALLED, _CTRL_CB
    if _CTRL_INSTALLED:
        return
    _CTRL_INSTALLED = True
    try:
        proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)

        def _cb(evt: int) -> bool:
            name = {CTRL_C: "Ctrl+C", CTRL_BREAK: "Ctrl+Break", CTRL_CLOSE: "窗口被关闭",
                    CTRL_LOGOFF: "注销", CTRL_SHUTDOWN: "关机"}.get(evt, str(evt))
            note(f"⚠⚠ 控制台事件 {name}({evt}) → 掐掉子进程并退出")
            if on_console_close is not None:
                try:
                    on_console_close(evt)
                except Exception:  # noqa: BLE001
                    pass
            return False            # Ctrl+C 交回默认处理；其余事件系统给 ~5s 收尾

        _CTRL_CB = proto(_cb)
        ctypes.windll.kernel32.SetConsoleCtrlHandler(_CTRL_CB, True)
        note("控制台事件钩子已注册（关窗会先停子进程）")
    except Exception:  # noqa: BLE001
        _CTRL_CB = None


def hold_open(seconds: float = 120.0, *, read_key: Callable[[], bool] | None = None,
              out=None) -> bool:
    """异常退出前把窗口留住: 等按键，最多 seconds 秒。返回是否真的等到了按键。

    为什么要留: 用户是双击/独立窗口跑的，python 一退窗口就秒关 —— 连第一行
    traceback 都看不见（这次「闪退」就是这样）。留按键 + 超时兜底，既不会永久挂住，
    又能让人把报错抄下来 / 让我从 logs/tui_*.log 里读到全栈。
    """
    def _key() -> bool:
        try:
            import msvcrt
            return bool(msvcrt.kbhit())
        except Exception:  # noqa: BLE001
            return False

    probe = read_key or _key
    try:
        stream = out or sys.stdout
        print(f"\n[wbtui] 出错退出，日志: {_PATH}\n"
              f"[wbtui] 按任意键关闭窗口（{seconds:.0f}s 后自动关闭）…",
              file=stream, flush=True)
    except Exception:  # noqa: BLE001
        pass
    deadline = time.time() + max(1.0, seconds)
    while time.time() < deadline:
        try:
            if probe():
                if read_key is None:      # 注入的探针自己就算消费过按键
                    try:
                        import msvcrt
                        if msvcrt.kbhit():   # ⚠ 必须先 kbhit 再 getwch，否则永久阻塞
                            msvcrt.getwch()
                    except Exception:  # noqa: BLE001
                        pass
                return True
        except Exception:  # noqa: BLE001
            return False
        time.sleep(0.1)
    return False
