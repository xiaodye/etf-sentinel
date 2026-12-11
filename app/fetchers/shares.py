from __future__ import annotations

import asyncio
import io
import logging
import re
from typing import Any

import httpx
import openpyxl

from app.calendar_cn import recent_trading_days
from app.db import Database
from app.fetchers._sources import managed_http_client
from app.fetchers.history import fetch_daily_klines
from app.models import WatchlistItem

logger = logging.getLogger(__name__)

SSE_ETF_URL = "https://query.sse.com.cn/commonQuery.do"
SZSE_ETF_XLSX_URL = "https://www.szse.cn/api/report/ShowReport?SHOWTYPE=xlsx&CATALOGID=1945&TABKEY=tab1"
SZSE_ETF_JSON_URL = "https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=1945&TABKEY=tab1&PAGENO=1&PAGESIZE=10"

SSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://www.sse.com.cn/",
}
SZSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://www.szse.cn/",
}


def _parse_num(v: Any) -> float:
    if v is None:
        return 0.0
    s = str(v).replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return 0.0


async def fetch_sse_shares_for_date(
    client: httpx.AsyncClient, stat_date: str = ""
) -> tuple[str, dict[str, float]]:
    """
    从上交所官方接口获取指定日期（为空则取最新披露日）的全部沪市 ETF 总份额（单位：万份）
    返回：(actual_stat_date, {code: total_shares_wan})
    """
    params = {
        "sqlId": "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L",
        "STAT_DATE": stat_date,
    }
    resp = await client.get(SSE_ETF_URL, params=params, headers=SSE_HEADERS, timeout=12.0)
    resp.raise_for_status()
    rows = resp.json().get("result") or []
    actual_date = ""
    shares: dict[str, float] = {}
    for r in rows:
        code = str(r.get("SEC_CODE", "")).strip()
        vol = _parse_num(r.get("TOT_VOL"))
        if code and vol > 0:
            shares[code] = vol
            if not actual_date and r.get("STAT_DATE"):
                actual_date = str(r["STAT_DATE"]).strip()
    return actual_date, shares


async def fetch_szse_latest_shares(client: httpx.AsyncClient) -> tuple[str, dict[str, float]]:
    """
    从深交所官方下载 ETF 规模全量表（XLSX，约 60KB，含全部 700+ 只深市 ETF 官方份额），
    同时拉 JSON metadata 获取官方统计日期 subname。
    返回：(stat_date, {code: total_shares_wan})
    """
    meta_resp = await client.get(SZSE_ETF_JSON_URL, headers=SZSE_HEADERS, timeout=10.0)
    meta_resp.raise_for_status()
    meta_json = meta_resp.json()
    stat_date = str((meta_json[0].get("metadata") or {}).get("subname", "")).strip()

    xlsx_resp = await client.get(SZSE_ETF_XLSX_URL, headers=SZSE_HEADERS, timeout=20.0)
    xlsx_resp.raise_for_status()
    # 深交所导出的 XLSX 缺少 <dimension> 标签，必须使用 read_only=False 才能读取全表
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content), read_only=False, data_only=True)
    ws = wb.active

    shares: dict[str, float] = {}
    code_col = 0
    scale_col = -1
    scale_is_raw_shares = True  # 默认按「当前规模(份)」换算为万份
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:
            headers = [str(c or "").strip() for c in row]
            for idx, h in enumerate(headers):
                if "代码" in h:
                    code_col = idx
                if "规模" in h or "份额" in h:
                    scale_col = idx
                    scale_is_raw_shares = "万" not in h
            if scale_col == -1:
                scale_col = 3
            continue
        if not row or len(row) <= max(code_col, scale_col):
            continue
        code = re.sub(r"\D", "", str(row[code_col] or ""))
        if len(code) == 6:
            vol = _parse_num(row[scale_col])
            if vol > 0:
                shares[code] = round(vol / 10000.0, 2) if scale_is_raw_shares else round(vol, 2)
    wb.close()
    return stat_date, shares


async def sync_official_shares(
    db: Database,
    watchlist: list[WatchlistItem],
    backfill_days: int = 0,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """
    同步沪深交易所官方 ETF 份额，并合并日 K 线收盘价/成交额计算净申赎金额（亿元）。
    backfill_days > 0 时，会额外回填最近 N 个交易日的上交所历史官方份额！
    """
    enabled = [w for w in watchlist if w.enabled]
    if not enabled:
        return {"rows_saved": 0, "sse_date": "", "szse_date": ""}

    # 1. 先拉每只 ETF 最近日 K 线（用于匹配对应日期的收盘价、涨跌幅、成交额）
    kline_map: dict[str, dict[str, dict[str, Any]]] = {}
    kline_limit = max(10, backfill_days + 10)
    async with managed_http_client(client=client, transport=transport) as active_client:
        for item in enabled:
            try:
                kl = await fetch_daily_klines(active_client, item.em_secid, limit=kline_limit)
                kline_map[item.code] = {k["trade_date"]: k for k in kl}
            except Exception as e:
                logger.warning("Daily kline fetch failed for %s: %s", item.code, e)
            await asyncio.sleep(0.05 if transport is not None else 0.1)

        to_save: list[dict[str, Any]] = []
        sse_items = [w for w in enabled if w.exchange == "SH"]
        szse_items = [w for w in enabled if w.exchange == "SZ"]

        sse_latest_date = ""
        szse_latest_date = ""

        # 2. 上交所最新份额 + 可选历史回填
        dates_to_fetch = [""]
        if backfill_days > 0:
            dates_to_fetch.extend(recent_trading_days(backfill_days))

        seen_sse_dates: set[str] = set()
        for target_d in dates_to_fetch:
            try:
                actual_d, sse_shares = await fetch_sse_shares_for_date(active_client, target_d)
                if not actual_d or actual_d in seen_sse_dates:
                    continue
                seen_sse_dates.add(actual_d)
                if not sse_latest_date or actual_d > sse_latest_date:
                    sse_latest_date = actual_d
                for item in sse_items:
                    if item.code not in sse_shares:
                        continue
                    kl = (kline_map.get(item.code) or {}).get(actual_d, {})
                    to_save.append(
                        {
                            "trade_date": actual_d,
                            "code": item.code,
                            "name": item.name,
                            "exchange": "SH",
                            "index_group": item.index_group,
                            "total_shares_wan": round(sse_shares[item.code], 2),
                            "share_change_wan": 0.0,
                            "close_price": float(kl.get("close", 0.0)),
                            "pct_chg": float(kl.get("pct_chg", 0.0)),
                            "turnover_yi": float(kl.get("turnover_yi", 0.0)),
                            "est_net_flow_yi": 0.0,
                            "source": "sse_official",
                        }
                    )
            except Exception as e:
                logger.warning("SSE share sync failed for date=%r: %s", target_d, e)
            await asyncio.sleep(0.02 if transport is not None else 0.18)

        # 3. 深交所最新官方全量份额（XLSX）
        if szse_items:
            try:
                sz_date, sz_shares = await fetch_szse_latest_shares(active_client)
                szse_latest_date = sz_date
                if sz_date:
                    for item in szse_items:
                        if item.code not in sz_shares:
                            continue
                        kl = (kline_map.get(item.code) or {}).get(sz_date, {})
                        to_save.append(
                            {
                                "trade_date": sz_date,
                                "code": item.code,
                                "name": item.name,
                                "exchange": "SZ",
                                "index_group": item.index_group,
                                "total_shares_wan": round(sz_shares[item.code], 2),
                                "share_change_wan": 0.0,
                                "close_price": float(kl.get("close", 0.0)),
                                "pct_chg": float(kl.get("pct_chg", 0.0)),
                                "turnover_yi": float(kl.get("turnover_yi", 0.0)),
                                "est_net_flow_yi": 0.0,
                                "source": "szse_official",
                            }
                        )
            except Exception as e:
                logger.warning("SZSE share sync failed: %s", e)

    saved = db.upsert_daily_shares(to_save)
    logger.info(
        "Synced official shares: saved=%d, sse_latest=%s, szse_latest=%s",
        saved,
        sse_latest_date,
        szse_latest_date,
    )
    return {"rows_saved": saved, "sse_date": sse_latest_date, "szse_date": szse_latest_date}
