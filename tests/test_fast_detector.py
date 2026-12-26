from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.calendar_cn import SH_TZ
from app.db import Database
from app.engine.detector import AnomalyDetector
from app.models import RealtimeQuote
from app.scheduler import SentinelService


def _seed_baseline(
    db: Database,
    codes: list[str],
    *,
    amount_per_min: float = 10_000_000.0,
    start_hhmm: str = "10:00",
    minutes: int = 35,
) -> None:
    base_dt = datetime.strptime(f"2026-12-24 {start_hhmm}", "%Y-%m-%d %H:%M")
    bars = []
    for d in ("2026-12-22", "2026-12-23", "2026-12-24"):
        for i in range(minutes):
            hhmm = (base_dt + timedelta(minutes=i)).strftime("%H:%M")
            for code in codes:
                bars.append((code, d, hhmm, 4.0, 4.0, 4.0, 4.0, 2_500_000.0, amount_per_min))
    db.upsert_minute_bars(bars)


def _q(
    code: str,
    name: str,
    group: str,
    price: float,
    amount: float,
    *,
    pre_close: float = 4.0,
    bench_pct: float = 0.0,
    quote_source: str = "tencent",
) -> RealtimeQuote:
    pct_chg = round((price - pre_close) / pre_close * 100.0, 2) if pre_close > 0 and price > 0 else 0.0
    return RealtimeQuote(
        code=code,
        name=name,
        exchange="SH" if code.startswith("5") else "SZ",
        index_group=group,
        price=price,
        pre_close=pre_close,
        pct_chg=pct_chg,
        amount=amount,
        volume=amount / price if price > 0 else 0.0,
        benchmark_pct=bench_pct,
        rel_premium_pct=round(pct_chg - bench_pct, 3),
        quote_source=quote_source,  # type: ignore[arg-type]
    )


def test_thresholds_backward_compatible_merge_for_legacy_db(tmp_path: Path) -> None:
    """Legacy DB storing only old threshold keys seamlessly inherits all new fast-track defaults."""
    db = Database(tmp_path / "legacy.db")
    db.set_config("thresholds", {"warn_vol_ratio_5m": 3.5, "strong_cooldown_min": 8})

    merged = db.get_thresholds()
    # User custom values preserved
    assert merged["warn_vol_ratio_5m"] == 3.5
    assert merged["strong_cooldown_min"] == 8
    # New fast-track defaults merged automatically
    assert merged["enable_fast_push"] is True
    assert merged["fast_pct_30s_large"] == 0.30
    assert merged["fast_pct_60s_large"] == 0.45
    assert merged["fast_pct_30s_high_beta"] == 0.50
    assert merged["fast_pct_60s_high_beta"] == 0.75
    assert merged["fast_vol_ratio"] == 2.0
    assert merged["fast_min_amount_30s_wan"] == 300.0
    assert merged["fast_min_amount_1m_wan"] == 500.0
    assert merged["fast_resonance_window_sec"] == 60
    assert merged["fast_cooldown_min"] == 4
    assert merged["fast_open_guard_minutes"] == 3
    assert merged["fast_open_guard_multiplier"] == 1.6


def test_fast_tiered_thresholds_floor_amount_and_missing_baseline_fallback(tmp_path: Path) -> None:
    """
    Large-cap (HS300) triggers at +0.35%/24s with 2.2x vol & 400w floor;
    High-beta (STAR50) ignores +0.35% and triggers at +0.55%;
    Vacuum jump below floor amount is filtered;
    Missing baseline falls back at 1.5x slope threshold + floor amount.
    """
    db = Database(tmp_path / "tiered.db")
    # 1m baseline = 450w -> 24s baseline = 180w; 400w in 24s => 2.22x vol_ratio_30s
    _seed_baseline(db, ["510300", "588000", "510050"], amount_per_min=4_500_000.0)
    # Note: 512050 intentionally has NO baseline (0 days)
    det = AnomalyDetector(db)

    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    det.process_quotes(
        [
            _q("510300", "沪深300ETF", "HS300", 4.000, 100_000_000.0),
            _q("588000", "科创50ETF", "STAR50", 1.000, 100_000_000.0),
            _q("510050", "上证50ETF", "SSE50", 3.000, 100_000_000.0),
            _q("512050", "A500ETF", "A500", 1.000, 100_000_000.0),
        ],
        {},
        "tencent",
        now=t0,
    )

    # 24s later (3s polling -> 8 ticks):
    # - 510300 (large): +0.35%, +400w (2.22x) -> TRIGGERS FAST_SINGLE BUY!
    # - 588000 (high-beta): +0.35%, +400w (2.22x) -> below 0.50% -> NO trigger!
    # - 510050 (large): +0.40%, only +150w (< 300w floor) -> vacuum jump filtered!
    # - 512050 (large, NO baseline): -0.50% (>= 0.30*1.5=0.45%), +350w -> TRIGGERS fallback SELL!
    t1 = t0 + timedelta(seconds=24)
    quotes_t1 = [
        _q("510300", "沪深300ETF", "HS300", 4.014, 104_000_000.0),   # +0.35%
        _q("588000", "科创50ETF", "STAR50", 1.0035, 104_000_000.0),  # +0.35%
        _q("510050", "上证50ETF", "SSE50", 3.012, 101_500_000.0),    # +0.40%, 150w
        _q("512050", "A500ETF", "A500", 0.995, 103_500_000.0),       # -0.50%, 350w, no baseline
    ]
    alerts_t1 = det.process_quotes(quotes_t1, {}, "tencent", now=t1)

    q_300 = quotes_t1[0]
    assert q_300.pct_30s == pytest.approx(0.35, abs=0.01)
    assert q_300.amount_30s_wan == pytest.approx(400.0, abs=1.0)
    assert q_300.vol_ratio_30s >= 2.0

    by_code = {a.codes[0]: a for a in alerts_t1 if len(a.codes) == 1}
    assert "510300" in by_code
    assert by_code["510300"].category == "FAST_SINGLE"
    assert by_code["510300"].direction == "BUY"
    assert by_code["510300"].level == "WARN"
    assert by_code["510300"].metrics["signal_track"] == "fast"

    assert "588000" not in by_code
    assert "510050" not in by_code
    assert "512050" in by_code
    assert by_code["512050"].category == "FAST_SINGLE"
    assert by_code["512050"].direction == "SELL"
    assert by_code["512050"].metrics.get("no_baseline") is True

    # 3s later: 588000 reaches +0.55% with 450w -> now high-beta triggers FAST_SINGLE!
    t2 = t1 + timedelta(seconds=3)
    quotes_t2 = [
        _q("588000", "科创50ETF", "STAR50", 1.0055, 104_500_000.0),
    ]
    alerts_t2 = det.process_quotes(quotes_t2, {}, "tencent", now=t2)
    assert len(alerts_t2) == 1
    assert alerts_t2[0].category == "FAST_SINGLE"
    assert alerts_t2[0].codes == ["588000"]
    assert alerts_t2[0].direction == "BUY"


def test_cross_group_fast_resonance_and_extreme_single_strong_upgrade(tmp_path: Path) -> None:
    """3+ ETFs across 2+ groups surging together merge into 1 cross-group FAST_RESONANCE; extreme single slope upgrades to STRONG."""
    db = Database(tmp_path / "cross_and_strong.db")
    _seed_baseline(db, ["510300", "510050", "510500", "159915"], amount_per_min=5_000_000.0)
    det = AnomalyDetector(db)

    t0 = datetime(2026, 12, 25, 10, 20, 0, tzinfo=SH_TZ)
    det.process_quotes(
        [
            _q("510300", "沪深300ETF", "HS300", 4.000, 100_000_000.0),
            _q("510050", "上证50ETF", "SSE50", 3.000, 100_000_000.0),
            _q("510500", "中证500ETF", "CSI500", 6.000, 100_000_000.0),
            _q("159915", "创业板ETF", "CHINEXT", 2.000, 100_000_000.0),
        ],
        {},
        "tencent",
        now=t0,
    )

    # Cross-group: 3 ETFs across HS300/SSE50/CSI500 dive together -> 1 unified FAST_RESONANCE (ALL)
    # Meanwhile 159915 surges +1.00% (2.0x high-beta 0.50% threshold) with 4x volume -> STRONG FAST_SINGLE BUY!
    t1 = t0 + timedelta(seconds=24)
    alerts = det.process_quotes(
        [
            _q("510300", "沪深300ETF", "HS300", 3.984, 106_000_000.0),    # -0.40%
            _q("510050", "上证50ETF", "SSE50", 2.988, 106_000_000.0),     # -0.40%
            _q("510500", "中证500ETF", "CSI500", 5.964, 106_000_000.0),   # -0.60%
            _q("159915", "创业板ETF", "CHINEXT", 2.020, 108_000_000.0),   # +1.00%, 4.0x
        ],
        {},
        "tencent",
        now=t1,
    )
    by_cat = {a.category: a for a in alerts}
    assert set(by_cat.keys()) == {"FAST_RESONANCE", "FAST_SINGLE"}
    res = by_cat["FAST_RESONANCE"]
    assert res.level == "STRONG"
    assert res.direction == "SELL"
    assert res.index_group == "ALL"
    assert set(res.codes) == {"510300", "510050", "510500"}

    strong_single = by_cat["FAST_SINGLE"]
    assert strong_single.level == "STRONG"
    assert strong_single.direction == "BUY"
    assert strong_single.codes == ["159915"]


def test_short_window_direction_overrides_5m_drift_inertia(tmp_path: Path) -> None:
    """Slow -0.45% drift over 4 minutes followed by sudden +0.40% vertical surge in 24s must classify as BUY, not SELL."""
    db = Database(tmp_path / "vturn.db")
    _seed_baseline(db, ["510300"], amount_per_min=5_000_000.0)
    det = AnomalyDetector(db)

    t0 = datetime(2026, 12, 25, 10, 10, 0, tzinfo=SH_TZ)
    # 4 minutes of slow decline from 4.020 down to 4.000 (-0.50%)
    for i in range(0, 240, 15):
        price = round(4.020 - 0.020 * (i / 240.0), 4)
        amt = 100_000_000.0 + i * 50_000.0
        det.process_quotes([_q("510300", "沪深300ETF", "HS300", price, amt)], {}, "tencent", now=t0 + timedelta(seconds=i))

    # Anchor at 4m00s: price = 4.000
    t_anchor = t0 + timedelta(seconds=240)
    amt_anchor = 112_000_000.0
    det.process_quotes([_q("510300", "沪深300ETF", "HS300", 4.000, amt_anchor)], {}, "tencent", now=t_anchor)

    # 24s later: sudden vertical surge to 4.015 (+0.375% in 24s, still BELOW 4.020 from 4m24s ago!)
    t_surge = t_anchor + timedelta(seconds=24)
    q_surge = _q("510300", "沪深300ETF", "HS300", 4.015, amt_anchor + 5_000_000.0, bench_pct=0.10)
    alerts = det.process_quotes([q_surge], {}, "tencent", now=t_surge)

    assert q_surge.pct_30s > 0.30
    assert q_surge.signal_direction == "BUY"
    assert len(alerts) == 1
    assert alerts[0].direction == "BUY"
    assert alerts[0].category == "FAST_SINGLE"


def test_same_round_fast_resonance_aggregates_and_suppresses_singles(tmp_path: Path) -> None:
    """Two HS300 ETFs surging together in the same poll aggregate into 1 STRONG FAST_RESONANCE alert without single spam."""
    db = Database(tmp_path / "fast_res.db")
    _seed_baseline(db, ["510300", "510310"], amount_per_min=5_000_000.0)
    det = AnomalyDetector(db)

    t0 = datetime(2026, 12, 25, 10, 15, 0, tzinfo=SH_TZ)
    det.process_quotes(
        [
            _q("510300", "沪深300ETF华泰", "HS300", 4.000, 100_000_000.0),
            _q("510310", "沪深300ETF易方达", "HS300", 4.000, 80_000_000.0),
        ],
        {},
        "tencent",
        now=t0,
    )

    t1 = t0 + timedelta(seconds=24)
    alerts = det.process_quotes(
        [
            _q("510300", "沪深300ETF华泰", "HS300", 4.016, 106_000_000.0),
            _q("510310", "沪深300ETF易方达", "HS300", 4.015, 86_000_000.0),
        ],
        {},
        "tencent",
        now=t1,
    )

    assert len(alerts) == 1
    al = alerts[0]
    assert al.level == "STRONG"
    assert al.category == "FAST_RESONANCE"
    assert al.direction == "BUY"
    assert al.index_group == "HS300"
    assert set(al.codes) == {"510300", "510310"}
    assert al.metrics["signal_track"] == "fast"
    assert len(al.metrics["items"]) == 2
    assert all("pct_30s" in it and "vol_ratio_30s" in it for it in al.metrics["items"])


def test_direction_isolated_cooldown_allows_immediate_reversal_penetration(tmp_path: Path) -> None:
    """After BUY fast alert, same-direction BUY is cooled down for 4m, but reverse SELL dive 1m later penetrates immediately."""
    db = Database(tmp_path / "rev.db")
    _seed_baseline(db, ["510300"], amount_per_min=5_000_000.0)
    det = AnomalyDetector(db)

    t0 = datetime(2026, 12, 25, 10, 15, 0, tzinfo=SH_TZ)
    det.process_quotes([_q("510300", "300ETF", "HS300", 4.000, 100_000_000.0)], {}, "tencent", now=t0)

    # Surge BUY at t0 + 24s
    t1 = t0 + timedelta(seconds=24)
    a1 = det.process_quotes([_q("510300", "300ETF", "HS300", 4.016, 105_000_000.0)], {}, "tencent", now=t1)
    assert len(a1) == 1
    assert a1[0].direction == "BUY"

    # Continued BUY surge 30s later -> suppressed by same-direction cooldown
    t2 = t1 + timedelta(seconds=30)
    a2 = det.process_quotes([_q("510300", "300ETF", "HS300", 4.032, 111_000_000.0)], {}, "tencent", now=t2)
    assert a2 == []

    # Sudden vertical SELL dive 24s after t2 -> penetrates cooldown immediately!
    t3 = t2 + timedelta(seconds=24)
    a3 = det.process_quotes([_q("510300", "300ETF", "HS300", 4.012, 118_000_000.0)], {}, "tencent", now=t3)
    assert len(a3) == 1
    assert a3[0].category == "FAST_SINGLE"
    assert a3[0].direction == "SELL"


def test_fast_open_guard_3m_and_source_switch_zero_price_safety(tmp_path: Path) -> None:
    """09:30-09:32:59 applies 1.6x fast open guard; Tencent->Sina switch & zero-price ticks never produce fake fast alerts."""
    db = Database(tmp_path / "guard_safe.db")
    _seed_baseline(db, ["510300"], amount_per_min=5_000_000.0, start_hhmm="09:30", minutes=15)
    det = AnomalyDetector(db)

    # 1) Open guard at 09:31:00 -> +0.35% (normal threshold 0.30%, guarded threshold 0.48%) is suppressed
    t0 = datetime(2026, 12, 25, 9, 31, 0, tzinfo=SH_TZ)
    det.process_quotes([_q("510300", "300ETF", "HS300", 4.000, 10_000_000.0)], {}, "tencent", now=t0)
    a_guard = det.process_quotes(
        [_q("510300", "300ETF", "HS300", 4.014, 15_000_000.0)], {}, "tencent", now=t0 + timedelta(seconds=24)
    )
    assert a_guard == []

    # 2) At 09:34:00 (past 3m open guard), source switch Tencent -> Sina with +1% price jump must NOT fire
    t_sw = datetime(2026, 12, 25, 9, 34, 0, tzinfo=SH_TZ)
    det.process_quotes(
        [_q("510300", "300ETF", "HS300", 4.000, 30_000_000.0, quote_source="tencent")],
        {},
        "tencent",
        now=t_sw,
    )
    q_sina = _q("510300", "300ETF", "HS300", 4.050, 50_000_000.0, quote_source="sina")
    a_sw = det.process_quotes([q_sina], {}, "sina", now=t_sw + timedelta(seconds=18))
    assert a_sw == []
    assert q_sina.pct_30s == 0.0

    # 3) Corrupt zero-price quote on Sina -> must NOT produce fake SELL crash
    q_zero = _q("510300", "300ETF", "HS300", 0.0, 55_000_000.0, quote_source="sina")
    a_zero = det.process_quotes([q_zero], {}, "sina", now=t_sw + timedelta(seconds=36))
    assert a_zero == []
    assert q_zero.pct_30s == 0.0


def test_single_alert_packages_compact_ordered_chart_points(tmp_path: Path) -> None:
    """Single alerts bundle 20-30m minute bars + recent 3s ticks into clean ordered chart_points with pre_close & trigger_time."""
    db = Database(tmp_path / "chart_pts.db")
    _seed_baseline(db, ["510300"], amount_per_min=5_000_000.0, start_hhmm="10:00", minutes=40)
    # Seed today's minute bars 10:00..10:25
    today_bars = []
    base = datetime(2026, 12, 25, 10, 0, 0)
    for i in range(26):
        hhmm = (base + timedelta(minutes=i)).strftime("%H:%M")
        p = round(4.000 + i * 0.0002, 4)
        today_bars.append(("510300", "2026-12-25", hhmm, p, p, p, p, 1_000_000.0, 4_000_000.0))
    db.upsert_minute_bars(today_bars)

    det = AnomalyDetector(db)
    t_start = datetime(2026, 12, 25, 10, 26, 0, tzinfo=SH_TZ)
    # Feed 3s ticks for 24s culminating in a straight-line surge
    alerts = []
    for step in range(9):
        ts = t_start + timedelta(seconds=step * 3)
        price = round(4.005 + (0.016 if step >= 6 else 0.0005 * step), 4)
        amt = 100_000_000.0 + step * 750_000.0
        alerts = det.process_quotes(
            [_q("510300", "沪深300ETF", "HS300", price, amt, pre_close=4.000)],
            {},
            "tencent",
            now=ts,
        )
        if alerts:
            break

    assert len(alerts) == 1
    m = alerts[0].metrics
    pts = m["chart_points"]
    assert 10 <= len(pts) <= 45
    assert m["pre_close"] == 4.0
    assert m["trigger_time"] == alerts[0].ts[11:19]
    # Strictly ordered and no zero/None prices
    times = [pt["time"] for pt in pts]
    assert times == sorted(times)
    assert len(times) == len(set(times))
    assert all(isinstance(pt["price"], (int, float)) and pt["price"] > 0 for pt in pts)
    # Includes both historical minute bars and latest high-freq trigger point
    assert any(t.startswith("10:0") or t.startswith("10:1") for t in times)
    assert pts[-1]["price"] == pytest.approx(m["price"], abs=1e-4)


@pytest.mark.asyncio
async def test_scheduler_respects_enable_fast_push_independently(tmp_path: Path) -> None:
    """When enable_fast_push=False, FAST_SINGLE alerts persist to DB but are NOT pushed to Feishu."""
    feishu_calls = 0
    tick_idx = [0]

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal feishu_calls
        if "eastmoney" in request.url.host:
            raise httpx.ConnectError("em down")
        if "qt.gtimg.cn" in request.url.host:
            i = tick_idx[0]
            price = 4.000 if i == 0 else 4.020  # +0.50% jump
            amt_wan = 10000 if i == 0 else 10600  # +600w
            body = (
                f'v_sh510300="1~沪深300ETF~510300~{price:.3f}~4.000~4.000~10000~5000~5000'
                f'~{price:.3f}~100~0~0~0~0~0~0~0~0~{price + 0.001:.3f}~100~0~0~0~0~0~0~0~0'
                f'~~20261225101500~0.000~{(price - 4.0) / 4.0 * 100:.2f}~{price:.3f}~4.000'
                f'~{price:.3f}/10000/{amt_wan * 10000}~10000~{amt_wan}";'
            ).encode("gbk")
            return httpx.Response(200, content=body)
        if "open.feishu.cn" in request.url.host:
            feishu_calls += 1
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200, "data": {}})
        return httpx.Response(404)

    db = Database(tmp_path / "push_switch.db")
    db.set_config(
        "watchlist",
        [{"code": "510300", "name": "300ETF", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5}],
    )
    db.set_config(
        "feishu",
        {"app_id": "cli_a", "app_secret": "sec_a", "receive_id": "ou_a", "receive_id_type": "open_id"},
    )
    th = db.get_thresholds()
    th["enable_fast_push"] = False
    th["enable_warn_push"] = True
    th["enable_strong_push"] = True
    db.set_config("thresholds", th)
    _seed_baseline(db, ["510300"], amount_per_min=5_000_000.0)

    svc = SentinelService(db, transport=httpx.MockTransport(handler))
    svc.backfill_status = "done"

    t0 = datetime(2026, 12, 25, 10, 15, 0, tzinfo=SH_TZ)
    tick_idx[0] = 0
    await svc.poll_once(now=t0)
    tick_idx[0] = 1
    await svc.poll_once(now=t0 + timedelta(seconds=24))

    alerts = db.get_alerts(trade_date="2026-12-25")
    fast_alerts = [a for a in alerts if a["category"] == "FAST_SINGLE"]
    assert len(fast_alerts) == 1
    assert fast_alerts[0]["pushed"] is False
    assert feishu_calls == 0
    await svc.stop()


def test_cross_group_fast_resonance_does_not_leak_duplicate_same_group_3s_later(tmp_path: Path) -> None:
    """Regression: Cross-group FAST_RESONANCE containing 2 HS300 + 1 SSE50 must not fire a duplicate HS300 FAST_RESONANCE on the next 3s poll."""
    db = Database(tmp_path / "no_dup_group.db")
    _seed_baseline(db, ["510300", "510310", "510050"], amount_per_min=5_000_000.0)
    det = AnomalyDetector(db)

    t0 = datetime(2026, 12, 25, 10, 20, 0, tzinfo=SH_TZ)
    det.process_quotes(
        [
            _q("510300", "300华泰", "HS300", 4.000, 100_000_000.0),
            _q("510310", "300易方达", "HS300", 4.000, 100_000_000.0),
            _q("510050", "50ETF", "SSE50", 3.000, 100_000_000.0),
        ],
        {},
        "tencent",
        now=t0,
    )

    t1 = t0 + timedelta(seconds=24)
    a1 = det.process_quotes(
        [
            _q("510300", "300华泰", "HS300", 4.016, 106_000_000.0),
            _q("510310", "300易方达", "HS300", 4.016, 106_000_000.0),
            _q("510050", "50ETF", "SSE50", 3.012, 106_000_000.0),
        ],
        {},
        "tencent",
        now=t1,
    )
    assert len(a1) == 1
    assert a1[0].category == "FAST_RESONANCE"
    assert a1[0].index_group == "ALL"

    # Next 3s poll still within 60s window -> must NOT emit duplicate HS300 group resonance!
    t2 = t1 + timedelta(seconds=3)
    a2 = det.process_quotes(
        [
            _q("510300", "300华泰", "HS300", 4.017, 107_000_000.0),
            _q("510310", "300易方达", "HS300", 4.017, 107_000_000.0),
            _q("510050", "50ETF", "SSE50", 3.013, 107_000_000.0),
        ],
        {},
        "tencent",
        now=t2,
    )
    assert a2 == []


def test_opposite_sign_60s_does_not_inflate_slope_and_mutual_cooldown_dedups_tracks(tmp_path: Path) -> None:
    """
    1) A -1.2% drop followed by a mild +0.35% 30s bounce (pct_60s still negative) must stay WARN, not falsely upgrade to STRONG;
    2) Same-direction FAST_SINGLE refreshes SINGLE WARN cooldown so a volume WARN 10s later does not double-notify;
    3) Track B volume signal with modest +0.25% 30s move overrides prior 5m drift via short-window direction classifier.
    """
    db = Database(tmp_path / "slope_mutual.db")
    _seed_baseline(db, ["510300", "510050"], amount_per_min=5_000_000.0)
    det = AnomalyDetector(db)

    t0 = datetime(2026, 12, 25, 10, 15, 0, tzinfo=SH_TZ)
    # 510300 starts at 4.050, drops to 4.000 at t0+36s (-1.23%), then mild bounce to 4.014 at t0+60s (+0.35% 30s, -0.89% 60s)
    det.process_quotes([_q("510300", "300ETF", "HS300", 4.050, 100_000_000.0)], {}, "tencent", now=t0)
    det.process_quotes(
        [_q("510300", "300ETF", "HS300", 4.000, 102_000_000.0)], {}, "tencent", now=t0 + timedelta(seconds=36)
    )
    # Bounce with 4x 30s volume (+800w in 24s vs 200w base) -> if opposite-sign pct_60s inflated slope_ratio to 1.97, it would falsely become STRONG
    a_bounce = det.process_quotes(
        [_q("510300", "300ETF", "HS300", 4.014, 110_000_000.0)], {}, "tencent", now=t0 + timedelta(seconds=60)
    )
    assert len(a_bounce) == 1
    assert a_bounce[0].category == "FAST_SINGLE"
    assert a_bounce[0].direction == "BUY"
    assert a_bounce[0].level == "WARN"
    assert a_bounce[0].metrics["slope_ratio"] < 1.5

    # 10s later: 510300 hits volume WARN threshold (1m >= 2500w & >= 4.5x) in same BUY direction -> suppressed by mutual cooldown!
    a_vol_dup = det.process_quotes(
        [_q("510300", "300ETF", "HS300", 4.015, 130_000_000.0)], {}, "tencent", now=t0 + timedelta(seconds=70)
    )
    assert a_vol_dup == []

    # Track B short-window direction override without fast trigger:
    # 510050 drifts -0.4% over 4m, then rises +0.26% in 24s (below 0.30% fast threshold) with 1m 5x volume -> Track B SINGLE BUY
    t_b0 = datetime(2026, 12, 25, 10, 20, 0, tzinfo=SH_TZ)
    det.process_quotes([_q("510050", "50ETF", "SSE50", 3.012, 100_000_000.0, pre_close=3.0)], {}, "tencent", now=t_b0)
    det.process_quotes(
        [_q("510050", "50ETF", "SSE50", 3.000, 105_000_000.0, pre_close=3.0)],
        {},
        "tencent",
        now=t_b0 + timedelta(seconds=240),
    )
    a_track_b = det.process_quotes(
        [_q("510050", "50ETF", "SSE50", 3.008, 132_000_000.0, pre_close=3.0)],
        {},
        "tencent",
        now=t_b0 + timedelta(seconds=264),
    )
    assert len(a_track_b) == 1
    assert a_track_b[0].category == "SINGLE"
    assert a_track_b[0].direction == "BUY"

