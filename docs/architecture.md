# 架构

> 面向想读懂 / 改代码的人。看过这一页，你就知道「一次点击」是怎么从像素走到鼠标的。

## 分层

```mermaid
flowchart TD
    subgraph 入口层
        M[main.py<br/>check / snap]
        T[wbtui/<br/>交互外壳]
        C[tools/cases/*.py<br/>31 条每日用例]
    end
    subgraph 运行时
        K[wb/kit.py<br/>Screen / CLI / 锁 / 广告流 / 回首页]
        R[wb/registry.py<br/>用例注册表]
        N[wb/nextup.py<br/>批量插队]
    end
    subgraph 感知与动作
        B[wb/bot.py<br/>窗口定位 / 截屏 / 模板匹配 / 拟人点击]
        G[wb/cfg.py<br/>配置]
    end
    subgraph 离线
        S[wb/selftest_kit.py<br/>真帧回放]
        L[wb/croplab.py<br/>模板裁剪校验]
    end
    T -->|子进程 --json| C
    C --> K --> B --> G
    M --> B
    S --> C
    L --> B
```

**单向依赖**：`tools/cases → wb/kit → wb/bot → wb/cfg`。
用例不直接碰 `pywinauto` / `cv2` 的细节，全部走 `Screen` 门面；这样离线自检才能用真帧替身跑通。

## 目录结构

<!-- BEGIN:STRUCTURE -->
<!-- 目录结构由 tools/maint/docs.py 生成 -->

```
main.py            入口：check / snap（每日任务都在 tools/ 下独立运行）
wbtui/             交互外壳：rich 菜单式 TUI（uv run python -m wbtui）；forensics.py = TUI 自己的死因取证
config.toml        阈值、拟人点击参数、窗口裁边
wb/cfg.py          配置加载（路径/阈值/点击参数的唯一来源）
wb/bot.py          窗口定位、截屏、模板匹配、拟人点击
wb/kit.py          用例运行时脚手架（Screen / 统一 CLI / 单实例锁 / 广告流 / 回首页 / 看门狗）；--json 结构化结果契约（stdout 一行 JSON，日志走 stderr）
wb/registry.py     用例注册表（清单单一事实源：smoke 校验与 README 清单都读它）
wb/selftest_kit.py 离线回放脚手架（实测帧 + 点击驱动状态机，零消耗验证分支）；导入时把 fixtures/ 里缺的真帧补回 shots/（只补缺的）
wb/croplab.py      模板裁剪/校验共享库（先校验后落盘）
tools/cases/       31 个每日用例: daily_start, free_stamina, free_sweep, free_gift, free_explore, redeem_code, sweep_stage, boss_mode, boss_hyper, void_rift, void_raid, friend_stamina, meteor_trap, laser_maze, missile_hunt, free_treasure, free_turn, free_star, free_rally, guild_donate, guild_boss, clear_stamina, clear_bag, quick_advance, s_advance, star_supply, endless_world, claim_activity, claim_reward, community_reward, clear_stamina2
tools/crop/        28 个模板裁剪工具: crop_upd20261224, crop_quickadv, crop_sadv, crop_adgiveup, crop_rdhome, crop_home, crop_stage, crop_boss, crop_boss_flash, crop_hyper, crop_hyper_closed, crop_hyper125, crop_rift, crop_crusade, crop_treasure, crop_turn, crop_exchange, crop_guild, crop_guildboss, crop_rally, crop_grp_rank, crop_star, crop_adtryplay, crop_adtryplay_v2, crop_adbenben, crop_rdbatch, crop_wkhyper, crop_start
tools/selftest/    37 个测试: upd20261224_selftest, free_turn_selftest, free_star_selftest, free_treasure_selftest, ad_text_selftest, adwatch_selftest, ad_close_selftest, free_stamina_selftest, free_rally_selftest, free_explore_selftest, boss_hyper_selftest, boss_mode_selftest, guild_donate_selftest, quick_advance_selftest, result_page_selftest, guild_boss_selftest, sweep_stage_selftest, clear_stamina_selftest, stamnum_selftest, postclick_selftest, endless_world_selftest, friend_stamina_selftest, star_supply_selftest, geom_selftest, scale_window_selftest, missile_hunt_selftest, void_raid_selftest, void_rift_selftest, claim_activity_selftest, claim_reward_selftest, meteor_trap_selftest, s_advance_selftest, json_contract_selftest, wbtui_selftest, redeem_code_selftest, daily_start_selftest, smoke
tools/maint/       17 个维护工具: capture_fixtures, sync_fixtures, live_check, battle_watch, close_popup, probe_live, probe_hyper_detail, probe_panel, probe_star, probe_endless_buy, probe_endless_buy2, rescue_harvest, docs, build_digits, build_bscore_digits, probe_postclick, build_mcount_digits
templates/         按钮模板图（334 张，由 crop_* 用例与运行期裁剪产出）
shots/             截图：snap_* 校准源、*_selftest 判层夹具、montage 预览（运行产物，不入库）
fixtures/          自检真帧入库区（无损重压的真帧 + MANIFEST，见 maint/sync_fixtures）
docs/              文档：getting-started(快速开始) / architecture(架构) / cases(清单) / case-notes(踩坑) / developing(开发) / troubleshooting(排障) / contributing(贡献)
.github/workflows/ CI：windows-latest 上跑 smoke + docs --check + ruff
```
<!-- END:STRUCTURE -->

> **本仓库不含 `shots/`**（本机截图已 gitignore）：体积大（GB 级）且是真机画面，
> 好友页/分享页截图含**他人微信昵称与头像**，不适合公开。代价：全新克隆里部分离线自检
> 会因缺真帧打印 `[SKIP]` 并跳过（**这是设计行为，不是坏了**）；要跑自检需在本机先实探出帧。
> 自检依赖的那批真帧**无损重压后入库在 `fixtures/`**，见 `tools/maint/sync_fixtures.py`。

## 核心模块

| 模块 | 职责 | 关键约定 |
|---|---|---|
| `wb/cfg.py` | 配置加载 | 路径 / 阈值 / 点击参数的**唯一来源**，别在用例里写死 |
| `wb/bot.py` | 窗口定位、截屏、模板匹配、拟人点击 | `find` / `find_all` 返回**客户区**坐标；`match_adaptive` 负责尺寸归一 |
| `wb/kit.py` | 用例运行时脚手架 | `Screen` 门面、统一 CLI、单实例锁、广告流、回首页、看门狗、`--json` 契约 |
| `wb/registry.py` | 用例注册表 | 清单**单一事实源**：smoke 校验、README/docs 清单都读它 |
| `wb/selftest_kit.py` | 离线回放 | 真帧 + 点击驱动状态机，零消耗验证分支；导入时把 `fixtures/` 缺的真帧补回 `shots/` |
| `wb/croplab.py` | 模板裁剪 / 校验 | **先校验后落盘**：源图自拍 ≥0.9、区分度矩阵、跨页复用 ≥0.95 |

## 一次点击的生命周期

1. **判页面** `page(sc)` —— 多模板投票，返回 `HOME / BAG / LIST / DETAIL / DIALOG / UNKNOWN…`
2. **分支** —— 页面决定走哪条链路；判不出就留证 + 停手（**绝不瞎点**）
3. **找目标** `sc.find(name)` —— 命中即得客户区坐标 + 分数
4. **点** `sc.click_at(x, y, label)` —— 加随机偏移与停顿（`jitter_px` / `delay_*`）
5. **复判** —— 点完再判一次页面，确认「点有效」，无效则按策略重试或停手
6. **留证** `sc.shot("原因")` —— 失败路径必留图，文件名即原因

## 判层（弹窗优先）

半透明弹窗压住页面时，**底下的页面标志依然满血命中**（实测 0.99+），所以判层顺序必须是
「弹窗 → 页面」，否则会在弹窗上瞎点。踩过的坑：

- 「好友」标题牌是**通用标题牌**，其它页 0.883 误命中 → 页面标志改用更独特的文字模板；
- 装备UP弹窗与钻石确认弹窗的绿「确认」几乎一样（互相 0.898 / 0.995）→ 必须用**标题**判定；
- 「说明」按钮在寻宝/转盘/兑换**三页都有**，区分不了页面。

## 点击通道（`input_mode`）

截屏和点击是两件事：截屏一直可以用 `PrintWindow`，**点击**原来只有一条路 ——
`pyautogui` 挪真实光标 + `_ensure_foreground` 把窗口提到前台，所以跑起来电脑不能用。
2026-12-15 补了第二条通道，`config.toml [bot].input_mode` 二选一：

| 通道 | 怎么点 | 代价 |
| --- | --- | --- |
| `cursor`（默认） | 挪真实光标 + 点击，前置失败就拒绝点击（`_guard_click`） | 抢前台、抢鼠标 |
| `post` | `SendMessageTimeout` 把 `WM_MOUSEMOVE/LBUTTONDOWN/UP` 发给点击点下最深的子窗口 | 打字类操作（兑换码）仍需前台 |

消息通道的三个坑（都实测过，写在 `wb/bot.py::post_click` 上方）：

1. **必须发给子窗口**：微信小游戏是 Chromium 内核，真正的输入目标是 `Chrome_RenderWidgetHostHWND`，
   发给顶层窗口会被丢掉。
2. **坐标要逐层换算**：顶层客户区包含标签栏/地址栏，把顶层 y 直接发给子窗口会偏移整个工具栏的高度
   （175% DPI 下偏 251px，x 恰好不变，很容易只看到「y 不准」）。
3. **全遮的结论要分窗口**：Chromium **浏览器**窗口被完全盖住时会丢掉鼠标消息（全遮 0/1 次、
   半遮 1/1 次），但**微信小游戏窗口**（`WeChatAppEx`）全遮时照样能点 —— 2026-12-15 实测：
   全遮状态下点「闯关模式」进了关卡页，三次都成立。`post_click` 仍会 `window_covered` 采样，
   全遮时告警一次（只是提示，不是故障）。

切换前用 `tools/maint/probe_postclick.py` 点一下：只发一条消息、前后各截一帧比像素差，
同时报光标/前台/可见度。离线回归靠 `tools/selftest/postclick_selftest.py`（自建不可见 Win32 窗口当靶子）。

## 窗口自适应

- **坐标自适应**一直都有：窗口随意移动 / 被遮挡都行（`ClientToScreen` 取客户区原点 + `PrintWindow` 抓图）。
- **缩放自适应**在 `wb/bot.py::match_adaptive`。基准尺寸 `REF_SIZE = (845, 1521)`：
  - 客户区 == 基准 → 走原路径直配，**零额外开销**；
  - 客户区 ≠ 基准 → 把画面重采样回基准坐标系再匹配，命中坐标按比例反映射回真实客户区。
    4 个几何假设（拉伸铺满 / 按宽等比 / 按高等比 / 折中）取最高分，上次命中的假设缓存优先复用，
    命中够硬（≥0.97）即早退；稳态约 100ms/次，一次任务多花 ≈1s（相比广告时长可忽略）。

实测（拿 845×1521 首页快照合成各种尺寸，6 张首页模板）：

| 场景 | 裸匹配 ≥0.90 | 自适应 ≥0.90 | 自适应落点误差 |
| --- | --- | --- | --- |
| 0.65× / 0.80× / 0.90× | 0/6 | 6/6 | 0px |
| 1.10× / 1.25× | 0/6 | 6/6 | 0px |
| 等比缩放+黑边（0.8/0.9/1.1×） | 0/6 | 6/6 | ≤1px |
| 窄高 760×1519 / 宽矮 900×1400 | 1~2/6 | 6/6 | 0px |

⚠ **裸匹配不报错但会静默指错位置**（还能得 0.90~0.96 分，却偏 20~30px），比直接失配更危险。
另：窗口 845×1521 → 813×1519 时游戏是「按高度等比、宽度居中裁切」，画布只缩了 0.13%，
所以裸匹配还能到 0.96（但整体左移 15px）；真正会炸的是**高度变化**（及换机器/显示器缩放）。

三条边界：

1. **画布被裁到可视区外的部分救不回来**：窗口太窄时左右内容跑到屏幕外，属 UI 可见性问题（把窗口拉宽即可）。
2. **`REF_SIZE` 必须等于模板的来源尺寸**：改它等于全部模板要重裁；换机器/缩放建议固定窗口尺寸再跑。
3. 重建基准：新尺寸截图 → `REF_SIZE` 同步改 → 四页 `crop_*.py` 重裁。

`tools/maint/live_check.py` 每张模板都会给实际得分与落点；尺寸不一致时首行会提示
`[窗口自适应] 客户区 WxH ≠ 模板基准 845x1521，按 … 归一后匹配`。

## 坐标口径（模板命中 vs 硬编码常量）

顶部标题栏 **固定 77px 不随窗口缩放**（实测 845 / 812 / 601 三种真帧都是 77），所以「客户区」不能
按整图等比换算。统一模型（`wb/bot.py::ref_to_client` / `client_to_ref`）：

```
s = (客户区高 - 77) / (1521 - 77)        # 按客户区高比
x' = (x - 422.5) * s + 客户区宽/2          # 宽度居中
y' = 77 + (y - 77) * s
```

实测校准（用真实帧，按钮真值由模板命中/颜色环圆心量出）：按钮在 845 → (755,1296)，
812 → (738,1293)，601 → (546,977)，三点误差 ≤1px。

两类坐标**绝不能混**：

| 来源 | 空间 | 怎么点 |
| --- | --- | --- |
| 模板命中（`sc.find` / `find_all`） | **客户区**（`match_adaptive` 已反映射） | 直接 `click_at`，**不要**再换算 |
| 硬编码常量（在**某张实帧**上量的） | 先归一到**基准** | `client_to_ref(x, y, 实帧宽, 实帧高)` 写进常量 → `click_base` 点 |
| 「命中 + 偏移」（锚点自适应，偏移是常量） | 偏移量按 `scale_delta` 缩放 | `bot.scale_delta(dx, dy, 标定帧, 当前帧)` 加到命中坐标上 |
| 像素判态区域 | 基准 | `sc.roi(x, y, w, h)` |
| 拖拽 | x 客户区 / y 基准 | `drag_up()` 已内置换算 |

- 常量归一的写法（来源帧写进注释，可追溯）：
  `MAT_ICONS = [bot.client_to_ref(x, 345, 812, 1518) for x in (156, 299, 440, 582)]`
  在标定尺寸上往返**恒等**（810/812 实跑与原值差 ≤1px），601/845 才算得准。
- **偏移也必须缩放**（第三类的坑）：`missile_hunt` 里「卡标题 → 卡的闪击键」的偏移是在 601 实帧上量的
  (301,176)，到 845 就是 (408,238)、到 812 是 (407,238)。若把偏移当常量直接加，小窗口会偏 100px+
  （同款按键有两张，偏了就点到别的卡）。自检 `geom_selftest` ⑦ 锁这条：偏移不随窗口缩放立刻 FAIL。
- 自检兜底：`sweep_stage_selftest` ⑫ 在 RECT=601×1143 下断言换算结果；`boss_mode_selftest` ⑨ 把 3 个
  实测尺寸写死成断言；`geom_selftest` 是总闸门 —— 改坏换算立刻 FAIL。
- 窗口中线/边缘这类「随窗口走」的量别写死：用 `sc.w / 2`（如 `free_treasure` 分左右卡）。

## 物理校验：读数必须过常识

模板匹配会**静默读错**（漏一位、把 6 认成 4），错得还挺像真的。所以关键读数要过物理约束：

- **体力**：一次扫荡最多掉 15 点（⚡15 是面板上的最大消耗）→ 回读必须落在 `[推算-15, 推算+1]`；
  落不进去就重读，重读仍矛盾 → **停手**（`implausible`），绝不按错数继续扫。
- 字模分数在 0.66~0.72 之间时补 `_v2` 变体（同一数字的第二套渲染），而不是降阈值 ——
  判据是「任一模板过 0.72 取最高分」，加变体不影响别的数字。

## 并发与锁

- 每个用例启动时拿一个**单实例锁**（`shots/.<name>.lock`，带 TTL）。
  同一条命令被拉起两次时，第二个直接退出（code=3），避免重复消费。
- 批量跑器（wbtui）以**子进程**执行用例，与 AI 调用走同一条 `--json` 路径 —— 人机不会漂移。

## 退出码

| code | 含义 |
|---|---|
| 0 | 成功（含「今天本来就没得领」这类正常收工） |
| 1 | 未达成（该做的没做成，需要看日志/留证） |
| 2 | 环境问题（找不到窗口 / 依赖缺失 / 配置错误） |
| 3 | 已有实例在跑（单实例锁被占） |
| 4 | 超时 |

> 具体排查见 [troubleshooting.md](troubleshooting.md)。
