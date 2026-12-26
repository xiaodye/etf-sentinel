from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.calendar_cn import SH_TZ
from app.config import DEFAULT_THRESHOLDS, DEFAULT_WATCHLIST
from app.db import Database
from app.engine.detector import AnomalyDetector
from app.fetchers.providers import FreeQuoteProvider, FuturesProvider, QuoteProvider
from app.fetchers.realtime import fetch_realtime_quotes
from app.models import RealtimeQuote, WatchlistItem
from app.scheduler import SentinelService


def _make_tencent_line_v2(
    prefix: str,
    code: str,
    name: str,
    price: float,
    pre_close: float,
    pct_chg: float,
    outer_vol: int,
    inner_vol: int,
    amount: float,
    *,
    vwap: float | None = None,
    iopv: float | None = None,
    iopv_prem: float | None = None,
) -> str:
    fields = ["0"] * 82
    fields[1] = name
    fields[2] = code
    fields[3] = f"{price:.3f}"
    fields[4] = f"{pre_close:.3f}"
    fields[5] = f"{pre_close:.3f}"
    fields[6] = "1500000"
    fields[7] = str(outer_vol)
    fields[8] = str(inner_vol)
    for idx in (9, 11, 13, 15, 17):
        fields[idx] = f"{price:.3f}"
        fields[idx + 1] = "2000"
    for idx in (19, 21, 23, 25, 27):
        fields[idx] = f"{price:.3f}"
        fields[idx + 1] = "2000"
    fields[32] = f"{pct_chg:.2f}"
    fields[33] = f"{price + 0.02:.3f}"
    fields[34] = f"{price - 0.02:.3f}"
    fields[35] = f"{price:.3f}/1500000/{int(amount)}"
    fields[37] = f"{amount / 10000:.2f}"
    fields[51] = f"{vwap:.4f}" if vwap is not None else "0"
    fields[77] = f"{iopv_prem:.3f}" if iopv_prem is not None else "0"
    fields[78] = f"{iopv:.4f}" if iopv is not None else "0"
    return f'v_{prefix}{code}="{"~".join(fields)}";'


def _make_sina_gbk() -> bytes:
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
        for _ in range(5):
            parts.extend(["100000", f"{price:.3f}"])
        for _ in range(5):
            parts.extend(["50000", f"{price:.3f}"])
        parts.extend(["2026-12-10", "14:30:00", "00"])
        return f'var hq_str_{mc}="{",".join(parts)}";'

    lines = [
        row("sh510300", "沪深300ETF华泰柏瑞", 4.000, 4.100, 10_000_000, 41_000_000.0),
        row("sh000300", "沪深300", 4000.0, 4080.0, 200_000_000, 450_000_000_000.0),
    ]
    return "\n".join(lines).encode("gbk")


@pytest.mark.asyncio
async def test_tencent_iopv_vwap_parsing_and_proxy_fallback() -> None:
    wl = [
        WatchlistItem(
            code="510300",
            name="沪深300ETF华泰柏瑞",
            exchange="SH",
            index_group="HS300",
            role="leader",
        ),
        WatchlistItem(
            code="510310",
            name="沪深300ETF易方达",
            exchange="SH",
            index_group="HS300",
            role="secondary",
        ),
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "qt.gtimg.cn"
        lines = [
            _make_tencent_line_v2(
                "sh",
                "510300",
                "沪深300ETF华泰柏瑞",
                price=4.010,
                pre_close=4.000,
                pct_chg=0.25,
                outer_vol=50000,
                inner_vol=40000,
                amount=200_000_000.0,
                vwap=4.004,
                iopv=4.000,
            ),
            # 510310 has missing/zero IOPV and zero VWAP -> falls back to index_proxy
            _make_tencent_line_v2(
                "sh",
                "510310",
                "沪深300ETF易方达",
                price=2.010,
                pre_close=2.000,
                pct_chg=0.50,
                outer_vol=20000,
                inner_vol=15000,
                amount=80_000_000.0,
                vwap=0.0,
                iopv=0.0,
            ),
            _make_tencent_line_v2(
                "sh",
                "000300",
                "沪深300",
                price=4008.0,
                pre_close=4000.0,
                pct_chg=0.20,
                outer_vol=0,
                inner_vol=0,
                amount=0.0,
            ),
        ]
        return httpx.Response(200, content="\n".join(lines).encode("gbk"))

    provider = FreeQuoteProvider()
    assert isinstance(provider, QuoteProvider)
    assert hasattr(FuturesProvider, "fetch_futures")

    quotes, benchmarks, source = await fetch_realtime_quotes(
        wl, transport=httpx.MockTransport(handler)
    )
    assert source == "tencent"
    assert "HS300" in benchmarks

    q300 = next(q for q in quotes if q.code == "510300")
    assert q300.role == "leader"
    assert q300.iopv == pytest.approx(4.000)
    assert q300.vwap == pytest.approx(4.004)
    # (4.010 - 4.000) / 4.000 * 100 = +0.250%
    assert q300.iopv_premium_pct == pytest.approx(0.25, abs=1e-3)
    assert q300.premium_source == "iopv"
    assert q300.effective_premium_pct == pytest.approx(0.25, abs=1e-3)
    assert q300.l2_large_buy_ratio is None
    assert q300.l2_cancel_rate is None
    assert q300.l2_iceberg_score is None

    q310 = next(q for q in quotes if q.code == "510310")
    assert q310.role == "secondary"
    assert q310.iopv is None
    assert q310.vwap is None
    assert q310.iopv_premium_pct is None
    assert q310.premium_source == "index_proxy"
    # rel_premium_pct = 0.50 - 0.20 = 0.30
    assert q310.rel_premium_pct == pytest.approx(0.30, abs=1e-3)
    assert q310.effective_premium_pct == pytest.approx(0.30, abs=1e-3)


@pytest.mark.asyncio
async def test_sina_fallback_marks_index_proxy_and_custom_provider_pluggable(tmp_path: Path) -> None:
    wl = [
        WatchlistItem(
            code="510300",
            name="沪深300ETF华泰柏瑞",
            exchange="SH",
            index_group="HS300",
            role="leader",
        )
    ]

    async def sina_handler(request: httpx.Request) -> httpx.Response:
        if "gtimg" in request.url.host:
            return httpx.Response(503)
        return httpx.Response(200, content=_make_sina_gbk())

    quotes, _, source = await fetch_realtime_quotes(
        wl, transport=httpx.MockTransport(sina_handler)
    )
    assert source == "sina"
    assert quotes[0].iopv is None
    assert quotes[0].iopv_premium_pct is None
    assert quotes[0].vwap is None
    assert quotes[0].premium_source == "index_proxy"
    assert quotes[0].effective_premium_pct == pytest.approx(0.50, abs=1e-3)

    # Custom pluggable QuoteProvider injected into SentinelService with L2 slots populated
    class MockL2Provider:
        async def fetch_quotes(
            self,
            watchlist: list[WatchlistItem],
            *,
            client: httpx.AsyncClient | None = None,
            transport: httpx.AsyncBaseTransport | None = None,
        ) -> tuple[list[RealtimeQuote], dict[str, dict[str, Any]], str]:
            return (
                [
                    RealtimeQuote(
                        code="510300",
                        name="沪深300ETF华泰柏瑞",
                        exchange="SH",
                        index_group="HS300",
                        role="leader",
                        price=4.10,
                        pre_close=4.05,
                        pct_chg=1.23,
                        amount=500_000_000.0,
                        iopv=4.09,
                        iopv_premium_pct=0.244,
                        vwap=4.085,
                        premium_source="iopv",
                        l2_large_buy_ratio=0.68,
                        l2_cancel_rate=0.12,
                        l2_iceberg_score=0.75,
                    )
                ],
                {"HS300": {"code": "000300", "name": "沪深300", "price": 4000.0, "pct_chg": 0.9}},
                "mock_l2",
            )

    db = Database(tmp_path / "l2.db")
    svc = SentinelService(db, quote_provider=MockL2Provider())
    await svc.refresh_snapshot_now(evaluate_alerts=False)
    assert svc.detector.latest_source == "mock_l2"
    q = svc.detector.latest_quotes[0]
    assert q.l2_large_buy_ratio == 0.68
    assert q.l2_iceberg_score == 0.75


def test_t01_median_baseline_resists_single_day_20x_outlier_and_secondary_share(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "median.db")
    assert DEFAULT_THRESHOLDS["baseline_days"] == 15

    # 4 normal days at 1000万/min + 1 extreme 20x outlier day at 20000万/min for 510300
    # And 5 normal days at 500万/min for secondary 510310
    bars = []
    dates = ["2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26"]
    for idx, d in enumerate(dates):
        amt_300 = 200_000_000.0 if idx == 4 else 10_000_000.0
        for mm in ("14:00", "14:01", "14:02", "14:03", "14:04", "14:05"):
            bars.append(("510300", d, mm, 4.0, 4.0, 4.0, 4.0, 2_500_000, amt_300))
            bars.append(("510310", d, mm, 2.0, 2.0, 2.0, 2.0, 2_500_000, 5_000_000.0))
    db.upsert_minute_bars(bars)

    bmap, days_cnt = db.get_minute_baseline_with_days("510300", "2026-11-27", lookback_days=15)
    assert days_cnt == 5
    # Strict median of [10M, 10M, 10M, 10M, 200M] is 10M (old AVG would be 48M!)
    assert bmap["14:05"] == pytest.approx(10_000_000.0)

    # Even number of days with distinct middle values: [10M, 20M, 30M, 200M] -> median is 25M
    db.upsert_minute_bars(
        [
            ("510300", "2026-11-24", "14:05", 4.0, 4.0, 4.0, 4.0, 5_000_000, 20_000_000.0),
            ("510300", "2026-11-25", "14:05", 4.0, 4.0, 4.0, 4.0, 7_500_000, 30_000_000.0),
        ]
    )
    bmap_even, days_even = db.get_minute_baseline_with_days(
        "510300", "2026-11-27", lookback_days=4
    )
    assert days_even == 4
    assert bmap_even["14:05"] == pytest.approx(25_000_000.0)

    # Restore 14:05 normal days so 5-day median is strictly 10M/min for detector check
    db.upsert_minute_bars(
        [
            ("510300", "2026-11-24", "14:05", 4.0, 4.0, 4.0, 4.0, 2_500_000, 10_000_000.0),
            ("510300", "2026-11-25", "14:05", 4.0, 4.0, 4.0, 4.0, 2_500_000, 10_000_000.0),
        ]
    )

    # Run detector: today 510300 does 4x normal (200M over 5m vs 50M median baseline)
    # while secondary 510310 surges to 200M over 5m (base share = 25M/(50M+25M)=0.3333, cur share = 200M/400M=0.50 -> surge = 1.5x)
    det = AnomalyDetector(db)
    t0 = datetime(2026, 11, 27, 14, 0, 0, tzinfo=SH_TZ)
    t_mid = t0 + timedelta(minutes=4)
    t1 = t0 + timedelta(minutes=5)
    det.process_quotes(
        [
            RealtimeQuote(
                code="510300",
                name="沪深300ETF华泰柏瑞",
                exchange="SH",
                index_group="HS300",
                role="leader",
                price=4.0,
                amount=1_000_000_000.0,
                iopv=4.0,
                iopv_premium_pct=0.0,
                premium_source="iopv",
            ),
            RealtimeQuote(
                code="510310",
                name="沪深300ETF易方达",
                exchange="SH",
                index_group="HS300",
                role="secondary",
                price=2.0,
                amount=500_000_000.0,
                iopv=2.0,
                iopv_premium_pct=0.0,
                premium_source="iopv",
            ),
        ],
        {},
        "tencent",
        now=t0,
    )
    # Intermediate tick 60s before t1 (still flat 0.00% IOPV premium)
    det.process_quotes(
        [
            RealtimeQuote(
                code="510300",
                name="沪深300ETF华泰柏瑞",
                exchange="SH",
                index_group="HS300",
                role="leader",
                price=4.0,
                amount=1_100_000_000.0,
                iopv=4.0,
                iopv_premium_pct=0.0,
                premium_source="iopv",
            ),
            RealtimeQuote(
                code="510310",
                name="沪深300ETF易方达",
                exchange="SH",
                index_group="HS300",
                role="secondary",
                price=2.0,
                amount=600_000_000.0,
                iopv=2.0,
                iopv_premium_pct=0.0,
                premium_source="iopv",
            ),
        ],
        {},
        "tencent",
        now=t_mid,
    )
    q300 = RealtimeQuote(
        code="510300",
        name="沪深300ETF华泰柏瑞",
        exchange="SH",
        index_group="HS300",
        role="leader",
        price=4.01,
        amount=1_200_000_000.0,  # +200M over 5m = 4.0x median 50M
        iopv=4.00,
        iopv_premium_pct=0.25,
        premium_source="iopv",
    )
    q310 = RealtimeQuote(
        code="510310",
        name="沪深300ETF易方达",
        exchange="SH",
        index_group="HS300",
        role="secondary",
        price=2.005,
        amount=700_000_000.0,  # +200M over 5m
        iopv=2.000,
        iopv_premium_pct=0.25,
        premium_source="iopv",
    )
    det.process_quotes([q300, q310], {}, "tencent", now=t1)
    assert q300.vol_ratio_5m == pytest.approx(4.0, abs=0.05)
    assert q300.delta_prem_60s == pytest.approx(0.25, abs=1e-3)
    grp_m = det.latest_group_metrics["HS300"]
    assert grp_m["base_secondary_share"] == pytest.approx(1 / 3, abs=0.01)
    assert grp_m["secondary_share_surge"] == pytest.approx(1.5, abs=0.05)


def test_t02_true_iopv_zero_prevents_false_premium_from_yesterday_discount(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "t02.db")
    bars = [
        ("510300", d, mm, 4.0, 4.0, 4.0, 4.0, 2_500_000, 10_000_000.0)
        for d in ("2026-11-24", "2026-11-25", "2026-11-26")
        for mm in ("10:00", "10:01", "10:02", "10:03", "10:04", "10:05")
    ]
    db.upsert_minute_bars(bars)
    det = AnomalyDetector(db)
    t0 = datetime(2026, 11, 27, 10, 0, 0, tzinfo=SH_TZ)
    t1 = t0 + timedelta(minutes=5)

    det.process_quotes(
        [
            RealtimeQuote(
                code="510300",
                name="沪深300ETF华泰柏瑞",
                exchange="SH",
                index_group="HS300",
                role="leader",
                price=4.000,
                pct_chg=0.35,
                benchmark_pct=0.0,
                rel_premium_pct=0.35,
                iopv=4.000,
                iopv_premium_pct=0.0,
                premium_source="iopv",
                amount=500_000_000.0,
                outer_vol=10000.0,
                inner_vol=10000.0,
            )
        ],
        {},
        "tencent",
        now=t0,
    )

    # Price flat, huge volume (3.5x), proxy rel_premium_pct = +0.35%, but true IOPV premium = 0.00%
    q1 = RealtimeQuote(
        code="510300",
        name="沪深300ETF华泰柏瑞",
        exchange="SH",
        index_group="HS300",
        role="leader",
        price=4.000,
        pct_chg=0.35,
        benchmark_pct=0.0,
        rel_premium_pct=0.35,
        iopv=4.000,
        iopv_premium_pct=0.0,
        premium_source="iopv",
        amount=675_000_000.0,  # +175M = 3.5x of 50M
        outer_vol=12000.0,
        inner_vol=12000.0,
    )
    alerts = det.process_quotes([q1], {}, "tencent", now=t1)
    assert q1.effective_premium_pct == 0.0
    assert q1.delta_prem_60s == 0.0
    # Must NOT be classified as false BUY or upgraded to STRONG by fake +0.35% proxy premium
    assert q1.signal_direction == "NEUTRAL"
    assert all(a.level != "STRONG" for a in alerts)


def test_default_watchlist_roles_and_t14_legacy_sqlite_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    leaders = {w["code"] for w in DEFAULT_WATCHLIST if w["role"] == "leader"}
    secondaries = {w["code"] for w in DEFAULT_WATCHLIST if w["role"] == "secondary"}
    assert leaders == {"510300", "510050", "510500", "512100", "159915", "588000"}
    assert len(secondaries) == 18

    # T14: Simulate legacy SQLite DB missing `role` in watchlist & old baseline_days=10 & legacy alert
    db_path = tmp_path / "legacy_v1.db"
    legacy_db = Database(db_path)
    legacy_wl = [
        {"code": "510300", "name": "沪深300ETF华泰柏瑞", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5},
        {"code": "510310", "name": "沪深300ETF易方达", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.4},
        {"code": "599999", "name": "自定义宽基ETF", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.0},
    ]
    legacy_db.set_config("watchlist", legacy_wl)
    legacy_db.set_config("thresholds", {"warn_vol_ratio_5m": 3.1})
    legacy_db.insert_alert(
        {
            "ts": "2026-12-01 10:00:00",
            "trade_date": "2026-12-01",
            "level": "WARN",
            "direction": "BUY",
            "category": "SINGLE",
            "index_group": "HS300",
            "codes": ["510300"],
            "title": "旧版告警",
            "summary": "旧版摘要",
            "metrics": {"vol_ratio_5m": 3.5},
            "pushed": True,
            "push_error": "",
        }
    )

    reopened = Database(db_path)
    wl_loaded = {w["code"]: w for w in reopened.get_watchlist()}
    assert wl_loaded["510300"]["role"] == "leader"
    assert wl_loaded["510310"]["role"] == "secondary"
    assert wl_loaded["599999"]["role"] == "leader"
    assert reopened.get_thresholds()["baseline_days"] == 15
    assert reopened.get_alerts(limit=5)[0]["title"] == "旧版告警"

    # API contract test for /api/live, /api/config, and PUT /api/config/watchlist with role
    svc = SentinelService(reopened)
    svc.detector.latest_quotes = [
        RealtimeQuote(
            code="510300",
            name="沪深300ETF华泰柏瑞",
            exchange="SH",
            index_group="HS300",
            role="leader",
            price=4.010,
            pre_close=4.000,
            pct_chg=0.25,
            amount=300_000_000.0,
            iopv=4.000,
            iopv_premium_pct=0.25,
            vwap=4.005,
            premium_source="iopv",
            delta_prem_60s=0.12,
        )
    ]
    svc.detector.latest_source = "tencent"
    monkeypatch.setattr(main_module, "db", reopened)
    monkeypatch.setattr(main_module, "service", svc)
    client = TestClient(main_module.app)

    live = client.get("/api/live").json()
    q_api = live["quotes"][0]
    assert q_api["iopv"] == 4.0
    assert q_api["iopv_premium_pct"] == 0.25
    assert q_api["vwap"] == 4.005
    assert q_api["premium_source"] == "iopv"
    assert q_api["effective_premium_pct"] == 0.25
    assert q_api["delta_prem_60s"] == 0.12
    assert q_api["role"] == "leader"
    assert live["groups"][0]["avg_iopv_premium_pct"] == 0.25
    assert live["groups"][0]["avg_iopv_premium_source"] == "iopv"

    # Verify /api/stream SSE initial snapshot carries the same V2 fields
    with client.stream("GET", "/api/stream") as resp:
        assert resp.status_code == 200
        data_line = ""
        for line in resp.iter_lines():
            if line.startswith("data: "):
                data_line = line[len("data: ") :]
                break
        sse_snap = json.loads(data_line)
        assert sse_snap["quotes"][0]["iopv"] == 4.0
        assert sse_snap["quotes"][0]["premium_source"] == "iopv"
        assert sse_snap["quotes"][0]["role"] == "leader"
        assert sse_snap["groups"][0]["avg_iopv_premium_source"] == "iopv"

    cfg = client.get("/api/config").json()
    assert cfg["thresholds"]["baseline_days"] == 15
    assert {w["code"]: w["role"] for w in cfg["watchlist"]} == {
        "510300": "leader",
        "510310": "secondary",
        "599999": "leader",
    }

    # Update custom ETF role to secondary via API
    updated_wl = cfg["watchlist"]
    for item in updated_wl:
        if item["code"] == "599999":
            item["role"] = "secondary"
    put_res = client.put("/api/config/watchlist", json=updated_wl)
    assert put_res.status_code == 200
    assert {w["code"]: w["role"] for w in client.get("/api/config").json()["watchlist"]}[
        "599999"
    ] == "secondary"
