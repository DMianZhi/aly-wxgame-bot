# 快速开始

> 面向第一次使用的人。读完这一页就能跑通第一条用例。

## 环境要求

| 项 | 要求 | 说明 |
|---|---|---|
| 系统 | Windows 10 / 11 | 依赖 `PrintWindow`、`pywinauto`、`msvcrt`，**不支持** macOS / Linux |
| 微信 | PC 微信（`WeChatAppEx.exe`） | 小游戏跑在 WeChatAppEx 子进程里，`config.toml` 的 `process_name` 就是按它过滤 |
| Python | ≥ 3.12 | 用 [uv](https://docs.astral.sh/uv/) 管理依赖 |
| 分辨率 | 建议 ≥ 1920×1080 | 窗口客户区要放得下 **845×1521**（模板基准尺寸） |

## 安装

```bash
git clone https://github.com/DMianZhi/aly-wxgame-bot.git
cd aly-wxgame-bot
uv sync
```

## 环境自检

```bash
uv run python main.py check
```

逐项检查：依赖导入 → 配置加载 → 窗口定位 → 截屏。**任何一项 `[fail]` 都先解决再往下走**，
否则后面所有用例都会因为「找不到窗口」失败。

## 摆好游戏窗口

1. 打开 PC 微信，启动小游戏《雷霆战机：集结》。
2. 窗口客户区 **建议正好 845×1521**（= 模板基准 `REF_SIZE`）。尺寸不一致也能跑（见
   [architecture.md 的窗口自适应](architecture.md#窗口自适应)），但长期跑建议固定。
3. **可以遮挡、可以不前台** —— 抓图走 `PrintWindow`，不是屏幕截图。
   想让点击也不抢鼠标就设 `[bot] input_mode = "post"`（消息点击），先用 `tools/maint/probe_postclick.py` 验一下。
4. 顶部约 77px 是微信自绘标题栏，裁模板时必须避开（见 [developing.md](developing.md)）。

## 配置 `config.toml`

```toml
[window]
title_keyword = "雷霆战机"        # 游戏窗口标题关键字
standard_width  = 845             # 每日首次启动用例要调成的客户区
standard_height = 1521
process_name = "WeChatAppEx"      # 排除浏览器里同名的标签页窗口
trim_top   = 32                   # 截屏留边：去掉标题栏
trim_rest  = 8                    # 去掉边框

[launch]
uri = "weixin://launchapplet/?app_id=wxae65611dd1391ed0"   # 留空 = 不自动拉起

[bot]
threshold     = 0.86              # 模板匹配阈值（误识别调高，找不到调低）
jitter_px     = 6                 # 拟人点击随机偏移
delay_min     = 0.12              # 点击后随机停顿（秒）
delay_max     = 0.35
step_timeout  = 10.0              # 单步等待界面出现
retry_interval = 1.5
dry_run       = false             # true = 只找图打日志，不点
```

> `[launch] uri` 是桌面快捷方式「雷霆战机：集结」的目标。留空则只认**已经开着**的窗口。

## 第一次跑

```bash
# 1) 先看计划（零点击、零消耗）
uv run python tools/cases/free_stamina.py --dry

# 2) 用 TUI 勾选批量跑（默认仍是 dry，真跑要再确认一次）
uv run python -m wbtui

# 3) 单条真跑
uv run python tools/cases/daily_start.py
```

**建议顺序**：`daily_start`（拉起游戏 → 调窗口 → 进首页）→ 其它每日用例。

## 交互外壳：wbtui

不想记用例名和开关时用 TUI：

```bash
uv run python -m wbtui
```

- 列出每日用例（用途 / 每日额度 / 开关，读 `wb/registry.py` 单一事实源）
- **↑↓** 移动、**空格**勾选（多选）、**a** 全选/清空、**Enter** 执行勾选、**A** 一键执行全部
- 默认走 **dry 演练**（零点击），真跑要再确认一次（会真实消耗每日次数）
- stderr 实时滚日志 → 每个用例出结果面板 → 批量跑完出**汇总面板**（成败 / code / 耗时 / dry / 中断）
- `s` 打开截图目录、`q` 退出；`Ctrl+C` 停当前用例（批量模式下会问是否继续队列）

实现上**不 import 用例**，而是以子进程跑 `--json` 命令 —— 与 AI 走同一条路径，人机不会漂移。
菜单是 `msvcrt` 按键循环（Windows 标准库，零新依赖）。

⭐ **插队**：跑用例时遇到「无尽挑战赛」弹窗不再关掉，而是**当场点「立即参加」**；
用例结束后批量跑器把「无尽模式-世界竞赛」**提前到下一位**先跑（请求经 `wb/nextup.py` 落盘
交给父进程；同一活动每日只自动参加一次，本批已跑过就不再重复烧 💎）。

## 给 AI / 脚本调用：`--json`

每个用例都支持 `--json`：**stdout 只输出一行 JSON**（人类日志全部走 stderr），字段冻结、只增不改：

```bash
uv run python tools/cases/void_rift.py --json             # 读 stdout 即可
uv run python tools/cases/void_rift.py --json --dry       # 零副作用演练也支持
uv run python tools/cases/void_rift.py --json 2>/dev/null # 只要结果，丢掉日志
```

```json
{"case": "void_rift", "title": "虚空裂隙-秘钥工坊（免费领取）", "ok": true, "code": 0,
 "dry": false, "dur": 41.2, "shots": ["vk_nothing.png"],
 "steps": [{"t": "免费不在槽位(已领/冷却/只有付费钮) → 留证收工", "ok": true}], "error": null}
```

| 字段 | 含义 |
| --- | --- |
| `ok` / `code` | 是否达成 / 退出码（见 [troubleshooting.md](troubleshooting.md#退出码)） |
| `dry` | 是否演练（零点击） |
| `dur` | 耗时（秒） |
| `shots` | 留证截图文件名（在 `shots/` 下） |
| `steps` | 关键语义节点（`⚠`/`✗` 开头 → `ok=false`）；失败路径同样有 JSON |
| `error` | 异常 / 超时 / 无窗口等原因，正常为 `null` |

## 常用命令

| 命令 | 用途 |
| --- | --- |
| `uv run python main.py check` | 环境自检（窗口 / 截屏 / 模板 / 配置） |
| `uv run python main.py snap [名]` | 截当前游戏画面到 `shots/` |
| `uv run python tools/cases/daily_start.py` | 每日第一条：拉起游戏 → 调窗口 → 进首页 → 关首充 → 领每日登录 |
| `uv run python -m wbtui` | 交互外壳（列用例 → 勾选 → 跑 → 实时日志 + 结果面板） |
| `uv run python tools/maint/docs.py` | 按 `wb/registry.py` 重写 README/docs 清单（`--check` 只校验） |
| `uv run python tools/selftest/smoke.py` | 静态检查（导入 / 注册表 / ruff 基线） |

退出码与失败排查见 [troubleshooting.md](troubleshooting.md)。
