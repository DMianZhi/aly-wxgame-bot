"""kit 的屏幕层：Screen（一次截屏批量匹配）/ open_screen

2026-12-08 从 wb/kit.py 拆出（原单文件 1767 行）。对外统一从 `wb.kit` 使用，
子模块名带下划线不对外；kit.py 只做门面 re-export。
"""
from __future__ import annotations

import weakref
from pathlib import Path
from typing import ClassVar

try:
    from pyautogui import FailSafeException
except Exception:                        # 无 GUI 环境(离线自检/CI) 的占位，永不抛出
    class FailSafeException(Exception):  # type: ignore[no-redef]
        pass

from . import bot as _bot
from .cfg import CONF, SHOTS_DIR

from . import _kit_core as _c
from ._kit_core import *  # noqa: F401,F403  TH/log/nap/now/Result/CaseTimeout 等公共件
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

    _LIVE: ClassVar["weakref.WeakSet[Screen]"] = weakref.WeakSet()   # 活着的实例（回放切帧时统一清缓存）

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
        self._frame_seq = 0          # 帧序号: 每取到**一张新图**就 +1（负缓存的 key，见 look）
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
            self._frame_seq += 1
            return _bot.grab_window(self.rect)
        t = _c.time.monotonic()
        if self._frame is not None and t - self._frame_t < ttl:
            return self._frame
        img = _bot.grab_window(self.rect)
        self._frame, self._frame_t = img, t
        self._frame_seq += 1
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
        # ⚠ 2026-12-12 修: key 原来用 `id(img)` —— 生产里帧数组 `look` 一返回就被释放，
        #   下一张同尺寸 ndarray 极可能拿到**同一个内存地址** → id 不变 → 上一帧记下的
        #   「未命中」被套到新帧上，模板明明在屏上也永远返回 None。
        #   已用「转场帧(全黑) + 好友页真帧」两帧序列复现: 第一帧判层把 fr_onekey 记进负缓存,
        #   第二帧是同一地址的新数组 → find 直接返回 None；而 friend_20261212 正是
        #   判层刚过就报「找不到一键收赠键」，同一秒的留证帧上按钮 0.99。
        #   → 改用单调帧序号(只在 grab 拿到新图时 +1)，与对象地址无关。
        key = (self._frame_seq, floor)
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
            _c.time.sleep(interval)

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
            _c.time.sleep(interval)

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
        _c.time.sleep(0.4)
        pyautogui.mouseDown()
        for i in range(1, steps + 1):
            pyautogui.moveTo(ax, y0 + (y1 - y0) * i // steps, duration=0.06)
            _c.time.sleep(0.03)
        _c.time.sleep(hold)
        pyautogui.mouseUp()
        _c.time.sleep(settle)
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
        if _c.CURRENT is not None:      # --json 契约: 留证截图自动进 shots（零侵入用例）
            _c.CURRENT.add_shot(out.name)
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


