from __future__ import annotations

import json
from datetime import datetime

import httpx
import pytest

from app.calendar_cn import SH_TZ
from app.db import Database
from app.fetchers._sources import reset_eastmoney_cooldown
from app.fetchers.history import backfill_minute_baselines, fetch_5day_minute_bars
from app.models import WatchlistItem
from app.scheduler import SentinelService

ETF_300 = WatchlistItem(
    code="510300",
    name="沪深300ETF华泰柏瑞",
    exchange="SH",
    index_group="HS300",
    enabled=True,
    weight=1.5,
)


def _build_tencent_5day_payload(market_code: str, dates: list[str], base_amt_per_min: float = 10_000_000.0) -> dict:
    """Build realistic Tencent ifzq day/query JSON with 242 trading bars + after-hours 1501..1530."""
    day_nodes = []
    # Tencent returns newest date first
    for d in reversed(dates):
        lines: list[str] = []
        cum_lots = 0.0
        cum_amt = 0.0
        # 09:30 opening call auction
        cum_lots += 25000.0
        cum_amt += base_amt_per_min
        lines.append(f"0930 4.000 {int(cum_lots)} {cum_amt:.2f}")
        # 09:31 .. 11:30 (120 bars)
        for minute_idx in range(1, 121):
            hh = 9 + (30 + minute_idx) // 60
            mm = (30 + minute_idx) % 60
            cum_lots += 25000.0
            cum_amt += base_amt_per_min
            lines.append(f"{hh:02d}{mm:02d} 4.000 {int(cum_lots)} {cum_amt:.2f}")
        # 13:00 unchanged cumulative marker
        lines.append(f"1300 4.000 {int(cum_lots)} {cum_amt:.2f}")
        # 13:01 .. 15:00 (120 bars, with 15:00 containing closing auction jump)
        for minute_idx in range(1, 121):
            hh = 13 + minute_idx // 60
            mm = minute_idx % 60
            step_mult = 3.0 if (hh == 15 and mm == 0) else 1.0
            cum_lots += 25000.0 * step_mult
            cum_amt += base_amt_per_min * step_mult
            lines.append(f"{hh:02d}{mm:02d} 4.005 {int(cum_lots)} {cum_amt:.2f}")
        # After-hours fixed-price bars 1501..1530 (must be filtered out)
        for ah in range(1, 31):
            cum_lots += 100.0
            cum_amt += 400_500.0
            lines.append(f"15{ah:02d} 4.005 {int(cum_lots)} {cum_amt:.2f}")
        day_nodes.append({"date": d.replace("-", ""), "prec": "4.000", "data": lines})

    return {"code": 0, "msg": "", "data": {market_code: {"data": day_nodes}}}


@pytest.fixture(autouse=True)
def _reset_em_state() -> None:
    reset_eastmoney_cooldown()


@pytest.mark.asyncio
async def test_tencent_5day_day_query_is_primary_filters_after_hours_and_refreshes_baseline_cache(
    tmp_path,
) -> None:
    """Seam 1: Tencent day/query is primary (zero EM calls), yields 5x242 bars, overwrites self-recorded bars, and close job invalidates detector cache."""
    em_called = False
    day_query_params: list[str] = []
    dates_5d = ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25"]
    tx_5d_payload = _build_tencent_5day_payload("sh510300", dates_5d, base_amt_per_min=10_000_000.0)
    tx_qt_line = (
        'v_sh510300="1~沪深300ETF华泰柏瑞~510300~4.005~4.000~4.000~100000~60000~40000'
        '~4.005~100~0~0~0~0~0~0~0~0~4.006~100~0~0~0~0~0~0~0~0~~20261225150000~0.005~0.13'
        '~4.010~3.995~4.005/100000/400500000~100000~40050";'
    )
    tx_day_kline = {
        "code": 0,
        "data": {
            "sh000300": {"day": [["2026-12-25", "4000.0", "4010.0", "4020.0", "3990.0", "100000"]]}
        },
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal em_called
        if "eastmoney" in request.url.host:
            em_called = True
            return httpx.Response(503)
        if "app/day/query" in str(request.url):
            day_query_params.append(request.url.params.get("code", ""))
            return httpx.Response(200, content=json.dumps(tx_5d_payload).encode("utf-8"))
        if "qt.gtimg.cn" in request.url.host:
            return httpx.Response(200, content=tx_qt_line.encode("gbk"))
        if "fqkline/get" in str(request.url):
            return httpx.Response(200, content=json.dumps(tx_day_kline).encode("utf-8"))
        if "open.feishu.cn" in request.url.host:
            return httpx.Response(200, json={"code": 0, "data": {}})
        return httpx.Response(404)

    db = Database(tmp_path / "five_day.db")
    db.set_config("watchlist", [ETF_300.model_dump()])
    # Seed a stale/partial self-recorded bar for 2026-12-25 15:00 that must be overwritten
    db.upsert_minute_bars([("510300", "2026-12-25", "15:00", 4.0, 4.0, 4.0, 4.0, 100.0, 400.0)])

    svc = SentinelService(db, transport=httpx.MockTransport(handler))
    # Pre-warm detector baseline cache via public process_quotes when DB only has 1 seeded bar (1 day)
    from app.models import RealtimeQuote

    warm_q = RealtimeQuote(
        code="510300", name="300ETF", exchange="SH", index_group="HS300", price=4.0, amount=100_000_000.0
    )
    svc.detector.process_quotes(
        [warm_q], {}, "tencent", now=datetime(2026, 12, 28, 10, 0, 0, tzinfo=SH_TZ), record_minute_bars=False, evaluate_alerts=False
    )
    assert warm_q.baseline_days_count == 1

    # Direct fetch verification
    rows = await fetch_5day_minute_bars(svc.get_http_client(), ETF_300, ndays=5)
    assert em_called is False, "Tencent 5-day day/query must be primary without calling Eastmoney"
    assert day_query_params == ["sh510300"]
    assert len(rows) == 5 * 242
    assert all(r.hhmm <= "15:00" for r in rows)
    by_day = {}
    for r in rows:
        by_day.setdefault(r.trade_date, []).append(r)
    assert sorted(by_day.keys()) == dates_5d
    for d in dates_5d:
        assert len(by_day[d]) == 242
        assert by_day[d][0].hhmm == "09:30"
        assert by_day[d][0].amount == pytest.approx(10_000_000.0)
        assert by_day[d][0].volume == pytest.approx(25_000.0 * 100.0)
        assert by_day[d][-1].hhmm == "15:00"
        assert by_day[d][-1].amount == pytest.approx(30_000_000.0)

    # 15:10 close report must backfill, overwrite self-recorded 15:00 bar, AND invalidate detector cache
    await svc.job_close_report(force=True)
    bars_today = db.get_intraday_bars("510300", "2026-12-25")
    assert len(bars_today) == 242
    assert bars_today[-1]["hhmm"] == "15:00"
    assert bars_today[-1]["amount"] == pytest.approx(30_000_000.0)

    # Detector cache was invalidated so next public process_quotes on 2026-12-28 sees all 5 backfilled days
    after_q = RealtimeQuote(
        code="510300", name="300ETF", exchange="SH", index_group="HS300", price=4.0, amount=100_000_000.0
    )
    svc.detector.process_quotes(
        [after_q], {}, "tencent", now=datetime(2026, 12, 28, 10, 0, 0, tzinfo=SH_TZ), record_minute_bars=False, evaluate_alerts=False
    )
    assert after_q.baseline_days_count == 5
    await svc.stop()


def _make_tx_qt_response(price: float, vol_lots: int, amt_yuan: float, ts_compact: str) -> httpx.Response:
    line = (
        f'v_sh510300="1~沪深300ETF华泰柏瑞~510300~{price:.3f}~4.000~4.000~{vol_lots}~{vol_lots // 2}~{vol_lots // 2}'
        f'~{price:.3f}~100~0~0~0~0~0~0~0~0~{price + 0.001:.3f}~100~0~0~0~0~0~0~0~0~~{ts_compact}~0.000~0.00'
        f'~{price:.3f}~{price:.3f}~{price:.3f}/{vol_lots}/{amt_yuan:.2f}~{vol_lots}~{amt_yuan / 10000:.2f}";'
    )
    return httpx.Response(200, content=line.encode("gbk"))


@pytest.mark.asyncio
async def test_intraday_minute_endpoint_labels_and_tail_flushing_via_poll_once(tmp_path) -> None:
    """Seam 2: Deterministic clock drives poll_once through 09:25..09:31, 11:29..11:30:05, 12:59..13:01, and 14:59..15:00:05."""
    # Sequence of (now_dt, price, vol_lots, amt_yuan)
    ticks = [
        # Opening call auction at 09:25:05 -> must map to 09:30 and preserve full 15M opening turnover
        (datetime(2026, 12, 25, 9, 25, 5, tzinfo=SH_TZ), 4.000, 37500, 15_000_000.0),
        # Still 09:30 at exact 09:30:00
        (datetime(2026, 12, 25, 9, 30, 0, tzinfo=SH_TZ), 4.002, 37500, 15_000_000.0),
        # 09:30:10 -> enters 09:31, flushes 09:30 (15M)
        (datetime(2026, 12, 25, 9, 30, 10, tzinfo=SH_TZ), 4.005, 45000, 18_000_000.0),
        # 09:31:00 -> still 09:31
        (datetime(2026, 12, 25, 9, 31, 0, tzinfo=SH_TZ), 4.010, 62500, 25_000_000.0),
        # 09:31:05 -> enters 09:32, flushes 09:31 (10M)
        (datetime(2026, 12, 25, 9, 31, 5, tzinfo=SH_TZ), 4.012, 67500, 27_000_000.0),
        # Jump to midday close 11:29:50 -> enters 11:30 (flushes 09:32)
        (datetime(2026, 12, 25, 11, 29, 50, tzinfo=SH_TZ), 4.020, 500000, 200_000_000.0),
        # 11:30:05 midday tail -> captures final 11:30 trades (+8M) and IMMEDIATELY flushes 11:30 to SQLite, NO alert
        (datetime(2026, 12, 25, 11, 30, 5, tzinfo=SH_TZ), 4.022, 520000, 208_000_000.0),
        # 12:59:30 afternoon pre-open -> 13:00 (unchanged cum amount)
        (datetime(2026, 12, 25, 12, 59, 30, tzinfo=SH_TZ), 4.022, 520000, 208_000_000.0),
        # 13:00:05 -> 13:01
        (datetime(2026, 12, 25, 13, 0, 5, tzinfo=SH_TZ), 4.025, 535000, 214_000_000.0),
        # 14:59:50 -> 15:00 (before closing auction settles)
        (datetime(2026, 12, 25, 14, 59, 50, tzinfo=SH_TZ), 4.030, 900000, 360_000_000.0),
        # 15:00:05 closing tail -> closing call auction settles (+400M huge jump!), flushes 15:00 immediately, NO alert!
        (datetime(2026, 12, 25, 15, 0, 5, tzinfo=SH_TZ), 4.050, 1900000, 760_000_000.0),
    ]
    current_tick = [ticks[0]]

    async def handler(request: httpx.Request) -> httpx.Response:
        if "eastmoney" in request.url.host:
            return httpx.Response(503)
        if "qt.gtimg.cn" in request.url.host:
            dt, p, vl, amt = current_tick[0]
            return _make_tx_qt_response(p, vl, amt, dt.strftime("%Y%m%d%H%M%S"))
        return httpx.Response(404)

    db = Database(tmp_path / "endpoint.db")
    db.set_config("watchlist", [ETF_300.model_dump()])
    # Seed baseline so that if alerts were erroneously evaluated at 15:00:05, +400M would definitely fire
    db.upsert_minute_bars(
        [("510300", d, "15:00", 4.0, 4.0, 4.0, 4.0, 2500000, 10_000_000.0) for d in ("2026-12-22", "2026-12-23", "2026-12-24")]
    )
    svc = SentinelService(db, transport=httpx.MockTransport(handler))

    # Run ticks up through 11:30:05 first
    for tick in ticks[:7]:
        current_tick[0] = tick
        await svc.poll_once(now=tick[0])

    # Immediately after 11:30:05 (before afternoon starts), 09:30, 09:31, and 11:30 must ALREADY be flushed in SQLite
    midday_bars = {b["hhmm"]: b for b in db.get_intraday_bars("510300", "2026-12-25")}
    assert "09:30" in midday_bars
    assert midday_bars["09:30"]["amount"] == pytest.approx(15_000_000.0)
    assert "09:31" in midday_bars
    assert midday_bars["09:31"]["amount"] == pytest.approx(10_000_000.0)
    assert "11:30" in midday_bars
    # 11:30 captured turnover from end of 09:32 (27M) through 11:30:05 settled quote (208M)
    assert midday_bars["11:30"]["amount"] == pytest.approx(208_000_000.0 - 27_000_000.0)

    # 11:31:30 late midday tail window (11:30:01..11:31:59) is also accepted by poll_once
    late_midday = (datetime(2026, 12, 25, 11, 31, 30, tzinfo=SH_TZ), 4.022, 520000, 208_000_000.0)
    current_tick[0] = late_midday
    await svc.poll_once(now=late_midday[0])

    # Run afternoon ticks through 15:00:05 closing auction tail
    for tick in ticks[7:]:
        current_tick[0] = tick
        await svc.poll_once(now=tick[0])

    close_bars = {b["hhmm"]: b for b in db.get_intraday_bars("510300", "2026-12-25")}
    assert "15:00" in close_bars
    # 15:00 includes the 14:59:50..15:00:05 closing call auction jump (from 214M at 13:01 to 760M)
    assert close_bars["15:00"]["amount"] == pytest.approx(760_000_000.0 - 214_000_000.0)
    assert close_bars["15:00"]["close_price"] == pytest.approx(4.050)

    # Tail polls (11:30:05 & 15:00:05) must NOT trigger continuous-trading WARN/STRONG alerts
    trading_alerts = [
        a for a in db.get_alerts(trade_date="2026-12-25") if a["level"] in ("WARN", "STRONG")
    ]
    assert trading_alerts == []
    await svc.stop()


@pytest.mark.asyncio
async def test_close_backfill_clears_unflushed_1500_acc_so_intraday_api_serves_official_bar(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: Even if 15:00 tail poll was missed, 15:10 close backfill clears stale acc so /api/intraday serves official Tencent 15:00 bar."""
    from fastapi.testclient import TestClient

    import app.main as main_module
    from app.models import RealtimeQuote

    dates_5d = ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25"]
    tx_5d_payload = _build_tencent_5day_payload("sh510300", dates_5d, base_amt_per_min=10_000_000.0)
    tx_day_kline = {
        "code": 0,
        "data": {"sh000300": {"day": [["2026-12-25", "4000.0", "4010.0", "4020.0", "3990.0", "100000"]]}},
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        if "app/day/query" in str(request.url):
            return httpx.Response(200, content=json.dumps(tx_5d_payload).encode("utf-8"))
        if "qt.gtimg.cn" in request.url.host:
            return _make_tx_qt_response(4.005, 100000, 400_500_000.0, "20261225150000")
        if "fqkline/get" in str(request.url):
            return httpx.Response(200, content=json.dumps(tx_day_kline).encode("utf-8"))
        return httpx.Response(503)

    test_db = Database(tmp_path / "unflushed_close.db")
    test_db.set_config("watchlist", [ETF_300.model_dump()])
    svc = SentinelService(test_db, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "service", svc)

    # Simulate an un-flushed 14:59:50 tick (bar_amt == 0 in 15:00 accumulator) with missed 15:00:01..15:02 tail
    svc.detector.process_quotes(
        [RealtimeQuote(code="510300", name="300ETF", exchange="SH", index_group="HS300", price=4.001, amount=400_000_000.0)],
        {},
        "tencent",
        now=datetime(2026, 12, 25, 14, 59, 50, tzinfo=SH_TZ),
        record_minute_bars=True,
        evaluate_alerts=False,
    )

    # 15:10 close job runs official 5-day backfill (15:00 bar = 30M = 3000.0 wan)
    await svc.job_close_report(force=True)

    client = TestClient(main_module.app)
    resp = client.get("/api/intraday/510300?trade_date=2026-12-25")
    assert resp.status_code == 200
    bars = resp.json()["bars"]
    assert bars[-1]["hhmm"] == "15:00"
    assert bars[-1]["amount_wan"] == pytest.approx(3000.0)
    await svc.stop()


def test_detector_baseline_lookup_aligns_to_endpoint_and_skips_lunch_break(tmp_path) -> None:
    """Seam 2: Baseline 1m/5m lookup uses endpoint label (no 1-min lag) and skips 11:31..13:00 lunch break."""
    from app.engine.detector import AnomalyDetector
    from app.models import RealtimeQuote

    db = Database(tmp_path / "align.db")
    # Distinct baselines: 09:30 auction = 100M, 09:31 first continuous min = 10M
    # Around lunch: 11:28, 11:29, 11:30, 13:01, 13:02 = 10M each; 13:00 = 0M (Tencent marker); other mins = 50M
    seed_rows = []
    for d in ("2026-12-22", "2026-12-23", "2026-12-24"):
        seed_rows.append(("510300", d, "09:30", 4.0, 4.0, 4.0, 4.0, 25_000_000, 100_000_000.0))
        seed_rows.append(("510300", d, "09:31", 4.0, 4.0, 4.0, 4.0, 2_500_000, 10_000_000.0))
        seed_rows.append(("510300", d, "10:00", 4.0, 4.0, 4.0, 4.0, 12_500_000, 50_000_000.0))
        for hhmm in ("11:28", "11:29", "11:30", "13:01", "13:02"):
            seed_rows.append(("510300", d, hhmm, 4.0, 4.0, 4.0, 4.0, 2_500_000, 10_000_000.0))
        seed_rows.append(("510300", d, "13:00", 4.0, 4.0, 4.0, 4.0, 0.0, 0.0))
    db.upsert_minute_bars(seed_rows)

    det = AnomalyDetector(db)

    # 1) At 09:30:30 (30s into 09:31 bar): 20M turnover in 30s vs 09:31 baseline (10M * 30/60 = 5M) => 4.0x
    t0 = datetime(2026, 12, 25, 9, 30, 0, tzinfo=SH_TZ)
    t1 = datetime(2026, 12, 25, 9, 30, 30, tzinfo=SH_TZ)
    det.process_quotes(
        [RealtimeQuote(code="510300", name="300ETF", exchange="SH", index_group="HS300", price=4.0, amount=100_000_000.0)],
        {},
        "tencent",
        now=t0,
    )
    q1 = RealtimeQuote(code="510300", name="300ETF", exchange="SH", index_group="HS300", price=4.01, amount=120_000_000.0)
    det.process_quotes([q1], {}, "tencent", now=t1)
    assert q1.vol_ratio_1m == pytest.approx(4.0, abs=0.05)

    # 2) Across lunch break at 13:02:00 (ref tick at 13:00:00 -> 120s elapsed, 20M turnover):
    # 5m baseline backtracking from 13:02 = [13:02, 13:01, 11:30, 11:29, 11:28] = 50M (skips 13:00=0 & lunch!)
    # eff_base_5m = 50M * (120 / 300) = 20M -> vol_ratio_5m == 1.0x
    det2 = AnomalyDetector(db)
    ta0 = datetime(2026, 12, 25, 13, 0, 0, tzinfo=SH_TZ)
    ta1 = datetime(2026, 12, 25, 13, 2, 0, tzinfo=SH_TZ)
    det2.process_quotes(
        [RealtimeQuote(code="510300", name="300ETF", exchange="SH", index_group="HS300", price=4.0, amount=500_000_000.0)],
        {},
        "tencent",
        now=ta0,
    )
    qa1 = RealtimeQuote(code="510300", name="300ETF", exchange="SH", index_group="HS300", price=4.01, amount=520_000_000.0)
    det2.process_quotes([qa1], {}, "tencent", now=ta1)
    assert qa1.vol_ratio_5m == pytest.approx(1.0, abs=0.05)


def test_live_api_exposes_per_etf_baseline_days_count(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Seam 1: /api/live outputs accurate per-ETF baseline_days_count (0, 2, 5) from SQLite."""
    from fastapi.testclient import TestClient

    import app.main as main_module

    test_db = Database(tmp_path / "days_count.db")
    test_db.set_config(
        "watchlist",
        [
            {"code": "510300", "name": "300ETF华泰", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5},
            {"code": "510310", "name": "300ETF易方达", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.2},
            {"code": "159919", "name": "300ETF嘉实", "exchange": "SZ", "index_group": "HS300", "enabled": True, "weight": 1.0},
        ],
    )
    # 510300: 0 days; 510310: 2 days; 159919: 5 days (all strictly before 2026-12-25)
    bars = []
    for d in ("2026-12-23", "2026-12-24"):
        bars.append(("510310", d, "10:00", 4.0, 4.0, 4.0, 4.0, 1_000_000, 4_000_000.0))
    for d in ("2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"):
        bars.append(("159919", d, "10:00", 4.0, 4.0, 4.0, 4.0, 1_000_000, 4_000_000.0))
    test_db.upsert_minute_bars(bars)

    tx_body = "\n".join(
        [
            'v_sh510300="1~300ETF华泰~510300~4.000~4.000~4.000~10000~5000~5000~4.000~10~0~0~0~0~0~0~0~0~4.001~10~0~0~0~0~0~0~0~0~~20261225100000~0.000~0.00~4.000~4.000~4.000/10000/4000000~10000~400";',
            'v_sh510310="1~300ETF易方达~510310~4.000~4.000~4.000~10000~5000~5000~4.000~10~0~0~0~0~0~0~0~0~4.001~10~0~0~0~0~0~0~0~0~~20261225100000~0.000~0.00~4.000~4.000~4.000/10000/4000000~10000~400";',
            'v_sz159919="1~300ETF嘉实~159919~4.000~4.000~4.000~10000~5000~5000~4.000~10~0~0~0~0~0~0~0~0~4.001~10~0~0~0~0~0~0~0~0~~20261225100000~0.000~0.00~4.000~4.000~4.000/10000/4000000~10000~400";',
        ]
    ).encode("gbk")

    async def handler(request: httpx.Request) -> httpx.Response:
        if "qt.gtimg.cn" in request.url.host:
            return httpx.Response(200, content=tx_body)
        return httpx.Response(503)

    svc = SentinelService(test_db, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "service", svc)
    monkeypatch.setattr("app.scheduler.now_cn", lambda: datetime(2026, 12, 25, 10, 0, 0, tzinfo=SH_TZ))

    client = TestClient(main_module.app)
    resp = client.get("/api/live?refresh=true")
    assert resp.status_code == 200
    quotes_by_code = {q["code"]: q for q in resp.json()["quotes"]}
    assert quotes_by_code["510300"]["baseline_days_count"] == 0
    assert quotes_by_code["510310"]["baseline_days_count"] == 2
    assert quotes_by_code["159919"]["baseline_days_count"] == 5


