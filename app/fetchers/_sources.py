from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import time
from typing import Any, AsyncIterator, NamedTuple, TypedDict

import httpx

logger = logging.getLogger(__name__)

EM_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
EM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
    "Connection": "close",
}

TENCENT_FQKLINE_URL = "https://ifzq.gtimg.cn/appstock/app/fqkline/get"
TENCENT_MKLINE_URL = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
TENCENT_MINUTE_URL = "https://ifzq.gtimg.cn/appstock/app/minute/query"
TENCENT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://gu.qq.com/",
}

# 东方财富统一 30 分钟长周期熔断冷却（实时与历史共享），减少不可达网络下的无效探测压力
EM_COOLDOWN_SEC: float = 1800.0
EM_FAILURE_THRESHOLD: int = 2
_em_consecutive_failures: int = 0
_em_cooldown_until: float = 0.0


def is_eastmoney_available(now_ts: float | None = None) -> bool:
    return (time.time() if now_ts is None else now_ts) >= _em_cooldown_until


def record_eastmoney_success() -> None:
    global _em_consecutive_failures, _em_cooldown_until
    _em_consecutive_failures = 0
    _em_cooldown_until = 0.0


def record_eastmoney_failure(
    duration_sec: float = EM_COOLDOWN_SEC, *, immediate: bool = False
) -> None:
    global _em_consecutive_failures, _em_cooldown_until
    _em_consecutive_failures += 1
    if immediate or _em_consecutive_failures >= EM_FAILURE_THRESHOLD:
        _em_cooldown_until = time.time() + duration_sec
        logger.warning(
            "Eastmoney failed %d times consecutively, cooling down for %.0fs",
            _em_consecutive_failures,
            duration_sec,
        )


def trip_eastmoney_kline_cooldown(duration_sec: float = EM_COOLDOWN_SEC) -> None:
    record_eastmoney_failure(duration_sec=duration_sec, immediate=True)


def reset_eastmoney_cooldown() -> None:
    global _em_consecutive_failures, _em_cooldown_until
    _em_consecutive_failures = 0
    _em_cooldown_until = 0.0


is_eastmoney_kline_available = is_eastmoney_available
reset_eastmoney_kline_cooldown = reset_eastmoney_cooldown


def get_eastmoney_cooldown_remaining(now_ts: float | None = None) -> float:
    now_val = time.time() if now_ts is None else now_ts
    return max(0.0, _em_cooldown_until - now_val)


@asynccontextmanager
async def managed_http_client(
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[httpx.AsyncClient]:
    if client is not None:
        yield client
        return
    kwargs: dict[str, Any] = {"follow_redirects": True}
    if transport is not None:
        kwargs["transport"] = transport
    async with httpx.AsyncClient(**kwargs) as temp_client:
        yield temp_client


class MinuteBarRow(NamedTuple):
    """兼容 SQLite executemany 与位置解包的 1 分钟分时条记录"""

    code: str
    trade_date: str
    hhmm: str
    open: float
    close: float
    high: float
    low: float
    volume: float
    amount: float


class KlineBar(TypedDict, total=False):
    time: str
    open: float
    close: float
    high: float
    low: float
    volume_lots: float
    amount_wan: float
    amount_yi: float
    pct_chg: float
    net_flow_yi: float | None
    ma5: float | None
    ma10: float | None
    ma20: float | None
    ma60: float | None


class DailyKlineRow(TypedDict):
    trade_date: str
    open: float
    close: float
    high: float
    low: float
    volume: float
    amount: float
    turnover_yi: float
    pct_chg: float


def format_tencent_time(raw: str) -> str:
    s = str(raw).strip()
    if len(s) == 12 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}"
    return s[:16]


def calc_pct_chg(close_p: float, open_p: float, prev_close: float | None) -> float:
    base = prev_close if (prev_close is not None and prev_close > 0) else open_p
    if base > 0:
        return round((close_p - base) / base * 100.0, 2)
    return 0.0


def parse_tencent_prec(stock_data: dict[str, Any]) -> float | None:
    raw = stock_data.get("prec")
    if raw is None:
        return None
    try:
        val = float(raw)
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def parse_tencent_kline_rows(rows: list[Any], prec: float | None = None) -> list[KlineBar]:
    """解析腾讯 fqkline / mkline 行：[time, open, close, high, low, volume_lots, ...]"""
    bars: list[KlineBar] = []
    prev_close = prec if (prec is not None and prec > 0) else None
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        try:
            open_p = float(row[1])
            close_p = float(row[2])
            high_p = float(row[3])
            low_p = float(row[4])
            vol_lots = float(row[5])
        except (TypeError, ValueError):
            continue
        typical_price = (high_p + low_p + close_p) / 3.0
        amt_yuan = vol_lots * 100.0 * typical_price
        bars.append(
            {
                "time": format_tencent_time(str(row[0])),
                "open": open_p,
                "close": close_p,
                "high": high_p,
                "low": low_p,
                "volume_lots": vol_lots,
                "amount_wan": round(amt_yuan / 10000.0, 1),
                "amount_yi": round(amt_yuan / 1e8, 2),
                "pct_chg": calc_pct_chg(close_p, open_p, prev_close),
                "net_flow_yi": None,
            }
        )
        prev_close = close_p
    return bars
