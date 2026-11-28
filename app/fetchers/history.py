from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.config import BENCHMARK_INDICES
from app.db import Database
from app.models import WatchlistItem

logger = logging.getLogger(__name__)

EM_TRENDS_URL = "https://push2.eastmoney.com/api/qt/stock/trends2/get"
EM_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
EM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}


async def fetch_5day_minute_bars(
    client: httpx.AsyncClient, item: WatchlistItem, ndays: int = 5
) -> list[tuple[Any, ...]]:
    """拉取单只 ETF 最近 5 个交易日的 1 分钟分时 K 线，用于冷启动构建分时量能基线"""
    params = {
        "secid": item.em_secid,
        "fields1": "f1,f2,f3,f4,f5,f6,f7,f8",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
        "ndays": str(ndays),
    }
    resp = await client.get(EM_TRENDS_URL, params=params, headers=EM_HEADERS, timeout=10.0)
    resp.raise_for_status()
    data = resp.json().get("data") or {}
    trends = data.get("trends") or []
    rows: list[tuple[Any, ...]] = []
    for line in trends:
        # "2026-11-27 09:31,3.971,3.969,3.977,3.968,12345,49000000.000,3.9700"
        parts = line.split(",")
        if len(parts) < 7:
            continue
        dt_part = parts[0].split(" ")
        if len(dt_part) != 2:
            continue
        trade_date, hhmm = dt_part[0], dt_part[1][:5]
        rows.append(
            (
                item.code,
                trade_date,
                hhmm,
                float(parts[1]),
                float(parts[2]),
                float(parts[3]),
                float(parts[4]),
                float(parts[5]) * 100.0,
                float(parts[6]),
            )
        )
    return rows


async def fetch_daily_klines(
    client: httpx.AsyncClient, secid: str, limit: int = 45
) -> list[dict[str, Any]]:
    """拉取日 K 线：日期、开、收、高、低、成交量、成交额、涨跌幅"""
    params = {
        "secid": secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59",
        "klt": "101",
        "fqt": "0",
        "lmt": str(limit),
        "end": "20500101",
    }
    resp = await client.get(EM_KLINE_URL, params=params, headers=EM_HEADERS, timeout=10.0)
    resp.raise_for_status()
    klines = ((resp.json().get("data") or {}).get("klines")) or []
    out: list[dict[str, Any]] = []
    for line in klines:
        p = line.split(",")
        if len(p) < 9:
            continue
        out.append(
            {
                "trade_date": p[0],
                "open": float(p[1]),
                "close": float(p[2]),
                "high": float(p[3]),
                "low": float(p[4]),
                "volume": float(p[5]) * 100.0,
                "amount": float(p[6]),
                "turnover_yi": round(float(p[6]) / 1e8, 2),
                "pct_chg": float(p[8]),
            }
        )
    return out


async def backfill_minute_baselines(db: Database, watchlist: list[WatchlistItem]) -> int:
    """并发回填所有监控 ETF 最近 5 个交易日分时成交数据"""
    total = 0
    async with httpx.AsyncClient(follow_redirects=True) as client:
        for item in watchlist:
            if not item.enabled:
                continue
            try:
                rows = await fetch_5day_minute_bars(client, item, ndays=5)
                total += db.upsert_minute_bars(rows)
            except Exception as e:
                logger.warning("Backfill minute bars failed for %s: %s", item.code, e)
            await asyncio.sleep(0.15)
    logger.info("Backfilled %d minute bar rows across watchlist.", total)
    return total


async def sync_benchmark_klines(db: Database, limit: int = 45) -> int:
    """同步沪深300/上证指数等基准日线，供复盘图表叠加对比"""
    total = 0
    async with httpx.AsyncClient(follow_redirects=True) as client:
        for key in ("HS300", "SSE", "CSI1000", "CHINEXT"):
            b = BENCHMARK_INDICES[key]
            try:
                klines = await fetch_daily_klines(client, b["secid"], limit=limit)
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
