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
    poll_interval_seconds: float = 2.0
    auto_backfill_on_startup: bool = True

    @property
    def db_path(self) -> Path:
        p = Path(self.data_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p / "sentinel.db"


settings = Settings()

# 基准指数映射（标准沪深 market_code -> 指数信息；部分无沪深6位指数代码的品种通过 proxy_group 复用近似基准）
BENCHMARK_INDICES: dict[str, dict[str, str]] = {
    "HS300": {"market_code": "sh000300", "code": "000300", "name": "沪深300"},
    "SSE50": {"market_code": "sh000016", "code": "000016", "name": "上证50"},
    "CSI500": {"market_code": "sh000905", "code": "000905", "name": "中证500"},
    "CSI1000": {"market_code": "sh000852", "code": "000852", "name": "中证1000"},
    "CHINEXT": {"market_code": "sz399006", "code": "399006", "name": "创业板指"},
    "STAR50": {"market_code": "sh000688", "code": "000688", "name": "科创50"},
    "SZ100": {"market_code": "sz399330", "code": "399330", "name": "深证100"},
    "SSE180": {"market_code": "sh000010", "code": "000010", "name": "上证180"},
    "SSE180FIN": {"market_code": "sh000018", "code": "000018", "name": "180金融"},
    "CSI800": {"market_code": "sh000906", "code": "000906", "name": "中证800"},
    "MSCIA50": {"market_code": "", "code": "", "name": "MSCI中国A50", "proxy_group": "HS300"},
    "SSE": {"market_code": "sh000001", "code": "000001", "name": "上证指数"},
}

# 四大股指期货主力连续合约映射（新浪免费辅助源）
INDEX_FUTURES_MAP: dict[str, dict[str, str]] = {
    "HS300": {"symbol": "IF0", "sina_code": "nf_IF0", "name": "沪深300期指"},
    "SSE50": {"symbol": "IH0", "sina_code": "nf_IH0", "name": "上证50期指"},
    "CSI500": {"symbol": "IC0", "sina_code": "nf_IC0", "name": "中证500期指"},
    "CSI1000": {"symbol": "IM0", "sina_code": "nf_IM0", "name": "中证1000期指"},
}

# 旧版默认 11 只标的顺序（用于自动无痛升级未自定义过的本地数据库）
LEGACY_DEFAULT_WATCHLIST_CODES: tuple[str, ...] = (
    "510300",
    "510310",
    "510330",
    "159919",
    "510050",
    "510500",
    "512100",
    "159845",
    "159915",
    "588000",
    "512050",
)

# 默认 24 只国家队核心宽基 ETF 监控池（23 只中央汇金投资/资产年报持仓实锤 + 588000 科创50龙头）
DEFAULT_WATCHLIST: list[dict[str, Any]] = [
    # 沪深300（4只，绝对主力）
    {"code": "510300", "name": "沪深300ETF华泰柏瑞", "exchange": "SH", "index_group": "HS300", "role": "leader", "enabled": True, "weight": 1.5},
    {"code": "510310", "name": "沪深300ETF易方达", "exchange": "SH", "index_group": "HS300", "role": "secondary", "enabled": True, "weight": 1.4},
    {"code": "510330", "name": "沪深300ETF华夏", "exchange": "SH", "index_group": "HS300", "role": "secondary", "enabled": True, "weight": 1.3},
    {"code": "159919", "name": "沪深300ETF嘉实", "exchange": "SZ", "index_group": "HS300", "role": "secondary", "enabled": True, "weight": 1.3},
    # 上证50（2只）
    {"code": "510050", "name": "上证50ETF华夏", "exchange": "SH", "index_group": "SSE50", "role": "leader", "enabled": True, "weight": 1.4},
    {"code": "510100", "name": "上证50ETF易方达", "exchange": "SH", "index_group": "SSE50", "role": "secondary", "enabled": True, "weight": 1.2},
    # 中证500（3只）
    {"code": "510500", "name": "中证500ETF南方", "exchange": "SH", "index_group": "CSI500", "role": "leader", "enabled": True, "weight": 1.2},
    {"code": "512500", "name": "中证500ETF华夏", "exchange": "SH", "index_group": "CSI500", "role": "secondary", "enabled": True, "weight": 1.1},
    {"code": "159922", "name": "中证500ETF嘉实", "exchange": "SZ", "index_group": "CSI500", "role": "secondary", "enabled": True, "weight": 1.1},
    # 中证1000（4只，小盘维稳四大金刚）
    {"code": "512100", "name": "中证1000ETF南方", "exchange": "SH", "index_group": "CSI1000", "role": "leader", "enabled": True, "weight": 1.2},
    {"code": "159845", "name": "中证1000ETF华夏", "exchange": "SZ", "index_group": "CSI1000", "role": "secondary", "enabled": True, "weight": 1.1},
    {"code": "560010", "name": "中证1000ETF广发", "exchange": "SH", "index_group": "CSI1000", "role": "secondary", "enabled": True, "weight": 1.1},
    {"code": "159629", "name": "中证1000ETF富国", "exchange": "SZ", "index_group": "CSI1000", "role": "secondary", "enabled": True, "weight": 1.1},
    # 创业板（3只）
    {"code": "159915", "name": "创业板ETF易方达", "exchange": "SZ", "index_group": "CHINEXT", "role": "leader", "enabled": True, "weight": 1.2},
    {"code": "159952", "name": "创业板ETF广发", "exchange": "SZ", "index_group": "CHINEXT", "role": "secondary", "enabled": True, "weight": 1.0},
    {"code": "159977", "name": "创业板ETF天弘", "exchange": "SZ", "index_group": "CHINEXT", "role": "secondary", "enabled": True, "weight": 1.0},
    # 科创50（3只：汇金重仓 588080/588050 + 龙头 588000）
    {"code": "588080", "name": "科创50ETF易方达", "exchange": "SH", "index_group": "STAR50", "role": "secondary", "enabled": True, "weight": 1.2},
    {"code": "588000", "name": "科创50ETF华夏", "exchange": "SH", "index_group": "STAR50", "role": "leader", "enabled": True, "weight": 1.1},
    {"code": "588050", "name": "科创50ETF工银", "exchange": "SH", "index_group": "STAR50", "role": "secondary", "enabled": True, "weight": 1.0},
    # 其他宽基 / 战略指数（5只，单标战略宽基组均标为 secondary）
    {"code": "159901", "name": "深证100ETF易方达", "exchange": "SZ", "index_group": "SZ100", "role": "secondary", "enabled": True, "weight": 1.0},
    {"code": "510180", "name": "上证180ETF华安", "exchange": "SH", "index_group": "SSE180", "role": "secondary", "enabled": True, "weight": 1.0},
    {"code": "510230", "name": "上证180金融ETF国泰", "exchange": "SH", "index_group": "SSE180FIN", "role": "secondary", "enabled": True, "weight": 1.0},
    {"code": "515800", "name": "中证800ETF汇添富", "exchange": "SH", "index_group": "CSI800", "role": "secondary", "enabled": True, "weight": 1.0},
    {"code": "560050", "name": "中国A50ETF汇添富", "exchange": "SH", "index_group": "MSCIA50", "role": "secondary", "enabled": True, "weight": 1.0},
]

DEFAULT_WATCHLIST_ROLES: dict[str, str] = {
    item["code"]: str(item["role"]) for item in DEFAULT_WATCHLIST
}

# 大盘低波宽基分组（极速急拉/急跌采用更敏锐阈值；其余分组归入高弹性档）
LARGE_CAP_GROUPS: frozenset[str] = frozenset(
    {"HS300", "SSE50", "SSE180", "SSE180FIN", "CSI800", "MSCIA50", "A500"}
)

# 默认信号阈值配置（可在 Web 看板实时修改并持久落盘）
DEFAULT_THRESHOLDS: dict[str, Any] = {
    # 轨道 2 极速行情雷达阈值（30s/60s，流动性自适应成交保底 + 自动归因）
    "enable_radar_resonance_push": True,
    "enable_radar_single_push": False,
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
    # 最小绝对成交额门槛（万元，按主龙头 / 汇金次龙头区分）
    "min_amount_5m_wan": 5000.0,
    "strong_amount_5m_wan": 15000.0,
    "min_amount_1m_wan": 2500.0,
    "secondary_min_amount_5m_wan": 1500.0,
    "secondary_strong_amount_5m_wan": 4500.0,
    "secondary_min_amount_1m_wan": 600.0,
    # 轨道 1 国家队指纹五维置信度评分线（0–100）
    "nt_warn_score": 55,
    "nt_strong_score": 78,
    # 相对基准指数瞬时溢价/折价阈值（百分点，如 0.18 表示 +0.18%）
    "premium_threshold_pct": 0.18,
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
    # 基线回看交易天数（中位数健壮基线，可配置范围 5–30）
    "baseline_days": 15,
    # 推送总开关（V2 高信噪比默认：轨道 1 默认仅推强信号/共振，单只线索仅落库上看板）
    "enable_nt_strong_push": True,
    "enable_nt_warn_push": False,
    "enable_warn_push": True,
    "enable_strong_push": True,
    "enable_close_report": True,
    "enable_preopen_share_report": True,
}
