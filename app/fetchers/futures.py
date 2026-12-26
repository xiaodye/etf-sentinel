from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from app.calendar_cn import now_cn
from app.config import INDEX_FUTURES_MAP
from app.fetchers._sources import managed_http_client
from app.models import FuturesQuote

logger = logging.getLogger(__name__)

SINA_FUTURES_URL = "https://hq.sinajs.cn/list="
SINA_FUTURES_TIMEOUT = 2.0
SINA_FUTURES_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://finance.sina.com.cn",
}


def _safe_float(v: Any, default: float = 0.0) -> float:
    if v is None or v == "" or v == "-":
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


async def fetch_sina_futures(
    benchmarks: dict[str, dict[str, Any]],
    *,
    client: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = SINA_FUTURES_TIMEOUT,
) -> dict[str, FuturesQuote]:
    """
    采集新浪免费四大股指期货主力连续实时行情（IF0/IH0/IC0/IM0），
    并结合同轮现货基准指数最新价计算实时基差率 basis_pct。
    独立短超时（默认 2.0s），绝不阻塞或影响主行情。
    """
    sina_codes = [cfg["sina_code"] for cfg in INDEX_FUTURES_MAP.values()]
    code_to_meta = {
        cfg["symbol"]: (group, cfg["name"]) for group, cfg in INDEX_FUTURES_MAP.items()
    }
    url = SINA_FUTURES_URL + ",".join(sina_codes)

    async with managed_http_client(client=client, transport=transport) as active_client:
        resp = await active_client.get(url, headers=SINA_FUTURES_HEADERS, timeout=timeout)
        resp.raise_for_status()
        text = resp.content.decode("gbk", errors="ignore")

    ts_str = now_cn().strftime("%Y-%m-%d %H:%M:%S")
    result: dict[str, FuturesQuote] = {}

    for line in text.strip().splitlines():
        m = re.match(r'var hq_str_nf_([A-Z0-9]+)="([^"]*)"', line.strip())
        if not m or not m.group(2):
            continue
        symbol = m.group(1)
        meta = code_to_meta.get(symbol)
        if not meta:
            continue
        index_group, default_name = meta
        parts = m.group(2).split(",")
        if len(parts) < 15:
            continue

        # 新浪 CFFEX 股指期货字段顺序：
        # 0:open 1:high 2:low 3:latest 4:volume 5:amount 6:open_interest ... 13:pre_settle 14:pre_close
        price = _safe_float(parts[3])
        if price <= 0:
            continue
        volume = _safe_float(parts[4])
        open_interest = _safe_float(parts[6])
        pre_settle = _safe_float(parts[13])
        if pre_settle <= 0:
            pre_settle = _safe_float(parts[14])

        pct_chg = (
            round((price - pre_settle) / pre_settle * 100.0, 2)
            if pre_settle > 0
            else 0.0
        )
        spot_price = _safe_float((benchmarks.get(index_group) or {}).get("price"))
        basis_pct = (
            round((price - spot_price) / spot_price * 100.0, 3)
            if spot_price > 0
            else 0.0
        )

        result[symbol] = FuturesQuote(
            symbol=symbol,
            index_group=index_group,
            name=default_name,
            price=price,
            pre_settle=pre_settle,
            pct_chg=pct_chg,
            basis_pct=basis_pct,
            volume=volume,
            open_interest=open_interest,
            timestamp=ts_str,
        )

    return result


class SinaFuturesProvider:
    """新浪免费股指期货实时辅助 Provider（IF0/IH0/IC0/IM0）"""

    def __init__(self, timeout: float = SINA_FUTURES_TIMEOUT) -> None:
        self.timeout = timeout

    async def fetch_futures(
        self,
        benchmarks: dict[str, dict[str, Any]],
        *,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> dict[str, FuturesQuote]:
        return await fetch_sina_futures(
            benchmarks,
            client=client,
            transport=transport,
            timeout=self.timeout,
        )
