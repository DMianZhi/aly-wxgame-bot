"""kit 底座：日志 / 结果收集 / 时钟 / 单实例锁（wb.kit 的 core 层）

2026-12-08 从 wb/kit.py 拆出（原单文件 1767 行）。对外统一从 `wb.kit` 使用，
子模块名带下划线不对外；kit.py 只做门面 re-export。
"""
from __future__ import annotations

import contextlib
import ctypes
import os
import sys
from pathlib import Path

try:
    from pyautogui import FailSafeException
except Exception:                        # 无 GUI 环境(离线自检/CI) 的占位，永不抛出
    class FailSafeException(Exception):  # type: ignore[no-redef]
        pass

from .cfg import APP_DIR, CONF

# ⚠ 时钟必须在这里「可替换」：离线自检用 kit.use_clock(shim) 把整个 kit 的时间打到虚拟时钟上。
#   其它子模块一律通过 `_c.time.xxx` 访问（不要自己 import time），否则 shim 管不到。
import time
__all__ = [
    "TH",
    "TH_STRICT",
    "TH_LOOSE",
    "_LOG_FH",
    "_LOG_PATH",
    "_LOG_ENABLED",
    "set_log",
    "use_clock",
    "FRAME_TTL",
    "_LAST_LOG_TS",
    "_FHD",
    "_EXIT_HOOKED",
    "_WATCHDOG_STARTED",
    "HANG_WARN",
    "open_case_log",
    "close_case_log",
    "log",
    "banner",
    "enable_crash_dump",
    "_install_exit_marker",
    "start_watchdog",
    "STEP_PREFIX",
    "STEP_MAX",
    "Result",
    "CURRENT",
    "note",
    "CaseTimeout",
    "nap",
    "now",
    "LOCKS_DIR",
    "_pid_alive",
    "single_instance",
]  # 2026-12-08 拆包后：子模块与门面都按此导出（含下划线私有名，语义同原单文件）

# ---------------------------------------------------------------- 阈值

TH = CONF.threshold      # 通用阈值(0.86)
TH_STRICT = 0.92         # 「领取/确定」这类多页同款键，抬阈值防串台
TH_LOOSE = 0.80          # 半透明弹层里的元素，分数略降

# ---------------------------------------------------------------- 日志

_LOG_FH = None          # 当前用例的日志落盘句柄（None = 不落盘）
_LOG_PATH: Path | None = None
_LOG_ENABLED = True     # False = 完全不落盘（离线自检会关掉，避免刷一堆 log）


def set_log(enabled: bool) -> None:
    """开关日志落盘（离线自检关掉，避免每份自检都刷一个 logs/*.log）。"""
    global _LOG_ENABLED
    _LOG_ENABLED = enabled

def use_clock(obj) -> None:
    """把 kit 的时钟整体换成 obj（需有 sleep/monotonic/time 三个方法）。

    ⚠ 所有子模块都经 `_c.time.xxx` 取时间，别在自己模块里 import time，
      否则这里换了时钟也管不到（离线自检的虚拟时钟就失效了）。
    """
    global time
    time = obj
FRAME_TTL = 0.45        # 截屏帧缓存时长(秒)；离线回放置 0 —— 回放帧是固化的, 缓存会跳帧

# ---------------------------------------------------------------- 崩溃/卡死留痕（2026-11-02）
# 背景: 快速进阶实跑两次「跑着跑着就没了」—— 日志停在半句话(10:13:05 一次点击那行),
#       没有 [fail] 异常、没有留证、Windows 事件日志里也没有 Application Error,
#       只靠现有日志**无法区分**是①原生崩溃(段错误/访问冲突) ②被外部杀掉 ③自己正常退出。
# 对策三件套(只取证, 不改用例行为): faulthandler 抓原生崩溃栈 / atexit 落「进程退出」/
#       静默看门狗在长时间无日志时把**全线程栈**写进日志(卡在 PrintWindow/SendInput 看得见)。
_LAST_LOG_TS = 0.0      # 最近一次 log() 的墙钟时间(看门狗用)
_FHD = None             # faulthandler 的输出句柄(进程级, 常开)
_EXIT_HOOKED = False
_WATCHDOG_STARTED = False
HANG_WARN = 120.0       # 连续这么久没日志 → 打一次栈(纯提示, 不杀进程)


def open_case_log(prefix: str = "") -> Path:
    """把后续 log() 同步写到 logs/<prefix>_<时间戳>.log，返回路径。

    ⚠️ 2026-10-15 加：之前日志**只写 stderr**，跑完就没了 —— 出问题时用户只能
       手贴屏幕上的几行，而我需要完整时间线才能定位（比如"两次返回间隔 12s"
       这种耗时异常必须看全文）。落盘后可直接 grep/对比。
       TUI(wbtui) 捕获的是子进程 stderr，无需改动；本函数只管落盘一份到文件。
    """
    global _LOG_FH, _LOG_PATH
    if not _LOG_ENABLED:
        return Path()
    # ⚠ 2026-10-17: **同一用例内已有打开的日志就复用**。
    #   跨窗口用例(community_reward)会为微信窗口再建一个 Screen(prefix="wx_"),
    #   它也会调本函数 —— 旧版在这里 close_case_log() 把游戏侧的日志**关掉换新建**,
    #   于是同一次运行被拆成 cr_*.log(游戏侧) + wx_*.log(微信侧) 两个文件,
    #   排查时必须拼两个文件才对得上时间线(实测踩到: 面板任务判定在 cr_ 里,
    #   微信侧动作在 wx_ 里)。用例收尾的 close_case_log 仍会正常关闭。
    if _LOG_FH is not None:
        return _LOG_PATH or Path()
    close_case_log()
    try:
        d = APP_DIR / "logs"
        d.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        name = f"{prefix or 'run'}_{stamp}.log".replace("__", "_")
        _LOG_PATH = d / name
        _LOG_FH = open(_LOG_PATH, "w", encoding="utf-8")
        _LOG_FH.write(f"# wb 用例日志  {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
    except Exception:                     # 落盘失败绝不阻断用例
        _LOG_FH, _LOG_PATH = None, None
    return _LOG_PATH or Path()


def close_case_log() -> None:
    """关闭日志文件（用例结束时可调；进程退出也会自动 flush/close）。"""
    global _LOG_FH
    if _LOG_FH is not None:
        try:
            _LOG_FH.close()
        except Exception:  # noqa: BLE001
            pass
        _LOG_FH = None


def log(msg: str, *, _step: bool = True) -> None:
    """统一日志 —— **一律写 stderr**，把 stdout 完整让给 --json 结果。

    （2026-10-10 改道：之前写 stdout，导致 --json 模式下 AI 侧无法
     `json.loads(stdout)`。终端里 stderr 照常可见，`2>&1` / `2>/dev/null` 可自由重定向。）

    副作用：_step=True 时，若本行是「语义节点」（以 ⚠/✗/✓/√/→ 开头），自动登记进
    --json 的 steps（v1 的零侵入做法，见 Result）。
    """
    # ⚠ 2026-11-02: stderr 已被关掉(TUI/终端被关、管道断开)时 print 会抛
    #   BrokenPipeError/OSError —— 旧版没人接 → 在 except 里再 log 又抛一次 →
    #   进程原地「闪退」、日志停在最后一行、连 [fail] 都留不下(这次排查踩的坑)。
    #   现在吞掉写 stderr 的失败，**日志继续落盘**，用例不受影响。
    global _LAST_LOG_TS
    _LAST_LOG_TS = time.time()
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    try:
        print(line, file=sys.stderr, flush=True)
    except (BrokenPipeError, OSError, ValueError):   # 父进程没了也别把用例带走
        pass
    if _LOG_FH is not None:               # 同步落盘一份（见 open_case_log）
        try:
            _LOG_FH.write(f"{line}\n")
            _LOG_FH.flush()
        except Exception:  # noqa: BLE001
            pass
    if _step and CURRENT is not None and msg.lstrip().startswith(STEP_PREFIX):
        ok = not msg.lstrip().startswith(("⚠", "✗"))
        CURRENT.add_step(msg, ok)


def banner(title: str, *, plan: str = "", dry: bool = False) -> None:
    log(f"=== {title} ===")
    if dry and plan:
        for line in plan.strip().splitlines():
            log(line)


def enable_crash_dump() -> None:
    """开 faulthandler：原生崩溃(段错误/访问冲突)时把 **C 栈**落进 logs/_faulthandler.log。

    为什么需要: 这类崩溃不走 Python 异常 → 没有 traceback、没有 atexit、也没有
    Windows 事件日志 → 现象就是「跑着跑着闪退、日志停在半句」。faulthandler 用
    信号/异常处理器在崩溃瞬间同步写栈, 是唯一能抓到这种死的常规手段。
    """
    global _FHD
    if _FHD is not None or not _LOG_ENABLED:
        return
    try:
        import faulthandler
        d = APP_DIR / "logs"
        d.mkdir(parents=True, exist_ok=True)
        _FHD = open(d / "_faulthandler.log", "a", encoding="utf-8", buffering=1)
        _FHD.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} "
                   f"进程启动 pid={os.getpid()} =====\n")
        faulthandler.enable(file=_FHD, all_threads=True)
    except Exception:  # noqa: BLE001  取证失败绝不影响被取证的对象
        _FHD = None


def _install_exit_marker() -> None:
    """atexit 落一行「进程退出」——**日志缺这行 = 进程不是自己退的**。

    这是「闪退」的判据: 正常结束/被中断/SystemExit 都会走到 atexit;
    被 taskkill、控制台被关、原生崩溃则不会 → 看下一条日志有没有这行就能定性。
    """
    global _EXIT_HOOKED
    if _EXIT_HOOKED:
        return
    _EXIT_HOOKED = True
    try:
        import atexit

        def _bye() -> None:
            try:
                log(f"··· 进程退出 atexit (pid={os.getpid()})", _step=False)
            except Exception:  # noqa: BLE001
                pass

        atexit.register(_bye)
    except Exception:  # noqa: BLE001
        pass


def start_watchdog(warn: float = HANG_WARN) -> None:
    """静默看门狗：连续 warn 秒没有日志 → 把**全线程栈**追加进用例日志。

    只为取证(卡在 native 调用 SendInput/PrintWindow/cv2 时普通日志看不见卡点),
    **绝不中断用例** —— 长时间静默也可能是合理等待(广告/战斗)。
    """
    global _WATCHDOG_STARTED
    if _WATCHDOG_STARTED or not _LOG_ENABLED:
        return
    _WATCHDOG_STARTED = True
    try:
        import threading
    except Exception:  # noqa: BLE001
        return

    def _loop() -> None:
        last_report = 0.0
        while True:
            time.sleep(5.0)
            gap = time.time() - _LAST_LOG_TS if _LAST_LOG_TS else 0.0
            if gap < warn or gap - last_report < warn:
                continue
            last_report = gap
            try:
                log(f"⚠ 看门狗: 已 {gap:.0f}s 无日志 → 打全线程栈定位卡点(不中断)",
                    _step=False)
                if _LOG_FH is not None:
                    import faulthandler
                    faulthandler.dump_traceback(file=_LOG_FH, all_threads=True)
                    _LOG_FH.flush()
            except Exception:  # noqa: BLE001
                pass

    try:
        threading.Thread(target=_loop, daemon=True, name="wb-watchdog").start()
    except Exception:  # noqa: BLE001
        _WATCHDOG_STARTED = False


# ---------------------------------------------------------------- 结果收集（--json）

# 「语义节点」前缀：这些开头的日志行自动进 steps（ok 判定：⚠/✗ 视为不顺利）
STEP_PREFIX = ("⚠", "✗", "✓", "√", "→")
STEP_MAX = 100      # steps 上限（防个别用例刷屏把 JSON 撑大）


class Result:
    """一次用例运行的机读结果 = --json 契约的载荷。

    零侵入用例：shots 由 Screen.shot() 自动登记；steps 由 log() 的语义节点行派生。
    用例若想主动补充更精确的节点，调 kit.note()。
    """

    def __init__(self, case: str, title: str, dry: bool, started: float):
        self.case = case
        self.title = title
        self.dry = dry
        self.started = started
        self.shots: list[str] = []
        self.steps: list[dict] = []
        self.error: str | None = None

    def add_shot(self, name: str) -> None:
        if name not in self.shots:
            self.shots.append(name)

    def add_step(self, text: str, ok: bool = True) -> None:
        if len(self.steps) >= STEP_MAX:
            return
        self.steps.append({"t": text.strip(), "ok": bool(ok)})

    def as_dict(self, ok: bool, code: int) -> dict:
        return {
            "case": self.case,
            "title": self.title,
            "ok": bool(ok),
            "code": int(code),
            "dry": self.dry,
            "dur": round(now() - self.started, 1),
            "shots": self.shots,
            "steps": self.steps,
            "error": self.error,
        }


CURRENT: "Result | None" = None     # run_case 运行期间指向本次收集器，其余时刻为 None


def note(text: str, ok: bool = True) -> None:
    """用例主动登记一个语义节点：正常记日志 + 进 --json 的 steps（避免被前缀规则漏掉）。"""
    log(text, _step=False)
    if CURRENT is not None:
        CURRENT.add_step(text, ok)


class CaseTimeout(RuntimeError):
    """用例总时长超限（看门狗）。"""


def nap(seconds: float) -> None:
    """等待（用例统一走这里；离线自检会把 sleep 变空转，避免真等）。"""
    time.sleep(seconds)


def now() -> float:
    """当前时间戳（秒）。用例里的等待/超时**一律走这里**，别直接 time.time()。

    离线自检把 wb.kit.time 换成带虚拟时钟的替身（selftest_kit._ShimTime）：它的
    sleep 不真睡、只把时长计入 vt，now() = 真实时间 + vt。于是「局内等 210 秒」
    这类靠时间推进的分支能在毫秒内跑完，而用例的判据逻辑一字不改。

    取法很讲究：真实 time 模块**没有** now 属性 → 落到 time.time()；替身有 → 走它的
    虚拟时钟。所以同一个 now() 在两种环境下都正确，不需要任何 if。
    """
    return getattr(time, "now", time.time)()


# ---------------------------------------------------------------- 单实例锁

LOCKS_DIR = APP_DIR / "shots"


def _pid_alive(pid: int) -> bool:
    """pid 对应进程是否还活着（Windows: OpenProcess 探测, 零依赖）。"""
    if pid <= 0:
        return False
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return False
    ctypes.windll.kernel32.CloseHandle(h)
    return True


@contextlib.contextmanager
def single_instance(name: str, ttl: float = 600.0, *, dry: bool = False):
    """同名用例互斥：已有实例在跑就退出（防重复花每日次数/重复领取）。

    锁 = shots/.<name>.lock，内容写 pid；超过 ttl 视为残留锁可接管（进程被 kill 等）。
    dry 模式不落锁（零副作用）。

    2026-10-12 补 pid 存活检测: 强杀(如 TUI Ctrl+C 停子进程)时 finally 不会跑,
    锁会残留 —— 旧逻辑在 ttl 内一律退出, 实测残留锁害得后续 3600s 全部 code=3
    (锁里 pid 24488 早已死亡)。现在 pid 已死 = 残留锁 → 立即接管, 不看年龄。
    """
    lock = LOCKS_DIR / f".{name}.lock"
    if dry:
        yield True
        return
    if lock.exists():
        # 这里比的是**文件 mtime**（真实世界的时间）→ 必须用真实时钟，不能用 now()
        # （离线自检下 now() 含虚拟偏移，会把锁年龄算错）
        age = time.time() - lock.stat().st_mtime
        try:
            old_pid = int(lock.read_text(encoding="utf-8").strip() or 0)
        except ValueError:
            old_pid = 0
        if _pid_alive(old_pid):
            if age < ttl:
                log(f"已有实例在跑(pid {old_pid}, 锁 {lock.name} 年龄 {age:.0f}s < {ttl:.0f}s) "
                    f"→ 退出，避免重复操作")
                yield False
                return
            log(f"锁已过期({age:.0f}s)但 pid {old_pid} 仍在 → 视为卡死, 接管")
        else:
            log(f"残留锁(pid {old_pid} 已退出, 年龄 {age:.0f}s) → 接管")
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(str(os.getpid()), encoding="utf-8")
    try:
        yield True
    finally:
        lock.unlink(missing_ok=True)


