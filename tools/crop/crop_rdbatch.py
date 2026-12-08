"""裁「批量复制」链路三件套模板（小程序兑换码页）。

    uv run python tools/crop/crop_rdbatch.py

产出:
    templates/rd_tool_batch.png   底部工具栏「批量复制」文字（点它开弹窗）
    templates/rd_batch_title.png  弹窗标题「批量复制」（判「弹窗真的开了」）
    templates/rd_copy_btn.png     蓝钮「复制所选内容」（点它写剪贴板）

源帧（小程序客户区 731x1369，小程序单屏）:
    shots/_rd_list_731.png        兑换码列表页
    shots/_rd_batch_popup_731.png 批量复制弹窗已打开

⚠ 事故背景（rd_20261205-140233.log / rd_20261204-090946.log）: 取码全程用死坐标 +
   固定 0.8s 等待 —— 弹窗没渲染完点「复制所选内容」会打在遮罩上把弹窗关掉，剪贴板永远
   是哨兵，日志只能含糊地报「批量复制点击未生效」；工具栏按钮旧坐标 (268,1330) 还压在
   「批量复制」字形右/下边缘（字形 x196..294 / y1308..1331），窗口高度抖一点就点空。
   本脚本裁模板，用例侧改成「模板定位 + 判弹窗 + 重试」。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from wb import bot  # noqa: E402

REF = (845, 1521)                     # 模板基准客户区（templates/*.png 都在这个尺度裁）
LIST_SRC = ROOT / "shots" / "_rd_list_731.png"
POP_SRC = ROOT / "shots" / "_rd_batch_popup_731.png"


def _ref(p: Path) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    return cv2.resize(img, REF, interpolation=cv2.INTER_LINEAR)


def _word_runs(strip_gray: np.ndarray, gap: int = 22, min_w: int = 40) -> list[tuple[int, int]]:
    """把一行文字按暗像素列聚成「词」区间（字形间距小、词间距大）。"""
    cols = (strip_gray < 120).astype(np.uint8).sum(axis=0)
    runs, s = [], None
    for x, v in enumerate(cols):
        if v > 0 and s is None:
            s = x
        elif v == 0 and s is not None:
            runs.append((s, x))
            s = None
    if s is not None:
        runs.append((s, len(cols)))
    words, cur = [], list(runs[0])
    for a, b in runs[1:]:
        if a - cur[1] <= gap:
            cur[1] = b
        else:
            words.append(tuple(cur))
            cur = [a, b]
    words.append(tuple(cur))
    return [w for w in words if w[1] - w[0] >= min_w]


def main() -> int:
    for p in (LIST_SRC, POP_SRC):
        if not p.exists():
            print(f"[SKIP] 缺源帧 {p}")
            return 0
    lst, pop = _ref(LIST_SRC), _ref(POP_SRC)
    h = lst.shape[0]

    # ① 工具栏「批量复制」：底部 75px 白条内第 2 个词（第 1 个是「提醒管理」）
    strip = cv2.cvtColor(lst[h - 75:h, :], cv2.COLOR_BGR2GRAY)
    words = _word_runs(strip)
    print("工具栏词区间:", words)
    if len(words) < 2:
        print("[FAIL] 底部工具栏没切出 2 个词，看看源帧是否换了版")
        return 1
    a, b = words[1]
    ys = np.where((strip[:, a:b] < 120).sum(axis=1) > 0)[0]
    box_tool = (a - 10, h - 75 + ys.min() - 10, b + 10, h - 75 + ys.max() + 10)

    # ② 弹窗标题「批量复制」：弹窗上部 y400..500 的暗像素外框
    gray_p = cv2.cvtColor(pop, cv2.COLOR_BGR2GRAY)
    ys, xs = np.where((gray_p[400:500, 200:640] < 100))
    ty0, ty1, tx0, tx1 = ys.min() + 400, ys.max() + 400, xs.min() + 200, xs.max() + 200
    box_title = (tx0 - 14, ty0 - 14, tx1 + 14, ty1 + 14)

    # ③ 蓝钮「复制所选内容」：y700..950 的蓝色连通块，左右各让 110px 避开背景蓝
    bl = pop[:, :, 0].astype(int), pop[:, :, 1].astype(int), pop[:, :, 2].astype(int)
    mask = ((bl[0] > 150) & (bl[0] - bl[2] > 60) & (bl[0] - bl[1] > 40)).astype(np.uint8)
    mask[:700, :] = 0
    mask[950:, :] = 0
    ys, xs = np.where(mask)
    box_btn = (xs.min() + 110, ys.min() + 4, xs.max() - 110, ys.max() - 4)

    # (模板名, 裁剪源, 裁剪框, 正验帧, 反验帧)
    # ⚠ 方向别搞反：工具栏「批量复制」只在**列表页**命中（弹窗打开后被遮罩压暗，分数只剩 ~0.58）；
    #   弹窗标题/蓝钮只在**弹窗帧**命中。
    jobs = [("rd_tool_batch", lst, box_tool, lst, pop),
            ("rd_batch_title", pop, box_title, pop, lst),
            ("rd_copy_btn", pop, box_btn, pop, lst)]
    ok_all = True
    for name, img, (x0, y0, x1, y1), pos_img, neg_img in jobs:
        tpl = img[y0:y1, x0:x1]
        dst = ROOT / "templates" / f"{name}.png"
        cv2.imwrite(str(dst), tpl)
        # 正验：该出现的帧里必须高分命中；反验：另一帧里不得误命中
        hit = bot.match_adaptive(pos_img, tpl, 0.5)
        off = bot.match_adaptive(neg_img, tpl, 0.5)
        ok = hit is not None and hit[2] >= 0.95 and (off is None or off[2] < 0.80)
        ok_all &= ok
        print(f"[{'ok  ' if ok else '!!  '}] {name} {tpl.shape[1]}x{tpl.shape[0]} "
              f"正验命中={hit[2] if hit else None} 反验={off[2] if off else None} "
              f"box={box_before(tpl, img)}")
        print(f"OUTPUT={dst.resolve()}")
    print("结论:", "PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


def box_before(tpl: np.ndarray, img: np.ndarray) -> tuple[int, int]:
    """模板在 img 中的左上角（仅用于日志核对裁剪位置）。"""
    r = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    _, _, _, loc = cv2.minMaxLoc(r)
    return loc


if __name__ == "__main__":
    raise SystemExit(main())
