from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.calendar_cn import SH_TZ
from app.config import DEFAULT_THRESHOLDS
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


def _quote(
    code: str,
    group: str,
    role: str,
    price: float,
    amount: float,
    *,
    name: str | None = None,
    pct_chg: float = 0.0,
    bench_pct: float = 0.0,
    iopv: float | None = None,
    iopv_prem: float | None = None,
    premium_source: str = "iopv",
    outer_vol: float | None = 10000.0,
    inner_vol: float | None = 10000.0,
    bid5: float = 1000.0,
    ask5: float = 1000.0,
    quote_source: str = "tencent",
) -> RealtimeQuote:
    if premium_source == "iopv":
        if iopv is None and iopv_prem is not None:
            iopv = round(price / (1.0 + iopv_prem / 100.0), 4)
        elif iopv is None:
            iopv = price
            iopv_prem = 0.0
        elif iopv_prem is None and iopv > 0:
            iopv_prem = round((price - iopv) / iopv * 100.0, 3)
    return RealtimeQuote(
        code=code,
        name=name or f"ETF{code}",
        exchange="SH" if code.startswith("5") else "SZ",
        index_group=group,
        role=role,  # type: ignore[arg-type]
        price=price,
        pre_close=4.0,
        pct_chg=pct_chg,
        amount=amount,
        volume=amount / max(price, 0.01),
        outer_vol=outer_vol,
        inner_vol=inner_vol,
        bid5_amount_wan=bid5,
        ask5_amount_wan=ask5,
        benchmark_pct=bench_pct,
        rel_premium_pct=round(pct_chg - bench_pct, 3),
        iopv=iopv if premium_source == "iopv" else None,
        iopv_premium_pct=iopv_prem if premium_source == "iopv" else None,
        premium_source=premium_source,  # type: ignore[arg-type]
        quote_source=quote_source,  # type: ignore[arg-type]
    )


def test_t03_futures_led_penalty_blocks_false_national_team_signal(tmp_path: Path) -> None:
    """T03: IF0 spikes +0.40% with +0.18% basis expansion while 510300 IOPV barely moves -> FUTURES_LED applies -15 penalty and blocks Track 1."""
    db = Database(tmp_path / "t03.db")
    _seed_bars(db, {"510300": 10_000_000.0})
    det = AnomalyDetector(db)
    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)

    det.process_quotes(
        [
            _quote("510300", "HS300", "leader", 4.000, 500_000_000.0, iopv_prem=0.0, outer_vol=50000, inner_vol=50000)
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

    # 30s later: IF0 spikes +0.40% & basis widens +0.18%; 510300 follows price passively with 4.5x 1m volume (3000万) but IOPV delta is only +0.01%
    t1 = t0 + timedelta(seconds=30)
    q1 = _quote(
        "510300",
        "HS300",
        "leader",
        4.008,  # +0.20% (below 0.30% fast threshold so only testing Track 1)
        530_000_000.0,  # +30M in 30s -> 6x 1m eff_base (5M)
        pct_chg=0.20,
        bench_pct=0.19,
        iopv_prem=0.01,
        outer_vol=62000,
        inner_vol=58000,
    )
    alerts = det.process_quotes(
        [q1],
        {"HS300": {"price": 4007.6, "pct_chg": 0.19}},
        "tencent",
        now=t1,
        futures={
            "IF0": FuturesQuote(
                symbol="IF0", index_group="HS300", name="沪深300期指", price=4016.0, pre_settle=4000.0, pct_chg=0.40, basis_pct=0.18
            )
        },
    )
    assert det.latest_group_causality["HS300"] == "FUTURES_LED"
    track1_alerts = [a for a in alerts if a.category in ("SINGLE", "GROUP_RESONANCE", "CROSS_RESONANCE")]
    assert track1_alerts == []
    assert q1.confidence_score < DEFAULT_THRESHOLDS["nt_warn_score"]


def test_t04_leader_solo_vs_secondary_group_resonance(tmp_path: Path) -> None:
    """T04: Solo leader 4x volume scores below strong threshold; leader + secondary ETFs with IOPV jump trigger Track 1 GROUP_RESONANCE (STRONG)."""
    db = Database(tmp_path / "t04.db")
    _seed_bars(
        db,
        {
            "510300": 20_000_000.0,
            "510310": 5_000_000.0,
            "159919": 5_000_000.0,
        },
    )

    # Scenario A: only 510300 (leader) surges 4x while secondaries stay flat 1x
    det_a = AnomalyDetector(db)
    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    t_mid = t0 + timedelta(minutes=4)
    t1 = t0 + timedelta(minutes=5)
    for ts, amt_300, amt_sec in [(t0, 1_000_000_000.0, 200_000_000.0), (t_mid, 1_200_000_000.0, 220_000_000.0)]:
        det_a.process_quotes(
            [
                _quote("510300", "HS300", "leader", 4.000, amt_300, iopv_prem=0.0, outer_vol=50000, inner_vol=50000),
                _quote("510310", "HS300", "secondary", 2.000, amt_sec, iopv_prem=0.0, outer_vol=20000, inner_vol=20000),
                _quote("159919", "HS300", "secondary", 4.000, amt_sec, iopv_prem=0.0, outer_vol=20000, inner_vol=20000),
            ],
            {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
            "tencent",
            now=ts,
            futures={
                "IF0": FuturesQuote(
                    symbol="IF0", index_group="HS300", name="沪深300期指", price=4000.0, pre_settle=4000.0, basis_pct=0.0
                )
            },
        )
    qa_300 = _quote(
        "510300", "HS300", "leader", 4.008, 1_400_000_000.0, pct_chg=0.20, bench_pct=0.10, iopv_prem=0.06, outer_vol=65000, inner_vol=55000
    )
    alerts_a = det_a.process_quotes(
        [
            qa_300,
            _quote("510310", "HS300", "secondary", 2.001, 225_000_000.0, iopv_prem=0.0, outer_vol=21000, inner_vol=21000),
            _quote("159919", "HS300", "secondary", 4.001, 225_000_000.0, iopv_prem=0.0, outer_vol=21000, inner_vol=21000),
        ],
        {"HS300": {"price": 4004.0, "pct_chg": 0.10}},
        "tencent",
        now=t1,
        futures={
            "IF0": FuturesQuote(
                symbol="IF0", index_group="HS300", name="沪深300期指", price=4004.0, pre_settle=4000.0, pct_chg=0.10, basis_pct=0.0
            )
        },
    )
    assert qa_300.confidence_score < DEFAULT_THRESHOLDS["nt_strong_score"]
    assert all(a.level != "STRONG" for a in alerts_a)

    # Scenario B: 510300 + secondary 510310 + 159919 all surge with +0.20% IOPV jump and strong OFI
    det_b = AnomalyDetector(db)
    for ts, a300, a310, a919 in [
        (t0, 1_000_000_000.0, 200_000_000.0, 200_000_000.0),
        (t_mid, 1_150_000_000.0, 220_000_000.0, 220_000_000.0),
    ]:
        det_b.process_quotes(
            [
                _quote("510300", "HS300", "leader", 4.000, a300, iopv_prem=0.0, outer_vol=50000, inner_vol=50000),
                _quote("510310", "HS300", "secondary", 2.000, a310, iopv_prem=0.0, outer_vol=20000, inner_vol=20000),
                _quote("159919", "HS300", "secondary", 4.000, a919, iopv_prem=0.0, outer_vol=20000, inner_vol=20000),
            ],
            {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
            "tencent",
            now=ts,
            futures={
                "IF0": FuturesQuote(
                    symbol="IF0", index_group="HS300", name="沪深300期指", price=4000.0, pre_settle=4000.0, basis_pct=0.0
                )
            },
        )
    qb_300 = _quote(
        "510300", "HS300", "leader", 4.010, 1_450_000_000.0, pct_chg=0.25, bench_pct=0.05, iopv_prem=0.20, outer_vol=90000, inner_vol=60000
    )
    qb_310 = _quote(
        "510310", "HS300", "secondary", 2.005, 360_000_000.0, pct_chg=0.25, bench_pct=0.05, iopv_prem=0.21, outer_vol=55000, inner_vol=25000
    )
    qb_919 = _quote(
        "159919", "HS300", "secondary", 4.010, 360_000_000.0, pct_chg=0.25, bench_pct=0.05, iopv_prem=0.20, outer_vol=55000, inner_vol=25000
    )
    alerts_b = det_b.process_quotes(
        [qb_300, qb_310, qb_919],
        {"HS300": {"price": 4002.0, "pct_chg": 0.05}},
        "tencent",
        now=t1,
        futures={
            "IF0": FuturesQuote(
                symbol="IF0", index_group="HS300", name="沪深300期指", price=4003.0, pre_settle=4000.0, pct_chg=0.075, basis_pct=0.025
            )
        },
    )
    res_alerts = [a for a in alerts_b if a.category == "GROUP_RESONANCE"]
    assert len(res_alerts) == 1
    res = res_alerts[0]
    assert res.level == "STRONG"
    assert res.direction == "BUY"
    assert res.metrics["confidence_score"] >= 75
    assert res.metrics["action_pattern"] == "SWEEP_BUY"
    assert len(res.metrics["evidence"]) >= 3
    assert any("次龙头" in e for e in res.metrics["evidence"])
    assert qb_310.ofi_60s is not None and qb_310.ofi_60s > 0.4


def test_t05_support_absorb_and_t06_cap_pressure_microstructure(tmp_path: Path) -> None:
    """T05: Heavy selling volume under weak index but resilient price + IOPV + bid wall -> BUY / SUPPORT_ABSORB.
    T06: Heavy buying volume under rising index but capped price + negative IOPV + ask wall -> SELL / CAP_PRESSURE."""
    db = Database(tmp_path / "t05_t06.db")
    _seed_bars(db, {"510300": 10_000_000.0})

    # --- T05: SUPPORT_ABSORB ---
    det5 = AnomalyDetector(db)
    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    t_mid = t0 + timedelta(minutes=4)
    t1 = t0 + timedelta(minutes=5)
    det5.process_quotes(
        [_quote("510300", "HS300", "leader", 4.000, 500_000_000.0, pct_chg=0.0, bench_pct=0.0, iopv_prem=0.0, outer_vol=50000, inner_vol=50000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=t0,
    )
    det5.process_quotes(
        [_quote("510300", "HS300", "leader", 3.999, 600_000_000.0, pct_chg=-0.02, bench_pct=-0.25, iopv_prem=0.02, outer_vol=55000, inner_vol=70000)],
        {"HS300": {"price": 3990.0, "pct_chg": -0.25}},
        "tencent",
        now=t_mid,
    )
    # 5m: index down -0.35%, 510300 volume 5x (250M vs 50M), heavy inner selling (negative OFI), price resists (-0.04%), IOPV +0.06%, bid5/ask5 = 2.8
    q_absorb = _quote(
        "510300",
        "HS300",
        "leader",
        3.9984,
        750_000_000.0,
        pct_chg=-0.04,
        bench_pct=-0.35,
        iopv_prem=0.06,
        outer_vol=60000,
        inner_vol=105000,  # negative OFI!
        bid5=5600.0,
        ask5=2000.0,
    )
    det5.process_quotes(
        [q_absorb],
        {"HS300": {"price": 3986.0, "pct_chg": -0.35}},
        "tencent",
        now=t1,
    )
    assert q_absorb.signal_direction == "BUY"
    assert q_absorb.action_pattern == "SUPPORT_ABSORB"
    assert q_absorb.confidence_score >= DEFAULT_THRESHOLDS["nt_warn_score"]

    # --- T06: CAP_PRESSURE ---
    det6 = AnomalyDetector(db)
    det6.process_quotes(
        [_quote("510300", "HS300", "leader", 4.000, 500_000_000.0, pct_chg=0.0, bench_pct=0.0, iopv_prem=0.0, outer_vol=50000, inner_vol=50000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=t0,
    )
    det6.process_quotes(
        [_quote("510300", "HS300", "leader", 4.001, 600_000_000.0, pct_chg=0.02, bench_pct=0.30, iopv_prem=-0.02, outer_vol=70000, inner_vol=55000)],
        {"HS300": {"price": 4012.0, "pct_chg": 0.30}},
        "tencent",
        now=t_mid,
    )
    q_cap = _quote(
        "510300",
        "HS300",
        "leader",
        4.0012,
        750_000_000.0,
        pct_chg=0.03,
        bench_pct=0.40,
        iopv_prem=-0.08,
        outer_vol=105000,
        inner_vol=60000,
        bid5=2000.0,
        ask5=6000.0,  # ask5/bid5 = 3.0
    )
    det6.process_quotes(
        [q_cap],
        {"HS300": {"price": 4016.0, "pct_chg": 0.40}},
        "tencent",
        now=t1,
    )
    assert q_cap.signal_direction == "SELL"
    assert q_cap.action_pattern == "CAP_PRESSURE"
    assert q_cap.confidence_score >= DEFAULT_THRESHOLDS["nt_warn_score"]


def test_t08_track1_v_reversal_penetrates_cooldown(tmp_path: Path) -> None:
    """T08: After Track 1 BUY (SWEEP_BUY), reverse SELL (DUMP_SELL) 90s later penetrates NT: cooldown immediately."""
    db = Database(tmp_path / "t08.db")
    _seed_bars(db, {"510310": 5_000_000.0})
    det = AnomalyDetector(db)

    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    det.process_quotes(
        [_quote("510310", "HS300", "secondary", 2.000, 100_000_000.0, iopv_prem=0.0, outer_vol=20000, inner_vol=20000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=t0,
    )
    # 60s later: strong SWEEP_BUY on secondary 510310 (1m 6x volume = 30M, +0.25% IOPV jump, +0.60 OFI)
    t1 = t0 + timedelta(seconds=60)
    a_buy = det.process_quotes(
        [_quote("510310", "HS300", "secondary", 2.005, 130_000_000.0, pct_chg=0.25, bench_pct=0.0, iopv_prem=0.25, outer_vol=40000, inner_vol=25000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=t1,
    )
    nt_buy = [a for a in a_buy if a.category == "SINGLE"]
    assert len(nt_buy) == 1
    assert nt_buy[0].direction == "BUY"
    assert nt_buy[0].metrics["action_pattern"] == "SWEEP_BUY"

    # 90s later: sudden heavy DUMP_SELL (-0.25% IOPV drop, -0.60 OFI, 6x 1m volume) -> penetrates immediately!
    t_mid = t1 + timedelta(seconds=30)
    det.process_quotes(
        [_quote("510310", "HS300", "secondary", 2.005, 132_000_000.0, pct_chg=0.25, bench_pct=0.0, iopv_prem=0.25, outer_vol=41000, inner_vol=26000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=t_mid,
    )
    t2 = t1 + timedelta(seconds=90)
    a_sell = det.process_quotes(
        [_quote("510310", "HS300", "secondary", 1.999, 165_000_000.0, pct_chg=-0.05, bench_pct=0.20, iopv_prem=-0.25, outer_vol=44000, inner_vol=56000)],
        {"HS300": {"price": 4008.0, "pct_chg": 0.20}},
        "tencent",
        now=t2,
    )
    nt_sell = [a for a in a_sell if a.category == "SINGLE"]
    assert len(nt_sell) == 1
    assert nt_sell[0].direction == "SELL"
    assert nt_sell[0].metrics["action_pattern"] == "DUMP_SELL"


def test_t09_sina_fallback_abstains_missing_dims_and_t13_star50_normalizes_without_futures(
    tmp_path: Path,
) -> None:
    """T09: Sina fallback abstains OFI & halves proxy premium weight with proportional normalization.
    T13: STAR50 (no mapped futures) abstains futures dim and normalizes over 85 available points."""
    db = Database(tmp_path / "t09_t13.db")
    _seed_bars(db, {"588000": 10_000_000.0, "588080": 4_000_000.0})

    # T13: STAR50 588000 + 588080 simultaneous surge with IOPV +0.22% and OFI +0.50 -> normalized over 85 pts -> STRONG resonance
    det13 = AnomalyDetector(db)
    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    t_mid = t0 + timedelta(minutes=4)
    t1 = t0 + timedelta(minutes=5)
    for ts, a0, a8 in [(t0, 400_000_000.0, 100_000_000.0), (t_mid, 460_000_000.0, 120_000_000.0)]:
        det13.process_quotes(
            [
                _quote("588000", "STAR50", "leader", 1.000, a0, iopv_prem=0.0, outer_vol=30000, inner_vol=30000),
                _quote("588080", "STAR50", "secondary", 1.000, a8, iopv_prem=0.0, outer_vol=15000, inner_vol=15000),
            ],
            {"STAR50": {"price": 1000.0, "pct_chg": 0.0}},
            "tencent",
            now=ts,
        )
    q_588000 = _quote(
        "588000", "STAR50", "leader", 1.003, 700_000_000.0, pct_chg=0.30, bench_pct=0.08, iopv_prem=0.22, outer_vol=60000, inner_vol=40000
    )
    q_588080 = _quote(
        "588080", "STAR50", "secondary", 1.003, 280_000_000.0, pct_chg=0.30, bench_pct=0.08, iopv_prem=0.22, outer_vol=45000, inner_vol=25000
    )
    alerts13 = det13.process_quotes(
        [q_588000, q_588080],
        {"STAR50": {"price": 1000.8, "pct_chg": 0.08}},
        "tencent",
        now=t1,
    )
    assert det13.latest_group_causality["STAR50"] == "UNAVAILABLE"
    assert q_588080.confidence_score >= 80
    assert any(a.category == "GROUP_RESONANCE" and a.level == "STRONG" for a in alerts13)

    # T09: Sina fallback (premium_source="index_proxy", outer_vol=None, inner_vol=None)
    det9 = AnomalyDetector(db)
    for ts, a0, a8 in [(t0, 400_000_000.0, 100_000_000.0), (t_mid, 460_000_000.0, 120_000_000.0)]:
        det9.process_quotes(
            [
                _quote("588000", "STAR50", "leader", 1.000, a0, premium_source="index_proxy", outer_vol=None, inner_vol=None, quote_source="sina"),
                _quote("588080", "STAR50", "secondary", 1.000, a8, premium_source="index_proxy", outer_vol=None, inner_vol=None, quote_source="sina"),
            ],
            {"STAR50": {"price": 1000.0, "pct_chg": 0.0}},
            "sina",
            now=ts,
        )
    qs_80 = _quote(
        "588080", "STAR50", "secondary", 1.003, 280_000_000.0, pct_chg=0.30, bench_pct=0.05, premium_source="index_proxy", outer_vol=None, inner_vol=None, quote_source="sina"
    )
    alerts9 = det9.process_quotes(
        [
            _quote("588000", "STAR50", "leader", 1.003, 700_000_000.0, pct_chg=0.30, bench_pct=0.05, premium_source="index_proxy", outer_vol=None, inner_vol=None, quote_source="sina"),
            qs_80,
        ],
        {"STAR50": {"price": 1000.5, "pct_chg": 0.05}},
        "sina",
        now=t1,
    )
    assert qs_80.ofi_60s is None
    assert qs_80.ofi_300s is None
    assert qs_80.confidence_score >= 70
    assert any("代理溢价口径" in e for a in alerts9 for e in (a.metrics.get("evidence") or []))


def test_track1_card_v2_and_high_snr_default_push_switches(tmp_path: Path) -> None:
    """Track 1 Feishu Card 2.0 renders national team tags, pattern, score, IOPV+delta, OFI, and evidence list; default switches push STRONG but not WARN."""
    db = Database(tmp_path / "card_t1.db")
    th = db.get_thresholds()
    assert th["enable_nt_strong_push"] is True
    assert th["enable_nt_warn_push"] is False
    assert th["nt_warn_score"] == 55
    assert th["nt_strong_score"] == 78

    single_alert = AlertRecord(
        ts="2026-12-25 14:15:00",
        trade_date="2026-12-25",
        level="STRONG",
        direction="BUY",
        category="SINGLE",
        index_group="HS300",
        codes=["510310"],
        title="🏦 【国家队指纹·放量托底】沪深300ETF易方达(510310)",
        summary="置信度 84/100 · 放量托底",
        metrics={
            "signal_track": "volume",
            "code": "510310",
            "name": "沪深300ETF易方达",
            "price": 2.002,
            "pre_close": 2.000,
            "pct_chg": 0.10,
            "pct_30s": 0.02,
            "pct_60s": 0.03,
            "pct_5m": 0.05,
            "rel_premium_pct": 0.18,
            "iopv": 1.9984,
            "iopv_premium_pct": 0.18,
            "premium_source": "iopv",
            "delta_prem_60s": 0.12,
            "vol_ratio_1m": 5.2,
            "vol_ratio_5m": 6.4,
            "amount_1m_wan": 2200.0,
            "amount_5m_wan": 8600.0,
            "total_amount_yi": 12.5,
            "bid5_amount_wan": 5200.0,
            "ask5_amount_wan": 1500.0,
            "ofi_60s": -0.32,
            "action_pattern": "SUPPORT_ABSORB",
            "confidence_score": 84,
            "evidence": [
                "5m中位数量比 6.4x（成交 0.86 亿）",
                "真IOPV折溢价 +0.18%（60s跃迁 +0.12%）",
                "汇金次龙头 510310 放量托底承接",
                "买五档承接墙 5200万（买卖比 3.5x）",
            ],
            "chart_points": [
                {"time": "14:10", "price": 2.000},
                {"time": "14:15:00", "price": 2.002},
            ],
        },
    )
    card = FeishuNotifier.build_alert_card(single_alert, web_base_url="http://100.100.1.88:8765")
    card_str = json.dumps(card, ensure_ascii=False)
    assert card["schema"] == "2.0"
    assert "🏦 国家队指纹" in card_str
    assert "放量托底" in card_str
    assert "84/100" in card_str
    assert "命中证据" in card_str
    assert "5m中位数量比 6.4x" in card_str
    assert "OFI" in card_str

    res_alert = AlertRecord(
        ts="2026-12-25 14:16:00",
        trade_date="2026-12-25",
        level="STRONG",
        direction="BUY",
        category="GROUP_RESONANCE",
        index_group="HS300",
        codes=["510300", "510310"],
        title="🏦 【国家队指纹·同指数强共振】HS300 2只同步扫货急拉",
        summary="综合置信度 88/100",
        metrics={
            "signal_track": "volume",
            "count": 2,
            "confidence_score": 88,
            "action_pattern": "SWEEP_BUY",
            "evidence": [
                "HS300 组 2 只含汇金次龙头同步爆量",
                "真IOPV溢价跃迁 +0.20%",
                "现货ETF领先 IF0 期指",
            ],
            "total_5m_yi": 5.4,
            "items": [
                {
                    "code": "510300",
                    "name": "沪深300ETF华泰柏瑞",
                    "index_group": "HS300",
                    "pct_30s": 0.15,
                    "pct_60s": 0.25,
                    "pct_chg": 0.40,
                    "vol_ratio": 5.8,
                    "vol_ratio_5m": 5.8,
                    "amount_5m_wan": 38000.0,
                    "rel_premium_pct": 0.22,
                    "confidence_score": 82,
                    "action_pattern": "SWEEP_BUY",
                },
                {
                    "code": "510310",
                    "name": "沪深300ETF易方达",
                    "index_group": "HS300",
                    "pct_30s": 0.18,
                    "pct_60s": 0.28,
                    "pct_chg": 0.42,
                    "vol_ratio": 6.4,
                    "vol_ratio_5m": 6.4,
                    "amount_5m_wan": 16000.0,
                    "rel_premium_pct": 0.24,
                    "confidence_score": 86,
                    "action_pattern": "SWEEP_BUY",
                },
            ],
        },
    )
    res_card = FeishuNotifier.build_alert_card(res_alert, web_base_url="http://100.100.1.88:8765")
    res_str = json.dumps(res_card, ensure_ascii=False)
    assert "🏦 国家队指纹" in res_str
    assert "88/100" in res_str
    assert "命中证据" in res_str
    assert "扫货急拉" in res_str
