"""用例运行时脚手架（kit）—— 所有 tools/cases/*.py 共用的底座。

一个用例只该写「本页怎么认、点哪里、什么算成功」，其余都是样板：本模块把样板收干净。

对外能力
    log / banner      统一日志前缀（[HH:MM:SS]）
    nap / now         统一等待与时钟（离线自检可整体打桩成虚拟时钟，别直接用 time.*）
    Screen            一次截屏批量匹配（含 _v2 变体 + TEMPLATE_MIN）、等页、点击、留证、判层
    single_instance   同名用例互斥（防两个实例各点一次 → 重复花次数）
    ad_flow           广告/免广告两种形态的通用状态机（跳过卡 → 播放 → 到账 → 关闭 → 领取）
    claim_if_present  「恭喜获得」→ claim_btn
    is_home/goto_home 首页判定（只用 stage_btn！nav_home 在子页也命中）+ 收尾回首页
    parse_args/run_case  统一 CLI（--dry/--max/--times/--no-back/--yes/--timeout）+ 用例入口

设计约束（踩过的坑，别改回去）
    * 模板匹配一律经 _bot.find_in_game / 本模块 look()，不要自己抄 match_adaptive，
      否则会漏掉 TEMPLATE_MIN（如 ad_rewarded 必须 ≥0.93，否则广告还在播就点关闭）。
    * 所有 bot 调用都走 `_bot.xxx` 属性访问，便于离线自检整体替换（monkeypatch）。
    * dry 模式零副作用：不点击、不写锁、不落截图（除非 force=True）。
    * --timeout 是**硬**看门狗：Screen 每次取帧前 tick，超时抛 CaseTimeout，
      由 run_case 统一留证 + 收尾回首页，避免用例卡死拖着不退出。
"""
from __future__ import annotations

import contextlib
import ctypes
import json
import os
import sys
import time
import weakref

try:                                     # 急停异常: 鼠标甩到屏幕角落时 pyautogui 抛出
    from pyautogui import FailSafeException
except Exception:                        # 无 GUI 环境(离线自检/CI) 的占位，永不抛出
    class FailSafeException(Exception):  # type: ignore[no-redef]
        pass
from dataclasses import dataclass, field
from pathlib import Path

from . import bot as _bot
from .cfg import APP_DIR, CONF, SHOTS_DIR

# ---------------------------------------------------------------- 阈值

TH = CONF.threshold      # 通用阈值(0.86)
TH_STRICT = 0.92         # 「领取/确定」这类多页同款键，抬阈值防串台
TH_LOOSE = 0.80          # 半透明弹层里的元素，分数略降

# ---------------------------------------------------------------- 日志

_LOG_FH = None          # 当前用例的日志落盘句柄（None = 不落盘）
_LOG_PATH: Path | None = None
_LOG_ENABLED = True     # False = 完全不落盘（离线自检会关掉，避免刷一堆 log）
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


# ---------------------------------------------------------------- 屏幕


class Screen:
    """游戏窗口的一层薄封装：一次截屏匹配多个模板 + dry 感知的点击。

    用法:
        sc = Screen(rect, dry=dry)
        hit = sc.find("turn_daily")        # 单模板
        st  = sc.look("turn_daily", "turn_paid")   # 一次截屏匹配多个(省截屏)
        sc.click(hit, "中心键")
        sc.wait("turn_claim", 30)
    """

    _LIVE: "weakref.WeakSet[Screen]" = weakref.WeakSet()   # 活着的实例（回放切帧时统一清缓存）

    @classmethod
    def drop_caches(cls) -> int:
        """让所有存活实例丢掉帧缓存（离线回放切帧用；返回清掉的实例数）。"""
        n = 0
        for sc in list(cls._LIVE):
            sc._invalidate()
            n += 1
        return n

    def __init__(self, rect, *, th: float = TH, dry: bool = False, prefix: str = "",
                 deadline: float | None = None, jitter: int = 2,
                 delay: tuple[float, float] = (0.12, 0.35)):
        self.rect = rect
        self.th = th
        self.dry = dry
        self.prefix = prefix          # 留证截图前缀: shots/_<prefix><tag>.png
        self.deadline = deadline      # 绝对时间戳；None = 不限时
        self.jitter = jitter
        self.delay = delay
        self.planned: list[tuple[str, int, int]] = []   # dry 模式记录的计划点击
        self.clicks: list[tuple[str, int, int]] = []    # 实跑记录
        self._frame = None           # 帧缓存（见 grab）
        self._frame_t = 0.0
        open_case_log(prefix)        # ⚠ 自动落盘 logs/<prefix>_<ts>.log（见 open_case_log）
        if _LOG_PATH is not None:    # 告知路径，方便跑完直接找文件
            log(f"日志落盘 → {_LOG_PATH}")
        self._miss_key = None        # 同帧负缓存 key（见 look）
        self._miss: set = set()
        Screen._LIVE.add(self)

    # ---- 取帧 / 匹配 ------------------------------------------------
    @property
    def w(self) -> int:
        """客户区宽（兼容 WinRect 对象与裸 tuple，离线自检用 tuple）。"""
        v = getattr(self.rect, "w", None)
        return int(v) if v else int(self.rect[2] - self.rect[0])

    @property
    def h(self) -> int:
        """客户区高（同上兼容）。"""
        v = getattr(self.rect, "h", None)
        return int(v) if v else int(self.rect[3] - self.rect[1])

    def _tick(self) -> None:
        if self.deadline is not None and now() > self.deadline:
            raise CaseTimeout("用例总时长超限")

    def grab(self, *, fresh: bool = False, ttl: float | None = None):
        """截取当前窗口画面（离线自检会替换掉 _bot.grab_window）。

        ⚠️ 2026-10-15 性能（用户反馈「没有 loading 却每步等 10 多秒」）：
           旧版**无缓存** —— `find`/`look` 每次调用都重新截屏，而 goto_home 一轮里
           is_home + 3 个弹窗检查 + 5 个返回键候选 = **20+ 次匹配**，每次都要重截。
           实测单次 grab_window 27ms + find_on_frame 111ms(多路径变体更多) →
           一轮 5s、日志里两次「返回」间隔 **12~14s**。
           → 同一批检查共用一帧（ttl 默认 0.45s），点击类动作会让缓存失效
             （见 _invalidate），所以不会看到"点完还拿旧帧"。
           ⚠ dry/回放模式**禁用缓存**：离线自检按帧序列回放，缓存会跳帧
             （selftest_kit 把 FRAME_TTL 置 0；局部置 `ttl=0` 也可）。
        """
        ttl = FRAME_TTL if ttl is None else ttl
        self._tick()
        if self.dry or fresh or ttl <= 0:
            return _bot.grab_window(self.rect)
        t = time.monotonic()
        if self._frame is not None and t - self._frame_t < ttl:
            return self._frame
        img = _bot.grab_window(self.rect)
        self._frame, self._frame_t = img, t
        return img

    def _invalidate(self) -> None:
        """丢弃帧缓存（点击/拖动后必须调，否则下一次检查会拿点击前的旧帧）。"""
        self._frame = None
        self._miss_key = None

    def look(self, *names: str, th: float | None = None, fresh: bool = False) -> dict:
        """一次截屏，批量匹配多个模板；返回 {name: (x, y, score) | None}。

        阈值取 max(th 或 self.th, TEMPLATE_MIN[name])，与 find_in_game 语义一致。

        fresh=True 强制重截（跳过 0.45s 帧缓存）—— 给「页面正在淡入/元素在动，
        需要多探几帧」的场景用（free_star 2026-10-22: 兑换页淡入瞬间金币只有 0.43）。

        ⚠️ 2026-10-15 性能：**同一帧内已查过且未命中**的模板直接返回 None（负缓存）。
           场景：goto_home 一轮里 is_home / dismiss_group_popup / close_ad_page /
           claim_if_present / 5 个返回键候选会**反复查同一批模板**，而每个模板的
           一次查找 = 4~5 个候选尺寸 × 多个变体的全图匹配（实测单帧约 0.2s/模板）。
           帧一换（grab 拿到新帧）或发生点击（_invalidate）就自动失效，不会脏读。
        """
        img = self.grab(fresh=fresh)
        floor = self.th if th is None else th
        key = (id(img), floor)      # 真机每次截屏都是新 ndarray → id 变即换帧
        if key != self._miss_key:      # 换帧 → 清空负缓存
            self._miss_key, self._miss = key, set()
        out: dict = {}
        for n in names:
            if n in self._miss:
                out[n] = None
                continue
            out[n] = _bot.find_on_frame(img, n, floor)
            if out[n] is None:
                self._miss.add(n)
        return out

    def find(self, name: str, th: float | None = None):
        """单模板查找；返回 (x, y, score) 或 None。"""
        return self.look(name, th=th)[name]

    def page(self, *names: str, th: float | None = None):
        """判页/判层：返回第一个命中的模板名（并记分），都没命中返回 None。"""
        st = self.look(*names, th=th)
        for n in names:
            if st[n] is not None:
                log(f"  页面={n} score={st[n][2]:.3f}")
                return n
        return None

    def find_any(self, names: tuple[str, ...] | list[str], th: float | None = None):
        """多模板查找，按给定顺序取第一个命中；返回 (hit, 模板名) 或 (None, None)。

        用于「同一目标有多个变体」的判定，如 free_star 的金币
        (ex_coin 本体 / ex_coin_v2 含红点) —— 本体优先。
        """
        st = self.look(*names, th=th)
        for n in names:
            if st[n] is not None:
                return st[n], n
        return None, None

    def wait(self, name: str, timeout: float, interval: float = 0.35, th: float | None = None):
        """等模板出现；超时返回 None。dry 不点击 → 不会跳页，只查一次。"""
        end = now() + timeout
        while True:
            hit = self.find(name, th=th)
            if hit is not None:
                return hit
            if self.dry:
                return None
            if now() >= end:
                return None
            time.sleep(interval)

    def wait_gone(self, name: str, timeout: float, interval: float = 0.35):
        """等模板消失；返回是否消失。dry 不点击 → 只查一次。"""
        end = now() + timeout
        while True:
            if self.find(name) is None:
                return True
            if self.dry:
                return False
            if now() >= end:
                return False
            time.sleep(interval)

    # ---- 动作 ------------------------------------------------------
    def click(self, hit, what: str, *, note: str = "") -> None:
        """点一个匹配结果。dry 模式只登记计划，不碰鼠标。"""
        x, y, score = hit[0], hit[1], hit[2]
        self.planned.append((what, x, y))
        if self.dry:
            log(f"[dry] 会点 {what} @({x},{y}) score={score:.3f}")
            return
        log(f"点击 {what} @({x},{y}) score={score:.3f}" + (f" · {note}" if note else ""))
        self.clicks.append((what, x, y))
        _bot.click_xy(x, y, self.jitter, self.delay, self.rect, False)
        self._invalidate()      # 画面已变 → 丢弃帧缓存(否则下次检查拿到点击前的旧帧)

    def click_at(self, x: int, y: int, what: str) -> None:
        """按坐标点（用于颜色判态等非模板定位的场景）。

        ⚠️ 这里吃的是**当前客户区坐标**：模板命中的坐标（match_adaptive 已反映射）
        以及像素检测算出来的坐标都必须走这里。手写的**基准坐标常量**请走 click_base。

        窗口外的坐标直接报错 —— 这正是「基准常量当客户区用」的典型后果
        （601 宽窗口下 x=740 落在窗外），以前会静默点空、只表现为「这个键没反应」。
        """
        if not (0 <= x <= self.w and 0 <= y <= self.h):
            raise ValueError(
                f"{what}: 客户区坐标 ({x},{y}) 落在窗口外 (客户区 {self.w}x{self.h})。"
                f"基准坐标常量请用 click_base / sc.roi")
        self.click((x, y, 1.0), what)

    def click_base(self, x: int, y: int, what: str) -> None:
        """按**基准坐标**点（845x1521 下标出来的常量），自动换算到当前客户区。

        基准坐标直接当客户区坐标用是错的：顶部标题栏 77px 不随窗口缩放，
        窗口越小偏得越离谱（601 宽时 x=740 直接点到窗口外）。详见 bot.ref_to_client。
        """
        self.click_at(*_bot.ref_to_client(x, y, self.w, self.h), what)

    def _by(self, y: int) -> int:
        """基准 y → 当前客户区 y（拖拽用；x 另算）。"""
        return _bot.ref_to_client(0, y, self.w, self.h)[1]

    def roi(self, x: int, y: int, w: int, h: int, img=None):
        """按**基准坐标**取当前帧的一块区域（像素判态/裁剪用），自动换算。

        img 传入可复用同一帧（一帧扫多处）。"""
        bx, by, bw, bh = _bot.ref_rect_to_client(x, y, w, h, self.w, self.h)
        return (self.grab() if img is None else img)[by:by + bh, bx:bx + bw]

    def tap(self, name: str, *, th: float | None = None, wait: float = 0.9,
            tries: int = 3, label: str | None = None) -> bool:
        """找模板 → 点 → 等页面反应；找不到就短暂重试（0.6s 一探）。

        重试是给「点吞」「动画未稳」用的；wait 是点完等下页的时间。
        返回是否点到（用例里的 tap/tap_xy 都收在这里，别再各写一份重试循环）。

        ⚠ 2026-10-16 提速: wait 1.6→0.9s。一次实跑(sadv_20261016-143144.log)里
          "点击 → 当前页面"的间隔普遍 7~8s, 其中固定 sleep 占大头; 而页面切换
          动画实测 <0.6s 就已稳(后续 page() 会重试判层)。
        """
        for _ in range(max(1, tries)):
            hit = self.find(name, th)
            if hit:
                self.click(hit, label or name)
                nap(wait)
                return True
            nap(0.6)
        log(f"✗ 未找到 {label or name}")
        return False

    def drag_base(self, x1: int, y1: int, x2: int, y2: int, **kw) -> None:
        """按**基准坐标**拖拽（两个端点都换算，与上方的 _by 同一口径）。

        拖拽是游戏交互（滑列表/拖战机），和点击一样只允许这一处换算。
        """
        _bot.drag_xy(*_bot.ref_to_client(x1, y1, self.w, self.h),
                     *_bot.ref_to_client(x2, y2, self.w, self.h), self.rect, self.dry, **kw)
        self._invalidate()

    def find_all(self, name: str, th: float | None = None, max_hits: int = 4,
                 gap_ratio: float = 0.8) -> list[tuple[int, int, float]]:
        """多命中的同款模板检测（如两卡美术一致），按 x 升序返回。

        NMS: 命中后把该区域涂黑再找，抑制半径 = 模板长边 × gap_ratio。
        用于「同名图标有多份、要逐个消费」的场景（寻宝双宝箱）。

        ⚠ 2026-10-18 两处修（否则 NMS 形同虚设，找到一份就再也找不到别的）:
          ① 涂黑后必须 `invalidate_scale_cache()` —— 缩放图缓存旧版本按 `id(帧)` 命中，
             原地涂黑它看不见（实测同一命中被返回 4 次，另外两张同款卡的键一个不中）。
          ② 涂黑半径用**模板长边**（原来取 max(shape) 是对的，但得跟候选空间对齐）——
             现在命中点已反映射回客户区，帧与命中同口径，直接涂黑即可。
        """
        import cv2

        from . import bot
        from .bot import _template_variants, match_adaptive

        floor = self.th if th is None else th
        tpl = _template_variants(name)[0]
        r = int(max(tpl.shape[:2]) * gap_ratio)
        canvas = self.grab().copy()
        hits: list[tuple[int, int, float]] = []
        for _ in range(max_hits):
            bot.invalidate_scale_cache()      # 帧被原地改过 → 缩放图缓存必须作废
            h = match_adaptive(canvas, tpl, floor)
            if h is None:
                break
            hits.append(h)
            cv2.rectangle(canvas, (h[0] - r, h[1] - r), (h[0] + r, h[1] + r), (0, 0, 0), -1)
        hits.sort(key=lambda x: x[0])
        return hits

    def drag_up(self, x: int | None = None, y_from: int = 1150, y_to: int = 650,
                steps: int = 10, hold: float = 0.15, settle: float = 1.0) -> None:
        """拟人分段上拖（把被遮挡的内容露出来）。dry 只登记计划。

        x 是客户区坐标(None = 窗口中心)；y_from/y_to 是**基准坐标**(当年在 845x1521 下标定)，
        会按当前窗口换算 —— 否则窗口一改矮(实测见过 1143)起点 y=1150 就落到窗外了。
        实测要点: 拖动前必须把游戏窗口置于前台（后台进程 moveTo 会静默失败）。
        """
        import pyautogui

        x = self.w // 2 if x is None else x
        y_from, y_to = self._by(y_from), self._by(y_to)
        self.planned.append((f"上拖 {y_from}->{y_to}", x, y_from))
        if self.dry:
            log(f"[dry] 会从 ({x},{y_from}) 上拖到 ({x},{y_to})")
            return
        _bot._ensure_foreground(self.rect)
        ax, y0, y1 = self.rect.x + x, self.rect.y + y_from, self.rect.y + y_to
        pyautogui.moveTo(ax, y0, duration=0.3)
        time.sleep(0.4)
        pyautogui.mouseDown()
        for i in range(1, steps + 1):
            pyautogui.moveTo(ax, y0 + (y1 - y0) * i // steps, duration=0.06)
            time.sleep(0.03)
        time.sleep(hold)
        pyautogui.mouseUp()
        time.sleep(settle)
        log(f"上拖 {y_from}->{y_to} 完成")

    def shot(self, tag: str, *, force: bool = False, fresh: bool = False) -> Path | None:
        """留证截图 → shots/_<prefix><tag>.png（dry 默认不落盘）。

        fresh=True 强制**新截一帧**，不吃 0.45s 帧缓存。给「证据帧必须等于判定帧/当前画面」
        的场景用：claim_activity 2026-10-27 就是留证拍到了点击前的首页、而判定说的是面板
        上的灰钮，证据和结论对不上，白查了一轮。
        """
        if self.dry and not force:
            log(f"[dry] 会留证截图 shots/_{self.prefix}{tag}.png")
            return None
        import cv2  # 仅落盘时需要

        out = SHOTS_DIR / f"_{self.prefix}{tag}.png"
        cv2.imwrite(str(out), self.grab(fresh=fresh))
        log(f"留证截图 {out.name}")
        if CURRENT is not None:      # --json 契约: 留证截图自动进 shots（零侵入用例）
            CURRENT.add_shot(out.name)
        return out


def open_screen(*, dry: bool = False, th: float = TH, prefix: str = "",
                timeout: float | None = 900.0) -> Screen:
    """定位游戏窗口并返回 Screen；找不到窗口抛 RuntimeError。"""
    rect = _bot.find_game_window(CONF.title_keyword, CONF.process_name)
    if rect is None:
        raise RuntimeError("找不到游戏窗口（游戏没开或标题变了）")
    log(f"窗口 {rect}")
    return Screen(rect, th=th, dry=dry, prefix=prefix,
                  deadline=None if timeout is None else now() + timeout)


# ---------------------------------------------------------------- 首页


HOME_MARK = "stage_btn"     # 首页专属标志（nav_home 在寻宝/兑换/转盘子页也命中，不能用）
BACK_KEY = "ral_back"       # 子页通用返回键
HOME_CLOSE = "gd_close"     # 子页面板右上 X（面板类页面）
HOME_NAV = "nav_home"       # 「回首页」直达键（寻宝 hub 等页没有 ral_back, 只有它）
# 子页返回键同款兄弟(2026-10-11 补): 仓库/装备系页面**没有** ral_back/nav_home,
# 只有自己那款返回键 —— quick_advance 收尾因此被留在背包页, 连累下一个用例
# (friend_stamina 起点错乱)。goto_home 的后续候选。
BACK_KEY_MORE = ("eq_back", "wc_res_back", "vk_back", "cg_close", "gd_close")

# ⚠ 2026-10-25 新增: 「没有返回键的模态框」的通用右上 X。
#   实况: 快速进阶面板上点错弹「所选经验材料不足，无法快速进阶」(只有「选择经验」/
#   「快速扫荡」两个键 + 右上 X)，用例收尾时 goto_home 找不到真返回键 → 点了 0.906 的
#   假阳性(页面纹丝不动) → 停手把游戏**留在这个模态框上** → 后面 6 个用例一开跑就
#   「认不出的页面 → 中止」(2026-10-25 02:12~02:21 整批 code=1 就是这么来的)。
#   该 X 实测被 boss_flash_close 0.990 / sweep_close 0.992 命中。
POPUP_X = ("boss_flash_close", "sweep_close")
POPUP_X_TH = 0.93            # 偏高: 只在真有 X 图标时才点，免得把普通页面戳坏
# ⚠ 2026-10-15: 补 vk_back(秘钥工坊/虚空裂隙链) / cg_close(社区奖励面板X) /
#   gd_close(子页面板X) —— 这些子页/面板**有自己的**返回键或关闭键,
#   ral_back/nav_home 都不命中 → goto_home 无键可点 → 「找不到返回键, 停手」
#   → 游戏被留在该页 → **后续所有用例连坐**(用户反馈"一个用例又把后续的全部卡了")。


def _sig_of(img):
    """一帧的粗指纹(降采样均值, 只用来判断"画面有没有变")。"""
    if img is None or img.size == 0:
        return None
    h, w = img.shape[:2]
    step_y, step_x = max(1, h // 24), max(1, w // 24)
    return img[::step_y, ::step_x].astype("float32").mean(axis=(0, 1))


def _page_sig(sc: Screen):
    """页面粗指纹(仅用于判断"有没有换页", 不追求精确)。

    ⚠ 用途: goto_home 的 stuck 判定。旧版"点过 BACK_KEY 但没回首页"就算 stuck,
       但**逐层返回**(秘钥工坊→虚空裂隙→关卡页→首页)中间每一层都"没到首页",
       于是第一次点击后就被判假阳性、后面只用 nav_home —— 而那些子页 nav_home
       不生效 → 死循环 5 次、白耗 40s 后停手。(2026-10-15 用户日志实测)
    """
    return _sig_of(sc.grab())


def _sig_changed(a, b, tol: float = 6.0) -> bool:
    """两个页面指纹是否明显不同(阈值经验值: 同页噪声 <2, 换页 >15)。"""
    if a is None or b is None:
        return False
    return float(abs(a - b).max()) > tol


def is_home(sc: Screen) -> bool:
    return sc.find(HOME_MARK) is not None


GROUP_POPUP_JOIN = "grp_join"   # 首页常显弹窗「无尽限时小组赛」的「立即参加」
GROUP_POPUP_X = "grp_x"         # 其右上角 X（等同「稍后参与」，不花钱、不消耗次数）
GROUP_POPUP_LATER = "grp_later" # 其左下「稍后参与」

# ⚠ 2026-10-28 新增: 「无尽限时小组赛」结算排行页（真帧 fixtures/_grp_rank_page.png）。
#   该页**既不是首页、也没有任何返回键**（实测 stage_btn 0.378 / ral_back 0.667 /
#   nav_home 0.513 / eq_back 0.532 / cg_close 0.732 / gd_close 0.633 / grp_x 0.797<0.93）
#   —— 唯一出口是页底「领取奖励」黄键。不点它 → goto_home 空转 5 轮(~57s)后
#   「找不到返回键，停手」，游戏被留在该页 → **后面所有用例连坐**。
#   2026-10-28 09:10~09:19 实测: 无尽模式收尾回首页后游戏自动弹出本页，
#   act/rw/cr 三条用例全部 code=1（5 张留证帧逐像素差 <1%，确认停在同一页）。
GROUP_RANK_TITLE = "grp_rank_title"   # 本页页标「无尽限时小组赛」（判页证据）
GROUP_RANK_CLAIM = "grp_rank_claim"   # 本页页底「领取奖励」（唯一出口 + 点击目标）
# ⚠ 2026-11-23 新增: 周一「本周超频装备」弹窗（真帧 shots/_wk_hyper_popup.png）。
#   周一随无尽挑战赛刷新，游戏会**叠两层**弹窗：底层「无尽挑战赛」（稍后参与/立即参加，
#   与小组赛同一壳），上层再压一张「本周超频装备」装备预告 —— 它把 grp_x 的位置
#   整个盖住，dismiss_group_popup 旧的「点 grp_x」够不到也关不掉 → 扫荡被双层弹窗卡死。
WK_HYPER_TITLE = "wk_hyper_title"   # 弹窗标题「本周超频装备」（判层证据，白字紫底）
WK_HYPER_GOTIT = "wk_hyper_gotit"   # 「知道了」黄键（点击目标）
# ↑ 2026-10-25 补: 弹窗**盖在快速扫荡面板上**时，「立即参加」的底色跟首页版不同，
#   实测分数掉到 0.83（模板含按钮周围的原背景）→ 旧的「立即参加 + X 双条件」判否，
#   于是 sweep_stage 英雄模式第 3 轮导航失败退场，当天还剩 3 次双倍奖励没用掉。
#   「稍后参与」是纯渐变蓝钮，跨底色稳定（同一帧 0.97+）→ 三选一的第二个身份证据。


def dismiss_group_popup(sc: Screen) -> bool:
    """关掉首页常显的「无尽限时小组赛」自动弹窗。

    ⚠ 这不是可选优化：该弹窗会盖住首页标志(stage_btn)与通用返回键，导致
      is_home() 判否 + goto_home() 找不到返回键直接 "停手" —— 2026-10-09 实测
      boss_mode 收尾与 sweep_stage 收尾都因此卡住（活动开启后会周期性自动弹）。
    判据（避免误关其它弹窗）：右上角 X ≥0.93，**且**「立即参加 / 稍后参与」任一 ≥0.90。
    「且」不能省：X 是一张通用白 ✕，单看它会误关设置页/详情页。
    ⚠ 2026-10-25：弹窗盖在扫荡面板上时「立即参加」只 0.83 → 加「稍后参与」当第二证据
      （见 GROUP_POPUP_LATER 注释）。
    """
    # ⚠ 2026-11-23（周一实测）：周一随无尽挑战赛刷新会**先叠一层「本周超频装备」**，
    #   它把 grp_x 盖住 → 必须先点「知道了」剥掉上层，再回到原判据关下层
    #   （标题+黄键双证据：「知道了」与「领取奖励」等黄键同构，单看会串台）。
    hyper = sc.look(WK_HYPER_TITLE, WK_HYPER_GOTIT, th=0.90)
    if hyper.get(WK_HYPER_TITLE) is not None and hyper.get(WK_HYPER_GOTIT) is not None:
        sc.click(hyper[WK_HYPER_GOTIT], "关闭「本周超频装备」弹窗(知道了)")
        time.sleep(0.8)
        return True            # 下层「无尽挑战赛」留给调用方的重试循环按原判据关
    st = sc.look(GROUP_POPUP_JOIN, GROUP_POPUP_LATER, GROUP_POPUP_X, th=0.90)
    x = st.get(GROUP_POPUP_X)
    if x is None or x[2] < 0.93:
        return False
    if st.get(GROUP_POPUP_JOIN) is None and st.get(GROUP_POPUP_LATER) is None:
        return False
    sc.click(x, "关闭「无尽限时小组赛」弹窗(稍后参与)")
    time.sleep(0.8)
    return True


def claim_group_rank(sc: Screen, *, th: float = TH_STRICT) -> bool:
    """「无尽限时小组赛」结算排行页 → 点页底「领取奖励」离开该页。

    为什么必须单列一条（不能靠通用返回键）:
      该页没有 stage_btn(0.378)/ral_back(0.667)/nav_home(0.513)/grp_x(0.797<0.93)
      → goto_home 无键可点，空转 5 轮后「停手」，把游戏留在该页 →
      **后面所有用例连坐**（2026-10-28 09:10~09:19 act/rw/cr 三连 code=1 的根因）。
      触发时机: 无尽模式收尾回到首页后，游戏会**自动弹出**本页（小组赛结算）。

    判据是**双证据**（页标 + 页底黄键）: 「领取奖励」四个字在活动页/奖励中心也有，
      单看它会误点；页标「无尽限时小组赛」是该页独有（负例最高 0.643）。
    单击是纯领奖，不消耗次数、不花钱；领完通常会弹「恭喜获得」，
      由 goto_home 的 claim_if_present 接手。
    """
    st = sc.look(GROUP_RANK_TITLE, GROUP_RANK_CLAIM, th=th)
    title, btn = st.get(GROUP_RANK_TITLE), st.get(GROUP_RANK_CLAIM)
    if title is None or btn is None or title[2] < th or btn[2] < th:
        return False
    sc.click(btn, "领取小组赛奖励(离开结算页)")
    return True


def _popup_x(sc: Screen):
    """找「没有返回键的模态框」右上角 X（见 POPUP_X 注释）；没有就返回 None。"""
    st = sc.look(*POPUP_X)
    best = None
    for nm in POPUP_X:
        h = st.get(nm)
        if h is not None and h[2] >= POPUP_X_TH and (best is None or h[2] > best[2]):
            best = h
    return best


def goto_home(sc: Screen, *, tries: int = 5, wait: float = 0.7) -> bool:
    """尽力回首页：点通用返回键，直到首页标志出现。dry 模式只记录。

    2026-10-10 补 nav_home 回退: 寻宝 hub 等页**没有** ral_back(只有「回首页」直达键)
    → 旧版回不去、游戏被留在半路，下一个用例起点错乱(free_rally/ free_treasure 全被
    连累)。ral_back 找不到就试 nav_home(子页 0.975+, 首页标志 stage_btn 已先行拦截)。
    2026-10-11: 找不到返回键不再立即放弃 —— 领取/转场动画期间所有键都检不到
    (claim_reward 收尾实测: 2s 后页面自己就回首页了) → 等一拍再找, 连续找不到才停手。
    2026-10-11 再修: BACK_KEY 点击无效就换 nav_home —— 寻宝 hub 的底部页签布局
    没有真返回键, ral_back 在 (728,1439) 假命中 0.967 实际是页签栏(free_treasure
    收尾连点 5 次全在切页签, 死活出不去; nav_home (86,216) 0.980 才是正路)。
    """
    stuck = False     # 上层键点过但**页面毫无变化**(命中可能是当前页的假阳性)
    last_sig = None   # 上次点击**前**的页面指纹(用于判断这次点击是否真起作用)
    for i in range(tries):
        if is_home(sc):
            if i:
                log("已回首页")
            return True
        if dismiss_group_popup(sc):
            stuck = False
            continue
        if close_ad_page(sc):      # 广告页(看完没关) → 点「关闭」；不处理就找不到返回键、直接停手
            stuck = False
            continue
        if claim_if_present(sc):   # 「恭喜获得」结算页 → 点「领取」(不领也是死路: 没返回键)
            stuck = False
            continue
        if claim_group_rank(sc):   # 「无尽限时小组赛」结算页 → 点「领取奖励」(该页无任何返回键)
            stuck = False
            time.sleep(wait)
            continue
        if sc.dry:
            log(f"[dry] 会点 返回键({BACK_KEY}) 回首页")
            return True
        # ⚠ 关键(2026-10-15): 只要**页面变了**就说明上一下点击有效 ——
        #   逐层返回时中间每一层都"不在首页", 不能因此判成假阳性而弃用 BACK_KEY。
        sig = _page_sig(sc)
        if _sig_changed(last_sig, sig):
            stuck = False
        if stuck:
            # 上一拍点了页面**毫无变化** → 大概率是「既没返回键、页面也认不出」的模态框
            # (如「所选经验材料不足」) → 试通用右上 X（只在卡住时才多花这一次抓屏匹配）
            x = _popup_x(sc)
            if x is not None:
                last_sig = sig
                sc.click(x, "关闭弹窗(通用 X)")
                time.sleep(wait)
                continue
        # ⚠ 性能: sc.find 每次都会**重新抓屏**, 旧版这里 5 个候选各抓一次 × 5 轮
        #   = 25 次全图匹配 → 实测每个用例开头白耗 **50s**。改用 look 一次抓屏批量查。
        cands = (HOME_NAV, *BACK_KEY_MORE) if stuck else (BACK_KEY, HOME_NAV, *BACK_KEY_MORE)
        st = sc.look(*cands)
        back = None
        for nm in cands:          # 按优先级取第一个命中(BACK_KEY 优先)
            if st.get(nm) is not None:
                back = st[nm]
                break
        if back is None:
            if i >= tries - 1:
                sc.shot("goto_home_stuck")     # ⭐ 留证: 下次能看清到底卡在哪页
                log("[warn] 找不到返回键，停手（请手动回首页）")
                return False
            time.sleep(wait)
            continue
        last_sig = sig       # 记住"点击前"的指纹
        sc.click(back, f"返回(第{i + 1}次)")
        stuck = True
        time.sleep(wait)
    return is_home(sc)


# ---------------------------------------------------------------- 起跑护栏

SETTLE_TIMEOUT = 2.4     # 等画面静下来的上限(秒)
SETTLE_MIN = 0.7         # 至少等这么久(转场动画通常 1~2s, 太短等于没等)
SETTLE_INTERVAL = 0.28   # 取样间隔


def settle(sc: Screen, *, timeout: float = SETTLE_TIMEOUT, min_wait: float = SETTLE_MIN,
           interval: float = SETTLE_INTERVAL, tol: float = 6.0) -> bool:
    """用例起跑护栏：**等游戏画面静下来**再开始判页/点击。

    为什么必须有(2026-10-22 批量跑四条用例连挂的根因):
      每条用例是独立子进程，上一条跑完立刻起下一条(间隔常常只有 0.5~1.5s)，
      而游戏在「点返回/跳页」后的入场动画期间会**吞掉单击** —— 模板照样命中
      (动画中间帧、半透明遮罩下 UI 都已画出来)，于是「点了没反应」被记成用例失败；
      手动单跑时用户启动前游戏早已静止，所以**单跑必过、连跑偶挂**。

    顺带先关首页的「无尽限时小组赛」自动弹窗：它半透明盖住首页，阶段标志
      (stage_btn)掉到 0.5 以下而 nav_home 仍 0.96 → 判层直接变"?"(guild_donate 实测)。

    返回是否等到了「连续两帧一致」。等不到(首页视频 banner 一直在动)也不算错，
    只是白等到 timeout —— 那点时间比起整条用例返工便宜得多。dry/离线回放不跑。
    """
    if getattr(sc, "dry", False):
        return True
    # 离线回放（selftest_kit 把 wb.kit.time 换成带虚拟时钟的 _ShimTime）：
    # 帧是**固化的**，没有入场动画可等，反复截同一帧只是白烧 CPU
    # （实测 guild_donate_selftest 因此从 ~60s 涨到 110s）。
    if hasattr(time, "vt"):
        return True
    t0 = now()
    try:
        if dismiss_group_popup(sc):
            log("起跑前先关掉首页活动弹窗（无尽限时小组赛）")
    except Exception as e:                    # 点击护栏/模板异常都不该挡住用例起跑
        log(f"[warn] 起跑关弹窗失败: {type(e).__name__}: {e}")
    prev = None
    stable = False
    while True:
        img = sc.grab(fresh=True)
        sig = _sig_of(img)
        waited = now() - t0
        if prev is not None and waited >= min_wait and not _sig_changed(prev, sig, tol):
            stable = True
            break
        if waited >= timeout:
            break
        prev = sig
        time.sleep(interval)
    if not stable:
        log(f"画面持续变化（视频 banner/转场）→ 等到 {timeout:.1f}s 上限即开跑")
    return stable


# ---------------------------------------------------------------- 通用弹窗流程

AD_SKIP = "jump_no"          # 跳过卡弹窗 → 选「不使用」
AD_REWARDED = "ad_rewarded"  # 奖励到账（≥ rewarded_min 才算确认播完；默认只信 look 闸门）
AD_CLOSE = "ad_close"
# 「暂未获得奖励 / 是否继续观看视频」确认框的「放弃」键（2026-10-15）
#   广告没满就点了「关闭」→ 微信弹这个**模态框**盖住广告页；不点它、只反复点右上「关闭」
#   实测 13 次全无效、卡死 83.8s（星际探索 free_explore 现场）。「继续」= 接着看视频，不点。
AD_GIVEUP = "ad_giveup"
CLAIM = "claim_btn"
# 广告**最长时长**（用户口径 2026-11-04 再次确认: ≤35s）。
#   * 超过它还没等到「已获得奖励」→ 说明这皮肤压根不显示该标记，只凭「关闭」关；
#   * 连「关闭」模板都认不出来（又换皮）→ 按固定位盲点（见 AD_CLOSE_FIXED），
#     绝不把「再等等」变成「白等到 timeout」。
AD_FALLBACK_AT = 35.0
AD_CLOSE_FIXED = (60, 131)   # 距**右边缘** 60px、距**顶部** 131px（见 ad_close_pos）
AD_BLIND_TRIES = 3           # 固定位盲点最多几次（点击可能被游戏/浮层丢掉）
AD_BLIND_GAP = 3.0           # 两次盲点之间的最小间隔(秒)
# 「关闭」点了没反应 → 换点重试（2026-11-05 奔奔王国可玩广告皮肤）。
#   病根: 那套皮肤的药丸**半透明透树**，颜色变体全灭（ad_close 0.712 / v3 0.712），
#   唯一过闸的是 ad_close_v4 —— 一张 **20x28 的单字「闭」** 裁图，中心落在 (798,134)，
#   比各皮肤实测可点的 764~784 偏右 16~34px → 连点 8 次全被吞、白转 3 分钟。
#   （新裁 ad_close_v6 让这点能认出来；这里再加一道与坐标无关的保险:
#    点完「关闭」过 AD_RETRY_AFTER 秒广告层还在 = 点空 → 换**另一个点**再点。）
AD_RETRY_AFTER = 2.5         # 点「关闭」后多久复查是否生效(秒)
AD_RETRY_TRIES = 2           # 「关闭」疑似被吞 → 换点重试的最多次数


def ad_close_pos(w: int) -> tuple[int, int]:
    """广告「关闭」按钮的**固定像素位**（原生浮层不随游戏画布缩放）。

    实测各皮肤药丸中心（距右边缘):
        824x1507「试玩已结束」新皮肤 (772,134) → w-52
        828x1509 同上（用户截图）  (762,133) → w-66
        834x1507 旧皮肤            (786,128) → w-48
        815x1507 旧皮肤            (762,129) → w-53
    → 药丸宽 ~95px、中心在 w-48~w-66 之间抖（浮层按视口定位，与窗口宽度非线性）；
      取 **w-60** 对上述四种都落在药丸内，所以模板全失配时就点这里。
    老代码写死 w-55/125 也是同理，收进函数免得各用例各写一套。
    """
    return max(1, w - AD_CLOSE_FIXED[0]), AD_CLOSE_FIXED[1]


# 「已获得奖励」的**高置信**阈值（想要「确认播完」才动手的调用方用它）。
#   注意它不是默认值: 实测有的到账帧只有 0.885（_ad_zhongan_endcard.png）—— 拿 0.93
#   当默认闸门会把**真的到账**判成「还没播完」，白等到 35s 才关。
#   反过来 0.93 也拦不住「字幕蹭分」（欧派皮肤 0.9159 一直挂着），所以低分只是**不确认**，
#   靠 AD_FALLBACK_AT 的时间兜底收尾。
AD_REWARDED_MIN = 0.93


class AdWatch:
    """广告层判层的**唯一事实源**（2026-11-04 从四处抄写里抽出来）。

    调用方保留自己的循环、自己的 look() 名单、自己的业务分支，只把「这一拍该点哪」
    交给本类；`step()` 自己执行点击并返回处置名，调用方据此决定后续业务动作。

    为什么这么切: 三个自写链路（free_explore / free_treasure / sweep_stage）的控制流
      必须留在本地 —— 它们要在**同一次** look() 里连带读业务标志（面板/金宝箱/恭喜弹窗），
      而一次 look 实测 4~5s，拆成两次探针会让等广告的时间翻倍。但**策略**没有任何理由抄三份:
      2026-11-04 改「35s + 固定位兜底」时改了四处，其中一处（free_treasure 的 ">60s 只告警"）
      差点漏掉；更早的病根是三个副本都**没有**「暂未获得奖励」确认框分支（只有 kit 有）
      → 一旦那种模态框弹出，副本只会看到「啥都没有」然后傻等到 timeout 判整轮失败。

    策略（按优先级，均与皮肤无关）:
        1. 「暂未获得奖励」确认框 → 点「放弃」（模态框盖住一切，不点它点什么都没用）
        2. 跳过卡弹窗 → 点「不使用」（保道具）
        3. 「恭喜获得」领取键 → 点「领取」（claim_first=False 时先关广告，见下）
        4. 「已获得奖励」命中且分数 ≥ rewarded_min 时「关闭」在 → 点「关闭」
           （默认 rewarded_min=0 = 只信 look() 的 0.86 闸门；实测到账帧有低到 0.885 的）
        5. 只有「关闭」且已等满 AD_FALLBACK_AT(35s) → 点「关闭」（这皮肤不显示该标记）
        6. 一个标志都认不出（又换皮）、业务页也不在、已满 35s → 按固定位盲点「关闭」
           最多 AD_BLIND_TRIES 次、间隔 ≥ AD_BLIND_GAP。安全闸: 「已获得奖励」或
           「领取」在场时**绝不盲点** —— 盲点落点 (w-60,131) 正好是弹窗右上角的 X
           （模拟城市那种关闭键被盖住的皮肤，盲点会把待领的奖励刷掉）。
        7. 点完「关闭」过 AD_RETRY_AFTER(2.5s) 广告层**还在** → 判「点击被吞」，
           换一个落点再点（固定位 → 模板命中中心），最多 AD_RETRY_TRIES 次。
           （2026-11-05 奔奔王国皮肤: 单字变体 _v4 的落点偏右 16~34px，连点 8 次全空；
            业务页已回或广告层已消失时**不**重试，防把业务弹窗再点一遍。）

    claim_first: free_treasure 是 claim_first=False（「恭喜获得」与「关闭」同时在场时先关广告，
      那是它 2026-10-11 实跑验证过的顺序）；其余链路用默认 True。
    """

    def __init__(self, *, claim: str = CLAIM, rewarded_min: float = 0.0,
                 claim_first: bool = True, settle: float = 1.0) -> None:
        self.claim = claim
        # 0 = 只信 look() 的闸门（ad_flow 历来的行为: 见到「已获得奖励」+「关闭」就点关）。
        #   要更保守就传 AD_REWARDED_MIN(0.93) —— 分数不够时等到 AD_FALLBACK_AT 再关。
        self.rewarded_min = rewarded_min
        self.claim_first = claim_first
        self.settle = settle            # 「放弃」后等模态框消失
        self.t0 = now()
        self.blind_left = AD_BLIND_TRIES
        self.seen_ad = False            # 本次流程里是否**见过**广告层（早退判据用）
        self.last_action = self.t0      # 最后一次可操作标志出现的时刻（早退计时用）
        self.close_at: float | None = None          # 上次点「关闭」的时刻（换点重试用）
        self.close_point: tuple[int, int] | None = None   # 上次点「关闭」的落点
        self.close_retry = AD_RETRY_TRIES           # 换点重试余额

    # ---- 给调用方用的探针 ----------------------------------------
    def flags(self) -> tuple[str, ...]:
        """这一层要 look 的模板名 —— 调用方再自己加业务标志。"""
        return (AD_GIVEUP, AD_SKIP, self.claim, AD_REWARDED, AD_CLOSE)

    @property
    def elapsed(self) -> float:
        return now() - self.t0

    @property
    def blind_exhausted(self) -> bool:
        return self.blind_left <= 0

    # ---- 点击「关闭」（带落点留档，供换点重试用） ------------------
    def _click_close(self, sc: Screen, hit, what: str, *, retry: bool = False) -> None:
        """点「关闭」并记住落点 —— 下一次同层复查才知道「刚才点的是哪儿」。"""
        sc.click(hit, what)
        self.close_at = now()
        self.close_point = (int(hit[0]), int(hit[1]))
        if retry:
            self.close_retry -= 1

    def _alt_close_point(self, sc: Screen, st: dict, *,
                         page_here: bool = False) -> tuple[int, int] | None:
        """上次点「关闭」被吞了 → 返回一个**不同的**落点；否则 None。

        ⚠ 只在「广告层仍在场」时触发（关闭/已获得奖励/领取任一命中）:
          广告层已经没了说明点击生效了，换点重试会把业务弹窗再点一遍。
        ⚠ 业务页已经回来也不再点（此时广告层模板多半是**假阳性**）。
        落点顺序: 固定位 ad_close_pos()（各皮肤都在药丸内）→ 本轮模板命中中心
          （与上次落点差得太近就放弃，避免原地连点）。
        """
        if self.close_at is None or self.close_retry <= 0:
            return None
        if now() - self.close_at < AD_RETRY_AFTER:
            return None
        if page_here:
            return None
        x = st.get(AD_CLOSE)
        # ⚠ 药丸都认不出来时**不**重试: 盲点会落到广告正文上（同 AD_BLIND 的安全闸）。
        #   只有「已获得奖励」在场（关闭键被盖住）的皮肤也不碰 —— 那是设计上的等待态。
        if x is None:
            return None
        last = self.close_point or (0, 0)
        # 候选只认「关闭」这个按钮: 固定位 → 本轮 ad_close 命中中心。
        #   ⚠ 不能拿 ad_rewarded（「已获得奖励」是**徽标不是按钮**，实测回放到
        #     (264,134) 的左上角字上）—— 换点换到徽标上等于白点一次。
        for pt in (ad_close_pos(sc.w), (int(x[0]), int(x[1]))):
            # 只要**不是同一个像素**就值得再点（药丸内换一小段；±3px 以内视为原地）
            if abs(pt[0] - last[0]) + abs(pt[1] - last[1]) > 3:
                return pt
        return None

    # ---- 判层 ----------------------------------------------------
    def step(self, sc: Screen, st: dict, *, page_here: bool = False) -> str:
        """看广告层这一拍该干什么；会**自己点击**。返回处置名。

        'giveup' | 'skip' | 'claim' | 'close' | 'close_force' | 'close_retry'
        | 'blind' | 'idle'
        """
        g, s = st.get(AD_GIVEUP), st.get(AD_SKIP)
        c, r, x = st.get(self.claim), st.get(AD_REWARDED), st.get(AD_CLOSE)
        if any(v is not None for v in (g, s, c, r, x)):
            self.seen_ad = True
        if any(v is not None for v in (g, s, c, x)):        # 「已获得奖励」不算可操作
            self.last_action = now()
        el = self.elapsed
        done_rewarded = r is not None and r[2] >= self.rewarded_min

        if g is not None:
            sc.click(g, "放弃(未获得奖励确认)")
            time.sleep(self.settle)
            return "giveup"
        if s is not None:
            sc.click(s, "不使用(跳过卡)")
            return "skip"

        # 上一拍点了「关闭」但广告层还在（点击被吞）→ 换一个点再点（2026-11-05）
        alt = self._alt_close_point(sc, st, page_here=page_here)
        if alt is not None:
            log(f"  「关闭」点空了（{now() - (self.close_at or now()):.1f}s 画面没动）"
                f" → 换点重试 @{alt}(剩 {self.close_retry} 次)")
            self._click_close(sc, (alt[0], alt[1], 0.0), "广告关闭(换点重试)", retry=True)
            time.sleep(1.1)
            return "close_retry"

        # 领取 / 关闭 的先后: 两者同时在场 = 广告其实已经结束（原生浮层只是还没收），
        #   默认先点「领取」（ad_flow 跑了两个月的顺序）；free_treasure 反过来。
        if self.claim_first:
            if c is not None:
                sc.click(c, "领取")
                time.sleep(1.4)
                return "claim"
            if done_rewarded and x is not None:
                self._click_close(sc, x, "广告关闭")
                time.sleep(1.1)
                return "close"
            if x is not None and el >= AD_FALLBACK_AT:
                log(f"  「已获得奖励」始终未出现(皮肤差异) → 仅凭「关闭」关广告(t={el:.0f}s)")
                self._click_close(sc, x, "广告关闭(兜底)")
                time.sleep(1.1)
                return "close_force"
        else:
            if c is not None:
                if x is not None:
                    self._click_close(sc, x, "广告关闭")
                    time.sleep(0.8)
                    return "close"
                sc.click(c, "领取")
                time.sleep(0.8)
                return "claim"
            if done_rewarded and x is not None:
                self._click_close(sc, x, "广告关闭")
                time.sleep(1.1)
                return "close"
            if x is not None and el >= AD_FALLBACK_AT:
                log(f"  「已获得奖励」分数长期不足 → 仅凭「关闭」关广告(t={el:.0f}s)")
                self._click_close(sc, x, "广告关闭(兜底)")
                time.sleep(1.1)
                return "close_force"

        if (r is None and x is None and c is None and not page_here
                and self.blind_left > 0 and el >= AD_FALLBACK_AT
                and now() - self.last_action >= AD_BLIND_GAP):
            log(f"  广告层模板全失配且已过 {AD_FALLBACK_AT:.0f}s → 固定位盲点「关闭」"
                f"(剩 {self.blind_left} 次) @{ad_close_pos(sc.w)}")
            sc.click_at(*ad_close_pos(sc.w), "广告关闭(固定位兜底)")
            self.blind_left -= 1
            self.last_action = now()
            time.sleep(1.1)
            return "blind"
        return "idle"

    def gone(self, *, page_here: bool, grace: float | None = None) -> str | None:
        """广告层已消失的早退判定: 'page'（业务页在）/ 'gone'（都没回）/ None（继续等）。

        grace 缺省取 GONE_GRACE —— 这里不能直接写成默认参数: GONE_GRACE 在本类**后面**
        才定义（它挨着自己那段实测注释），写死会 NameError。
        """
        if grace is None:
            grace = GONE_GRACE
        if not self.seen_ad or now() - self.last_action < grace:
            return None
        if page_here:
            log(f"广告层已消失 {grace:.0f}s、业务页已在 → 结束")
            return "page"
        log(f"广告层已消失 {grace:.0f}s 且业务页未回 → 提前收手")
        return "gone"


# 广告层消失后, 再等这么久都回不来业务页 → 提前收手(见 ad_flow docstring)
GONE_GRACE = 20.0
# ⚠ 2026-10-26 8.0 → 20.0: 一次 look 要跑 6 个模板 × 4~5 个缩放候选（实测每拍 **4~5s**），
#   8s 实际只等于「**连续两拍没认出来**」—— 广告皮肤一换（众安皮肤的字形只差 0.02~0.05），
#   两拍漏检就把「广告还在播」当成「次数用尽」提前收手（logs/sweep_20261026-124944.log:
#   t=20.1/24.9 两拍没命中就 gone → code=1）。真正的次数用尽走的是 seen_ad=False 分支
#   （压根没有广告层），不受这里影响；现在改成 ≥4 拍、20s，多等的代价只有十几秒。


def on_ad_page(sc: Screen) -> bool:
    """当前是不是「广告页」（含播放中与看完待关闭）。

    ⚠ 判据只能靠「关闭」。2026-10-14 实测（_run/_adstart_*.png）：广告**播放中
      「关闭」就已经在了**（文字层 0.86~0.98），而「已获得奖励」**只有部分皮肤
      会出现**（用户口径: 广告 ≤35s，每次广告换背景图 → 颜色模板跟着漂）。
      所以**不能**拿 ad_rewarded 当唯一出口，否则广告永远关不掉。
    """
    st = sc.look(AD_CLOSE, AD_REWARDED)
    return st[AD_CLOSE] is not None or st[AD_REWARDED] is not None


def close_ad_page(sc: Screen, *, settle: float = 1.0) -> bool:
    """广告页兜底关闭（点右上「关闭」），点过返回 True。

    ⭐ 这是「**一个广告把后面所有用例连坐**」的出口（2026-10-14 实测）:
      free_stamina 第 2 轮广告播完后停在广告页，用例只等 ad_rewarded、没点关闭
      → 75s 超时收尾；而广告页**既不是首页、也没有游戏返回键** → goto_home
      直接「找不到返回键，停手」→ 后面 2~5 号用例全报「找不到商城入口/不在首页」。
    ⭐ 2026-10-15: 先查「暂未获得奖励」确认框 —— 广告没满就点关闭会弹它盖住广告页，
      此时再点右上「关闭」永远无效（实测 goto_home 连点 13 次、卡死 83.8s）→ 必须点「放弃」。
    """
    st = sc.look(AD_GIVEUP, AD_CLOSE, AD_REWARDED)
    if st[AD_GIVEUP] is not None:
        sc.click(st[AD_GIVEUP], "放弃(未获得奖励确认)")
        time.sleep(settle)
        return True
    hit = st[AD_CLOSE] or st[AD_REWARDED]
    if hit is None:
        return False
    sc.click(hit, "关闭广告页(兜底)")
    time.sleep(settle)
    return True


def ad_flow(sc: Screen, *, page: str, timeout: float = 120.0, claim: str = CLAIM,
            interval: float = 0.8, gone_grace: float = GONE_GRACE) -> str:
    """广告/免广告两种形态的通用状态机（8 个用例共用）。

    点完「免费/看广告」后调用。循环处理：
        give up(暂未获得奖励确认框)   → 点「放弃」退出（模态框，优先；不处理会卡死）
        jump_no(跳过卡弹窗)        → 点「不使用」，保住道具
        ad_rewarded + ad_close     → 点关闭（ad_rewarded ≥0.93 才认，防广告还在播就点）
        claim_btn(「恭喜获得」)     → 点领取
        已领取且回业务页            → 结束
    page: 业务页标志模板名（领取后回到它即算成功）。
    返回 'claimed' | 'page'（没领但已回业务页）| 'gone'（广告层已消失、业务页也没回）| 'timeout'。

    ⚠ 2026-10-17 提速（用户: 把每个 ≥3s 的间隔压到 3s 以下）: interval 2.0→0.8s。
      实跑(fs_20261017-003616.log)里「点击 广告关闭 → 下一条 t=」普遍 9~10s：
      其中间隔 sleep 2.0s + 6 模板判层 + 下一个 2.0s 乘上了轮。广告本身时长（20~44s）
      不可压缩，但**广告播完到关掉它的滞后**可以 —— 0.8s 一轮足够快；
      「广告层消失即早退」的判据与各标志阈值都不变，行为等价。

    ⭐ 2026-10-14 补「仅凭关闭」兜底: 微信广告换个背景图就可能**压根不显示
      「已获得奖励」**（用户口径: 广告 ≤35s 且「关闭」播放中就在）→ 旧逻辑把
      ad_rewarded 当唯一出口 → 永不点关闭 → 卡广告页 → 收尾时连返回键都没有。
      现在: 超过 AD_FALLBACK_AT 秒还没等到「已获得奖励」→ 只凭「关闭」关掉。
    ⭐ 2026-10-14 补「广告层消失即早退」(用户反馈: 免费体力次数用尽后还在傻等):
      次数用尽时「免费」变灰 → 业务页标志 stamina_free 匹配不到(0.73<0.86) →
      旧逻辑永远等不到「回到业务页」, 一路空转到 timeout(实测白等 ~67s)。
      现在: **曾出现过广告层**(4 个标志任一) 且随后连续 gone_grace 秒一个都不在 →
      业务页在 = 'page'; 不在 = 'gone'(交给调用方判「次数用尽/被游戏收掉」)。
      要求"曾出现过"是防误伤「广告播放中压根不显示关闭键」的皮肤。
      ⚠ 2026-10-26: gone_grace 8→20s。换肤后每拍要 4~5s，8s 只等于两拍漏检就把
        仍在播放的广告判成「已消失」（免费扫荡卡当天因此 code=1），详见 GONE_GRACE 定义处。
        同时：计时只看**可操作**标志（跳过卡/领取/关闭/放弃），「已获得奖励」单独在场
        （关闭键被遮住）不再无限刷新计时 —— 否则卡住页面又变回「白等到 timeout」。
    ⭐ 2026-11-04 补「固定位兜底」: 「试玩已结束/前往继续体验」橙底皮肤上
      ad_close 的 4 个颜色变体只有 0.556、文字变体 0.720，「已获得奖励」同样认不出
      → 5 个标志全 None → 旧逻辑只能空等到 timeout，收尾也没有返回键可用
      （新裁 ad_close_v5 / ad_rewarded_txt_v3 已让这一皮肤可识别，
      这里再加一道与皮肤无关的保险）: 广告层**一个标志都认不出**、业务页也不在，
      且已等满 AD_FALLBACK_AT(35s) → 按「关闭」固定位盲点，最多 AD_BLIND_TRIES 次。
      安全闸: 「已获得奖励」在场时不盲点（模拟城市那种关闭键被盖住的情况，
      盲点会落到广告正文上）。
    """
    t0 = now()
    w = AdWatch(claim=claim, settle=0.8)
    claimed = False
    while now() - t0 < timeout:
        st = sc.look(AD_GIVEUP, AD_SKIP, claim, AD_REWARDED, AD_CLOSE, page)
        log(f"t={now() - t0:5.1f} jump_no={st[AD_SKIP] is not None} "
            f"claim={st[claim] is not None} ad_reward={st[AD_REWARDED] is not None} "
            f"ad_close={st[AD_CLOSE] is not None} giveup={st[AD_GIVEUP] is not None} "
            f"{page}={st[page] is not None}")
        page_here = st[page] is not None

        # 判层策略全在 AdWatch（见其 docstring）；这里只管流程语义 —— 领到没领到、业务页回没回。
        act = w.step(sc, st, page_here=page_here)
        if act == "claim":
            claimed = True
            if sc.look(claim, AD_CLOSE)[claim] is None:
                log("领取完成")
                return "claimed"
        elif act == "idle" and claimed and st[AD_CLOSE] is None:
            # 领过了、广告层也没了 → 业务页该回来了（原逻辑的 elif 分支，位置等价）
            return "page"

        g = w.gone(page_here=page_here, grace=gone_grace)
        if g is not None:
            return g
        time.sleep(interval)
    return "timeout"


def play_ad(sc: Screen, *, page: str, entry: str | None = None,
            pos: tuple[int, int] | None = None, label: str = "广告",
            timeout: float = 90.0, appear: float = 15.0, ready: float = 15.0,
            claim: str = CLAIM) -> str:
    """「免费 X（看广告）」的**公共全链路**：点入口 → 跳卡/广告 → 关广告页 → 领奖 → 回业务页。

    ⭐ 2026-10-14 抽通用（用户口径: 进入广告到关闭的逻辑应该都一样）:
      free_stamina / free_sweep 原先各写一套（都漏了「关闭」/「领取」，见各用例注释），
      free_gift / free_star / free_turn 只用 ad_flow、入口点击各写各的 —— 统一到这里。

    入口二选一:
      * entry=模板名（如 "stamina_free" / "gift_free"）
      * pos=(x, y) 算坐标入口（free_sweep 的免费按钮没有模板，是卡心下移算出来的）
    返回:
      'ok'       业务页已重现（成功）
      'no_entry' 没找到入口（可能次数已耗尽 / 不在业务页）；
                 ⚠ 也包含「广告层已消失但业务页没回来」(ad_flow 的 'gone'，2026-10-14)
      'no_ad'    点了入口但既没出现广告层、业务页也没动静（点击没生效）
      'timeout'  广告流程超时且业务页没回来
    """
    if pos is not None:
        if sc.dry:
            log(f"[dry] 会点 {label}入口坐标 {pos} → 广告 → 关广告/领取 → 等回到 {page}")
            return "ok"
        sc.click_at(pos[0], pos[1], f"{label}入口(坐标)")
    else:
        if entry is None:
            raise TypeError("play_ad 需要 entry=模板名 或 pos=(x,y)")
        hit = sc.find(entry)
        if hit is None:
            return "no_entry"
        sc.click(hit, f"{label}入口({entry})")
        if sc.dry:
            return "ok"

    # 等「点击被接受」: 广告层出现(跳卡/关闭/奖励/领取) 或 业务页消失(正在跳转)
    #   ⚠ 判据故意不用「入口按钮消失」: free_sweep 的入口是算坐标的、没有消失信号。
    t0 = now()
    taken = False
    while now() - t0 < appear:
        st = sc.look(AD_SKIP, claim, AD_REWARDED, AD_CLOSE, page)
        if st[AD_SKIP] or st[claim] or st[AD_REWARDED] or st[AD_CLOSE]:
            taken = True
            break
        if st[page] is None:
            taken = True          # 业务页已让位 → 已在跳转
            break
        time.sleep(1.0)
    if not taken:
        log(f"{label}: 点击后 {appear:.0f}s 内既无广告层、业务页也没动 → 点击疑似未生效")
        return "no_ad"

    res = ad_flow(sc, page=page, timeout=timeout, claim=claim)
    if sc.wait(page, ready) is not None:
        return "ok"
    if res == "gone":
        # 广告层已消失、业务页却没回 → 既不是正常超时、也不是点击没生效。
        # 实测就是「次数用尽」(免费钮变灰 → page 模板失配) → 归到 no_entry, 让用例当正常收尾。
        log(f"{label}: 广告层已消失且业务页({page})未回 → 疑似次数用尽/被游戏收掉")
        return "no_entry"
    log(f"{label}: 广告流程({res}) 后 {ready:.0f}s 内未见业务页({page})")
    return "timeout" if res == "timeout" else res


def claim_if_present(sc: Screen, *, th: float = TH_STRICT) -> bool:
    """「恭喜获得」→ 点领取。命中并点击返回 True。"""
    hit = sc.find(CLAIM, th=th)
    if hit is None or hit[2] < th:
        return False
    sc.click(hit, "领取")
    return True


# ---------------------------------------------------------------- CLI


@dataclass
class Args:
    dry: bool = False
    max: int | None = None       # 最多做几次(None=未指定 → n_times 用各用例的 default)
    times: int | None = None     # 显式次数（覆盖 max，用于可多次的用例）
    all: bool = False            # 做到次数用尽
    type: str | None = None      # 目标类型（如 guild_donate 的 gold/diamond/both）
    no_back: bool = False        # 不自动回首页
    yes: bool = False            # 少问一句（无交互时用）
    json_out: bool = False       # --json：stdout 只打一行结构化结果（见 Result）
    timeout: float = 900.0       # 硬看门狗（秒）
    extra: dict = field(default_factory=dict)

    def n_times(self, default: int = 1) -> int:
        """实际执行次数：--all 由用例给出上限，--times 优先于 --max。

        ⚠ default 只有在 max/times 都未指定时才生效 —— 2026-10-11 修复:
        旧版 max 硬默认 1, `self.max or default` 里 default 永远轮不到,
        guild_donate 的「默认各 3 次」因此实际只捐 1 次。
        """
        if self.times is not None:
            return self.times
        return self.max or default


CORE_FLAGS = {
    "--dry": "只识别/演练，不点击（零副作用）",
    "--max": "最多做几次（默认 1，或用例自定默认）",
    "--times": "显式指定次数（优先于 --max）",
    "--all": "做到次数用尽",
    "--type": "目标类型（用例自定义，如 gold/diamond/both）",
    "--no-back": "结束后不自动回首页",
    "--yes": "不经确认直接执行（默认即如此，保留给未来交互）",
    "--json": "stdout 只输出一行结构化结果 JSON（供 AI/脚本调用；人类日志走 stderr）",
    "--timeout": "总时长看门狗秒数（默认 900）",
}


def parse_args(argv: list[str] | None = None, *, extra: tuple[str, ...] = (),
               extra_kv: tuple[str, ...] = (), default_max: int = 1,
               default_timeout: float = 900.0) -> Args:
    """统一 CLI 解析（零依赖，手写以支持 `--times=2` 与 `--times 2` 两种写法）。

    extra: 用例自定义的**布尔**开关，例如 ("--no-wish", "--snap")；
    extra_kv: 用例自定义的**带值**开关，例如 ("--station",) → args.extra["station"]。
    default_max: 未传 --max 时的默认次数（如 free_sweep 默认 5 轮）。
    default_timeout: 未传 --timeout 时的看门狗秒数（多轮长用例要放宽，如 endless 6 轮）。
    """
    a = Args(max=default_max, timeout=default_timeout)
    argv = list(sys.argv[1:] if argv is None else argv)
    i = 0
    while i < len(argv):
        tok = argv[i]
        key, _, inline = tok.partition("=")
        val = inline if "=" in tok else None

        def take() -> str:
            nonlocal i
            if val is not None:
                return val
            i += 1
            if i >= len(argv):
                raise SystemExit(f"{key} 需要一个值")
            return argv[i]

        if key == "--dry":
            a.dry = True
        elif key == "--max":
            a.max = int(take())
        elif key == "--times":
            a.times = int(take())
        elif key == "--all":
            a.all = True
        elif key == "--type":
            a.type = take()
        elif key == "--no-back":
            a.no_back = True
        elif key == "--yes" or key == "-y":
            a.yes = True
        elif key == "--json":
            a.json_out = True
        elif key == "--timeout":
            a.timeout = float(take())
        elif key in extra:
            a.extra[key.lstrip("-").replace("-", "_")] = True
            i += 1
            continue
        elif key in extra_kv:
            a.extra[key.lstrip("-").replace("-", "_")] = take()
        elif key.startswith("-"):
            raise SystemExit(f"未知参数 {key}（可用: {', '.join([*CORE_FLAGS, *extra, *extra_kv])}）")
        else:
            raise SystemExit(f"多余参数 {tok}")
        i += 1
    return a


def run_case(name: str, title: str, fn, *, plan: str = "", prefix: str = "",
             lock_ttl: float = 600.0, th: float = TH, need_home: bool = False,
             argv: list[str] | None = None, extra: tuple[str, ...] = (),
             extra_kv: tuple[str, ...] = (),
             default_max: int = 1, default_timeout: float = 900.0) -> int:
    """用例统一入口：解析参数 → 开屏 → 单实例锁 → 跑 → 超时留证 → 收尾回首页。

    fn(sc, args) -> bool  返回「这次任务是否达成目标」。
    退出码: 0 成功 / 1 未达成 / 2 环境问题(没窗口等) / 3 已有实例在跑 / 4 超时。

    --json 模式下，stdout 只在最后打**一行**结构化结果（Result），人类日志全走 stderr。
    """
    args = parse_args(argv, extra=extra, extra_kv=extra_kv, default_max=default_max,
                      default_timeout=default_timeout)
    _bot.configure_mouse(args.dry)
    try:                                # 底层告警(前台守卫等)也落进用例日志
        _bot.WARN_SINK = lambda m: log(f"⚠ {m}", _step=False)
    except Exception:  # noqa: BLE001  离线替身没有这个属性也不能挡路
        pass
    banner(title, plan=plan, dry=args.dry)
    log(f"参数 dry={args.dry} max={args.max} times={args.times} all={args.all} "
        f"type={args.type} no_back={args.no_back} extra={args.extra or '-'}")
    # 取证三件套(2026-11-02): 「跑着跑着闪退」时至少留下一条能定性的痕迹
    enable_crash_dump()
    _install_exit_marker()
    start_watchdog()

    global CURRENT
    res = Result(name, title, args.dry, now())
    CURRENT = res
    try:
        code = _run_locked(name, fn, args, prefix=prefix, lock_ttl=lock_ttl,
                           th=th, need_home=need_home)
    finally:
        CURRENT = None

    if args.dry and code == 1:      # dry 只是演练：没点成不算失败
        log("（dry 演练，未点击 → 不计失败）")
        code = 0

    log(f"结束 code={code}" + ("（dry 演练，未点击）" if args.dry else ""))
    if args.json_out:
        # stdout 只此一行：AI/脚本直接 json.loads(get_output())
        print(json.dumps(res.as_dict(code == 0, code), ensure_ascii=False), flush=True)
    return code


def _run_locked(name: str, fn, args: Args, *, prefix: str, lock_ttl: float,
                th: float, need_home: bool) -> int:
    """run_case 的主体（开屏 → 锁 → 跑 → 留证 → 收尾）。返回退出码。"""
    try:
        sc = open_screen(dry=args.dry, th=th, prefix=prefix, timeout=args.timeout)
    except RuntimeError as e:
        log(f"[fail] {e}")
        if CURRENT is not None:
            CURRENT.error = str(e)
        return 2

    code = 0
    aborted = False                          # 急停: 必须跳过收尾(收尾也要点击 → 会连环抛)
    with single_instance(name, lock_ttl, dry=args.dry) as got:
        if not got:
            if CURRENT is not None:
                CURRENT.error = "已有实例在跑"
            return 3
        try:
            # ⭐ 起跑护栏(2026-10-22): 批量跑时上一条刚点完返回，游戏还在入场动画
            #   → 第一下点击被吞、判页拿到动画中间帧。等画面静下来再开工。
            settle(sc)
            if need_home and not is_home(sc):
                log("当前不在首页 → 先回首页")
                if not goto_home(sc):
                    return 1
            ok = bool(fn(sc, args))
            code = 0 if ok else 1
        except CaseTimeout:
            log(f"[timeout] 用例超过 {args.timeout:.0f}s 看门狗 → 留证并收尾")
            sc.shot(f"{name}_timeout")
            if CURRENT is not None:
                CURRENT.error = "timeout"
            code = 4
        except KeyboardInterrupt:
            log("⛔ 被中断(急停: Ctrl+C) → 中止本次运行")
            code = 5
            aborted = True
        except FailSafeException:
            # ⭐ 2026-10-14 急停必须**独立识别**: 旧代码落到下面的 except Exception →
            #   记成「未达成」；而鼠标停在角落期间**每次点击都立即抛** → 批量跑时
            #   后面每个用例都在 ~12s 连环崩(实测 活跃度/奖励领取/社区奖励 三连崩)。
            #   改用急停专用退出码 5（批量跑器据此中止后续），并跳过收尾。
            log("⛔ 急停触发（鼠标甩到屏幕角落）→ 中止本次运行")
            if CURRENT is not None:
                CURRENT.error = "aborted(failsafe)"
            code = 5
            aborted = True
        except SystemExit as e:
            # ⭐ 2026-11-02: SystemExit **不是** Exception → 旧版会让进程悄悄退出,
            #   日志停在半句话、没有 [fail]、没有留证(实跑两次「闪退」的头号嫌疑)。
            #   用例体里正常不该有 sys.exit; 真出现了就按失败处理并留证。
            log(f"[fail] 用例内 SystemExit({e}) → 留证并收尾")
            sc.shot(f"{name}_exit")
            if CURRENT is not None:
                CURRENT.error = f"SystemExit: {e}"
            code = 1
        except Exception as e:                    # 未预期异常：留证 + 仍走 finally 收尾
            import traceback
            log(f"[fail] 未预期异常 {type(e).__name__}: {e} → 留证并收尾")
            traceback.print_exc()
            sc.shot(f"{name}_crash")
            if CURRENT is not None:
                CURRENT.error = f"{type(e).__name__}: {e}"
            code = 1
        finally:
            if not aborted and not args.dry and not args.no_back:
                try:
                    goto_home(sc)
                except Exception as e:
                    # 点击护栏等运行时守卫也会在收尾时抛(2026-10-12) ——
                    # 收尾失败只记日志, 别把用例自身的失败信息顶掉
                    log(f"[warn] 收尾回首页失败: {type(e).__name__}: {e}")
    return code
