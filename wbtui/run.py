"""wbtui 的运行层 —— 起子进程跑用例：stderr 实时喂 Live，stdout 收一行 JSON。

为什么是子进程而不是 import 用例:
    ① 项目核心设计是「一个用例一个进程，失败不互相影响」——import 会把 22 个用例
       塞进 TUI 进程，一崩全崩，还得重构 run_case 的 SystemExit/单实例锁语义；
    ② 这样 TUI 与 AI 走的是**同一条命令、同一份 --json 契约**，不会出现
       「界面能跑但 AI 调不通」的漂移。

两条管道各司其职（正是 kit 改造的目的）:
    stderr = 人类日志 → 实时滚动进日志面板
    stdout = 恰好一行结果 JSON → 跑完解析成结果面板
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

from rich.live import Live
from rich.panel import Panel
from rich.text import Text

from . import view
from . import forensics

CURRENT: subprocess.Popen | None = None   # 正在跑的子进程（关窗取证时由钩子掐掉）


def _popen(repo: str, argv: list[str], cwd: Path) -> subprocess.Popen:
    global CURRENT
    env = dict(os.environ, PYTHONUTF8="1")   # 子进程也必须 UTF-8，否则中文日志/JSON 编码崩
    p = subprocess.Popen(
        [sys.executable, repo, *argv],
        cwd=str(cwd), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    CURRENT = p
    return p


def kill_current() -> bool:
    """掐掉当前正在跑的子进程（控制台被关 / TUI 异常退出时调用）。"""
    global CURRENT
    p = CURRENT
    CURRENT = None
    if p is None:
        return False
    try:
        kill_tree(p)
        return True
    except Exception:  # noqa: BLE001
        return False


def _pump(pipe, kind: str, sink: queue.Queue, store: list[str]) -> None:
    """把一条管道逐行读干（后台线程）；日志行顺带推进度队列。"""
    try:
        for ln in pipe:
            ln = ln.rstrip("\n")
            store.append(ln)
            if kind == "log":
                sink.put(ln)
    except Exception:  # noqa: BLE001  管道被终止时静默收尾，别把 TUI 带崩
        pass
    finally:
        try:
            pipe.close()
        except Exception:  # noqa: BLE001
            pass


def kill_tree(p: subprocess.Popen) -> None:
    """停掉用例进程**及其子进程**（Windows 用 taskkill /T）。

    ⚠ 只杀我们自己起的那棵进程树；游戏在微信进程里，不是它的子进程，不会受影响。
    """
    if p.poll() is not None:
        return
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                       capture_output=True, check=False)
    except Exception:  # noqa: BLE001
        p.kill()


def run_console(console, repo: str, argv: list[str], *, cwd: Path,
                log_limit: int = 18, log_title: str | None = None
                ) -> tuple[dict | None, int | None, list[str], bool]:
    """跑一个用例并把 stderr 实时滚进 Live 面板。

    log_title: 日志面板标题(批量模式用来显示「第 n/N · 用例名」)。
    返回 (结果 dict | None, 退出码, 日志行, 是否被用户中断)。
    """
    global CURRENT
    p = _popen(repo, argv, cwd)
    q: queue.Queue = queue.Queue()
    logs: list[str] = []
    outs: list[str] = []
    threads = [
        threading.Thread(target=_pump, args=(p.stderr, "log", q, logs), daemon=True),
        threading.Thread(target=_pump, args=(p.stdout, "out", q, outs), daemon=True),
    ]
    for t in threads:
        t.start()

    title = log_title or "实时日志"

    stop_hb = threading.Event()

    def _heartbeat():
        """每 15s 往 TUI 日志打一次心跳（**不印屏**，免得糊掉 Live 面板）。

        用途: 「整个终端都没了」时判 freeze 还是 death —— 心跳停在前、用例日志停在后
        = TUI 先没；两者同一秒 -> 一起被关/被杀。
        """
        t0 = time.time()
        while not stop_hb.wait(15.0):
            forensics.note(f"心跳 · 子进程 pid={p.pid} 已 {time.time() - t0:.0f}s · "
                           f"已收日志 {len(logs)} 行", echo=False)

    threading.Thread(target=_heartbeat, daemon=True, name="wbtui-hb").start()

    def _panel():
        """渲染日志面板；**渲染层炸了也绝不能把 TUI 带走**（降级成一行红字）。

        2026-11-02: 以前这里直接调 view.log_panel —— 一旦 Live 更新抛异常
        （终端被关/尺寸怪异/rich 内部错误），异常会穿过 run_console 把整个 TUI
        带走，而子进程还在点游戏。现在降级 + 把栈写进 logs/tui_*.log。
        """
        try:
            return view.log_panel(logs, limit=log_limit, title=title)
        except Exception as e:  # noqa: BLE001
            forensics.note(f"日志面板渲染异常(已降级): {e!r}")
            return Panel(Text(f"渲染异常: {e}", style="red"), title=title,
                         border_style="red", height=log_limit + 2)

    interrupted = False
    try:
        with Live(_panel(), console=console,
                  refresh_per_second=10, transient=False) as live:
            try:
                while True:
                    try:
                        q.get(timeout=0.1)
                        live.update(_panel())
                    except queue.Empty:
                        if p.poll() is not None:
                            break
            except KeyboardInterrupt:
                interrupted = True
                forensics.note("用户 Ctrl+C → 停止当前用例")
                _safe_print(console, "\n[yellow]收到中断 → 正在停止用例…[/]")
                kill_tree(p)
            except Exception as e:  # noqa: BLE001
                # 见 _panel() 的说明：渲染/刷新异常只降级，绝不带走 TUI
                forensics.note(f"实时面板异常 → 降级为纯日志继续等用例: {e!r}")
                _safe_print(console, f"[red]实时面板异常，已降级（用例仍在跑）: {e}[/]")
                while p.poll() is None:
                    time.sleep(0.2)
            finally:
                for t in threads:
                    t.join(timeout=3.0)
                try:
                    live.update(_panel())
                except Exception:  # noqa: BLE001
                    pass
    finally:
        stop_hb.set()
        CURRENT = None

    return _parse_json(outs), p.returncode, logs, interrupted


def _safe_print(console, msg: str) -> None:
    """往控制台打一行；控制台已经没了（关窗）也不许抛。"""
    try:
        console.print(msg)
    except Exception:  # noqa: BLE001
        pass


def _parse_json(lines: list[str]) -> dict | None:
    """从 stdout 里取那**一行** JSON（容忍噪声：只认最后一个能解析的对象）。"""
    for ln in reversed(lines):
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    return None