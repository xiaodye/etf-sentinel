from __future__ import annotations

import json

import httpx
import pytest

import app.fetchers.klines as klines_mod
from app.fetchers._sources import reset_eastmoney_kline_cooldown
from app.fetchers.klines import fetch_single_kline_series
from app.models import WatchlistItem

ETF_300 = WatchlistItem(
    code="510300",
    name="沪深300ETF华泰柏瑞",
    exchange="SH",
    index_group="HS300",
    enabled=True,
    weight=1.5,
)


@pytest.fixture(autouse=True)
def _clear_kline_cache() -> None:
    klines_mod._KLINE_CACHE.clear()
    reset_eastmoney_kline_cooldown()


@pytest.mark.asyncio
async def test_daily_kline_falls_back_to_tencent_when_eastmoney_disconnects() -> None:
    tx_payload = {
        "code": 0,
        "msg": "",
        "data": {
            "sh510300": {
                "qfqday": [
                    ["2026-12-04", "4.000", "4.040", "4.050", "3.990", "1000000"],
                    ["2026-12-07", "4.040", "4.080", "4.090", "4.030", "1200000"],
                    ["2026-12-08", "4.080", "4.100", "4.120", "4.070", "1500000"],
                    ["2026-12-09", "4.100", "4.060", "4.110", "4.050", "1100000"],
                    ["2026-12-10", "4.060", "4.120", "4.140", "4.055", "2000000"],
                ]
            }
        },
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        if "eastmoney" in request.url.host:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=json.dumps(tx_payload).encode("utf-8"))
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        bars = await fetch_single_kline_series(
            client,
            ETF_300,
            period="1d",
            limit=60,
            share_flow_map={"2026-12-10": 18.5},
        )

    assert len(bars) == 5
    last = bars[-1]
    assert last["time"] == "2026-12-10"
    assert last["open"] == 4.06
    assert last["close"] == 4.12
    assert last["high"] == 4.14
    assert last["low"] == 4.055
    assert last["pct_chg"] == pytest.approx(1.48, abs=0.02)
    assert last["amount_yi"] == pytest.approx(8.24, abs=0.05)
    assert last["ma5"] == pytest.approx((4.04 + 4.08 + 4.10 + 4.06 + 4.12) / 5, abs=1e-4)
    assert last["net_flow_yi"] == 18.5


@pytest.mark.asyncio
async def test_minute_kline_falls_back_to_tencent_mkline() -> None:
    tx_payload = {
        "code": 0,
        "msg": "",
        "data": {
            "sh510300": {
                "m5": [
                    ["202612101440", "4.090", "4.095", "4.098", "4.088", "100000", {}, "1.5"],
                    ["202612101445", "4.095", "4.105", "4.108", "4.094", "200000", {}, "3.0"],
                ]
            }
        },
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        if "eastmoney" in request.url.host:
            return httpx.Response(503, text="upstream down")
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=json.dumps(tx_payload).encode("utf-8"))
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        bars = await fetch_single_kline_series(client, ETF_300, period="5m", limit=60)

    assert len(bars) == 2
    assert bars[0]["time"] == "2026-12-10 14:40"
    assert bars[1]["time"] == "2026-12-10 14:45"
    assert bars[1]["close"] == 4.105
    assert bars[1]["pct_chg"] == pytest.approx(0.24, abs=0.02)


@pytest.mark.asyncio
async def test_history_minute_and_daily_fall_back_to_tencent() -> None:
    from app.fetchers.history import fetch_5day_minute_bars, fetch_daily_klines

    tx_min = {
        "data": {
            "sh510300": {
                "data": {
                    "date": "20261210",
                    "data": [
                        "0930 4.076 1000 407600.0",
                        "0931 4.080 2500 1019600.0",
                        "1505 4.093 3000 1224250.0",
                    ],
                }
            }
        }
    }
    tx_day = {
        "data": {
            "sh000300": {
                "day": [
                    ["2026-12-09", "3980.0", "3995.0", "4000.0", "3970.0", "100000"],
                    ["2026-12-10", "4000.0", "4016.95", "4020.0", "3990.0", "120000"],
                ]
            }
        }
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        if "eastmoney" in request.url.host:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        if "minute/query" in str(request.url):
            return httpx.Response(200, content=json.dumps(tx_min).encode("utf-8"))
        if "fqkline/get" in str(request.url):
            return httpx.Response(200, content=json.dumps(tx_day).encode("utf-8"))
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        min_rows = await fetch_5day_minute_bars(client, ETF_300)
        day_rows = await fetch_daily_klines(client, "1.000300", limit=10)

    # 1505 filtered out, delta computed for 09:31
    assert len(min_rows) == 2
    assert min_rows[0][1] == "2026-12-10"
    assert min_rows[0][2] == "09:30"
    assert min_rows[1][2] == "09:31"
    assert min_rows[1][7] == pytest.approx(1500 * 100.0)
    assert min_rows[1][8] == pytest.approx(612000.0)

    assert len(day_rows) == 2
    assert day_rows[1]["trade_date"] == "2026-12-10"
    assert day_rows[1]["close"] == 4016.95
    assert day_rows[1]["pct_chg"] == pytest.approx(0.55, abs=0.02)


@pytest.mark.asyncio
async def test_eastmoney_circuit_breaker_shared_between_klines_and_history() -> None:
    """东财在 klines 熔断后，history.fetch_daily_klines 应直接跳过东财走腾讯"""
    from app.fetchers.history import fetch_daily_klines

    em_hits = 0
    tx_day = {
        "data": {
            "sh510300": {
                "qfqday": [["2026-12-10", "4.060", "4.120", "4.140", "4.055", "2000000"]]
            },
            "sh000300": {
                "day": [["2026-12-10", "4000.0", "4016.95", "4020.0", "3990.0", "120000"]]
            },
        }
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal em_hits
        if "eastmoney" in request.url.host:
            em_hits += 1
            raise httpx.RemoteProtocolError("Server disconnected")
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=json.dumps(tx_day).encode("utf-8"))
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        bars = await fetch_single_kline_series(client, ETF_300, period="1d", limit=10)
        day_rows = await fetch_daily_klines(client, "1.000300", limit=10)

    assert len(bars) == 1
    assert len(day_rows) == 1
    assert em_hits == 1
