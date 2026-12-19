"""控制台编码兜底：让中文输出在任何 locale 下都打得出。

⚠ 2026-12-19 CI 全红真因: GitHub Actions 的 windows-latest runner 控制台编码是
  **cp1252**, 而本项目所有输出都是中文。`print("[ok] 配置: ...")` 本身就会抛
  UnicodeEncodeError —— 于是 smoke 的九项检查**每一项都在打印那一行时挂掉**,
  报错还全是「'charmap' codec can't encode characters in position 5-6」这种, 与
  被检内容毫无关系(历史 run #1 / #2 同样失败, 与业务改动无关)。
  本地因为终端是 UTF-8 永远复现不了: 用 `PYTHONIOENCODING=cp1252` 才复现。

为什么不用 CI 里加 `PYTHONIOENCODING=utf-8`: 那只能救 CI, 救不了用户/其它 runner
上同样的 locale。脚本自己保证输出编码, 在哪儿跑都一致。
"""
from __future__ import annotations

import sys

def force_utf8() -> None:
    """把 stdout/stderr 切到 UTF-8, 编码不了时用 `?` 代替而不是抛异常。"""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if reconf is None:          # 被重定向到非 TextIOWrapper(如某些测试桩) → 不动
            continue
        try:
            reconf(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001  编码兜底不该反过来把脚本搞挂
            pass
