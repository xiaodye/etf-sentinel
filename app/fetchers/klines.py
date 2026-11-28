from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from app.calendar_cn import is_trading_time
from app.db import Database
from app.models import WatchlistItem

logger = logging.getLogger(__name__)

EM_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
EM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}

PERIOD_TO_KLT: dict[str, str] = {
    "5m": "5",
    "15m": "15",
    "60m": "60",
    "1d": "101",
    "1w": "102",
}

# 内存缓存: (code, period, limit) -> (expire_epoch, bars_list)
_KLINE_CACHE: dict[tuple[str, str, int], tuple[float, list[dict[str, Any]]]] = {}


def compute_ma_series(bars: list[dict[str, Any]], windows: tuple[int, ...] = (5, 10, 20, 60)) -> None:
    """原地为每根 K 线预计算 MA5 / MA10 / MA20 / MA60，保证小卡片截取尾部时均线不断线"""
    closes = [float(b["close"]) for b in bars]
    for w in windows:
        key = f"ma{w}"
        running_sum = 0.0
        for idx, c in enumerate(closes):
            running_sum += c
            if idx >= w:
                running_sum -= closes[idx - w]
            bars[idx][key] = round(running_sum / w, 4) if idx >= w - 1 else None


def _ttl_for_period(period: str) -> float:
    if not is_trading_time():
        return 120.0
    if period in ("5m", "15m"):
        return 12.0
    if period == "60m":
        return 25.0
    return 45.0


async def fetch_single_kline_series(
    client: httpx.AsyncClient,
    item: WatchlistItem,
    period: str = "1d",
    limit: int = 160,
    share_flow_map: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    klt = PERIOD_TO_KLT.get(period)
    if not klt:
        raise ValueError(f"Unsupported period: {period}")

    cache_key = (item.code, period, limit)
    now_ts = time.time()
    cached = _KLINE_CACHE.get(cache_key)
    if cached and now_ts < cached[0]:
        bars = [dict(b) for b in cached[1]]
    else:
        params = {
            "secid": item.em_secid,
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59",
            "klt": klt,
            "fqt": "1",  # 前复权，消除 ETF 分红与份额拆分造成的假跳空缺口
            "lmt": str(limit),
            "end": "20500101",
        }
        resp = await client.get(EM_KLINE_URL, params=params, headers=EM_HEADERS, timeout=10.0)
        resp.raise_for_status()
        raw_lines = ((resp.json().get("data") or {}).get("klines")) or []
        bars = []
        for line in raw_lines:
            p = line.split(",")
            if len(p) < 9:
                continue
            # f51=时间, f52=开, f53=收, f54=高, f55=低, f56=成交量(手), f57=成交额(元), f58=振幅, f59=涨跌幅
            amt_yuan = float(p[6])
            bars.append(
                {
                    "time": p[0],
                    "open": float(p[1]),
                    "close": float(p[2]),
                    "high": float(p[3]),
                    "low": float(p[4]),
                    "volume_lots": float(p[5]),
                    "amount_wan": round(amt_yuan / 10000.0, 1),
                    "amount_yi": round(amt_yuan / 1e8, 2),
                    "pct_chg": float(p[8]),
                    "net_flow_yi": None,
                }
            )
        compute_ma_series(bars)
        _KLINE_CACHE[cache_key] = (now_ts + _ttl_for_period(period), [dict(b) for b in bars])

    # 日 K 模式下自动关联数据库已披露的交易所官方每日净申赎金额（亿元）
    if period == "1d" and share_flow_map:
        for b in bars:
            if b["time"] in share_flow_map:
                b["net_flow_yi"] = share_flow_map[b["time"]]

    return bars


async def fetch_klines_batch(
    db: Database,
    watchlist: list[WatchlistItem],
    period: str = "1d",
    limit: int = 160,
) -> dict[str, dict[str, Any]]:
    enabled = [w for w in watchlist if w.enabled]
    if not enabled:
        return {}

    # 预加载官方每日净申赎映射: code -> {trade_date: est_net_flow_yi}
    flow_by_code: dict[str, dict[str, float]] = {}
    if period == "1d":
        for row in db.get_daily_shares_history(days=max(limit, 90)):
            flow_by_code.setdefault(row["code"], {})[row["trade_date"]] = float(
                row.get("est_net_flow_yi") or 0.0
            )

    sem = asyncio.Semaphore(4)
    out: dict[str, dict[str, Any]] = {}

    async with httpx.AsyncClient(follow_redirects=True) as client:

        async def _worker(item: WatchlistItem) -> None:
            async with sem:
                try:
                    bars = await fetch_single_kline_series(
                        client,
                        item,
                        period=period,
                        limit=limit,
                        share_flow_map=flow_by_code.get(item.code),
                    )
                    out[item.code] = {"code": item.code, "period": period, "bars": bars}
                except Exception as e:
                    logger.warning("Fetch kline failed for %s (%s): %s", item.code, period, e)
                    out[item.code] = {"code": item.code, "period": period, "bars": []}

        await asyncio.gather(*(_worker(w) for w in enabled))

    return out
