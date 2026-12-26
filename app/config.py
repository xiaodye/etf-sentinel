from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_WEB_BASE_URL = "http://100.100.1.88:8765"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    feishu_app_id: str = ""
    feishu_app_secret: str = ""
    feishu_receive_id: str = ""
    feishu_receive_id_type: str = "open_id"
    feishu_web_base_url: str = DEFAULT_WEB_BASE_URL

    app_host: str = "0.0.0.0"
    app_port: int = 8765
    data_dir: str = "./data"
    poll_interval_seconds: int = 3
    auto_backfill_on_startup: bool = True

    @property
    def db_path(self) -> Path:
        p = Path(self.data_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p / "sentinel.db"


settings = Settings()

# 基准指数映射（东财 secid -> 指数信息）
BENCHMARK_INDICES: dict[str, dict[str, str]] = {
    "HS300": {"secid": "1.000300", "code": "000300", "name": "沪深300"},
    "SSE50": {"secid": "1.000016", "code": "000016", "name": "上证50"},
    "CSI500": {"secid": "1.000905", "code": "000905", "name": "中证500"},
    "CSI1000": {"secid": "1.000852", "code": "000852", "name": "中证1000"},
    "CHINEXT": {"secid": "0.399006", "code": "399006", "name": "创业板指"},
    "STAR50": {"secid": "1.000688", "code": "000688", "name": "科创50"},
    "A500": {"secid": "1.000510", "code": "000510", "name": "中证A500"},
    "SSE": {"secid": "1.000001", "code": "000001", "name": "上证指数"},
}

# 默认 11 只国家队（中央汇金）核心宽基 ETF 监控池
DEFAULT_WATCHLIST: list[dict[str, Any]] = [
    {"code": "510300", "name": "沪深300ETF华泰柏瑞", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5},
    {"code": "510310", "name": "沪深300ETF易方达", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.4},
    {"code": "510330", "name": "沪深300ETF华夏", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.3},
    {"code": "159919", "name": "沪深300ETF嘉实", "exchange": "SZ", "index_group": "HS300", "enabled": True, "weight": 1.3},
    {"code": "510050", "name": "上证50ETF华夏", "exchange": "SH", "index_group": "SSE50", "enabled": True, "weight": 1.4},
    {"code": "510500", "name": "中证500ETF南方", "exchange": "SH", "index_group": "CSI500", "enabled": True, "weight": 1.2},
    {"code": "512100", "name": "中证1000ETF南方", "exchange": "SH", "index_group": "CSI1000", "enabled": True, "weight": 1.2},
    {"code": "159845", "name": "中证1000ETF华夏", "exchange": "SZ", "index_group": "CSI1000", "enabled": True, "weight": 1.1},
    {"code": "159915", "name": "创业板ETF易方达", "exchange": "SZ", "index_group": "CHINEXT", "enabled": True, "weight": 1.2},
    {"code": "588000", "name": "科创50ETF华夏", "exchange": "SH", "index_group": "STAR50", "enabled": True, "weight": 1.1},
    {"code": "512050", "name": "A500ETF华夏", "exchange": "SH", "index_group": "A500", "enabled": True, "weight": 1.0},
]

# 大盘低波宽基分组（极速急拉/急跌采用更敏锐阈值；其余分组归入高弹性档）
LARGE_CAP_GROUPS: frozenset[str] = frozenset({"HS300", "SSE50", "A500"})

# 默认信号阈值配置（可在 Web 看板实时修改并持久落盘）
DEFAULT_THRESHOLDS: dict[str, Any] = {
    # 极速急拉/急跌快信号阈值（双轨 A）
    "enable_fast_push": True,
    "fast_pct_30s_large": 0.30,
    "fast_pct_60s_large": 0.45,
    "fast_pct_30s_high_beta": 0.50,
    "fast_pct_60s_high_beta": 0.75,
    "fast_vol_ratio": 2.0,
    "fast_min_amount_30s_wan": 300.0,
    "fast_min_amount_1m_wan": 500.0,
    "fast_resonance_window_sec": 60,
    "fast_cooldown_min": 4,
    "fast_open_guard_minutes": 3,
    "fast_open_guard_multiplier": 1.6,
    # 5分钟放量倍数阈值
    "warn_vol_ratio_5m": 3.0,
    "strong_vol_ratio_5m": 5.0,
    # 1分钟瞬时爆量倍数阈值
    "warn_vol_ratio_1m": 4.5,
    "strong_vol_ratio_1m": 7.5,
    # 最小绝对成交额门槛（万元），避免冷门时段误报
    "min_amount_5m_wan": 5000.0,
    "strong_amount_5m_wan": 15000.0,
    "min_amount_1m_wan": 2500.0,
    # 相对基准指数瞬时溢价/折价阈值（百分点，如 0.18 表示 +0.18%）
    "premium_threshold_pct": 0.18,
    # 5分钟大单/主力净流入异动门槛（万元）
    "big_flow_5m_wan": 3000.0,
    # 共振规则
    "resonance_window_sec": 180,
    "same_group_resonance_count": 2,   # 同指数（如沪深300组）≥2只同向异动 -> 强共振
    "cross_group_resonance_count": 3,  # 跨指数全池 ≥3只同向异动 -> 强共振
    # 开盘前 5 分钟（09:30~09:34）降敏系数
    "open_guard_minutes": 5,
    "open_guard_multiplier": 1.8,
    # 防刷屏冷却期（分钟，按买卖方向隔离）
    "warn_cooldown_min": 10,
    "strong_cooldown_min": 5,
    # 基线回看交易天数
    "baseline_days": 10,
    # 推送总开关
    "enable_warn_push": True,
    "enable_strong_push": True,
    "enable_close_report": True,
    "enable_preopen_share_report": True,
}
