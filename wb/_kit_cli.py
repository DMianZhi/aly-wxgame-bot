"""kit 的 CLI 层：settle 起跑护栏 / Args / parse_args / run_case

2026-12-08 从 wb/kit.py 拆出（原单文件 1767 行）。对外统一从 `wb.kit` 使用，
子模块名带下划线不对外；kit.py 只做门面 re-export。
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field

try:
    from pyautogui import FailSafeException
except Exception:                        # 无 GUI 环境(离线自检/CI) 的占位，永不抛出
    class FailSafeException(Exception):  # type: ignore[no-redef]
        pass

from . import bot as _bot

from . import _kit_core as _c
from ._kit_core import *  # noqa: F401,F403  TH/log/nap/now/Result/CaseTimeout 等公共件

# run_case 要起屏、收尾回首页、清遗留弹窗：这里显式取用（home 已回头 import ads，无循环）
from ._kit_screen import Screen, open_screen  # noqa: E402
from ._kit_home import (  # noqa: E402
    _sig_changed, _sig_of, dismiss_group_popup, dismiss_lowcap_popup, goto_home, is_home,
)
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

    顺带先处理首页的「无尽挑战赛（无尽限时小组赛）」自动弹窗：它半透明盖住首页，阶段标志
      (stage_btn)掉到 0.5 以下而 nav_home 仍 0.96 → 判层直接变"?"(guild_donate 实测)。

    返回是否等到了「连续两帧一致」。等不到(首页视频 banner 一直在动)也不算错，
    只是白等到 timeout —— 那点时间比起整条用例返工便宜得多。dry/离线回放不跑。
    """
    if getattr(sc, "dry", False):
        return True
    # 离线回放（selftest_kit 把 wb.kit.time 换成带虚拟时钟的 _ShimTime）：
    # 帧是**固化的**，没有入场动画可等，反复截同一帧只是白烧 CPU
    # （实测 guild_donate_selftest 因此从 ~60s 涨到 110s）。
    if hasattr(_c.time, "vt"):
        return True
    t0 = now()
    try:
        if dismiss_group_popup(sc):
            # 2026-12-13: 不再是「关掉」—— 今日未参加就当场参加，并给批量跑器留插队请求
            log("起跑前处理首页活动弹窗（无尽挑战赛：已参加/已关窗）")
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
        _c.time.sleep(interval)
    if not stable:
        log(f"画面持续变化（视频 banner/转场）→ 等到 {timeout:.1f}s 上限即开跑")
    return stable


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

        def take(val=val, key=key) -> str:
            # 默认参数绑定：闭包直接读循环变量会让 ruff/读者都怀疑它延迟执行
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
             default_max: int = 1, default_timeout: float = 900.0,
             prepare=None) -> int:
    """用例统一入口：解析参数 → 开屏 → 单实例锁 → 跑 → 超时留证 → 收尾回首页。

    fn(sc, args) -> bool  返回「这次任务是否达成目标」。
    prepare(args) -> bool 可选：**开屏之前**执行（如冷启动用例要先拉起游戏窗口；
                          返回 False = 环境没准备好，直接退出码 2）。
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

    res = Result(name, title, args.dry, now())
    _c.CURRENT = res
    try:
        code = _run_locked(name, fn, args, prefix=prefix, lock_ttl=lock_ttl,
                           th=th, need_home=need_home, prepare=prepare)
    finally:
        _c.CURRENT = None

    if args.dry and code == 1:      # dry 只是演练：没点成不算失败
        log("（dry 演练，未点击 → 不计失败）")
        code = 0

    log(f"结束 code={code}" + ("（dry 演练，未点击）" if args.dry else ""))
    if args.json_out:
        # stdout 只此一行：AI/脚本直接 json.loads(get_output())
        print(json.dumps(res.as_dict(code == 0, code), ensure_ascii=False), flush=True)
    return code


def _run_locked(name: str, fn, args: Args, *, prefix: str, lock_ttl: float,
                th: float, need_home: bool, prepare=None) -> int:
    """run_case 的主体（开屏 → 锁 → 跑 → 留证 → 收尾）。返回退出码。"""
    if prepare is not None:
        # ⚠ 冷启动用例（daily_start）要在 open_screen 之前把游戏拉起来 ——
        #   open_screen 找不到窗口会直接 code=2 退出，等不到用例体执行。
        try:
            if not prepare(args):
                log("[fail] 启动准备失败（没有游戏窗口，且自动拉起没成功）")
                if _c.CURRENT is not None:
                    _c.CURRENT.error = "no-window"
                return 2
        except Exception as e:                    # noqa: BLE001 准备阶段异常同样算环境问题
            log(f"[fail] 启动准备异常 {type(e).__name__}: {e}")
            if _c.CURRENT is not None:
                _c.CURRENT.error = f"prepare: {type(e).__name__}: {e}"
            return 2
    try:
        sc = open_screen(dry=args.dry, th=th, prefix=prefix, timeout=args.timeout)
    except RuntimeError as e:
        log(f"[fail] {e}")
        if _c.CURRENT is not None:
            _c.CURRENT.error = str(e)
        return 2

    code = 0
    aborted = False                          # 急停: 必须跳过收尾(收尾也要点击 → 会连环抛)
    with single_instance(name, lock_ttl, dry=args.dry) as got:
        if not got:
            if _c.CURRENT is not None:
                _c.CURRENT.error = "已有实例在跑"
            return 3
        try:
            # ⭐ 起跑护栏(2026-10-22): 批量跑时上一条刚点完返回，游戏还在入场动画
            #   → 第一下点击被吞、判页拿到动画中间帧。等画面静下来再开工。
            settle(sc)
            # ⭐ 2026-12-08 开场清障: 上一条遗留的收益衰减提示框会压暗整页，
            #   直接 find 顶栏图标（act_entry/rw_entry）必然失败 → 先点「取消」清掉。
            if not args.dry and dismiss_lowcap_popup(sc):
                log("已清掉上一条遗留的收益衰减提示框")
            if need_home and not is_home(sc):
                log("当前不在首页 → 先回首页")
                if not goto_home(sc):
                    return 1
            ok = bool(fn(sc, args))
            code = 0 if ok else 1
        except CaseTimeout:
            log(f"[timeout] 用例超过 {args.timeout:.0f}s 看门狗 → 留证并收尾")
            sc.shot(f"{name}_timeout")
            if _c.CURRENT is not None:
                _c.CURRENT.error = "timeout"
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
            if _c.CURRENT is not None:
                _c.CURRENT.error = "aborted(failsafe)"
            code = 5
            aborted = True
        except SystemExit as e:
            # ⭐ 2026-11-02: SystemExit **不是** Exception → 旧版会让进程悄悄退出,
            #   日志停在半句话、没有 [fail]、没有留证(实跑两次「闪退」的头号嫌疑)。
            #   用例体里正常不该有 sys.exit; 真出现了就按失败处理并留证。
            log(f"[fail] 用例内 SystemExit({e}) → 留证并收尾")
            sc.shot(f"{name}_exit")
            if _c.CURRENT is not None:
                _c.CURRENT.error = f"SystemExit: {e}"
            code = 1
        except Exception as e:                    # 未预期异常：留证 + 仍走 finally 收尾
            import traceback
            log(f"[fail] 未预期异常 {type(e).__name__}: {e} → 留证并收尾")
            traceback.print_exc()
            sc.shot(f"{name}_crash")
            if _c.CURRENT is not None:
                _c.CURRENT.error = f"{type(e).__name__}: {e}"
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
