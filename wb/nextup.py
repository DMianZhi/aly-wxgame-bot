"""插队信箱 —— 用例写、批量跑器读（跨进程只有文件系统这条通道）。

为什么需要它（2026-12-13 用户口径）:
    「遇到『无尽挑战赛』弹窗不再是关掉，而是**当场参加**；当前任务跑完后，
     **提前**执行『无尽模式-世界竞赛』这条用例（插队）。」
    wbtui 批量跑是**一个用例一个子进程**（core 设计：失败不互相影响），所以用例里参加完
    没法直接改父进程的队列 —— 只能落一个请求文件，父进程每跑完一条就读一次。

两个状态文件（默认 shots/；离线自检由 selftest_kit.replay 整体换到临时目录，绝不写脏真状态）:
    .endless_join.done   今天已参加过的日期 —— 同一活动**每日只自动参加一次**，
                         之后遇到弹窗只点 X 关掉（重复参加会白占「今日剩余次数」）
    .endless_next.json   插队请求 {"case","ts","day","by"} —— 由批量跑器消费后删除

为什么带 ts: 跑器只认**本批开始之后**写下的请求，上一批/昨天遗留的请求不会误触发。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from .cfg import SHOTS_DIR

JOINED = ".endless_join.done"      # 内容: YYYY-MM-DD
WANT = ".endless_next.json"        # 内容: {"case": "endless_world", "ts": 1700000000.0, ...}

STATE_DIR: Path = SHOTS_DIR        # 可被 use_state_dir 换掉（离线自检用）


def use_state_dir(p: Path | str | None) -> Path:
    """换状态目录（离线自检调到临时目录；传 None 复位到 shots/）。返回当前目录。"""
    global STATE_DIR
    STATE_DIR = Path(p) if p is not None else SHOTS_DIR
    return STATE_DIR


def _path(name: str) -> Path:
    return STATE_DIR / name


def joined_today(day: str) -> bool:
    """今天是否已经自动参加过（落盘口径同 free_turn / endless 的保底烈火）。"""
    try:
        return _path(JOINED).read_text(encoding="utf-8").strip() == day
    except OSError:
        return False


def mark_joined(day: str) -> None:
    try:
        _path(JOINED).write_text(day, encoding="utf-8")
    except OSError as e:
        # 落盘失败最多导致「当天多参加一次」，不值得让用例失败；但必须留痕
        print(f"[nextup] 参加状态落盘失败: {e}（当天可能重复参加）", file=sys.stderr)


def request(case: str, *, day: str, by: str = "") -> float:
    """写一条插队请求，返回时间戳（跑器只认批内新写的）。"""
    ts = time.time()
    payload = {"case": case, "ts": ts, "day": day, "by": by}
    p = _path(WANT)
    try:
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)          # 原子替换：跑器不会读到半截 JSON
    except OSError as e:
        print(f"[nextup] 插队请求落盘失败: {e}（本次不会插队）", file=sys.stderr)
    return ts


def read() -> dict | None:
    """读插队请求；文件不存在/内容坏都返回 None。"""
    try:
        obj = json.loads(_path(WANT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def clear() -> None:
    """消费掉请求（一条只算一次）。删不掉也不影响判定（下一批的 ts 会更小）。"""
    try:
        _path(WANT).unlink(missing_ok=True)
    except OSError as e:
        print(f"[nextup] 清理插队请求失败: {e}", file=sys.stderr)
