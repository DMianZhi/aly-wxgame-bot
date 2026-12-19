#!/usr/bin/env python
"""用例: 冒烟测试 —— 配置 / 合成模板匹配 / 窗口枚举 / 拟人点击 dry-run / 注册表一致性 / 全脚本可导入。

不真实点击屏幕，不需要游戏在运行。任一项失败即 exit 1。
用法: uv run python tools/selftest/smoke.py
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb.console import force_utf8  # noqa: E402

# ⚠ 2026-12-19: 必须在任何 print 之前 —— CI windows runner 控制台是 cp1252,
#   中文输出会抛 UnicodeEncodeError, 九项检查全在打印那一行挂掉(见 wb/console.py)。
force_utf8()


def check_config(errors: list[str]) -> None:
    try:
        from wb.cfg import CONF

        assert 0 < CONF.threshold < 1
        assert CONF.jitter_px >= 0
        assert CONF.delay_min <= CONF.delay_max
        print(f"[ok] 配置: threshold={CONF.threshold} jitter={CONF.jitter_px}px "
              f"delay=({CONF.delay_min}~{CONF.delay_max}s)")
    except Exception as e:  # noqa: BLE001
        errors.append(f"config: {e}")


def check_match(errors: list[str]) -> None:
    """合成模板匹配: 大图里截一块，应精确命中。"""
    try:
        import numpy as np

        from wb.bot import match_template

        rng = np.random.default_rng(7)
        screen = rng.integers(0, 255, (900, 1600, 3), dtype=np.uint8)
        tpl = screen[300:360, 700:790].copy()
        hit = match_template(screen, tpl, 0.86)
        assert hit is not None, "合成模板应命中"
        cx, cy, score = hit
        assert abs(cx - 745) <= 1 and abs(cy - 330) <= 1, f"中心偏差: ({cx},{cy})"
        assert score > 0.99
        print(f"[ok] 模板匹配: 中心=({cx},{cy}) score={score:.4f}")
    except Exception as e:  # noqa: BLE001
        errors.append(f"match: {e}")


def check_window(errors: list[str]) -> None:
    """窗口枚举: 不存在的进程必须返回 None。"""
    try:
        from wb.bot import find_game_window

        assert find_game_window("不存在的窗口标题XYZ", "NoSuchProc.exe") is None
        print("[ok] 窗口枚举: 无命中时正确返回 None")
    except Exception as e:  # noqa: BLE001
        errors.append(f"window: {e}")


def check_fast_miss(errors: list[str]) -> None:
    """「缺席快判」不许误杀真命中（2026-10-25 friend_stamina 好友页判层翻车的根因）。

    复现几何: 窗口 809x1516 + 原像素贴的 `fr_counter`（底部「今日获赠体力次数」长细文本）。
      首选拉伸候选 (845,1521) 只有 ~0.56（< 快判线 0.60）→ 旧实现直接 return None，
      可原生候选 (809,1516) 是 1.000 → 整页认不出，用例零点击中止。
    细字形对 4% 拉伸极敏感，而"真缺席"的模板在原生候选上也只有 0.35~0.45 ——
    所以快判后**必须再验一次原生候选**再看缺席。
    """
    try:
        import cv2
        import numpy as np

        from wb import bot
        from wb.cfg import TEMPLATE_PATH

        tpl = cv2.imread(str(TEMPLATE_PATH("fr_counter")))
        assert tpl is not None, "缺模板 fr_counter.png"
        rng = np.random.default_rng(7)
        img = (16 + rng.integers(0, 7, (1516, 809, 3))).astype(np.uint8)
        h, w = tpl.shape[:2]
        img[1300:1300 + h, 300:300 + w] = tpl          # 原像素贴 → 只有原生候选能满分
        hit = bot.find_on_frame(img, "fr_counter", 0.86)
        assert hit is not None, "原生候选上的真命中被快判误杀（0.56 < 快判线 0.60 的老坑）"
        assert abs(hit[0] - (300 + w // 2)) <= 2 and abs(hit[1] - (1300 + h // 2)) <= 2, \
            f"命中位置不符: {hit}"
        # 缺席仍要快（不能为了救回来就把快判废掉）: 换一个不存在的名字不应命中
        assert bot.find_on_frame(img, "fr_gift_title", 0.90) is None
        print(f"[ok] 缺席快判: 原生候选救回真命中 ({hit[0]},{hit[1]}) score={hit[2]:.3f}")
    except Exception as e:  # noqa: BLE001
        errors.append(f"fast-miss: {e}")


def check_click(errors: list[str]) -> None:
    try:
        from wb.bot import WinRect, click_xy

        click_xy(400, 300, 6, (0.0, 0.0), WinRect(x=0, y=0, w=800, h=600), dry_run=True)
        print("[ok] dry-run 点击路径无异常")
    except Exception as e:  # noqa: BLE001
        errors.append(f"act: {e}")


def check_registry(errors: list[str]) -> None:
    """注册表 ↔ 文件系统 双向一致（新增用例忘登记会被这里抓住）。"""
    try:
        from wb import kit, registry as R

        assert not R.missing_files(), f"注册了但文件不在: {R.missing_files()}"
        assert not R.unregistered(), f"有脚本但没登记(去 wb/registry.py 补一行): {R.unregistered()}"
        assert callable(kit.run_case) and R.render_table(R.DAILY) and R.render_structure()
        print(f"[ok] 注册表一致 {len(R.ALL)} 个脚本（用例 {len(R.CASES)} / 裁剪 "
              f"{len(R.CROPS)} / 测试 {len(R.SELFTESTS)} / 维护 {len(R.MAINT_TOOLS)}）")
    except Exception as e:  # noqa: BLE001
        errors.append(f"registry: {e}")


def check_import_all(errors: list[str]) -> None:
    """每个登记脚本都能被导入 —— 挪目录/改引导/漏依赖会被这里一次性抓住。"""
    try:
        from wb import registry as R

        bad = []
        for e in R.ALL:
            if e.name == "smoke":        # 别递归自己
                continue
            try:
                importlib.import_module(e.repo[:-3].replace("/", "."))
            except Exception as ex:  # noqa: BLE001
                bad.append(f"{e.repo}: {type(ex).__name__}: {ex}")
        assert not bad, f"导入失败: {bad}"
        print(f"[ok] 全部 {len(R.ALL) - 1} 个脚本可导入（跳过正在运行的 smoke 自身）")
    except Exception as e:  # noqa: BLE001
        errors.append(f"import: {e}")


def check_doc_counts(errors: list[str]) -> None:
    """注册表 docstring 里的手写计数必须与实际条目数一致。

    这类漂移真发生过(一次写 10、实际 12)，而且不报错 —— 只有人对一眼才发现。
    真值一律来自 registry.counts()，手写的那行只当「人话」。
    """
    try:
        import re

        from wb import registry as R

        got = R.counts()
        text = R.__doc__ or ""
        wrote = {m.group(1): int(m.group(2))
                 for m in re.finditer(r"^\s+(daily|crop|selftest|maint)\s+(\d+)\s+个",
                                      text, re.M)}
        assert wrote, "docstring 里没找到分组计数行（格式改了？）"
        bad = [f"{g}: docstring 写 {wrote.get(g)} / 实际 {n}" for g, n in got.items()
               if wrote.get(g) != n]
        assert not bad, f"docstring 计数漂移 → {bad}"
        print("[ok] docstring 计数与注册表一致（" +
              " / ".join(f"{g} {n}" for g, n in got.items()) + "）")
    except Exception as e:  # noqa: BLE001
        errors.append(f"doc-count: {e}")



def check_lint(errors: list[str]) -> None:
    """静态检查基线（pyproject [tool.ruff]）—— 规则在 pyproject 里，这里只跑一遍。

    2026-12-08 整理时固化：只收「会真出错」的规则（F/未使用/B023/RUF012/PLE），
    刻意不启用 S110(except-pass)、BLE001(宽捕获) —— 界面探针大量依赖这种写法。
    找不到 ruff（既无 PATH 上的 ruff，也没有 uvx）时 SKIP，不阻塞冒烟。
    """
    import shutil
    import subprocess

    cmd = None
    if shutil.which("ruff"):
        cmd = ["ruff", "check", ".", "--quiet"]
    elif shutil.which("uvx"):
        cmd = ["uvx", "ruff", "check", ".", "--quiet"]
    if cmd is None:
        print("[skip] 静态检查：本机无 ruff / uvx")
        return
    try:
        r = subprocess.run(cmd, cwd=str(Path(__file__).resolve().parents[2]), capture_output=True, text=True,
                           encoding="utf-8", timeout=180)
        assert r.returncode == 0, (r.stdout or r.stderr).strip()[-800:]
        print("[ok] 静态检查：ruff 基线 0 问题")
    except Exception as e:
        errors.append(f"lint: {e}")

def main() -> int:
    errors: list[str] = []
    for fn in (check_config, check_match, check_window, check_fast_miss, check_click, check_registry,
               check_doc_counts, check_import_all, check_lint):
        fn(errors)
    if errors:
        print("FAIL:", *errors, sep="\n  - ")
        return 1
    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
