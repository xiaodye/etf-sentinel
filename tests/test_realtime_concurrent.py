from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.fetchers import _sources as sources_mod
from app.fetchers._sources import (
    EM_COOLDOWN_SEC,
    EM_FAILURE_THRESHOLD,
    is_eastmoney_available,
    reset_eastmoney_cooldown,
)
from app.fetchers.realtime import fetch_realtime_quotes
from app.models import WatchlistItem


@pytest.fixture(autouse=True)
def _reset_em_realtime_circuit() -> None:
    reset_eastmoney_cooldown()
    yield
    reset_eastmoney_cooldown()

WATCHLIST = [
    WatchlistItem(
        code="510300",
        name="沪深300ETF华泰柏瑞",
        exchange="SH",
        index_group="HS300",
        enabled=True,
        weight=1.5,
    ),
    WatchlistItem(
        code="159915",
        name="创业板ETF易方达",
        exchange="SZ",
        index_group="CHINEXT",
        enabled=True,
        weight=1.2,
    ),
]


def _make_em_payload(price_300: float = 4.119, amount_300: float = 610000000.0) -> dict:
    return {
        "data": {
            "diff": [
                {
                    "f12": "510300",
                    "f14": "沪深300ETF华泰柏瑞",
                    "f2": price_300,
                    "f3": 1.10,
                    "f5": 1480000,
                    "f6": amount_300,
                    "f15": 4.140,
                    "f16": 4.080,
                    "f17": 4.090,
                    "f18": 4.074,
                    "f62": 95000000.0,
                    "f66": 65000000.0,
                    "f72": 30000000.0,
                    "f184": 15.35,
                },
                {
                    "f12": "159915",
                    "f14": "创业板ETF易方达",
                    "f2": 2.310,
                    "f3": -0.45,
                    "f5": 800000,
                    "f6": 184800000.0,
                    "f15": 2.330,
                    "f16": 2.295,
                    "f17": 2.320,
                    "f18": 2.320,
                    "f62": -12000000.0,
                    "f66": -8000000.0,
                    "f72": -4000000.0,
                    "f184": -6.49,
                },
                {
                    "f12": "000300",
                    "f14": "沪深300",
                    "f2": 3980.5,
                    "f3": 0.90,
                    "f5": 0,
                    "f6": 0,
                    "f15": 3990.0,
                    "f16": 3950.0,
                    "f17": 3960.0,
                    "f18": 3945.0,
                },
                {
                    "f12": "399006",
                    "f14": "创业板指",
                    "f2": 2180.0,
                    "f3": -0.60,
                    "f5": 0,
                    "f6": 0,
                    "f15": 2200.0,
                    "f16": 2170.0,
                    "f17": 2195.0,
                    "f18": 2193.1,
                },
            ]
        }
    }


def _make_tencent_line(
    prefix: str,
    code: str,
    name: str,
    price: float,
    pre_close: float,
    pct_chg: float,
    outer_vol: int,
    inner_vol: int,
    bid_p: float,
    bid_l: int,
    ask_p: float,
    ask_l: int,
    amount: float,
) -> str:
    fields = ["0"] * 40
    fields[1] = name
    fields[2] = code
    fields[3] = f"{price:.3f}"
    fields[4] = f"{pre_close:.3f}"
    fields[5] = f"{pre_close:.3f}"
    fields[6] = "1500000"
    fields[7] = str(outer_vol)
    fields[8] = str(inner_vol)
    # 5 bid levels
    for idx in (9, 11, 13, 15, 17):
        fields[idx] = f"{bid_p:.3f}"
        fields[idx + 1] = str(bid_l)
    # 5 ask levels
    for idx in (19, 21, 23, 25, 27):
        fields[idx] = f"{ask_p:.3f}"
        fields[idx + 1] = str(ask_l)
    fields[32] = f"{pct_chg:.2f}"
    fields[33] = f"{price + 0.02:.3f}"
    fields[34] = f"{price - 0.02:.3f}"
    fields[35] = f"{price:.3f}/1500000/{int(amount)}"
    fields[37] = f"{amount / 10000:.2f}"
    return f'v_{prefix}{code}="{"~".join(fields)}";'


def _make_tencent_gbk() -> bytes:
    lines = [
        _make_tencent_line(
            "sh", "510300", "沪深300ETF华泰柏瑞", 4.125, 4.074, 1.25, 92000, 58000, 4.124, 5000, 4.126, 2000, 618750000
        ),
        _make_tencent_line(
            "sz", "159915", "创业板ETF易方达", 2.310, 2.320, -0.45, 35000, 45000, 2.309, 3000, 2.311, 4000, 184800000
        ),
        _make_tencent_line(
            "sh", "000300", "沪深300", 3980.5, 3945.0, 0.90, 0, 0, 0, 0, 0, 0, 0
        ),
        _make_tencent_line(
            "sz", "399006", "创业板指", 2180.0, 2193.1, -0.60, 0, 0, 0, 0, 0, 0, 0
        ),
    ]
    return ("\n".join(lines)).encode("gbk")


def _make_sina_gbk() -> bytes:
    # format: name,open,pre_close,price,high,low,buy,sell,vol,amount, b1_v,b1_p ... b5_v,b5_p, a1_v,a1_p ... a5_v,a5_p
    def row(mc: str, name: str, pre_c: float, price: float, vol: int, amt: float) -> str:
        parts = [
            name,
            f"{pre_c:.3f}",
            f"{pre_c:.3f}",
            f"{price:.3f}",
            f"{price + 0.02:.3f}",
            f"{price - 0.02:.3f}",
            f"{price:.3f}",
            f"{price:.3f}",
            str(vol),
            f"{amt:.2f}",
        ]
        # 5 bids (vol_shares, price) + 5 asks (vol_shares, price)
        for _ in range(5):
            parts.extend(["100000", f"{price:.3f}"])
        for _ in range(5):
            parts.extend(["50000", f"{price:.3f}"])
        parts.extend(["2026-12-10", "14:30:00", "00"])
        return f'var hq_str_{mc}="{",".join(parts)}";'

    lines = [
        row("sh510300", "沪深300ETF华泰柏瑞", 4.000, 4.100, 10000000, 41000000.0),
        row("sz159915", "创业板ETF易方达", 2.000, 1.980, 5000000, 9900000.0),
        row("sh000300", "沪深300", 4000.0, 4080.0, 200000000, 450000000000.0),
        row("sz399006", "创业板指", 2200.0, 2178.0, 150000000, 320000000000.0),
    ]
    return ("\n".join(lines)).encode("gbk")


@pytest.mark.asyncio
async def test_concurrent_eastmoney_and_tencent_merge() -> None:
    em_started = asyncio.Event()
    tx_started = asyncio.Event()
    ran_concurrently = False

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal ran_concurrently
        host = request.url.host
        if "eastmoney" in host:
            em_started.set()
            try:
                await asyncio.wait_for(tx_started.wait(), timeout=0.5)
                ran_concurrently = True
            except TimeoutError:
                pass
            return httpx.Response(200, content=json.dumps(_make_em_payload()).encode("utf-8"))
        if "gtimg" in host:
            tx_started.set()
            try:
                await asyncio.wait_for(em_started.wait(), timeout=0.5)
                ran_concurrently = True
            except TimeoutError:
                pass
            return httpx.Response(200, content=_make_tencent_gbk())
        return httpx.Response(500)

    transport = httpx.MockTransport(handler)
    quotes, benchmarks, source = await fetch_realtime_quotes(WATCHLIST, transport=transport)

    assert ran_concurrently is True, "Eastmoney and Tencent requests must run concurrently"
    assert source == "tencent+eastmoney"
    assert len(quotes) == 2
    assert "HS300" in benchmarks and benchmarks["HS300"]["pct_chg"] == 0.9

    q300 = next(q for q in quotes if q.code == "510300")
    # Must take price & amount from Tencent primary (4.125 / 618.75M), NOT Eastmoney (4.119 / 610M)
    assert q300.price == 4.125
    assert q300.amount == 618_750_000.0
    assert q300.pct_chg == 1.25
    assert q300.quote_source == "tencent"
    assert q300.main_net_inflow == 95_000_000.0
    assert q300.main_flow_status == "live"
    assert q300.main_flow_updated_at != ""
    assert q300.outer_vol == 92000.0
    assert q300.inner_vol == 58000.0
    # 5 levels * (4.124 * 5000 / 100) = 5 * 206.2 = 1031.0
    assert q300.bid5_amount_wan == 1031.0
    assert q300.rel_premium_pct == pytest.approx(0.35, abs=1e-3)


@pytest.mark.asyncio
async def test_eastmoney_failure_falls_back_to_tencent_with_gbk() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if "eastmoney" in request.url.host:
            return httpx.Response(503, text="upstream down")
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=_make_tencent_gbk())
        return httpx.Response(500)

    transport = httpx.MockTransport(handler)
    quotes, benchmarks, source = await fetch_realtime_quotes(WATCHLIST, transport=transport)

    assert source == "tencent"
    assert len(quotes) == 2
    assert benchmarks["HS300"]["name"] == "沪深300"
    q300 = next(q for q in quotes if q.code == "510300")
    assert q300.name == "沪深300ETF华泰柏瑞"
    assert q300.price == 4.125
    assert q300.outer_vol == 92000.0
    assert q300.quote_source == "tencent"
    assert q300.main_net_inflow is None
    assert q300.main_flow_status == "unavailable"


@pytest.mark.asyncio
async def test_both_primary_sources_fail_falls_back_to_sina_gbk() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if "eastmoney" in request.url.host:
            raise httpx.ConnectError("em blocked")
        if "gtimg" in request.url.host:
            return httpx.Response(502, text="tx error")
        if "sinajs" in request.url.host:
            return httpx.Response(200, content=_make_sina_gbk())
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    quotes, benchmarks, source = await fetch_realtime_quotes(WATCHLIST, transport=transport)

    assert source == "sina"
    assert benchmarks["HS300"]["pct_chg"] == 2.0
    assert benchmarks["CHINEXT"]["pct_chg"] == -1.0
    assert len(quotes) == 2
    q300 = next(q for q in quotes if q.code == "510300")
    assert q300.quote_source == "sina"
    assert q300.outer_vol is None
    assert q300.inner_vol is None
    assert q300.main_net_inflow is None
    assert q300.price == 4.1
    assert q300.pct_chg == 2.5
    assert q300.rel_premium_pct == pytest.approx(0.5, abs=1e-3)
    # 5 bids * (100000 * 4.1 / 10000) = 205.0
    assert q300.bid5_amount_wan == 205.0


@pytest.mark.asyncio
async def test_all_sources_return_http_200_empty_body_raises_runtime_error() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if "eastmoney" in request.url.host:
            return httpx.Response(200, content=b'{"data": null}')
        return httpx.Response(200, content=b"")

    transport = httpx.MockTransport(handler)
    with pytest.raises(RuntimeError, match="全部免费行情源拉取失败"):
        await fetch_realtime_quotes(WATCHLIST, transport=transport)


@pytest.mark.asyncio
async def test_all_sources_fail_raises_runtime_error() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="down")

    transport = httpx.MockTransport(handler)
    with pytest.raises(RuntimeError, match="全部免费行情源拉取失败"):
        await fetch_realtime_quotes(WATCHLIST, transport=transport)


@pytest.mark.asyncio
async def test_eastmoney_30m_circuit_breaker_single_probe_reopen_and_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    em_calls = 0
    em_should_fail = True
    probe_gate = asyncio.Event()
    probe_entered = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal em_calls
        if "eastmoney" in request.url.host:
            em_calls += 1
            if probe_gate.is_set() is False and sources_mod._em_cooldown_until > 0:
                probe_entered.set()
                await probe_gate.wait()
            if em_should_fail:
                raise httpx.ReadTimeout("em timed out")
            return httpx.Response(200, content=json.dumps(_make_em_payload()).encode("utf-8"))
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=_make_tencent_gbk())
        return httpx.Response(500)

    transport = httpx.MockTransport(handler)
    assert EM_COOLDOWN_SEC == 1800.0

    # First 2 consecutive failures trip 30-minute cooldown
    probe_gate.set()
    for _ in range(EM_FAILURE_THRESHOLD):
        _, _, source = await fetch_realtime_quotes(WATCHLIST, transport=transport)
        assert source == "tencent"

    assert em_calls == EM_FAILURE_THRESHOLD
    assert is_eastmoney_available() is False

    # During 30-min cooldown, Eastmoney must be skipped completely
    _, _, source = await fetch_realtime_quotes(WATCHLIST, transport=transport)
    assert source == "tencent"
    assert em_calls == EM_FAILURE_THRESHOLD

    # Simulate cooldown expiry -> half-open state: concurrent callers must allow ONLY ONE single probe,
    # and a failed probe must immediately re-open the 30-minute cooldown on 1 attempt.
    probe_gate.clear()
    monkeypatch.setattr(sources_mod, "_em_cooldown_until", time.time() - 1.0)

    t1 = asyncio.create_task(fetch_realtime_quotes(WATCHLIST, transport=transport))
    await probe_entered.wait()
    # Second concurrent poll while probe is in flight skips Eastmoney immediately
    _, _, concurrent_src = await fetch_realtime_quotes(WATCHLIST, transport=transport)
    assert concurrent_src == "tencent"
    assert em_calls == EM_FAILURE_THRESHOLD + 1

    probe_gate.set()
    _, _, failed_probe_src = await t1
    assert failed_probe_src == "tencent"
    # Single failed probe immediately re-opened 30m cooldown
    assert is_eastmoney_available() is False
    assert sources_mod._em_cooldown_until > time.time() + 1700.0

    # Simulate cooldown expiring again -> probe succeeds and resets circuit
    em_should_fail = False
    monkeypatch.setattr(sources_mod, "_em_cooldown_until", time.time() - 1.0)
    quotes, _, recovered_src = await fetch_realtime_quotes(WATCHLIST, transport=transport)
    assert recovered_src == "tencent+eastmoney"
    assert em_calls == EM_FAILURE_THRESHOLD + 2
    assert is_eastmoney_available() is True
    assert sources_mod._em_cooldown_until == 0.0
    assert next(q for q in quotes if q.code == "510300").main_net_inflow == 95_000_000.0


@pytest.mark.asyncio
async def test_shared_http_client_is_reused_and_not_closed() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        if "eastmoney" in request.url.host:
            return httpx.Response(200, content=json.dumps(_make_em_payload()).encode("utf-8"))
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=_make_tencent_gbk())
        return httpx.Response(500)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as shared_client:
        _, _, src1 = await fetch_realtime_quotes(WATCHLIST, client=shared_client)
        assert shared_client.is_closed is False
        _, _, src2 = await fetch_realtime_quotes(WATCHLIST, client=shared_client)
        assert shared_client.is_closed is False
        assert src1 == "tencent+eastmoney"
        assert src2 == "tencent+eastmoney"
