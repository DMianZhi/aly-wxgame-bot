#!/usr/bin/env python
"""离线自检: 2026-12-24 版本更新的四处变化 —— 零消耗，不碰游戏窗口。

覆盖(全部用**真机真帧**, fixtures/ 里都是 845x1521 原帧):
  ① 商城入口换皮: shop_v2 必须命中、旧 shop 必须不命中(说明是「加变体」而不是降阈值);
     且命中中心落在横幅内(点得到)。
  ② 快速进阶改价: 新真帧(金币 4538) cost_ok=True; 事故帧 43966、旧价 5538 都必须 False。
  ③ 快速进阶新布局: 详情页绿/白判据(第 3 列绿、第 4 列白) + 数量面板读数 [5,2,4,1]
     —— 这两条锁的是「旧坐标在新版 UI 上还能不能读对」。
  ④ 「自动填充经验」: 两个新模板命中; 开关颜色判态(关=灰/开=青);
     面板打不开时 ensure_autofill 必须**优雅退回**(不炸、不改设置)。
  ⑤ 战队捐献「一键捐献」: 按钮颜色+位置判据必须给出 4 个中心(金币在左/钻石在右,
     蓝=捐献1次/黄=一键捐献); 选键逻辑(一键优先/逐次兜底)必须落在对应中心上。
  ⑥ 免费体力「没领到不许报成功」: 弹窗真帧能找到「免费」且颜色判据认得出蓝键;
     把按钮整块抹成卡片底 → 颜色判据必须认不出(→ one_round 返回 fail), 而不是旧的
     「次数用尽 → exhausted → code=0」。
     ⚠ _ts_upd24_fs_grey.png 是把真帧「免费」键**去饱和**合成的, 只用于证明颜色判据
     能把灰键和蓝键分开(不代替真机灰键帧; 真机灰键帧 _fs_popup_exhausted.png 由
     free_stamina_selftest 覆盖); _ts_upd24_fs_nofree.png 同理是抹块合成。
     两张都在 _ensure_synth() 里按需重建, 抽查命名 _ts_ 前缀 → 不入 fixtures/。

用法:
    uv run python tools/selftest/upd20261224_selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from tools.cases import free_stamina as fs  # noqa: E402
from tools.cases import guild_donate as gd  # noqa: E402
from tools.cases import quick_advance as qa  # noqa: E402
from wb import bot as _bot  # noqa: E402
from wb.cfg import SHOTS_DIR  # noqa: E402
from wb.croplab import TEMPLATES_DIR, _match_one  # noqa: E402

HOME = "_upd24_home.png"             # 首页(新版商城横幅)
QADET = "_upd24_qa_detail.png"       # 详情页(0/0/绿2/0, 金币 4538, EXP 已自动填满)
QADETFULL = "_upd24_qa_detail_full.png"  # 详情页(5/2/绿4/1, 金币 50711)
QTYMAX = "_upd24_qa_qty_max.png"     # 数量面板展开(5/2/4/1)
QAPANEL = "_upd24_qa_panel.png"      # 自动填充经验面板(开关=关)
QAPANEL_ON = "_upd24_qa_panel_on.png"  # 同上, 开关=开
DONATE = "_upd24_donate.png"         # 战队捐献页(两张卡 × 捐献1次/一键捐献)
FSPOP = "_upd24_fs_popup.png"        # 体力购买弹窗(有蓝「免费」, 今日剩余 4)
FSGREY = "_ts_upd24_fs_grey.png"     # **合成**: 上面那帧「免费」键去饱和 = 灰键(验颜色判据)
FSNONE = "_ts_upd24_fs_nofree.png"   # **合成**: 同上, 「免费」键整块抹成卡片底(既不认识也不灰)
GATE_NEG = "_qa_gate_43966.png"      # 旧事故帧(金币 43966)
GATE_OLD = "_qa_cost_5538_real.png"  # 旧价真帧(5538) —— 新版必须拦住

FAILS: list[str] = []


def need(*names: str) -> bool:
    miss = [n for n in names if not (SHOTS_DIR / n).is_file()]
    if miss:
        print(f"[SKIP] 缺真帧: {miss}")
        return False
    return True


def img(name: str):
    return cv2.imread(str(SHOTS_DIR / name))


def check(tag: str, ok: bool, detail: str) -> None:
    print(f"[{'ok  ' if ok else 'FAIL'}] {tag}: {detail}")
    if not ok:
        FAILS.append(tag)


class _Still:
    """单帧假 Screen: grab/roi/find 都走真帧, 不碰窗口。"""

    dry = False
    th = 0.86

    def __init__(self, img, *, w=845, h=1521):
        self.img = img
        self.w, self.h = w, h
        self.taps: list[tuple[int, int]] = []
        self.frames = [img]
        self.i = 0

    def grab(self, *_a, **_k):
        return self.frames[min(self.i, len(self.frames) - 1)]

    def invalidate(self, *_a, **_k):
        pass

    def roi(self, x: int, y: int, w: int, h: int, img=None):
        bx, by, bw, bh = _bot.ref_rect_to_client(x, y, w, h, self.w, self.h)
        return (self.img if img is None else img)[by:by + bh, bx:bx + bw]

    def find(self, name: str, th: float | None = None, fresh: bool = False):
        return _bot.find_on_frame(self.grab(), name, self.th if th is None else th)

    def look(self, *names: str, th: float | None = None, fresh: bool = False):
        floor = self.th if th is None else th
        img = self.grab()
        return {n: _bot.find_on_frame(img, n, floor) for n in names}

    def tap(self, name: str, *, th: float | None = None, wait: float = 0.0,
            tries: int = 1, label: str = ""):
        hit = self.find(name, th)
        if hit is None:
            return False
        self.click(hit, label or name)
        return True

    def click(self, hit, what: str = "", **_k):
        self.taps.append((int(hit[0]), int(hit[1])))

    def click_at(self, x: int, y: int, what: str = "", **_k):
        self.taps.append((int(x), int(y)))

    click_base = click_at

    def shot(self, *_a, **_k):
        return None


def case_shop():
    """① 商城入口换皮 → 只加 _v2 变体, 不改阈值。"""
    if not need(HOME):
        return
    frame = img(HOME)
    new = _match_one(frame, TEMPLATES_DIR / "shop_v2.png")
    old = _match_one(frame, TEMPLATES_DIR / "shop.png")
    # 横幅实测 x 39..229 / y 293..373(845x1521) —— 点击点必须落在里面
    hit = qa._find(_Still(frame), "shop")
    inside = (hit is not None and 39 <= hit[0] <= 229 and 293 <= hit[1] <= 373)
    check("① 商城入口变体", new[0] >= 0.90 and old[0] < 0.86 and inside,
          f"shop_v2={new[0]:.3f} 旧shop={old[0]:.3f}(<0.86) 命中={hit[:2] if hit else None}(在横幅内={inside})")


def case_cost_gate():
    """② 成本闸门新价 4538。"""
    if not need(QADET):
        return
    got = qa.cost_ok(_Still(img(QADET)))
    iou = qa._cost_iou(_Still(img(QADET)), qa._tpl("qa_cost4538"))
    detail = f"新真帧(4538)={got} IoU={iou:.3f}(需 ≥{qa.COST_IOU:.2f})"
    ok = bool(got) and iou is not None and iou >= qa.COST_IOU + 0.2
    if need(GATE_NEG):
        neg = qa.cost_ok(_Still(img(GATE_NEG)))
        ok = ok and neg is False
        detail += f" | 事故帧43966={neg}(期望 False)"
    if need(GATE_OLD):
        old = qa.cost_ok(_Still(img(GATE_OLD)))
        ok = ok and old is False
        detail += f" | 旧价5538={old}(期望 False)"
    check("② 成本闸门 4538", ok, detail)


def case_layout():
    """③ 新布局下绿/白判据与数量面板读数(旧坐标是否还读得对)。"""
    if not need(QADETFULL):
        return
    frame = img(QADETFULL)
    sc = _Still(frame)
    greens = qa.green_cols(sc, frame)
    feeds = qa.feed_cols(sc, frame)
    whites = [i for i in range(4) if qa.tile_white(sc, i, frame) >= qa.WHITE_MIN]
    ok = greens == [2] and 3 in whites and feeds == [2, 3]
    detail = f"绿列={greens}(期望[2]) 白列={whites}(期望含3) 可喂列={feeds}(期望[2,3])"
    if need(QTYMAX):
        qty = img(QTYMAX)
        read = [qa.panel_count(_Still(qty), i, qty) for i in range(4)]
        ok = ok and read == [5, 2, 4, 1]
        detail += f" | 面板读数={read}(期望[5,2,4,1])"
    check("③ 新布局判据", ok, detail)


def case_autofill():
    """④ 「自动填充经验」: 模板 + 开关颜色判态 + 面板打不开时的优雅退回。"""
    if not need(QADET, QAPANEL, QAPANEL_ON):
        return
    det = img(QADET)
    entry = _match_one(det, TEMPLATES_DIR / "qa_autofill.png")
    save_off = _match_one(img(QAPANEL), TEMPLATES_DIR / "qa_af_save.png")
    off_state = qa.af_switch_on(_Still(img(QAPANEL)))
    on_state = qa.af_switch_on(_Still(img(QAPANEL_ON)))
    # 面板打不开(只有详情页帧): 必须点一次「自动」就放弃, 返回 False, 不抛异常
    sc = _Still(det)
    got = qa.ensure_autofill(sc)
    graceful = got is False and len(sc.taps) == 1
    ok = (entry[0] >= 0.90 and save_off[0] >= 0.90
          and off_state is False and on_state is True and graceful)
    check("④ 自动填充经验", ok,
          f"入口={entry[0]:.3f} 保存键={save_off[0]:.3f} 开关(关帧)={off_state}(期望False) "
          f"开关(开帧)={on_state}(期望True) 面板缺失时={got} 点击={sc.taps}(期望 1 次)")


def case_donate():
    """⑤ 捐献页 4 个按钮的判位(颜色 + 左右)。"""
    if not need(DONATE):
        return
    frame = img(DONATE)
    got = gd._btn_centers(_Still(frame), frame)
    want = {"gold_single": (159, 1131), "gold_one": (322, 1131),
            "diamond_single": (546, 1131), "diamond_one": (710, 1131)}
    bad = {k: (got.get(k), v) for k, v in want.items()
           if got.get(k) is None or abs(got[k][0] - v[0]) > 6 or abs(got[k][1] - v[1]) > 6}
    sc = _Still(frame)
    picks = {f"{k}_{'one' if o else 'single'}": gd._pick_button(sc, k, one_shot=o)[:2]
             for k in ("gold", "diamond") for o in (True, False)}
    want_pick = {"gold_one": ((322, 1131), "一键捐献"),
                 "gold_single": ((159, 1131), "捐献1次"),
                 "diamond_one": ((710, 1131), "一键捐献"),
                 "diamond_single": ((546, 1131), "捐献1次")}
    bad_pick = {k: (picks[k], v) for k, v in want_pick.items()
                if picks[k][0] is None or picks[k][0][0] != v[0][0] or picks[k][1] != v[1]}
    check("⑤ 一键捐献判位/选键", not bad and not bad_pick,
          f"{got}" + ("" if not bad else f" 偏差={bad}")
          + f" | 选键={ {k: v[0] for k, v in picks.items()} }"
          + ("" if not bad_pick else f" 选键偏差={bad_pick}"))


def case_free_stamina():
    """⑥ 免费体力: 有按钮要找到; 没按钮且不灰 → 必须判 fail(不许静默成功)。"""
    if not need(FSPOP, FSGREY, FSNONE):
        return
    frame = img(FSPOP)
    hit = fs.wait_free(_Still(frame))
    found = hit is not None and hit[2] >= 0.86
    kind_on, pos_on = fs.free_state(_Still(frame))
    kind_grey, _ = fs.free_state(_Still(img(FSGREY)))
    kind_none, _ = fs.free_state(_Still(img(FSNONE)))
    # 真帧上「模板查不到 but 蓝按钮在场」→ 必须按坐标点(而不是判次数用尽)
    sc2 = _Still(img(FSNONE))
    sc2.frames = [img(FSNONE)]
    round_none = fs.one_round(sc2, 1)
    ok = (found and kind_on == "on" and abs(pos_on[0] - 615) <= 6
          and kind_grey == "grey" and kind_none == "none"
          and round_none == "fail")
    check("⑥ 免费体力不许假成功", ok,
          f"真帧找到免费={found}(score={hit[2]:.3f}) 颜色判={kind_on}{pos_on} "
          f"灰帧={kind_grey}(期望grey) 抹掉帧={kind_none}(期望none) "
          f"抹掉帧 one_round={round_none}(期望 fail)")


def _ensure_synth() -> None:
    """合成夹具按需重建(幂等; 只依赖真帧 FSPOP, 不入 fixtures/)。"""
    if not (SHOTS_DIR / FSPOP).is_file():
        return
    base = img(FSPOP)
    if not (SHOTS_DIR / FSGREY).is_file():
        out = base.copy()
        roi = out[870:980, 490:740]
        g = cv2.cvtColor(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        out[870:980, 490:740] = np.clip(g * 0.75 + 30, 0, 255).astype(np.uint8)
        cv2.imwrite(str(SHOTS_DIR / FSGREY), out)
        print(f"[夹具] 已合成 {FSGREY}（{FSPOP} 的「免费」键去饱和 = 灰键）")
    if not (SHOTS_DIR / FSNONE).is_file():
        out = base.copy()
        out[870:980, 490:740] = out[880, 480]
        cv2.imwrite(str(SHOTS_DIR / FSNONE), out)
        print(f"[夹具] 已合成 {FSNONE}（{FSPOP} 的「免费」键抹成卡片底）")


def main() -> int:
    print(f"模板目录 {TEMPLATES_DIR}  帧目录 {SHOTS_DIR}")
    _ensure_synth()
    case_shop()
    case_cost_gate()
    case_layout()
    case_autofill()
    case_donate()
    case_free_stamina()
    print()
    if FAILS:
        print(f"FAIL {len(FAILS)} 项: {FAILS}")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
