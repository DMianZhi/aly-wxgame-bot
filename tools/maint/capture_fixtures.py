#!/usr/bin/env python
"""夹具重采 —— 把 shots/ 下被误删的真帧夹具按**原始像素尺寸**重新采回来。

背景（2026-10-12）：一次清理把 shots/ 下所有 `_*.png`(597 张) 当成临时留证删了，
其中约 146 张是离线自检依赖的**真帧夹具**。shots/ 在 .gitignore 第 12 行、从未入库，
不可回滚 → 只能重采。

⚠⚠ 重采前**必须**把游戏客户区改成夹具的原始尺寸：
    自检里的期望坐标（如 void_rift 的 C_ENTRY=(710,745)±8）是按夹具原始像素记录的，
    而模板匹配会按 (845,1521) 归一后反映射 → 尺寸不一致会让落点整体偏移
    （814x1507 vs 812x1518 在 y≈1300 处差 ~9px，已经吃掉整个 ±8 容差）。

零消耗原则：本工具只做**纯导航**（进页面/切页签），绝不点任何会消耗额度或
产生公开动作的按钮（扫荡/挑战/领取/发送）。

用法：
    uv run python tools/maint/capture_fixtures.py --list          # 看有哪些配方
    uv run python tools/maint/capture_fixtures.py --case=void_rift
    uv run python tools/maint/capture_fixtures.py --case=void_rift --keep-size   # 不改窗口尺寸
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2  # noqa: E402

import wb.bot as bot  # noqa: E402
from wb import kit  # noqa: E402
from wb.cfg import SHOTS_DIR  # noqa: E402

GAME_TITLE = "雷霆战机"


def log(msg: str) -> None:
    print(f"[重采] {msg}", flush=True)


# --------------------------------------------------------------- 窗口尺寸
def _client(hwnd: int) -> tuple[int, int]:
    r = ctypes.wintypes.RECT()
    ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(r))
    return r.right, r.bottom


def resize_client(rect: bot.WinRect, w: int, h: int, tries: int = 5) -> bot.WinRect:
    """把游戏窗口的**客户区**调成 w×h（自检夹具的原始尺寸）。"""
    user32 = ctypes.windll.user32
    HWND_TOP, SWP_NOSIZE, SWP_NOMOVE = 0, 1, 2
    for _ in range(tries):
        cur = bot.find_game_window(GAME_TITLE, "")
        if cur is None:
            return rect
        cw, ch = _client(cur.hwnd)
        if (cw, ch) == (w, h):
            log(f"客户区已是 {w}x{h}")
            return cur
        wr = ctypes.wintypes.RECT()
        user32.GetWindowRect(cur.hwnd, ctypes.byref(wr))
        ow, oh = wr.right - wr.left, wr.bottom - wr.top
        user32.SetWindowPos(cur.hwnd, HWND_TOP, wr.left, wr.top,
                            ow + (w - cw), oh + (h - ch), 0)
        time.sleep(0.7)
    cur = bot.find_game_window(GAME_TITLE, "")
    log(f"调整后客户区 = {_client(cur.hwnd) if cur else None} (目标 {w}x{h})")
    return cur or rect


FORCE = False            # --force: 已存在的夹具也重写（默认只补缺，不碰已校准好的帧）


def _save(name: str, img) -> str:
    """按**夹具原始文件名**落盘（不套 Screen 的 prefix 前缀）。

    ⚠ 默认**只补缺**: 已存在的帧是标定好的样本，重写会移动金标准坐标 → 除 --force。
    """
    path = SHOTS_DIR / name
    if path.exists() and not FORCE:
        log(f"  · 已存在, 跳过 {name}（要重写加 --force）")
        return ""
    cv2.imwrite(str(path), img)
    log(f"  ✓ 落盘 {name}  {img.shape[1]}x{img.shape[0]}")
    return name


# --------------------------------------------------------------- 配方
# 每个配方返回「已落盘的文件名」。
# ⚠ 不少夹具是**每日状态帧**（必须在当日未领/满额度时采）：
#    void_rift 工坊页的免费钮、claim_reward 的「6 行全橙」…
#    今日额度已耗尽时采到的会是「已领/绿勾」态 → 与自检的期望坐标不符 → 必须**跳过**
#    并报「需等次日刷新」，绝不能落盘（否则把 SKIP 变成 FAIL，反而掩盖真状态）。
def cap_void_rift(sc: kit.Screen) -> list[str]:
    """void_rift 的 3 帧：关卡页 / 虚空裂隙页 / 密钥工坊页。纯导航，零消耗。"""
    import tools.cases.void_rift as vr

    out: list[str] = []
    # ① 先到关卡页（climb: 首页 → 闯关模式）
    for _ in range(6):
        if sc.find(vr.ENTRY_TPL) is not None:
            break
        if kit.is_home(sc):
            sc.tap("stage_btn", th=0.90, wait=2.5, label="闯关模式(重采)")
        elif not kit.goto_home(sc):
            break
    if sc.find(vr.ENTRY_TPL) is None:
        log("  ✗ 没到关卡页, 放弃")
        return out
    out.append(_save("_vk7_vk7_stagepage.png", sc.grab()))

    # ② 点「虚空裂隙」卡 → 裂隙页
    sc.click(sc.find(vr.ENTRY_TPL), "虚空裂隙卡(重采)")
    kit.nap(4.0)
    if sc.find(vr.SHOP_TPL) is None:
        log("  ✗ 没到虚空裂隙页, 放弃")
        return out
    out.append(_save("_vk8_vk8_rift.png", sc.grab()))

    # ③ 点「秘钥工坊」→ 工坊页（只进页, 绝不点免费钮）
    sc.click(sc.find(vr.SHOP_TPL), "秘钥工坊(重采)")
    kit.nap(3.0)
    # —— 状态守卫：免费钮必须在固定槽位 (225,811)±25，否则今日已领 → 不落盘
    f = sc.find(vr.FREE_TPL, vr.TH_FREE)
    if f is None or abs(f[0] - vr.FREE_XY[0]) > vr.FREE_TOL or abs(f[1] - vr.FREE_XY[1]) > vr.FREE_TOL:
        log(f"  ✗ 工坊页免费钮不在槽位(今日已领) → **不落盘** {f}")
        log("    → 这帧是每日状态帧, 请等次日刷新后再采")
        return out
    out.append(_save("_vk9_vk9_workshop.png", sc.grab()))
    return out


# --------------------------------------------------------------- 配方: missile_hunt
WITH_BATTLE = False      # 只有 --with-battle 才去真打一轮（消耗当日 1 次闪击）


def _wait_tpl(sc: kit.Screen, name: str, timeout: float) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if sc.find(name) is not None:
            return True
        kit.nap(0.4)
    return False


def cap_missile_hunt(sc: kit.Screen) -> list[str]:
    """missile_hunt 的 7 帧（601x1143，全套自检坐标都按这个尺寸标的）。

    默认**零消耗**：首页 / 关卡页 / 活动关卡页 3 帧 + 「只开一次闪击对话框再关掉」1 帧。
    ⚠ 剩下 3 帧要吃当日闪击次数 —— 局内 __mhmh08、打完回卡页 __mhmh09、次数耗尽提示
      __mhmh10 —— 只在 --with-battle 下采（那次会真扣 1 次并要打完一整轮）。
    """
    import tools.cases.missile_hunt as mh
    from wb import actcard

    out: list[str] = []
    # ① 首页
    if not kit.goto_home(sc):
        log("  ✗ 回不到首页（可能停在弹层/子页）→ 放弃")
        return out
    out.append(_save("__mhmh00_home.png", sc.grab()))

    # ② 关卡页
    b = sc.find("stage_btn", 0.90)
    if b is None:
        log("  ✗ 首页找不到「闯关模式」(stage_btn) → 放弃")
        return out
    sc.click(b, "闯关模式(重采)")
    # ⚠ 别用固定 nap: 页间切换实测可达 10~14s（2026-10-19 guild_donate 那次教训）
    if not _wait_tpl(sc, "stage_event_lv", 25):
        log("  ✗ 没到关卡页（stage_event_lv 不在）→ 放弃")
        return out
    kit.nap(0.6)
    out.append(_save("__mhmh01_stage.png", sc.grab()))

    # ③ 活动关卡页
    e = sc.find("stage_event_lv")
    sc.click(e, "活动关卡(重采)")
    if not _wait_tpl(sc, mh.MH_TITLE, 30):
        log("  ✗ 没到活动关卡页（导弹猎场卡标题 mh_title 不在）→ 放弃")
        return out
    kit.nap(1.2)                             # 等卡面/页签稳定后再截
    out.append(_save("__mhmh05_actpage.png", sc.grab()))

    # ④ 极难页签：零消耗且幂等。不点它的话对话框标题闸门认不出难度，采到的帧也不对位
    mh.click_hard(sc)
    kit.nap(1.0)

    # ⑤ 只开对话框（不点确认闪击）→ 存档 → 关掉
    f = mh.pick_flash(sc)
    if f is None:
        log("  ✗ 定位不到导弹猎场那张卡的闪击键 → 放弃")
        return out
    sc.click(f, "闪击(只开对话框, 不确认)")
    if not _wait_tpl(sc, mh.MH_DLG_TPL, actcard.DIALOG_WAIT):
        log("  ✗ 闪击对话框没出来 → 放弃")
        return out
    out.append(_save("__mhmh06_flashdlg.png", sc.grab()))
    actcard._close_dialog_quiet(sc)          # 零消耗：只点 X，不点闪击

    if WITH_BATTLE:
        out += _cap_missile_battle(sc)
    return out


def _cap_missile_battle(sc: kit.Screen) -> list[str]:
    """真打一轮才拿得到的 3 帧（⚠ 消耗当日 1 次闪击，且必须打完那一轮）。

    打完用**生产逻辑** mh.one_round()（点技能/阵亡复活/结算继续），不另写一套 ——
    顺手也就把刚修好的那条链路实跑验了一遍。状态不对就**不落盘**（别把 FAIL 伪装成 PASS）。
    """
    import tools.cases.missile_hunt as mh
    from wb import actcard

    out: list[str] = []
    if mh.page(sc) != "actpage":
        log(f"  ✗ 不在活动关卡页（当前 {mh.page(sc)}）→ 跳过真打")
        return out
    f = mh.pick_flash(sc)
    if f is None:
        log("  ✗ 定位不到闪击键 → 跳过")
        return out
    sc.click(f, "闪击(进局)")
    if not _wait_tpl(sc, mh.MH_DLG_TPL, actcard.DIALOG_WAIT):
        log("  ✗ 对话框没出来 → 跳过")
        return out
    go = sc.find("mh_dlg_go")
    if go is None:
        log("  ✗ 对话框里找不到「闪击」确认键 → 关掉跳过")
        actcard._close_dialog_quiet(sc)
        return out
    sc.click(go, "闪击(确认·消耗 1 次)")

    # 局内帧：等真的离开卡页+对话框
    t0 = time.time()
    while time.time() - t0 < actcard.ENTER_WAIT + 25:
        if mh.page(sc) == "unknown":
            break
        kit.nap(0.5)
    kit.nap(1.5)
    out.append(_save("__mhmh08_state_-.png", sc.grab()))

    log("  打完这一轮（技能/复活/结算，可能 2~4 分钟）…")
    mh.FIGHT_TIMEOUT = 600
    for _ in range(4):
        if mh.page(sc) == "actpage":
            break
        mh.one_round(sc)
        kit.nap(2.0)

    if mh.page(sc) == "actpage":
        out.append(_save("__mhmh09_end.png", sc.grab()))
    else:
        log(f"  ✗ 打完却不在活动关卡页（当前 {mh.page(sc)}）→ 不落盘 __mhmh09")
    if mh.page(sc) == "prompt":
        out.append(_save("__mhmh10_dlg0.png", sc.grab()))
        actcard.close_prompt(sc)
    return out


# --------------------------------------------------------------- 配方: meteor_trap
def cap_meteor_trap(sc: kit.Screen) -> list[str]:
    """meteor_trap 的 2 帧（812x1518）。零消耗：只开陨石陷阱的闪击对话框再关掉。

    ⚠ 陨石陷阱有**开放日**：卡片灰了（闪击键不是橙块）就采不到对话框 → 不落盘。
      （2026-10-19 实测：陨石陷阱/激光迷宫开，导弹猎场周一、周三关）
    """
    import tools.cases.meteor_trap as mt
    from wb import actcard

    out: list[str] = []
    if not kit.goto_home(sc):
        log("  ✗ 回不到首页 → 放弃")
        return out
    b = sc.find("stage_btn", 0.90)
    if b is None:
        log("  ✗ 首页找不到「闯关模式」→ 放弃")
        return out
    sc.click(b, "闯关模式(重采)")
    if not _wait_tpl(sc, "stage_event_lv", 25):
        log("  ✗ 没到关卡页 → 放弃")
        return out
    sc.click(sc.find("stage_event_lv"), "活动关卡(重采)")
    if not _wait_tpl(sc, mt.TITLE_TPL, 30):
        log("  ✗ 没到活动关卡页（陨石陷阱卡标题 ys_title 不在）→ 放弃")
        return out
    kit.nap(1.2)
    out.append(_save("_mt_actpage_full.png", sc.grab()))

    mt.click_hard(sc)                        # 零消耗且幂等
    kit.nap(1.0)
    f = mt.pick_flash(sc)
    if f is None:
        log("  ✗ 定位不到陨石陷阱的闪击键（卡片灰了 = 今日未开放）→ 不落盘对话框帧")
        return out
    sc.click(f, "闪击(只开对话框, 不确认)")
    if not _wait_tpl(sc, mt.DLG_TPL, actcard.DIALOG_WAIT):
        log("  ✗ 闪击对话框没出来 → 放弃")
        return out
    out.append(_save("_mt3_mt_dialog.png", sc.grab()))
    actcard._close_dialog_quiet(sc)          # 零消耗：只点 X
    return out


# --------------------------------------------------------------- 配方: 战队捐献 / 逐星补给
def _click_wait(sc: kit.Screen, tpl: str, want: str, label: str,
                timeout: float = 20.0) -> bool:
    """点 tpl → 等 want 出现（页间切换要 10~14s, 不能用短 nap）。"""
    h = sc.find(tpl)
    if h is None:
        log(f"  ✗ 找不到 {label}({tpl})")
        return False
    sc.click(h, label)
    if _wait_tpl(sc, want, timeout):
        return True
    log(f"  ✗ 点 {label} 后没出现 {want}")
    return False


def _find_any(sc: kit.Screen, names: tuple[str, ...], th: float = 0.85):
    """任一模板命中就返回它（用于“有没有这个键”的存在性判断，缺失模板不报错）。"""
    for n in names:
        try:
            if sc.find(n, th) is not None:
                return n
        except FileNotFoundError:
            continue
    return None


def _nav_retry(fn, sc: kit.Screen, *a, tries: int = 3) -> bool:
    """用例的导航函数偶发失败（游戏把落地首页后的首次点击吞了）→ 回首页重试。"""
    for i in range(tries):
        if fn(sc, *a):
            return True
        log(f"  · 第 {i + 1} 次导航失败 → 回首页重试")
        sc.shot(f"capwork_navfail{i + 1}")
        if not kit.goto_home(sc):
            return False
        kit.nap(1.5)
    return False


def _roi_diff(a, b, cx: int, cy: int, r: int = 30) -> float:
    """两帧在 (cx,cy)±r 的平均绝对差（0~255）—— 验证点击真的生效，防止采到没变化的帧。"""
    import numpy as np
    h, w = a.shape[:2]
    x0, x1 = max(0, cx - r), min(w, cx + r)
    y0, y1 = max(0, cy - r), min(h, cy + r)
    d = np.abs(a[y0:y1, x0:x1].astype("int16") - b[y0:y1, x0:x1].astype("int16"))
    return float(d.mean())


def cap_guild_donate(sc: kit.Screen) -> list[str]:
    """guild_donate 的 5 帧（812x1518）。全零消耗：最多把钻石确认弹窗开出来再取消。

    不采（消费后产物，无法零消耗复现）: _guildtest_popup「恭喜获得」、_guildtest_nocnt「次数不足」。
    """
    import tools.cases.guild_donate as gd

    out: list[str] = []
    if not kit.goto_home(sc):
        log("  ✗ 回不到首页 → 放弃")
        return out
    out.append(_save("_guildtest_home.png", sc.grab()))

    e = sc.find("gd_entry")
    if e is None:
        log("  ✗ 首页找不到战队入口 → 放弃")
        return out
    sc.click(e, "战队(重采)")
    if not _wait_tpl(sc, "gd_donate_entry", 25):
        log("  ✗ 没到战队页 → 放弃")
        return out
    kit.nap(0.8)
    out.append(_save("_guildtest_guild.png", sc.grab()))

    d = sc.find("gd_donate_entry")
    sc.click(d, "捐献(重采)")
    if not _wait_tpl(sc, "gd_title", 25):
        log("  ✗ 没到捐献页 → 放弃")
        return out
    kit.nap(0.8)
    out.append(_save("_guildtest_donate.png", sc.grab()))

    dm = sc.find("gd_diamond_btn")
    if dm is None:
        log("  ✗ 找不到钻石捐助键 → 放弃（不采弹窗帧）")
        return out
    sc.click(dm, "钻石捐助(只开确认弹窗, 不确认)")
    if not _wait_tpl(sc, "gd_confirm_title", 20):
        log("  ✗ 确认弹窗没出来 → 放弃")
        return out
    kit.nap(0.6)
    un = sc.grab()
    out.append(_save("_guildtest_dialog.png", un))

    # 勾选框已勾帧：点 C_CHK(实帧 812x1518 上量的) → 像素差异验证真勾上了 → 再勾回去
    chk_x, chk_y = gd.C_CHK if hasattr(gd, "C_CHK") else (348, 808)
    sc.click((chk_x, chk_y, 1.0), "勾「今日不再提示」(采完再取消)")
    kit.nap(0.9)
    on = sc.grab()
    diff = _roi_diff(on, un, chk_x, chk_y)
    if diff < 3.0:
        log(f"  ✗ 勾选框区域无变化(diff={diff:.2f}) → 不落盘 _guildtest_dialog_chk")
    else:
        log(f"  勾选框变化 diff={diff:.2f} ✓")
        out.append(_save("_guildtest_dialog_chk.png", on))
    sc.click((chk_x, chk_y, 1.0), "取消勾选(还原)")
    kit.nap(0.7)

    cx = sc.find("gd_cancel")
    if cx is not None:
        sc.click(cx, "取消弹窗(零消耗)")
        kit.nap(0.8)
    return out


def cap_star_supply(sc: kit.Screen) -> list[str]:
    """star_supply 的 3 帧（814x1507 = 自检 RECT 尺寸）。零消耗：只进长阶页 + 开一次补给面板。

    不采: _startest_stage(旧美术, 现已换新) / _startest_stair(已领态) /
          _startest_gift_*(领奖产物) / _startest_unknown(合成)。
    """
    import tools.cases.star_supply as ss

    out: list[str] = []
    if not kit.goto_home(sc):
        log("  ✗ 回不到首页 → 放弃")
        return out
    out.append(_save("_startest_home.png", sc.grab()))

    if not ss.enter_stair(sc):
        log("  ✗ 进不了逐星长阶页 → 放弃")
        return out
    kit.nap(1.2)
    # 静态帧: 长阶页本身（与「可领/已领」状态无关）
    out.append(_save("_startest_stair.png", sc.grab()))
    if sc.find("ss_claim5") is None:
        log("  · 长阶页不是「可领态」(ss_claim5 不在) → 不落盘 _startest_stair_claim（静态帧照采）")
    else:
        out.append(_save("_startest_stair_claim.png", sc.grab()))

    e = sc.find("ss_entry")
    if e is None:
        log("  ✗ 找不到逐星补给入口 → 放弃")
        return out
    sc.click(e, "逐星补给(只开面板, 不领)")
    if not _wait_tpl(sc, "ss_close", 20):
        log("  ✗ 补给面板没出来 → 放弃")
        return out
    kit.nap(0.8)
    out.append(_save("_startest_panel.png", sc.grab()))
    ss.close_panel(sc)
    return out


# --------------------------------------------------------------- 配方: 寻宝系（一次出行）
def _grab_overlay(sc: kit.Screen, timeout: float = 22.0):
    """等「恭喜获得」覆盖层(claim_btn 出现)并抓帧 —— 这层是**瞬态**，
    用例的 one_claim()/one_turn() 会直接把它点掉，所以必须自己卡在中间抓。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if sc.find("claim_btn", 0.86) is not None:
            kit.nap(0.7)
            return sc.grab()
        kit.nap(0.4)
    return None


def _claim_now(sc: kit.Screen) -> bool:
    h = sc.find("claim_btn", 0.86)
    if h is None:
        return False
    sc.click(h, "领取")
    kit.nap(1.3)
    return True


def cap_treasure(sc: kit.Screen) -> list[str]:
    """寻宝系一次出行（814x1507 = 自检 RECT 尺寸）:
    首页 / 寻宝页 / 兑换页+领取+已领 / 转盘页+领取+付费态 / 集结页+宝箱+已开+弹幕面板。

    ⚠ 会消耗**当日免费额度**（兑换星辉 1 次、转盘免费 1 次、召集宝箱 1 次）—— 都是每日免费,
      不花钱。**不发公开弹幕** → `_ral_15_sent` 不采（不为验证发公开弹幕）。
    """
    import tools.cases.free_rally as fr
    import tools.cases.free_star as fs
    import tools.cases.free_turn as ftn
    import tools.cases.free_treasure as ft

    out: list[str] = []
    if not kit.goto_home(sc):
        log("  ✗ 回不到首页 → 放弃")
        return out

    # ① 首页：_rec_home_page 要求「轮播里看不到金卡」的态
    if sc.find("ral_card") is not None:
        log("  ⚠ 首页已能看到十年集结金卡 → 不落盘 _rec_home_page（它要的是'无金卡'态）")
    else:
        out.append(_save("_rec_home_page.png", sc.grab()))

    # ② 寻宝页
    if not ft.goto_treasure(sc):
        log("  ✗ 进不了寻宝页 → 放弃后面的")
        return out
    kit.nap(1.0)
    out.append(_save("_rec_treasure_page.png", sc.grab()))

    # ③ 兑换星辉页（底部 ex_tab）→ 领一次 → 已领态
    if fs.goto_exchange_page(sc):
        kit.nap(1.0)
        out.append(_save("_rec_exchange_page.png", sc.grab()))
        coin = sc.find("ex_coin") or sc.find("ex_coin_v2")
        if coin is None:
            log("  · 兑换页没看到四角金币（今日已领?）→ 跳过 claim/claimed 帧")
        else:
            sc.click(coin, "兑换星辉金币(免费)")
            ov = _grab_overlay(sc)
            if ov is None:
                log("  ✗ 等不到「恭喜获得」→ 跳过 _rec_exchange_claim")
            else:
                out.append(_save("_rec_exchange_claim.png", ov))
                _claim_now(sc)
                kit.nap(1.5)
                out.append(_save("_rec_exchange_claimed.png", sc.grab()))
    else:
        log("  ✗ 进不了兑换页")

    # ④ 转盘页（底部 turn_tab）→ 免费转一次 → 领取 → 付费态
    if ftn.goto_turn_page(sc):
        kit.nap(1.0)
        out.append(_save("_rec_turn_page.png", sc.grab()))
        d = sc.find("turn_daily")
        if d is None or sc.find("turn_paid") is not None:
            log("  · 转盘已不是「每日首次免费」态 → 跳过 claim/paid 帧")
        else:
            sc.click(d, "转盘·每日首次免费")
            ov = _grab_overlay(sc, timeout=30.0)      # 轮盘转运 ~5s
            if ov is None:
                log("  ✗ 等不到「恭喜获得」→ 跳过 _rec_turn_claim")
            else:
                out.append(_save("_rec_turn_claim.png", ov))
                _claim_now(sc)
                kit.nap(1.5)
                if sc.find("turn_paid") is not None:
                    out.append(_save("_rec_turn_page_paid.png", sc.grab()))
                else:
                    log("  ✗ 没回到「付费态」转盘页 → 不落盘 _rec_turn_page_paid")
    else:
        log("  ✗ 进不了转盘页")

    # ⑤ 十年集结：首页翻轮播→金卡→集结页→宝箱→已开→弹幕面板(不发送)
    if not kit.goto_home(sc):
        return out
    ok_rally = False
    for i in range(3):                     # 金卡偶发点了不进页（轮播未停稳）→ 重试
        if fr.enter_rally(sc):
            ok_rally = True
            break
        log(f"  · 第 {i + 1} 次进集结页失败 → 回首页重试")
        sc.shot(f"cap_fail_card{i + 1}")
        if not kit.goto_home(sc):
            break
        kit.nap(1.5)
    if not ok_rally:
        log("  ✗ 进不了集结页 → 跳过集结那几帧")
        return out
    kit.nap(1.0)
    out.append(_save("_rec_rally_page.png", sc.grab()))
    # 首页翻页态（金卡出现且仍在首页）
    if fr.back_home(sc):
        if sc.find("ral_card") is not None and sc.find("stage_btn") is not None:
            out.append(_save("_rec_home_rally.png", sc.grab()))
        else:
            log("  · 首页轮播没翻出金卡 → 不落盘 _rec_home_rally")
        fr.enter_rally(sc)
        kit.nap(0.8)
    # 召集宝箱弹窗 → Lv15 → 恭喜获得 → 再开一次看「箱盖已开」态
    c = sc.find("ral_chest")
    if c is None:
        log("  · 找不到召集宝箱入口 → 跳过宝箱相关帧")
    else:
        sc.click(c, "召集宝箱")
        if _wait_tpl(sc, "ral_lv15", 20):
            kit.nap(0.7)
            out.append(_save("_rec_rally_chest.png", sc.grab()))
            sc.click(sc.find("ral_lv15"), "Lv15 宝箱")
            ov = _grab_overlay(sc, timeout=25.0)
            if ov is None:
                log("  ✗ 等不到「恭喜获得」→ 跳过 _rec_rally_claim")
            else:
                out.append(_save("_rec_rally_claim.png", ov))
                _claim_now(sc)
                kit.nap(1.5)
                if sc.find("ral_chest") is not None:
                    sc.click(sc.find("ral_chest"), "召集宝箱(再看已开态)")
                    if _wait_tpl(sc, "ral_chest_title", 20):
                        kit.nap(0.7)
                        out.append(_save("_rec_rally_chest_open.png", sc.grab()))
                    back = sc.find("ral_back")
                    if back is not None:
                        sc.click(back, "返回")
                        kit.nap(1.0)
        else:
            log("  ⚠ 宝箱弹窗没出来（可能已领）")
    # 弹幕面板（只看面板，**不发送**）
    w = sc.find("ral_wish")
    if w is not None:
        sc.click(w, "发弹幕(只开面板)")
        if _wait_tpl(sc, "ral_send", 15):
            kit.nap(0.8)
            out.append(_save("_rec_rally_danmu.png", sc.grab()))
            log("  · 按你的偏好**不发送**公开弹幕 → 不采 _ral_15_sent")
            back = sc.find("ral_back")
            if back is not None:
                sc.click(back, "返回(不发)")
        else:
            log("  ✗ 弹幕面板没出来")
    return out


def cap_guild_donate_consume(sc: kit.Screen) -> list[str]:
    """guild_donate 的**消费后** 2 帧（812x1518）: 金币捐 3 次 → 恭喜获得 + 次数不足。

    ⚠ 花的是游戏内金币（2000/次, 共 6000），不影响真钱；顺带把今天金币捐献做到用尽。
    """
    import tools.cases.guild_donate as gd

    out: list[str] = []
    if not gd.enter_donate(sc):
        log("  ✗ 进不了捐献页 → 放弃")
        return out
    kit.nap(0.8)
    for i in range(3):
        b = sc.find("gd_gold_btn")
        if b is None:
            log(f"  ✗ 第 {i + 1} 次找不到金币捐助键 → 停")
            break
        sc.click(b, f"金币捐助(第 {i + 1} 次)")
        ov = _grab_overlay(sc, timeout=20.0)
        if ov is None:
            log(f"  · 第 {i + 1} 次没等到「恭喜获得」（可能已次数不足）→ 停")
            break
        if i == 0:
            out.append(_save("_guildtest_popup.png", ov))
        _claim_now(sc)
        kit.nap(1.2)
    # 再来一下 → 「次数不足」提示层
    b = sc.find("gd_gold_btn")
    if b is not None and sc.find("gd_no_cnt_title", 0.86) is None:
        sc.click(b, "金币捐助(第 4 下·探次数不足)")
        if _wait_tpl(sc, "gd_no_cnt_title", 15):
            kit.nap(0.7)
            out.append(_save("_guildtest_nocnt.png", sc.grab()))
        gd.dismiss_nocnt(sc)
    return out


def cap_rally_extra(sc: kit.Screen) -> list[str]:
    """十年集结剩下的 3 帧（814x1507）: 首页翻页态 / 箱盖已开 / 弹幕面板。

    ⚠ 弹幕**只开面板不发送** → `_ral_15_sent` 永远不采。
    """
    import tools.cases.free_rally as fr

    out: list[str] = []
    if not kit.goto_home(sc):
        return out
    # ① 首页翻活动卡轮播 → 金卡出现（仍在首页 = _rec_home_rally 要求的态）
    for i in range(3):
        if sc.find("ral_card") is not None:
            break
        sc.click((681, 343, 1.0), f"翻活动卡轮播 {i + 1}/3")
        for _ in range(12):
            kit.nap(0.5)
            if sc.find("ral_card") is not None:
                break
    if sc.find("ral_card") is not None and sc.find("stage_btn") is not None:
        out.append(_save("_rec_home_rally.png", sc.grab()))
    else:
        log("  ✗ 首页没翻出金卡 → 不落盘 _rec_home_rally")

    for _ in range(3):
        if fr.enter_rally(sc):
            break
        if not kit.goto_home(sc):
            break
    else:
        log("  ✗ 进不了集结页 → 放弃后两帧")
        return out
    kit.nap(1.0)

    # ② 召集宝箱（今日已领 → 箱盖已开态）
    c = sc.find("ral_chest")
    if c is None:
        log("  · 找不到召集宝箱入口")
    else:
        sc.click(c, "召集宝箱(已领态)")
        if _wait_tpl(sc, "ral_chest_title", 20):
            kit.nap(0.8)
            out.append(_save("_rec_rally_chest_open.png", sc.grab()))
        else:
            log("  ✗ 宝箱弹窗没出来 → 不落盘")
        b = sc.find("ral_back")
        if b is not None:
            sc.click(b, "返回")
            kit.nap(1.0)

    # ③ 弹幕面板（只开面板, 不点发送）
    w = sc.find("ral_wish")
    if w is None:
        log("  ✗ 集结页找不到发弹幕入口 → 不落盘")
    else:
        sc.click(w, "发弹幕(只开面板)")
        if _wait_tpl(sc, "ral_danmu_bar", 15) or _wait_tpl(sc, "ral_send", 12):
            kit.nap(0.8)
            out.append(_save("_rec_rally_danmu.png", sc.grab()))
            log("  · 按你的偏好不发公开弹幕 → 不采 _ral_15_sent")
            b = sc.find("ral_back")
            if b is not None:
                sc.click(b, "返回(不发)")
        else:
            log("  ✗ 弹幕面板没出来 → 不落盘")
    return out


# --------------------------------------------------------------- 配方: 活跃度/奖励面板 + 好友体力
def cap_claim(sc: kit.Screen) -> list[str]:
    """claim_activity / claim_reward 的 5 帧（812x1518）。

    逛逛两个顶栏面板：活跃度 → _rw1_probe_icon2；奖励 → _rw6_rw_panel →(领完)→ _rw7_after_claim。
    两个「首页」帧从同一屏各顾各的入口而存（_act2_act2_home / _rw3_step0_home）。
    领取都是**每日免费**奖励，不花钱。
    """
    import tools.cases.claim_activity as ca
    import tools.cases.claim_reward as cr

    out: list[str] = []
    if not kit.goto_home(sc):
        log("  ✗ 回不到首页 → 放弃")
        return out
    kit.nap(0.8)
    home = sc.grab()
    if sc.find("act_entry") is not None:
        out.append(_save("_act2_act2_home.png", home))
    if sc.find("rw_entry") is not None:
        out.append(_save("_rw3_step0_home.png", home))

    # 活跃度面板
    e = sc.find("act_entry")
    if e is not None:
        sc.click(e, "活跃度入口")
        if _wait_tpl(sc, "act_claim", 20):
            kit.nap(0.8)
            out.append(_save("_rw1_probe_icon2.png", sc.grab()))
            x = sc.find("sweep_close", 0.90)
            if x is not None:
                sc.click(x, "关闭活跃度面板")
                kit.nap(1.0)
        else:
            log("  · 面板没出现「一键领取」(可能今日已领) → 存证据帧(不入库) 供查")
            sc.shot("capwork_active_panel")
            x = sc.find("sweep_close", 0.90)
            if x is not None:
                sc.click(x, "关闭面板")
                kit.nap(1.0)
    else:
        log("  ✗ 首页找不到活跃度入口")

    # 奖励面板 → 领完
    e = sc.find("rw_entry")
    if e is None:
        log("  ✗ 首页找不到奖励入口 → 跳过奖励那两帧")
        return out
    sc.click(e, "奖励入口")
    if not _wait_tpl(sc, "rw_claim", 20):
        log("  ✗ 奖励面板没出来")
        return out
    kit.nap(0.8)
    out.append(_save("_rw6_rw_panel.png", sc.grab()))
    if cr._claim_in_panel(sc):          # 面板内逐行领取(每日免费)
        kit.nap(1.5)
        if sc.find("rw_claim") is None:
            out.append(_save("_rw7_after_claim.png", sc.grab()))
        else:
            log("  ✗ 面板里还有可领行 → 不落盘 _rw7_after_claim")
    else:
        log("  · 面板内领取没成功 → 跳过 _rw7_after_claim")
    return out


def cap_friend(sc: kit.Screen) -> list[str]:
    """friend_stamina 的 4 帧（812x1518）: 首页 / 好友页 0/30 / 回礼弹窗 / 收赠后 30/30。

    ⚠ 这几帧**含他人昵称/头像 → 不入库**（sync 有排除规则）。一键收赠是每日免费。
    `_friendts_unknown` 是自检自己合成的（纯深色）→ 不采。
    """
    import tools.cases.friend_stamina as fs

    out: list[str] = []
    if not kit.goto_home(sc):
        log("  ✗ 回不到首页 → 放弃")
        return out
    kit.nap(0.8)
    if sc.find("friend_btn") is not None:
        out.append(_save("_friendtest_home.png", sc.grab()))

    # 入口自己走：页间切换要 10~14s（guild 那次实测），不能只等 6s
    entered = False
    for i in range(2):
        b = sc.find("friend_btn")
        if b is None:
            if _wait_tpl(sc, "fr_counter", 20):
                entered = True
            break
        sc.click(b, f"好友入口(第 {i + 1} 次)")
        if _wait_tpl(sc, "fr_counter", 22):
            entered = True
            break
        log(f"  · 第 {i + 1} 次没进好友页 → 重试")
        sc.shot(f"capwork_friend_try{i + 1}")
    if not entered:
        log("  ✗ 进不了好友页 → 放弃")
        return out
    kit.nap(1.2)
    out.append(_save("_friendtest_page.png", sc.grab()))

    k = sc.find("fr_onekey")
    if k is None:
        log("  ✗ 找不到「一键收赠」→ 跳过弹窗/收赠后两帧")
        return out
    sc.click(k, "一键收赠(免费)")
    if _wait_tpl(sc, "fr_gift_title", 25):
        kit.nap(0.8)
        out.append(_save("_friendtest_gift.png", sc.grab()))
        fs.dismiss_gift(sc)
        kit.nap(1.5)
    else:
        log("  ✗ 回礼弹窗没出来")
    if sc.find("fr_counter") is not None and fs.has_badge(sc) is False:
        out.append(_save("_friendtest_capped.png", sc.grab()))
    else:
        log("  · 角标未消 → 不落盘 _friendtest_capped（它要求 30/30 角标消失）")
    fs.back_home(sc)
    return out


# --------------------------------------------------------------- 配方: BOSS 超限 / BOSS 站内 / 快速进阶
def cap_boss_hyper(sc: kit.Screen) -> list[str]:
    """boss_hyper 的 4 帧（812x1518）: 超限页 / 详情页×2 名 / 确认弹窗。

    只导航 + 开确认弹窗再关掉（**不点确认出击**）。局内/复活/结算帧要真打，不采。
    `_hyper_hyper_nodialog`(暗黑突击·右箭头到头) 状态不可复现 → 不采。
    """
    import tools.cases.boss_hyper as bh

    out: list[str] = []
    if not kit.goto_home(sc):
        return out
    if not _nav_retry(bh.goto_hyper, sc):
        log("  ✗ 进不了超限页 → 放弃")
        return out
    kit.nap(1.2)
    if not bh.on_hyper(sc):
        log("  ✗ 页面不是超限页 → 不落盘")
        return out
    out.append(_save("__hyp3_01_hyper.png", sc.grab()))
    d = sc.find("hyper_stn_drago") or sc.find("hyper_stn_pegasus")
    if d is None:
        log("  · 超限页没看到站卡 → 跳过详情/弹窗帧")
        return out
    sc.click(d, "超限站卡")
    if not _wait_tpl(sc, "hyper_chal", 20):
        log("  ✗ 详情页没出来（hyper_chal 不在）→ 跳过")
        return out
    kit.nap(0.9)
    det = sc.grab()
    out.append(_save("_hyp_04_detail.png", det))
    out.append(_save("__hyp3_02_detail.png", det))     # 同 boss 另一次实跑 → 同一态
    s = sc.find("hyper_start")
    if s is not None:
        sc.click(s, "超限挑战(只开确认弹窗)")
        if _wait_tpl(sc, "popup_blue_x", 15):
            kit.nap(0.7)
            out.append(_save("__hyp4_01_dialog.png", sc.grab()))
            x = sc.find("popup_blue_x")
            if x is not None:
                sc.click(x, "关弹窗(蓝X)")
                kit.nap(0.8)
        else:
            log("  ✗ 确认弹窗没出来 → 不落盘")
    else:
        log("  · 详情页没看到挑战键 → 跳过弹窗帧")
    return out


def cap_boss_mode(sc: kit.Screen) -> list[str]:
    """boss_mode 的 6 帧（812x1518）: BOSS 列表页 + 4 站站内页 + 非 BOSS 页。

    名称按语义就近对应（`_bossmode_noflash_*` 只在“站内没有闪击键”时存）。
    次数耗尽提示（PRM_*）/ 局内 / 装备UP 都是消费后态 → 不采。
    """
    import tools.cases.boss_mode as bm

    out: list[str] = []
    if not kit.goto_home(sc):
        return out
    # 非 BOSS 页（用首页自身：任何 BOSS 标志都不命中）
    if sc.find("stage_btn") is not None:
        out.append(_save("_boss_unknown_state.png", sc.grab()))
    # 列表页
    if not _nav_retry(bm.goto_station, sc, "pegasus"):
        log("  ✗ 进不了 BOSS 站 → 放弃")
        return out
    back = sc.find("boss_back")
    if back is not None:
        sc.click(back, "返回列表")
        kit.nap(1.5)
    if bm.page(sc) == "bosslist":
        out.append(_save("_bossmode_stuck_prompt_pegasus.png", sc.grab()))
    else:
        log(f"  · 没回到列表页(当前={bm.page(sc)}) → 不落盘列表帧")
    # 四站站内页
    picks = [("cygnus", "_bossmode_noflash_cygnus.png", True),
             ("andro", "_bossmode_noflash_andro.png", True),
             ("drago", "_boss_strike_final.png", False),
             ("pegasus", "_boss_ref_scale.png", False)]
    for i, (key, name, need_noflash) in enumerate(picks):
        if not _nav_retry(bm.goto_station, sc, key):
            log(f"  ✗ 进不了 {key} 站 → 跳过")
            continue
        kit.nap(1.2)
        pg = bm.page(sc)
        if pg != "station":
            log(f"  · {key} 站没进（当前={pg}）→ 不落盘 {name}")
            continue
        has_flash = _find_any(sc, ("boss_flash", "boss_flash_go"))
        if need_noflash and has_flash:
            log(f"  · {key} 站还有闪击键（今日次数未用尽）→ 不落盘 {name}（它要的是无闪击态）")
        else:
            out.append(_save(name, sc.grab()))
        if i < len(picks) - 1:
            b = sc.find("boss_back")
            if b is not None:
                sc.click(b, "返回列表")
                kit.nap(1.5)
    return out


def cap_quick_advance(sc: kit.Screen) -> list[str]:
    """quick_advance 静态帧（814x1507）: 首页/仓库/背包/进阶列表（+背包别名）。

    详情页/数量面板/进阶产物（s4~s16）依赖具体材料数量，今天采到的是**当下计数**，
    自检里写死的期望值会对不上 → 本批不采（留给“重标定”那一轮）。
    """
    out: list[str] = []
    if not kit.goto_home(sc):
        return out
    kit.nap(0.8)
    if sc.find("stage_btn") is not None:
        out.append(_save("_qa_s0_home.png", sc.grab()))
    if not _click_wait(sc, "warehouse_btn", "wh_title", "仓库入口"):
        log("  ✗ 进不了仓库")
        return out
    kit.nap(1.0)
    out.append(_save("_qa_s1_warehouse.png", sc.grab()))
    if not _click_wait(sc, "wh_bag", "bag_title", "背包入口"):
        log("  ✗ 进不了背包")
        return out
    kit.nap(1.0)
    bag = sc.grab()
    out.append(_save("_qa_s2_bag.png", bag))
    out.append(_save("_qa_s15_list.png", bag))       # “X 关详情后直接回背包” = 同一态
    if not _click_wait(sc, "qa_entry", "qa_title", "进阶入口"):
        log("  · 进不了进阶列表 → 跳过")
        return out
    kit.nap(1.0)
    out.append(_save("_qa_s3_advance.png", sc.grab()))
    return out


RECIPES: dict[str, tuple[tuple[int, int], object]] = {
    #  f"{case}": (夹具原始尺寸, 采集函数)
    "void_rift": ((812, 1518), cap_void_rift),
    "missile_hunt": ((601, 1143), cap_missile_hunt),
    "meteor_trap": ((812, 1518), cap_meteor_trap),
    "guild_donate": ((812, 1518), cap_guild_donate),
    "guild_donate_consume": ((812, 1518), cap_guild_donate_consume),
    "treasure": ((814, 1507), cap_treasure),
    "rally_extra": ((814, 1507), cap_rally_extra),
    "claim": ((812, 1518), cap_claim),
    "friend": ((812, 1518), cap_friend),
    "boss_hyper": ((812, 1518), cap_boss_hyper),
    "boss_mode": ((812, 1518), cap_boss_mode),
    "quick_advance": ((814, 1507), cap_quick_advance),
    "star_supply": ((814, 1507), cap_star_supply),
}


# --------------------------------------------------------------- 主流程
def main() -> int:
    ap = argparse.ArgumentParser(description="夹具重采（零消耗纯导航）")
    ap.add_argument("--case", default="", help="配方名, 见 --list")
    ap.add_argument("--list", action="store_true", help="列出配方")
    ap.add_argument("--keep-size", action="store_true", help="不改窗口客户区尺寸")
    ap.add_argument("--with-battle", action="store_true",
                    help="连真打一轮的帧一起采（⚠ 消耗当日 1 次闪击）")
    ap.add_argument("--force", action="store_true",
                    help="已存在的夹具也重写（默认只补缺）")
    args = ap.parse_args()

    if args.list or not args.case:
        print("可用配方（case → 夹具原始尺寸）:")
        for k, (sz, _) in RECIPES.items():
            print(f"  {k:16s} {sz[0]}x{sz[1]}")
        return 0

    if args.case not in RECIPES:
        log(f"未知配方 {args.case}")
        return 1
    global WITH_BATTLE, FORCE
    WITH_BATTLE = bool(args.with_battle)
    FORCE = bool(args.force)
    size, fn = RECIPES[args.case]

    r0 = bot.find_game_window(GAME_TITLE, "")
    if r0 is None:
        log("找不到游戏窗口（exit=2 约定码）")
        return 2
    orig = (r0.w, r0.h)
    bot._ensure_foreground(r0)

    if not args.keep_size:
        r0 = resize_client(r0, *size)
    log(f"窗口客户区 {r0.w}x{r0.h}（起始 {orig[0]}x{orig[1]}）")

    sc = kit.Screen(r0, th=0.86, dry=False, prefix="cap_")
    got = [n for n in fn(sc) if n]

    # 收尾：回首页 + 还原窗口尺寸
    kit.goto_home(sc)
    if not args.keep_size and (orig != (r0.w, r0.h)):
        resize_client(r0, *orig)
    log(f"完成: {len(got)} 帧 {got}")
    return 0 if got else 1


if __name__ == "__main__":
    raise SystemExit(main())
