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

# 2026-12-08: 原单文件按职责拆到 _kit_*.py，这里只做门面 re-export，对外 API 不变。
#   core   日志/结果/时钟/单实例锁      screen Screen/open_screen
#   home   首页判定/弹窗清障/goto_home  ads    AdWatch/ad_flow/play_ad
#   cli    settle/Args/parse_args/run_case
from . import _kit_core as _core  # noqa: F401  自检用它整体换时钟/日志开关
from ._kit_core import *  # noqa: F401,F403
from ._kit_core import _LOG_ENABLED, set_log, use_clock  # noqa: F401
from ._kit_screen import *  # noqa: F401,F403
from ._kit_screen import Screen  # noqa: F401
from ._kit_home import *  # noqa: F401,F403
from ._kit_home import _page_sig, _popup_x, _sig_changed, _sig_of  # noqa: F401
from ._kit_ads import *  # noqa: F401,F403
from ._kit_ads import AdWatch  # noqa: F401
from ._kit_cli import *  # noqa: F401,F403
from ._kit_cli import _run_locked  # noqa: F401

def __getattr__(name):      # 兼容旧代码里 kit.<core 私有名> 的读取
    from . import _kit_core as _c
    try:
        return getattr(_c, name)
    except AttributeError:
        raise AttributeError(f"module 'wb.kit' has no attribute {name!r}") from None
