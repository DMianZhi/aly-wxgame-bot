"""kit 的广告层：AdWatch 状态机 / ad_flow / play_ad / claim_if_present

2026-12-08 从 wb/kit.py 拆出（原单文件 1767 行）。对外统一从 `wb.kit` 使用，
子模块名带下划线不对外；kit.py 只做门面 re-export。
"""
from __future__ import annotations


try:
    from pyautogui import FailSafeException
except Exception:                        # 无 GUI 环境(离线自检/CI) 的占位，永不抛出
    class FailSafeException(Exception):  # type: ignore[no-redef]
        pass


from . import _kit_core as _c
from ._kit_core import *  # noqa: F401,F403  TH/log/nap/now/Result/CaseTimeout 等公共件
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
# ⭐ 2026-12-10 广告预算收紧（用户: 最长广告 30s、不超过 35s，但超时逻辑却很久）:
#   实测(sweep_20261010..) 广告 30s 播完后，结束卡上的「已获得奖励」会一直挂着 30~40s，
#   旧逻辑要等它自己消失才敢兜底 → 单轮白拖到 62~77s；真出事时还要等到 90~150s 的 timeout。
#   * AD_MAX_AD        用户口径的广告上限（30s），仅用于日志/注释对齐
#   * AD_END_HOLD      「已获得奖励」挂着时，到 35s 再给结束卡 4s 自然消失的机会 → 之后允许盲点
#   * AD_HARD_OVER     见过广告层 60s 还收不掉 = 真卡死，提前收手（不再白等到 timeout）
#   * AD_NOAD_CEILING  压根没见到广告层（点击被吞/黑屏）→ 40s 收手
#   * AD_LAYER_FRESH   「广告层还在场」的判据（一拍 look 实测 7~8s，留 10s）
AD_MAX_AD = 30.0
AD_END_HOLD = 4.0
AD_HARD_OVER = 60.0
AD_NOAD_CEILING = 40.0
AD_LAYER_FRESH = 10.0
AD_CLOSE_FIXED = (60, 131)   # 距**右边缘** 60px、距**顶部** 131px（见 ad_close_pos）
# ⚠ 2026-12-23 盲点**不再只点一个位**: 各皮肤的药丸尺寸/圆角半径不同，同一个「距右边缘
#   60px、距顶 131px」在窄药丸上会落到**右端圆角外**。今天实测（原生落地页，帧 845x1521）:
#     胶囊 bbox x 690..817 / y 115..190，圆心 (753,152)、半径约 37.5px
#     → y=131 那一行的可用半宽只剩 sqrt(37.5²-21²) ≈ 31px → x 上限 784；
#     盲点 w-60=785 **正好差 1px 出界**，连点 3 次全空、广告关不掉，23 个用例连坐。
#   现在按「距右边缘」由外到内给 3 个候选，第 2/3 次盲点依次换点（与模板是否命中无关）。
AD_CLOSE_FIXED_ALTS = ((60, 131), (78, 140), (92, 152))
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


def ad_close_pos_alt(w: int, idx: int = 0) -> tuple[int, int]:
    """盲点第 idx 个候选落点（0 = 主点，与 ad_close_pos() 相同）。

    见 AD_CLOSE_FIXED_ALTS 注释: 药丸圆角会把「贴着右上角」的点让到按钮外，
    连续盲点必须换点（旧版 3 次都点同一个坐标，等于只试了一次）。
    """
    dx, dy = AD_CLOSE_FIXED_ALTS[min(max(idx, 0), len(AD_CLOSE_FIXED_ALTS) - 1)]
    return max(1, w - dx), dy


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
        8. 超预算早退（overrun(), 2026-12-10）: 见过广告层且它仍常驻到 60s → 判卡死；
           从没见到广告层 → 40s 收手。调用方据此提前结束，不再白等到 90~150s 的 timeout。

    claim_first: free_treasure 是 claim_first=False（「恭喜获得」与「关闭」同时在场时先关广告，
      那是它 2026-10-11 实跑验证过的顺序）；其余链路用默认 True。
    """

    def __init__(self, *, claim: str = CLAIM, rewarded_min: float = 0.0,
                 claim_first: bool = True, settle: float = 1.0,
                 blind: bool = True) -> None:
        self.claim = claim
        # 0 = 只信 look() 的闸门（ad_flow 历来的行为: 见到「已获得奖励」+「关闭」就点关）。
        #   要更保守就传 AD_REWARDED_MIN(0.93) —— 分数不够时等到 AD_FALLBACK_AT 再关。
        self.rewarded_min = rewarded_min
        self.claim_first = claim_first
        # blind=False 禁止「固定位盲点关闭」: 转盘免费抽奖的结算弹层不是广告，
        #   claim 模板一旦失配，盲点 (w-60,131) 正好落在弹层右上 X 上，
        #   会把没领的奖励弹层直接关掉（2026-12-02 turn_20261202-100633.log）。
        self.allow_blind = blind
        self.settle = settle            # 「放弃」后等模态框消失
        self.t0 = now()
        self.blind_left = AD_BLIND_TRIES
        self.seen_ad = False            # 本次流程里是否**见过**广告层（早退判据用）
        self.last_action = self.t0      # 最后一次可操作标志出现的时刻（关闭重试等用）
        self.last_layer = self.t0       # 最后一次**任何**广告层标志（含「已获得奖励」）的时刻
        self.close_at: float | None = None          # 上次点「关闭」的时刻（换点重试用）
        self.close_point: tuple[int, int] | None = None   # 上次点「关闭」的落点
        self.close_retry = AD_RETRY_TRIES           # 换点重试余额
        # 「已获得奖励」在场时允许的盲点次数（2026-12-10）: 结束卡挂着该徽标、
        #   「关闭」又认不出的皮肤要有一个出口，否则只能等它自己消失（实测 30~40s）。
        self.rewarded_blind_left = 1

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

    def overrun(self) -> bool:
        """超出广告预算 → 调用方应立即收手，别白等到 timeout（2026-12-10）。

        广告最长 30s（硬上限 35s），收尾预算按「35s 兜底 + 4s 结束卡缓冲 + 盲点重试」算:
          * 从没见过广告层、也没开始盲点 → 40s 收手（点击被吞/黑屏）；
          * 见过广告层但最近一拍已不在场 → 不算卡死（交给 gone() 等业务页），
            避免把「广告已关、正在等业务页/开箱」误判；
          * 盲点额度用完仍一个标志都认不出 → ≈48.5s 收手；
          * 其余（见过广告层且仍常驻）→ 60s 判卡死。
        """
        # ① 从没见过广告层、也还没开始盲点 → 只看「无广告」预算（点击被吞/黑屏）
        if not self.seen_ad and self.blind_left >= AD_BLIND_TRIES:
            return self.elapsed >= AD_NOAD_CEILING
        # ② 见过广告层、但最近一拍已不在场 → 广告其实关掉了，交给 gone() 等业务页
        if self.seen_ad and now() - self.last_layer >= AD_LAYER_FRESH:
            return False
        # ③ 盲点额度用完（3 次 × 间隔已耗尽）仍一个标志都认不出 → 不必等到 60s
        if (self.allow_blind and self.blind_left <= 0
                and self.elapsed >= AD_FALLBACK_AT + AD_BLIND_TRIES * (AD_BLIND_GAP + 1.5)):
            return True
        # ④ 见过广告层（或已在盲点，说明确实还在广告层上）且仍常驻到 60s → 卡死
        return self.elapsed >= AD_HARD_OVER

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
            self.last_layer = now()
        if any(v is not None for v in (g, s, c, x)):        # 「已获得奖励」不算可操作
            self.last_action = now()
        el = self.elapsed
        done_rewarded = r is not None and r[2] >= self.rewarded_min

        if g is not None:
            sc.click(g, "放弃(未获得奖励确认)")
            _c.time.sleep(self.settle)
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
            _c.time.sleep(1.1)
            return "close_retry"

        # 领取 / 关闭 的先后: 两者同时在场 = 广告其实已经结束（原生浮层只是还没收），
        #   默认先点「领取」（ad_flow 跑了两个月的顺序）；free_treasure 反过来。
        if self.claim_first:
            if c is not None:
                sc.click(c, "领取")
                _c.time.sleep(1.4)
                return "claim"
            if done_rewarded and x is not None:
                self._click_close(sc, x, "广告关闭")
                _c.time.sleep(1.1)
                return "close"
            if x is not None and el >= AD_FALLBACK_AT:
                log(f"  「已获得奖励」始终未出现(皮肤差异) → 仅凭「关闭」关广告(t={el:.0f}s)")
                self._click_close(sc, x, "广告关闭(兜底)")
                _c.time.sleep(1.1)
                return "close_force"
        else:
            if c is not None:
                if x is not None:
                    self._click_close(sc, x, "广告关闭")
                    _c.time.sleep(0.8)
                    return "close"
                sc.click(c, "领取")
                _c.time.sleep(0.8)
                return "claim"
            if done_rewarded and x is not None:
                self._click_close(sc, x, "广告关闭")
                _c.time.sleep(1.1)
                return "close"
            if x is not None and el >= AD_FALLBACK_AT:
                log(f"  「已获得奖励」分数长期不足 → 仅凭「关闭」关广告(t={el:.0f}s)")
                self._click_close(sc, x, "广告关闭(兜底)")
                _c.time.sleep(1.1)
                return "close_force"

        # ⭐ 2026-12-10 「已获得奖励」不再无条件否决盲点: 实测(sweep 12-10)结束卡上的
        #   该徽标会一直挂着 30~40s，而「关闭」认不出 → 旧逻辑只能等徽标自己消失，
        #   单轮白拖到 62~77s。现在: 过 35s + AD_END_HOLD 仍挂着 → 允许盲点**一次**；
        #   点完徽标仍在就不再加点（防真的误关待领弹窗）。「领取」在场始终绝不盲点
        #   （盲点落点就是弹窗右上角的 X，会把待领奖励刷掉）。
        if (x is None and c is None and not page_here
                and self.allow_blind and self.blind_left > 0 and el >= AD_FALLBACK_AT
                and now() - self.last_action >= AD_BLIND_GAP
                and (r is None or (self.rewarded_blind_left > 0
                                    and el >= AD_FALLBACK_AT + AD_END_HOLD))):
            # 连续盲点换落点（2026-12-23）: 同一坐标点 3 次 = 只试了 1 个位置；
            #   今天就是主点落在药丸右端圆角外 1px、3 次全空 → 换点才有第二/三次机会。
            blind_idx = AD_BLIND_TRIES - self.blind_left
            log(f"  广告层模板全失配且已过 {AD_FALLBACK_AT:.0f}s → 固定位盲点「关闭」"
                f"(剩 {self.blind_left} 次) @{ad_close_pos_alt(sc.w, blind_idx)}"
                + ("（结束卡「已获得奖励」仍挂着 → 不等它自己消失）" if r is not None else ""))
            sc.click_at(*ad_close_pos_alt(sc.w, blind_idx), "广告关闭(固定位兜底)")
            self.blind_left -= 1
            if r is not None:
                self.rewarded_blind_left -= 1
            self.last_action = now()
            _c.time.sleep(1.1)
            return "blind"
        return "idle"

    def gone(self, *, page_here: bool, grace: float | None = None) -> str | None:
        """广告层已消失的早退判定: 'page'（业务页在）/ 'gone'（都没回）/ None（继续等）。

        grace 缺省取 GONE_GRACE —— 这里不能直接写成默认参数: GONE_GRACE 在本类**后面**
        才定义（它挨着自己那段实测注释），写死会 NameError。
        """
        if grace is None:
            grace = GONE_GRACE
        # ⚠ 2026-12-07 计时改用 last_layer（含「已获得奖励」）: 原来只看可操作标志，
        #   某皮肤「关闭」字认不出、只有「已获得奖励」在 → 20s 后被判「广告层已消失」
        #   → 免费扫荡卡误报次数用尽（sweep_20261207-135923.log: 广告还在播，t=27 剩
        #   ad_rewarded，t=47 判 gone 提前跳出）。广告层任一标志在场都算「还在广告里」，
        #   真卡死由 AD_FALLBACK_AT 盲点 / timeout 兜底。
        if not self.seen_ad or now() - self.last_layer < grace:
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
        _c.time.sleep(settle)
        return True
    hit = st[AD_CLOSE] or st[AD_REWARDED]
    if hit is None:
        return False
    sc.click(hit, "关闭广告页(兜底)")
    _c.time.sleep(settle)
    return True


def ad_flow(sc: Screen, *, page: str, timeout: float = 60.0, claim: str = CLAIM,
            interval: float = 0.8, gone_grace: float = GONE_GRACE,
            blind: bool = True) -> str:
    """广告/免广告两种形态的通用状态机（8 个用例共用）。

    点完「免费/看广告」后调用。循环处理：
        give up(暂未获得奖励确认框)   → 点「放弃」退出（模态框，优先；不处理会卡死）
        jump_no(跳过卡弹窗)        → 点「不使用」，保住道具
        ad_rewarded + ad_close     → 点关闭（ad_rewarded ≥0.93 才认，防广告还在播就点）
        claim_btn(「恭喜获得」)     → 点领取
        已领取且回业务页            → 结束
    page: 业务页标志模板名（领取后回到它即算成功）。
    返回 'claimed' | 'page'（没领但已回业务页）| 'gone'（广告层已消失、业务页也没回）| 'timeout'。
    blind: 是否允许「模板全失配满 35s 后固定位盲点关闭」（默认允许）；
      无广告的链路（如转盘免费抽奖）应传 False，防止盲点误关未领取的业务弹层。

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
    w = AdWatch(claim=claim, settle=0.8, blind=blind)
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
        # ⭐ 2026-12-10 超预算早退: 广告 ≤30s，过了 60s 还没收手 = 真卡死。
        #   旧逻辑会一路等到 timeout(90~120s)，用户反馈「超时逻辑很久」。
        if w.overrun():
            log(f"广告流程超预算（t={w.elapsed:.0f}s，广告最长 {AD_MAX_AD:.0f}s）→ 提前收手")
            sc.shot("ad_overrun")
            return "timeout"
        _c.time.sleep(interval)
    return "timeout"


def play_ad(sc: Screen, *, page: str, entry: str | None = None,
            pos: tuple[int, int] | None = None, label: str = "广告",
            timeout: float = 60.0, appear: float = 15.0, ready: float = 15.0,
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
        _c.time.sleep(1.0)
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


