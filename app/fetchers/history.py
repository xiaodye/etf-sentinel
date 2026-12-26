from __future__ import annotations

import asyncio
import logging

import httpx

from app.config import BENCHMARK_INDICES
from app.db import Database
from app.fetchers._sources import (
    SINA_KLINE_HEADERS,
    SINA_KLINE_URL,
    TENCENT_5DAY_MINUTE_URL,
    TENCENT_FQKLINE_URL,
    TENCENT_HEADERS,
    TENCENT_MINUTE_URL,
    DailyKlineRow,
    KlineBar,
    MinuteBarRow,
    managed_http_client,
    parse_sina_kline_rows,
    parse_tencent_kline_rows,
    parse_tencent_prec,
)
from app.models import WatchlistItem

logger = logging.getLogger(__name__)


def _parse_tencent_day_minute_lines(
    code: str, raw_date: str, lines: list[object]
) -> list[MinuteBarRow]:
    """解析腾讯单日累计分时序列，逐分钟一阶差分，保留 09:30~15:00 共 242 根分钟线"""
    if len(raw_date) != 8 or not raw_date.isdigit():
        return []
    trade_date = f"{raw_date[0:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
    rows: list[MinuteBarRow] = []
    prev_vol_lots = 0.0
    prev_amt_yuan = 0.0
    for line in lines:
        parts = str(line).split()
        if len(parts) < 4:
            continue
        hhmm_raw = parts[0]
        if len(hhmm_raw) != 4 or not hhmm_raw.isdigit() or hhmm_raw > "1500":
            continue
        hhmm = f"{hhmm_raw[0:2]}:{hhmm_raw[2:4]}"
        price = float(parts[1])
        cum_vol_lots = float(parts[2])
        cum_amt_yuan = float(parts[3])
        delta_vol_shares = max(0.0, (cum_vol_lots - prev_vol_lots) * 100.0)
        delta_amt_yuan = max(0.0, cum_amt_yuan - prev_amt_yuan)
        prev_vol_lots = cum_vol_lots
        prev_amt_yuan = cum_amt_yuan
        rows.append(
            MinuteBarRow(
                code=code,
                trade_date=trade_date,
                hhmm=hhmm,
                open=price,
                close=price,
                high=price,
                low=price,
                volume=delta_vol_shares,
                amount=delta_amt_yuan,
            )
        )
    return rows


async def _fetch_tencent_5day_minute_bars(
    client: httpx.AsyncClient, item: WatchlistItem, ndays: int = 5
) -> list[MinuteBarRow]:
    """腾讯 5 日 1 分钟分时主源（ifzq day/query，每交易日 242 根终点分钟线）"""
    mc = item.market_code
    resp = await client.get(
        TENCENT_5DAY_MINUTE_URL, params={"code": mc}, headers=TENCENT_HEADERS, timeout=10.0
    )
    resp.raise_for_status()
    day_nodes = (((resp.json().get("data") or {}).get(mc)) or {}).get("data") or []
    if not isinstance(day_nodes, list):
        return []
    valid_nodes = [
        node
        for node in day_nodes
        if isinstance(node, dict)
        and len(str(node.get("date") or "")) == 8
        and str(node.get("date") or "").isdigit()
    ]
    valid_nodes.sort(key=lambda n: str(n.get("date")))
    if ndays > 0:
        valid_nodes = valid_nodes[-ndays:]
    rows: list[MinuteBarRow] = []
    for node in valid_nodes:
        rows.extend(
            _parse_tencent_day_minute_lines(
                item.code, str(node.get("date") or ""), node.get("data") or []
            )
        )
    return rows


async def _fetch_tencent_minute_bars(
    client: httpx.AsyncClient, item: WatchlistItem
) -> list[MinuteBarRow]:
    """腾讯当日 1 分钟分时兜底备源"""
    mc = item.market_code
    resp = await client.get(
        TENCENT_MINUTE_URL, params={"code": mc}, headers=TENCENT_HEADERS, timeout=10.0
    )
    resp.raise_for_status()
    node = (((resp.json().get("data") or {}).get(mc)) or {}).get("data") or {}
    return _parse_tencent_day_minute_lines(
        item.code, str(node.get("date") or ""), node.get("data") or []
    )


async def fetch_5day_minute_bars(
    client: httpx.AsyncClient, item: WatchlistItem, ndays: int = 5
) -> list[MinuteBarRow]:
    """拉取单只 ETF 最近 5 个交易日的 1 分钟分时 K 线：腾讯 5 日为主源，失败退回腾讯当日"""
    try:
        tx_rows = await _fetch_tencent_5day_minute_bars(client, item, ndays=ndays)
        if tx_rows:
            return tx_rows
    except Exception as e:
        logger.warning(
            "Tencent 5-day minute query failed for %s: %s, falling back to Tencent 1-day minute",
            item.code,
            e,
        )

    return await _fetch_tencent_minute_bars(client, item)


def _bars_to_daily_rows(bars: list[KlineBar]) -> list[DailyKlineRow]:
    return [
        {
            "trade_date": bar["time"][:10],
            "open": bar["open"],
            "close": bar["close"],
            "high": bar["high"],
            "low": bar["low"],
            "volume": bar["volume_lots"] * 100.0,
            "amount": round(bar["amount_wan"] * 10000.0, 2),
            "turnover_yi": bar["amount_yi"],
            "pct_chg": bar["pct_chg"],
        }
        for bar in bars
    ]


async def fetch_daily_klines(
    client: httpx.AsyncClient, market_code: str, limit: int = 45
) -> list[DailyKlineRow]:
    """拉取不复权日 K 线：日期、开、收、高、低、成交量、成交额、涨跌幅（腾讯主源，新浪冷备）"""
    try:
        resp = await client.get(
            TENCENT_FQKLINE_URL,
            # 腾讯 fqkline 不复权请求必须保留第 6 段复权占位（末尾逗号），否则返回 bad params
            params={"param": f"{market_code},day,,,{limit},"},
            headers=TENCENT_HEADERS,
            timeout=6.0,
        )
        resp.raise_for_status()
        payload = resp.json()
        stock_data = (payload.get("data") or {}).get(market_code) or {}
        rows = stock_data.get("day") or stock_data.get("qfqday") or []
        parsed = parse_tencent_kline_rows(rows, prec=parse_tencent_prec(stock_data))
        if parsed:
            return _bars_to_daily_rows(parsed)
    except Exception as e:
        logger.warning(
            "Tencent daily klines failed for %s: %s, trying Sina fallback", market_code, e
        )

    try:
        resp = await client.get(
            SINA_KLINE_URL,
            params={"symbol": market_code, "scale": "240", "ma": "no", "datalen": str(limit)},
            headers=SINA_KLINE_HEADERS,
            timeout=6.0,
        )
        resp.raise_for_status()
        raw_rows = resp.json()
        if isinstance(raw_rows, list) and raw_rows:
            parsed_sina = parse_sina_kline_rows(raw_rows)
            if parsed_sina:
                return _bars_to_daily_rows(parsed_sina)
    except Exception as e:
        logger.warning("Sina daily klines fallback failed for %s: %s", market_code, e)

    return []


async def backfill_minute_baselines(
    db: Database,
    watchlist: list[WatchlistItem],
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """回填所有监控 ETF 最近 5 个交易日分时成交数据"""
    total = 0
    async with managed_http_client(client=client, transport=transport) as active_client:
        for item in watchlist:
            if not item.enabled:
                continue
            try:
                rows = await fetch_5day_minute_bars(active_client, item, ndays=5)
                total += db.upsert_minute_bars(rows)
            except Exception as e:
                logger.warning("Backfill minute bars failed for %s: %s", item.code, e)
            await asyncio.sleep(0.15)
    logger.info("Backfilled %d minute bar rows across watchlist.", total)
    return total


async def sync_benchmark_klines(
    db: Database,
    limit: int = 45,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """同步沪深300/上证指数等基准日线，供复盘图表叠加对比"""
    total = 0
    async with managed_http_client(client=client, transport=transport) as active_client:
        for key in ("HS300", "SSE", "CSI1000", "CHINEXT"):
            b = BENCHMARK_INDICES[key]
            try:
                klines = await fetch_daily_klines(active_client, b["market_code"], limit=limit)
                rows = [
                    {
                        "trade_date": k["trade_date"],
                        "code": b["code"],
                        "name": b["name"],
                        "close_price": k["close"],
                        "pct_chg": k["pct_chg"],
                        "turnover_yi": k["turnover_yi"],
                    }
                    for k in klines
                ]
                total += db.upsert_daily_benchmarks(rows)
            except Exception as e:
                logger.warning("Benchmark kline sync failed for %s: %s", key, e)
            await asyncio.sleep(0.15)
    return total
