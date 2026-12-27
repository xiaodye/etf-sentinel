from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from app.calendar_cn import now_cn, requires_positive_turnover
from app.config import BENCHMARK_INDICES
from app.fetchers._sources import (
    SINA_REALTIME_HEADERS,
    managed_http_client,
    parse_tencent_qt_amount_yuan,
    safe_float,
    safe_optional_float,
)
from app.models import RealtimeQuote, WatchlistItem

logger = logging.getLogger(__name__)

TENCENT_QUOTE_URL = "https://qt.gtimg.cn/q="
SINA_QUOTE_URL = "https://hq.sinajs.cn/list="

TENCENT_REALTIME_TIMEOUT = 3.0
SINA_REALTIME_TIMEOUT = 3.0

SINA_HEADERS = SINA_REALTIME_HEADERS
_safe_float = safe_float


def is_valid_quote_snapshot(
    price: float, amount: float, *, require_amount: bool
) -> bool:
    """判断单只标的实时行情是否有效：始终要求 price > 0，09:35 后同时要求 amount > 0"""
    if price <= 0:
        return False
    if require_amount and amount <= 0:
        return False
    return True


def _has_any_valid_quote(
    etf_map: dict[str, dict[str, Any]],
    enabled_codes: list[str],
    *,
    require_amount: bool,
) -> bool:
    for code in enabled_codes:
        row = etf_map.get(code)
        if not row:
            continue
        if is_valid_quote_snapshot(
            float(row.get("price") or 0.0),
            float(row.get("amount") or 0.0),
            require_amount=require_amount,
        ):
            return True
    return False


def _build_symbol_maps(
    watchlist: list[WatchlistItem],
) -> tuple[list[str], dict[str, str], dict[str, str]]:
    etf_codes = [item.market_code for item in watchlist]
    watch_mc_map = {item.market_code: item.code for item in watchlist}
    bench_codes: list[str] = []
    bench_lookup: dict[str, str] = {}
    for grp, b in BENCHMARK_INDICES.items():
        mc = b.get("market_code") or ""
        if not mc:
            continue
        bench_codes.append(mc)
        bench_lookup[mc] = grp
    all_codes = list(dict.fromkeys(etf_codes + bench_codes))
    return all_codes, watch_mc_map, bench_lookup


async def fetch_tencent_batch(
    client: httpx.AsyncClient,
    watchlist: list[WatchlistItem],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """腾讯批量行情主源：提供实时量价、基准指数、五档委买/委卖挂单金额与内外盘"""
    all_codes, watch_mc_map, bench_lookup = _build_symbol_maps(watchlist)
    url = TENCENT_QUOTE_URL + ",".join(all_codes)
    resp = await client.get(
        url, headers={"User-Agent": "Mozilla/5.0"}, timeout=TENCENT_REALTIME_TIMEOUT
    )
    resp.raise_for_status()
    text = resp.content.decode("gbk", errors="ignore")

    etf_map: dict[str, dict[str, Any]] = {}
    bench_map: dict[str, dict[str, Any]] = {}

    for line in text.strip().splitlines():
        m = re.search(r'v_((?:sh|sz)\d{6})="([^"]+)"', line)
        if not m:
            continue
        mc = m.group(1)
        parts = m.group(2).split("~")
        if len(parts) < 38:
            continue
        code = parts[2]
        price = _safe_float(parts[3])
        pre_close = _safe_float(parts[4])
        open_p = _safe_float(parts[5])
        vol_lots = _safe_float(parts[6])
        outer_vol = safe_optional_float(parts[7])
        inner_vol = safe_optional_float(parts[8])

        # 五档委买/委卖金额（万元）：price * lots * 100 / 10000 = price * lots / 100
        bid5_wan = 0.0
        for idx in (9, 11, 13, 15, 17):
            bid5_wan += _safe_float(parts[idx]) * _safe_float(parts[idx + 1]) / 100.0
        ask5_wan = 0.0
        for idx in (19, 21, 23, 25, 27):
            ask5_wan += _safe_float(parts[idx]) * _safe_float(parts[idx + 1]) / 100.0

        pct_chg = _safe_float(parts[32])
        high = _safe_float(parts[33])
        low = _safe_float(parts[34])
        amount = parse_tencent_qt_amount_yuan(parts)
        vwap_raw = _safe_float(parts[51]) if len(parts) > 51 else 0.0
        iopv_raw = _safe_float(parts[78]) if len(parts) > 78 else 0.0

        parsed = {
            "code": code,
            "name": parts[1],
            "price": price,
            "pre_close": pre_close,
            "open_price": open_p,
            "high": high,
            "low": low,
            "pct_chg": pct_chg,
            "volume": vol_lots * 100.0,
            "amount": amount,
            "outer_vol": outer_vol,
            "inner_vol": inner_vol,
            "bid5_amount_wan": round(bid5_wan, 2),
            "ask5_amount_wan": round(ask5_wan, 2),
            "vwap": vwap_raw if vwap_raw > 0 else None,
            "iopv": iopv_raw if iopv_raw > 0 else None,
        }
        if mc in watch_mc_map:
            etf_map[watch_mc_map[mc]] = parsed
        if mc in bench_lookup:
            bench_map[bench_lookup[mc]] = parsed

    return etf_map, bench_map


async def fetch_sina_batch(
    client: httpx.AsyncClient,
    watchlist: list[WatchlistItem],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """新浪冷备降级源（同步拉取全部基准指数与五档，保证降级后相对溢价与盘口可用）"""
    all_codes, watch_mc_map, bench_lookup = _build_symbol_maps(watchlist)
    url = SINA_QUOTE_URL + ",".join(all_codes)
    resp = await client.get(url, headers=SINA_HEADERS, timeout=SINA_REALTIME_TIMEOUT)
    resp.raise_for_status()
    text = resp.content.decode("gbk", errors="ignore")

    etf_map: dict[str, dict[str, Any]] = {}
    bench_map: dict[str, dict[str, Any]] = {}

    for line in text.strip().splitlines():
        m = re.match(r'var hq_str_((?:sh|sz)(\d{6}))="([^"]*)"', line)
        if not m or not m.group(3):
            continue
        mc = m.group(1)
        code = m.group(2)
        p = m.group(3).split(",")
        if len(p) < 30:
            continue
        pre_close = _safe_float(p[2])
        price = _safe_float(p[3])
        pct = round((price - pre_close) / pre_close * 100.0, 2) if pre_close > 0 else 0.0
        bid5_wan = sum(_safe_float(p[i]) * _safe_float(p[i + 1]) / 10000.0 for i in (10, 12, 14, 16, 18))
        ask5_wan = sum(_safe_float(p[i]) * _safe_float(p[i + 1]) / 10000.0 for i in (20, 22, 24, 26, 28))
        parsed = {
            "code": code,
            "name": p[0],
            "open_price": _safe_float(p[1]),
            "pre_close": pre_close,
            "price": price,
            "high": _safe_float(p[4]),
            "low": _safe_float(p[5]),
            "pct_chg": pct,
            "volume": _safe_float(p[8]),
            "amount": _safe_float(p[9]),
            "bid5_amount_wan": round(bid5_wan, 2),
            "ask5_amount_wan": round(ask5_wan, 2),
        }
        if mc in watch_mc_map:
            etf_map[watch_mc_map[mc]] = parsed
        if mc in bench_lookup:
            bench_map[bench_lookup[mc]] = parsed

    return etf_map, bench_map


async def fetch_realtime_quotes(
    watchlist: list[WatchlistItem],
    transport: httpx.AsyncBaseTransport | None = None,
    client: httpx.AsyncClient | None = None,
) -> tuple[list[RealtimeQuote], dict[str, dict[str, Any]], str]:
    """
    极简一主一备实时采集（零并发、零熔断）：
    1. 腾讯为唯一默认主源（量价 + 五档盘口 + 内外盘 + 全部基准指数），正常情况不请求新浪
    2. 腾讯失败或返回空时当轮自动降级新浪（含全部基准指数与五档），下轮自动恢复尝试腾讯
    3. 腾讯与新浪均无有效行情时抛异常计入轮询错误
    返回：(quotes, benchmarks, active_source)
    """
    enabled = [w for w in watchlist if w.enabled]
    if not enabled:
        return [], {}, "none"

    enabled_codes = [w.code for w in enabled]
    now = now_cn()
    require_amount = requires_positive_turnover(now)

    tx_etfs: dict[str, dict[str, Any]] = {}
    tx_bench: dict[str, dict[str, Any]] = {}
    sina_etfs: dict[str, dict[str, Any]] = {}
    sina_bench: dict[str, dict[str, Any]] = {}
    sina_err: Exception | None = None

    async with managed_http_client(client=client, transport=transport) as active_client:
        try:
            tx_etfs, tx_bench = await fetch_tencent_batch(active_client, enabled)
        except Exception as e:
            logger.warning("Tencent realtime fetch failed: %s", e)

        tx_valid = _has_any_valid_quote(
            tx_etfs, enabled_codes, require_amount=require_amount
        )
        if not tx_valid:
            if tx_etfs:
                logger.warning(
                    "Tencent returned quotes without any valid enabled ETF (require_amount=%s), falling back to Sina",
                    require_amount,
                )
            try:
                sina_etfs, sina_bench = await fetch_sina_batch(active_client, enabled)
            except Exception as e:
                sina_err = e
                logger.error("All primary realtime quote sources failed (Sina error: %s)", e)

    sina_valid = _has_any_valid_quote(
        sina_etfs, enabled_codes, require_amount=require_amount
    )
    if tx_valid:
        active_source = "tencent"
        primary_etfs = tx_etfs
        benchmarks = tx_bench
    elif sina_valid:
        active_source = "sina"
        primary_etfs = sina_etfs
        benchmarks = sina_bench
    else:
        if sina_err is not None:
            raise RuntimeError("全部免费行情源拉取失败") from sina_err
        raise RuntimeError("全部免费行情源拉取失败（无启用标的有效行情）")

    is_tencent = active_source == "tencent"
    ts_str = now.strftime("%Y-%m-%d %H:%M:%S")
    quotes: list[RealtimeQuote] = []
    for item in enabled:
        primary = primary_etfs.get(item.code)
        if not primary:
            continue

        bench_cfg = BENCHMARK_INDICES.get(item.index_group, {})
        bench = benchmarks.get(item.index_group) or (
            benchmarks.get(bench_cfg["proxy_group"], {})
            if bench_cfg.get("proxy_group")
            else {}
        )
        bench_pct = float(bench.get("pct_chg", 0.0))
        pct_chg = float(primary.get("pct_chg", 0.0))
        price = float(primary.get("price", 0.0))
        rel_prem = round(pct_chg - bench_pct, 3) if bench else 0.0

        raw_iopv = primary.get("iopv") if is_tencent else None
        raw_vwap = primary.get("vwap") if is_tencent else None
        vwap_val = float(raw_vwap) if (raw_vwap is not None and float(raw_vwap) > 0) else None
        if raw_iopv is not None and float(raw_iopv) > 0 and price > 0:
            iopv_val: float | None = float(raw_iopv)
            iopv_prem: float | None = round((price - iopv_val) / iopv_val * 100.0, 3)
            premium_source = "iopv"
        else:
            iopv_val = None
            iopv_prem = None
            premium_source = "index_proxy"

        raw_outer = primary.get("outer_vol") if is_tencent else None
        raw_inner = primary.get("inner_vol") if is_tencent else None
        quotes.append(
            RealtimeQuote(
                code=item.code,
                name=item.name or primary.get("name", item.code),
                exchange=item.exchange,
                index_group=item.index_group,
                role=item.role,
                price=price,
                pre_close=float(primary.get("pre_close", 0.0)),
                open_price=float(primary.get("open_price", 0.0)),
                high=float(primary.get("high", 0.0)),
                low=float(primary.get("low", 0.0)),
                pct_chg=pct_chg,
                volume=float(primary.get("volume", 0.0)),
                amount=float(primary.get("amount", 0.0)),
                outer_vol=float(raw_outer) if raw_outer is not None else None,
                inner_vol=float(raw_inner) if raw_inner is not None else None,
                bid5_amount_wan=float(primary.get("bid5_amount_wan", 0.0)),
                ask5_amount_wan=float(primary.get("ask5_amount_wan", 0.0)),
                benchmark_pct=bench_pct,
                rel_premium_pct=rel_prem,
                iopv=iopv_val,
                iopv_premium_pct=iopv_prem,
                vwap=vwap_val,
                premium_source=premium_source,  # type: ignore[arg-type]
                quote_source=active_source,  # type: ignore[arg-type]
                source=active_source,
                timestamp=ts_str,
            )
        )

    if not quotes:
        raise RuntimeError("全部免费行情源拉取失败（无启用标的有效行情）")

    return quotes, benchmarks, active_source
