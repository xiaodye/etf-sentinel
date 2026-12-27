from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.calendar_cn import SH_TZ
from app.db import Database
from app.engine.detector import AnomalyDetector
from app.engine.reports import build_preopen_share_report_card
from app.models import RealtimeQuote


def _seed_minute_bars(
    db: Database,
    code_amounts: dict[str, float],
    hhmms: list[str],
    dates: tuple[str, ...] = ("2026-12-22", "2026-12-23", "2026-12-24"),
) -> None:
    rows = []
    for d in dates:
        for hhmm in hhmms:
            for code, amt in code_amounts.items():
                rows.append((code, d, hhmm, 4.0, 4.0, 4.0, 4.0, 2_500_000.0, amt))
    db.upsert_minute_bars(rows)


def _quote(
    code: str,
    group: str,
    role: str,
    price: float,
    amount: float,
    *,
    pct_chg: float = 0.0,
    bench_pct: float = 0.0,
    iopv_prem: float | None = 0.0,
    premium_source: str = "iopv",
    outer_vol: float | None = 50000.0,
    inner_vol: float | None = 50000.0,
    bid5: float = 1000.0,
    ask5: float = 1000.0,
    quote_source: str = "tencent",
) -> RealtimeQuote:
    iopv = (
        round(price / (1.0 + (iopv_prem or 0.0) / 100.0), 4)
        if premium_source == "iopv" and iopv_prem is not None and price > 0
        else None
    )
    return RealtimeQuote(
        code=code,
        name=f"ETF{code}",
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
        iopv=iopv,
        iopv_premium_pct=iopv_prem if premium_source == "iopv" else None,
        premium_source=premium_source,  # type: ignore[arg-type]
        quote_source=quote_source,  # type: ignore[arg-type]
    )


def test_t01_single_neutral_divergence_is_capped_at_warn(tmp_path: Path) -> None:
    """T01: Even when a single NEUTRAL/DIVERGENCE ETF scores >= nt_strong_score (78), it is capped at WARN."""
    db = Database(tmp_path / "t01.db")
    hhmms = [f"10:{m:02d}" for m in range(5, 25)]
    _seed_minute_bars(db, {"510180": 10_000_000.0}, hhmms)

    det = AnomalyDetector(db)
    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    t_mid = t0 + timedelta(minutes=4)
    t1 = t0 + timedelta(minutes=5)

    for ts, amt in [(t0, 100_000_000.0), (t_mid, 140_000_000.0)]:
        det.process_quotes(
            [
                _quote(
                    "510180",
                    "SSE180",
                    "secondary",
                    4.000,
                    amt,
                    iopv_prem=0.0,
                    outer_vol=None,
                    inner_vol=None,
                )
            ],
            {"SSE180": {"price": 8000.0, "pct_chg": 0.0}},
            "tencent",
            now=ts,
        )

    # 9x 5m volume (450M vs 50M), flat price, +0.24% IOPV offset by ask wall -> vote +0.7 -> NEUTRAL/DIVERGENCE
    # Score = (25 + 13 + 15) / 65 = 82 >= 78, but NEUTRAL must stay capped at WARN
    q_div = _quote(
        "510180",
        "SSE180",
        "secondary",
        4.000,
        550_000_000.0,
        iopv_prem=0.24,
        outer_vol=None,
        inner_vol=None,
        bid5=1000.0,
        ask5=3000.0,
    )
    alerts = det.process_quotes(
        [q_div],
        {"SSE180": {"price": 8000.0, "pct_chg": 0.0}},
        "tencent",
        now=t1,
    )

    assert q_div.signal_direction == "NEUTRAL"
    assert q_div.action_pattern == "DIVERGENCE"
    assert q_div.confidence_score >= 78
    assert q_div.signal_level == "WARN"
    assert len(alerts) == 1
    assert alerts[0].category == "SINGLE"
    assert alerts[0].direction == "NEUTRAL"
    assert alerts[0].level == "WARN"


def test_t02_neutral_divergence_never_forms_group_or_cross_resonance(tmp_path: Path) -> None:
    """T02: Multiple NEUTRAL/DIVERGENCE ETFs (same group & cross group) never emit GROUP_RESONANCE or CROSS_RESONANCE."""
    db = Database(tmp_path / "t02.db")
    hhmms = [f"10:{m:02d}" for m in range(5, 25)]
    _seed_minute_bars(
        db,
        {
            "510300": 10_000_000.0,
            "510310": 5_000_000.0,
            "510180": 5_000_000.0,
        },
        hhmms,
    )

    det = AnomalyDetector(db)
    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    t_mid = t0 + timedelta(minutes=4)
    t1 = t0 + timedelta(minutes=5)

    for ts, a300, a310, a180 in [
        (t0, 500_000_000.0, 100_000_000.0, 100_000_000.0),
        (t_mid, 550_000_000.0, 120_000_000.0, 120_000_000.0),
    ]:
        det.process_quotes(
            [
                _quote("510300", "HS300", "leader", 4.000, a300, iopv_prem=0.0, outer_vol=None, inner_vol=None),
                _quote("510310", "HS300", "secondary", 2.000, a310, iopv_prem=0.0, outer_vol=None, inner_vol=None),
                _quote("510180", "SSE180", "secondary", 3.000, a180, iopv_prem=0.0, outer_vol=None, inner_vol=None),
            ],
            {
                "HS300": {"price": 4000.0, "pct_chg": 0.0},
                "SSE180": {"price": 8000.0, "pct_chg": 0.0},
            },
            "tencent",
            now=ts,
        )

    # All 3 surge heavily (9x) with neutral price/IOPV/OFI -> NEUTRAL / DIVERGENCE
    q300 = _quote("510300", "HS300", "leader", 4.000, 950_000_000.0, iopv_prem=0.24, outer_vol=None, inner_vol=None, bid5=1000.0, ask5=3000.0)
    q310 = _quote("510310", "HS300", "secondary", 2.000, 350_000_000.0, iopv_prem=0.24, outer_vol=None, inner_vol=None, bid5=1000.0, ask5=3000.0)
    q180 = _quote("510180", "SSE180", "secondary", 3.000, 350_000_000.0, iopv_prem=0.24, outer_vol=None, inner_vol=None, bid5=1000.0, ask5=3000.0)
    alerts = det.process_quotes(
        [q300, q310, q180],
        {
            "HS300": {"price": 4000.0, "pct_chg": 0.0},
            "SSE180": {"price": 8000.0, "pct_chg": 0.0},
        },
        "tencent",
        now=t1,
    )

    assert all(q.signal_direction == "NEUTRAL" for q in (q300, q310, q180))
    assert all(a.category not in ("GROUP_RESONANCE", "CROSS_RESONANCE") for a in alerts)
    assert all(a.level == "WARN" for a in alerts)
    assert len(alerts) >= 2


def test_t03_low_score_buy_resonance_falls_back_to_single_warns_while_high_score_fires_strong(
    tmp_path: Path,
) -> None:
    """T03: Same-group BUY resonance below nt_strong_score (78) emits individual WARNs; >= 78 emits GROUP_RESONANCE (STRONG)."""
    db = Database(tmp_path / "t03.db")
    hhmms = [f"10:{m:02d}" for m in range(5, 25)]
    _seed_minute_bars(db, {"510300": 20_000_000.0, "510310": 5_000_000.0}, hhmms)

    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    t_mid = t0 + timedelta(minutes=4)
    t1 = t0 + timedelta(minutes=5)

    # Case A: Both BUY pass nt_warn_score (~55-65) but res_score < 78 (moderate 3.5x volume, tiny IOPV, modest OFI)
    det_low = AnomalyDetector(db)
    for ts, a300, a310 in [
        (t0, 500_000_000.0, 100_000_000.0),
        (t_mid, 780_000_000.0, 170_000_000.0),
    ]:
        det_low.process_quotes(
            [
                _quote("510300", "HS300", "leader", 4.000, a300, iopv_prem=0.0, outer_vol=50000, inner_vol=50000),
                _quote("510310", "HS300", "secondary", 2.000, a310, iopv_prem=0.0, outer_vol=20000, inner_vol=20000),
            ],
            {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
            "tencent",
            now=ts,
        )

    # 3.5x 5m volume (350M vs 100M, 87.5M vs 25M -> secondary share stays ~20%, surge ~1.0x), mild +0.11% IOPV, OFI +0.25
    # 510300: dim1=15, dim2=6, dim3=10, dim5=5 => 36/85 = 42 (need >=55 -> bump 510300 to 5x + delta_prem +0.08 -> dim1=21, dim2=13, dim3=10, dim5=5 => 49/85 = 58)
    # 510310: dim1=15, dim2=6, dim3=20, dim5=5 => 46/85 = 54 -> bump OFI +0.45 -> dim5=10 => 51/85 = 60
    # res_score = 0.6*60 + 0.4*59 + 10 = 70 < 78!
    q_low_300 = _quote(
        "510300", "HS300", "leader", 4.010, 1_000_000_000.0, pct_chg=0.25, bench_pct=0.14, iopv_prem=0.11, outer_vol=65000, inner_vol=59000
    )
    q_low_310 = _quote(
        "510310", "HS300", "secondary", 2.005, 190_000_000.0, pct_chg=0.25, bench_pct=0.14, iopv_prem=0.11, outer_vol=35000, inner_vol=25000
    )
    alerts_low = det_low.process_quotes(
        [q_low_300, q_low_310],
        {"HS300": {"price": 4005.6, "pct_chg": 0.14}},
        "tencent",
        now=t1,
    )
    assert q_low_300.confidence_score >= 55 and q_low_310.confidence_score >= 55
    assert q_low_300.confidence_score < 70 and q_low_310.confidence_score < 70
    assert all(a.category == "SINGLE" and a.level == "WARN" for a in alerts_low)
    assert {a.codes[0] for a in alerts_low} == {"510300", "510310"}

    # Case B: Strong BUY resonance (res_score >= 78) fires GROUP_RESONANCE (STRONG)
    det_high = AnomalyDetector(db)
    for ts, a300, a310 in [
        (t0, 500_000_000.0, 100_000_000.0),
        (t_mid, 780_000_000.0, 170_000_000.0),
    ]:
        det_high.process_quotes(
            [
                _quote("510300", "HS300", "leader", 4.000, a300, iopv_prem=0.0, outer_vol=50000, inner_vol=50000),
                _quote("510310", "HS300", "secondary", 2.000, a310, iopv_prem=0.0, outer_vol=20000, inner_vol=20000),
            ],
            {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
            "tencent",
            now=ts,
        )
    q_hi_300 = _quote(
        "510300", "HS300", "leader", 4.012, 1_100_000_000.0, pct_chg=0.30, bench_pct=0.05, iopv_prem=0.24, outer_vol=95000, inner_vol=60000
    )
    q_hi_310 = _quote(
        "510310", "HS300", "secondary", 2.006, 360_000_000.0, pct_chg=0.30, bench_pct=0.05, iopv_prem=0.24, outer_vol=60000, inner_vol=25000
    )
    alerts_high = det_high.process_quotes(
        [q_hi_300, q_hi_310],
        {"HS300": {"price": 4002.0, "pct_chg": 0.05}},
        "tencent",
        now=t1,
    )
    res_alerts = [a for a in alerts_high if a.category == "GROUP_RESONANCE"]
    assert len(res_alerts) == 1
    assert res_alerts[0].level == "STRONG"
    assert res_alerts[0].metrics["confidence_score"] >= 78


def test_t09_preopen_and_lunch_static_ticks_do_not_pollute_rolling_windows(tmp_path: Path) -> None:
    """T09: Static ticks during 09:25-09:29 and 12:59 do not inflate elapsed_sec at 09:30/13:00 while 09:30 minute bar still flushes."""
    db = Database(tmp_path / "t09.db")
    _seed_minute_bars(
        db,
        {"510300": 10_000_000.0},
        ["09:30", "09:31", "09:32", "11:28", "11:29", "11:30", "13:01", "13:02"],
    )

    det = AnomalyDetector(db)

    # Pre-open static snapshots at 09:27 and 09:29:30 (auction settled at 10M, no continuous trading yet)
    det.process_quotes(
        [_quote("510300", "HS300", "leader", 4.000, 10_000_000.0)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 9, 27, 0, tzinfo=SH_TZ),
        record_minute_bars=True,
        evaluate_alerts=False,
    )
    det.process_quotes(
        [_quote("510300", "HS300", "leader", 4.000, 10_000_000.0)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 9, 29, 30, tzinfo=SH_TZ),
        record_minute_bars=True,
        evaluate_alerts=False,
    )

    # Continuous trading opens at 09:30:00 -> first rolling sample
    det.process_quotes(
        [_quote("510300", "HS300", "leader", 4.000, 10_000_000.0)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 9, 30, 0, tzinfo=SH_TZ),
        record_minute_bars=True,
        evaluate_alerts=True,
    )

    # 25s into continuous trading (09:30:25): +15M turnover vs 10M * (25/60) = 4.167M -> vol_ratio_1m == 3.60x
    q_open = _quote("510300", "HS300", "leader", 4.008, 25_000_000.0)
    det.process_quotes(
        [q_open],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 9, 30, 25, tzinfo=SH_TZ),
        record_minute_bars=True,
        evaluate_alerts=True,
    )
    assert q_open.vol_ratio_1m == pytest.approx(3.60, abs=0.05)

    # 09:30 opening call auction minute bar was still flushed intact with full 10M turnover
    bars = {b["hhmm"]: b for b in db.get_intraday_bars("510300", "2026-12-25")}
    assert "09:30" in bars
    assert bars["09:30"]["amount"] == pytest.approx(10_000_000.0)

    # Lunch pre-open static tick at 12:59:30 must NOT pollute 13:00:25 rolling window
    det.process_quotes(
        [_quote("510300", "HS300", "leader", 4.010, 500_000_000.0)],
        {"HS300": {"price": 4010.0, "pct_chg": 0.25}},
        "tencent",
        now=datetime(2026, 12, 25, 12, 59, 30, tzinfo=SH_TZ),
        record_minute_bars=True,
        evaluate_alerts=False,
    )
    det.process_quotes(
        [_quote("510300", "HS300", "leader", 4.010, 500_000_000.0)],
        {"HS300": {"price": 4010.0, "pct_chg": 0.25}},
        "tencent",
        now=datetime(2026, 12, 25, 13, 0, 0, tzinfo=SH_TZ),
        record_minute_bars=True,
        evaluate_alerts=True,
    )
    q_aft = _quote("510300", "HS300", "leader", 4.018, 515_000_000.0)
    det.process_quotes(
        [q_aft],
        {"HS300": {"price": 4010.0, "pct_chg": 0.25}},
        "tencent",
        now=datetime(2026, 12, 25, 13, 0, 25, tzinfo=SH_TZ),
        record_minute_bars=True,
        evaluate_alerts=True,
    )
    assert q_aft.vol_ratio_1m == pytest.approx(3.60, abs=0.05)


def test_t04_intraday_flow_persists_per_minute_reloads_on_restart_and_marks_coverage_gap(
    tmp_path: Path,
) -> None:
    """T04: Minute-close flow persists incrementally, reloads on same-day restart, and marks partial on >=5m gap or late start."""
    db = Database(tmp_path / "t04.db")
    det1 = AnomalyDetector(db)

    # Start cleanly at 09:30 and run through 09:33 (each minute accumulates positive flow)
    # 09:30 bar: amount 1.0亿, outer=80k, inner=20k -> OFI=+0.60, prem=+0.10 -> +0.60亿
    det1.process_quotes(
        [_quote("510300", "HS300", "leader", 4.000, 100_000_000.0, iopv_prem=0.10, outer_vol=80000, inner_vol=20000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 9, 30, 0, tzinfo=SH_TZ),
    )
    # 09:31 bar closes 09:30 (+0.60亿) and accumulates +0.60亿 in 09:31
    det1.process_quotes(
        [_quote("510300", "HS300", "leader", 4.005, 200_000_000.0, iopv_prem=0.10, outer_vol=160000, inner_vol=40000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 9, 30, 50, tzinfo=SH_TZ),
    )
    # 09:32 bar closes 09:31 (cum +1.20亿) and triggers incremental DB persistence
    q_0932 = _quote("510300", "HS300", "leader", 4.006, 200_000_000.0, iopv_prem=0.10, outer_vol=160000, inner_vol=40000)
    det1.process_quotes(
        [q_0932],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 9, 31, 10, tzinfo=SH_TZ),
    )
    assert det1.est_flow_partial is False

    persisted_before_restart = db.get_intraday_flow_estimates_by_date("2026-12-25")
    assert len(persisted_before_restart) == 1
    assert persisted_before_restart[0]["est_intraday_net_flow_yi"] == pytest.approx(1.20, abs=0.05)
    assert persisted_before_restart[0]["first_hhmm"] == "09:30"
    assert persisted_before_restart[0]["partial"] is False

    # Simulate same-day restart at 09:40 (missing ~8 minutes >= 5 minutes!)
    det2 = AnomalyDetector(db)
    det2.process_quotes(
        [_quote("510300", "HS300", "leader", 4.010, 300_000_000.0, iopv_prem=0.10, outer_vol=200000, inner_vol=100000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 9, 39, 10, tzinfo=SH_TZ),
    )
    # Accumulate another +0.60亿 in minute 09:40 -> total should be ~1.80亿 (not reset to 0.60亿!)
    q_after = _quote("510300", "HS300", "leader", 4.015, 400_000_000.0, iopv_prem=0.10, outer_vol=280000, inner_vol=120000)
    det2.process_quotes(
        [q_after],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 9, 39, 50, tzinfo=SH_TZ),
    )
    assert q_after.est_intraday_net_flow_yi == pytest.approx(1.80, abs=0.05)
    assert det2.est_flow_partial is True

    # Separate case: late cold start at 10:30 (first_hhmm != "09:30") immediately marks partial=True
    db_late = Database(tmp_path / "t04_late.db")
    det_late = AnomalyDetector(db_late)
    det_late.process_quotes(
        [_quote("510300", "HS300", "leader", 4.010, 300_000_000.0, iopv_prem=0.10, outer_vol=200000, inner_vol=100000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 10, 30, 0, tzinfo=SH_TZ),
    )
    assert det_late.est_flow_partial is True


def test_t05_legacy_sqlite_without_first_hhmm_migrates_non_destructively(tmp_path: Path) -> None:
    """T05: Existing SQLite lacking first_hhmm on daily_intraday_flow_estimates upgrades idempotently without losing rows."""
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_file)
    conn.executescript(
        """
        CREATE TABLE daily_intraday_flow_estimates (
            trade_date TEXT NOT NULL,
            code TEXT NOT NULL,
            est_intraday_net_flow_yi REAL DEFAULT 0,
            valid_minutes INTEGER DEFAULT 0,
            total_minutes INTEGER DEFAULT 0,
            partial INTEGER DEFAULT 0,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (trade_date, code)
        );
        INSERT INTO daily_intraday_flow_estimates
            (trade_date, code, est_intraday_net_flow_yi, valid_minutes, total_minutes, partial)
        VALUES ('2026-12-24', '510300', 25.5, 240, 240, 0);
        """
    )
    conn.commit()
    conn.close()

    db = Database(db_file)
    old_rows = db.get_intraday_flow_estimates_by_date("2026-12-24")
    assert len(old_rows) == 1
    assert old_rows[0]["est_intraday_net_flow_yi"] == pytest.approx(25.5)
    assert old_rows[0]["first_hhmm"] == ""

    # New write with first_hhmm succeeds
    db.upsert_intraday_flow_estimates(
        [
            {
                "trade_date": "2026-12-25",
                "code": "510300",
                "est_intraday_net_flow_yi": 12.3,
                "valid_minutes": 100,
                "total_minutes": 100,
                "partial": True,
                "first_hhmm": "10:30",
            }
        ]
    )
    new_rows = db.get_intraday_flow_estimates_by_date("2026-12-25")
    assert len(new_rows) == 1
    assert new_rows[0]["first_hhmm"] == "10:30"
    assert new_rows[0]["partial"] is True


def test_t12_preopen_reconciliation_card_uses_generic_gap_copy(tmp_path: Path) -> None:
    """T12 (part 1): 08:45 preopen reconciliation card renders generic gap copy when est_flow_partial is True."""
    db = Database(tmp_path / "t12_preopen.db")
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
    db.upsert_intraday_flow_estimates(
        [
            {
                "trade_date": "2026-12-25",
                "code": "510300",
                "est_intraday_net_flow_yi": 18.0,
                "valid_minutes": 120,
                "total_minutes": 120,
                "partial": True,
                "first_hhmm": "13:01",
            }
        ]
    )
    db.upsert_daily_shares(
        [
            {
                "trade_date": "2026-12-24",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5_000_000.0,
                "share_change_wan": 0.0,
                "close_price": 4.00,
                "pct_chg": 0.0,
                "turnover_yi": 40.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-25",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5_050_000.0,
                "share_change_wan": 0.0,
                "close_price": 4.00,
                "pct_chg": 0.0,
                "turnover_yi": 50.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
        ]
    )

    card, _ = build_preopen_share_report_card(db, target_date="2026-12-25")
    card_str = json.dumps(card, ensure_ascii=False)
    assert "盘中估流存在缺口" in card_str
    assert "盘中含冷备缺口" not in card_str


def _tx_raw_line(
    mc: str,
    code: str,
    price: float,
    amount: float,
    *,
    outer_raw: str = "50000",
    inner_raw: str = "50000",
) -> str:
    return (
        f'v_{mc}="1~ETF{code}~{code}~{price:.3f}~4.000~4.000~10000~{outer_raw}~{inner_raw}'
        f'~{price:.3f}~100~0~0~0~0~0~0~0~0~{price + 0.001:.3f}~100~0~0~0~0~0~0~0~0'
        f'~~20261225100000~0.000~0.00~{price:.3f}~{price:.3f}~{price:.3f}/10000/{amount:.2f}~10000~{amount / 10000:.2f}";'
    )


def _sina_raw_line(mc: str, price: float, amount: float) -> str:
    return (
        f'var hq_str_{mc}="ETF,{price:.3f},4.000,{price:.3f},{price:.3f},{price:.3f},'
        f'{price:.3f},{price:.3f},1000000,{amount:.2f},'
        f'100,{price:.3f},0,0,0,0,0,0,0,0,100,{price:.3f},0,0,0,0,0,0,0,0,2026-12-25,10:00:00,00";'
    )


@pytest.mark.asyncio
async def test_t06_missing_oi_preserves_none_and_continuous_zero_oi_marks_partial(
    tmp_path: Path,
) -> None:
    """T06: Blank/'-' OI parses as None -> partial=True; 09:30 auction zero OI stays False; 09:35 zero OI with amount>0 -> partial=True."""
    import httpx
    from app.fetchers.realtime import fetch_realtime_quotes
    from app.models import WatchlistItem

    wl = [
        WatchlistItem(
            code="510300",
            name="沪深300ETF华泰柏瑞",
            exchange="SH",
            index_group="HS300",
            role="leader",
            enabled=True,
            weight=1.5,
        )
    ]

    # Case A: Tencent returns "" and "-" for outer/inner vol -> parsed as None (not 0.0)
    tx_blank = _tx_raw_line("sh510300", "510300", 4.01, 50_000_000.0, outer_raw="", inner_raw="-").encode("gbk")

    async def handler_blank(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=tx_blank)

    quotes_blank, _, src = await fetch_realtime_quotes(wl, transport=httpx.MockTransport(handler_blank))
    assert src == "tencent"
    assert quotes_blank[0].outer_vol is None
    assert quotes_blank[0].inner_vol is None

    db_a = Database(tmp_path / "t06a.db")
    det_a = AnomalyDetector(db_a)
    det_a.process_quotes(quotes_blank, {}, "tencent", now=datetime(2026, 12, 25, 9, 30, 0, tzinfo=SH_TZ))
    assert det_a.est_flow_partial is True

    # Case B: 09:30 opening call auction with amount > 0 and literal outer=0, inner=0 -> NOT marked partial
    db_b = Database(tmp_path / "t06b.db")
    det_b = AnomalyDetector(db_b)
    q_auc = _quote("510300", "HS300", "leader", 4.000, 15_000_000.0, outer_vol=0.0, inner_vol=0.0)
    det_b.process_quotes([q_auc], {}, "tencent", now=datetime(2026, 12, 25, 9, 30, 0, tzinfo=SH_TZ))
    assert det_b.est_flow_partial is False

    # Case C: 09:35 continuous trading with amount > 0 and cumulative outer=0, inner=0 -> partial=True & 0 flow
    db_c = Database(tmp_path / "t06c.db")
    db_c.upsert_intraday_flow_estimates(
        [
            {
                "trade_date": "2026-12-25",
                "code": "510300",
                "est_intraday_net_flow_yi": 1.0,
                "valid_minutes": 5,
                "total_minutes": 5,
                "partial": False,
                "first_hhmm": "09:30",
            }
        ]
    )
    det_c = AnomalyDetector(db_c)
    q_zero_oi = _quote("510300", "HS300", "leader", 4.010, 50_000_000.0, outer_vol=0.0, inner_vol=0.0, iopv_prem=0.10)
    det_c.process_quotes([q_zero_oi], {}, "tencent", now=datetime(2026, 12, 25, 9, 35, 0, tzinfo=SH_TZ))
    assert det_c.est_flow_partial is True
    assert q_zero_oi.est_intraday_net_flow_yi == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_t07_all_zero_price_or_post_0935_zero_amount_falls_back_to_sina(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T07: Tencent returning all-zero prices (or all-zero amounts after 09:35) triggers immediate Sina fallback."""
    import httpx
    from app.fetchers.realtime import fetch_realtime_quotes
    from app.models import WatchlistItem

    wl = [
        WatchlistItem(
            code="510300",
            name="沪深300ETF华泰柏瑞",
            exchange="SH",
            index_group="HS300",
            role="leader",
            enabled=True,
            weight=1.5,
        )
    ]
    monkeypatch.setattr(
        "app.fetchers.realtime.now_cn",
        lambda: datetime(2026, 12, 25, 9, 40, 0, tzinfo=SH_TZ),
    )

    # Case 1: Tencent returns price == 0.0 -> falls back to Sina
    tx_zero_price = _tx_raw_line("sh510300", "510300", 0.0, 0.0).encode("gbk")
    sina_ok = _sina_raw_line("sh510300", 4.05, 50_000_000.0).encode("gbk")

    async def handler_zero_price(request: httpx.Request) -> httpx.Response:
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=tx_zero_price)
        return httpx.Response(200, content=sina_ok)

    quotes1, _, src1 = await fetch_realtime_quotes(wl, transport=httpx.MockTransport(handler_zero_price))
    assert src1 == "sina"
    assert quotes1[0].price == pytest.approx(4.05)

    # Case 2: At 09:40, Tencent returns price > 0 but all-zero amount -> falls back to Sina
    tx_zero_amt = _tx_raw_line("sh510300", "510300", 4.05, 0.0).encode("gbk")

    async def handler_zero_amt(request: httpx.Request) -> httpx.Response:
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=tx_zero_amt)
        return httpx.Response(200, content=sina_ok)

    quotes2, _, src2 = await fetch_realtime_quotes(wl, transport=httpx.MockTransport(handler_zero_amt))
    assert src2 == "sina"
    assert quotes2[0].amount == pytest.approx(50_000_000.0)


@pytest.mark.asyncio
async def test_t08_degraded_status_respects_0935_cutoff_and_flags_zero_price(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T08: 09:25-09:34 zero amount on an illiquid ETF is not degraded; >=09:35 zero amount or any zero price flags quote_degraded."""
    import httpx
    from app.scheduler import SentinelService

    db = Database(tmp_path / "t08.db")
    db.set_config(
        "watchlist",
        [
            {"code": "510300", "name": "300ETF", "exchange": "SH", "index_group": "HS300", "role": "leader", "enabled": True, "weight": 1.5},
            {"code": "510230", "name": "180金融ETF", "exchange": "SH", "index_group": "SSE180FIN", "role": "secondary", "enabled": True, "weight": 1.0},
        ],
    )
    _seed_minute_bars(db, {"510300": 10_000_000.0, "510230": 1_000_000.0}, ["09:30", "09:31", "09:35", "09:36"])

    payload_mode = {"p2": 4.00, "amt2": 0.0}

    async def handler(request: httpx.Request) -> httpx.Response:
        if "gtimg" in request.url.host:
            body = "\n".join(
                [
                    _tx_raw_line("sh510300", "510300", 4.05, 50_000_000.0),
                    _tx_raw_line("sh510230", "510230", payload_mode["p2"], payload_mode["amt2"]),
                ]
            ).encode("gbk")
            return httpx.Response(200, content=body)
        return httpx.Response(404)

    svc = SentinelService(db, transport=httpx.MockTransport(handler))

    # 09:28 and 09:32: 510230 has price > 0, amount == 0 -> NOT degraded
    for dt in (
        datetime(2026, 12, 25, 9, 28, 0, tzinfo=SH_TZ),
        datetime(2026, 12, 25, 9, 32, 0, tzinfo=SH_TZ),
    ):
        monkeypatch.setattr("app.fetchers.realtime.now_cn", lambda d=dt: d)
        await svc.poll_once(now=dt)
        codes = {item["code"] for item in svc.build_degraded_items(now=dt)}
        assert "quote_degraded" not in codes

    # 09:36: 510230 still has amount == 0 -> immediately flagged quote_degraded
    dt_0936 = datetime(2026, 12, 25, 9, 36, 0, tzinfo=SH_TZ)
    monkeypatch.setattr("app.fetchers.realtime.now_cn", lambda: dt_0936)
    await svc.poll_once(now=dt_0936)
    deg_0936 = {item["code"]: item for item in svc.build_degraded_items(now=dt_0936)}
    assert "quote_degraded" in deg_0936
    assert "510230" in deg_0936["quote_degraded"]["detail"]

    # 09:29: 510230 has price == 0 -> flagged quote_degraded even before 09:35
    payload_mode["p2"] = 0.0
    dt_0929 = datetime(2026, 12, 25, 9, 29, 0, tzinfo=SH_TZ)
    monkeypatch.setattr("app.fetchers.realtime.now_cn", lambda: dt_0929)
    await svc.poll_once(now=dt_0929)
    deg_0929 = {item["code"]: item for item in svc.build_degraded_items(now=dt_0929)}
    assert "quote_degraded" in deg_0929
    assert "510230" in deg_0929["quote_degraded"]["detail"]

    await svc.stop()


@pytest.mark.asyncio
async def test_t10_all_source_outage_and_recovery_penetrate_mute_and_skip_when_unconfigured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T10: All-source 2m outage & recovery penetrate mute when configured; recovery skips HTTP when unconfigured."""
    import httpx
    from app.config import settings
    from app.scheduler import SentinelService

    # --- Subcase A: Muted + Feishu configured -> outage & recovery both push ---
    feishu_sent: list[dict] = []
    outage = {"down": True}

    async def handler_a(request: httpx.Request) -> httpx.Response:
        if "open.feishu.cn" in request.url.host:
            if request.url.path.endswith("/tenant_access_token/internal"):
                return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200})
            feishu_sent.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"code": 0, "data": {"message_id": f"m{len(feishu_sent)}"}})
        if outage["down"]:
            return httpx.Response(502)
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=_tx_raw_line("sh510300", "510300", 4.05, 50_000_000.0).encode("gbk"))
        return httpx.Response(404)

    db_a = Database(tmp_path / "t10a.db")
    db_a.set_config(
        "watchlist",
        [{"code": "510300", "name": "300ETF", "exchange": "SH", "index_group": "HS300", "role": "leader", "enabled": True, "weight": 1.5}],
    )
    db_a.set_config(
        "feishu",
        {"app_id": "cli_a", "app_secret": "sec_a", "receive_id": "ou_a", "receive_id_type": "open_id"},
    )
    db_a.set_config("mute_state", {"muted_until": datetime(2026, 12, 25, 11, 30, 0, tzinfo=SH_TZ).isoformat()})
    _seed_minute_bars(db_a, {"510300": 10_000_000.0}, ["10:00", "10:01", "10:02"])

    monkeypatch.setattr(settings, "poll_interval_seconds", 12.0)  # threshold_errs = max(10, 120/12) = 10
    svc_a = SentinelService(db_a, transport=httpx.MockTransport(handler_a))
    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=SH_TZ)
    for i in range(10):
        await svc_a.poll_once(now=t0 + timedelta(seconds=12 * i))
    await svc_a.stop()
    assert len(feishu_sent) == 1

    # Re-create HTTP client implicitly via recovery poll while still muted
    outage["down"] = False
    monkeypatch.setattr("app.fetchers.realtime.now_cn", lambda: t0 + timedelta(seconds=130))
    await svc_a.poll_once(now=t0 + timedelta(seconds=130))
    await svc_a.stop()
    assert len(feishu_sent) == 2

    # --- Subcase B: Unconfigured Feishu -> recovery alert must NOT call Feishu HTTP and sets push_error='unconfigured' ---
    feishu_hits_b = 0

    async def handler_b(request: httpx.Request) -> httpx.Response:
        nonlocal feishu_hits_b
        if "open.feishu.cn" in request.url.host:
            feishu_hits_b += 1
            return httpx.Response(200, json={"code": 0, "data": {}})
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=_tx_raw_line("sh510300", "510300", 4.05, 50_000_000.0).encode("gbk"))
        return httpx.Response(404)

    db_b = Database(tmp_path / "t10b.db")
    db_b.set_config(
        "watchlist",
        [{"code": "510300", "name": "300ETF", "exchange": "SH", "index_group": "HS300", "role": "leader", "enabled": True, "weight": 1.5}],
    )
    db_b.set_config("feishu", {"app_id": "", "app_secret": "", "receive_id": "", "receive_id_type": "open_id"})
    _seed_minute_bars(db_b, {"510300": 10_000_000.0}, ["10:00"])

    svc_b = SentinelService(db_b, transport=httpx.MockTransport(handler_b))
    svc_b.detector.health_alert_sent = True
    monkeypatch.setattr("app.fetchers.realtime.now_cn", lambda: datetime(2026, 12, 25, 10, 0, 0, tzinfo=SH_TZ))
    await svc_b.poll_once(now=datetime(2026, 12, 25, 10, 0, 0, tzinfo=SH_TZ))
    await svc_b.stop()

    assert feishu_hits_b == 0
    health_rows = db_b.get_alerts(trade_date="2026-12-25", level="HEALTH")
    assert len(health_rows) == 1
    assert health_rows[0]["pushed"] is False
    assert health_rows[0]["push_error"] == "unconfigured"


@pytest.mark.asyncio
async def test_t11_slow_feishu_push_does_not_block_next_poll_and_updates_async(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T11: Slow Feishu push runs in background task so poll_once returns immediately and does not block subsequent polls."""
    import asyncio
    import time
    from app.models import AlertRecord
    from app.scheduler import SentinelService

    db = Database(tmp_path / "t11.db")
    db.set_config(
        "watchlist",
        [{"code": "510300", "name": "300ETF", "exchange": "SH", "index_group": "HS300", "role": "leader", "enabled": True, "weight": 1.5}],
    )
    _seed_minute_bars(db, {"510300": 10_000_000.0}, ["10:20"])

    svc = SentinelService(db)
    monkeypatch.setattr(svc.notifier, "is_configured", lambda: True)

    poll_count = 0
    push_started = asyncio.Event()
    release_push = asyncio.Event()

    async def fake_refresh(evaluate_alerts: bool = False, now: datetime | None = None):
        nonlocal poll_count
        poll_count += 1
        svc.detector.latest_quotes = [_quote("510300", "HS300", "leader", 4.05, 50_000_000.0)]
        svc.detector.latest_source = "tencent"
        if poll_count == 1:
            return [
                AlertRecord(
                    ts="2026-12-25 10:20:00",
                    trade_date="2026-12-25",
                    level="STRONG",
                    direction="BUY",
                    category="GROUP_RESONANCE",
                    index_group="HS300",
                    codes=["510300", "510310"],
                    title="🏦 国家队强共振",
                    summary="测试异步不阻塞",
                )
            ]
        return []

    async def blocked_send_alert(alert: AlertRecord) -> tuple[bool, str]:
        push_started.set()
        await release_push.wait()
        return True, ""

    monkeypatch.setattr(svc, "refresh_snapshot_now", fake_refresh)
    monkeypatch.setattr(svc.notifier, "send_alert", blocked_send_alert)

    async with svc.broadcaster.subscribe() as sub_q:
        t_start = time.perf_counter()
        await asyncio.wait_for(
            svc.poll_once(now=datetime(2026, 12, 25, 10, 20, 0, tzinfo=SH_TZ)),
            timeout=0.5,
        )
        poll1_elapsed = time.perf_counter() - t_start

        # Poll 1 returned immediately without awaiting blocked Feishu push
        assert poll1_elapsed < 0.1
        await asyncio.wait_for(push_started.wait(), timeout=0.5)

        # While Feishu push is STILL in flight, poll 2 executes immediately (not skipped by _poll_running!)
        await svc.poll_once(now=datetime(2026, 12, 25, 10, 20, 2, tzinfo=SH_TZ))
        assert poll_count == 2

        # Release Feishu push and gracefully drain via stop()
        release_push.set()
        await svc.stop()

        events: list[str] = []
        while not sub_q.empty():
            ev_name, _ = sub_q.get_nowait()
            events.append(ev_name)

    assert "alert" in events
    assert "alert_updated" in events
    rows = db.get_alerts(trade_date="2026-12-25")
    assert len(rows) == 1
    assert rows[0]["pushed"] is True
    assert rows[0]["push_error"] == ""


@pytest.mark.asyncio
async def test_t12_test_card_displays_2_second_polling_interval(tmp_path: Path) -> None:
    """T12 (part 2): Feishu test card reports 2-second realtime polling cadence."""
    import httpx
    from app.notifier.feishu import FeishuNotifier

    db = Database(tmp_path / "t12_card.db")
    db.set_config(
        "feishu",
        {"app_id": "cli_a", "app_secret": "sec_a", "receive_id": "ou_a", "receive_id_type": "open_id"},
    )
    sent_bodies: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200})
        sent_bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"code": 0, "data": {"message_id": "m1"}})

    notifier = FeishuNotifier(db, transport=httpx.MockTransport(handler))
    ok, err = await notifier.send_test_card()
    assert ok is True and err == ""
    assert len(sent_bodies) == 1
    content = sent_bodies[0]["content"]
    assert "2 秒实时" in content
    assert "3 秒实时" not in content


def test_review_edge_cases_1130_tail_persist_midday_crash_gap_and_0930_illiquid_etf(
    tmp_path: Path,
) -> None:
    """Code-review regressions:
    1) 11:30 midday tail flush immediately persists 11:30 flow (survives lunch restart).
    2) Midday crash leaving partial=0 & total_minutes=91 still renders gap notice on 08:45 card.
    3) Illiquid ETF with price>0, amount==0 at 09:30 does not flip pool-wide est_flow_partial=True.
    """
    # 1) 11:30 midday tail flush persists 11:30 flow immediately
    db_mid = Database(tmp_path / "midday_tail.db")
    det_mid = AnomalyDetector(db_mid)
    det_mid.process_quotes(
        [_quote("510300", "HS300", "leader", 4.000, 100_000_000.0, iopv_prem=0.10, outer_vol=50000, inner_vol=50000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 11, 29, 10, tzinfo=SH_TZ),
    )
    # 11:30:05 midday tail flush adds +1.0亿 with OFI=+0.60, prem=+0.10 -> +0.60亿 and immediately persists
    det_mid.process_quotes(
        [_quote("510300", "HS300", "leader", 4.005, 200_000_000.0, iopv_prem=0.10, outer_vol=130000, inner_vol=70000)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=datetime(2026, 12, 25, 11, 30, 5, tzinfo=SH_TZ),
        evaluate_alerts=False,
    )
    persisted_1130 = db_mid.get_intraday_flow_estimates_by_date("2026-12-25")
    assert len(persisted_1130) == 1
    assert persisted_1130[0]["est_intraday_net_flow_yi"] == pytest.approx(0.60, abs=0.05)

    # 2) Midday crash: persisted row has partial=False but only 91/241 minutes -> 08:45 card still warns gap
    db_crash = Database(tmp_path / "midday_crash.db")
    db_crash.set_config(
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
    db_crash.upsert_intraday_flow_estimates(
        [
            {
                "trade_date": "2026-12-25",
                "code": "510300",
                "est_intraday_net_flow_yi": 15.0,
                "valid_minutes": 91,
                "total_minutes": 91,
                "partial": False,
                "first_hhmm": "09:30",
            }
        ]
    )
    db_crash.upsert_daily_shares(
        [
            {
                "trade_date": "2026-12-24",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5_000_000.0,
                "share_change_wan": 0.0,
                "close_price": 4.00,
                "pct_chg": 0.0,
                "turnover_yi": 40.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-25",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5_050_000.0,
                "share_change_wan": 0.0,
                "close_price": 4.00,
                "pct_chg": 0.0,
                "turnover_yi": 50.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
        ]
    )
    crash_card, _ = build_preopen_share_report_card(db_crash, target_date="2026-12-25")
    assert "盘中估流存在缺口" in json.dumps(crash_card, ensure_ascii=False)

    # 3) Illiquid ETF with price>0, amount==0 at 09:30 does not flip pool-wide est_flow_partial=True at 09:31
    db_ill = Database(tmp_path / "illiquid_0930.db")
    det_ill = AnomalyDetector(db_ill)
    det_ill.process_quotes(
        [
            _quote("510300", "HS300", "leader", 4.000, 15_000_000.0, outer_vol=10000, inner_vol=10000),
            _quote("510230", "SSE180FIN", "secondary", 2.000, 0.0, outer_vol=0.0, inner_vol=0.0),
        ],
        {},
        "tencent",
        now=datetime(2026, 12, 25, 9, 30, 0, tzinfo=SH_TZ),
    )
    det_ill.process_quotes(
        [
            _quote("510300", "HS300", "leader", 4.005, 30_000_000.0, outer_vol=20000, inner_vol=15000),
            _quote("510230", "SSE180FIN", "secondary", 2.002, 500_000.0, outer_vol=200, inner_vol=100),
        ],
        {},
        "tencent",
        now=datetime(2026, 12, 25, 9, 30, 40, tzinfo=SH_TZ),
    )
    assert det_ill.est_flow_partial is False
