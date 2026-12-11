#!/usr/bin/env python
"""离线自检: free_star（兑换星辉）判定逻辑回放 —— 零消耗，不碰游戏窗口。

做法: 实测帧当「每步画面」，点一下就切到下一帧（点击驱动状态机）；
      wb.bot 的取帧/点击、cv2 落盘、time.sleep 全部换成替身 →
      用例自身分支（导航、已在页、金币→领取→校验、已领护栏、dry、并发锁）全跑一遍。

用法:
    uv run python tools/selftest/free_star_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit, selftest_kit as st  # noqa: E402
from tools.cases import free_star as fs  # noqa: E402

# 夹具（实测帧）—— 缺哪个该场景就 SKIP，不计入分母
F = {
    "home": "_rec_home_page.png",              # 首页
    "treasure": "_rec_treasure_page.png",      # 寻宝页
    "free": "_rec_exchange_page.png",          # 兑换页·金币在场（星辉未领）
    "claim": "_rec_exchange_claim.png",        # 「恭喜获得 星辉」+ 领取
    "done": "_rec_exchange_claimed.png",       # 已领：金币+红点消失，仍在兑换页
    "done_live": "_probe_star.png",            # 已领·2026-10-22 09:08 实拍（装饰金币还在）
}


def sc(dry: bool = False) -> kit.Screen:
    return kit.Screen(st.RECT, dry=dry, prefix="ex_")


def case_goto(rp):
    ok = fs.goto_exchange_page(sc())
    got = rp.real_clicks
    exp = [(681, 222), (399, 1433)]        # nav_treasure → ex_tab（2026-10-19 按新夹具重标定）
    good = ok and len(got) == 2 and all(abs(g[0] - e[0]) <= 8 and abs(g[1] - e[1]) <= 8
                                        for g, e in zip(got, exp, strict=False))
    return good, f"导航 ok={ok} 点击={got} 期望≈{exp}"


def case_already(rp):
    """已在兑换页 → 直接返回，一次都不点。"""
    ok = fs.goto_exchange_page(sc())
    good = ok and not rp.real_clicks
    return good, f"已在兑换页直接返回={ok} 点击={rp.real_clicks}(期望空)"


def case_claim(rp):
    """金币在场 → 点金币 → 「恭喜获得」→ 领取 → 校验金币消失。"""
    ok = fs.one_claim(sc())
    got = rp.real_clicks
    good = ok and len(got) == 2 and got[0][1] < 700 and got[1][1] > 1200
    return good, f"ok={ok} 点击(金币→领取)={got}"


def case_done_guard(rp):
    """已领态：带角标的金币没了 → 必须一次都不点，且要**判成已领**(不是失败)。"""
    ok = fs.one_claim(sc())
    got = rp.real_clicks
    good = (ok == "claimed") and not got
    return good, f"返回={ok!r}(期望 'claimed') 点击={got}(期望空 → 已领不乱点)"


def case_coin_late(rp):
    """金币**晚出**（进场动画）: 前 5s 画面无金币，之后才画出来 → 必须等出来照常领。

    ⭐ 2026-12-11 实跑事故回放: 01:07:34 进兑换页，3s 轮询窗口（8 拍）全 <0.86，
      判「今日已领」返回 code=0；同一时刻的留证帧上金币 0.95 明晃晃在屏上 ——
      当天唯一一次免费星辉白丢。旧代码在这里只会返回 'claimed' 且 0 次点击。
    """
    ok = fs.one_claim(sc())
    got = rp.real_clicks
    good = ok is True and len(got) == 2 and got[0][1] < 700 and got[1][1] > 1200
    return good, (f"返回={ok!r}(期望 True=真领到) 点击(金币→领取)={got} "
                  f"(旧代码: 'claimed' + 0 点击)")


def case_dry(rp):
    ok = fs.one_claim(sc(dry=True))
    good = ok and not rp.real_clicks and not rp.shots
    return good, f"dry 返回={ok} 点击={rp.real_clicks}(期望空) 写盘={rp.shots}(期望空)"


def case_lock(rp):
    """并发锁：第二个实例拿不到锁；释放后可再拿。"""
    name = "free_star_selftest_probe"
    with kit.single_instance(name, ttl=60) as g1:
        with kit.single_instance(name, ttl=60) as g2:
            good = g1 is True and g2 is False
    with kit.single_instance(name, ttl=60) as g3:
        good = good and g3 is True
    return good, f"首锁={g1} 二锁={g2}(期望 False) 释放后可拿={g3}"


if __name__ == "__main__":
    st.run_one("free_star 离线自检（点击驱动状态机，不消耗次数）", [
        ("首页→寻宝→兑换 导航", [F["home"], F["treasure"], F["free"]], case_goto),
        ("已在兑换页不重复点", [F["free"]], case_already),
        ("金币→抽奖→领取→校验", [F["free"], F["claim"], F["done"]], case_claim),
        ("已领护栏（无角标→判已领且不乱点）", [F["done"]], case_done_guard),
        ("已领·10-22 实拍帧", [F["done_live"]], case_done_guard),
        # 前 5s 停在「金币还没画出来」的已领态，5s 后翻到金币在场的帧
        ("金币晚出(进场动画 5s) → 等到照常领", [F["done"], F["free"], F["claim"], F["done"]],
         case_coin_late, {0: 5.0}),
        ("dry 只出计划且零副作用", [F["free"]], case_dry),
        ("并发锁互斥", [F["free"]], case_lock),
    ])
