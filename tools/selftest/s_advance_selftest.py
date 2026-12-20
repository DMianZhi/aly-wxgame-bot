"""s_advance（快速进阶-S 装升蓝）离线自检 —— 列表页预筛判据的回归。

2026-10-16 用户一次实跑暴露的判据/坐标 bug（全部零消耗可复现）：
  ① S 徽标扫描区错用**材料格**列（LIST_AREA，基准 x 180~500），而 S 徽标贴在
     **主图格左上角**（基准 x≈65）→ 徽标整体在 ROI 之外，永远扫不到；
     日志里那条「列表页 y=275/276: S 行但无绿/白材料格」其实是材料格橙色被误当徽标。
  ② 白材料格还有一种「**大字牌**」（bbox 51x51、亮像素 area 仅 146~217）——
     牌面大部是深色底，mn>140 命中的只是亮缘/数字 → 被旧的 area>=250 + bbox<=48
     双重排除 → **白品质 S 装整行白丢**（用户原话：「第四行就是 S 白装啊」）。
  ③ s_rows 返回**徽标 y** 而非行中心 y（徽标在行顶，拿去点主图偏上 ~24px）。
 ④ 详情页「白材料槽」判据的取样带落在格子外（tile_rect 的格子实测在**上方 ~23px**）
    → 有白材料的槽也算 0.05 → 进了详情页立刻「本行已无绿/白材料 → 收手」。

夹具 = 2026-10-16 实跑时用户提供的 3 张页签真帧 + 1 张详情页真帧（存 shots/，不入库）；
缺夹具时本自检整体 SKIP（沿用 selftest_kit 的约定）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import selftest_kit as st  # noqa: E402
from tools.cases import s_advance as sa  # noqa: E402


class _Sc:
    """最小 Screen 替身：s_rows 只用到 w/h 与 grab()（不点击、不写盘）。"""

    def __init__(self, img):
        self.img = img
        self.w, self.h = img.shape[1], img.shape[0]

    def grab(self):
        return self.img


def _case(expect: list[int], label: str):
    def fn(rp):
        got = sa.s_rows(_Sc(rp.imgs[0]), None)
        return got == expect, f"页签「{label}」s_rows={got} 期望={expect}"
    return fn


def _case_detail(rp):
    """详情页材料槽判据(2026-10-16 用户实跑: 旧「数字牌中段 pill」取样带落在格子外
    → 有白材料的槽也全判无材料 → 刚进详情页就收手)。"""
    img = rp.imgs[0]
    g, w = sa.quality_cols(_Sc(img), img)
    return (g, w) == ([], [0]), f"详情页 quality_cols=(绿{g}, 白{w}) 期望=(绿[], 白[0])"


def _case_detail2(expect_w, label, frame):
    """详情页「白槽」判据在**无料/有料**两帧上的分辨(2026-10-16 用户实跑暴露:
    旧「整格灰白占比」在无料帧也有 0.06~0.15 → 误判有料 → 清零后加不回 → 卡死在数量 0 的面板)。"""
    def fn(rp):
        img = rp.imgs[0]
        g, w = sa.quality_cols(_Sc(img), img)
        return w == expect_w, f"{label}: 白槽={w} 期望={expect_w}"
    return fn


def _case_go(expect: bool, label: str):
    def fn(rp):
        img = rp.imgs[0]
        s = sa.go_ready(_Sc(img), img)
        return (s >= sa.GO_YELLOW_MIN) == expect, (
            f"{label}: 黄像素占比 {s:.2f} (阈值 {sa.GO_YELLOW_MIN}) 期望"
            + ("可进阶" if expect else "灰键不可进阶"))
    return fn


def _case_tab(expect: int, label: str):
    """页签**选中态**判据(2026-10-30 实跑 logs/sadv_20261030-164209.log)。

    事故: 四张页签模板只裁了一种状态(qa_tab_plane=选中态, 其余=未选中态) →
    列表页不在战机页签时 qa_tab_plane 掉到 0.53~0.78 → 「✗ 未找到 页签「战机」」,
    而 to_list 静默忽略失败 → 在副武器列表上按「战机」跑(进阶掉了「高能爆破弹」)。
    修法: 选中态 = 白字(r,g,b 全 >190, 占比 5~11%), 未选中 = 亮蓝字(严格 0.000)
    → qa.tab_selected 用白像素占比判, 与模板状态无关。
    """
    def fn(rp):
        got = sa.qa.tab_selected(_Sc(rp.imgs[0]))
        return got == expect, f"选中页签={got} 期望={expect}({label})"
    return fn


_TAB_IDX = {lb: i for i, (_k, lb) in enumerate(sa.qa.TABS)}   # 与 qa.TABS 同序: 战机/装甲/副武器/僚机


TABS = [
    ("战机", "_sadv_user_tab_zhanji.png", [752],
     "仅第 4 行(白材料) —— 修复前返回 []"),
    ("副武器", "_sadv_user_tab_fuwuqi.png", [317, 462, 752, 909],
     "4 行(3 白 + 1 绿) —— 修复前 0 行且点不进详情页"),
    ("僚机", "_sadv_user_tab_liaoji.png", [616],
     "仅第 3 行(绿材料)；行1/4 是**蓝品质**(牌底深蓝、数字是白字) —— 修复前误报 3 行"),
    ("装甲", "_sadv_user_tab_zhuangjia.png", [],
     "全行皆蓝品质 → 一行都不点(用户指认「第二行这个都没有白绿装」的那帧)"),
]

def _case_low_stop(rp):
    """经验见底 → **整个用例收工**（2026-12-20 用户口径）。

    旧行为（2026-10-31 口径）是「关弹窗、本行放弃、继续下一行」；实跑证明经验是
    **全账号共享**的，第一行见底后每一行都会照样弹同一堵墙，而每行都要白走一整轮
    ~35s（logs/sadv_20261220-200315.log 与 quickadv 20:01~20:03 数轮）。
    现在 qa.skip_if_mat_popup 命中「所选经验材料不足」时置 qa._LOW_STOP，
    s_advance._stop_if_low 把它翻成 STOP_ALL → run_tab/run 直接收工。

    断言（纯控制流，识别层打桩）：
      ① _LOW_STOP 置位时 refine_row_s 返回 STOP_ALL（不是 REFINE_SKIP）；
      ② 未置位时原样返回 REFINE_SKIP（未选料那种「只丢本行」的情况不能被连坐）；
      ③ run 见到 STOP_ALL → 一个页签就收工，后续页签全跳，且判成功。
    """
    from unittest import mock

    from tools.cases import quick_advance as qa      # sa.qa 是同一模块, 显式导入更清楚
    stopped = sa._stop_why

    # ① 见底 → STOP_ALL
    qa._LOW_STOP = True
    got_low = sa._stop_if_low(qa.REFINE_SKIP)
    # ② 没见底 → 原样 REFINE_SKIP
    qa._LOW_STOP = False
    got_skip = sa._stop_if_low(qa.REFINE_SKIP)
    qa._LOW_STOP = False

    # ③ run 层：第一个页签 STOP_ALL → 后续全跳
    seen: list[str] = []

    def fake_tab(sc, tab, label, cap):
        seen.append(label)
        qa._LOW_STOP = True
        return sa.STOP_ALL

    sc = _Sc(rp.imgs[0])
    sc.dry = False
    with mock.patch.object(qa, "to_bag", lambda *_a, **_k: True), \
            mock.patch.object(sa, "run_tab", fake_tab), \
            mock.patch.object(sc, "shot", lambda *_a, **_k: None, create=True):
        ok = sa.run(sc, sa.kit.Args())
    qa._LOW_STOP = False
    good = (got_low == sa.STOP_ALL and got_skip == qa.REFINE_SKIP
            and ok and seen == ["战机"])
    return good, (f"见底→{got_low}(期望 STOP_ALL={sa.STOP_ALL}) "
                  f"未见底→{got_skip}(期望 {qa.REFINE_SKIP}) "
                  f"run={ok}(期望 True) 跑过的页签={seen}(期望 ['战机']) "
                  f"(stop_why={stopped()})")

if __name__ == "__main__":
    st.run_one("s_advance 离线自检（列表页预筛 + 详情页判料，零消耗）",
               [(f"页签「{lb}」{note}", [fr], _case(ex, lb))
                for lb, fr, ex, note in TABS]
               + [("详情页第 1 槽白材料判识", ["_sadv_user_detail.png"], _case_detail),
                  ("详情页白槽·有白料帧(数字牌底灰白)", ["_sadv_user_detail.png"],
                   _case_detail2([0], "用户详情页", "_sadv_user_detail.png")),
                  ("详情页白槽·无料帧(数字牌底深蓝, 数量 0)", ["_sadv_fixture_fail_refine.png"],
                   _case_detail2([], "失败现场", "_sadv_fixture_fail_refine.png")),
                  ("详情页白槽·无料帧2(清单页判有料但详情四槽皆蓝)", ["_sadv_fixture_nomaterial.png"],
                   _case_detail2([], "无料留证", "_sadv_fixture_nomaterial.png")),
                  ("详情页「快速进阶」黄键在场→受得进阶", ["_sadv_user_detail.png"],
                   _case_go(True, "黄键源图")),
                  ("详情页灰键→判不可进阶(提前收手)", ["_sadv_user_detail2.png"],
                   _case_go(False, "灰键源图(当前指定消耗的装备已无法进阶)"))]

               # 页签选中态(2026-10-30 实跑: 只裁了一种状态的页签模板 → 「找不到战机页」)
               + [(f"页签选中态「{lb}」", [fr], _case_tab(_TAB_IDX[lb], lb))
                  for lb, fr, _e, _n in TABS]

               # 2026-12-20 用户口径: 经验见底 → 整个用例收工(不再逐行白试)
               + [("经验见底 → 全停(后续页签全跳)", ["_sadv_user_detail.png"], _case_low_stop)])
