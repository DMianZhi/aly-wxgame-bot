#!/usr/bin/env python
"""离线自检: 广告「关闭/已获得奖励」的白色文字识别 —— 换肤免疫。

背景（2026-10-13 病根）: 微信广告浮层每换一个广告皮肤，药丸底色/透出的
背景就变，颜色模板得分跟着漂移 —— 当日皮肤上 ad_rewarded_v3 只剩 0.91~0.92，
低于 TEMPLATE_MIN=0.93 的闸门 → ad_flow 的「两者同时命中才点关闭」永不成立，
广告关不掉（当天十几张 *_unknown 留证帧全是这一种病根）。

修复思路: 识别对象从「按钮」换成「白色字形」。浮层的「关闭」「已获得奖励」
白色文字跨皮肤不变（变的只是药丸底色和背景），二值化后匹配天然免疫换肤。
安全属性在文字层依然成立: 播放中「关闭」二字已经在了（左侧带倒计时数字），
但左药丸没有「已获得奖励」→ 文字闸门照样拦住，不会提前点关闭。

夹具（真帧，缺了 → SKIP，与其他自检同策略）:
    * _rec_ad_endcard.png   —— 2026-10-13 实测到账帧（当日失效皮肤，835x1516）
    * _run/_ad_state.png 等 —— 2026-10-11 实跑到账/播放帧（818x1507）
    * _ad_zhongan_endcard.png —— 2026-10-26「众安」皮肤到账帧（815x1507，字重更粗 + 黑描边，
      旧字形模板只剩 0.807/0.811 → 当天免费扫荡卡被误判成「次数用尽」）

覆盖:
    ① 到账帧: ad_flow 走文字路径点掉关闭（回归 0.91~0.92 被 0.93 闸死的确切病根）
    ② 播放帧: 零点击（安全属性: 文字闸门拦住播放中的「关闭」）
    ③ 阈值余量审计: 闸门两侧余量 ≥0.02（分数取**全候选最高分**）+ 断言生产判定
       （到账帧全命中 / 播放帧全拦住）—— 逐**字形变体**取最优（2026-10-26 变形变体）
    ④ 换肤字重变体: 「众安」到账帧同样能点掉广告（回归 10-26 的病根）

用法:
    uv run python tools/selftest/ad_text_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402

from wb import kit, selftest_kit as st  # noqa: E402
from wb.bot import (TEXT_MATCH, _bin_glyph, _txt_variants, best_scale_score,  # noqa: E402
                    match_adaptive)
from wb.cfg import SHOTS_DIR  # noqa: E402

ENDCARD = "_rec_ad_endcard.png"          # 实测到账帧（2026-10-13 失效皮肤）
ZHONGAN = "_ad_zhongan_endcard.png"      # 实测到账帧（2026-10-26 众安皮肤，字重更粗）
TRYPLAY = "_ad_tryplay_end.png"          # 实测到账帧（2026-11-04「试玩已结束」橙底皮肤）
GONE = "_run/_ad_gone.png"               # 广告已关（负样本）
STATE = "_run/_ad_state.png"             # 到账帧（旧皮肤）
S11 = "_run/_adstart_11.png"             # 到账帧（旧皮肤）
PLAY0 = "_run/_adstart_0.png"            # 播放中（关闭带倒计时 → 不可点）
PLAY5 = "_run/_adstart_5.png"            # 播放中
PLAY10 = "_run/_adstart_10.png"          # 播放中（白屏闪帧）

# 「到账帧」集合（**只收走字形路径的皮肤**）—— 闸门余量审计用。
#   ⛔ _ad_tryplay_end.png 不进来: 它是**颜色路径**皮肤（字形在播放帧上 0.863 会调穿
#   闸门，所以特意不裁它的「关闭」字形）→ 放进来只会把 ad_close 的「到账最低」砸到 0.705。
#   它的生产路径由 ⑤ 和 ad_close_selftest ①c/⑭ 覆盖。
ENDCARDS = [ENDCARD, ZHONGAN, STATE, S11]
PLAYS = [PLAY0, PLAY5, PLAY10]


def _max_score(frame: str, name: str) -> float:
    """全候选 + **全部字形变体**的最高分（不管闸门）供余量审计。

    ⚠ 别改回 `match_adaptive(…, threshold=0.0)`: 那是**首个候选**的分（0.0 阈值下
      第一个候选就「命中即停」），会把正常闸门报成调穿（见 bot.best_scale_score）。
    ⚠ 也别只看 `_txt`: 2026-10-26 起同一句话可能有多份字形变体（换肤后字重变了），
      审计要跟生产一致 —— 任一变体命中就算命中。
    """
    img = cv2.imread(str(SHOTS_DIR / frame))
    return max(best_scale_score(img, t, pre=_bin_glyph)[0]
               for t in _txt_variants(name))


def _gate_hit(frame: str, name: str) -> bool:
    """**生产判定**: 与 find_on_frame 的文字路径同口径（逐变体、首个命中即算）。"""
    img = cv2.imread(str(SHOTS_DIR / frame))
    return any(match_adaptive(img, t, TEXT_MATCH[name], pre=_bin_glyph) is not None
               for t in _txt_variants(name))


def case_endcard(rp):
    """① 到账帧: 广告被文字路径点掉（恰好 1 次，位置在右上药丸内）。"""
    ok = kit.ad_flow(kit.Screen(st.RECT, dry=False), page="ad_rewarded",
                     timeout=6.0, interval=2.0)
    clicks = rp.real_clicks
    good = (len(clicks) == 1 and 730 <= clicks[0][0] <= 820
            and 100 <= clicks[0][1] <= 160)
    if not good:
        print(f"[!!] 到账帧点击异常: {clicks} (期望恰好 1 次且落在右上药丸)")
    return good, f"ad_flow={ok} 点击={clicks}"


def case_playing(rp):
    """② 播放帧: 全程零点击（「已获得奖励」文字闸门拦住）。"""
    kit.ad_flow(kit.Screen(st.RECT, dry=False), page="ad_rewarded",
                timeout=3.0, interval=2.0)
    return st.no_click_on("广告播放期", rp, PLAY0), f"点击={rp.real_clicks}"


def case_margin(rp):
    """③ 阈值余量审计: 闸门两侧余量 ≥0.02，防止后人随手调参调穿。

    两件事一起查（缺一个都不行）:
      A) **余量**: 拿「全候选最高分」算 —— 到账最低 ≥ 闸门+0.02 且 闸门 ≥ 播放最高+0.02
      B) **生产判定本身**: 到账帧全得命中（走的就是 find_on_frame 那条文字路径）、
         播放帧一个都不准命中 —— 这才是真正的安全属性，也顺带盖住
         「灰区精修会不会把播放帧救成假阳性」这个风险。
    """
    bad = []
    for name, gate in TEXT_MATCH.items():
        pos = [_max_score(f, name) for f in ENDCARDS]
        neg = [_max_score(f, name) for f in PLAYS]
        lo, hi = min(pos), max(neg)
        miss = [f for f in ENDCARDS if not _gate_hit(f, name)]      # 到账漏检
        fp = [f for f in PLAYS if _gate_hit(f, name)]               # 播放误命中
        margins = lo - gate >= 0.02 and gate - hi >= 0.02
        prod = not miss and not fp
        line = (f"{name}: 闸门={gate} 到账最低={lo:.3f} 播放最高={hi:.3f} "
                f"余量=({lo - gate:+.3f},{gate - hi:+.3f}) "
                f"生产判定={'✓' if prod else f'✗ 到账漏检{miss} 播放误命中{fp}'}")
        print(f"  [{ 'ok  ' if margins and prod else '!!  ' }] {line}")
        if not (margins and prod):
            bad.append(name)
    return not bad, f"异常闸门: {bad or '无'}"


def case_zhongan(rp):
    """④ 换肤字重变体: 2026-10-26「众安」到账帧也能点掉广告。

    当天病根: 字重更粗 + 黑描边 → 基准字形模板只剩 0.807/0.811（<0.86），
    ad_flow 认不出广告层 → 8s 后判「广告层已消失」→ 免费扫荡卡误报次数用尽。
    """
    ok = kit.ad_flow(kit.Screen(st.RECT, dry=False), page="ad_rewarded",
                     timeout=6.0, interval=2.0)
    clicks = rp.real_clicks
    good = (len(clicks) == 1 and 730 <= clicks[0][0] <= 800
            and 100 <= clicks[0][1] <= 160)
    if not good:
        print(f"[!!] 众安到账帧点击异常: {clicks} (期望恰好 1 次且落在右上「关闭」)")
    return good, f"ad_flow={ok} 点击={clicks}"


def case_tryplay(rp):
    """⑤ 2026-11-04 新皮肤「试玩已结束」: 也能点掉广告。

    当日病根: 橙底皮肤的 ad_close 颜色变体只有 0.556、文字变体 0.720，ad_rewarded
    0.41 / 0.713 —— 整套广告判据全灭 → ad_flow 只能空等到 timeout，收尾也没有返回键。
    修复: 新裁 ad_close_v5（颜色，播放帧仅 0.40~0.45）+ ad_rewarded_txt_v3（字形，
    播放帧 0.73）+ 与皮肤无关的 35s 固定位兜底。「关闭」字形变体特意不裁 —— 与
    播放中那串「🔊|关闭」同构，播放帧 0.863 会调穿闸门。
    """
    ok = kit.ad_flow(kit.Screen(st.RECT, dry=False), page="ad_rewarded",
                     timeout=12.0, interval=2.0)
    clicks = rp.real_clicks
    good = (len(clicks) == 1 and 690 <= clicks[0][0] <= 810
            and 100 <= clicks[0][1] <= 165)
    if not good:
        print(f"[!!] 新皮肤点击异常: {clicks} (期望恰好 1 次且落在右上「关闭」)")
    return good, f"ad_flow={ok} 点击={clicks}"


SCENES = [
    ("到账帧走文字路径点掉广告", [ENDCARD, GONE], case_endcard),
    ("播放帧零点击(文字闸门)", [PLAY0], case_playing),
    ("TEXT_MATCH 闸门余量审计", ENDCARDS + PLAYS, case_margin),
    ("众安皮肤到账帧走文字变体点掉广告", [ZHONGAN, GONE], case_zhongan),
    ("「试玩已结束」新皮肤(橙底)到账帧 → 点关闭", [TRYPLAY, GONE], case_tryplay),
]

if __name__ == "__main__":
    st.run_one("广告文字识别（换肤免疫）离线自检", SCENES)
