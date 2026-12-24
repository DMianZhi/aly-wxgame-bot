#!/usr/bin/env python
"""用例: 快速进阶（把背包里的绿色装备当材料吃掉，循环到没有「绿≥2」的行）。

    链路:
    首页 --(warehouse_btn)--> 仓库(wh_title) --(wh_bag)--> 背包(bag_title)
    --(qa_entry 快速进阶)--> 列表页「选择快速进阶装备」(qa_title)
    四页签依次(战机/装甲/副武器/僚机, qa_tab_*):
        扫列表(视口内不够就上滑)找「有绿装」的行 → 点该行主图 → 详情页(qa_dtitle)
          ┌ 数量面板: 每槽「−」点到变灰(=0); 绿槽「+」×2 → qa_ok 确定
          │ ⭐ 2026-12-24: 先把游戏里的「自动填充经验」开着(qa_autofill → 开关 → qa_af_save)
          │    → 确定后经验自动配好, 下面三步**整段跳过**; 没开/旧版本才走
          │    qa_pickexp 选择经验 → qa_auto 自动选择 → qa_mok 确认
          │ qa_go 快速进阶(黄) → 二次确认弹窗 qa_confirm → 「恭喜获得」→ claim_btn 领取
          └ 回详情页(材料刷新成游戏默认值) → 重复, 直到绿槽数量 < 2
        详情页 X(sweep_close) → **直接回背包**(实测, 不回列表页)
        → 重新 qa_entry 进列表页 → 重新点页签(重进后页签回到战机)
    收尾: run_case 统一回首页

⚠ 绿装判据 = 材料格下方**数字牌底色**, 不是边框也不是图面: 边框只 2~3px, 且第 4 格
   (白框)的图面天然带绿色水晶 —— 按边框取样会把「白框绿图」误判成绿装(实测其顶边
   43 个绿像素 > 绿装格 22 个)。数字牌是 60x30 实心色块直接标品质: 实测 38% vs 0%。
   列表页的绿簇预筛故意放宽(≥1 簇) —— 详细判绿在详情页做(数字牌过硬), 认错顶多多进一次
   详情页, 不会漏(把白框绿图行点开, 里面自然没绿装, 榨不动直接退)。
⚠ 槽内数量**不读数字、不用 OCR**: 「−」点到底**停在 0 不回绕**, 所以「点几下 − 才变灰」
   就是该槽数量 —— 既清零又数出绿槽有几件, 一举两得。实测「+」封顶在持有数。
⚠ 「调整数量」与「确定」同位置同形状(只差字色) → 实测互命中 0.789, 查它抬到 TH_ADJ;
   页面标志靠 qa_dtitle(含 ? 图标) 与列表页 qa_title 区分(实测互不命中 0.593/0.549)。
⚠ 已访问去重: 绿装只剩 1 件的行**榨不干、仍留在列表里**, 会被反复选中 → 死循环。
   用「行内主图裁剪 + 逐像素平均差」记住访问过的行(上滑后行位置变, 但行内容不变)。
   ⚠ 不用模板匹配做这层去重: 低对比裁剪上 TM_CCOEFF_NORMED 会在任意位置假命中(老坑)。
⚠ 2026-12-24 版本更新(用户口径: 按新价改闸门 + 开启并保留自动填充):
   · 「绿基材 + 2 绿」的金币 **5538 → 4538**(经验需求 843540 → 223500) → 成本闸门换字模
     templates/qa_cost4538.png, COST_RECT 重测(区分度: 4538 真帧 1.000 / 旧价 0.525 /
     事故帧 43966 0.404);
   · 详情页右侧新增「自动」→「自动填充经验」面板(开关 + 大/小经验优先 + 保存), 开着时
     数量一确定经验就自动配好 → 用例开启并保留它, 每轮省三次点击;
   · 详情页/数量面板的**布局**也换了皮(槽中心 114/211/307/403 → 127/224/321/419,
     材料格 92x86 → 82x118): 旧坐标实测**仍落在按钮与数字牌上**(绿/白牌判据、面板读数
     [5,2,4,1] 都一次读对), 所以坐标没动 —— 动了会把老夹具全部打爆。

⚠ 二次确认弹窗是「消耗金币/经验高于手动进阶」的提示 + 「今日不再提示」勾选框:
   **不勾**那个框(不替用户改游戏设置), 每轮都当它存在来处理; 但它也可能已被勾掉而不弹,
   所以点完 qa_go 后按「弹窗或结果页」二选一等(见 refine_row)。

用法:
    uv run python tools/cases/quick_advance.py [--max 6] [--dry]
    --max N  单个页签最多处理几行(防呆, 默认 6)
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb import bot as _bot, kit  # noqa: E402
from wb.kit import log  # noqa: E402

TH = 0.86                # 通用阈值
TH_ADJ = 0.90            # 「调整数量」: 与「确定」同类同位置(互命中 0.789) → 抬高
TH_CLAIM = 0.92          # 「领取」: 多页同款(弹层实测 0.945) → 抬高
TH_ENTRY = 0.88          # 「快速进阶」入口绿键
TH_EXPLOW = 0.90         # 「所选经验材料不足」弹窗(文字行 / 蓝色「选择经验」)
# ⚠ 2026-12-13 新增: 详情页上的**另一种**弹窗 ——
#   「尚未选择经验材料，无法进行快速进阶，请先选择足够的经验材料。」
#   (真帧 shots/_quickadv_fail_tab_armor.png / _star_fail_unknown_page.png 同帧)
#   起因: 详情页淡入早期 page() 误判 LIST → 切页签的点击落在详情页黄键「快速进阶」上
#   (页签 x=304/449, y=1299 与黄键同一带) → 没选料就按了进阶 → 弹它。
#   它盖在详情页上、**没有 X**(只有蓝「取消进阶」/ 绿「选择经验」)，用例一直点详情页
#   右上 X 白点 20 次；之后的用例又把它当「体力购买」弹窗死点 X → 整批 code=1 连坐
#   (logs/quickadv_20261213-010841.log + 01:10~01:17 全部用例)。
TH_NOPICK = 0.92         # 两行固定文案 qa_nopick: 真帧正验 1.000 / 141 张夹具帧 ≤0.75
NOPICK_CANCEL = (281, 903)   # 蓝「取消进阶」中心(基准 845x1521 真帧实测)
NOPICK_PICK = (592, 902)     # 绿「选择经验」中心(兜底路径: 开选料面板再关)

REF = (814, 1507)        # 模板与坐标的实测帧尺寸
NAP_UI = 0.7             # 普通界面反应(用户明确要求加快 → 每次点击后都有 page() 复判兜底)
NAP_FAST = 0.08          # ± 连点间隔
NAP_OPEN = 1.2           # 点开详情页/关页
REFINE_SKIP = -2         # refine_row: 成本闸门不过 / 未选料 → 跳过该行(不是错误)
# ⭐ 2026-12-20 用户口径: 「识别到经验不足就结束案例, 不用继续案例了」。
#   经验材料是**全账号共享**资源 —— 第一行弹出「所选经验材料不足」就说明这管经验见底,
#   后面的行/页签必然同样弹它。旧行为是「本行放弃、继续下一行」(2026-10-31 口径):
#   实跑 logs/quickadv_20261220-195833.log 20:01:51 / 20:02:26 / 20:02:51 连弹三次,
#   每次照样走完「调整数量→清零→加料→选经验→点黄键」一整轮(~35s)才失败 → 纯浪费。
#   现在: 第一次见到它 → 关弹窗(零消耗) → 置 _LOW_STOP → run_tab/run 立刻停, 后续全跳。
_LOW_STOP = False        # True = 本轮已判「经验不足」→ 整个用例收工（不是只丢一行）
EXPLOW_PICK = (280, 914)  # 兜底: 材料不足弹窗里「选择经验」蓝键中心(基准坐标, 模板失配时用)
COST_IOU = 0.70           # 闸门门限。实测: 新真帧 4538(2026-12-24 重裁) 1.000; 事故帧 43966 0.404
#   ⚠ 2026-12-24 版本更新: 「调整经验与金币消耗数量让进阶更划算」——
#     同一件「绿基材 + 2 件绿材料」的金币从 **5538 降到 4538**(经验需求 843540 → 223500,
#     真机实测留证 shots/_upd24_qa_detail.png)。用户确认按新价改闸门:
#     字模改成 templates/qa_cost4538.png, COST_RECT 跟着数字位置重测。
#     区分度复测: 4538 真帧 1.000 / 旧价 5538 帧 0.525 / 事故帧 43966 0.404 → 照样分得开。
#     旧注释存档(5538 时代的标定, 只作历史参考):
#   ⚠ 2026-12-15 真机全线误拦(用户: 「识别不到 5538, 一直跳过」): 00:41 那轮每行都读到
#     0.659 < 0.70 → 4 个页签 11 行全被跳过、进阶 0 次。**画面里确实是 5538**(留证
#     _quickadv_cost_mismatch_1.png 放大可读), 是字模过时了: 旧字模是 814 宽帧裁的,
#     左边还带着金币图标的白色高光点(4x21px), 新版渲染这点高光不再进白掩码 →
#     单这一块就吃掉 ~0.19 IoU; 剩下的数字笔画还有抗锯齿差异 → 0.659。
#     修法: 用 845x1521 真帧按 COST_RECT 原位置重裁字模(116x30, 与 ROI 同尺寸,
#     缩放为 1:1 无损), 真帧读出 1.000、事故帧 43966 仍 0.386 → 差一位照样分得开。
#     自检也补了**真帧正样本** fixtures/_qa_cost_5538_real.png —— 旧自检的正样本是
#     「把字模贴回画面」(自证 1.000), 字模过时永远测不出来, 这次就是它放过去的。
#   ⚠ 2026-11-23 真机误拦: 白材料 5538 真帧连读 3 次最高 0.719 <0.72 → 真 5538 被拦。
#   负样本余量仍巨大: 43966 读 0.389~0.421、96716 远低于此 → 降到 0.70 依然安全。
#   ⚠ 2026-10-14 窗口缩到 831x1507 时掉到 0.7855 —— 游戏按分辨率**重绘**字（笔画粗细差 15%），
#     与位置无关（扫过 ±26/±3 找最优位仍是 0.7855）→ 0.80 会误报「成本不是 5538」。
#     真帧 5538 实测 0.7855 必须通过；而**只差一位**(5536)IoU 掉到 ~0.55 → 0.72 仍安全。
#     （试过 bbox 归一化后再比：反而降到 0.72，因为金币图标被算进 bbox → 弃用）
# (字模取自 814 宽旧帧, 缩放后仍有差异); 不符价的帧远低于此。
DETAIL_OPEN_TRIES = 3     # 点行主图进详情页的重试上限(见 _open_detail)
DETAIL_OPEN_POLL = 8      # 每次点击后的轮询次数(0.5s 一拍 = 4s)
POST_WAIT = 12.0           # 点完二次确认后等「恭喜获得」/结果页的上限
#   ⚠ 2026-12-24 实跑: 战机页点完确认后**结果页约 6s 才出**, 旧逻辑只瞬查 4 次(≈1s)
#     → 判「进阶后没等到恭喜获得」白丢一行, 3 秒后结果页才出现、领取键好好的。
COST_TRIES = 3            # 闸门读数次数: 转场/弹层没散干净时单帧会读塌(实测 0.035) →
#   等一拍重读, 只为减少「误拦」; 读多少次都低于门限才算「不是 5538」。
COST_RECT = (428, 800, 82, 32)    # 详情页「消耗资源」金币数字(基准坐标, 2026-12-24 新版重测)
#   新版数字白字实测 bbox 437..503 / 805..828(845x1521), 与字模同尺寸、留 8px/4px 边距。
S_TH = 0.55              # S 徽标判据: 团块填充率下限(tile_s 现在返回合格徽标团的 fill)
# 2026-10-10 重写为「团块几何」四约束(面积/紧实/填充/悬浮位, 见 S_CC_MIN 处标定):
#   正: 真 S 徽标 fill 0.88(标定帧原帧与合成贴标一致)
#   负: 图面橙纹 fill 0.20~0.21 / 图面碎屑 0.57(且中心 +22px 在格顶之下) → 全部 0 分出局
# 旧纯颜色法已废: 图面自带橙纹的装备能刷到 0.556 > 0.55, 整行绿装被误跳过(真机 0 进阶)。
BURST_DELAY = 0.04       # 连点期间把 sc.delay 压到这么小(± 连点用)
GREEN_MIN = 0.15         # 数字牌绿占比阈值(实测: 绿装格 37.9%/39.0%, 非绿格 0.0%)
LIST_GREEN_MIN = 60      # 列表页绿簇最小面积(预筛, 故意放宽)
ROW_GAP = 150            # 同一行多个绿簇的 y 归并容差(行距~160, 行内绿簇散布≤~90)
SCROLL_MAX = 10          # 单页签最多上滑几次(旧值 4 只够前 ~4 行 → 下面的行全看不到)
DRY_SCROLL_GIVEUP = 4    # 连续这么多次滑屏都**没产出新行** → 判定到底收工
                         # ⚠ 2026-10-15 用户反馈「连滑 11 次很浪费时间」：原有的「绿格位置未变」
                         #   到底判据在**绿装稀疏(ys 为空)**时会被短路 → 一路滑满 SCROLL_MAX。
                         #   该判据保留(更准), 本条是不依赖绿格的兜底; 一旦真的产出新行会
                         #   在下方 return y, 所以这个计数只会因「连续无新行」而累加。
GATE_BLOCK = True        # 成本闸门**拦截**(2026-11-02 用户口径): 金币不是 4538 → 不点快速进阶,
#   本行放弃(REFINE_SKIP)、继续下一行。旧值 False(只告警)已被实跑证伪:
#   09:41 那轮金币 43966(融合核弹)照样点了黄键 → 「快速进阶」是**一次打到极限品质**,
#   一次就把整管经验烧光。闸门是「确认选料后、点黄键前」的免费检查点, 拦下零消耗。
#   ⚠ 副作用(已知且接受): 非 4538 价位的装备行会被跳过。要临时放开改成 False。
SAME_ROW_DIFF = 22.0     # 行裁剪「同一条」判定: 灰度平均差阈值(2026-11-19 放宽:
#   旧值 12 配整格 88px 彩色裁剪 → 装备图标外圈的紫色流光动效两次截帧相位不同,
#   平均差轻松 >12 → 同一行被当新行 → 反复点进同一装备(用户实抓)。中心 48x48 灰度
#   对光效不敏感, 22 是同型号不同装备仍能保持 >22 的实测余量)
ROW_MAX = 12             # 单行最多进阶几轮(防呆)

# ---- 实测坐标(_qa_s5_qty.png, 814x1507) ----
# 四列槽位: + 在 y=554、− 在 y=688, x 中心 114/211/307/403; 材料格 y 578..664
SLOT_X = tuple(_bot.client_to_ref(x, 0, *REF)[0] for x in (114, 211, 307, 403))
Y_PLUS = _bot.client_to_ref(0, 554, *REF)[1]
Y_MINUS = _bot.client_to_ref(0, 688, *REF)[1]
ROW_ICON_X = _bot.client_to_ref(120, 0, *REF)[0]   # 列表页行主图 x(点击打开该行)
ROW_SIG = _bot.client_to_ref(120 - 24, 0, *REF)[0]  # 行主图裁剪左边界(去重用)
ROW_SIG_W = 48           # 只取图标中心 48x48(避开外圈流光动效, 2026-11-19)
# 详情页基材图标(含品质边框)基准坐标 —— 2026-11-23 在留证 _quickadv_cost_mismatch_1.png
# (807x1512) 上量得紫边框 bbox (354,335,123,123), 反换算回基准:
BASE_RECT = (373, 337, 124, 124)
LIST_AREA = _bot.measured_rect(180, 262, 320, 940, REF)   # 列表页判绿装区(避开标题/页签)

HOME, WH, BAG, LIST, DETAIL, MAT, DIALOG, RESULT, UNKNOWN = (
    "HOME", "WH", "BAG", "LIST", "DETAIL", "MAT", "DIALOG", "RESULT", "?")

TABS = (("plane", "战机"), ("armor", "装甲"), ("sub", "副武器"), ("wing", "僚机"))

# 页签中心(基准 845x1521 坐标)。页签栏位置固定, 不随选中态移动 → 切页签用固定
# 基准坐标点(再复验选中态), 不拿模板去找位置(见 tab_selected 的 2026-10-30 事故)。
TAB_X = (156, 304, 449, 599)
TAB_Y = 1299
TAB_WHITE_MIN = 0.02      # 选中态白字像素占比实测 0.047~0.110; 未选中严格 0.000

PLAN = """[dry] 计划:
  首页 --(warehouse_btn)--> 仓库 --(wh_bag)--> 背包 --(qa_entry)--> 列表页「选择快速进阶装备」
  四页签 战机/装甲/副武器/僚机, 每个页签:
      扫列表(视口内没有未处理的绿装行就上滑, 最多 4 次)
      有绿装行 → 点该行主图 → 详情页
          数量面板: 每槽「−」点到变灰(清零), 数出绿槽件数; 绿槽「+」×2 → 确定
          [自动填充已开] 经验由游戏自动配好(省掉选料三步)
          [未开/旧版] 选择经验 → 自动选择 → 确认
          快速进阶(黄) → 二次确认弹窗(只点绿确认, 不动「今日不再提示」) → 领取
          ⚠ 弹「所选经验材料不足」→ 点蓝「选择经验」→ 关「选择材料」面板,
            本行放弃、继续下一行(绝不点绿「快速扫荡」)
        材料刷新后重复, 直到绿槽 < 2(不再硬凑)
        详情页 X → 直接回背包 → 重进列表页 → 重点页签
  收尾: 统一回首页"""


# ----------------------------------------------------------------- 小工具

def _hit(st: dict, name: str, th: float = TH) -> bool:
    h = st.get(name)
    return h is not None and h[2] >= th


def _find(sc: kit.Screen, name: str, th: float = TH):
    """模板缺失时返回 None(不炸)，便于逐步补模板。"""
    try:
        return sc.find(name, th)
    except FileNotFoundError:
        return None


def _tap(sc: kit.Screen, name: str, label: str, *, th: float = TH, tries: int = 3,
         wait: float = NAP_UI) -> bool:
    try:
        return sc.tap(name, th=th, tries=tries, wait=wait, label=label)
    except FileNotFoundError:
        log(f"✗ 模板 {name}.png 不存在")
        return False


def exp_low(sc: kit.Screen, img=None) -> bool:
    """「所选经验材料不足，无法快速进阶」弹窗在场？

    ⚠ 2026-10-31 真机真帧(shots/_qa_s19_explow.png): 点完「快速进阶」黄键后弹出，
      盖在**详情页上**(标题栏/黄键都还在 → page() 仍判 DETAIL)，**点弹窗外面关不掉**，
      弹窗本身也没有 X。两个按钮: 蓝「选择经验」/ 绿「快速扫荡」。
      用户口径: 遇到它就是材料不够了 → **关掉弹窗、放弃本行、继续下一行**；
      ⛔ 绝不点绿「快速扫荡」(要花扫荡资源)。

    判据 = 弹窗第一行固定文案 qa_explow (正验 1.0) 为主，蓝色「选择经验」qa_explow_pick
    为备(文字模板在窗口缩放时更敏感，两个都不命才算不在场)。
    """
    try:
        st = sc.look("qa_explow", "qa_explow_pick")
    except FileNotFoundError:      # 模板缺一半也不炸(逐步补模板用)
        return _find(sc, "qa_explow", TH_EXPLOW) is not None
    return _hit(st, "qa_explow", TH_EXPLOW) or _hit(st, "qa_explow_pick", TH_EXPLOW)


def dismiss_exp_low(sc: kit.Screen, *, note: str = "") -> bool:
    """关掉「所选经验材料不足」弹窗；返回 True = 场上已无该弹窗。

    关闭路径(2026-10-31 真机实测): 点弹窗**蓝色「选择经验」** → 打开「选择材料」面板
    → 点该面板右上 X(sweep_close) → 回到详情页(弹窗已消失)。
    ⛔ 不点绿「快速扫荡」(花资源)、不点弹窗外侧(点不掉)。
    兜底: 模板匹配不到蓝键时用基准坐标 EXPLOW_PICK 点一下(真机实测该键位置固定)。
    """
    for i in range(3):
        if not exp_low(sc):
            return True
        if i == 0:
            log(f"⚠ 「所选经验材料不足，无法快速进阶」{note} → 点蓝「选择经验」再关面板(不点快速扫荡)")
            sc.shot("exp_low" + (f"_{note}" if note else ""), force=True)
        if not _tap(sc, "qa_explow_pick", "「选择经验」(材料不足弹窗)", th=TH_EXPLOW, tries=2):
            sc.click_base(*EXPLOW_PICK, "「选择经验」(材料不足弹窗·兜底坐标)")
        kit.nap(NAP_OPEN)
        # 选料面板开了 → 用它的 X 关(实测 X 直接回详情页, 弹窗随之消失)
        _tap(sc, "sweep_close", "X(关「选择材料」面板)", tries=2, wait=NAP_OPEN)
        kit.nap(NAP_UI)
        if not exp_low(sc):
            log("✅ 材料不足弹窗已关掉 → 本行放弃, 继续下一行")
            return True
        log(f"⚠ 材料不足弹窗还在(第{i + 1}次) → 重试")
    sc.shot("exp_low_stuck", force=True)
    return False


def skip_if_exp_low(sc: kit.Screen, rnd: int = 0) -> int | None:
    """"点击没落到预期按钮"时的一次兜底判定: 是材料不足弹窗 → 关它并返回 REFINE_SKIP。

    返回 None = 不是该弹窗(调用方按原逻辑当错误处理)。

    ⭐ 2026-12-20 口径变更: 命中即置 `_LOW_STOP` —— 经验见底, **整个用例收工**,
      不再「本行放弃、继续下一行」(旧口径见上面 REFINE_SKIP 注释里的实跑代价)。
      返回值仍是 REFINE_SKIP, 好处是已完成的轮次(done)照旧不丢(2026-11-23 那个
      「合并成功却记 0」的坑), 收工由上层看 `_LOW_STOP` 决定。
    """
    global _LOW_STOP
    if not exp_low(sc):
        return None
    _LOW_STOP = True
    log(f"⚠ 第 {rnd} 轮弹出「所选经验材料不足，无法快速进阶」→ **经验见底**, "
        f"关掉弹窗后整个用例收工(后面的行/页签不会再试)")
    if not dismiss_exp_low(sc, note=f"r{rnd}"):
        log("✗ 材料不足弹窗关不掉 → 交给上层留证停手")
    return REFINE_SKIP


def exp_no_pick(sc: kit.Screen, img=None) -> bool:
    """「尚未选择经验材料，无法进行快速进阶，请先选择足够的经验材料。」弹窗在场？

    2026-12-13 实跑事故(logs/quickadv_20261213-010841.log): 详情页淡入早期被判成
    列表页 → 切页签的点击落在详情页黄键「快速进阶」上 → 弹出本框。它盖在详情页上、
    **没有 X**：用例一直点详情页右上 X 空转，后续用例又把它当「体力购买」弹窗
    死点 X（同一坐标）→ 整批 code=1 连坐。
    判据 = 弹窗两行固定文案 qa_nopick（真帧正验 1.000 / 141 张夹具帧 ≤0.75 不命）。
    """
    if img is not None:
        t = _tpl("qa_nopick")
        if t is None:
            return False
        return _bot.match_adaptive(img, t, TH_NOPICK) is not None
    return _find(sc, "qa_nopick", TH_NOPICK) is not None


def dismiss_exp_no_pick(sc: kit.Screen, *, note: str = "") -> bool:
    """关掉「尚未选择经验材料」弹窗 → 回详情页；返回场上已无该弹窗。

    关闭路径(真帧实测): 点蓝「取消进阶」—— 零消耗、不改任何材料选择。
    ⛔ 不点绿「选择经验」：那会开选料面板、把流程又推进一轮（本行本来就该放弃）。
    兜底: 蓝键点击被吞（弹窗还在）→ 再走「选择经验」+ 选料面板 X(sweep_close)
    —— 与「所选经验材料不足」弹窗同一条安全退路（关面板即回详情页）。
    """
    for i in range(3):
        if not exp_no_pick(sc):
            return True
        if i == 0:
            log(f"⚠ 「尚未选择经验材料」弹窗{note} → 点蓝「取消进阶」(零消耗)")
            sc.shot("nopick" + (f"_{note}" if note else ""), force=True)
        sc.click_base(*NOPICK_CANCEL, "「取消进阶」(未选料弹窗)")
        kit.nap(NAP_UI)
        if not exp_no_pick(sc):
            log("✅ 「尚未选择经验材料」弹窗已关掉 → 回详情页")
            return True
        log(f"⚠ 「取消进阶」没关掉弹窗(第{i + 1}次) → 改走「选择经验」+ 面板 X")
        sc.click_base(*NOPICK_PICK, "「选择经验」(未选料弹窗·兜底)")
        kit.nap(NAP_OPEN)
        _tap(sc, "sweep_close", "X(关「选择材料」面板)", tries=2, wait=NAP_OPEN)
        kit.nap(NAP_UI)
        if not exp_no_pick(sc):
            log("✅ 弹窗已由「选择经验」路径关掉 → 回详情页")
            return True
    sc.shot("nopick_stuck", force=True)
    return False


def skip_if_mat_popup(sc: kit.Screen, rnd: int = 0) -> int | None:
    """「点击没落到预期按钮」时的统一兜底：两种材料相关弹窗都收掉、本行放弃。

    ① 「尚未选择经验材料」(没选料就按了黄键) → 点「取消进阶」, **只丢本行**
       (这是流程失误, 与「经验见底」无关: 关掉还能接着处理下一行)
    ② 「所选经验材料不足」→ 原 skip_if_exp_low（点蓝「选择经验」+ 面板 X）,
       并且**整个用例收工**(经验是全账号共享的, 见 _LOW_STOP)
    返回 None = 两种都不在场（调用方按原逻辑当错误处理）。
    """
    if exp_no_pick(sc):
        log(f"⚠ 第 {rnd} 轮弹出「尚未选择经验材料」→ 关掉弹窗, 本行收手(继续下一行)")
        if not dismiss_exp_no_pick(sc, note=f"r{rnd}"):
            log("✗ 「尚未选择经验材料」弹窗关不掉 → 交给上层留证停手")
        return REFINE_SKIP
    return skip_if_exp_low(sc, rnd)


# ----------------------------------------------------------------- 自动填充经验(2026-12-24 新版)
# 版本更新新增「自动填充经验」: 详情页右侧「自动」绿键 → 面板里一个开关 + 大/小经验优先 + 保存。
# 开着时**每次调整装备数量都会自动配好所需经验**(真机实测: 确定后 EXP 直接 223740/223500),
# 所以用例的「选择经验 → 自动选择 → 确认」三步可以整段省掉。用户口径(2026-12-24):
#   **开启并保留** —— 一次性改账号设置, 之后每天都省这三步。
# ⚠ 开关不开的话旧三步照走(_AUTOFILL=False 分支), 所以这个功能是可选的, 面板/模板缺失也不致命。
AF_SWITCH = (652, 537)   # 面板里「自动填充」开关中心(845x1521 实测, 颜色判态用)
AF_SWITCH_TRIES = 3      # 拨开关后复核次数
AF_SAT_MIN = 140         # 开关=开: 青底 实测 BGR(228,189,1) 饱和 228
AF_SAT_MAX = 60          # 开关=关: 灰底 实测 BGR(131,121,107) 饱和 26
_AUTOFILL: bool | None = None    # None=还没探过; True/False=已探到的状态


def af_switch_on(sc: kit.Screen, img=None) -> bool | None:
    """「自动填充」开关是否打开: 青底=开 / 灰底=关 / 读不到(面板不在)返回 None。"""
    cx, cy = _bot.ref_to_client(*AF_SWITCH, sc.w, sc.h)
    roi = sc.roi(cx - 12, cy - 10, 24, 20, img=img)
    if roi.size == 0:
        return None
    px = roi.reshape(-1, 3).astype(int)
    sat = float((px.max(axis=1) - px.min(axis=1)).mean())
    if sat >= AF_SAT_MIN:
        return True
    if sat <= AF_SAT_MAX:
        return False
    return None


def ensure_autofill(sc: kit.Screen) -> bool:
    """确保游戏里的「自动填充经验」是开着的; 返回本次是否按「已开」处理。

    ⚠ 只在详情页调用(面板是详情页上的弹层)。旧版本没有这个键 → 保持手动选料,
      绝不当成错误: 模板缺失/面板打不开都退回 False(旧三步照走)。
    """
    global _AUTOFILL
    if _AUTOFILL is not None:
        return _AUTOFILL
    if _find(sc, "qa_autofill") is None:
        log("⚠ 详情页没有「自动」键(旧版本?) → 保持手动选料三步")
        _AUTOFILL = False
        return False
    _tap(sc, "qa_autofill", "「自动」(自动填充经验)")
    kit.nap(1.0)
    if _find(sc, "qa_af_save", 0.90) is None:
        log("⚠ 「自动填充经验」面板没打开 → 保持手动选料三步")
        _AUTOFILL = False
        return False
    state = af_switch_on(sc)
    if state is None:
        log("⚠ 开关状态读不出(颜色不青不灰) → 不拨, 保持手动选料三步")
        _tap(sc, "sweep_close", "X(关「自动填充经验」面板)", tries=1)
        _AUTOFILL = False
        return False
    if state:
        log("「自动填充经验」本来就是开着的 → 关面板继续")
        _tap(sc, "sweep_close", "X(关「自动填充经验」面板)", tries=1)
        kit.nap(NAP_UI)
        _AUTOFILL = True
        return True
    # 关 → 开: 拨开关(至多 3 次, 每次复核颜色) → 保存
    for i in range(AF_SWITCH_TRIES):
        sc.click_base(*AF_SWITCH, "自动填充开关(关→开)" + ("" if i == 0 else f"·重试{i + 1}"))
        kit.nap(0.7)
        if af_switch_on(sc) is True:
            break
    if af_switch_on(sc) is not True:
        log("⚠ 开关拨不到「开」→ 关面板, 退回手动选料三步(不改设置)")
        _tap(sc, "sweep_close", "X(关「自动填充经验」面板)", tries=1)
        _AUTOFILL = False
        return False
    if not _tap(sc, "qa_af_save", "保存(自动填充经验)", th=0.90):
        log("⚠ 「保存」没点到 → 关面板, 退回手动选料三步")
        _tap(sc, "sweep_close", "X(关「自动填充经验」面板)", tries=1)
        _AUTOFILL = False
        return False
    kit.nap(NAP_OPEN)
    log("✅ 已开启「自动填充经验」并保存 → 之后每轮省掉「选择经验/自动选择/确认」三步")
    _AUTOFILL = True
    return True


def tab_selected(sc, img=None, *, fresh: bool = False) -> int | None:
    """当前选中的页签下标(0 战机 / 1 装甲 / 2 副武器 / 3 僚机)；判不出 → None。

    ⚠ 2026-10-30 实跑(logs/sadv_20261030-164209.log)事故: 四个页签模板只裁了
      **一种状态** —— qa_tab_plane 恰好是「选中态」, 其余三个是「未选中态」。
      列表页一打开若当前**不在**战机页签(那次是「快速进阶」入口点丢了、第二次点击
      落在列表页页签栏 x=456 上, 把页签切成了副武器), qa_tab_plane 掉到
      0.53~0.78(<0.86) → 「✗ 未找到 页签「战机」」; 而 to_list 又把这次失败
      **静默忽略**直接 return True → 在**副武器列表**上按「战机」跑。
      铁证: 那轮「战机」进阶掉的是副武器「高能爆破弹」, 而战机页签里 4 行有料
      装备一行没动。
      选中/未选中只差**字色**: 选中=白字(r,g,b 全 >190, 占比 5~11%), 未选中=
      亮蓝字(白像素严格 0.000) → 用白像素占比判, **与模板状态无关**。
      四张页签夹具(741x1385)+ 真机 843x1507 实测均一次判对。
    """
    img = sc.grab(fresh=True) if fresh else (sc.grab() if img is None else img)
    best_i, best_v = None, 0.0
    for i, x in enumerate(TAB_X):
        cx, cy = _bot.ref_to_client(x, TAB_Y, sc.w, sc.h)
        roi = img[max(0, cy - 25):cy + 25, max(0, cx - 55):cx + 55]
        if roi.size == 0:
            continue
        b, g, r = (roi[:, :, k].astype(int) for k in (0, 1, 2))
        v = float(((r > 190) & (g > 190) & (b > 190)).mean())
        if v > best_v:
            best_i, best_v = i, v
    return best_i if best_v >= TAB_WHITE_MIN else None


def goto_tab(sc: kit.Screen, tab: str, label: str) -> bool:
    """切到指定页签并**复验选中态**; 已经在目标页签就不点(省一次白点)。

    ⚠ 以前 to_list 是 `_tap(qa_tab_*)` 后**不看成败**直接 return True ——
      点失败就会在错误页签的列表上继续点装备(2026-10-30 事故的第二个洞)。
    """
    idx = [t[0] for t in TABS].index(tab)
    # ⚠ 2026-12-13: 列表页**必有一个页签是选中态**(白字)。判不出 = 不在列表页
    #   (典型: 详情页刚淡入被 page() 误判成 LIST) —— 此时点页签的坐标
    #   x=304/449, y=1299 正好落在详情页黄键「快速进阶」上，会把进阶按下去、
    #   弹出「尚未选择经验材料」卡死整批用例(见 TH_NOPICK 注释)。
    #   → 判不出选中态就**一下都不点**，交回 to_list 重判页面。
    cur = tab_selected(sc)
    if cur is None:
        log("页签栏没有选中态(不在列表页?) → 不点, 交回上层重判")
        return False
    if cur == idx:
        log(f"页签「{label}」已是选中态 → 不点")
        return True
    for i in range(3):
        sc.click_base(TAB_X[idx], TAB_Y, f"页签「{label}」(第{i + 1}次)")
        kit.nap(NAP_UI)
        cur = tab_selected(sc, fresh=True)
        if cur == idx:
            return True
        log(f"⚠ 点了页签「{label}」但选中态没过去(当前={cur}) → 重试")
    log(f"✗ 页签「{label}」切不过去 → 留证停手(不在别的页签上冒险)")
    sc.shot(f"fail_tab_{tab}")
    return False


def page(sc: kit.Screen) -> str:
    """当前页面: 结果页 > 二次确认弹窗 > 选料面板 > 详情页 > 列表页 > 背包 > 仓库 > 首页。

    判层顺序要紧: 「恭喜获得」是全屏暗幕会把底下标志压掉, 用 claim_btn 命中且
    qa_dtitle 不命中来认它; 二次确认弹窗只盖中间、标题栏还在, 必须先于详情页判。

    ⚠ 2026-10-16 提速（用户: 优化 ≥3s 的步骤）: 列表/背包两页占**绝大多数**轮次,
      旧版每次都把 10 个模板全查一遍（实测一轮 ~3~5s, 一次实跑里 page() 被调
      ~40 次）。现**先快筛这两页**。真帧离线校准（shots/ 里 4 张列表页帧 +
      2 张详情页帧）: 列表帧 qa_title **0.954**、详情帧 0 命中 → 快筛不会误判;
      同时先查一次 claim_btn, 兜住「结算页压暗幕但列表标题仍可辨」的极端情形。
    """
    # 快筛: 列表页（高频）—— 结算页有全屏暗幕, 所以额外要求 claim_btn 不在场
    if sc.find("qa_title") is not None and sc.find("claim_btn", th=TH_CLAIM) is None:
        return LIST
    # 快筛: 背包页（次高频）
    if sc.find("qa_entry", th=TH_ENTRY) is not None or sc.find("bag_title") is not None:
        return BAG
    st = sc.look("claim_btn", "qa_confirm", "qa_mtitle", "qa_dtitle", "qa_title",
                 "qa_entry", "bag_title", "wh_title", "warehouse_btn", "stage_btn")
    if _hit(st, "claim_btn", TH_CLAIM) and not _hit(st, "qa_dtitle"):
        return RESULT
    if _hit(st, "qa_confirm"):
        return DIALOG
    if _hit(st, "qa_mtitle"):
        return MAT
    if _hit(st, "qa_dtitle"):
        return DETAIL
    if _hit(st, "qa_title"):
        return LIST
    if _hit(st, "bag_title") or _hit(st, "qa_entry", TH_ENTRY):
        return BAG
    if _hit(st, "wh_title"):
        return WH
    if _hit(st, "stage_btn"):
        return HOME
    return UNKNOWN


# ----------------------------------------------------------------- 数量面板(颜色判态)

def _enabled(sc: kit.Screen, bx: int, by: int, img) -> bool:
    """± 按钮是否可用: 蓝(可用) / 灰(禁用)。通道顺序无关: 灰=三通道几乎相等。"""
    r = sc.roi(bx - 3, by - 3, 7, 7, img=img)
    if r.size == 0:
        return False
    px = r.reshape(-1, 3).mean(axis=0)
    mx, mn = float(px.max()), float(px.min())
    return (mx - mn) >= 16 and mx > 120


def _slot_minus(sc: kit.Screen, i: int) -> tuple[int, int]:
    """四列槽位里第 i 列的 − 按钮基准坐标。"""
    return SLOT_X[i], Y_MINUS


def panel_read(sc: kit.Screen, i: int, *, tries: int = 4, gap: float = 0.35) -> int | None:
    """带稳定性重读的面板读数: **连续两帧一致**才采信, 否则 None。

    2026-11-19 实跑事故(logs/quickadv_20261119-170526.log 第 2 轮): 「调整数量」面板
    弹开动画期间抓帧, 第 1 槽的「6」字形尚未渲染 → panel_count 找不到白字连通域
    返回 0(「无字形=空槽」的语义被动画帧击穿) → 脚本以为已清零, 一下「−」不点,
    实际选中 6 件进闸门(金币 96716, 留证 _quickadv_cost_mismatch_2.png 实锤 6/0/8)。
    单帧读数在「面板刚弹开 / 领取动画刚散」时不可信 → 连续两帧一致才采信。
    """
    prev: int | None = None
    last: int | None = None
    for t in range(tries):
        last = panel_count(sc, i, sc.grab())
        if last is not None and last == prev:
            return last
        prev = last
        if t < tries - 1:
            kit.nap(gap)
    return last        # 4 帧都不一致 → 返回最后读数(None 则走盲点兜底)


def drain_slot(sc: kit.Screen, i: int) -> int:
    """把第 i 槽清零, 返回该槽的**真实持有数**。

    读数优先走面板数字牌(panel_count) —— 不再靠「点到变灰」数点击数:
      · 这个面板的「−」在选满/选 0 时**都是亮蓝**, “变灰”根本不会出现 → 老逻辑一路点到
        DRAIN_MAX 封顶才停, 报出来的件数是假的(真机真帧: 持 1 件报 17、持 2 件报 40);
      · 老逻辑每下都要 grab 判一次色(真机 ≈1 秒/下) → 一格清零几十秒(用户嫌慢)。
    新法: 先读数 → 按读数**连点**那么多下(连点期间不取帧) → 复读确认归零(抗丢点击)。
    读不出数字(qa_pdig4~9 字模缺失 / 定位失败) → 按**单字上限 9**盲点 + 复读兜底:
    旧回退「点到变灰」在这个面板上是坏的(「−」永不变灰 → 点满 40 下报假件数), 已废。
    """
    bx, by = _slot_minus(sc, i)
    keep = sc.delay                      # 注意: 可能是 (min,max) 范围元组, 别直接 min()
    bdelay = ((BURST_DELAY, BURST_DELAY) if isinstance(keep, (tuple, list)) else BURST_DELAY)
    got = panel_read(sc, i)                    # 稳定读: 面板弹开动画帧会读出假 0
    if got is not None and got <= 0:
        return 0
    # —— 数字牌读不出(qa_pdig4~9 字模缺失 / 定位失败) → **循环盲点 + 复读**, 不再按
    #   单字上限 9 封顶(2026-11-19 实跑: 槽里 18 件只点 9 下根本减不完, 「初读 9 件」是假数;
    #   持 6 件的槽同样被报成 9)。每轮盲点 BATCH 下, 复读: 读出 0 → 完成; 读出 >0 → 按余量
    #   补点; 仍读不出 → 再盲点一轮。「−」在 0 时点了是 no-op, 盲点多余下数无害。
    n = got                              # 能读出的初值(读不出保持 None, 不谎称件数)
    BATCH = 12                           # 单轮盲点下数(>9 才能覆盖两位持有数)
    for _blind in range(6):             # 最多 6 轮 ≈ 72 下, 远超正常持有数; 双封顶防呆
        if got is not None and got <= 0:
            break
        sc.delay = bdelay
        try:
            for _ in range(BATCH if got is None else min(got, 60)):
                sc.click_base(bx, by, f"第{i + 1}槽 −")
        finally:
            sc.delay = keep
        kit.nap(0.35)                        # 等数字跳变动画落定再复读
        got = panel_count(sc, i, sc.grab())
        if got is None:                  # 仍读不出 → 可能持有 > BATCH, 再盲点一轮
            continue
        if got == 0 and panel_count(sc, i, sc.grab()) != 0:   # 假 0 复核
            continue
        if got == 0:
            log(f"第 {i + 1} 槽连点清零"
                + (f" (初读 {n} 件)" if n is not None else " (初读不出, 盲点至复读归 0)"))
            return n if n is not None else 10  # 盲清成功但初读不出 → 报 10(=「两位数」口径):
            # 绝不能报 1, 否则绿槽会被下游「<2 收手」误杀(18 件的绿槽正该继续榨)
        # 读出余量 → 下一轮按余量补点
    if got is None:
        # ⚠ 2026-12-16: 数字牌**字模缺失**(templates/ 里 qa_pdig8.png 就没有)时，
        #   任何「8」都读不出 → 6 轮盲点后仍 None。96 下连点早把槽清空了，
        #   再报 -1 会让整行白白收手(用户口径「明明是 3、8，却说没有大于 2」)。
        #   兜底: 按两位数口径返回 10，让下游「绿槽 +2」用**「+」的可用态**复核 ——
        #   真空槽时 +1 后「+」立刻变灰 → pcount<2 → 照样安全收手, 不会白点进阶。
        log(f"⚠ 第{i + 1}槽 盲点 {6 * BATCH} 下后仍读不出(字模缺) → 按两位数兜底, "
            f"交「+」可用态复核")
        return 10
    log(f"⚠ 第{i + 1}槽 盲点 {6 * BATCH} 下后复读仍非 0(={got}) → 本行收手(不进阶)")
    return -1


PDIG_H = 32               # 面板数字字形归一化高度
PDIG_TH = 0.62            # 字模相关阈值(真帧实测命中 0.84~1.00, 次好 ≤0.53)
PDIG_RATIO = 1.25         # 还要比次好的高这么多倍(防「长得像」的字)
_PDIGS: dict | None = None


def _pdig_templates() -> dict:
    """面板数字字模 {数字: 灰度图} —— templates/qa_pdig<N>.png。"""
    global _PDIGS
    if _PDIGS is None:
        _PDIGS = {}
        for v in range(10):
            t = _tpl(f"qa_pdig{v}")
            if t is not None:
                _PDIGS[v] = (cv2.cvtColor(t, cv2.COLOR_BGR2GRAY) if t.ndim == 3
                             else t).astype(np.uint8)
    return _PDIGS


def _pdigit_score(glyph, tpl) -> float:
    """按高度归一后把两个字形**居中贴到等宽画布**再相关(宽度差也一并体现)。"""
    h = PDIG_H
    gw = max(3, int(round(glyph.shape[1] * h / glyph.shape[0])))
    tw = max(3, int(round(tpl.shape[1] * h / tpl.shape[0])))
    W = max(gw, tw) + 4
    a = np.zeros((h, W), np.float32)
    b = np.zeros((h, W), np.float32)
    a[:, (W - gw) // 2:(W - gw) // 2 + gw] = cv2.resize(glyph, (gw, h), interpolation=cv2.INTER_AREA)
    b[:, (W - tw) // 2:(W - tw) // 2 + tw] = cv2.resize(tpl, (tw, h), interpolation=cv2.INTER_AREA)
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0][0])


def _count_holes(g: np.ndarray) -> int:
    """字形里的**闭合洞**个数(8 是 2, 0/6/9 是 1, 1/2/3/5/7 是 0)。

    2026-12-16 真帧实测: 8 的字模缺失时, 「8」在 {6,3,5,0,9} 里最好的只有 0.657、
    次好 0.632(比值 1.04 < PDIG_RATIO 1.25) → 判「像但不确定」返回 None → 整行误杀
    (用户: 「明明是 3、8, 却说没有大于 2」)。洞数是**拓扑特征**, 与渲染/缩放/字体粗细
    无关, 且 2 洞在 0~9 里**只有 8** —— 用它当快判, 任何版本字模缺 8 都不会再挂。
    """
    if g.size == 0:
        return 0
    inv = (g <= 127).astype(np.uint8)
    n, _lab, st, _c = cv2.connectedComponentsWithStats(inv, 4)
    h, w = g.shape[:2]
    holes = 0
    for k in range(1, n):
        x, y, ww, hh, _ar = st[k]
        if x <= 1 or y <= 1 or x + ww >= w - 1 or y + hh >= h - 1:
            continue          # 贴边的白底/外框不算洞
        holes += 1
    return holes


def panel_count(sc: kit.Screen, i: int, img) -> int | None:
    """读 ± 面板第 i 列数字牌的**真持有数**(读不出返回 None)。

    为什么只有这里能读到真数(2026-10-09 真机实测):
      · 面板里的数字是**清晰白色大字**(高 ~35px) —— 白字掩码只抓数字, 白像素占比 3%,
        连通域要么一个(单位数)要么空(空槽), 不像详情页默认态那样灰暗难分;
      · 「− 点到变灰」这条路**机制上就是坏的**: 该面板的「−」在选满/选 0 时都是亮蓝,
        “变灰”根本不会出现 → drain_slot 一路点到 DRAIN_MAX 才停, 报出来的件数是假的
        (真帧: 持 1 件报 17, 持 2 件报 40)。
    字模是**面板自己**的渲染 —— 详情页默认态的字形不同源(同一枚「1」与列表字模只有 0.275~0.542),
    所以别拿列表/详情页的字模去读这里。

    空槽(无字形)→ 0; 两位以上 → 10(反正 ≥2); 相关不过阈值 → None(交给下游 fail-open)。
    """
    x0, y0, w, h = _bot.ref_rect_to_client(*tile_rect(i), sc.w, sc.h)
    t = img[y0:y0 + h, x0:x0 + w]
    if t.size == 0:
        return None
    roi = t[int(h * 0.30):int(h * 0.86), int(w * 0.20):int(w * 0.80)]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    m = ((hsv[:, :, 2].astype(int) >= 185) & (hsv[:, :, 1].astype(int) <= 80)).astype(np.uint8)
    n, _l, st, _c = cv2.connectedComponentsWithStats(m, 8)
    gs = [(int(a), int(b), int(ww), int(hh)) for a, b, ww, hh, ar in st[1:]
          if hh >= 10 and ar >= 60]
    if not gs:
        return 0
    if len(gs) >= 2:
        return 10
    a, b, ww, hh = gs[0]
    g = (m[b:b + hh, a:a + ww] * 255).astype(np.uint8)
    # ★ 拓扑快判: 2 个洞 = 8(0~9 里唯一) —— 不依赖字模, 缺 qa_pdig8.png 也不会误判
    if _count_holes(g) == 2:
        return 8
    ranked = sorted(((_pdigit_score(g, t), v) for v, t in _pdig_templates().items()),
                    reverse=True)
    if not ranked:
        return None
    top, val = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    if top < PDIG_TH or top < second * PDIG_RATIO:
        return None
    return val


def tile_rect(col: int) -> tuple[int, int, int, int]:
    """第 col 列材料格的基准口径矩形(实测帧: 四槽中心 114/211/307/403, 格顶 y=578, 格 92x86)。"""
    return _bot.measured_rect((114, 211, 307, 403)[col] - 46, 578, 92, 86, REF)


def tile_green(sc: kit.Screen, col: int, img) -> float:
    """第 col 列材料格的「绿色品质」占比(0~1) —— 看**数字牌底色**, 不看图面。

    为什么不用薄边框: 材料格边框只有 2~3px, 且第 4 格(白框)的图面天然带绿色水晶,
    按边框取样会把「白框绿图」误判成绿装(实测顶边 43 个绿像素 > 绿装格 22 个)。
    数字牌是一块 60x30 的实心色块, 直接标品质 —— 实测分离度 38%/0%, 干净得多。
    """
    x0, y0, w, h = _bot.ref_rect_to_client(*tile_rect(col), sc.w, sc.h)
    t = (sc.grab() if img is None else img)[y0:y0 + h, x0:x0 + w]
    if t.size == 0:
        return 0.0
    pill = t[h - 16:h - 2, 18:74]          # 数字牌中段(避开格子边框与四角装饰)
    r, g, b = pill[:, :, 2].astype(int), pill[:, :, 1].astype(int), pill[:, :, 0].astype(int)
    return float(((g > 100) & (g - r > 45) & (g - b > 40)).mean())


_TPL: dict[str, "np.ndarray | None"] = {}


def _tpl(name: str):
    """读 templates/<name>.png(带缓存)。缺失返回 None, 方便逐步补模板。"""
    if name not in _TPL:
        p = Path(__file__).resolve().parents[2] / "templates" / f"{name}.png"
        _TPL[name] = cv2.imread(str(p)) if p.exists() else None
    return _TPL[name]


# ---- S 徽标「团块几何」判据(2026-10-10 重写, 旧纯颜色法已废) ----
# 旧法(橙心占比最大窗)在图面自带橙纹的装备上误报: 真机实测 图面纹样 0.556 > 阈值 0.55,
# 整行绿装被当 S 跳过 → 0 次进阶。真徽标与图面纹样在**几何**上完全可分(实测标定):
#   真 S(标定帧+合成贴标): bbox 18x21 / fill 0.88 / 中心在格顶上方 -4/-2px
#   图面纹样(误报帧):      bbox 74x45, 70x40 / fill 0.20~0.21 / 中心 +12~+15px
#   图面碎屑(噪声):        bbox 12x14 / fill 0.57 / 中心 +22px
# 四条约束同时卡: 面积下限 / bbox 紧实上限 / 填充率 / 中心悬浮在格顶附近。
S_CC_MIN = 150        # 徽标面积下限(真 331; 碎屑 95)
S_BBOX_MAX = 32       # 徽标紧实: bbox 边长上限(真 18x21; 图面整片 74x45)
S_FILL = 0.60         # 徽标是实心块(真 0.88; 图面 0.21 / 碎屑 0.57)
S_CY_MAX = 10         # 徽标悬浮在格顶: 中心相对格顶 ≤+10px(真 -4/-2; 图面 +12 以上)


def _orange_blobs(reg):
    """区域里的橙色连通块 [(bbox(x,y,w,h), area, fill)] —— 先闭运算把 S 镂空愈合。"""
    hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
    hc, s_, v_ = (hsv[:, :, i].astype(int) for i in (0, 1, 2))
    m = ((hc >= 8) & (hc <= 40) & (s_ >= 110) & (v_ >= 130)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, _l, st, _c = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for j in range(1, n):
        a = int(st[j, 4])
        if a < 40:                       # 预滤碎屑(正式门槛在 S_CC_MIN)
            continue
        bx, by, bw, bh = (int(v) for v in st[j, :4])
        out.append(((bx, by, bw, bh), a, a / max(1, bw * bh)))
    return out


def tile_s(sc: kit.Screen, col: int, img=None) -> float:
    """第 col 列材料格左上角有没有「橙色 S 徽标」→ 徽标团块的填充率(0~1)。

    用户约定: 带 S 徽标的格子不能当材料。
    判据 = 橙色**团块几何**(见 S_CC_MIN 等四个常量的标定数据), 不再是颜色分数:
    图面自带的橙纹是「大面积低填充、长在格框里」的, 与「小紧实、悬浮格顶」的
    徽标在 bbox/fill/位置三个维度都有数倍差距, 任一条都能单独拦住旧法的误报。
    """
    img = sc.grab() if img is None else img
    if img is None or getattr(img, "size", 0) == 0:
        return 0.0
    H, W = img.shape[:2]
    x0, y0 = tile_rect(col)[:2]
    ax, ay, aw, ah = _bot.ref_rect_to_client(x0 - 20, y0 - 45, 95, 80, W, H)
    reg = img[max(0, ay):ay + ah, max(0, ax):ax + aw]
    if reg.size == 0:
        return 0.0
    top = _bot.ref_to_client(x0, y0, W, H)[1] - max(0, ay)   # 格顶在区域内的 y
    best = 0.0
    for (bx, by, bw, bh), area, fill in _orange_blobs(reg):
        cy = by + bh / 2 - top                    # 中心相对格顶
        if (area >= S_CC_MIN and bw <= S_BBOX_MAX and bh <= S_BBOX_MAX
                and fill >= S_FILL and cy <= S_CY_MAX):
            best = max(best, fill)
    return best


def base_quality(sc: kit.Screen, img) -> str | None:
    """详情页基材装备的品质: 看图标外圈边框颜色, 返回 green/blue/purple/gold/None。

    为什么需要它(2026-11-23 实跑): 紫基材「贫铀穿甲弹」喂 2 件绿材料, 游戏开价
    金币 43966 + 经验 144 万(留证 _quickadv_cost_mismatch_1.png) —— 「绿基材+2绿=5538」
    的价位只对绿基材成立。非绿基材的行走到成本闸门必被拦(白跑 ~4 分钟/行),
    不如进面板前看一眼边框直接跳过。
    """
    x, y, w, h = BASE_RECT
    strips = [sc.roi(x + 8, y - 1, w - 16, 4, img=img),       # 上边框(含外圈辉光)
              sc.roi(x + 8, y + h - 3, w - 16, 4, img=img),   # 下边框
              sc.roi(x - 1, y + 8, 4, h - 16, img=img),       # 左边框
              sc.roi(x + w - 3, y + 8, 4, h - 16, img=img)]   # 右边框
    px = np.concatenate([s.reshape(-1, 3) for s in strips if s.size])
    if px.size == 0:
        return None
    px = px.astype(float)
    # 只统计饱和亮色像素: 边框辉光只有几 px 宽, 不滤掉深色背景会把均值洗塌
    # (实测紫框帧不滤时 bgr=(120,31,56), 紫被误判成蓝)。
    sat = px.max(axis=1) - px.min(axis=1)
    bright = px[(sat > 50) & (px.max(axis=1) > 80)]
    if bright.shape[0] < 8:                         # 边框都没扫到 → 不猜
        return None
    b, g, r = bright.mean(axis=0)                   # 帧是 BGR
    if g > r + 25 and g > b + 25:
        return "green"
    if r > 70 and b > 70 and g + 30 < min(r, b):
        return "purple"                             # 实测紫框饱和像素 bgr≈(138,4,122)
    if b > r + 30 and b > g + 20:
        return "blue"
    if r > 120 and g > 80 and b + 40 < g:
        return "gold"
    return None


def tile_white(sc: kit.Screen, col: int, img) -> float:
    """第 col 列材料格的「白色品质」占比(0~1) —— 数字牌底色灰(低饱和中亮)。

    详情页实测: 白格牌底 BGR≈(106~113, 98~112, 93~110) 饱和差<15;
    蓝格 (166,75,46) b-r>90、空槽 mx<40 → 都洗不出去。
    """
    x0, y0, w, h = _bot.ref_rect_to_client(*tile_rect(col), sc.w, sc.h)
    t = (sc.grab() if img is None else img)[y0:y0 + h, x0:x0 + w]
    if t.size == 0:
        return 0.0
    pill = t[h - 16:h - 2, 18:74].reshape(-1, 3).astype(float)
    mx, mn = pill.max(axis=1), pill.min(axis=1)
    return float(((mx - mn < 25) & (mx > 70) & (mx < 190)).mean())


WHITE_MIN = 0.50         # 白牌底灰占比阈值( pill 区基本整片灰, 给足余量 )


def feed_cols(sc: kit.Screen, img) -> list[int]:
    """详情页里哪几列是可喂的**非 S 级**绿/白材料。2026-11-23 白材料并入。"""
    out = []
    for i in range(4):
        if tile_green(sc, i, img) < GREEN_MIN and tile_white(sc, i, img) < WHITE_MIN:
            continue
        sc_s = tile_s(sc, i, img)
        if sc_s >= S_TH:
            log(f"第 {i + 1} 列是 S 级装备(角标 {sc_s:.2f}) → 跳过, 不当材料")
            continue
        out.append(i)
    return out


def green_cols(sc: kit.Screen, img) -> list[int]:
    """详情页里哪几列是**非 S 级**绿装。"""
    out = []
    for i in range(4):
        if tile_green(sc, i, img) < GREEN_MIN:
            continue
        sc_s = tile_s(sc, i, img)
        if sc_s >= S_TH:
            log(f"第 {i + 1} 列是 S 级装备(角标 {sc_s:.2f}) → 跳过, 不当材料")
            continue
        out.append(i)
    return out


def _white_mask(img):
    """白色数字掩码(数字是纯白, 底色是深蓝渐变)。"""
    b, g, r = img[:, :, 0].astype(int), img[:, :, 1].astype(int), img[:, :, 2].astype(int)
    return ((r > 170) & (g > 170) & (b > 170) & (np.abs(r - b) < 60)).astype(np.uint8)


def _tint_mask(img, ratio: float = 0.72, floor: int = 110):
    """亮度归一化掩码 —— 专治「面板淡出中的发白/偏蓝帧」。

    ⚠ 2026-12-24 实跑: 装甲页点完「确定」后那帧的 4538 是**淡蓝**、整屏发白
      (数量面板正在淡出), _white_mask 只剩 37 个像素 → IoU 0.102 →
      明明就是 4538 也被闸门拦掉(留证 shots/_quickadv_cost_mismatch_1.png)。
      按本区最亮值取阈值即可: 该帧 0.910 / 事故帧 43966 0.348 / 旧价 5538 0.541,
      门限 0.70 照样分得开(两边取 max, 清晰帧仍走 _white_mask 的 1.000)。
    """
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(float)
    return (g >= max(float(floor), g.max() * ratio)).astype(np.uint8)


def _wait_claim(sc: kit.Screen, timeout: float = POST_WAIT) -> bool:
    """等「恭喜获得」结果层/结果页出现(点完二次确认之后)。"""
    end = kit.now() + timeout
    while True:
        if _find(sc, "claim_btn", TH_CLAIM) is not None:
            return True
        if page(sc) == RESULT:
            return True
        if sc.dry or kit.now() >= end:
            return False
        kit.nap(0.5)


def _cost_iou(sc: kit.Screen, t) -> float | None:
    """单帧读一次「消耗资源」金币白字与 4538 字模的 IoU; 截不到帧返回 None。"""
    img = sc.grab()
    if img is None or img.size == 0:
        return None
    H, W = img.shape[:2]
    cands = []
    # 再算一份「按真帧尺寸(REF)」映射的 —— 离线自检替身窗口尺寸可能与夹具帧不一致,
    # 真机上两者一致(双份无损), 夹具下按帧算才对得上金标准。
    b0, b1, b2, b3 = COST_RECT
    ww = max(4, round(b2 * W / 845))
    hh = max(4, round(b3 * H / 1521))
    # ⚠ 必须做微搜索: 基准坐标换客户端时会舍入, 且**页面版本间 y 会漂** —— 实测这版
    #   「消耗资源/金币」行在 y≈787, 而 COST_RECT 的 y=810 在 y≈820 → 低 ~20px,
    #   结果对着一张明明是 5538 的真帧也判 False(闸门误报的真因)。
    #   x 方向 ±3px、y 方向 ±26px、1px 步长; IoU 只是小 ROI 上的位运算, 代价可忽略。
    for dy in range(-26, 27):
        y0 = max(0, round(b1 * H / 1521) + dy)
        for dx in (-3, -2, -1, 0, 1, 2, 3):
            x0 = max(0, round(b0 * W / 845) + dx)
            cands.append(img[y0:y0 + hh, x0:x0 + ww])
    ious = []
    for r in cands:
        if r.size == 0:
            continue
        rr = cv2.resize(t, (r.shape[1], r.shape[0]), interpolation=cv2.INTER_NEAREST) \
            if t.shape[:2] != r.shape[:2] else t
        for maskf in (_white_mask, _tint_mask):     # 清晰帧走白字掩码; 发白帧走归一化掩码
            a, b = maskf(r), maskf(rr)
            ious.append(float((a & b).sum()) / max(1, int((a | b).sum())))
    return max(ious) if ious else 0.0


def cost_ok(sc: kit.Screen) -> bool:
    """详情页「消耗资源」金币是否正好 **4538**? —— 硬闸门(用户明确要求)。

    ⚠ 2026-12-24 改价: 版本把「绿基材 + 2 绿」从 5538 降到 4538(用户确认按新价改闸门),
      字模与 COST_RECT 一并重裁重测(见文件头 COST_IOU 处的标定)。

    不是 4538 就说明选的装备/品质不对, 这时**绝不能**点快速进阶:「快速进阶」是
    **一次打到极限品质**, 一按就把整管经验烧光(2026-11-02 实跑事故: 金币 43966 的
    融合核弹照样点了黄键 → 经验被耗尽)。闸门落在「选料面板确认后、点黄键前」——
    这一步还没花任何金币/材料, 是免费检查点, 拦下零消耗。
    为什么用白字掩码 IoU 而不是模板匹配: 「5538」/「5536」这种只差一位的数,
    归一化相关仍有 ~0.9, 门限分不开; 掩码里差一位就丢 ~1/4 面积 → IoU 掉到 0.8 以下。
    读数兜底: 转场/弹层没散干净时单帧会读塌(实测 0.035) → 重读 COST_TRIES 次取最高,
    仍不过才判「不是 4538」(宁拦不放: 拦错只是少进阶一行, 放过就是烧光经验)。
    """
    t = _tpl("qa_cost4538")
    if t is None:
        log("⚠ 成本闸门: 模板缺失 → 跳过检查")
        return True
    best = 0.0
    for attempt in range(1, COST_TRIES + 1):
        iou = _cost_iou(sc, t)
        if iou is None:
            log("⚠ 成本闸门: 截不到画面 → 判为不通过(不点快速进阶)")
            return False
        best = max(best, iou)
        if best >= COST_IOU:
            log(f"成本闸门: 金币白字 IoU={best:.3f} (需 ≥{COST_IOU})"
                + ("" if attempt == 1 else f", 第 {attempt} 次读数"))
            return True
        if attempt < COST_TRIES:
            kit.nap(0.35)          # 转场/弹层散开需要时间 → 等一拍再读
    log(f"成本闸门: 金币白字 IoU={best:.3f} (需 ≥{COST_IOU}, 已重读 {COST_TRIES} 次) "
        f"→ 判定「不是 4538」")
    return False


# ----------------------------------------------------------------- 列表页扫描

def green_rows(sc: kit.Screen) -> list[int]:
    """列表页「有绿装」的行 → 可点击的行 y(客户区, 升序)。"""
    img = sc.grab()
    x0, y0, w, h = _bot.ref_rect_to_client(*LIST_AREA, sc.w, sc.h)
    roi = img[y0:y0 + h, x0:x0 + w]
    if roi.size == 0:
        return []
    r, g, b = (roi[:, :, i].astype(int) for i in (2, 1, 0))   # BGR
    mask = ((g > 130) & (g - r > 60) & (g - b > 60)).astype(np.uint8)
    n, _lab, st, ce = cv2.connectedComponentsWithStats(mask, 8)
    ys = sorted(float(ce[i][1]) for i in range(1, n) if st[i, 4] >= LIST_GREEN_MIN)
    groups: list[list[float]] = []
    for y in ys:
        if groups and y - groups[-1][-1] <= ROW_GAP:
            groups[-1].append(y)
        else:
            groups.append([y])
    # 取组中心(不是组内最小那个): 一行里绿簇可能散布 ~90px, 取中心才落在行带靠中间
    return [int(y0 + (g[0] + g[-1]) / 2) for g in groups]


def row_sig(sc: kit.Screen, y: int) -> np.ndarray:
    """行主图**中心 48x48 灰度**裁剪 —— 去重用的「这一行长什么样」。

    2026-11-19 改动: 旧版取整格 88x88 彩色裁剪, 装备图标的紫色流光动效两次截帧
    相位不同 → 平均差 >12 → 同一行被判成新行 → 一直重复进同一装备。中心灰度区
    域对彩色光效脉冲不敏感, 同一行重裁差值稳定在个位数, 同型号不同装备仍显著。
    """
    x0, _y0, w, h = _bot.ref_rect_to_client(ROW_SIG, 0, ROW_SIG_W, 48, sc.w, sc.h)
    top = max(0, y - h // 2)
    crop = sc.grab()[top:top + h, x0:x0 + w].copy()
    if crop.size == 0:
        return crop
    return cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)


def same_row(a: np.ndarray, b: np.ndarray) -> bool:
    """逐像素平均差(不用 TM_CCOEFF_NORMED: 低对比裁剪上会假命中 1.0)。"""
    if a.shape != b.shape or a.size == 0:
        return False
    return float(np.abs(a.astype(int) - b.astype(int)).mean()) < SAME_ROW_DIFF


def _scroll(sc: kit.Screen) -> None:
    """列表是自绘 canvas: 走 drag_base(自检可回放)。起手取 x=600(卡片空白区),
    避开右侧勾选框列(拖拽 mouseDown 会把它勾上)。

    滑动距离 500(旧 320 ≈ 1 行, 一页签十几行要滑太多次)。
    注意: 每次关详情会直接回背包 → 再进列表会**回到顶部**, 所以同一行要重滑
    (靠 row_sig 去重跳过), 上滑预算必须够覆盖一整个页签。
    """
    x = _bot.client_to_ref(600, 0, *REF)[0]
    sc.drag_base(x, _bot.client_to_ref(0, 1100, *REF)[1],
                 x, _bot.client_to_ref(0, 1100 - 500, *REF)[1], steps=12, pre=0.12)
    kit.nap(1.2)


def _green_tiles(sc: kit.Screen, img) -> list[tuple[int, tuple[int, int, int, int]]]:
    """列表页每个「绿材料格」(整格, 图面+数量板合并) → (中心 y, bbox)。

    踩过的坑(两次):
    1) 拿整格图面读数字 → 图面里的白高光比数字宽, 把数量 1 读成 ≥2;
    2) 改拿「绿色数量板」当锚点 → 板子不一定是底部那条, 第 1 行的绿格板在格子中部,
       数字在更下方 → 数量 5 被读成 <2。
    现在: 先 dilate 把格内碎片合并成一整格, 再**只在格子底部中央**读数字。
    """
    x0, y0, w, h = _bot.ref_rect_to_client(*LIST_AREA, sc.w, sc.h)
    roi = img[y0:y0 + h, x0:x0 + w]
    if roi.size == 0:
        return []
    r, g, b = (roi[:, :, i].astype(int) for i in (2, 1, 0))   # BGR
    mask = ((g > 130) & (g - r > 60) & (g - b > 60)).astype(np.uint8)
    mask = cv2.dilate(mask, np.ones((9, 9), np.uint8))         # 合并格内图面+数量板
    n, _lab, st, ce = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for i in range(1, n):
        bx, by, bw, bh = (int(v) for v in st[i, :4])
        if st[i, 4] < LIST_GREEN_MIN * 3 or bh < 24 or bw < 24:
            continue
        if bw < sc.w * 0.055 or bh < sc.h * 0.036:               # 真格 ~65x91; 图面碎片 ~40x35
            continue
        if not 0.6 <= bw / max(1, bh) <= 2.6:                  # 格子大致方形
            continue
        out.append((int(ce[i][1]) + y0, (bx + x0, by + y0, bw, bh)))
    return out


def _white_tiles(sc: kit.Screen, img) -> list[tuple[int, tuple[int, int, int, int]]]:
    """列表页每个「白材料格」(灰框灰牌) → (中心 y, bbox)。2026-11-23 新增。

    检测: 低饱和中高亮团块(白装边框+灰数字牌), 再用**牌底灰色**验身 ——
    实测: 白格牌底 BGR≈(113,112,110) 三通道差<5; 蓝格牌底 b-r≥40、绿格 g 主导,
    都能被这一条踢掉(扫全表 42 个低饱和候选, 牌底灰色真白格 18 个)。
    """
    x0, y0, w, h = _bot.ref_rect_to_client(*LIST_AREA, sc.w, sc.h)
    roi = img[y0:y0 + h, x0:x0 + w]
    if roi.size == 0:
        return []
    px = roi.astype(int)
    mx, mn = px.max(axis=2), px.min(axis=2)
    mask = ((mx - mn < 55) & (mx > 120) & (mx < 240)).astype(np.uint8)
    mask = cv2.dilate(mask, np.ones((9, 9), np.uint8))
    n, _lab, st, ce = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for i in range(1, n):
        bx, by, bw, bh = (int(v) for v in st[i, :4])
        if st[i, 4] < LIST_GREEN_MIN * 3 or bh < 24 or bw < 24:
            continue
        if bw < sc.w * 0.055 or bh < sc.h * 0.036:
            continue
        if not 0.6 <= bw / max(1, bh) <= 2.6:
            continue
        band = roi[by + int(bh * 0.70):by + int(bh * 0.97),
                   bx + int(bw * 0.20):bx + int(bw * 0.80)]
        if band.size == 0:
            continue
        b, g, r = band.reshape(-1, 3).astype(float).mean(axis=0)
        if not (max(b, g, r) - min(b, g, r) < 18 and 70 < (b + g + r) / 3 < 170):
            continue                                   # 牌底不是灰 → 不是白装格
        out.append((int(ce[i][1]) + y0, (bx + x0, by + y0, bw, bh)))
    return out


def _badge_frac(img, bbox) -> float:
    """列表行绿格左上角的 S 徽标检测 —— 与详情页 tile_s **同一套团块几何判据**。

    旧法(头部裁剪里滑窗取最大橙占比)两处坏: ① 裁剪从绿格 bbox 顶开始, 而徽标
    悬浮在 bbox 上沿之外(~20px) → 真徽标根本不在窗里, 真 S 行漏检 → 白跑详情页;
    ② 图面橙纹照旧误报(2026-10-10 真机: 图面纹样 0.516 逼近阈值)。
    新法: 裁剪区向上多取 28px 把悬浮带包进来, 再按 tile_s 的四条约束卡团块。
    """
    bx, by, bw, bh = bbox
    H, W = img.shape[:2]
    y0 = max(0, by - 28)
    x0 = max(0, bx - 10)
    reg = img[y0:min(H, by + bh // 2), x0:min(W, bx + bw // 2 + 10)]
    if reg.size == 0:
        return 0.0
    top = by - y0                            # 绿格 bbox 顶在区域内的 y(≈徽标悬浮基准)
    best = 0.0
    for (cx, cy, cw, ch), area, fill in _orange_blobs(reg):
        ccy = cy + ch / 2 - top
        if (area >= S_CC_MIN and cw <= S_BBOX_MAX and ch <= S_BBOX_MAX
                and fill >= S_FILL and ccy <= S_CY_MAX):
            best = max(best, fill)
    return best


_DIGIT_K = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))
DIGIT1_CORR = 0.65        # 与「1」字模相关 ≥ 此值 ⇒ 数量 = 1 ⇒ 跳过该行


def _digit_glyph(tile, y0f: float = 0.72, y1f: float = 0.98):
    """数量带里的数字字形, 返回 (归一化字形, 带内bbox) 或 None。

    ⚠ 带的取法就是**标定的一部分**: qa_digit1 字模是在「tile 72%~98% 高度带」里
    裁的(数字顶部恰好被带首齐平裁切) —— 换任何"更合理"的 padding 都会与字模
    失配(实测 0.95 → 0.29)。所以旧口径的带 A 必须原样复刻; 新美术(数字牌悬出
    格底)用 y0f=0/y1f=1 的整带传入。
    其余三样缺一不可(都踩过):
      1) 顶帽去数字板的缓慢渐变 → 否则整板被当字(bbox 被撑到 33~57px);
      2) 连通域高度 ≥ 8 → 否则板的倒角高光(2~3px 细亮线)混进来, 仍横跨全宽;
      3) 只取带中央 18%~82% → 否则两端装饰高光混进来;
      4) 主簇(最大块出发按 x 邻接吸收) —— 带里混进杂纹时取并集会被撑宽。
    """
    th, tw = tile.shape[:2]
    band = tile[int(th * y0f):int(th * y1f), int(tw * 0.18):int(tw * 0.82)]
    if band.size == 0:
        return None
    g = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
    m = (cv2.morphologyEx(g, cv2.MORPH_TOPHAT, _DIGIT_K) > 20).astype(np.uint8)
    _, _, st, _ = cv2.connectedComponentsWithStats(m, 8)
    bs = [(x, y, w, h, a) for x, y, w, h, a in st[1:] if h >= 8 and 2 <= w <= 26 and a >= 12]
    if not bs:
        return None
    # 主簇: 从最大块出发, 按 x 邻接逐步吸收(数字可能断笔成多块)
    bs.sort(key=lambda b: -b[4])
    cluster = [bs[0]]
    rest = bs[1:]
    changed = True
    while changed and rest:
        changed = False
        cx0 = min(b[0] for b in cluster); cx1 = max(b[0] + b[2] for b in cluster)
        keep = []
        for b in rest:
            if b[0] < cx1 + 6 and b[0] + b[2] > cx0 - 6:
                cluster.append(b); changed = True
            else:
                keep.append(b)
        rest = keep
    x0 = min(b[0] for b in cluster); x1 = max(b[0] + b[2] for b in cluster)
    y0 = min(b[1] for b in cluster); y1 = max(b[1] + b[3] for b in cluster)
    p = 3
    crop = g[max(0, y0 - p):min(g.shape[0], y1 + p), max(0, x0 - p):min(g.shape[1], x1 + p)]
    if crop.size == 0:
        return None
    h, w = crop.shape
    c = cv2.resize(crop, (max(1, int(round(14 * w / max(1, h)))), 14),
                   interpolation=cv2.INTER_AREA).astype(np.float32)
    c -= c.mean(); s = float(c.std())
    if s <= 1e-6:
        return None
    return (c / s), (x0, y0, x1 - x0, y1 - y0)


_G1: list = []


def _digit1_tpl():
    """「1」字模(标准化后缓存)。字模文件存的是 14xN 原始灰度。"""
    if not _G1:
        t = _tpl("qa_digit1")
        g = None
        if t is not None:
            g = (cv2.cvtColor(t, cv2.COLOR_BGR2GRAY) if t.ndim == 3 else t).astype(np.float32)
            g -= g.mean(); s = float(g.std())
            g = (g / s) if s > 1e-6 else None
        _G1.append(g)
    return _G1[0]


def _corr1(g) -> float:
    """字形与「1」字模的相关(0~1)。真机真帧实测: 「1」→ 1.000/0.872, 「5」→ 0.384。"""
    tpl = _digit1_tpl()
    if tpl is None or g is None:
        return 0.0
    W = max(tpl.shape[1], g.shape[1])
    A = np.zeros((14, W), np.float32); B = np.zeros((14, W), np.float32)
    A[:, :tpl.shape[1]] = tpl; B[:, :g.shape[1]] = g
    d = float(A.std() * B.std())
    return float((A * B).mean() / d) if d > 1e-6 else 0.0


def _band_is_one(tile, *, y0f: float = 0.72, y1f: float = 0.98,
                 plate: str = "green") -> bool | None:
    """数量带里读出的数字是不是「1」: True=是 / False=不是 / None=读不出。

    plate: 数量牌底色模式 —— "green" 绿装格 / "white" 白装格(灰牌, 2026-11-23 新增)。

    ⚠ qa_digit1 字模是「数字顶与带顶齐平」的裁剪标定 —— 带顶没跟字形顶对齐时
    相关会塌(实测同一个「1」0.95 ↔ 0.52)。所以读出字形但相关不过时, 先**按
    字形顶重裁一条**再读一遍, 两遍都不过才算「不是 1」。
    牌底作证: 数字必须坐在绿色数量牌上(字形周边绿占比 ≥0.30) —— 带里扫进的
    图面杂纹即使相关过线也没有牌底, 宁可读不出(fail-open 放行)也不误拦能进阶的行。
    """
    realigned = False
    got = _digit_glyph(tile, y0f, y1f)
    if got is None:
        return None
    g, (gx, gy, gw, gh) = got
    if _corr1(g) < DIGIT1_CORR:
        th = tile.shape[0]
        y_abs = int(th * y0f) + gy             # 字形顶在 tile 里的绝对行
        tile = tile[max(0, y_abs - 1):min(th, y_abs + gh + 3), :]
        got = _digit_glyph(tile, 0.0, 1.0)
        if got is None:
            return None
        g, (gx, gy, gw, gh) = got
        realigned = True
    if _corr1(g) < DIGIT1_CORR:
        return False
    bx0, bx1 = int(tile.shape[1] * 0.18), int(tile.shape[1] * 0.82)
    if realigned:
        by0f, by1f = 0, tile.shape[0]          # 重裁后的 tile 本身就是带
    else:
        by0f, by1f = int(tile.shape[0] * y0f), int(tile.shape[0] * y1f)
    band = tile[by0f:by1f, bx0:bx1]
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    h_, s_, v_ = (hsv[:, :, i].astype(int) for i in (0, 1, 2))
    if plate == "white":
        gm = ((s_ < 70) & (v_ >= 90) & (v_ <= 235))   # 灰牌: 低饱和中亮(实测牌底 BGR≈(113,112,110))
    else:
        gm = ((h_ >= 35) & (h_ <= 85) & (s_ >= 60) & (v_ >= 60))
    x0 = max(0, gx - 8); x1 = min(gm.shape[1], gx + gw + 8)
    y0 = max(0, gy - 6); y1 = min(gm.shape[0], gy + gh + 6)
    if gm[y0:y1, x0:x1].mean() < 0.30:
        return None                       # 没有牌底作证 → 不敢说
    return True


LIST_COUNT_CHECK = True   # 列表页「数量≥2」预筛: 靠**确定性定位 + 字形相关**判「是不是只有 1 件」。
# 为什么之前一直关: 定位不稳时什么读法都不可靠 ——
#   按百分位阀值取 → 整块渐变数字板被算进来(bbox 撑到 33~57px, 「1」「5」一样宽);
#   只加顶帽 → 数字板倒角高光(2~3px 细亮线)也进来, 仍横跨全宽;
#   不限制到板中央 → 两端装饰高光混进来。
# 三样一起做才跨帧一致(见 _digit_glyph), 再用与「1」字模的相关判 ——
# 真帧实测: 「1」vs 字模 = 1.000 / 0.872, 「5」vs 字模 = 0.384 → 2.3 倍余量。


def usable_rows(sc: kit.Screen, img) -> list[int]:
    """列表页**可直接点进去**的行: 有「绿或白材料格」不带 S 徽标且数量≥2。

    2026-11-23 扩到白材料: 真机探针实测 紫基材+2件白材料=5538(留证 _probe_white_cost.png)
    —— 基材品质不决定成本, 白/绿材料就是 5538 通行证, 闸门只认价。
    这一步就是为了不做「点进去才发现是 S」的多余动作。
    """
    res: list[int] = []
    for cy, (bx, by, bw, bh), plate in [*( (cy, b, "green") for cy, b in _green_tiles(sc, img)),
                                        *((cy, b, "white") for cy, b in _white_tiles(sc, img))]:
        s = _badge_frac(img, (bx, by, bw, bh))
        if s >= S_TH:
            log(f"列表页 y={cy}: {plate}材料格带 S 徽标({s:.2f}) → 不进详情, 跳过")
            continue
        if LIST_COUNT_CHECK:
            # 数量「1 件」两段式判读(数字牌相对格 bbox 底的位置随列表美术漂移, 实测差 30px):
            #   ① 旧口径: 整格 bbox + 内部 72%~98% 高度带(与 qa_digit1 字模的标定几何一致);
            #   ② 新美术: 数字牌悬出 bbox 底 → 底下方 22px 整带(y 分幅关掉)。
            #   两段都要求「数字坐在牌上」(绿牌/灰牌按 plate 分): 带里扫进的图面杂纹没有
            #   牌底作证 → 读不出(fail-open 放行), 不会把 5 件的行误判成 1 件。
            tile = img[by:by + bh, bx:bx + bw]
            one = _band_is_one(tile, plate=plate)
            if one is None:
                one = _band_is_one(img[max(0, by + bh - 6):min(img.shape[0], by + bh + 16),
                                       bx:bx + bw], y0f=0.0, y1f=1.0, plate=plate)
            if one is True:
                log(f"列表页 y={cy}: {plate}材料格数量 1 件(<2) → 不进详情, 跳过")
                # 留证(2026-11-23 用户报「明明还有很多」): 把数字牌裁剪存下来, 复盘误判
                from wb.cfg import SHOTS_DIR as _SD
                cv2.imwrite(str(_SD / f"_quickadv_skip1_{plate}_{cy}.png"),
                            img[max(0, by - 4):by + bh + 20, max(0, bx - 4):bx + bw + 4])
                continue
        if cy not in res:
            res.append(cy)
    return res


def pick_row(sc: kit.Screen, visited: list[np.ndarray]) -> int | None:
    """当前页签里找到「有绿装且没访问过」的行 y; 视口内没有就上滑再找。

    只在**列表页就达标**(非 S + 数量≥2)的行才会被选中 → 不白点详情页。
    到底检测: 上滑后绿格位置纹丝不动(±8px) → 列表已到底, 立即收工。
    实测(2026-10-10): 列表到底后继续滑满 SCROLL_MAX=10 次, 每轮重进列表白耗 ~27s。
    (只在「有绿格可见」时判到底 —— 连续两屏都没绿格可能是绿装稀疏, 继续滑)
    """
    prev_ys: list[int] | None = None
    dry = 0                                  # 连续无新行的滑屏次数（见 DRY_SCROLL_GIVEUP）
    for s in range(SCROLL_MAX + 1):
        img = sc.grab()
        ys = sorted(cy for cy, _ in [*_green_tiles(sc, img), *_white_tiles(sc, img)])
        for y in usable_rows(sc, img):
            if not any(same_row(row_sig(sc, y), v) for v in visited):
                return y
        if s < SCROLL_MAX:
            if (ys and prev_ys is not None and len(ys) == len(prev_ys)
                    and all(abs(a - b) <= 8 for a, b in zip(ys, prev_ys, strict=False))):
                log(f"上滑后绿格位置未变 {ys} → 列表已到底, 提前收工")
                return None
            prev_ys = ys
            dry += 1
            if dry >= DRY_SCROLL_GIVEUP:
                log(f"连续 {dry} 次滑屏没有新行 → 判定到底, 收工")
                return None
            log(f"视口内没有可用的绿装行 → 上滑第 {s + 1} 次")
            _scroll(sc)
    return None


# ----------------------------------------------------------------- 详情页一轮

def refine_row(sc: kit.Screen) -> int:
    """把一行榨到绿槽 < 2。返回成功进阶次数; -1 = 中途出错。

    REFINE_SKIP = 成本闸门不过 / 弹「所选经验材料不足」→ 本行放弃, 由上层关页继续下一行。
    """
    ensure_autofill(sc)          # 新版「自动填充经验」: 开着就省掉选料三步(见函数注释)
    done = 0
    for rnd in range(1, ROW_MAX + 1):
        img = sc.grab()
        # ⚠ 2026-11-23 曾按「基材非绿就跳过」拦截 —— 错。真机探针(留证
        #   _probe_white_cost.png): 紫基材+2件白材料=5538, 基材品质不决定成本,
        #   白/绿材料就是 5538 通行证; 价格对不对交给成本闸门, 不在此预判。
        cols = feed_cols(sc, img)
        if not cols:
            log("本行已无绿/白材料 → 榨干收手")
            return done
        # 必须先点「调整数量」把面板展开(± 只在面板展开后出现) ——
        # 本轮开头那次 grab 就是为此(判绿是在**展开前**的默认选中态上做的)
        if not _tap(sc, "qa_adj", "调整数量", th=TH_ADJ):
            return -1
        # ★ 面板展开后、点任何「−」**之前**先读数字牌 —— 这是唯一能拿到「真持有数」的地方。
        #   实测(2026-10-09 真机): drain 靠「− 点到变灰」数出来的件数是**假的**
        #   (真帧: 槽1 持有 1 件却报 17、槽2 持有 2 件报 40 = DRAIN_MAX 封顶) —— 这个
        #   面板的「−」在选满/选 0 时都是亮蓝, “变灰”根本不会出现。
        #   读出来 <2 就地收手: 一下「−」都不点(真机实测这样省掉一整轮清槽 ≈ 4 分钟)。
        read = {i: panel_read(sc, i) for i in range(4)}   # 稳定读: 单帧会在
        #   面板弹开动画期读出假 0(2026-11-19 第 1 槽 6 件被读成 0, 一下没点带 6 件进闸门)
        log(f"面板读数(数字牌): { {i + 1: read[i] for i in range(4)} }")
        # 只挑「读数 ≥2」的绿槽继续; 全部 <2 才收手。
        #   旧逻辑是「任一绿槽 <2 就整行放弃」—— 真机实测(2026-11-23 副武器)
        #   一行同时有 绿1件 / 绿3件 两列, 旧逻辑直接收手, 把明明能榨的行扔掉。
        # ⚠ 2026-12-16 实跑(22:47)病根: 绿槽2 读到 8 件，却因**字模缺 qa_pdig8.png**
        #   读成 None → 旧判据 `read[i] is not None` 把「读不出」当「不足 2 件」→ 整行收手,
        #   用户口径「明明是 3、8，却说没有大于 2」。None 的语义是**不知道**, 不是 0/1。
        #   现把 None 也纳进 usable(交给 drain_slot 的盲点+复读兜底): 真空槽盲点是无害
        #   no-op, 误杀一行才是真损失。
        usable = [i for i in cols if read.get(i) is None or read[i] >= 2]
        if not usable:
            log(f"⚠ 绿槽数字牌均<2(读数 { {i + 1: read.get(i) for i in cols} }) "
                f"→ 一下「−」都不点, 关面板收手(不点进阶)")
            _tap(sc, "qa_ok", "确定(收手前关掉数量面板)")
            return done
        thin = [i for i in cols if i not in usable]
        if thin:
            log(f"绿槽第 {', '.join(str(i + 1) for i in thin)} 列不足 2 件 → 本轮只榨 "
                f"第 {', '.join(str(i + 1) for i in usable)} 列")
        cnt = {i: drain_slot(sc, i) for i in range(4)}
        if any(v < 0 for v in cnt.values()):
            log("⚠ 槽位数量不可信(有槽没减成灰) → 本行不进阶, 直接退避免白点")
            return REFINE_SKIP
        gi = max(usable, key=lambda i: cnt.get(i, 0))
        log(f"第 {rnd} 轮: 各槽数量={ {i + 1: v for i, v in cnt.items()} } "
            f"绿槽=第 {gi + 1} 列({cnt.get(gi, 0)} 件)")
        if cnt.get(gi, 0) < 2:
            log(f"绿槽只剩 {cnt.get(gi, 0)} 件(<2) → 按约定收手(不硬凑)")
            _tap(sc, "qa_ok", "确定(收手前关掉数量面板)")
            return done
        # 绿槽 +2 —— **逐下复核「+」是否仍可用**, 而不是闭眼点两下。
        #
        # 为什么必须复核(用户抓到的两个问题都出在这):
        #   `drain_slot` 给出的件数是「点到变灰的点击数」, 不是读出来的数;
        #   一旦某个槽的「−」没被认成灰(或持有数 >DRAIN_MAX), 它就会报一个**假件数**
        #   (实测: 真帧上该槽只持有 1 件, drain 却报 40 = DRAIN_MAX 封顶)。
        #   旧代码拿这个假件数判「≥2」→ 对一个只有 1 件的绿槽照样点 +2 →
        #   游戏不接受 → 点「快速进阶」后没有「恭喜获得」→ 白跑一轮并终止整个页签。
        #
        # 为什么用「+」的可用态当准星(而不是读数字牌):
        #   详情页数字牌字形与列表页**不同源** —— 同一枚「1」跨帧与字模相关只有
        #   0.275~0.542(阈值 0.65); 数量板底色也不随件数变(真帧实测 绿1=0.53 / 绿2=0.47)。
        #   唯有「+」的可用/禁用是跨帧稳定的纯颜色信号(真帧 蓝 极差209 / 灰 极差4)。
        #   语义也正好: 绿槽已清零, +1 后「+」立刻变灰 ⇒ 该槽只持有 1 件 ⇒ 凑不出 +2。
        pcount = 0
        for _ in range(2):
            if not _enabled(sc, SLOT_X[gi], Y_PLUS, sc.grab()):
                break
            sc.click_base(SLOT_X[gi], Y_PLUS, f"绿槽(+1)第{gi + 1}列")
            pcount += 1
            kit.nap(NAP_FAST)
        if pcount < 2:
            log(f"⚠ 绿槽第 {gi + 1} 列只能凑到 {pcount} 件(<2, 已按「+」可用态复核) "
                f"→ 本行凑不出 +2, 关面板收手(不点进阶)")
            _tap(sc, "qa_ok", "确定(收手前关掉数量面板)")
            return done
        if not _tap(sc, "qa_ok", "确定(数量面板)"):
            return -1
        # 材料不足弹窗返回 REFINE_SKIP 时, 已完成的轮次(done)不能丢 ——
        # 否则合并成功却在统计里记 0(2026-11-23 实跑: 绿6行合 2 次后经验见底, 日志计 0)。
        if _AUTOFILL:
            # ⭐ 2026-12-24 新版功能「自动填充经验」开着时: 数量一确定, 游戏就把所需经验
            #   配好(真机实测: 确定后 EXP 直接 223740/223500, 金币 4538) —— 「选择经验 →
            #   自动选择 → 确认」三步全可省, 正是更新说明里的「省材料也省操作」。
            #   ⚠ 经验不够时弹窗改在「确定」这一刻弹(旧版是点黄键/自动选择时才弹),
            #     所以确定后先瞄一眼两种材料弹窗再往下走。
            r = skip_if_exp_low(sc, rnd) or skip_if_mat_popup(sc, rnd)
            if r is not None:
                return done
        elif not _tap(sc, "qa_pickexp", "选择经验"):
            r = skip_if_mat_popup(sc, rnd)
            return -1 if r is None else done
        elif not _tap(sc, "qa_auto", "自动选择"):
            r = skip_if_mat_popup(sc, rnd)
            return -1 if r is None else done
        elif not _tap(sc, "qa_mok", "确认(选料面板)"):
            r = skip_if_mat_popup(sc, rnd)
            return -1 if r is None else done
        # ★ 硬闸门: 消耗金币 != 4538 → **绝不点快速进阶**(2026-11-02 用户口径; 2026-12-24 改价)。
        #   「快速进阶」是一次打到极限品质, 按一下就把整管经验烧光 —— 实跑事故: 金币
        #   43966 的融合核弹先「告警」再照样点黄键, 经验当场见底。此处是「确认选料后、
        #   点黄键前」的免费检查点: 拦下 = 关面板退行, 零消耗; 放过 = 不可逆。
        if not cost_ok(sc):
            sc.shot(f"cost_mismatch_{rnd}", force=True)
            if GATE_BLOCK:
                global _GATE_BLOCKS
                _GATE_BLOCKS += 1
                log(f"✗ 第 {rnd} 轮成本不是 4538 → 拦住, **不点快速进阶**"
                    f"(本行放弃, 零消耗; 留证 cost_mismatch_{rnd})")
                return REFINE_SKIP
            log(f"⚠ 第 {rnd} 轮成本不是 4538(告警, GATE_BLOCK=False → 仍会点黄键) → 已留证")
        if not _tap(sc, "qa_go", "快速进阶"):
            r = skip_if_mat_popup(sc, rnd)
            return -1 if r is None else done
        # 二次确认弹窗(可能因「今日不再提示」被勾过而不出现) → 只点绿确认, 不碰勾选框
        # ⭐ 2026-10-14 实跑踩坑: 只点**一次** sc.click 会**丢点击** —— 实测点完确认 6s 后
        #   弹窗还在(_quickadv_fail_claim_1.png)，而后面的 _tap(claim_btn) 一直等不到
        #   → 误判「进阶后没等到恭喜获得」。与 guild_donate 同款病(间隔太短的连点被游戏丢)。
        #   修法: 点后**复核弹窗是否真关了**, 没关就再点(最多 4 次)。
        for i in range(5):
            e = _find(sc, "qa_confirm")
            if e is not None:
                sc.click(e, "确认(二次弹窗)" + ("" if i == 0 else f"·重试{i + 1}"))
                kit.nap(1.0)                 # 等游戏响应(太快会丢点击)
                continue
            if _find(sc, "claim_btn", TH_CLAIM) is not None:
                break                        # 弹窗已关 + 结果页来了 → 正常
            # 首个空窗才判一次「材料不足」: 它紧跟着黄键出现, 不必每轮都等
            if i == 0:
                kit.nap(0.8)                 # 弹层入场 <0.6s
                r = skip_if_mat_popup(sc, rnd)
                if r is not None:
                    return r
        # ⚠ 若 5 轮后弹窗仍在 → 下面的 _tap(claim_btn) 会失败并留证(fail_claim)，不硬闯
        if not _wait_claim(sc):
            log(f"✗ 进阶后 {POST_WAIT:.0f}s 内没等到「恭喜获得」/结果页 → 留证")
            sc.shot(f"fail_claim_{rnd}")
            return -1
        if not _tap(sc, "claim_btn", "领取(恭喜获得)", th=TH_CLAIM, tries=4):
            log("✗ 结果层在、但「领取」键点不到 → 留证")
            sc.shot(f"fail_claim_{rnd}")
            return -1
        done += 1
    log("⚠ 单行轮数达上限 → 停手(防呆)")
    return done


# ----------------------------------------------------------------- 导航

def _close_any(sc: kit.Screen) -> bool:
    """把详情/列表/选料面板用 X 关掉(实测 X 从详情页直接回背包)。

    ⚠ 先收两种盖在详情页上、没 X 的材料弹窗（「未选料」/「材料不足」）:
    它们盖在详情页上且没 X, 直接点 X 是点不动的。
    """
    dismiss_exp_no_pick(sc, note="close")
    dismiss_exp_low(sc, note="close")
    return _tap(sc, "sweep_close", "X关闭", tries=2, wait=NAP_OPEN)


def to_bag(sc: kit.Screen) -> bool:
    """从任意页回到背包页(残留弹层/结果页顺手收掉)。"""
    for _ in range(8):
        p = page(sc)
        log(f"当前页面: {p}")
        if p == BAG:
            return True
        if p in (DETAIL, LIST, MAT):
            _close_any(sc)
        elif p == RESULT:
            _tap(sc, "claim_btn", "领取(残留结果页)", th=TH_CLAIM)
        elif p == DIALOG:                       # 弹窗: 只敢点「取消」, 不点「确认」
            if not (_tap(sc, "cap_cancel", "取消(残留弹窗)", tries=1)
                    or _tap(sc, "gd_cancel", "取消(残留弹窗)", tries=1)):
                log("⚠ 二次确认弹窗上找不到取消键 → 停手, 不冒险点确认")
                sc.shot("stuck_dialog")
                return False
        elif p == WH:
            _tap(sc, "wh_bag", "仓库→背包")
        elif p == HOME:
            _tap(sc, "warehouse_btn", "首页→仓库")
        else:
            # ⚠ 转场动画期间所有标志都检不到(2026-10-12 实测: WH→BAG 点击后
            #   单帧判 "?"), 别立即停手 —— 等一拍重判, 连续未知才放弃。
            log("未知页面(可能在转场) → 等 2s 重判")
            kit.nap(1.1)
    return False


def to_list(sc: kit.Screen, tab: str, label: str) -> bool:
    """从任意页进到列表页, 并点好页签。"""
    for _ in range(8):
        p = page(sc)
        log(f"当前页面: {p}")
        if p == LIST:
            # ⚠ 必须复验选中态(见 goto_tab): 切不过去就停手, 绝不在别的页签上继续跑
            if tab_selected(sc) is None:
                # 2026-12-13: 详情页淡入早期会被判成 LIST —— 这时点页签会误按黄键
                # 「快速进阶」(x=304/449, y=1299 与黄键同带) → 弹「尚未选择经验材料」
                log("判成列表页但页签栏无选中态(可能详情页淡入误判) → 等一拍重判")
                kit.nap(0.7)
                continue
            return goto_tab(sc, tab, label)
        if p == BAG:
            if not _tap(sc, "qa_entry", "快速进阶入口", th=TH_ENTRY):
                return False
        elif p in (DETAIL, MAT):
            _close_any(sc)
        elif p == RESULT:
            _tap(sc, "claim_btn", "领取(残留结果页)", th=TH_CLAIM)
        elif p == DIALOG:
            if not (_tap(sc, "cap_cancel", "取消(残留弹窗)", tries=1)
                    or _tap(sc, "gd_cancel", "取消(残留弹窗)", tries=1)):
                sc.shot("stuck_dialog")
                return False
        elif p == WH:
            _tap(sc, "wh_bag", "仓库→背包")
        elif p == HOME:
            _tap(sc, "warehouse_btn", "首页→仓库")
        else:
            # ⚠ 转场动画期间所有标志都检不到(2026-10-12 实测: WH→BAG 点击后
            #   单帧判 "?"), 别立即停手 —— 等一拍重判, 连续未知才放弃。
            log("未知页面(可能在转场) → 等 2s 重判")
            kit.nap(1.1)
    return False


# ----------------------------------------------------------------- 主流程

def _open_detail(sc: kit.Screen, x: int, y: int, label: str) -> bool:
    """点行主图进详情页；点击被游戏**丢掉**时补点。

    ⚠ 2026-12-16 实跑(18:25)踩到: 点 y=1155 后只等 NAP_OPEN=1.2s 就判
      「点开后不是详情页」→ 停手(整个页签 0 次进阶, 用户口径「什么都没进阶成功」)。
      同一条命令手动点一次、等 0.8s 就进了 DETAIL —— 说明是**丢点击**, 不是打不开。
      input_mode=post(消息点击)本来就**会**丢点击, 单次点击 + 固定 nap 是脆判据。
      修法: 轮询「列表标题 qa_title 是否消失」(单模板, 快) —— 消失才验详情页;
      **仍是列表**才补点下一发(避免点两下进两层); 落到别的页面(弹窗等)不硬闯。
    """
    for t in range(DETAIL_OPEN_TRIES):
        sc.click_at(x, y, f"该行主图(页签「{label}」)" + ("" if t == 0 else f"·重试{t + 1}"))
        for _ in range(DETAIL_OPEN_POLL):
            kit.nap(0.5)
            if sc.find("qa_title") is None:      # 列表标题已消失 → 页面确实变了
                return page(sc) == DETAIL
        log(f"  点主图后 {DETAIL_OPEN_POLL * 0.5:.1f}s 仍是列表页 → 点击被丢, 重试")
    return False


def run_tab(sc: kit.Screen, tab: str, label: str, cap: int) -> int:
    """处理一个页签: 反复「进列表 → 挑一行 → 榨干 → X 回背包」直到没有未处理的绿装行。"""
    n = 0
    visited: list[np.ndarray] = []
    for _ in range(cap):
        if not to_list(sc, tab, label):
            log(f"✗ 页签「{label}」进不去 → 停手")
            break
        y = pick_row(sc, visited)
        if y is None:
            log(f"页签「{label}」已无可处理的绿装行 → 关掉列表")
            _close_any(sc)
            break
        visited.append(row_sig(sc, y))
        x = _bot.ref_rect_to_client(ROW_ICON_X, 0, 1, 1, sc.w, sc.h)[0]
        if not _open_detail(sc, x, y, label):
            log("⚠ 点开后不是详情页 → 停手(留证)")
            sc.shot("fail_detail")
            break
        got = refine_row(sc)
        # ⚠ 见底必须**先判标志、再判返回值**: refine_row 里「选经验/自动选择/选料确认」
        #   那几处 `_tap` 失败是用 `return -1 if r is None else done` 收尾的 —— 命中
        #   材料不足时返回的是**已完成的 done(≥0)**, 不是 REFINE_SKIP。只认返回值会把
        #   「见底」当成「本行进阶成功」接着处理下一行, 正好漏掉主路径。
        if _LOW_STOP:
            _close_any(sc)
            if got > 0:                        # 见底前已做完的轮次不能丢(2026-11-23 的坑)
                n += got
                log(f"页签「{label}」见底前已完成进阶 {got} 次(累计 {n})")
            # 经验见底 → 后面的行/页签必然同样弹「所选经验材料不足」,
            # 再试一遍只是白烧 35s×N(实跑连弹 3 次就是这个代价) → 直接停。
            log(f"⚠ 经验见底(已关弹窗, 零消耗) → 页签「{label}」收手, 后续行与页签全部跳过")
            break
        if got == REFINE_SKIP:
            _close_any(sc)
            log(f"页签「{label}」跳过该行(成本闸门) → 处理下一行")
            continue
        if got < 0:
            sc.shot("fail_refine")
            break
        n += got
        log(f"页签「{label}」本行进阶 {got} 次(累计 {n})")
        if not _close_any(sc):
            log("⚠ 详情页关不掉 → 停手")
            break
    return n


_GATE_BLOCKS = 0        # 本轮被成本闸门拦下的行数(收尾据此区分「闸门全拦」与「真的没绿装」)

def run(sc: kit.Screen, args: kit.Args) -> bool:
    global _GATE_BLOCKS, _LOW_STOP
    _GATE_BLOCKS = 0
    _LOW_STOP = False
    cap = int(args.max or 6)
    only = (args.type or "").strip()          # --type=僚机 只跑单页签(避开命令超时上限)
    tabs = [t for t in TABS if (not only) or only in (t[0], t[1])]
    if not tabs:
        log(f"⚠ --type={only} 不匹配任何页签(可选: {[t[1] for t in TABS]}) → 退出")
        return False
    if sc.dry:
        for n, note in (("warehouse_btn", "首页「仓库」入口"), ("wh_bag", "仓库页「背包」"),
                        ("qa_entry", "背包页「快速进阶」"), ("qa_title", "列表页标题"),
                        ("qa_dtitle", "详情页标题"), ("qa_adj", "「调整数量」"),
                        ("qa_ok", "数量面板「确定」"), ("qa_pickexp", "「选择经验」"),
                        ("qa_auto", "「自动选择」"), ("qa_mok", "选料面板「确认」"),
                        ("qa_go", "「快速进阶」黄键"), ("qa_confirm", "二次确认弹窗「确认」"),
                        ("claim_btn", "「领取」"), ("sweep_close", "关闭 X")):
            h = _find(sc, n)
            log(f"[dry] {n:14s} {note:16s} "
                + (f"命中 {h[:2]} score={h[2]:.3f}" if h else "未命中"))
        for tab, label in TABS:
            h = _find(sc, f"qa_tab_{tab}")
            log(f"[dry] 页签 {label:4s} "
                + (f"命中 {h[:2]} score={h[2]:.3f}" if h else "未命中"))
        log(f"[dry] 槽位(基准): x={SLOT_X} +y={Y_PLUS} −y={Y_MINUS}")
        log(f"[dry] 每页签最多处理 {cap} 行; 绿槽 <2 即收手; 不勾「今日不再提示」")
        log("[dry] 计划输出完毕(未点击)")
        return True

    if not to_bag(sc):
        return False
    sc.shot("bag_ready")
    total = 0
    for tab, label in tabs:
        log(f"========== 页签「{label}」 ==========")
        total += run_tab(sc, tab, label, cap)
        if _LOW_STOP:
            log(f"⚠ 「经验材料不足」→ 直接收工(后续页签全部跳过), 累计进阶 {total} 次")
            break
        log(f"页签「{label}」完成, 累计进阶 {total} 次")
    if _LOW_STOP:
        # 用例判成功: 经验见底是**资源边界**, 不是故障(与 clear_stamina 的
        # no_affordable 同款口径 —— 到边界就记「清到当前边界」而不判失败)。
        log(f"本次进阶 {total} 次后经验材料见底 → 记为做到当前边界(不是失败)")
    else:
        log(f"页签跑完, 合计进阶 {total} 次")
    if _LOW_STOP:
        pass                      # 已在上面的「见底」分支说清楚了, 不再叠一句「没绿装可进阶」
    elif total == 0 and _GATE_BLOCKS:
        # ⚠ 2026-12-15: 字模过时那轮 11 行全被闸门拦下, 收尾却报「没有可进阶的绿装(可能已被
        #   清理干净) → 视为完成」—— 明明什么都没干却报成功, 和「体力清空剩 60+ 报成功」同款。
        #   拦下本身是口径允许的(非 5538 的行就该跳), 所以不判失败, 但必须**说清楚**是闸门拦的。
        sc.shot("cost_gate_all", force=True)
        log(f"⚠ 合计 0 次进阶, 其中 **{_GATE_BLOCKS} 行被成本闸门拦下**(留证 cost_mismatch_*)"
            f" —— 若这些行的金币**确实**是 5538, 说明读数字/字模坏了(2026-12-15 就是这样),"
            f" 别当成「已清理干净」")
    elif total == 0:
        log("本次没有可进阶的绿装(可能已被清理干净) → 视为完成")
    return True


if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "quick_advance", "快速进阶（消耗绿装，循环到无绿可进阶）", run,
        plan=PLAN, prefix="quickadv_", lock_ttl=3600, th=TH,
        need_home=True, default_max=6, default_timeout=2400,
    ))
