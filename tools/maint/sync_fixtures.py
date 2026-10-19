#!/usr/bin/env python
"""自检夹具入库 / 体检 —— 把离线自检依赖的真帧固化进 `fixtures/`（入 git），掉帧自动补回。

为什么需要:
    `shots/` 不入库 —— 体积大（137MB）且社交页截图含**他人微信昵称与头像**。
    但离线自检的真帧是**原始像素尺寸**的校准样本: 自检里的期望坐标/阈值就是按那个
    尺寸标定的，重采必须把游戏客户区改回同一尺寸（见 capture_fixtures.py 头注释）。
    2026-10-12 一次清理把 shots/ 下 597 张 `_*.png` 当临时留证删了，其中约 146 张正是
    夹具，shots/ 从未入库 → **不可回滚，只能重采**（很多尺寸已不可复现）。

现在的两层:
    shots/     仍然不入库（运行产物 + 留证，随跑随新）
    fixtures/  **入库** —— 本工具把 shots/ 里「被自检引用」的帧 PNG **无损重压**后固化
               + wb/selftest_kit.py 导入时把 fixtures/ 里缺的补进 shots/（只补缺的,
               **不覆盖**本机那份: 本机可能刚重探过、更新）
    → 全新克隆 / 误删之后，自检不再是一排 [SKIP] 而是照跑。

用法:
    uv run python tools/maint/sync_fixtures.py              # 同步: shots/ → fixtures/（无损·幂等）
    uv run python tools/maint/sync_fixtures.py --check      # 只体检（写入 0）
    uv run python tools/maint/sync_fixtures.py --check --missing   # 附缺失清单（=重采工作单）

`fixtures/MANIFEST.tsv` 记每张帧的原始**宽高**（重采必须对齐）与 sha256，可直接喂给
capture_fixtures 那套「改窗口尺寸再采」的流程。
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from wb.cfg import SHOTS_DIR  # noqa: E402

FIXTURES_DIR = ROOT / "fixtures"
MANIFEST = FIXTURES_DIR / "MANIFEST.tsv"
SELFTEST_DIR = ROOT / "tools" / "selftest"
_PNG = re.compile(r"""["']([\w./\-]+\.png)["']""")
_HEADER = "name\tw\th\tbytes\tsha256\tsrc_sha256"
_PNG_LEVEL = 6        # 6 比 9 快 5 倍、只大 1%（实测 5.85MB: lv6 -11.7%/2.1s vs lv9 -12.8%/10s）


TEMPLATES_DIR = ROOT / "templates"
# 含他人昵称/头像的社交页帧 → **只留本地 shots/, 不入库**
PRIVATE_PREFIXES = ("_friendtest_", "_friendts_")


def referenced() -> dict[str, list[str]]:
    """自检源码里被提到的 .png → 引用它的自检名。

    过滤掉**不需要重采**的（否则工作单里混着永远「缺」的噪声）:
      * `_ts_*`  —— 自检用 imwrite/贴模板**自己合成**的帧
      * 行内带「合成」注释的 —— 同上（命名不统一的历史遗留, 如 _friendts_unknown）
      * 存在于 templates/ 的 —— 自检里引的是**模板名**, 不是夹具
    """
    out: dict[str, list[str]] = {}
    for f in sorted(SELFTEST_DIR.glob("*.py")):
        text = f.read_text(encoding="utf-8")
        synth: set[str] = set()
        for line in text.splitlines():
            if "合成" in line:
                synth |= set(_PNG.findall(line))
        for name in set(_PNG.findall(text)):
            if name.startswith("_ts_") or name in synth or (TEMPLATES_DIR / name).exists():
                continue
            # 源码里拼字符串凑出来的假名字（如 x.png / vk_nothing.png）：既不在 shots/ 也不像夹具
            if not name.startswith("_") and not (ROOT / "shots" / name).exists():
                continue
            out.setdefault(name, []).append(f.stem)
    return out


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _pack(src: Path, dst: Path) -> list[str]:
    """无损搬运: PNG 压缩级别只影响体积、不影响像素 → 重压后逐像素校验。

    带 alpha/非常规通道的帧不做重压（cv2.imread 默认丢 alpha, 索性原样搬）。
    返回 manifest 行（不含末列之外的对齐处理）。
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_sha = _sha(src)
    img = cv2.imread(str(src), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise SystemExit(f"读不出: {src}")
    h, w = img.shape[:2]
    if img.ndim == 3 and img.shape[2] == 3:
        ok, buf = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, _PNG_LEVEL])
        back = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED) if ok else None
        if ok and back is not None and back.shape == img.shape and (back == img).all():
            dst.write_bytes(buf.tobytes())
            return [str(w), str(h), str(dst.stat().st_size), _sha(dst), src_sha]
    shutil.copyfile(src, dst)                            # 兜底: 原样搬
    return [str(w), str(h), str(dst.stat().st_size), _sha(dst), src_sha]


def sync(missing: bool = False) -> int:
    refs = referenced()
    priv = sorted(n for n in refs
                  if n.startswith(PRIVATE_PREFIXES) and (SHOTS_DIR / n).is_file())
    have = {n for n in refs
            if (SHOTS_DIR / n).is_file() and not n.startswith(PRIVATE_PREFIXES)}
    if priv:
        print(f"[隐私] {len(priv)} 张社交页帧**不入库**（含他人昵称/头像, 只留 shots/）: "
              f"{', '.join(priv[:8])}{' …' if len(priv) > 8 else ''}")
    man = _read_manifest()
    rows: list[str] = []
    added = kept = 0
    for i, name in enumerate(sorted(have), 1):
        src, dst = SHOTS_DIR / name, FIXTURES_DIR / name
        old = man.get(name)
        # 幂等: 入库版没被动过, 且本机源帧也没换过 → 跳过（否则每次都要重压 50MB）
        if old and dst.is_file() and old[4] == _sha(dst) and old[5] == _sha(src):
            rows.append(f"{name}\t" + "\t".join(old[1:]))
            kept += 1
            continue
        fields = _pack(src, dst)
        rows.append(f"{name}\t" + "\t".join(fields))
        added += 1
        print(f"  [{i}/{len(have)}] {name} {int(fields[2]) // 1024}KB", flush=True)
    stale = sorted(p.relative_to(FIXTURES_DIR).as_posix() for p in FIXTURES_DIR.rglob("*.png")
                   if p.relative_to(FIXTURES_DIR).as_posix() not in have)
    FIXTURES_DIR.mkdir(exist_ok=True)
    MANIFEST.write_text("\n".join([_HEADER, *rows]) + "\n", encoding="utf-8")
    print(f"[入库] 新增/更新 {added} 张, 未变 {kept} 张（共 {len(rows)} 张, "
          f"{sum(int(r.split(chr(9))[3]) for r in rows) / 1e6:.1f} MB）")
    if stale:
        print(f"[提示] fixtures/ 里有 {len(stale)} 张已不再被自检引用（未删, 确认后可手动清理）: "
              f"{', '.join(stale[:6])}{' …' if len(stale) > 6 else ''}")
    return report(missing)


def _read_manifest() -> dict[str, list[str]]:
    """name -> [name, w, h, bytes, sha256, src_sha256]。"""
    if not MANIFEST.is_file():
        return {}
    out = {}
    for ln in MANIFEST.read_text(encoding="utf-8").splitlines()[1:]:
        if ln.strip():
            f = ln.split("\t")
            out[f[0]] = f
    return out


def report(missing: bool = False) -> int:
    refs = referenced()
    in_repo = {p.relative_to(FIXTURES_DIR).as_posix() for p in FIXTURES_DIR.rglob("*.png")}
    man = _read_manifest()
    wrong = sorted(n for n in in_repo if n in man and man[n][4] != _sha(FIXTURES_DIR / n))
    priv = sorted(n for n in refs
                  if n.startswith(PRIVATE_PREFIXES) and (SHOTS_DIR / n).is_file())
    local_only = sorted(n for n in refs if n not in in_repo and (SHOTS_DIR / n).is_file()
                        and not n.startswith(PRIVATE_PREFIXES))
    gone = sorted(n for n in refs if n not in in_repo and not (SHOTS_DIR / n).is_file()
                  and not n.startswith(PRIVATE_PREFIXES))
    print(f"[体检] 已入库 {len(in_repo)} 张 ｜ 本机独有未入库 {len(local_only)} 张 ｜ "
          f"缺失(要重采) {len(gone)} 张 ｜ 社交页仅本地 {len(priv)} 张")
    if priv:
        print(f"  [隐私] 社交页帧**不入库**（含他人昵称/头像, 只留 shots/）: {', '.join(priv)}")
    if wrong:
        print("  ⚠ 与 MANIFEST 不一致（手改过？重跑同步可修正）: " + ", ".join(wrong))
    if local_only:
        print("  本机独有（跑一次无参数同步即可入库）: " + ", ".join(local_only))
    if missing and gone:
        print("  缺失清单（按自检分组，= 重采工作单）:")
        for name in gone:
            print(f"    {name:44s} ← {', '.join(refs[name])}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="自检夹具入库/体检")
    ap.add_argument("--check", action="store_true", help="只体检, 不写盘")
    ap.add_argument("--missing", action="store_true", help="附缺失帧清单")
    a = ap.parse_args()
    return report(a.missing) if a.check else sync(a.missing)


if __name__ == "__main__":
    raise SystemExit(main())
