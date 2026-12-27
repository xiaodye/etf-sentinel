from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, NamedTuple, TypedDict

import httpx

TENCENT_FQKLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
TENCENT_MKLINE_URL = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
TENCENT_5DAY_MINUTE_URL = "https://ifzq.gtimg.cn/appstock/app/day/query"
TENCENT_MINUTE_URL = "https://ifzq.gtimg.cn/appstock/app/minute/query"
TENCENT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://gu.qq.com/",
}

SINA_REALTIME_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://finance.sina.com.cn",
}
SINA_KLINE_URL = "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
SINA_KLINE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://finance.sina.com.cn/",
}


def safe_float(v: Any, default: float = 0.0) -> float:
    if v is None or v == "" or v == "-":
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def safe_optional_float(v: Any) -> float | None:
    """将缺失标记（None / 空串 / '-' / 非法值）严格保留为 None，仅对合法数字返回 float"""
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        if not s or s == "-":
            return None
        v = s
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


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


def parse_sina_kline_rows(rows: list[dict[str, Any]]) -> list[KlineBar]:
    """解析新浪 getKLineData JSON 数组（统一服务多周期 K 线与不复权日线冷备）"""
    bars: list[KlineBar] = []
    prev_close: float | None = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_day = str(row.get("day", "")).strip()
        if not raw_day:
            continue
        time_str = raw_day[:16] if (len(raw_day) == 19 and raw_day.endswith(":00")) else raw_day
        try:
            open_p = float(row["open"])
            close_p = float(row["close"])
            high_p = float(row["high"])
            low_p = float(row["low"])
            vol_shares = float(row["volume"])
        except (KeyError, TypeError, ValueError):
            continue
        vol_lots = round(vol_shares / 100.0, 2)
        raw_amt = row.get("amount")
        amt_yuan = 0.0
        if raw_amt is not None:
            try:
                amt_yuan = float(raw_amt)
            except (TypeError, ValueError):
                amt_yuan = 0.0
        if amt_yuan <= 0.0:
            amt_yuan = vol_shares * ((high_p + low_p + close_p) / 3.0)
        bars.append(
            {
                "time": time_str,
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


async def fetch_sina_kline_bars(
    client: httpx.AsyncClient, market_code: str, scale: str, limit: int
) -> list[KlineBar]:
    """拉取并解析新浪 K 线冷备数据（统一服务多周期 K 线与不复权日线）"""
    resp = await client.get(
        SINA_KLINE_URL,
        params={
            "symbol": market_code,
            "scale": scale,
            "ma": "no",
            "datalen": str(limit),
        },
        headers=SINA_KLINE_HEADERS,
        timeout=6.0,
    )
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, list):
        return []
    return parse_sina_kline_rows(payload)
