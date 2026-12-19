#!/usr/bin/env python
"""文档生成: 把 wb/registry.py 的清单写进 README / docs 的标记区。

动机: 用例清单以前是手抄的 —— 新增一个用例要同时改脚本、smoke 的 CASES、README 表格，
三处漏一处就漂移。现在清单只在 `wb/registry.py` 定义一次，文档由本脚本从标记区生成：

    README.md             <!-- BEGIN:OVERVIEW  --> 概览表(组/数量/说明, 点击进 docs/cases.md)
    docs/cases.md         <!-- BEGIN:CASES     --> 完整清单(每组一张表: 用途/脚本/额度/开关/要点)
    docs/architecture.md  <!-- BEGIN:STRUCTURE --> 目录结构代码块(含动态计数)

用法:
    uv run python tools/maint/docs.py           # 生成/更新全部标记区
    uv run python tools/maint/docs.py --check   # 只校验是否已同步(不同步 exit 1, 收尾自检用)

⚠ 标记区内的内容会被整块重写, 手改必丢; 要改清单请改 `wb/registry.py`。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from wb.console import force_utf8  # noqa: E402

# ⚠ 2026-12-19: CI windows runner 控制台是 cp1252, 中文输出会抛 UnicodeEncodeError
#   (见 wb/console.py)。--check 的差异信息全是中文, 必须先兜住编码。
force_utf8()

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from wb import registry as R  # noqa: E402

README = ROOT / "README.md"
DOCS = ROOT / "docs"
BANNER = "<!-- 以下清单由 tools/maint/docs.py 自动生成，请勿手改；改清单请改 wb/registry.py -->"

# 每组一句话说明(概览表用) —— 组名本身在 wb/registry.py 里
GROUP_DESC = {
    R.DAILY: "每天要跑的任务，一条命令跑完一个页面的全部领取/战斗",
    R.CROP: "按页面重裁模板图并自检区分度（改坐标后跑一次即可整页重裁）",
    R.SELFTEST: "离线回放真帧，**零消耗**验证每条分支（不碰游戏窗口）",
    R.MAINT: "探针 / 采集 / 构建类一次性工具",
}


def render_overview() -> str:
    """README 的「用例一览」: 紧凑表 + 指向 docs/cases.md。"""
    rows = [
        "| 分组 | 数量 | 目录 | 说明 |",
        "|---|---|---|---|",
    ]
    for g in (R.DAILY, R.CROP, R.SELFTEST, R.MAINT):
        n = len(R.by_group(g))
        rows.append(f"| **{R.GROUP_TITLE[g]}** | {n} | `tools/{R.GROUP_DIR[g]}/` | {GROUP_DESC[g]} |")
    tpl = len(list((ROOT / "templates").glob("*.png")))
    rows += ["", f"另有 **{tpl} 张**模板图（`templates/`）与自检真帧库（`fixtures/`）。"]
    return "\n".join(rows)


def render_cases() -> str:
    parts = [
        BANNER,
        "",
        "> 本页由 `tools/maint/docs.py` 从 `wb/registry.py` 生成，**不要手改**；",
        "> 各用例的踩坑笔记见 [case-notes.md](case-notes.md)。",
        "",
    ]
    for g in (R.DAILY, R.CROP, R.SELFTEST, R.MAINT):
        parts += [R.render_table(g), ""]
    return "\n".join(parts).rstrip()


def render_structure() -> str:
    return "\n".join([
        "<!-- 目录结构由 tools/maint/docs.py 生成 -->",
        "",
        R.render_structure(),
    ])


# (文件, 标记名, 渲染函数)
TARGETS = [
    (README, "OVERVIEW", render_overview),
    (DOCS / "cases.md", "CASES", render_cases),
    (DOCS / "architecture.md", "STRUCTURE", render_structure),
]


def apply_section(text: str, tag: str, body: str) -> tuple[str, bool]:
    begin, end = f"<!-- BEGIN:{tag} -->", f"<!-- END:{tag} -->"
    if begin not in text or end not in text:
        raise SystemExit(f"找不到标记 {begin} / {end}（文件被改名或标记被删？）")
    head, rest = text.split(begin, 1)
    _, tail = rest.split(end, 1)
    new = f"{head}{begin}\n{body}\n{end}{tail}"
    return new, new != text


def main() -> int:
    check = "--check" in sys.argv[1:]
    stale = []
    for path, tag, render in TARGETS:
        if not path.is_file():
            raise SystemExit(f"缺文档: {path.relative_to(ROOT)}（先建好带 {tag} 标记的文件）")
        text = path.read_text(encoding="utf-8")
        new, changed = apply_section(text, tag, render())
        if changed:
            stale.append(str(path.relative_to(ROOT)))
            if not check:
                path.write_text(new, encoding="utf-8")
    if check:
        if stale:
            print(f"文档与注册表不同步: {', '.join(stale)} → 跑一次: uv run python tools/maint/docs.py")
            return 1
        print("[ok] README/docs 清单与 wb/registry.py 一致")
        return 0
    print(f"[ok] 文档已更新（用例 {len(R.CASES)} / 裁剪 {len(R.CROPS)} / 测试 "
          f"{len(R.SELFTESTS)} / 维护 {len(R.MAINT_TOOLS)}）"
          + (f" 改动: {', '.join(stale)}" if stale else "（无变化）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
