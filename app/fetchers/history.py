from __future__ import annotations

import asyncio
import logging
import time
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
    "Connection": "close",
}
TENCENT_FQKLINE_URL = "https://ifzq.gtimg.cn/appstock/app/fqkline/get"
TENCENT_MINUTE_URL = "https://ifzq.gtimg.cn/appstock/app/minute/query"
TENCENT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://gu.qq.com/",
}

_EM_HIST_COOLDOWN_UNTIL: float = 0.0
_EM_HIST_COOLDOWN_SEC: float = 180.0


def _secid_to_market_code(secid: str) -> str:
    prefix, _, code = secid.partition(".")
    mkt = "sh" if prefix == "1" else "sz"
    return f"{mkt}{code}"


async def _fetch_tencent_minute_bars(
    client: httpx.AsyncClient, item: WatchlistItem
) -> list[tuple[Any, ...]]:
    """腾讯当日 1 分钟分时备源（东财 trends2 断连时自动接管）"""
    mc = item.market_code
    resp = await client.get(
        TENCENT_MINUTE_URL, params={"code": mc}, headers=TENCENT_HEADERS, timeout=10.0
    )
    resp.raise_for_status()
    node = (((resp.json().get("data") or {}).get(mc)) or {}).get("data") or {}
    raw_date = str(node.get("date") or "")
    if len(raw_date) != 8 or not raw_date.isdigit():
        return []
    trade_date = f"{raw_date[0:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
    lines = node.get("data") or []
    rows: list[tuple[Any, ...]] = []
    prev_vol_lots = 0.0
    prev_amt_yuan = 0.0
    for line in lines:
        parts = str(line).split()
        if len(parts) < 4:
            continue
        hhmm_raw = parts[0]
        if len(hhmm_raw) != 4 or hhmm_raw > "1500":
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
            (
                item.code,
                trade_date,
                hhmm,
                price,
                price,
                price,
                price,
                delta_vol_shares,
                delta_amt_yuan,
            )
        )
    return rows


async def fetch_5day_minute_bars(
    client: httpx.AsyncClient, item: WatchlistItem, ndays: int = 5
) -> list[tuple[Any, ...]]:
    """拉取单只 ETF 最近 5 个交易日的 1 分钟分时 K 线，东财断连时自动降级腾讯当日分时"""
    params = {
        "secid": item.em_secid,
        "fields1": "f1,f2,f3,f4,f5,f6,f7,f8",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
        "ndays": str(ndays),
    }
    try:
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
        if rows:
            return rows
    except Exception as e:
        logger.warning(
            "Eastmoney trends2 failed for %s, falling back to Tencent minute: %s", item.code, e
        )

    return await _fetch_tencent_minute_bars(client, item)


async def fetch_daily_klines(
    client: httpx.AsyncClient, secid: str, limit: int = 45
) -> list[dict[str, Any]]:
    """拉取日 K 线：日期、开、收、高、低、成交量、成交额、涨跌幅（东财优先，失败回退腾讯）"""
    global _EM_HIST_COOLDOWN_UNTIL

    if time.time() >= _EM_HIST_COOLDOWN_UNTIL:
        params = {
            "secid": secid,
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59",
            "klt": "101",
            "fqt": "0",
            "lmt": str(limit),
            "end": "20500101",
        }
        try:
            resp = await client.get(EM_KLINE_URL, params=params, headers=EM_HEADERS, timeout=4.5)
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
            if out:
                return out
            _EM_HIST_COOLDOWN_UNTIL = time.time() + _EM_HIST_COOLDOWN_SEC
        except Exception as e:
            _EM_HIST_COOLDOWN_UNTIL = time.time() + _EM_HIST_COOLDOWN_SEC
            logger.warning("Eastmoney daily klines failed for %s: %s, falling back to Tencent", secid, e)

    market_code = _secid_to_market_code(secid)
    resp = await client.get(
        TENCENT_FQKLINE_URL,
        params={"param": f"{market_code},day,,,{limit}"},
        headers=TENCENT_HEADERS,
        timeout=6.0,
    )
    resp.raise_for_status()
    stock_data = (resp.json().get("data") or {}).get(market_code) or {}
    rows = stock_data.get("day") or stock_data.get("qfqday") or []
    prev_close: float | None = None
    if stock_data.get("prec") is not None:
        try:
            prev_close = float(stock_data["prec"])
        except (TypeError, ValueError):
            prev_close = None

    out = []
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
        amt_yuan = vol_lots * 100.0 * ((high_p + low_p + close_p) / 3.0)
        base = prev_close if (prev_close is not None and prev_close > 0) else open_p
        pct_chg = round((close_p - base) / base * 100.0, 2) if base > 0 else 0.0
        out.append(
            {
                "trade_date": str(row[0])[:10],
                "open": open_p,
                "close": close_p,
                "high": high_p,
                "low": low_p,
                "volume": vol_lots * 100.0,
                "amount": amt_yuan,
                "turnover_yi": round(amt_yuan / 1e8, 2),
                "pct_chg": pct_chg,
            }
        )
        prev_close = close_p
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
