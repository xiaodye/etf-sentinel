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

TENCENT_FQKLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
TENCENT_MKLINE_URL = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
TENCENT_5DAY_MINUTE_URL = "https://ifzq.gtimg.cn/appstock/app/day/query"
TENCENT_MINUTE_URL = "https://ifzq.gtimg.cn/appstock/app/minute/query"
TENCENT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://gu.qq.com/",
}
SINA_KLINE_URL = "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
SINA_KLINE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://finance.sina.com.cn/",
}

# 东方财富统一 30 分钟长周期熔断冷却（实时与历史共享），包含半开态单次探测锁
EM_COOLDOWN_SEC: float = 1800.0
EM_FAILURE_THRESHOLD: int = 2
_em_consecutive_failures: int = 0
_em_cooldown_until: float = 0.0
_em_probe_in_flight: bool = False


def is_eastmoney_available(now_ts: float | None = None) -> bool:
    now_val = time.time() if now_ts is None else now_ts
    return now_val >= _em_cooldown_until and not _em_probe_in_flight


def try_acquire_eastmoney(now_ts: float | None = None) -> bool:
    """检查东财熔断状态；若冷却刚到期进入半开态，仅放行单次探测请求"""
    global _em_probe_in_flight
    now_val = time.time() if now_ts is None else now_ts
    if now_val < _em_cooldown_until:
        return False
    if _em_cooldown_until > 0.0:
        if _em_probe_in_flight:
            return False
        _em_probe_in_flight = True
    return True


def record_eastmoney_success() -> None:
    global _em_consecutive_failures, _em_cooldown_until, _em_probe_in_flight
    _em_consecutive_failures = 0
    _em_cooldown_until = 0.0
    _em_probe_in_flight = False


def record_eastmoney_failure(
    duration_sec: float = EM_COOLDOWN_SEC,
    *,
    immediate: bool = False,
    now_ts: float | None = None,
) -> None:
    global _em_consecutive_failures, _em_cooldown_until, _em_probe_in_flight
    now_val = time.time() if now_ts is None else now_ts
    was_probing = _em_probe_in_flight or _em_cooldown_until > 0.0
    _em_probe_in_flight = False
    _em_consecutive_failures += 1
    if immediate or was_probing or _em_consecutive_failures >= EM_FAILURE_THRESHOLD:
        _em_cooldown_until = now_val + duration_sec
        logger.warning(
            "Eastmoney failed %d times consecutively, cooling down for %.0fs",
            _em_consecutive_failures,
            duration_sec,
        )


class EastmoneyHealthState(TypedDict):
    in_cooldown: bool
    cooldown_remaining_sec: float


def get_eastmoney_health_state(now_ts: float | None = None) -> EastmoneyHealthState:
    now_val = time.time() if now_ts is None else now_ts
    remaining = max(0.0, _em_cooldown_until - now_val)
    return {
        "in_cooldown": remaining > 0.0,
        "cooldown_remaining_sec": round(remaining, 1),
    }


reset_eastmoney_cooldown = record_eastmoney_success


def secid_to_market_code(secid: str) -> str:
    prefix, _, code = secid.partition(".")
    mkt = "sh" if prefix == "1" else "sz"
    return f"{mkt}{code}"


def parse_tencent_qt_amount_yuan(parts: list[Any]) -> float:
    """从腾讯 qt 字段数组提取精确成交额（元）：优先 parts[35] 第三段，回退 parts[37] 万元"""
    amount = 0.0
    if len(parts) > 35 and "/" in str(parts[35] or ""):
        sub = str(parts[35]).split("/")
        if len(sub) >= 3:
            try:
                amount = float(sub[2])
            except ValueError:
                amount = 0.0
    if amount <= 0.0 and len(parts) > 37:
        try:
            amount = float(parts[37]) * 10000.0
        except (TypeError, ValueError):
            amount = 0.0
    return amount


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
