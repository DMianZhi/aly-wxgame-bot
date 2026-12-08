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


def segments(mask: np.ndarray) -> list[np.ndarray]:
    """按列投影切字符，只保留够高、够宽、不过宽的块。"""
    H = mask.shape[0]
    if H == 0:
        return []
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    keep = np.zeros_like(mask)
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if h >= H * MIN_H_RATIO and 3 <= w <= 60 and area >= 20:
            keep[lab == i] = 255
    cols = (keep > 0).sum(axis=0)
    segs, s = [], None
    for x, c in enumerate(cols):
        if c > GAP_COL and s is None:
            s = x
        elif c <= GAP_COL and s is not None:
            segs.append((s, x)); s = None
    if s is not None:
        segs.append((s, len(cols)))
    out = []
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
        out.append(block)
    return _split_wide(out)


def _trim(b: np.ndarray) -> np.ndarray:
    """去掉上下黑边（拆分后左半不再含斜杠的竖向延伸，必须重算高度）。"""
    ys = np.where((b > 0).any(axis=1))[0]
    return b[ys[0]:ys[-1] + 1, :] if len(ys) else b


def _split_wide(blocks: list[np.ndarray], ratio: float = 1.55) -> list[np.ndarray]:
    """把「两个字符粘在一起」的过宽块拆开。

    ⚠ 2026-12-06 实测: 「180/120」里 0 与 / 会粘成一块（宽 23，正常 13~14），
      导致整行读不出（斜杠被当成块内噪点）。按字符宽度中位数判断过宽，
      再在「0.75*字宽 ~ 块宽-0.6*字宽」区间找投影谷切开。
    """
    if not blocks:
        return blocks
    widths = [b.shape[1] for b in blocks]
    med = float(np.median(widths))
    out: list[np.ndarray] = []
    for b in blocks:
        w = b.shape[1]
        if w <= med * ratio or w < 16:
            out.append(b)
            continue
        cols = (b > 0).sum(axis=0)
        # ⚠ 2026-12-06 实测: 「0/」粘连块里 0 内部的投影谷(值3)与 0|/ 交界的谷(值3)一样深,
        #   从左边找最小值会切在 0 中间 → 把 0 切成两半。粘连块几乎都是「数字 + 斜杠」,
        #   斜杠在右侧 → 切点区间压到靠右（>=55% 块宽、右侧留 0.45 字宽）。
        lo = max(int(med * 0.75), int(w * 0.55))
        hi = max(lo + 1, w - int(med * 0.45))
        seg = cols[lo:hi]
        if len(seg) == 0:
            out.append(b)
            continue
        idx = lo + int(np.argmin(seg))
        if cols[idx] <= max(2.0, med * 0.5):
            left, right = _trim(b[:, :idx]), _trim(b[:, idx:])
            if left.shape[1] >= MIN_SEG and right.shape[1] >= MIN_SEG:
                out.extend([left, right])
                continue
        out.append(b)
    return out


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
               *, min_score: float = MIN_SCORE) -> dict | None:
    """从一帧读体力。返回 {'cur','cap','raw','scores'}；认不出返回 None。"""
    roi = roi_of(frame, cx, cy)
    if roi.size == 0:
        return None
    blocks = segments(mask_of(roi))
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
    ]
    shots = ROOT / "shots"
    ok = 0
    for name, cur, cap in cases:
        p = shots / name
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
