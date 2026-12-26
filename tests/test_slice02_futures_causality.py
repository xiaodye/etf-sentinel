from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.calendar_cn import SH_TZ
from app.db import Database
from app.engine.detector import AnomalyDetector
from app.fetchers.futures import SinaFuturesProvider, fetch_sina_futures
from app.fetchers.providers import FuturesProvider
from app.models import FuturesQuote, RealtimeQuote
from app.scheduler import SentinelService


def _make_sina_futures_gbk(
    *,
    if_price: float = 4004.0,
    if_pre_settle: float = 4000.0,
    ih_price: float = 2710.0,
    ih_pre_settle: float = 2700.0,
    ic_price: float = 6200.0,
    ic_pre_settle: float = 6250.0,
    im_price: float = 5820.0,
    im_pre_settle: float = 5800.0,
) -> bytes:
    def line(sym: str, name: str, price: float, pre_settle: float, vol: int, oi: int) -> str:
        fields = ["0"] * 50
        fields[0] = f"{pre_settle:.3f}"
        fields[1] = f"{max(price, pre_settle):.3f}"
        fields[2] = f"{min(price, pre_settle):.3f}"
        fields[3] = f"{price:.3f}"
        fields[4] = str(vol)
        fields[5] = "100000000.000"
        fields[6] = f"{oi:.3f}"
        fields[13] = f"{pre_settle:.3f}"
        fields[14] = f"{pre_settle:.3f}"
        fields[49] = name
        return f'var hq_str_nf_{sym}="{",".join(fields)}";'

    rows = [
        line("IF0", "沪深300指数期货连续", if_price, if_pre_settle, 44816, 150770),
        line("IH0", "上证50指数期货连续", ih_price, ih_pre_settle, 24858, 56961),
        line("IC0", "中证500指数期货连续", ic_price, ic_pre_settle, 76902, 150389),
        line("IM0", "中证1000指数期货连续", im_price, im_pre_settle, 193140, 264488),
    ]
    return "\n".join(rows).encode("gbk")


def _tx_quote_body(price_etf: float = 4.01, price_idx: float = 4000.0) -> bytes:
    def row(mc: str, code: str, name: str, price: float, pre: float, pct: float) -> str:
        f = ["0"] * 82
        f[1] = name
        f[2] = code
        f[3] = f"{price:.3f}"
        f[4] = f"{pre:.3f}"
        f[5] = f"{pre:.3f}"
        f[6] = "100000"
        f[7] = "60000"
        f[8] = "40000"
        f[32] = f"{pct:.2f}"
        f[33] = f"{price:.3f}"
        f[34] = f"{price:.3f}"
        f[35] = f"{price:.3f}/100000/40000000"
        f[51] = f"{price:.4f}"
        f[78] = f"{price:.4f}"
        return f'v_{mc}="{"~".join(f)}";'

    return "\n".join(
        [
            row("sh510300", "510300", "沪深300ETF华泰柏瑞", price_etf, 4.000, 0.25),
            row("sh000300", "000300", "沪深300", price_idx, 4000.0, 0.00),
            row("sh000016", "000016", "上证50", 2700.0, 2700.0, 0.00),
            row("sh000905", "000905", "中证500", 6250.0, 6250.0, 0.00),
            row("sh000852", "000852", "中证1000", 5800.0, 5800.0, 0.00),
        ]
    ).encode("gbk")


@pytest.mark.asyncio
async def test_sina_futures_provider_parses_all_four_and_computes_basis() -> None:
    provider = SinaFuturesProvider()
    assert isinstance(provider, FuturesProvider)

    async def handler(request: httpx.Request) -> httpx.Response:
        assert "hq.sinajs.cn" in request.url.host
        assert "nf_IF0" in str(request.url)
        assert "nf_IM0" in str(request.url)
        return httpx.Response(200, content=_make_sina_futures_gbk())

    benchmarks = {
        "HS300": {"price": 4000.0, "pct_chg": 0.0},
        "SSE50": {"price": 2700.0, "pct_chg": 0.0},
        "CSI500": {"price": 6250.0, "pct_chg": 0.0},
        "CSI1000": {"price": 5800.0, "pct_chg": 0.0},
    }
    futures = await fetch_sina_futures(benchmarks, transport=httpx.MockTransport(handler))
    assert set(futures.keys()) == {"IF0", "IH0", "IC0", "IM0"}

    if0 = futures["IF0"]
    assert if0.index_group == "HS300"
    assert if0.price == 4004.0
    assert if0.pre_settle == 4000.0
    assert if0.pct_chg == pytest.approx(0.10, abs=1e-3)
    # basis = (4004 - 4000) / 4000 * 100 = +0.100%
    assert if0.basis_pct == pytest.approx(0.10, abs=1e-3)
    assert if0.volume == 44816.0
    assert if0.open_interest == 150770.0

    ic0 = futures["IC0"]
    assert ic0.index_group == "CSI500"
    assert ic0.pct_chg == pytest.approx(-0.80, abs=1e-3)
    assert ic0.basis_pct == pytest.approx(-0.80, abs=1e-3)


@pytest.mark.asyncio
async def test_t10_futures_timeout_is_strictly_isolated_from_primary_etf_poll(
    tmp_path: Path,
) -> None:
    """T10: Futures endpoint timeout never degrades ETF poll, increments consecutive_errors, or fires HEALTH alert."""

    async def handler(request: httpx.Request) -> httpx.Response:
        if "gtimg.cn" in request.url.host:
            return httpx.Response(200, content=_tx_quote_body())
        if "sinajs.cn" in request.url.host:
            raise httpx.ReadTimeout("futures timeout")
        return httpx.Response(404)

    db = Database(tmp_path / "t10.db")
    db.set_config(
        "watchlist",
        [
            {
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "role": "leader",
                "enabled": True,
                "weight": 1.5,
            }
        ],
    )
    # Seed 3 days baseline so baseline_insufficient does not interfere
    bars = [
        ("510300", d, "10:00", 4.0, 4.0, 4.0, 4.0, 1_000_000, 4_000_000.0)
        for d in ("2026-12-22", "2026-12-23", "2026-12-24")
    ]
    db.upsert_minute_bars(bars)

    svc = SentinelService(db, transport=httpx.MockTransport(handler))
    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=SH_TZ)
    await svc.poll_once(now=t0)

    assert svc.detector.consecutive_errors == 0
    assert svc.detector.latest_source == "tencent"
    assert len(svc.detector.latest_quotes) == 1
    assert svc.detector.latest_futures == {}
    assert svc.detector.latest_group_causality.get("HS300") == "UNAVAILABLE"
    assert db.get_alerts(level="HEALTH") == []

    degraded = svc.build_degraded_items(now=t0)
    assert len(degraded) == 1
    assert degraded[0]["code"] == "futures_unavailable"
    assert degraded[0]["severity"] == "info"
    assert "期指辅助暂不可用" in degraded[0]["label"]
    await svc.stop()


def test_causality_futures_led_vs_etf_led_vs_sync_and_unmapped(tmp_path: Path) -> None:
    db = Database(tmp_path / "causality.db")
    bars = [
        (code, d, mm, 4.0, 4.0, 4.0, 4.0, 2_500_000, 10_000_000.0)
        for code in ("510300", "588000")
        for d in ("2026-11-24", "2026-11-25", "2026-11-26")
        for mm in ("10:00", "10:01", "10:02", "10:03", "10:04", "10:05")
    ]
    db.upsert_minute_bars(bars)

    det = AnomalyDetector(db)
    t0 = datetime(2026, 11, 27, 10, 0, 0, tzinfo=SH_TZ)

    # Frame 0: flat baseline
    det.process_quotes(
        [
            RealtimeQuote(
                code="510300",
                name="沪深300ETF华泰柏瑞",
                exchange="SH",
                index_group="HS300",
                role="leader",
                price=4.000,
                amount=500_000_000.0,
                iopv=4.000,
                iopv_premium_pct=0.0,
                premium_source="iopv",
            ),
            RealtimeQuote(
                code="588000",
                name="科创50ETF华夏",
                exchange="SH",
                index_group="STAR50",
                role="leader",
                price=1.000,
                amount=200_000_000.0,
                iopv=1.000,
                iopv_premium_pct=0.0,
                premium_source="iopv",
            ),
        ],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=t0,
        futures={
            "IF0": FuturesQuote(
                symbol="IF0", index_group="HS300", name="沪深300期指", price=4000.0, pre_settle=4000.0, basis_pct=0.0
            )
        },
    )

    # Scenario 1 (30s later): IF0 spikes +0.40% and basis widens +0.18%, ETF IOPV barely moves (+0.01%) -> FUTURES_LED
    t1 = t0 + timedelta(seconds=30)
    det.process_quotes(
        [
            RealtimeQuote(
                code="510300",
                name="沪深300ETF华泰柏瑞",
                exchange="SH",
                index_group="HS300",
                role="leader",
                price=4.010,
                amount=520_000_000.0,
                iopv=4.0096,
                iopv_premium_pct=0.01,
                premium_source="iopv",
            ),
            RealtimeQuote(
                code="588000",
                name="科创50ETF华夏",
                exchange="SH",
                index_group="STAR50",
                role="leader",
                price=1.002,
                amount=210_000_000.0,
                iopv=1.002,
                iopv_premium_pct=0.0,
                premium_source="iopv",
            ),
        ],
        {"HS300": {"price": 4008.8, "pct_chg": 0.22}},
        "tencent",
        now=t1,
        futures={
            "IF0": FuturesQuote(
                symbol="IF0", index_group="HS300", name="沪深300期指", price=4016.0, pre_settle=4000.0, pct_chg=0.40, basis_pct=0.18
            )
        },
    )
    assert det.latest_futures["IF0"].pct_30s == pytest.approx(0.40, abs=0.02)
    assert det.latest_futures["IF0"].delta_basis_60s == pytest.approx(0.18, abs=0.02)
    assert det.latest_group_causality["HS300"] == "FUTURES_LED"
    # STAR50 has no mapped futures -> always UNAVAILABLE
    assert det.latest_group_causality["STAR50"] == "UNAVAILABLE"

    # Scenario 2 (fresh detector): ETF explodes 4x volume & IOPV jumps +0.18% while IF0 basis stays flat -> ETF_LED
    det2 = AnomalyDetector(db)
    det2.process_quotes(
        [
            RealtimeQuote(
                code="510300",
                name="沪深300ETF华泰柏瑞",
                exchange="SH",
                index_group="HS300",
                role="leader",
                price=4.000,
                amount=500_000_000.0,
                iopv=4.000,
                iopv_premium_pct=0.0,
                premium_source="iopv",
            )
        ],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=t0,
        futures={
            "IF0": FuturesQuote(
                symbol="IF0", index_group="HS300", name="沪深300期指", price=4000.0, pre_settle=4000.0, basis_pct=0.0
            )
        },
    )
    det2.process_quotes(
        [
            RealtimeQuote(
                code="510300",
                name="沪深300ETF华泰柏瑞",
                exchange="SH",
                index_group="HS300",
                role="leader",
                price=4.012,
                amount=545_000_000.0,  # +45M in 60s = 4.5x of 10M median
                iopv=4.0048,
                iopv_premium_pct=0.18,
                premium_source="iopv",
            )
        ],
        {"HS300": {"price": 4004.8, "pct_chg": 0.12}},
        "tencent",
        now=t0 + timedelta(seconds=60),
        futures={
            "IF0": FuturesQuote(
                symbol="IF0", index_group="HS300", name="沪深300期指", price=4006.0, pre_settle=4000.0, pct_chg=0.15, basis_pct=0.03
            )
        },
    )
    assert det2.latest_group_causality["HS300"] == "ETF_LED"


def test_live_api_and_sse_expose_futures_and_group_causality(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = Database(tmp_path / "api_fut.db")
    svc = SentinelService(db)
    svc.detector.latest_quotes = [
        RealtimeQuote(
            code="510300",
            name="沪深300ETF华泰柏瑞",
            exchange="SH",
            index_group="HS300",
            role="leader",
            price=4.01,
            amount=300_000_000.0,
            iopv=4.00,
            iopv_premium_pct=0.25,
            premium_source="iopv",
        )
    ]
    svc.detector.latest_futures = {
        "IF0": FuturesQuote(
            symbol="IF0",
            index_group="HS300",
            name="沪深300期指",
            price=4012.0,
            pre_settle=4000.0,
            pct_chg=0.30,
            basis_pct=0.12,
            pct_30s=0.15,
            pct_60s=0.22,
            delta_basis_60s=0.05,
        )
    }
    svc.detector.latest_group_causality = {"HS300": "ETF_LED"}
    svc.detector.latest_source = "tencent"

    monkeypatch.setattr(main_module, "db", db)
    monkeypatch.setattr(main_module, "service", svc)
    client = TestClient(main_module.app)

    live = client.get("/api/live").json()
    assert "IF0" in live["futures"]
    assert live["futures"]["IF0"]["basis_pct"] == 0.12
    assert live["groups"][0]["futures_causality"] == "ETF_LED"

    with client.stream("GET", "/api/stream") as resp:
        data_line = next(line[len("data: ") :] for line in resp.iter_lines() if line.startswith("data: "))
        snap = json.loads(data_line)
        assert snap["futures"]["IF0"]["pct_chg"] == 0.3
        assert snap["groups"][0]["futures_causality"] == "ETF_LED"
