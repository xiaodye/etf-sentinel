from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


def code_to_em_secid(code: str, exchange: str | None = None) -> str:
    is_sh = (exchange == "SH") if exchange else code.startswith(("5", "6"))
    prefix = "1" if is_sh else "0"
    return f"{prefix}.{code}"


def estimate_net_flow_yi(delta_wan: float, close_price: float) -> float | None:
    if close_price <= 0:
        return None
    return round(delta_wan * close_price / 10000.0, 2)


class WatchlistItem(BaseModel):
    code: str
    name: str
    exchange: Literal["SH", "SZ"]
    index_group: str = "HS300"
    enabled: bool = True
    weight: float = 1.0

    @property
    def em_secid(self) -> str:
        return code_to_em_secid(self.code, self.exchange)

    @property
    def market_code(self) -> str:
        prefix = "sh" if self.exchange == "SH" else "sz"
        return f"{prefix}{self.code}"


class RealtimeQuote(BaseModel):
    code: str
    name: str
    exchange: str
    index_group: str = ""
    price: float = 0.0
    pre_close: float = 0.0
    open_price: float = 0.0
    high: float = 0.0
    low: float = 0.0
    pct_chg: float = 0.0
    volume: float = 0.0                     # 股/份
    amount: float = 0.0                     # 当日累计成交额（元）
    main_net_inflow: float | None = None    # 东财主力净流入（元，未获取时为 None）
    super_large_inflow: float | None = None
    large_inflow: float | None = None
    main_ratio_pct: float | None = None
    outer_vol: float | None = None          # 腾讯外盘（主动买手数，新浪兜底时为 None）
    inner_vol: float | None = None          # 腾讯内盘（主动卖手数，新浪兜底时为 None）
    bid5_amount_wan: float = 0.0            # 五档委买挂单总额（万元）
    ask5_amount_wan: float = 0.0            # 五档委卖挂单总额（万元）
    benchmark_pct: float = 0.0              # 跟踪基准指数涨跌幅（%）
    rel_premium_pct: float = 0.0            # 相对基准溢价（etf_pct - benchmark_pct）
    quote_source: Literal["tencent", "sina"] = "tencent"
    main_flow_status: Literal["live", "stale", "unavailable"] = "unavailable"
    main_flow_updated_at: str = ""
    source: str = "tencent"
    timestamp: str = Field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

    # 运行时由 detector 填充的短时指标
    pct_30s: float = 0.0
    pct_60s: float = 0.0
    amount_30s_wan: float = 0.0
    vol_ratio_30s: float = 0.0
    amount_1m_wan: float = 0.0
    amount_5m_wan: float = 0.0
    vol_ratio_1m: float = 0.0
    vol_ratio_5m: float = 0.0
    baseline_days_count: int = 0
    flow_delta_5m_wan: float | None = None
    outer_inner_delta_5m: float | None = None
    signal_level: str = "NORMAL"            # NORMAL / WARN / STRONG
    signal_direction: str = "NEUTRAL"       # BUY / SELL / NEUTRAL


class AlertRecord(BaseModel):
    id: int | None = None
    ts: str
    trade_date: str
    level: Literal["WARN", "STRONG", "HEALTH"]
    direction: Literal["BUY", "SELL", "NEUTRAL"]
    category: Literal[
        "SINGLE",
        "GROUP_RESONANCE",
        "CROSS_RESONANCE",
        "FAST_SINGLE",
        "FAST_RESONANCE",
        "SYSTEM",
    ]
    index_group: str = ""
    codes: list[str] = Field(default_factory=list)
    title: str
    summary: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    pushed: bool = False
    push_error: str = ""


class DegradedItem(BaseModel):
    code: Literal[
        "eastmoney_unavailable",
        "baseline_insufficient",
        "quote_degraded",
        "shares_attention",
    ]
    severity: Literal["warning", "info"] = "warning"
    label: str
    detail: str


class DailyShareRecord(BaseModel):
    trade_date: str
    code: str
    name: str
    exchange: str
    index_group: str
    total_shares_wan: float              # 总份额（万份）
    share_change_wan: float | None = None  # 较前一日份额变化（万份，首日或跨日缺口为 None）
    close_price: float = 0.0
    pct_chg: float = 0.0
    turnover_yi: float = 0.0             # 当日成交额（亿元）
    est_net_flow_yi: float | None = None # 估算净申赎金额（亿元，首日/缺口/缺价为 None）
    delta_status: Literal["ok", "first", "gap", "no_price"] = "ok"
    source: str = ""
