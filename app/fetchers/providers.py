from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

import httpx

from app.models import FuturesQuote, RealtimeQuote, WatchlistItem


@runtime_checkable
class QuoteProvider(Protocol):
    """可插拔实时 ETF + 基准指数行情 Provider 协议（未来可平滑接入 QMT/掘金等 L2 数据源）"""

    async def fetch_quotes(
        self,
        watchlist: list[WatchlistItem],
        *,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> tuple[list[RealtimeQuote], dict[str, dict[str, Any]], str]: ...


@runtime_checkable
class FuturesProvider(Protocol):
    """可插拔股指期货实时辅助行情 Provider 协议（如新浪 IF0/IH0/IC0/IM0）"""

    async def fetch_futures(
        self,
        benchmarks: dict[str, dict[str, Any]],
        *,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> dict[str, FuturesQuote]: ...


class FreeQuoteProvider:
    """默认免费实时行情 Provider：腾讯为主源（含真 IOPV/VWAP/五档/内外盘），新浪冷备兜底"""

    async def fetch_quotes(
        self,
        watchlist: list[WatchlistItem],
        *,
        client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> tuple[list[RealtimeQuote], dict[str, dict[str, Any]], str]:
        from app.fetchers.realtime import fetch_realtime_quotes

        return await fetch_realtime_quotes(
            watchlist, transport=transport, client=client
        )
