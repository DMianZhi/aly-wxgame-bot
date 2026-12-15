"""配置加载：config.toml -> BotConfig。"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = APP_DIR / "templates"
SHOTS_DIR = APP_DIR / "shots"


@dataclass
class BotConfig:
    title_keyword: str
    process_name: str
    trim_top: int
    trim_rest: int
    threshold: float
    jitter_px: int
    delay_min: float
    delay_max: float
    step_timeout: float
    retry_interval: float
    dry_run: bool
    standard_w: int = 845          # 每日首次启动用例的标准客户区宽（= REF_SIZE）
    standard_h: int = 1521
    launch_uri: str = ""            # PC 微信小游戏启动协议；空 = 不自动拉起
    input_mode: str = "cursor"      # 点击通道: "post" = 消息点击(不动光标/不抢前台)


def load(path: Path | None = None) -> BotConfig:
    p = path or (APP_DIR / "config.toml")
    with open(p, "rb") as f:
        d = tomllib.load(f)
    w = d["window"]
    b = d["bot"]
    return BotConfig(
        title_keyword=str(w["title_keyword"]),
        process_name=str(w.get("process_name", "")),
        trim_top=int(w["trim_top"]),
        trim_rest=int(w["trim_rest"]),
        threshold=float(b["threshold"]),
        jitter_px=int(b["jitter_px"]),
        delay_min=float(b["delay_min"]),
        delay_max=float(b["delay_max"]),
        step_timeout=float(b["step_timeout"]),
        retry_interval=float(b["retry_interval"]),
        dry_run=bool(b["dry_run"]),
        standard_w=int(w.get("standard_width", 845)),
        standard_h=int(w.get("standard_height", 1521)),
        launch_uri=str(d.get("launch", {}).get("uri", "")),
        input_mode=str(b.get("input_mode", "cursor")),
    )


def TEMPLATE_PATH(name: str) -> Path:
    """模板图片路径: templates/<name>.png"""
    return TEMPLATES_DIR / f"{name}.png"


# 全局配置单例：导入即加载，启动时尽早暴露配置错误
CONF = load()
