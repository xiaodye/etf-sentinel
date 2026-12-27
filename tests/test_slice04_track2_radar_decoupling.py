from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.calendar_cn import SH_TZ
from app.db import Database
from app.engine.detector import AnomalyDetector
from app.models import AlertRecord, FuturesQuote, RealtimeQuote
from app.notifier.feishu import FeishuNotifier
from app.scheduler import SentinelService


def _seed_bars(
    db: Database,
    code_amounts: dict[str, float],
    *,
    start_hhmm: str = "10:00",
    minutes: int = 35,
) -> None:
    base_dt = datetime.strptime(f"2026-12-24 {start_hhmm}", "%Y-%m-%d %H:%M")
    bars = []
    for d in ("2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"):
        for i in range(minutes):
            hhmm = (base_dt + timedelta(minutes=i)).strftime("%H:%M")
            for code, amt in code_amounts.items():
                bars.append((code, d, hhmm, 4.0, 4.0, 4.0, 4.0, 2_500_000.0, amt))
    db.upsert_minute_bars(bars)


def _q(
    code: str,
    group: str,
    role: str,
    price: float,
    amount: float,
    *,
    pre_close: float = 4.0,
    bench_pct: float = 0.0,
    iopv_prem: float = 0.0,
    outer_vol: float = 50000.0,
    inner_vol: float = 50000.0,
) -> RealtimeQuote:
    pct_chg = round((price - pre_close) / pre_close * 100.0, 2) if pre_close > 0 else 0.0
    iopv = round(price / (1.0 + iopv_prem / 100.0), 4) if price > 0 else None
    return RealtimeQuote(
        code=code,
        name=f"ETF{code}",
        exchange="SH" if code.startswith("5") else "SZ",
        index_group=group,
        role=role,  # type: ignore[arg-type]
        price=price,
        pre_close=pre_close,
        pct_chg=pct_chg,
        amount=amount,
        volume=amount / max(price, 0.01),
        outer_vol=outer_vol,
        inner_vol=inner_vol,
        benchmark_pct=bench_pct,
        rel_premium_pct=round(pct_chg - bench_pct, 3),
        iopv=iopv,
        iopv_premium_pct=iopv_prem,
        premium_source="iopv",
    )


def test_t07_track2_fast_resonance_never_locks_track1_national_team_resonance(
    tmp_path: Path,
) -> None:
    """T07: Track 2 FAST_RESONANCE (BUY) at T0 must NOT block Track 1 GROUP_RESONANCE (BUY) 60s later."""
    db = Database(tmp_path / "t07.db")
    _seed_bars(db, {"510300": 10_000_000.0, "510310": 4_000_000.0})
    det = AnomalyDetector(db)

    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    det.process_quotes(
        [
            _q("510300", "HS300", "leader", 4.000, 500_000_000.0, iopv_prem=0.0),
            _q("510310", "HS300", "secondary", 2.000, 200_000_000.0, pre_close=2.0, iopv_prem=0.0),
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

    # T0 + 24s: Sudden news pulse triggers Track 2 FAST_RESONANCE (BUY) (moderate 2.5x vol, not Track 1)
    t1 = t0 + timedelta(seconds=24)
    a1 = det.process_quotes(
        [
            _q("510300", "HS300", "leader", 4.016, 512_000_000.0, bench_pct=0.38, iopv_prem=0.01, outer_vol=54000, inner_vol=52000),
            _q("510310", "HS300", "secondary", 2.008, 205_000_000.0, pre_close=2.0, bench_pct=0.38, iopv_prem=0.01, outer_vol=52000, inner_vol=51000),
        ],
        {"HS300": {"price": 4015.2, "pct_chg": 0.38}},
        "tencent",
        now=t1,
        futures={
            "IF0": FuturesQuote(
                symbol="IF0", index_group="HS300", name="沪深300期指", price=4016.0, pre_settle=4000.0, pct_chg=0.40, basis_pct=0.02
            )
        },
    )
    fast_res = [a for a in a1 if a.category == "FAST_RESONANCE"]
    assert len(fast_res) == 1
    assert fast_res[0].direction == "BUY"
    assert fast_res[0].metrics["attribution"] == "SENTIMENT_PULSE"
    assert "护盘" not in fast_res[0].title

    # 60s later (t1 + 60s): True National Team surge (510300 + secondary 510310, 6x 1m vol, +0.22% IOPV jump, strong OFI)
    t2 = t1 + timedelta(seconds=60)
    a2 = det.process_quotes(
        [
            _q("510300", "HS300", "leader", 4.028, 592_000_000.0, bench_pct=0.48, iopv_prem=0.23, outer_vol=90000, inner_vol=60000),
            _q("510310", "HS300", "secondary", 2.014, 245_000_000.0, pre_close=2.0, bench_pct=0.48, iopv_prem=0.24, outer_vol=85000, inner_vol=55000),
        ],
        {"HS300": {"price": 4019.2, "pct_chg": 0.48}},
        "tencent",
        now=t2,
        futures={
            "IF0": FuturesQuote(
                symbol="IF0", index_group="HS300", name="沪深300期指", price=4020.0, pre_settle=4000.0, pct_chg=0.50, basis_pct=0.02
            )
        },
    )
    nt_res = [a for a in a2 if a.category == "GROUP_RESONANCE"]
    assert len(nt_res) == 1
    assert nt_res[0].level == "STRONG"
    assert nt_res[0].direction == "BUY"


def test_track2_adaptive_floor_and_three_attribution_branches(tmp_path: Path) -> None:
    """Verify liquidity-adaptive floor filters small leader ticks and all 3 attribution branches (FUTURES_LED, NATIONAL_TEAM_LED, SENTIMENT_PULSE)."""
    db = Database(tmp_path / "attr.db")
    # High-liquidity leader baseline: 5000万/min -> 30s baseline = 2500万 -> adaptive_floor_30s = 2000万 (much higher than fixed 300万!)
    _seed_bars(db, {"510300": 50_000_000.0, "510310": 10_000_000.0})

    # 1) Liquidity-adaptive floor test: 500万 in 24s (>300万 fixed floor, but < 0.8 * 2000万 = 1600万 adaptive floor) -> filtered!
    det_floor = AnomalyDetector(db)
    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    det_floor.process_quotes([_q("510300", "HS300", "leader", 4.000, 1_000_000_000.0)], {}, "tencent", now=t0)
    a_small = det_floor.process_quotes(
        [_q("510300", "HS300", "leader", 4.020, 1_005_000_000.0)], {}, "tencent", now=t0 + timedelta(seconds=24)
    )
    assert a_small == []

    # 2) FUTURES_LED attribution: IF0 leads +0.40% with +0.18% basis expansion, ETF IOPV flat -> attribution = FUTURES_LED
    det_fut = AnomalyDetector(db)
    _seed_bars(db, {"510050": 5_000_000.0, "510100": 5_000_000.0})
    det_fut.process_quotes(
        [
            _q("510050", "SSE50", "leader", 3.000, 200_000_000.0, pre_close=3.0, iopv_prem=0.0),
            _q("510100", "SSE50", "secondary", 3.000, 200_000_000.0, pre_close=3.0, iopv_prem=0.0),
        ],
        {"SSE50": {"price": 2700.0, "pct_chg": 0.0}},
        "tencent",
        now=t0,
        futures={
            "IH0": FuturesQuote(
                symbol="IH0", index_group="SSE50", name="上证50期指", price=2700.0, pre_settle=2700.0, basis_pct=0.0
            )
        },
    )
    a_fut = det_fut.process_quotes(
        [
            _q("510050", "SSE50", "leader", 3.012, 206_000_000.0, pre_close=3.0, bench_pct=0.39, iopv_prem=0.01),
            _q("510100", "SSE50", "secondary", 3.012, 206_000_000.0, pre_close=3.0, bench_pct=0.39, iopv_prem=0.01),
        ],
        {"SSE50": {"price": 2710.5, "pct_chg": 0.39}},
        "tencent",
        now=t0 + timedelta(seconds=24),
        futures={
            "IH0": FuturesQuote(
                symbol="IH0", index_group="SSE50", name="上证50期指", price=2715.4, pre_settle=2700.0, pct_chg=0.57, basis_pct=0.18
            )
        },
    )
    fut_res = [a for a in a_fut if a.category == "FAST_RESONANCE"]
    assert len(fut_res) == 1
    assert fut_res[0].metrics["attribution"] == "FUTURES_LED"
    assert fut_res[0].metrics.get("futures_ref", {}).get("symbol") == "IH0"

    # 3) NATIONAL_TEAM_LED attribution: ETF explodes with +0.20% IOPV jump and ETF_LED -> attribution = NATIONAL_TEAM_LED
    det_nt = AnomalyDetector(db)
    det_nt.process_quotes(
        [
            _q("510050", "SSE50", "leader", 3.000, 200_000_000.0, pre_close=3.0, iopv_prem=0.0, outer_vol=20000, inner_vol=20000),
            _q("510100", "SSE50", "secondary", 3.000, 200_000_000.0, pre_close=3.0, iopv_prem=0.0, outer_vol=20000, inner_vol=20000),
        ],
        {"SSE50": {"price": 2700.0, "pct_chg": 0.0}},
        "tencent",
        now=t0,
        futures={
            "IH0": FuturesQuote(
                symbol="IH0", index_group="SSE50", name="上证50期指", price=2700.0, pre_settle=2700.0, basis_pct=0.0
            )
        },
    )
    a_nt = det_nt.process_quotes(
        [
            _q("510050", "SSE50", "leader", 3.012, 230_000_000.0, pre_close=3.0, bench_pct=0.15, iopv_prem=0.22, outer_vol=50000, inner_vol=25000),
            _q("510100", "SSE50", "secondary", 3.012, 225_000_000.0, pre_close=3.0, bench_pct=0.15, iopv_prem=0.22, outer_vol=45000, inner_vol=22000),
        ],
        {"SSE50": {"price": 2704.0, "pct_chg": 0.15}},
        "tencent",
        now=t0 + timedelta(seconds=24),
        futures={
            "IH0": FuturesQuote(
                symbol="IH0", index_group="SSE50", name="上证50期指", price=2704.5, pre_settle=2700.0, pct_chg=0.17, basis_pct=0.02
            )
        },
    )
    nt_fast = [a for a in a_nt if a.category == "FAST_RESONANCE"]
    assert len(nt_fast) == 1
    assert nt_fast[0].metrics["attribution"] == "NATIONAL_TEAM_LED"


@pytest.mark.asyncio
async def test_t11_high_snr_default_push_routes_exact_2_of_4_alerts_and_card_v2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T11: Same poll emits 4 alert types (NT WARN, RADAR SINGLE, NT RESONANCE, RADAR RESONANCE).
    Default switches persist all 4 to DB, push ONLY the 2 resonance/strong cards to Feishu, and leave the 2 singles pushed=False."""
    sent_cards: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200})
        if request.url.path.endswith("/im/v1/messages"):
            body = json.loads(request.content.decode("utf-8"))
            sent_cards.append(json.loads(body["content"]))
            return httpx.Response(200, json={"code": 0, "data": {"message_id": f"m{len(sent_cards)}"}})
        return httpx.Response(404)

    db = Database(tmp_path / "t11.db")
    db.set_config(
        "feishu",
        {"app_id": "cli_a", "app_secret": "sec_a", "receive_id": "ou_a", "receive_id_type": "open_id"},
    )
    th = db.get_thresholds()
    assert th["enable_nt_strong_push"] is True
    assert th["enable_nt_warn_push"] is False
    assert th["enable_radar_resonance_push"] is True
    assert th["enable_radar_single_push"] is False

    svc = SentinelService(db, transport=httpx.MockTransport(handler))
    svc.backfill_status = "done"

    four_alerts = [
        AlertRecord(
            ts="2026-12-25 10:20:00",
            trade_date="2026-12-25",
            level="WARN",
            direction="BUY",
            category="SINGLE",
            index_group="HS300",
            codes=["510300"],
            title="🏦 【国家队线索·扫货急拉】沪深300ETF(510300)",
            summary="置信度 62/100",
            metrics={"signal_track": "volume", "confidence_score": 62, "action_pattern": "SWEEP_BUY"},
        ),
        AlertRecord(
            ts="2026-12-25 10:20:00",
            trade_date="2026-12-25",
            level="WARN",
            direction="BUY",
            category="FAST_SINGLE",
            index_group="CSI500",
            codes=["510500"],
            title="⚡ 【极速行情雷达】中证500ETF(510500) · 30秒极速急拉",
            summary="情绪脉冲",
            metrics={"signal_track": "fast", "attribution": "SENTIMENT_PULSE", "pct_30s": 0.55},
        ),
        AlertRecord(
            ts="2026-12-25 10:20:00",
            trade_date="2026-12-25",
            level="STRONG",
            direction="BUY",
            category="GROUP_RESONANCE",
            index_group="HS300",
            codes=["510300", "510310"],
            title="🏦 【国家队指纹·同指数强共振】HS300 2只同步扫货急拉",
            summary="置信度 86/100",
            metrics={"signal_track": "volume", "confidence_score": 86, "action_pattern": "SWEEP_BUY", "count": 2, "total_5m_yi": 4.2, "items": []},
        ),
        AlertRecord(
            ts="2026-12-25 10:20:00",
            trade_date="2026-12-25",
            level="STRONG",
            direction="BUY",
            category="FAST_RESONANCE",
            index_group="SSE50",
            codes=["510050", "510100"],
            title="⚡ 【极速行情雷达·SSE50】2只同步极速急拉",
            summary="期指/宏观主导",
            metrics={
                "signal_track": "fast",
                "attribution": "FUTURES_LED",
                "count": 2,
                "avg_pct_30s": 0.42,
                "total_1m_yi": 1.8,
                "futures_ref": {"symbol": "IH0", "pct_60s": 0.52, "delta_basis_60s": 0.16},
                "items": [],
            },
        ),
    ]

    async def fake_refresh(evaluate_alerts: bool = False, now: datetime | None = None):
        svc.detector.latest_quotes = [_q("510300", "HS300", "leader", 4.01, 500_000_000.0)]
        svc.detector.latest_source = "tencent"
        return four_alerts

    monkeypatch.setattr(svc, "refresh_snapshot_now", fake_refresh)
    # Seed 3 days baseline so baseline_insufficient HEALTH alert doesn't fire
    _seed_bars(db, {"510300": 10_000_000.0})
    db.set_config(
        "watchlist",
        [{"code": "510300", "name": "300ETF", "exchange": "SH", "index_group": "HS300", "role": "leader", "enabled": True, "weight": 1.5}],
    )

    await svc.poll_once(now=datetime(2026, 12, 25, 10, 20, 0, tzinfo=SH_TZ))
    await svc.drain_pending_pushes()

    persisted = db.get_alerts(trade_date="2026-12-25")
    assert len(persisted) == 4
    by_cat = {a["category"]: a for a in persisted}
    assert by_cat["SINGLE"]["pushed"] is False
    assert by_cat["FAST_SINGLE"]["pushed"] is False
    assert by_cat["GROUP_RESONANCE"]["pushed"] is True
    assert by_cat["FAST_RESONANCE"]["pushed"] is True
    assert len(sent_cards) == 2

    # Verify Track 2 Card 2.0 renders ⚡ 极速行情雷达, attribution tag 期指主导, and IH0 60s futures ref
    radar_card_str = json.dumps(sent_cards[1], ensure_ascii=False)
    assert "⚡ 极速行情雷达" in radar_card_str
    assert "期指主导" in radar_card_str
    assert "IH0" in radar_card_str
    assert "护盘" not in radar_card_str
    await svc.stop()
