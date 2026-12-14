# 贡献指南

> 欢迎 Issue / PR。这个项目是「真机一条一条磨出来」的，**踩坑笔记比代码更值钱**。

## 开发环境

```bash
uv sync
uv run python main.py check
uv run python tools/selftest/smoke.py
```

## 提交前必须绿的三项

```bash
uv run python tools/selftest/smoke.py        # 导入 / 注册表 / docstring 计数 / ruff 基线
uv run python tools/maint/docs.py --check    # 文档与 wb/registry.py 是否同步
uvx ruff check wb tools                      # 静态检查
```

改了哪条用例，就把它的 `tools/selftest/<case>_selftest.py` 一起跑绿。

## 代码风格

- 配置（ruff）在 `pyproject.toml`：`line-length = 110`，只收**会真出错**的规则。
  本项目大量界面探针刻意写 `try/except/pass`、宽捕获 `Exception`（取不到就算了），
  所以**不启用** `S110` / `BLE001` / `PLW` 系列 —— 别为了消警告去改这些。
- 中文注释，写「**为什么**」而不是「做了什么」。踩过的坑、为什么这么判，都写进注释。
- 用例不直接调 `cv2` / `pywinauto`，走 `wb/kit.Screen` 门面（否则离线自检没法跑）。

## 新增用例 / 模板

见 [developing.md](developing.md)：新增用例 → 注册表 → 文档 → 自检 → 实跑，
以及模板的三条铁律（避开 77px 标题栏 / 裁到能区分 / 用 `_v2` 变体而不是降阈值）。

## ⚠️ 脱敏与隐私（提 PR 前务必看）

游戏截图里**经常带着别人的信息**，这个仓库是要公开的：

| 目录 | 是否入库 | 注意 |
|---|---|---|
| `shots/` | ❌ 已 gitignore | 体积 GB 级 + 真机画面 |
| `fixtures/` | ✅ 入库 | **提 PR 前逐张过目**：好友页、分享页、排行榜、聊天/弹幕区常常含**他人微信昵称与头像** |
| `templates/` | ✅ 入库 | 只应该是按钮/图标的小图，别把整屏截图裁进来 |
| `logs/` | ❌ 已 gitignore | 可能含窗口标题、账号 UID |

- 提 PR 前跑一遍：`git status` 看有没有误加的 `shots/`、`logs/`、个人配置；
- 含昵称/头像的帧，**裁掉或打码**再入库（`wb/croplab.py` 出的 montage 也会带原图，别直接提交）；
- 别提交任何 `token` / `cookie` / 微信账号信息。

## 提交信息

```
fix(用例名): 一句话说清现象

为什么错（证据：日志/留证帧名）、怎么改、验证结果（自检 N/N、实跑通过）。
```

类型：`feat` / `fix` / `refactor` / `docs` / `test` / `chore`。

## Issue 模板建议

- **环境**：Windows 版本 / 微信版本 / 窗口客户区尺寸（`main.py check` 的输出）
- **命令**：跑了哪条、带什么参数
- **日志**：`logs/<prefix>_*.log` 最后 20 行
- **留证**：`shots/` 里对应的截图（**记得先脱敏**）

## 许可证

提交即表示同意以 [Apache License 2.0](../LICENSE) 协议发布你的贡献
（即默认你拥有所提交内容的权利，并授权本项目以该协议分发）。
