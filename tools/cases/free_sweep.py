#!/usr/bin/env python
"""用例: 商城「免费资源」第 4 个免费 = 扫荡卡 x3（广告 → 领取，最多 5 轮）。

    ⚠ 免费按钮没有模板: 位置由卡 4 图标中心下移 FREE_BTN_DY 推导
      (图标中心 y≈1092 → 按钮中心 y≈1220)，所以是算坐标点，不是模板匹配。
    ⚠ 商城四个免费位只裁了第 4 个(mall_card4)，本用例只吃这一个位。
    链路: 首页 → 商城 → 卡4 → 点免费 → [kit.play_ad: 广告 → 点「关闭」→ 「恭喜获得」领取] →
          回商城(card4 重现) = 成功
    次数耗尽时 card4 不再出现 → 自动停（不误点别的卡）。

    2026-10-14: 广告段原来自写一套（等 ad_close → 等 ad_rewarded → 关 → 领），
      与 free_stamina 同一个病根 —— 只等 ad_rewarded（部分广告皮肤压根不出现）
      → 漏掉「关闭」和「领取」两条死路。现统一走 kit.play_ad（见 wb/kit.py）。

用法:
    uv run python tools/cases/free_sweep.py [--max=5] [--dry]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import kit  # noqa: E402
from wb.kit import log  # noqa: E402

FREE_BTN_DY = 128          # 免费按钮相对卡图标中心的纵向偏移
FLOW_TIMEOUT = 60          # 广告全链路超时（2026-12-10: 90→60，广告 ≤30s + 关闭 + 领取）
MALL_WAIT = 12.0           # 点完商城等卡片出现的上限（正常 ~1.2s）

PLAN = """[dry] 计划:
  首页 --(shop 商城)--> 商城页 --(mall_card4 第4个免费位)--> 点免费按钮(卡4中心下移128px)
  --> 广告 → 点「关闭」→ 「恭喜获得」→ 领取   (kit.play_ad 统一处理)
  --> 校验: mall_card4 重现(回商城页) = 本轮成功；最多 5 轮
  ⚠ 免费按钮是「卡4中心 + 128px」算出来的，没有独立模板（play_ad 支持 pos= 入口）
  ⚠ 「关闭」播放中就已经在(文字层 0.86~0.98)；「已获得奖励」部分皮肤**不显示**
     → 不能当唯一出口（2026-10-14 实测病根）"""


def goto_mall(sc: kit.Screen) -> bool:
    """确保在商城页(判据: card4 在场)；不在就从首页点商城进去。

    ⚠ 2026-12-06: 上一条 free_stamina 把「体力购买」弹窗留在首页(不压暗, is_home 仍 True)
      → 商城入口被整个盖住, 本用例报「找不到商城入口」。进来先清一次。
    """
    if sc.wait("mall_card4", 1.0):
        return True
    kit.close_stamina_popup(sc)
    for attempt in range(1, 3):
        # 等 5s 而不是一枪定成败: 上一个用例可能刚收尾(弹窗淡出/动画未完), 首页要缓一拍
        shop = sc.wait("shop", 5)
        if shop is None:
            if attempt == 1 and kit.goto_home(sc):   # 残留广告页/子页 → 先回首页再来一次
                log("找不到商城入口 → 已先回首页，重试")
                continue
            log("找不到商城入口，可能不在首页")
            sc.shot("sweep_fail_no_shop")
            return False
        sc.click(shop, "商城入口(shop)" + ("" if attempt == 1 else f"(第{attempt}次)"))
        if sc.wait("mall_card4", MALL_WAIT):
            return True
        # ⭐ 2026-11-05 (logs/sweep_20261105-094351.log): 上一条被 Ctrl+C 打断后游戏自己
        #   回首页，此刻仍在**入场动画**里 → 这一下「商城」被吞，12s 后误报
        #   「进不去商城页」。零消耗实测商城页 1.19s 就能进（不是页面坏了）。
        #   还在首页 = 丢点击 → 重点一次；已经不在首页 = 页面异常，别乱点。
        if not kit.is_home(sc):
            log(f"点「商城」后 {MALL_WAIT:.0f}s 没出现卡4，且已不在首页 → 页面异常，停手")
            sc.shot("sweep_fail_no_mall")
            return False
        log(f"点「商城」后 {MALL_WAIT:.0f}s 没进商城页 → 疑似丢点击，重点一次")
    log("进不去商城页")
    sc.shot("sweep_fail_no_mall")
    return False


def one_round(sc: kit.Screen, idx: int) -> bool:
    """一轮领取。True=继续下一轮，False=停(次数耗尽/异常)。"""
    card = sc.wait("mall_card4", 15)
    if card is None:
        log("card4 不在场: 不在商城页或次数已耗尽")
        sc.shot(f"sweep_fail_card{idx}")
        return False

    fx, fy = card[0], card[1] + FREE_BTN_DY
    log(f"card4=({card[0]},{card[1]}) → 免费按钮=({fx},{fy})")
    if sc.dry:
        log(f"[dry] 轮{idx}: 计划点免费按钮 ({fx},{fy}) → 广告 → 关闭 → 领取 → 校验 card4 重现")
        return True

    # 广告全链路（点坐标入口 → 跳卡/广告 → 关广告页 → 「恭喜获得」领取 → 回商城）
    res = kit.play_ad(sc, page="mall_card4", pos=(fx, fy), label="免费",
                      timeout=FLOW_TIMEOUT)
    if res != "ok":
        if res == "no_ad":
            # 2026-12-07 实跑: 该位免费次数用尽时卡片仍在、免费钮变绿勾 → 点空白无广告。
            log("该位免费次数可能已用完（免费钮已变「已领取」勾）→ 停止本轮")
        log(f"本轮未完成({res})")
        sc.shot(f"sweep_fail_{res}{idx}")
        return False
    log("回商城页，本轮完成 ✓")
    return True


def run(sc: kit.Screen, args: kit.Args) -> bool:
    if not goto_mall(sc):
        return False
    rounds = max(1, args.max) if args.max else 5
    done = 0
    for i in range(1, rounds + 1):
        log(f"--- 轮 {i}/{rounds} ---")
        if not one_round(sc, i):
            break
        done += 1
        if not sc.dry:
            kit.nap(1.1)
    log(f"完成 {done}/{rounds} 轮")
    return done > 0


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "free_sweep", "商城免费扫荡卡（卡4，最多 5 轮）", run,
        plan=PLAN, prefix="sweep_", lock_ttl=600, default_max=5,
    ))
