from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from app.calendar_cn import is_trading_time
from app.db import Database
from app.fetchers._sources import (
    EM_HEADERS,
    EM_KLINE_URL,
    TENCENT_FQKLINE_URL,
    TENCENT_HEADERS,
    TENCENT_MKLINE_URL,
    KlineBar,
    calc_pct_chg,
    is_eastmoney_kline_available,
    managed_http_client,
    parse_tencent_kline_rows as _parse_tencent_kline_rows,
    parse_tencent_prec,
    record_eastmoney_success,
    trip_eastmoney_kline_cooldown,
)
from app.models import WatchlistItem

logger = logging.getLogger(__name__)

SINA_KLINE_URL = "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
SINA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://finance.sina.com.cn/",
}

PERIOD_TO_KLT: dict[str, str] = {
    "5m": "5",
    "15m": "15",
    "60m": "60",
    "1d": "101",
    "1w": "102",
}

PERIOD_TO_TENCENT_MINUTE: dict[str, str] = {
    "5m": "m5",
    "15m": "m15",
    "60m": "m60",
}

PERIOD_TO_TENCENT_FQ: dict[str, str] = {
    "1d": "day",
    "1w": "week",
}

PERIOD_TO_SINA_SCALE: dict[str, str] = {
    "5m": "5",
    "15m": "15",
    "60m": "60",
    "1d": "240",
}

# 内存缓存: (code, period, limit) -> (expire_epoch, bars_list)
_KLINE_CACHE: dict[tuple[str, str, int], tuple[float, list[KlineBar]]] = {}


def _parse_eastmoney_kline_rows(raw_lines: list[str]) -> list[KlineBar]:
    bars: list[KlineBar] = []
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
    return bars


def _parse_sina_kline_rows(rows: list[dict[str, Any]]) -> list[KlineBar]:
    """解析新浪 getKLineData JSON 数组"""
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
        if amt_yuan <= 0:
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


async def _fetch_eastmoney_klines(
    client: httpx.AsyncClient, item: WatchlistItem, period: str, limit: int
) -> list[KlineBar]:
    klt = PERIOD_TO_KLT[period]
    params = {
        "secid": item.em_secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59",
        "klt": klt,
        "fqt": "1",  # 前复权，消除 ETF 分红与份额拆分造成的假跳空缺口
        "lmt": str(limit),
        "end": "20500101",
    }
    resp = await client.get(EM_KLINE_URL, params=params, headers=EM_HEADERS, timeout=4.0)
    resp.raise_for_status()
    raw_lines = ((resp.json().get("data") or {}).get("klines")) or []
    return _parse_eastmoney_kline_rows(raw_lines)


def _patch_latest_bar_with_tencent_qt(
    bars: list[KlineBar], stock_data: dict[str, Any], market_code: str
) -> None:
    """用同响应附带的 qt 实时快照修正腾讯 qfqday 当日尾棒的两位小数四舍五入与估算成交额"""
    if not bars:
        return
    qt = (stock_data.get("qt") or {}).get(market_code)
    if not isinstance(qt, list) or len(qt) < 36:
        return
    raw_ts = str(qt[30] or "").strip()
    if len(raw_ts) < 8 or not raw_ts[:8].isdigit():
        return
    qt_date = f"{raw_ts[:4]}-{raw_ts[4:6]}-{raw_ts[6:8]}"
    last = bars[-1]
    if last["time"][:10] != qt_date:
        return
    try:
        close_p = float(qt[3])
        open_p = float(qt[5])
        high_p = float(qt[33])
        low_p = float(qt[34])
        vol_lots = float(qt[6])
        pct_chg = float(qt[32])
    except (TypeError, ValueError):
        return
    if close_p <= 0:
        return

    amt_yuan = 0.0
    if "/" in str(qt[35] or ""):
        sub = str(qt[35]).split("/")
        if len(sub) >= 3:
            try:
                amt_yuan = float(sub[2])
            except ValueError:
                amt_yuan = 0.0
    if amt_yuan <= 0 and len(qt) > 37:
        try:
            amt_yuan = float(qt[37]) * 10000.0
        except (TypeError, ValueError):
            amt_yuan = 0.0

    last["close"] = close_p
    if open_p > 0:
        last["open"] = open_p
    if high_p > 0:
        last["high"] = high_p
    if low_p > 0:
        last["low"] = low_p
    if vol_lots > 0:
        last["volume_lots"] = vol_lots
    last["pct_chg"] = pct_chg
    if amt_yuan > 0:
        last["amount_wan"] = round(amt_yuan / 10000.0, 1)
        last["amount_yi"] = round(amt_yuan / 1e8, 2)


async def _fetch_tencent_klines(
    client: httpx.AsyncClient, item: WatchlistItem, period: str, limit: int
) -> list[KlineBar]:
    m_key = PERIOD_TO_TENCENT_MINUTE.get(period)
    if m_key:
        resp = await client.get(
            TENCENT_MKLINE_URL,
            params={"param": f"{item.market_code},{m_key},,{limit}"},
            headers=TENCENT_HEADERS,
            timeout=6.0,
        )
        resp.raise_for_status()
        stock_data = (resp.json().get("data") or {}).get(item.market_code) or {}
        rows = stock_data.get(m_key) or []
        # mkline 的 prec 是昨日日线收盘价，而非首根分钟 Bar 的上一根收盘价
        return _parse_tencent_kline_rows(rows, prec=None)

    fq_key = PERIOD_TO_TENCENT_FQ.get(period)
    if not fq_key:
        return []
    resp = await client.get(
        TENCENT_FQKLINE_URL,
        params={"param": f"{item.market_code},{fq_key},,,{limit},qfq"},
        headers=TENCENT_HEADERS,
        timeout=6.0,
    )
    resp.raise_for_status()
    stock_data = (resp.json().get("data") or {}).get(item.market_code) or {}
    rows = stock_data.get(f"qfq{fq_key}") or stock_data.get(fq_key) or []
    bars = _parse_tencent_kline_rows(rows, prec=parse_tencent_prec(stock_data))
    if fq_key == "day":
        _patch_latest_bar_with_tencent_qt(bars, stock_data, item.market_code)
    return bars


async def _fetch_sina_klines(
    client: httpx.AsyncClient, item: WatchlistItem, period: str, limit: int
) -> list[KlineBar]:
    scale = PERIOD_TO_SINA_SCALE.get(period)
    if not scale:
        return []
    resp = await client.get(
        SINA_KLINE_URL,
        params={
            "symbol": item.market_code,
            "scale": scale,
            "ma": "no",
            "datalen": str(limit),
        },
        headers=SINA_HEADERS,
        timeout=6.0,
    )
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, list):
        return []
    return _parse_sina_kline_rows(payload)


def compute_ma_series(bars: list[KlineBar], windows: tuple[int, ...] = (5, 10, 20, 60)) -> None:
    """原地为每根 K 线预计算 MA5 / MA10 / MA20 / MA60，保证小卡片截取尾部时均线不断线"""
    closes = [float(b["close"]) for b in bars]
    for w in windows:
        key = f"ma{w}"
        running_sum = 0.0
        for idx, c in enumerate(closes):
            running_sum += c
            if idx >= w:
                running_sum -= closes[idx - w]
            bars[idx][key] = round(running_sum / w, 4) if idx >= w - 1 else None  # type: ignore[literal-required]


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
) -> list[KlineBar]:
    klt = PERIOD_TO_KLT.get(period)
    if not klt:
        raise ValueError(f"Unsupported period: {period}")

    cache_key = (item.code, period, limit)
    now_ts = time.time()
    cached = _KLINE_CACHE.get(cache_key)
    if cached and now_ts < cached[0]:
        bars: list[KlineBar] = [dict(b) for b in cached[1]]  # type: ignore[misc]
    else:
        bars = []
        try:
            bars = await _fetch_tencent_klines(client, item, period, limit)
        except Exception as e:
            logger.warning("Tencent kline failed for %s (%s): %s, failing over", item.code, period, e)

        if not bars and period in PERIOD_TO_SINA_SCALE:
            try:
                bars = await _fetch_sina_klines(client, item, period, limit)
            except Exception as e:
                logger.warning("Sina kline failed for %s (%s): %s, failing over", item.code, period, e)

        if not bars and is_eastmoney_kline_available(now_ts):
            try:
                bars = await _fetch_eastmoney_klines(client, item, period, limit)
                if bars:
                    record_eastmoney_success()
                else:
                    trip_eastmoney_kline_cooldown()
                    logger.warning("Eastmoney kline returned empty for %s (%s)", item.code, period)
            except Exception as e:
                trip_eastmoney_kline_cooldown()
                logger.warning("Eastmoney kline failed for %s (%s): %s", item.code, period, e)

        if bars:
            compute_ma_series(bars)
            _KLINE_CACHE[cache_key] = (now_ts + _ttl_for_period(period), [dict(b) for b in bars])  # type: ignore[misc]

    # 日 K 模式下自动关联数据库已披露的交易所官方每日净申赎金额（亿元）
    if period == "1d" and share_flow_map and bars:
        for b in bars:
            if b["time"] in share_flow_map:
                b["net_flow_yi"] = share_flow_map[b["time"]]

    return bars


async def fetch_klines_batch(
    db: Database,
    watchlist: list[WatchlistItem],
    period: str = "1d",
    limit: int = 160,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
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

    async with managed_http_client(client=client, transport=transport) as active_client:

        async def _worker(item: WatchlistItem) -> None:
            async with sem:
                try:
                    bars = await fetch_single_kline_series(
                        active_client,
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
