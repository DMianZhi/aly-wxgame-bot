# 开发指南

> 面向要加用例 / 改模板 / 写自检的人。**提交前请跑完最后一节的检查清单。**

## 新增一条每日用例

1. **抄一个最像的**：`tools/cases/` 里挑一个同页面的用例复制改名，别从零写。
2. **接上注册表**：在 `wb/registry.py` 里加一行 `_e(...)`（用途 / 每日额度 / 开关 / 要点）。
   漏了这步 `smoke.py` 会 FAIL —— 注册表是清单的**唯一事实源**。
3. **同步文档**：`uv run python tools/maint/docs.py`（README 概览、`docs/cases.md` 全量、`docs/architecture.md` 结构块）。
4. **写离线自检**：`tools/selftest/<case>_selftest.py`，用实跑真帧回放，**零消耗**。
5. **实跑一次**：真机验证 + 留证截图（见下「留证命名」）。

一条用例的骨架（`wb/kit.py` 已封装好 CLI / 锁 / JSON / 看门狗）：

```python
def run(sc: kit.Screen, args: kit.Args) -> bool:
    if not goto_home(sc):
        return False
    if page(sc) != HOME:
        log("⚠ 首页判不出 → 留证收手")
        sc.shot("not_home")
        return False
    ...
    return True

if __name__ == "__main__":
    raise SystemExit(kit.run_case(
        "my_case", "我的用例", run, plan=PLAN, prefix="mycase_",
        need_home=True, default_max=3,
    ))
```

## 模板裁剪

模板库 **323 张**，按页面拆成九组 `tools/crop/crop_*.py`：

| 裁剪工具 | 页面 | 张数 |
|---|---|---|
| `crop_home.py` | 主界面 | 23 |
| `crop_stage.py` | 闯关 | 10 |
| `crop_boss.py` | BOSS | 6 |
| `crop_rift.py` | 裂隙 | 7 |
| `crop_treasure.py` | 寻宝 | 3（`treasure_help` / `treasure_tab` / `treasure_free`） |
| `crop_turn.py` | 转盘 | 4（`turn_daily` / `turn_paid` / `turn_refresh` / `turn_tab`） |
| `crop_exchange.py` | 兑换 | 4（`ex_coin` / `ex_coin_v2` / `ex_shoptext` / `ex_tab`） |
| `crop_guild.py` | 战队捐献 | 8（源图必须分别指定 `_gd12_t4.png` / `_gd13_chk_on.png` / `_guild_nopopup_diamond.png`） |
| 其余 | 各用例 | 落地时按需新增（体力 / 商城 / 礼包 / 星际探索 / 扫荡 / BOSS / 寻宝 等） |

每组内含坐标表 `CROPS`，**改坐标后重跑即可整页重裁**：

```bash
# 必须指定校准源（该页的快照），防止拿错页
uv run python tools/crop/crop_boss.py shot=snap_20261006_163018.png
```

共享裁剪/校验库 `wb/croplab.py`（**先校验后落盘**）：

- 源图自拍得分 ≥ 0.9；
- 空间站类强判区分度矩阵（边距 0.05）；
- `stage_back` 跨页复用 ≥ 0.95；
- 产出 montage 预览图与坐标 CSV（**模板裁完必须肉眼过目**）。

### 模板三条铁律

1. **避开顶部 77px 微信标题栏**（自绘，不随窗口缩放）。
2. **裁到能区分**：`nav_home` 在子页也是 0.978，`treasure_help` 三页都有 —— 页面标志要用**独有**文字。
3. **同一视觉元素的不同渲染要加 `_v2` 变体**，而不是降阈值（判据是「任一模板过阈值取最高分」）。
   例：`6_v2` / `8_v2` / `ex_coin_v2` / `ad_close_txt`（白色字形路径，免疫换肤）。

## 写离线自检

```bash
uv run python tools/selftest/my_case_selftest.py
```

- 真帧放 `fixtures/`（**无损重压后入库**），`shots/` 只是运行产物 —— 自检直读 `fixtures/`，
  别再引 `shots/` 里的留证名（**留证名会被下次实跑覆盖**，2026-12-14 就因此假 FAIL 过）。
- 用 `wb/selftest_kit.py` 的**点击驱动状态机**：给一串帧 + 期望点击序列，断言「点了哪、没点哪」。
- 缺帧场景打印 `[SKIP]` 且**不计入分母**（这是设计行为）。
- 自检必须**零消耗**：不点真鼠标、不开真窗口、不烧每日次数。

## 留证命名

| 前缀 | 用途 |
|---|---|
| `_<case>_<原因>.png` | 用例留证（如 `_quickadv_cost_mismatch_1.png`）—— **会被下次实跑覆盖** |
| `fixtures/` | 自检依赖的真帧（独立命名，如 `_qa_s20_nopick.png`）—— 入库、不会被覆盖 |
| `_ts_*` | 合成帧（真帧改点色），自检临时产物 |

## 提交前检查清单

```bash
uv run python tools/selftest/smoke.py           # 导入 / 注册表 / docstring 计数 / ruff 基线
uv run python tools/maint/docs.py --check       # 文档与注册表是否同步
uvx ruff check wb tools                         # 静态检查
uv run python tools/selftest/<改过的>_selftest.py  # 改到哪条就跑哪条
```

- [ ] 新用例已在 `wb/registry.py` 登记，`smoke.py` 绿
- [ ] `docs.py --check` 绿（README / docs 清单同步）
- [ ] 改过的用例自检绿；新增自检用例数已同步进注册表 note
- [ ] 实跑过（或明确说明「未实跑，原因」）
- [ ] 提交信息写清「为什么」（踩了什么坑、口径怎么定的）

## 新页面接入

仿照任一 `crop_*.py` 写 `CROPS` 表 → 预留动作；运行期弹窗压制用 `tools/maint/close_popup.py`，
局内拖拽挪机 + 血量监控 + 低血放技能用 `tools/maint/battle_watch.py`（`--dry` 只读不动）。
