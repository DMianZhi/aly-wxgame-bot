"""顶部体力数字读取（「123/120」→ (123, 120)）。

为什么要读数值（2026-12-06）
----------------------------
`wb/stamina.py` 只判「是否超上限」的布尔量（药丸亮黄/暗棕）。clear_stamina 改成
「每天清到只剩 10 多点」后，必须知道**具体剩余体力**才能决定还要不要扫 —— 否则
一轮消耗 10~15，很容易从 15 直接掉到 3。

为什么不用现成的 4 套字模
------------------------
顶栏「292/120」是**第 5 套字形**（大号白字 + 橙描边），与 mdigits（金底描边数字）、
digits（战力小字）、idigits、bdigits 都不同源（按高归一后正确数字只有 0.18~0.46）。

做法
----
1. 用 `stamina_entry`（左上闪电图标）定位，按基准尺度取右侧 ROI；
2. **只用饱和度通道**取白字掩膜（S<70）—— 扫荡面板会把背景压暗 ~0.26 倍亮度，
   但饱和度不变，所以面板里能直接读，**不用退出面板**（与 stamina.py 同理）；
3. 按列投影切字符（间隙 <= 2 列即断开），高度 >= 0.32*ROI_H 才算数字
   （未满上限时药丸左端有「4:36」恢复倒计时，字更小，按高度滤掉）；
4. 每块归一化到 20x24 画布，与 `templates/stamdigits/` 的 {0-9, slash} 字模匹配；
5. 以 '/' 为锚：左为当前体力、右为上限。**任一字符置信不足就返回 None**
   （调用方按「读不到」保守处理，绝不按猜出来的数值继续扫）。
6. **结构守卫**（2026-12-12）：「数字左侧紧贴着和数字一样高、却认不出的字形」→ None。
   否则首位会变成 '?' 后被锚定逻辑**静默丢掉**，`64/120` 读成 `4/120`（实跑剩 64
   就判「已低于 10」收工）。拒因记在 `LAST_REJECT` 里供调用方打日志。
   ⚠ 字块被**高度过滤器整块滤掉**时这里看不到（墨已经不在了）→ 那一类只能靠
   调用方的物理校验兜底（一轮最多掉 15 点），见 clear_stamina.read_stamina_check。

自检: uv run python wb/stamnum.py --selftest
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

REF_W, REF_H = 845, 1521        # 基准帧（与 stamina.py 同口径）
ENTRY_TH = 0.93                 # stamina_entry 命中阈值（实测 0.97）
ROI_X = (-6, 245)               # ROI 相对 entry 中心（基准尺度）
ROI_Y = (-26, 28)
MAX_S = 70                      # 白字饱和度上限（黄底 S≈200）
MIN_V = 45                      # 排除纯黑阴影（压暗后白字 V≈66）
GAP_COL = 2                     # 列投影 <= 此值视为字符间隙
MIN_SEG = 5                     # 段最小宽度
MIN_H_RATIO = 0.32              # 段高 / ROI 高（倒计时小字 ~0.27 → 滤掉）
CANVAS_W, CANVAS_H = 20, 24
MIN_SCORE = 0.72                # 单字最低置信
TPL_DIR = ROOT / "templates" / "stamdigits"

_TPL: list[tuple[str, np.ndarray]] | None = None
# 最近一次读被什么理由拒绝（None=没被拒）。调用方（clear_stamina）读不到时打日志用。
LAST_REJECT: str | None = None


def _load_tpl() -> list[tuple[str, np.ndarray]]:
    global _TPL
    if _TPL is not None:
        return _TPL
    out = []
    if TPL_DIR.is_dir():
        for f in sorted(TPL_DIR.glob("*.png")):
            img = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE)
            if img is None:
                continue
            label = f.stem.split("_")[0]
            label = "/" if label == "slash" else label
            out.append((label, img))
    _TPL = out
    return out


def roi_of(frame: np.ndarray, cx: float, cy: float) -> np.ndarray:
    h, w = frame.shape[:2]
    sx, sy = w / REF_W, h / REF_H
    x0, x1 = int(cx + ROI_X[0] * sx), int(cx + ROI_X[1] * sx)
    y0, y1 = int(cy + ROI_Y[0] * sy), int(cy + ROI_Y[1] * sy)
    x0, y0 = max(0, x0), max(0, y0)
    return frame[y0:min(h, y1), x0:min(w, x1)]


def mask_of(roi: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    S, V = hsv[..., 1].astype(np.int32), hsv[..., 2].astype(np.int32)
    m = ((S < MAX_S) & (V >= MIN_V)).astype(np.uint8) * 255
    m[:2, :] = 0
    m[-2:, :] = 0
    return m


def _segment_blocks(
        mask: np.ndarray,
) -> tuple[list[np.ndarray], list[int], list[tuple[int, int, int, int, int]]]:
    """按列投影切字符 → (blocks, xs, drops)。

    blocks: 归一前的字形块（从左到右）；
    xs:     每块的左边界（拆开后按切点换算，只用于「首字是不是漏了」的邻接判断，
            允许几像素误差）；
    drops:  被尺寸/面积过滤器丢掉的连通域 (x, y, w, h, area) —— 结构守卫要用。
            2026-12-12: 高度门限 `MIN_H_RATIO*H` 只有 ~1px 余量，滚动/抖动的瞬态帧
            会把首位整块滤掉，而**后半段仍然合法** → 「64/120」静默读成「4/120」。
    """
    H = mask.shape[0]
    if H == 0:
        return [], [], []
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    keep = np.zeros_like(mask)
    drops: list[tuple[int, int, int, int, int]] = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if h >= H * MIN_H_RATIO and 3 <= w <= 60 and area >= 20:
            keep[lab == i] = 255
        else:
            drops.append((x, y, w, h, area))
    cols = (keep > 0).sum(axis=0)
    segs, s = [], None
    for x, c in enumerate(cols):
        if c > GAP_COL and s is None:
            s = x
        elif c <= GAP_COL and s is not None:
            segs.append((s, x)); s = None
    if s is not None:
        segs.append((s, len(cols)))
    out: list[tuple[int, np.ndarray]] = []
    for x0, x1 in segs:
        if x1 - x0 < MIN_SEG:
            continue
        sub = keep[:, x0:x1]
        ys = np.where((sub > 0).any(axis=1))[0]
        if len(ys) == 0:
            continue
        block = sub[ys[0]:ys[-1] + 1, :]
        if block.shape[0] < H * MIN_H_RATIO:
            continue
        out.append((x0, block))
    parts = _split_wide(out)
    return [b for _, b in parts], [x for x, _ in parts], drops

def segments(mask: np.ndarray) -> list[np.ndarray]:
    """按列投影切字符，只保留够高、够宽、不过宽的块。"""
    return _segment_blocks(mask)[0]


def _trim(b: np.ndarray) -> np.ndarray:
    """去掉上下黑边（拆分后左半不再含斜杠的竖向延伸，必须重算高度）。"""
    ys = np.where((b > 0).any(axis=1))[0]
    return b[ys[0]:ys[-1] + 1, :] if len(ys) else b


def _split_wide(blocks: list[tuple[int, np.ndarray]], ratio: float = 1.55,
                med: float | None = None, depth: int = 0) -> list[tuple[int, np.ndarray]]:
    """把「两个字符粘在一起」的过宽块拆开（可递归：40/120 里 4|0 与 0|/ 会同时粘）。

    ⚠ 2026-12-06 实测: 「180/120」里 0 与 / 会粘成一块（宽 23，正常 13~14），
      导致整行读不出（斜杠被当成块内噪点）。按字符宽度中位数判断过宽，
      再在「0.75*字宽 ~ 块宽-0.6*字宽」区间找投影谷切开。
    ⚠ 2026-12-12 实测（cs_20261212-035120）: 「40/120」**同时**粘了两处 —— 4|0 的谷
      只有 3 个像素（GAP_COL=2 断不开），0|/ 的谷也浅。旧版只切一刀、且切点区间
      被右偏到 55% 之后（为了不把 0 切成两半），4|0 那种靠左的谷永远找不到 →
      整行 None → clear_stamina 直接「读不到顶部体力数值」code=1。
      → ① 先按右偏区间找谷（斜杠粘连的老场景）；
        ② 不行再在全块范围找最低谷（数字粘连，谷可能靠左）；
        ③ 切出来的两半**递归**再切（一处粘连常常不是唯一一处）。
    """
    if not blocks:
        return blocks
    if med is None:
        med = float(np.median([b.shape[1] for _, b in blocks]))
    out: list[tuple[int, np.ndarray]] = []
    for x, b in blocks:
        w = b.shape[1]
        parts = _cut_block(b, med, x) if (w > med * ratio and w >= 16) else None
        if parts is None:
            out.append((x, b))
        elif depth < 3:
            out.extend(_split_wide(parts, ratio, med, depth + 1))
        else:
            out.extend(parts)
    return out


def _cut_block(b: np.ndarray, med: float, x: int = 0) -> list[tuple[int, np.ndarray]] | None:
    """在一块过宽的字形里找一个「投影谷」当切点；切不动返回 None。

    ⚠ 2026-12-12 实测（cs_20261212-035120「40/120」整行读不出 → clear_stamina code=1）:
      旧版只切一刀、且把切点区间右偏到 55% 之后（2026-12-06 为了不把 0 切两半）——
      但「40/」是**两处**粘连: 0|/ 的谷在 30 列、4|0 的谷在 13 列，右偏区间只看得见
      30 那一处，切完剩个 30 宽的「40」没人管 → 整行 None。
      → 改成: 全块范围找**最低谷**（并列时取最右，0 内壁与 0|/ 交界一样深时切交界），
        切完的两半**递归**再切（见 _split_wide）。切点在间隙里，不靠识别分数兜底，
        避免把单个数字切成两半后拼出一个能过阈值的假数字。
    """
    cols = (b > 0).sum(axis=0)
    w = len(cols)
    if w < 2 * MIN_SEG:
        return None
    inner = cols[MIN_SEG:w - MIN_SEG]
    if len(inner) == 0:
        return None
    low = int(inner.min())
    if low > max(3.0, med * 0.45):
        return None
    tied = np.where(inner == low)[0]
    idx = MIN_SEG + int(tied[-1])          # 并列 → 取最右（0 内壁 vs 0|/ 交界）
    return _mk(b, idx, med, x)


def _trim_h(b: np.ndarray, ret_dx: bool = False):
    """去掉左右空列（切点落在字符间隙里时会带进 2~3 列空白，宽度一虚高就认不准）。

    ret_dx=True 时同时返回被裁掉的左侧列数 —— 拆块后要换算回 ROI 里的绝对 x。
    """
    xs = np.where((b > 0).any(axis=0))[0]
    if not len(xs):
        return (0, b) if ret_dx else b
    out = b[:, xs[0]:xs[-1] + 1]
    return (int(xs[0]), out) if ret_dx else out


def _mk(b: np.ndarray, idx: int, med: float,
        x: int = 0) -> list[tuple[int, np.ndarray]] | None:
    """按 idx 切，切歪了（某半明显不是单个字符）返回 None。"""
    dxl, left = _trim_h(_trim(b[:, :idx]), ret_dx=True)
    dxr, right = _trim_h(_trim(b[:, idx:]), ret_dx=True)
    if left.shape[1] < MIN_SEG or right.shape[1] < MIN_SEG:
        return None
    # 只挡住「切得离谱」的情况；宽的那半交给递归继续切（40/ = 40 + / = 4 + 0 + /）
    if left.shape[1] > med * 2.6 or right.shape[1] > med * 2.6:
        return None
    return [(x + dxl, left), (x + idx + dxr, right)]


def norm(block: np.ndarray) -> np.ndarray:
    h, w = block.shape
    nh = CANVAS_H - 2
    nw = max(1, int(round(w * nh / h)))
    nw = min(nw, CANVAS_W - 2)
    r = cv2.resize(block, (nw, nh), interpolation=cv2.INTER_AREA)
    canvas = np.zeros((CANVAS_H, CANVAS_W), np.uint8)
    x0 = (CANVAS_W - nw) // 2
    canvas[1:1 + nh, x0:x0 + nw] = r
    return canvas


def classify(block: np.ndarray) -> tuple[str, float]:
    """单块 → (字符, 置信)。"""
    cand = norm(block)
    best, bscore = "", 0.0
    for label, tpl in _load_tpl():
        if tpl.shape != cand.shape:
            continue
        score = float(cv2.matchTemplate(cand, tpl, cv2.TM_CCOEFF_NORMED)[0][0])
        if score > bscore:
            best, bscore = label, score
    return best, bscore


def read_frame(frame: np.ndarray, cx: float, cy: float,
               *, min_score: float = MIN_SCORE, guard: bool = True) -> dict | None:
    """从一帧读体力。返回 {'cur','cap','raw','scores'}；认不出返回 None。

    guard=True: 开「首位数字泄漏」结构守卫（见下面的 VETO 段）。guard=False 只给
    自检做负向对照用 —— 对比「开/关守卫」两种结果证明确实是守卫救下了误读。
    """
    global LAST_REJECT
    LAST_REJECT = None
    roi = roi_of(frame, cx, cy)
    if roi.size == 0:
        return None
    blocks, xs, _drops = _segment_blocks(mask_of(roi))
    if not blocks:
        return None
    chars, scores = [], []
    for b in blocks:
        ch, sc = classify(b)
        chars.append(ch)
        scores.append(sc)
    for i, (ch, sc) in enumerate(zip(chars, scores, strict=False)):
        if not ((ch.isdigit() or ch == "/") and sc >= min_score):
            # 只考虑「一段连续的高置信数字 + 斜杠」, 其余算噪声
            chars[i] = "?"
    raw = "".join(chars)
    # 以最后一个 '/' 为锚: 左 cur, 右 cap
    idx = raw.rfind("/")
    if idx <= 0:
        return None
    left, right = raw[:idx], raw[idx + 1:]
    # 左右都必须是纯数字（噪声 '?' 会停在边界）
    li = len(left)
    while li > 0 and left[li - 1].isdigit():
        li -= 1
    cur_s = left[li:]
    ri = 0
    while ri < len(right) and right[ri].isdigit():
        ri += 1
    cap_s = right[:ri]
    if not cur_s or not cap_s or len(cur_s) > 4 or len(cap_s) > 3:
        return None
    cur_sc = min(scores[li:idx])
    cap_sc = min(scores[idx + 1:idx + 1 + ri]) if ri else 0.0
    if cur_sc < min_score or cap_sc < min_score:
        return None
    # ---- VETO: 首位数字被认成 '?' 却当成噪声丢掉了吗？（2026-12-12 实跑事故）----
    # 第 11 轮后画面是 64/120，却读回 4/120：首位变成 '?'（笔画滚动/形变）后被
    # `rfind('/')` 的锚定逻辑**静默截掉** —— 后半段完全合法，一次 60 点的跳变就被
    # 当成真的 → clear_stamina 判「已低于 10」提前收工（实跑剩 64 就停）。
    # 所以「数字紧贴着和数字一样高、却认不出的字形」一律拒绝，交给调用方重读。
    #   · 未满上限时左侧有「4:36」倒计时小字，比数字矮 ~20%（14/18）且与数字隔 ~14px，
    #     两道条件都拦不在它身上（11 张真帧零误伤，见 stamnum_selftest）。
    #   · 注意：字块被「高度过滤器」整块丢掉的情况这里看不到（墨那块已经不在了），
    #     只能靠调用方的物理校验（一轮最多掉 15 点）兜底 —— 见 clear_stamina。
    if guard:
        hd = float(np.median([blocks[j].shape[0] for j in range(li, idx)]))
        if li >= 1 and chars[li - 1] == "?" \
                and blocks[li - 1].shape[0] >= hd * 0.85 \
                and xs[li - 1] + blocks[li - 1].shape[1] >= xs[li] - 4:
            LAST_REJECT = f"数字左侧紧贴认不出的字形（raw={raw!r}）"
            return None
    return {"cur": int(cur_s), "cap": int(cap_s), "raw": raw,
            "scores": scores}


def read(sc, frame=None, *, min_score: float = MIN_SCORE) -> dict | None:
    """从 Screen 读体力（面板态也可，压暗免疫）。"""
    hit = sc.find("stamina_entry", ENTRY_TH)
    if hit is None:
        return None
    img = frame if frame is not None else sc.grab()
    return read_frame(img, hit[0], hit[1], min_score=min_score)


def _selftest() -> int:
    """真值夹具: 5 帧不同体力 + 面板压暗帧。"""
    cases = [
        ("_cs_pill_over.png", 145, 120),
        ("_cs_pill_ok.png", 75, 120),
        ("_fs_home_after_ad.png", 14, 120),
        ("_bossmode_flash_dialog_pegasus.png", 235, 120),
        ("_guildboss_tries_exhausted.png", 79, 120),
        ("_cs_panel.png", 165, 120),          # 扫荡面板压暗态（压暗免疫）
        ("_cs_stam210.png", 210, 120),        # 0 与 / 粘连 → 拆分
        ("_cs_stam195.png", 195, 120),
        ("_cs_stam180.png", 180, 120),        # 8 字形
        ("_cs_stam165.png", 165, 120),        # 6 字形
        ("_cs_stam40.png", 40, 120),          # 2026-12-12: 4|0 与 0|/ **同时**粘连
        ("_cs_stam66.png", 66, 120),          # 2026-12-12: 第二个 6 只 0.7175(宽度 15)
        ("_cs_stam18.png", 18, 120),          # 2026-12-14: 8 只有 0.7120 → 补 8_v2
                                             #   → 靠 6_v2 才读得出, 否则整行 None
    ]
    # ⚠ 2026-12-12: 这几个文件名与**实跑留证**同名（shot 标签 `panel` /
    #   `flash_dialog_pegasus`），跑一次真机就会把 shots/ 里的那份覆盖掉 ——
    #   自检于是拿着一张全新画面去比旧期望值（实测读到 123/278，被当成识别退化）。
    #   → 先在 fixtures/（入库的稳定副本）里找，找不到才回退 shots/。
    ok = 0
    for name, cur, cap in cases:
        p = ROOT / "fixtures" / name
        if not p.exists():
            p = ROOT / "shots" / name
        if not p.exists():
            print(f"[SKIP] {name} 缺帧")
            continue
        img = cv2.imread(str(p))
        from wb.bot import find_on_frame
        hit = find_on_frame(img, "stamina_entry", 0.90)
        if hit is None:
            print(f"[FAIL] {name} 找不到体力入口")
            continue
        got = read_frame(img, hit[0], hit[1])
        if got is None:
            print(f"[FAIL] {name} 读不出（期望 {cur}/{cap}）")
            continue
        good = got["cur"] == cur and got["cap"] == cap
        ok += int(good)
        print(f"[{'ok  ' if good else 'FAIL'}] {name} → {got['raw']} "
              f"({got['cur']}/{got['cap']}) 期望 {cur}/{cap}")
    print(f"=== {ok}/{len(cases)} 通过")
    return 0 if ok == len(cases) else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_selftest())
    raise SystemExit("用法: python wb/stamnum.py --selftest")
