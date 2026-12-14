<div align="center">

# 雷霆战机：集结 · 每日任务自动化

**wxgame-bot** —— `PrintWindow` 截屏 + OpenCV 模板匹配 + 拟人点击，
把 PC 微信小游戏里每天那 30 多条「点一下、领一下、看个广告」的重复劳动全自动跑完。

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D4?logo=windows&logoColor=white)](docs/getting-started.md#环境要求)
[![OpenCV](https://img.shields.io/badge/OpenCV-模板匹配-5C3EE8?logo=opencv&logoColor=white)](docs/architecture.md)
[![Selftests](https://img.shields.io/badge/离线自检-33%20套-4C8C4A)](docs/cases.md)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

</div>

> ⚠️ **仅供学习与自动化技术研究**。请遵守游戏用户协议，账号风险由使用者自行承担；
> 脚本刻意保留拟人参数（随机偏移/停顿），**不建议** 7×24 挂机。

---

## ✨ 特点

| | 说明 |
|---|---|
| 🖼️ **窗口被遮挡也能跑** | 全程 `PrintWindow` 截屏，不抢鼠标、不占前台 —— 可以边跑边干别的 |
| 📐 **窗口尺寸自适应** | 601×977 ~ 900×1400 都能匹配（重采样回基准 845×1521，落点误差 ≤1px） |
| 🧪 **33 套离线自检** | 真帧回放 + 点击驱动状态机，**零消耗**验证每条分支，不烧每日次数 |
| 🤖 **给 AI 的 JSON 契约** | 每个用例 `--json` 只往 stdout 打**一行**结构化结果，字段冻结、只增不改 |
| 🖥️ **TUI 外壳** | 菜单勾选批量跑，实时日志 + 结果面板，默认 dry 演练 |
| 🛡️ **安全闸门** | 花钱类操作有硬闸门（如「金币≠5538 绝不点快速进阶」），宁拦不放 |
| 🔍 **读数必须过物理常识** | 体力/数量回读要与「一次最多掉多少」对得上，对不上就重读、再不行停手 |

## 🚀 快速开始

```bash
git clone https://github.com/DMianZhi/aly-wxgame-bot.git
cd aly-wxgame-bot
uv sync                            # 装依赖（Python 3.12+ / uv）
uv run python main.py check        # 环境自检：依赖 / 配置 / 窗口 / 截屏
uv run python -m wbtui             # 打开 TUI，勾选要跑的用例（默认 dry 零点击）
```

第一次跑之前，请先看 **[docs/getting-started.md](docs/getting-started.md)**（微信窗口怎么摆、`config.toml` 怎么调）。

## 📦 用例一览

<!-- BEGIN:OVERVIEW -->
| 分组 | 数量 | 目录 | 说明 |
|---|---|---|---|
| **每日用例** | 31 | `tools/cases/` | 每天要跑的任务，一条命令跑完一个页面的全部领取/战斗 |
| **裁剪工具** | 26 | `tools/crop/` | 按页面重裁模板图并自检区分度（改坐标后跑一次即可整页重裁） |
| **测试/自检** | 34 | `tools/selftest/` | 离线回放真帧，**零消耗**验证每条分支（不碰游戏窗口） |
| **维护工具** | 16 | `tools/maint/` | 探针 / 采集 / 构建类一次性工具 |

另有 **323 张**模板图（`templates/`）与自检真帧库（`fixtures/`）。
<!-- END:OVERVIEW -->

完整清单（用途 / 每日额度 / 开关 / 实现要点）见 **[docs/cases.md](docs/cases.md)**。

## 🧭 文档导航

| 文档 | 写给谁 | 内容 |
|---|---|---|
| **[docs/getting-started.md](docs/getting-started.md)** | 第一次用 | 环境要求、安装、`config.toml`、TUI、`--json` 契约、常用命令 |
| **[docs/architecture.md](docs/architecture.md)** | 想读懂代码 | 分层架构、目录结构、窗口自适应与坐标口径、判层 / 留证 / 物理校验 |
| **[docs/cases.md](docs/cases.md)** | 查功能 | 31 条每日用例 + 26 个裁剪工具 + 33 套自检 + 16 个维护工具（自动生成） |
| **[docs/case-notes.md](docs/case-notes.md)** | 维护用例 | 各用例踩过的坑：为什么这么判、哪些假成功/误拦踩过 |
| **[docs/developing.md](docs/developing.md)** | 想加功能 | 新增用例、重裁模板、写离线自检、提交前检查清单 |
| **[docs/troubleshooting.md](docs/troubleshooting.md)** | 跑挂了 | 退出码、常见失败、日志怎么读、紧急停止 |
| **[docs/contributing.md](docs/contributing.md)** | 想提 PR | 贡献流程、代码风格、**脱敏与隐私**注意 |

## 🏗️ 工作原理（一段话）

```
┌──────────┐   PrintWindow    ┌──────────┐   模板匹配    ┌──────────┐
│ 微信小游戏 ├─────────────────▶│ 客户区帧  ├──────────────▶│ 命中坐标  │
│  (845×1521)│  窗口被遮挡也行   │ (BGR)    │  灰度优先+色彩校验 │ + 分数   │
└──────────┘                  └──────────┘              └────┬─────┘
                                                             │ 拟人点击
┌──────────────────────────────────────────────────────────────▼──────┐
│ 用例脚本 tools/cases/*.py                                            │
│   页面判定 page() → 分支动作 → 留证截图 → --json 一行结果             │
└──────────────────────────────────────────────────────────────────────┘
```

- **不注入、不 Hook、不改游戏**：只是「看屏幕 → 动鼠标」，对游戏而言就是一个人在点。
- **每次点击前先判页面**（`page()`），所有弹窗/遮罩都单独判层 —— 宁可停手也不瞎点。
- **花钱/消耗操作前有硬闸门**，拦下 = 零消耗；放过 = 不可逆。
- 详细设计见 [docs/architecture.md](docs/architecture.md)。

## 🧪 离线自检

```bash
uv run python tools/selftest/smoke.py                    # 静态检查：导入 / 注册表 / ruff 基线
uv run python tools/selftest/clear_stamina_selftest.py   # 单个用例的离线回放
```

自检全部基于 `fixtures/` 里的真帧（`shots/` 只是运行产物，不入库），
**不碰游戏窗口、不消耗任何次数**。

## 🙏 致谢

这个项目是在一台真机上一条用例一条用例磨出来的：每条纹路、每个「按钮淡入要点两下」的坑，
都留在 [docs/case-notes.md](docs/case-notes.md) 里。欢迎提 Issue 分享你遇到的坑。

## ⚠️ 风险提示

小游戏对脚本有风控检测（点击过于规律、全天在线等）。建议只在你平时玩的时段运行，
保持拟人参数（随机偏移/停顿）开启，**封号风险自担**。

## 📄 许可证

[Apache License 2.0](LICENSE) © 2026 DMianZhi

- 商用 / 修改 / 再分发都可以，**保留版权声明与许可声明**即可（见 [NOTICE](NOTICE)）；
- 修改过的文件需**注明已修改**；
- 含**明示的专利授权**（被起诉专利侵权时自动终止）；
- 不授予商标权；游戏美术/角色形象的权利归游戏厂商，不在本协议范围内。
