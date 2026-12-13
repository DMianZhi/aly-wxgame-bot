#!/usr/bin/env python
"""离线自检: wbtui（交互外壳）—— 零消耗，不碰游戏窗口，也不开真终端。

两层分别验证:
    渲染层 view.* 是纯函数 → 用 Console(record=True) 导出文本做快照断言，**不需要 TTY**；
    运行层 run.run_console 起一个**假用例子进程**（打印 stderr 日志 + stdout JSON），
    验证「实时收日志 + 解析结果 + 拿退出码」这条真实链路。

覆盖:
    ① 用例表列出注册表全部每日用例（数目 = registry.CASES，标题逐条在场）
    ② 结果面板：成功态(✓/code/留证/节点) 与 失败态(✗/error)，无结果时降级为退出码
    ③ 日志面板只保留尾部 N 行（长用例不会把屏幕撑爆）
    ④ stdout 解析容错：有噪声也取到那行 JSON；纯噪声 → None
    ⑤ 端到端：run_console 跑假用例 → 实时日志非空、结果 dict 完整、退出码 0
    ⑥~⑩ 多选渲染 / 汇总面板 / 批量顺序执行 / 渲染层炸了不带走 TUI / TUI 自证
    ⑪ 插队: 预写一条 wb/nextup.py 请求（把 registry.entry 换成假脚本）
       → 执行顺序 A → 无尽模式-世界竞赛 → B，且请求被消费（2026-12-13）

用法:
    uv run python tools/selftest/wbtui_selftest.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from rich.console import Console  # noqa: E402

from wb import nextup, registry, selftest_kit as st  # noqa: E402
from wbtui import forensics  # noqa: E402
from wbtui import run as wrun  # noqa: E402
from wbtui import view  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

# 假用例：往 stderr 喷日志、往 stdout 喷一行 JSON —— 模拟 kit.run_case 的管道行为
FAKE_CASE = '''\
import sys
import time
for i in range(1, 4):
    print(f"[00:00:0{i}] 步骤 {i}", file=sys.stderr, flush=True)
    time.sleep(0.02)
print("完全不成 JSON 的噪声行", file=sys.stderr, flush=True)
print('{"case":"fake","title":"假用例","ok":true,"code":0,"dry":false,'
      '"dur":0.1,"shots":["x.png"],"steps":[{"t":"a","ok":true}],"error":null}')
'''


def case_jump_endless(_rp):
    """⑪ 插队: 用例报告「已参加无尽挑战赛」→ 无尽模式-世界竞赛提前到下一位。

    不用真用例（会去碰游戏）: 把 registry.entry("endless_world") 换成一个假脚本，
    并在开跑前预先写一条 ts 在未来一点的请求（模拟「第 1 条用例跑到了弹窗」）。
    验: 执行顺序 A → 无尽模式-世界竞赛 → B；插队提示在场；请求已消费。
    """
    from types import SimpleNamespace
    paths = {}
    for tag in ("A", "B", "EW"):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False,
                                         encoding="utf-8") as f:
            f.write(FAKE_CASE)
            paths[tag] = f.name
    entries = [SimpleNamespace(repo=paths["A"], title="假用例A", name="fake_a"),
               SimpleNamespace(repo=paths["B"], title="假用例B", name="fake_b")]
    fake_ew = SimpleNamespace(repo=paths["EW"], title="无尽模式-世界竞赛", name="endless_world")
    state = Path(tempfile.mkdtemp(prefix="wxnextup_ui_"))
    console = Console(record=True, width=160, force_terminal=False, no_color=True)
    orig_entry = registry.entry
    try:
        registry.entry = lambda name: fake_ew if name == "endless_world" else orig_entry(name)
        nextup.use_state_dir(state)
        nextup.request("endless_world", day="2099-01-01", by="fake_a")
        payload = nextup.read() or {}
        payload["ts"] = time.time() + 30          # 必在未来 → 一定会被本批认领
        (state / nextup.WANT).write_text(json.dumps(payload), encoding="utf-8")
        m = __import__("wbtui.__main__", fromlist=["_run_batch"])
        m._run_batch(console, entries, dry=True)
    finally:
        registry.entry = orig_entry
        nextup.use_state_dir(None)
        for p in paths.values():
            Path(p).unlink(missing_ok=True)
    txt = console.export_text()
    probs = []
    for want in ("假用例A", "无尽模式-世界竞赛", "假用例B", "插队", "完成 3/3"):
        if want not in txt:
            probs.append(f"缺 {want!r}")
    if not ("假用例A" in txt and "无尽模式-世界竞赛" in txt and "假用例B" in txt):
        probs.append("顺序判断无法进行")
    elif not (txt.index("假用例A") < txt.index("无尽模式-世界竞赛") < txt.index("假用例B")):
        probs.append("插队位置不对(应为 A → 无尽 → B)")
    if nextup.read() is not None:
        probs.append("请求没被消费")
    return not probs, ("A → 无尽模式-世界竞赛 → B，请求已消费" if not probs else "; ".join(probs))

def _render(renderable, *, width: int = 120) -> str:
    """把 rich 可渲染对象导出成纯文本（无 TTY、无颜色码），供断言用。"""
    c = Console(record=True, width=width, force_terminal=False, no_color=True)
    c.print(renderable)
    return c.export_text()


def _rows_text(rendered: str) -> list[str]:
    """把 rich 表格渲染文本按「表行」聚合成多条: 每行的各列文本拼成一条（去空白）。

    为何需要: rich 会把过窄的单元格**折行** —— 例「兑换码(工具箱小程序批量复制 →
    游戏内兑换)」在 120 列下折成两行，而且折行处的空格被吃掉 → 直接 `title in 全文`
    就会误报「缺标题」（旧版就是这么红的）。这里按 `│` 切列、按「首列(#)空不空」识别
    续行并入上一行，最后统一**去掉所有空白**再比较 —— 折行/吃空格都不影响判定。
    """
    rows: list[list[str]] = []
    for line in rendered.splitlines():
        if "│" not in line or line.lstrip()[:1] in ("┌", "├", "└"):
            continue
        cells = line.split("│")[1:-1]                  # 去掉两侧 split 出的空串
        if rows and cells and not cells[0].strip():     # 首列空 → 上一行的续行
            for i, c in enumerate(cells):
                if i < len(rows[-1]):
                    rows[-1][i] += c
        elif cells:
            rows.append(list(cells))
    return ["".join(r).replace(" ", "") for r in rows]


def case_cases_table(_rp):
    """① 用例表覆盖注册表全部每日用例（折行安全的文本判定）。"""
    entries = registry.by_group(registry.DAILY)
    txt = _render(view.cases_table(entries))
    joined = "\n".join(_rows_text(txt))
    missing = [e.title for e in entries if "".join(e.title.split()) not in joined]
    n_rows = sum(1 for e in entries if str(e.quota) in txt or e.quota == "-")
    ok = not missing and len(entries) == len(registry.CASES)
    return ok, (f"条目 {len(entries)}/{len(registry.CASES)} 全渲染, 缺标题 {missing or '无'} "
                f"(额度可见 {n_rows})")


def case_result_panel(_rp):
    """② 结果面板成/败两态 + 降级态。"""
    good = {"case": "void_rift", "title": "虚空裂隙", "ok": True, "code": 0, "dry": False,
            "dur": 41.2, "shots": ["vk_nothing.png"],
            "steps": [{"t": "免费不在槽位", "ok": True}], "error": None}
    bad = dict(good, ok=False, code=1, error="未预期异常 Boom", shots=[])
    t_ok, t_bad = _render(view.result_panel(good)), _render(view.result_panel(bad))
    t_deg = _render(view.result_panel(None, rc=2, stderr_tail=["[00:00:01] 找不到窗口"]))
    probs = []
    for want in ("✓ 完成", "code=0", "成功", "留证", "vk_nothing.png", "免费不在槽位"):
        if want not in t_ok:
            probs.append(f"成功态缺 {want!r}")
    for want in ("✗ 未达成", "code=1", "未达成", "Boom"):
        if want not in t_bad:
            probs.append(f"失败态缺 {want!r}")
    for want in ("退出码 2", "结构化结果", "找不到窗口"):
        if want not in t_deg:
            probs.append(f"降级态缺 {want!r}")
    for txt in (t_ok, t_bad, t_deg):
        if "Traceback" in txt:
            probs.append("渲染炸了")
    return not probs, ("成功/失败/降级三态齐全" if not probs else "; ".join(probs))


def case_log_panel(_rp):
    """③ 日志面板只留尾部 N 行。"""
    lines = [f"[00:00:{i:02d}] 第 {i} 行" for i in range(30)]
    txt = _render(view.log_panel(lines, limit=5))
    probs = []
    if "第 29 行" not in txt or "第 25 行" not in txt:
        probs.append("尾部没保留")
    if "第 10 行" in txt:
        probs.append("没截断（超限行还在）")
    empty = _render(view.log_panel([]))
    if "等待输出" not in empty:
        probs.append("空日志提示缺失")
    return not probs, ("只留尾部 5 行 + 空态提示" if not probs else "; ".join(probs))


def case_parse_json(_rp):
    """④ stdout 解析容错。"""
    good = ['警告行', json.dumps({"ok": True}, ensure_ascii=False), '']
    noise = ["hello", "not json {", "{ 半截"]
    g = wrun._parse_json(good)
    n = wrun._parse_json(noise)
    ok = g == {"ok": True} and n is None
    return ok, f"有噪声取到 {g} / 纯噪声 → {n}"


def case_end_to_end(_rp):
    """⑤ 端到端：run_console 跑假用例。"""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False,
                                     encoding="utf-8") as f:
        f.write(FAKE_CASE)
        path = f.name
    try:
        console = Console(record=True, width=120, force_terminal=False, no_color=True)
        env = dict(os.environ, PYTHONUTF8="1")
        old = os.environ.copy()
        os.environ.update(env)
        try:
            res, rc, logs, interrupted = wrun.run_console(
                console, path, [], cwd=REPO, log_limit=10)
        finally:
            os.environ.clear()
            os.environ.update(old)
    finally:
        Path(path).unlink(missing_ok=True)
    probs = []
    if res is None or res.get("case") != "fake" or res.get("ok") is not True:
        probs.append(f"结果解析失败: {res}")
    if rc != 0:
        probs.append(f"退出码 {rc} != 0")
    if len(logs) < 4 or "步骤 1" not in " ".join(logs):
        probs.append(f"stderr 日志没收全: {logs}")
    if interrupted:
        probs.append("不该被判为中断")
    return not probs, (f"结果={res and res.get('case')} rc={rc} 日志 {len(logs)} 行"
                       if not probs else "; ".join(probs))


def case_multi_select_render(_rp):
    """⑥ 多选渲染: 勾选行带 ✔、表头多「选」列、未选行没有。"""
    entries = registry.by_group(registry.DAILY)
    txt = _render(view.cases_table(entries, selected={0, 2}, cursor=1))
    n_check = txt.count("✔")
    probs = []
    if n_check != 2:
        probs.append(f"✔ 数 {n_check} != 2")
    if "选" not in txt.splitlines()[2]:
        probs.append("「选」列表头缺失")
    plain = _render(view.cases_table(entries))
    if "✔" in plain:
        probs.append("纯展示模式不该出现 ✔")
    return not probs, ("勾选 2 处 + 选列存在 + 纯展示无 ✔" if not probs else "; ".join(probs))


def case_summary_table(_rp):
    """⑦ 批量汇总面板: 成功/失败/被中断+dry 标记。"""
    rows = [
        {"title": "用例A", "ok": True, "code": 0, "dur": 1.2, "dry": False, "interrupted": False},
        {"title": "用例B", "ok": False, "code": 1, "dur": 3.4, "dry": True, "interrupted": False},
        {"title": "用例C", "ok": False, "code": 0, "dur": 0.5, "dry": True, "interrupted": True},
    ]
    txt = _render(view.summary_table(rows))
    probs = []
    for want in ("完成 1/3", "用例A", "用例B", "用例C", "被中断", "dry", "✗"):
        if want not in txt:
            probs.append(f"缺 {want!r}")
    if "1.2s" not in txt or "3.4s" not in txt:
        probs.append("耗时列缺失")
    return not probs, ("汇总三态齐全" if not probs else "; ".join(probs))


def case_run_batch(_rp):
    """⑧ 批量顺序执行: _run_batch 依序跑 2 个假用例(dry) + 汇总面板。"""
    from types import SimpleNamespace
    paths = []
    for tag in ("A", "B"):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False,
                                         encoding="utf-8") as f:
            f.write(FAKE_CASE)
            paths.append(f.name)
    entries = [SimpleNamespace(repo=p, title=f"假用例{t}") for t, p in zip(("A", "B"), paths, strict=False)]
    console = Console(record=True, width=120, force_terminal=False, no_color=True)
    try:
        m = __import__("wbtui.__main__", fromlist=["_run_batch"])
        m._run_batch(console, entries, dry=True)
    finally:
        for p in paths:
            Path(p).unlink(missing_ok=True)
    txt = console.export_text()
    probs = []
    for want in ("[1/2]", "[2/2]", "假用例A", "假用例B", "批量执行汇总", "完成 2/2"):
        if want not in txt:
            probs.append(f"缺 {want!r}")
    if txt.index("假用例A") > txt.index("假用例B"):
        probs.append("执行顺序不对(A 应在 B 前)")
    return not probs, ("依序 2/2 + 汇总齐全" if not probs else "; ".join(probs))


def case_render_crash_survives(_rp):
    """⑨ 渲染层炸了只降级，绝不带走 TUI（2026-11-02「终端整个没了」回归）。"""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False,
                                     encoding="utf-8") as f:
        f.write(FAKE_CASE)
        path = f.name
    console = Console(record=True, width=120, force_terminal=False, no_color=True)
    orig = wrun.view.log_panel

    def _boom(*_a, **_k):
        raise RuntimeError("模拟 rich 渲染炸了")

    try:
        wrun.view.log_panel = _boom
        res, rc, logs, interrupted = wrun.run_console(
            console, path, [], cwd=REPO, log_limit=5)
    except BaseException as e:  # noqa: BLE001  这里逃出来就是回归
        return False, f"渲染异常逃出 run_console 把 TUI 带走了: {e!r}"
    finally:
        wrun.view.log_panel = orig
        Path(path).unlink(missing_ok=True)
    probs = []
    if res is None or res.get("ok") is not True:
        probs.append(f"结果丢了: {res}")
    if rc != 0:
        probs.append(f"退出码 {rc} != 0")
    if len(logs) < 4:
        probs.append(f"日志没收全: {len(logs)} 行")
    if interrupted:
        probs.append("不该被判为中断")
    return not probs, ("面板炸了仍跑完 + 结果完好" if not probs else "; ".join(probs))


def case_tui_forensics(_rp):
    """⑩ TUI 自证：日志落盘 / 异常全栈 / 留窗能按任意键退出。"""
    import io

    tmp = Path(tempfile.mkdtemp(prefix="wbtui_fx_"))
    p = forensics.start(tmp, argv=["selftest"])
    probs = []
    if p is None or not p.exists():
        return False, "没建出 logs/tui_*.log"
    forensics.note("自检探针 NOTE-42")
    try:
        raise ValueError("boom-for-selftest")
    except ValueError:
        forensics._record_exception(*sys.exc_info())
    txt = p.read_text(encoding="utf-8")
    for want in ("wbtui 启动", "NOTE-42", "boom-for-selftest", "Traceback"):
        if want not in txt:
            probs.append(f"日志缺 {want!r}")
    t0 = time.time()
    got = forensics.hold_open(5, read_key=lambda: True, out=io.StringIO())
    dur = time.time() - t0
    if not got:
        probs.append("留窗没等到按键")
    if dur > 3:
        probs.append(f"留窗卡了 {dur:.1f}s")
    return not probs, (f"日志 {p.name} / 栈已落盘 / 留窗 {dur:.1f}s 退出"
                       if not probs else "; ".join(probs))


SCENES = [
    ("①用例表覆盖注册表", [], case_cases_table),
    ("②结果面板三态", [], case_result_panel),
    ("③日志面板尾部截断", [], case_log_panel),
    ("④stdout 解析容错", [], case_parse_json),
    ("⑤端到端: 假用例实时日志+结果", [], case_end_to_end),
    ("⑥多选勾选渲染", [], case_multi_select_render),
    ("⑦批量汇总面板三态", [], case_summary_table),
    ("⑧批量顺序执行(dry)", [], case_run_batch),
    ("⑨渲染层炸了不带走TUI", [], case_render_crash_survives),
    ("⑩TUI 自证: 日志+全栈+留窗", [], case_tui_forensics),
    ("⑪插队: 无尽模式-世界竞赛提到下一位", [], case_jump_endless),
]

if __name__ == "__main__":
    st.run_one("wbtui 离线自检（渲染纯函数 + 子进程运行层）", SCENES)