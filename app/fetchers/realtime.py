from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx

from app.calendar_cn import now_cn
from app.config import BENCHMARK_INDICES
from app.fetchers._sources import (
    EM_COOLDOWN_SEC,
    EM_FAILURE_THRESHOLD,
    is_eastmoney_available,
    managed_http_client,
    parse_tencent_qt_amount_yuan,
    record_eastmoney_failure,
    record_eastmoney_success,
    reset_eastmoney_cooldown,
    secid_to_market_code,
    try_acquire_eastmoney,
)
from app.models import RealtimeQuote, WatchlistItem

logger = logging.getLogger(__name__)

EM_QUOTE_URL = "https://push2.eastmoney.com/api/qt/ulist.np/get"
TENCENT_QUOTE_URL = "https://qt.gtimg.cn/q="
SINA_QUOTE_URL = "https://hq.sinajs.cn/list="

EM_REALTIME_TIMEOUT = 2.5
TENCENT_REALTIME_TIMEOUT = 3.0
SINA_REALTIME_TIMEOUT = 3.0

EM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}
SINA_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://finance.sina.com.cn",
}


def _build_symbol_maps(
    watchlist: list[WatchlistItem],
) -> tuple[list[str], dict[str, str], dict[str, str]]:
    etf_codes = [item.market_code for item in watchlist]
    watch_mc_map = {item.market_code: item.code for item in watchlist}
    bench_codes: list[str] = []
    bench_lookup: dict[str, str] = {}
    for grp, b in BENCHMARK_INDICES.items():
        if not b.get("secid"):
            continue
        mc = secid_to_market_code(b["secid"])
        bench_codes.append(mc)
        bench_lookup[mc] = grp
    all_codes = list(dict.fromkeys(etf_codes + bench_codes))
    return all_codes, watch_mc_map, bench_lookup


def _safe_optional_float(v: Any) -> float | None:
    if v is None or v == "-" or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _safe_float(v: Any, default: float = 0.0) -> float:
    parsed = _safe_optional_float(v)
    return default if parsed is None else parsed


async def fetch_eastmoney_batch(
    client: httpx.AsyncClient,
    watchlist: list[WatchlistItem],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """一次 HTTP 请求同时拉取全部监控 ETF + 全部基准指数的实时行情与主力资金流"""
    secids = [item.em_secid for item in watchlist]
    bench_secids = [b["secid"] for b in BENCHMARK_INDICES.values() if b.get("secid")]
    all_secids = list(dict.fromkeys(secids + bench_secids))

    params = {
        "fltt": "2",
        "invt": "2",
        "fields": "f12,f14,f2,f3,f5,f6,f15,f16,f17,f18,f62,f66,f72,f184",
        "secids": ",".join(all_secids),
    }
    resp = await client.get(
        EM_QUOTE_URL, params=params, headers=EM_HEADERS, timeout=EM_REALTIME_TIMEOUT
    )
    resp.raise_for_status()
    payload = resp.json()
    diffs = (payload.get("data") or {}).get("diff") or []

    watch_codes = {item.code for item in watchlist}
    bench_code_to_group = {
        b["code"]: grp for grp, b in BENCHMARK_INDICES.items() if b.get("code")
    }

    etf_map: dict[str, dict[str, Any]] = {}
    bench_map: dict[str, dict[str, Any]] = {}

    for row in diffs:
        code = str(row.get("f12", ""))
        parsed = {
            "code": code,
            "name": str(row.get("f14", "")),
            "price": _safe_float(row.get("f2")),
            "pct_chg": _safe_float(row.get("f3")),
            "volume": _safe_float(row.get("f5")) * 100.0,
            "amount": _safe_float(row.get("f6")),
            "high": _safe_float(row.get("f15")),
            "low": _safe_float(row.get("f16")),
            "open_price": _safe_float(row.get("f17")),
            "pre_close": _safe_float(row.get("f18")),
            "main_net_inflow": _safe_optional_float(row.get("f62")),
            "super_large_inflow": _safe_optional_float(row.get("f66")),
            "large_inflow": _safe_optional_float(row.get("f72")),
            "main_ratio_pct": _safe_optional_float(row.get("f184")),
        }
        if code in watch_codes:
            etf_map[code] = parsed
        if code in bench_code_to_group:
            bench_map[bench_code_to_group[code]] = parsed

    return etf_map, bench_map


async def fetch_tencent_batch(
    client: httpx.AsyncClient,
    watchlist: list[WatchlistItem],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """腾讯批量行情主源：提供实时量价、8 大基准指数、五档委买/委卖挂单金额与内外盘"""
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
        outer_vol = _safe_float(parts[7])
        inner_vol = _safe_float(parts[8])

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
    """新浪第二备源（同步拉取 8 大基准指数，保证降级后相对溢价计算可用）"""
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
    now_ts: float | None = None,
) -> tuple[list[RealtimeQuote], dict[str, dict[str, Any]], str]:
    """
    融合采集：
    1. 腾讯为唯一默认主源（量价 + 五档盘口 + 内外盘 + 8 大基准指数）
    2. 东财仅作可选增强源并发拉取主力资金流（连续失败进入 30 分钟长熔断，绝不覆盖主源量价）
    3. 腾讯失败或返回空时自动降级新浪（含 8 大基准指数）；全源无有效行情时抛异常计入轮询错误
    返回：(quotes, benchmarks, active_source)
    """
    enabled = [w for w in watchlist if w.enabled]
    if not enabled:
        return [], {}, "none"

    em_etfs: dict[str, dict[str, Any]] = {}
    tx_etfs: dict[str, dict[str, Any]] = {}
    tx_bench: dict[str, dict[str, Any]] = {}
    sina_etfs: dict[str, dict[str, Any]] = {}
    sina_bench: dict[str, dict[str, Any]] = {}
    em_ok = False
    sina_err: Exception | None = None

    async with managed_http_client(client=client, transport=transport) as active_client:
        use_em = try_acquire_eastmoney(now_ts=now_ts)
        if use_em:
            em_res, tx_res = await asyncio.gather(
                fetch_eastmoney_batch(active_client, enabled),
                fetch_tencent_batch(active_client, enabled),
                return_exceptions=True,
            )
            if isinstance(em_res, BaseException):
                logger.warning("Eastmoney realtime fetch failed: %s", em_res)
                record_eastmoney_failure(now_ts=now_ts)
            else:
                em_etfs, _ = em_res
                if em_etfs:
                    record_eastmoney_success()
                    em_ok = True
                else:
                    record_eastmoney_failure(now_ts=now_ts)
        else:
            tx_res_list = await asyncio.gather(
                fetch_tencent_batch(active_client, enabled),
                return_exceptions=True,
            )
            tx_res = tx_res_list[0]

        if isinstance(tx_res, BaseException):
            logger.warning("Tencent realtime fetch failed: %s", tx_res)
        else:
            tx_etfs, tx_bench = tx_res

        if not tx_etfs:
            try:
                sina_etfs, sina_bench = await fetch_sina_batch(active_client, enabled)
            except Exception as e:
                sina_err = e
                logger.error("All primary realtime quote sources failed (Sina error: %s)", e)

    source_tags: list[str] = []
    if tx_etfs:
        source_tags.append("tencent")
    elif sina_etfs:
        source_tags.append("sina")

    if not source_tags:
        if sina_err is not None:
            raise RuntimeError("全部免费行情源拉取失败") from sina_err
        raise RuntimeError("全部免费行情源拉取失败（返回空行情）")

    if em_ok:
        source_tags.append("eastmoney")

    benchmarks = tx_bench if tx_etfs else sina_bench
    ts_str = now_cn().strftime("%Y-%m-%d %H:%M:%S")
    active_source = "+".join(source_tags)

    quotes: list[RealtimeQuote] = []
    for item in enabled:
        em = em_etfs.get(item.code)
        tx = tx_etfs.get(item.code)
        sn = sina_etfs.get(item.code)
        primary = tx or sn
        if not primary:
            continue
        q_source = "tencent" if tx is not None else "sina"
        em_main = (em or {}).get("main_net_inflow")
        has_live_em = em is not None and em_main is not None

        bench_cfg = BENCHMARK_INDICES.get(item.index_group, {})
        bench = benchmarks.get(item.index_group) or (
            benchmarks.get(bench_cfg["proxy_group"], {})
            if bench_cfg.get("proxy_group")
            else {}
        )
        bench_pct = float(bench.get("pct_chg", 0.0))
        pct_chg = float(primary.get("pct_chg", 0.0))
        rel_prem = round(pct_chg - bench_pct, 3) if bench else 0.0

        quotes.append(
            RealtimeQuote(
                code=item.code,
                name=item.name or primary.get("name", item.code),
                exchange=item.exchange,
                index_group=item.index_group,
                price=float(primary.get("price", 0.0)),
                pre_close=float(primary.get("pre_close", 0.0)),
                open_price=float(primary.get("open_price", 0.0)),
                high=float(primary.get("high", 0.0)),
                low=float(primary.get("low", 0.0)),
                pct_chg=pct_chg,
                volume=float(primary.get("volume", 0.0)),
                amount=float(primary.get("amount", 0.0)),
                main_net_inflow=float(em_main) if has_live_em else None,
                super_large_inflow=(em or {}).get("super_large_inflow") if has_live_em else None,
                large_inflow=(em or {}).get("large_inflow") if has_live_em else None,
                main_ratio_pct=(em or {}).get("main_ratio_pct") if has_live_em else None,
                outer_vol=float(tx["outer_vol"]) if tx is not None else None,
                inner_vol=float(tx["inner_vol"]) if tx is not None else None,
                bid5_amount_wan=float(primary.get("bid5_amount_wan", 0.0)),
                ask5_amount_wan=float(primary.get("ask5_amount_wan", 0.0)),
                benchmark_pct=bench_pct,
                rel_premium_pct=rel_prem,
                quote_source=q_source,  # type: ignore[arg-type]
                main_flow_status="live" if has_live_em else "unavailable",
                main_flow_updated_at=ts_str[11:19] if has_live_em else "",
                source=active_source,
                timestamp=ts_str,
            )
        )

    if not quotes:
        raise RuntimeError("全部免费行情源拉取失败（无启用标的有效行情）")

    return quotes, benchmarks, active_source
