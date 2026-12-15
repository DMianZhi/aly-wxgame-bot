<div align="center">

<img src="docs/assets/banner.svg" alt="wxgame-bot — 雷霆战机：集结 · 每日任务自动化" width="100%">

**把 PC 微信小游戏《雷霆战机：集结》每天 30 多条「点一下、领一下、看个广告」的重复劳动，交给一行命令。**

[![Platform](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D4?style=flat-square&logo=windows&logoColor=white)](docs/getting-started.md#环境要求)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![OpenCV](https://img.shields.io/badge/OpenCV-模板匹配-5C3EE8?style=flat-square&logo=opencv&logoColor=white)](docs/architecture.md)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue?style=flat-square)](LICENSE)
[![Selftests](https://img.shields.io/badge/离线自检-34%20套%20%C2%B7%20零消耗-4C8C4A?style=flat-square)](docs/cases.md)
[![PRs](https://img.shields.io/badge/PRs-welcome-ff69b4?style=flat-square)](docs/contributing.md)

**[快速开始](#-快速开始) · [界面](#-交互界面) · [用例](#-用例一览) · [设计要点](#-设计要点) · [文档](#-文档) · [FAQ](#-faq)**

</div>

> ⚠️ **仅供学习与自动化技术研究**。请遵守游戏用户协议，账号风险由使用者自行承担；
> 脚本刻意保留拟人参数（随机偏移 / 停顿），**不建议** 7×24 挂机。

---

## 📖 这是什么

一个**不注入、不 Hook、不改内存**的像素级自动化机器人：`PrintWindow` 抓窗口画面 →
OpenCV 模板匹配找按钮 → 拟人点击。对游戏来说，它就是一个坐在电脑前的人。

它解决的不是「怎么点」，而是**「怎么保证点对了」**：

- 🕵️ **看不见的东西不点** —— 每次点击前先判页面（`page()`），弹窗遮罩单独判层，判不出就停手；
- 🧮 **读数必须过物理常识** —— 体力回读要和「一次最多掉 15 点」对得上，对不上就重读，再不行停手；
- 🛡️ **花钱的操作有硬闸门** —— 例如「金币 ≠ 5538 绝不点快速进阶」，拦下零消耗，放过不可逆；
- 🧪 **每条分支都能离线验** —— 34 套自检用真帧回放 + 点击驱动状态机，**不碰游戏窗口、不烧每日次数**。

每一条判据背后都是踩过的坑，全部记在 [docs/case-notes.md](docs/case-notes.md) 里。

## 🚀 快速开始

```bash
git clone https://github.com/DMianZhi/aly-wxgame-bot.git
cd aly-wxgame-bot
uv sync                          # 依赖：Python 3.12+ / uv
uv run python main.py check      # 环境自检：依赖 · 配置 · 窗口 · 截屏
uv run python -m wbtui           # 打开 TUI，勾选要跑的用例（默认 dry，零点击）
```

跑起来大概是这样：

```text
[ok] 依赖导入
[ok] 配置: threshold=0.86, dry_run=False
[ok] 窗口: 客户区 845x1521 @(0,0)  句柄 920096
[ok] 截屏: 845x1521 (PrintWindow)

$ uv run python tools/cases/free_stamina.py
[12:04:01] 当前页面: HOME
[12:04:02] 点击 体力入口(stamina_entry) @(47,135) score=0.985
[12:04:04] 广告流程: 开播 → ad_rewarded(0.93) → 关闭 → 领取
[12:04:41] 今日免费次数已用完 → 正常结束
[12:04:42] 结束 code=0
```

> 第一次跑之前请先看 **[docs/getting-started.md](docs/getting-started.md)**：微信窗口怎么摆、`config.toml` 每一项怎么调。

## 🖥️ 交互界面

不想记用例名和开关？`uv run python -m wbtui`：

<img src="docs/assets/tui-demo.png" alt="wbtui 界面" width="820">

| 按键 | 作用 | 按键 | 作用 |
|---|---|---|---|
| `↑` `↓` | 移动光标 | `空格` | 勾选 / 取消 |
| `Enter` | 执行勾选 | `A` | 一键执行全部 |
| `a` | 全选 / 清空 | `s` | 打开截图目录 |
| `q` | 退出 | `Ctrl+C` | 停当前用例 |

默认走 **dry 演练**（零点击），真跑要再确认一次；批量跑完出汇总面板（成败 / code / 耗时 / 中断）。

## ✨ 特性

| | 说明 |
|---|---|
| 🖼️ **可遮挡、可不抢鼠标** | 截屏走 `PrintWindow`（不用屏幕截图）；点击默认走真实光标（要前台），设 `[bot] input_mode = "post"` 改走消息点击就不动鼠标、不抢前台 —— 但窗口**不能完全**被盖住（Chromium 全遮时会丢鼠标消息） |
| 📐 **窗口尺寸自适应** | 601×977 ~ 900×1400 都能匹配（重采样回基准 845×1521，落点误差 ≤1px） |
| 🧪 **34 套离线自检** | 真帧回放 + 点击驱动状态机，**零消耗**验证每条分支，不烧每日次数 |
| 🤖 **给 AI 的 JSON 契约** | 每个用例 `--json` 只往 stdout 打**一行**结构化结果，字段冻结、只增不改 |
| 🔁 **断点友好** | 「今天已领完」照常 code=0；失败必留证（截图名 = 失败原因） |
| 🧩 **一个用例一个文件** | 单条可 `--dry` 只出计划；注册表是清单的唯一事实源，文档自动同步 |

## 📦 用例一览

<!-- BEGIN:OVERVIEW -->
| 分组 | 数量 | 目录 | 说明 |
|---|---|---|---|
| **每日用例** | 31 | `tools/cases/` | 每天要跑的任务，一条命令跑完一个页面的全部领取/战斗 |
| **裁剪工具** | 26 | `tools/crop/` | 按页面重裁模板图并自检区分度（改坐标后跑一次即可整页重裁） |
| **测试/自检** | 35 | `tools/selftest/` | 离线回放真帧，**零消耗**验证每条分支（不碰游戏窗口） |
| **维护工具** | 17 | `tools/maint/` | 探针 / 采集 / 构建类一次性工具 |

另有 **323 张**模板图（`templates/`）与自检真帧库（`fixtures/`）。
<!-- END:OVERVIEW -->

完整清单（用途 / 每日额度 / 开关 / 实现要点）见 **[docs/cases.md](docs/cases.md)**。

## 🧠 设计要点

<table>
<tr><td width="50%" valign="top">

**① 判页面，再动手**

```python
if page(sc) != HOME:
    sc.shot("not_home")     # 留证
    return False            # 停手，绝不瞎点
```

半透明弹窗会**压暗**底下的页面（标志仍能拿 0.99 分），
所以判层顺序永远是 **弹窗 → 页面**。

</td><td width="60%" valign="top">

**② 读数要过物理常识**

一次扫荡最多掉 15 点体力 → 回读必须落在 `[推算-15, 推算+1]`。
落不进去就重读；重读仍矛盾 → 停手（`implausible`），**绝不按错数继续**。

</td></tr>
<tr><td valign="top">

**③ 花钱前设硬闸门**

「金币 ≠ 5538 → 不点快速进阶」。拦下 = 少进阶一行，零消耗；
放过 = 一次性烧光整管经验。

</td><td valign="top">

**④ 自检必须零消耗**

真帧 + 点击驱动状态机，断言「点了哪、没点哪」。
新增用例必须带自检——**没有自检的修复等于没修**。

</td></tr>
</table>

细节：[架构](docs/architecture.md) · [踩坑笔记](docs/case-notes.md) · [开发指南](docs/developing.md)

## 🧪 质量

```bash
uv run python tools/selftest/smoke.py        # 静态检查：导入 / 注册表 / docstring 计数 / ruff 基线
uv run python tools/maint/docs.py --check    # 文档与注册表是否同步
uv run python tools/selftest/clear_stamina_selftest.py   # 单条用例的离线回放
```

CI 在 `windows-latest` 上跑上面三条（见 [.github/workflows/ci.yml](.github/workflows/ci.yml)），PR 自动拦。

## 📚 文档

| 文档 | 写给谁 | 内容 |
|---|---|---|
| **[快速开始](docs/getting-started.md)** | 第一次用 | 环境要求、安装、摆窗口、`config.toml`、TUI、`--json` 契约、常用命令 |
| **[架构](docs/architecture.md)** | 想读懂代码 | 分层架构、目录树、一次点击的生命周期、窗口自适应与坐标口径、物理校验、退出码 |
| **[用例清单](docs/cases.md)** | 查功能 | 31 用例 + 26 裁剪 + 34 自检 + 16 维护（自动生成） |
| **[踩坑笔记](docs/case-notes.md)** | 维护用例 | 每条用例「为什么这么判」、哪些假成功 / 误拦踩过 |
| **[开发指南](docs/developing.md)** | 想加功能 | 新增用例、模板三条铁律、写离线自检、留证命名、提交前检查清单 |
| **[排障](docs/troubleshooting.md)** | 跑挂了 | 退出码、常见失败、日志怎么读、紧急停止 |
| **[贡献指南](docs/contributing.md)** | 想提 PR | 流程、代码风格、**脱敏与隐私**注意 |

## ❓ FAQ

<details>
<summary><b>为什么窗口被遮挡、不在前台也能跑？</b></summary>

抓图走 `PrintWindow` 抓客户区，不是屏幕截图，所以窗口可以叠在别的窗口下面（**不能最小化**，最小化后抓到空白）。

点击是另一回事：默认走真实光标（`input_mode = "cursor"`），每一下都会把游戏提到前台、挪走鼠标。
想要「边跑边用电脑」就把 `config.toml` 里的 `[bot].input_mode` 改成 `"post"`（消息点击），
它不移动光标、不抢前台 —— 代价是窗口**不能完全**被盖住（Chromium 内核全遮时会丢掉鼠标消息），
切换前先跑 `uv run python tools/maint/probe_postclick.py` 确认游戏认这条通道。
</details>

<details>
<summary><b>广告没播出来，一直卡在「广告流程超预算」怎么办？</b></summary>

这是微信侧没有广告填充（限流 / 当天额度用完），**不是代码问题**。等一会儿再跑，或当天跳过这条。
详见 [排障 · 广告播不出来](docs/troubleshooting.md#广告播不出来最常见)。
</details>

<details>
<summary><b>某个按钮一直差一点点（0.6~0.7），但截图看明明是它？</b></summary>

模板过时了（游戏更新 / 换机器缩放）。用真帧重裁模板，**不要降阈值** —— 降阈值会引入误命中。
见 [开发指南 · 模板裁剪](docs/developing.md#模板裁剪)。
</details>

<details>
<summary><b>跑一轮要多久？会不会被封号？</b></summary>

全量 31 条约 1.5~2.5 小时（主要耗在广告 7~40s/次、战斗局内 30~80s/场）。
脚本保留拟人参数与随机停顿，但**封号风险自担**，不建议 7×24 挂机。
</details>

## ⚠️ 免责声明

本项目仅用于 **Windows 窗口自动化 / 图像识别的技术研究**。使用本工具可能违反游戏的用户协议，
由此产生的一切后果（包括但不限于账号封禁、虚拟财产损失）由使用者自行承担。
仓库中的游戏截图仅用于界面元素定位与回归测试，相关美术与商标权利归游戏厂商所有。

## 📄 许可证

[Apache License 2.0](LICENSE) © 2026 DMianZhi

- 商用 / 修改 / 再分发都可以，**保留版权与许可声明**即可（见 [NOTICE](NOTICE)）；
- 修改过的文件需**注明已修改**；含**明示的专利授权**（被起诉专利侵权时自动终止）；
- 不授予商标权；游戏美术 / 角色形象的权利归游戏厂商，不在本协议范围内。

<div align="center">

如果这个项目帮你省下了每天那半小时，点个 ⭐ 就是最好的支持。

</div>
