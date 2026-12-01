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
    "Connection": "close",
}

TENCENT_FQKLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
TENCENT_MKLINE_URL = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
TENCENT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://gu.qq.com/",
}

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

# 东财断连熔断冷却，避免批量并发时每只 ETF 重复等待超时
_EM_COOLDOWN_UNTIL: float = 0.0
_EM_COOLDOWN_SEC: float = 180.0

# 内存缓存: (code, period, limit) -> (expire_epoch, bars_list)
_KLINE_CACHE: dict[tuple[str, str, int], tuple[float, list[dict[str, Any]]]] = {}


def _format_tencent_time(raw: str) -> str:
    s = str(raw).strip()
    if len(s) == 12 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}"
    return s[:16]


def _calc_pct_chg(close_p: float, open_p: float, prev_close: float | None) -> float:
    base = prev_close if (prev_close is not None and prev_close > 0) else open_p
    if base > 0:
        return round((close_p - base) / base * 100.0, 2)
    return 0.0


def _parse_eastmoney_kline_rows(raw_lines: list[str]) -> list[dict[str, Any]]:
    bars: list[dict[str, Any]] = []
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


def _parse_tencent_kline_rows(rows: list[Any], prec: float | None = None) -> list[dict[str, Any]]:
    """解析腾讯 fqkline / mkline 行：[time, open, close, high, low, volume_lots, ...]"""
    bars: list[dict[str, Any]] = []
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
                "time": _format_tencent_time(str(row[0])),
                "open": open_p,
                "close": close_p,
                "high": high_p,
                "low": low_p,
                "volume_lots": vol_lots,
                "amount_wan": round(amt_yuan / 10000.0, 1),
                "amount_yi": round(amt_yuan / 1e8, 2),
                "pct_chg": _calc_pct_chg(close_p, open_p, prev_close),
                "net_flow_yi": None,
            }
        )
        prev_close = close_p
    return bars


def _parse_sina_kline_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """解析新浪 getKLineData JSON 数组"""
    bars: list[dict[str, Any]] = []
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
                "pct_chg": _calc_pct_chg(close_p, open_p, prev_close),
                "net_flow_yi": None,
            }
        )
        prev_close = close_p
    return bars


async def _fetch_eastmoney_klines(
    client: httpx.AsyncClient, item: WatchlistItem, period: str, limit: int
) -> list[dict[str, Any]]:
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


async def _fetch_tencent_klines(
    client: httpx.AsyncClient, item: WatchlistItem, period: str, limit: int
) -> list[dict[str, Any]]:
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
    prec: float | None = None
    if stock_data.get("prec") is not None:
        try:
            prec = float(stock_data["prec"])
        except (TypeError, ValueError):
            prec = None
    return _parse_tencent_kline_rows(rows, prec=prec)


async def _fetch_sina_klines(
    client: httpx.AsyncClient, item: WatchlistItem, period: str, limit: int
) -> list[dict[str, Any]]:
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
    global _EM_COOLDOWN_UNTIL

    klt = PERIOD_TO_KLT.get(period)
    if not klt:
        raise ValueError(f"Unsupported period: {period}")

    cache_key = (item.code, period, limit)
    now_ts = time.time()
    cached = _KLINE_CACHE.get(cache_key)
    if cached and now_ts < cached[0]:
        bars = [dict(b) for b in cached[1]]
    else:
        bars = []
        if now_ts >= _EM_COOLDOWN_UNTIL:
            try:
                bars = await _fetch_eastmoney_klines(client, item, period, limit)
                if not bars:
                    _EM_COOLDOWN_UNTIL = time.time() + _EM_COOLDOWN_SEC
                    logger.warning("Eastmoney kline returned empty for %s (%s), failing over", item.code, period)
            except Exception as e:
                _EM_COOLDOWN_UNTIL = time.time() + _EM_COOLDOWN_SEC
                logger.warning("Eastmoney kline failed for %s (%s): %s, failing over", item.code, period, e)

        if not bars:
            try:
                bars = await _fetch_tencent_klines(client, item, period, limit)
            except Exception as e:
                logger.warning("Tencent kline failed for %s (%s): %s", item.code, period, e)

        if not bars and period in PERIOD_TO_SINA_SCALE:
            try:
                bars = await _fetch_sina_klines(client, item, period, limit)
            except Exception as e:
                logger.warning("Sina kline failed for %s (%s): %s", item.code, period, e)

        if bars:
            compute_ma_series(bars)
            _KLINE_CACHE[cache_key] = (now_ts + _ttl_for_period(period), [dict(b) for b in bars])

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
