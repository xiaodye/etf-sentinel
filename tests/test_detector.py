from __future__ import annotations

from datetime import datetime, timedelta

from app.calendar_cn import SH_TZ
from app.db import Database
from app.engine.detector import AnomalyDetector
from app.models import RealtimeQuote


def _make_quote(
    code: str,
    name: str,
    group: str,
    price: float,
    amount: float,
    pct_chg: float,
    bench_pct: float = 0.0,
    main_inflow: float = 0.0,
    outer_vol: float = 0.0,
    inner_vol: float = 0.0,
    bid5: float = 1000.0,
    ask5: float = 1000.0,
) -> RealtimeQuote:
    return RealtimeQuote(
        code=code,
        name=name,
        exchange="SH" if code.startswith("5") else "SZ",
        index_group=group,
        price=price,
        pct_chg=pct_chg,
        amount=amount,
        main_net_inflow=main_inflow,
        outer_vol=outer_vol,
        inner_vol=inner_vol,
        bid5_amount_wan=bid5,
        ask5_amount_wan=ask5,
        benchmark_pct=bench_pct,
        rel_premium_pct=round(pct_chg - bench_pct, 3),
    )


def test_same_index_group_resonance_buy(tmp_path):
    db = Database(tmp_path / "test.db")
    # 写入过去 3 天的 14:30~14:35 基线：每分钟 2000 万元 -> 5 分钟基线 1 亿元
    bars = []
    for d in ("2026-11-24", "2026-11-25", "2026-11-26"):
        for mm in ("14:30", "14:31", "14:32", "14:33", "14:34", "14:35"):
            for code in ("510300", "510310"):
                bars.append((code, d, mm, 4.0, 4.0, 4.0, 4.0, 5000000, 20_000_000.0))
    db.upsert_minute_bars(bars)

    detector = AnomalyDetector(db)
    t0 = datetime(2026, 11, 27, 14, 30, 0, tzinfo=SH_TZ)
    t1 = t0 + timedelta(minutes=5)

    # 基准快照
    q0 = [
        _make_quote("510300", "沪深300ETF华泰柏瑞", "HS300", 4.000, 1_000_000_000, 0.0, 0.0, 0.0, 10000, 10000),
        _make_quote("510310", "沪深300ETF易方达", "HS300", 4.000, 500_000_000, 0.0, 0.0, 0.0, 10000, 10000),
    ]
    alerts0 = detector.process_quotes(q0, {}, "test", now=t0)
    assert alerts0 == []

    # 5 分钟后两只沪深300 ETF 同步放量 4 倍（成交 4 亿 vs 基线 1 亿），且拉出正溢价 + 主力净流入
    q1 = [
        _make_quote(
            "510300", "沪深300ETF华泰柏瑞", "HS300", 4.020, 1_400_000_000, 0.50, 0.20, 80_000_000, 40000, 15000, 5000, 1000
        ),
        _make_quote(
            "510310", "沪深300ETF易方达", "HS300", 4.018, 900_000_000, 0.45, 0.20, 60_000_000, 35000, 15000, 4000, 1000
        ),
    ]
    alerts1 = detector.process_quotes(q1, {}, "test", now=t1)
    assert len(alerts1) == 1
    assert alerts1[0].level == "STRONG"
    assert alerts1[0].category == "GROUP_RESONANCE"
    assert alerts1[0].direction == "BUY"
    assert set(alerts1[0].codes) == {"510300", "510310"}

    # 冷却期内不再重复刷屏
    alerts2 = detector.process_quotes(q1, {}, "test", now=t1 + timedelta(seconds=30))
    assert alerts2 == []


def test_open_guard_suppresses_early_noise(tmp_path):
    db = Database(tmp_path / "test_open.db")
    bars = []
    for d in ("2026-11-24", "2026-11-25"):
        for mm in ("09:30", "09:31", "09:32"):
            bars.append(("510300", d, mm, 4.0, 4.0, 4.0, 4.0, 5000000, 20_000_000.0))
    db.upsert_minute_bars(bars)

    detector = AnomalyDetector(db)
    t0 = datetime(2026, 11, 27, 9, 30, 0, tzinfo=SH_TZ)
    t1 = datetime(2026, 11, 27, 9, 31, 0, tzinfo=SH_TZ)

    detector.process_quotes(
        [_make_quote("510300", "300ETF", "HS300", 4.0, 10_000_000, 0.0)], {}, "test", now=t0
    )
    # 09:31 成交 1 亿（5x 基线），平时 > 4.5x 会触发 1m 异动，但开盘降敏 1.8x 后门槛是 8.1x，应被过滤
    alerts = detector.process_quotes(
        [_make_quote("510300", "300ETF", "HS300", 4.01, 110_000_000, 0.25)], {}, "test", now=t1
    )
    assert alerts == []


def test_share_delta_recalculation(tmp_path):
    db = Database(tmp_path / "test_shares.db")
    db.upsert_daily_shares(
        [
            {
                "trade_date": "2026-11-26",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5600000.0,
                "share_change_wan": 0.0,
                "close_price": 4.0,
                "pct_chg": 0.5,
                "turnover_yi": 60.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-11-27",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5760000.0,
                "share_change_wan": 0.0,
                "close_price": 4.1,
                "pct_chg": 2.5,
                "turnover_yi": 120.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
        ]
    )
    rows = db.get_shares_for_date("2026-11-27")
    assert len(rows) == 1
    # +160000 万份 * 4.1 / 10000 = +65.6 亿
    assert rows[0]["share_change_wan"] == 160000.0
    assert rows[0]["est_net_flow_yi"] == 65.6


def test_kline_ma_computation():
    from app.fetchers.klines import compute_ma_series

    bars = [{"close": float(i)} for i in range(1, 11)]
    compute_ma_series(bars, windows=(5, 10))
    assert bars[3]["ma5"] is None
    assert bars[4]["ma5"] == 3.0  # (1+2+3+4+5)/5
    assert bars[9]["ma5"] == 8.0  # (6+7+8+9+10)/5
    assert bars[9]["ma10"] == 5.5


def test_parse_tencent_qfqday_with_prec_and_dividend_row():
    from app.fetchers.klines import _parse_tencent_kline_rows, compute_ma_series

    rows = [
        ["2026-11-26", "4.000", "4.040", "4.060", "3.990", "1000000.0", {"fh": "0.05"}],
        ["2026-11-27", "4.040", "4.121", "4.140", "4.030", "2000000.0"],
        ["2026-11-30", "4.121", "4.162", "4.180", "4.100", "1500000.0"],
        ["2026-12-01", "4.160", "4.200", "4.220", "4.150", "1800000.0"],
        ["2026-12-02", "4.200", "4.240", "4.250", "4.190", "1600000.0"],
    ]
    bars = _parse_tencent_kline_rows(rows, prec=4.000)
    assert len(bars) == 5
    assert bars[0]["time"] == "2026-11-26"
    assert bars[0]["pct_chg"] == 1.0  # (4.040 - 4.000) / 4.000 * 100
    assert bars[1]["pct_chg"] == 2.0  # round((4.121 - 4.040) / 4.040 * 100, 2)
    assert bars[0]["amount_wan"] > 0
    assert bars[0]["amount_yi"] > 0
    compute_ma_series(bars)
    assert bars[3]["ma5"] is None
    assert bars[4]["ma5"] is not None


def test_parse_tencent_m5_and_sina_kline_rows():
    from app.fetchers.klines import _parse_sina_kline_rows, _parse_tencent_kline_rows

    m5_rows = [
        ["202612011440", "4.150", "4.160", "4.165", "4.148", "100000.0", {}, "2.5"],
        ["202612011445", "4.160", "4.180", "4.185", "4.158", "120000.0", {}, "3.0"],
    ]
    m5_bars = _parse_tencent_kline_rows(m5_rows, prec=None)
    assert len(m5_bars) == 2
    assert m5_bars[0]["time"] == "2026-12-01 14:40"
    assert m5_bars[1]["time"] == "2026-12-01 14:45"
    assert m5_bars[0]["pct_chg"] == 0.24  # (4.160 - 4.150) / 4.150 * 100
    assert m5_bars[1]["pct_chg"] == 0.48  # (4.180 - 4.160) / 4.160 * 100

    sina_rows = [
        {
            "day": "2026-12-01 14:40:00",
            "open": "4.155",
            "high": "4.160",
            "low": "4.150",
            "close": "4.158",
            "volume": "13897700",
            "amount": "57720307.58",
        },
        {
            "day": "2026-12-01 14:45:00",
            "open": "4.158",
            "high": "4.170",
            "low": "4.155",
            "close": "4.168",
            "volume": "12672700",
            "amount": "52639719.66",
        },
    ]
    sina_bars = _parse_sina_kline_rows(sina_rows)
    assert len(sina_bars) == 2
    assert sina_bars[0]["time"] == "2026-12-01 14:40"
    assert sina_bars[0]["volume_lots"] == 138977.0
    assert sina_bars[0]["amount_wan"] == 5772.0
    assert sina_bars[1]["pct_chg"] == 0.24


def test_eastmoney_flap_abstains_without_fake_sell_and_retains_same_day_stale_value(tmp_path):
    import json

    from app.engine.reports import build_close_report_card
    from app.notifier.feishu import FeishuNotifier
    from app.scheduler import SentinelService

    db = Database(tmp_path / "flap.db")
    bars = [
        ("510300", "2026-12-10", mm, 4.0, 4.0, 4.0, 4.0, 2_500_000, 10_000_000.0)
        for mm in ("10:00", "10:01", "10:02", "10:03", "10:04", "10:05")
    ]
    db.upsert_minute_bars(bars)

    svc = SentinelService(db)
    det = svc.detector
    t0 = datetime(2026, 12, 11, 10, 0, 0, tzinfo=SH_TZ)

    # 20 polls with Eastmoney live at +3.0 yi, price flat -> NEUTRAL
    for i in range(20):
        q = RealtimeQuote(
            code="510300",
            name="沪深300ETF华泰柏瑞",
            exchange="SH",
            index_group="HS300",
            price=4.000,
            pct_chg=0.0,
            amount=1_000_000_000.0 + i * 1_000_000.0,
            volume=250_000_000.0 + i * 250_000.0,
            main_net_inflow=300_000_000.0,
            main_flow_status="live",
            main_flow_updated_at=(t0 + timedelta(seconds=6 * i)).strftime("%H:%M:%S"),
            outer_vol=50000.0,
            inner_vol=50000.0,
            quote_source="tencent",
        )
        det.process_quotes([q], {}, "tencent+eastmoney", now=t0 + timedelta(seconds=6 * i))

    # Poll 20 (t0 + 120s): Eastmoney drops out (main_net_inflow=None), huge volume spike to trigger single alert
    q_drop = RealtimeQuote(
        code="510300",
        name="沪深300ETF华泰柏瑞",
        exchange="SH",
        index_group="HS300",
        price=4.000,
        pct_chg=0.0,
        amount=1_250_000_000.0,
        volume=312_500_000.0,
        main_net_inflow=None,
        main_flow_status="unavailable",
        outer_vol=50000.0,
        inner_vol=50000.0,
        quote_source="tencent",
    )
    alerts = det.process_quotes([q_drop], {}, "tencent", now=t0 + timedelta(seconds=120))

    # Must NOT produce fake -30000.0 wan flow delta or fake SELL!
    assert q_drop.flow_delta_5m_wan is None
    assert q_drop.signal_direction == "NEUTRAL"
    # Same-day cached value retained for display and marked stale
    assert q_drop.main_net_inflow == 300_000_000.0
    assert q_drop.main_flow_status == "stale"
    assert q_drop.main_flow_updated_at == "10:01:54"

    # Alert formatting & Feishu card formatting must handle flow_delta_5m_wan=None cleanly
    assert len(alerts) == 1
    assert "不可用" in alerts[0].summary
    alert_card_str = json.dumps(FeishuNotifier.build_alert_card(alerts[0]), ensure_ascii=False)
    assert "不可用" in alert_card_str

    snap_stale = svc.build_live_snapshot()
    assert snap_stale["groups"][0]["total_main_yi"] == 3.0
    assert snap_stale["groups"][0]["main_flow_status"] == "stale"
    assert snap_stale["groups"][0]["main_flow_updated_at"] == "10:01:54"

    # Mixed live (15:00) + stale (10:01:54) quotes in 15:10 close report must show the stale cutoff (10:01), not 15:00
    mixed_quotes = [
        *det.latest_quotes,
        RealtimeQuote(
            code="510310",
            name="沪深300ETF易方达",
            exchange="SH",
            index_group="HS300",
            price=4.000,
            amount=500_000_000.0,
            main_net_inflow=100_000_000.0,
            main_flow_status="live",
            main_flow_updated_at="15:00:00",
            quote_source="tencent",
        ),
    ]
    close_stale_str = json.dumps(
        build_close_report_card(db, mixed_quotes, {}, trade_date="2026-12-11"),
        ensure_ascii=False,
    )
    assert "已过期，截至 `10:01`" in close_stale_str

    # Next trading day with Eastmoney down from market open -> cache cleared, unavailable (None)
    next_day = datetime(2026, 12, 14, 9, 31, 0, tzinfo=SH_TZ)
    q_next = RealtimeQuote(
        code="510300",
        name="沪深300ETF华泰柏瑞",
        exchange="SH",
        index_group="HS300",
        price=4.010,
        pct_chg=0.25,
        amount=50_000_000.0,
        volume=12_500_000.0,
        main_net_inflow=None,
        main_flow_status="unavailable",
        outer_vol=10000.0,
        inner_vol=9000.0,
        quote_source="tencent",
    )
    det.process_quotes([q_next], {}, "tencent", now=next_day)
    assert q_next.main_net_inflow is None
    assert q_next.main_flow_status == "unavailable"

    snap_unavail = svc.build_live_snapshot()
    assert snap_unavail["groups"][0]["total_main_yi"] is None
    assert snap_unavail["groups"][0]["main_flow_status"] == "unavailable"
    assert snap_unavail["groups"][0]["direction_bias"] == "NEUTRAL"

    close_unavail_str = json.dumps(
        build_close_report_card(db, det.latest_quotes, {}, trade_date="2026-12-14"),
        ensure_ascii=False,
    )
    assert "不可用" in close_unavail_str
    assert "+0.00 亿元" not in close_unavail_str


def test_source_switch_and_zero_price_do_not_create_fake_spikes_or_crash_sell(tmp_path):
    db = Database(tmp_path / "switch.db")
    bars = [
        ("510300", "2026-12-10", mm, 4.0, 4.0, 4.0, 4.0, 2_500_000, 10_000_000.0)
        for mm in ("10:30", "10:31", "10:32", "10:33", "10:34", "10:35")
    ]
    db.upsert_minute_bars(bars)
    det = AnomalyDetector(db)
    t0 = datetime(2026, 12, 11, 10, 30, 0, tzinfo=SH_TZ)

    # Tick 1 on Tencent
    det.process_quotes(
        [
            RealtimeQuote(
                code="510300",
                name="300ETF",
                exchange="SH",
                index_group="HS300",
                price=4.000,
                amount=1_000_000_000.0,
                volume=250_000_000.0,
                outer_vol=20000.0,
                inner_vol=10000.0,
                quote_source="tencent",
            )
        ],
        {},
        "tencent",
        now=t0,
    )

    # Tick 2 (30s later) switches to Sina with +500M higher cumulative amount & outer_vol=None
    q_sina1 = RealtimeQuote(
        code="510300",
        name="300ETF",
        exchange="SH",
        index_group="HS300",
        price=4.002,
        amount=1_500_000_000.0,
        volume=375_000_000.0,
        outer_vol=None,
        inner_vol=None,
        quote_source="sina",
    )
    alerts_switch = det.process_quotes([q_sina1], {}, "sina", now=t0 + timedelta(seconds=30))
    assert alerts_switch == []
    assert q_sina1.amount_5m_wan == 0.0
    assert q_sina1.vol_ratio_5m == 0.0
    assert q_sina1.outer_inner_delta_5m is None

    # Tick 3 (90s later) still on Sina (+20M turnover) -> diffs strictly against Sina's first tick!
    q_sina2 = RealtimeQuote(
        code="510300",
        name="300ETF",
        exchange="SH",
        index_group="HS300",
        price=4.003,
        amount=1_520_000_000.0,
        volume=380_000_000.0,
        outer_vol=None,
        inner_vol=None,
        quote_source="sina",
    )
    det.process_quotes([q_sina2], {}, "sina", now=t0 + timedelta(seconds=90))
    assert q_sina2.amount_1m_wan == 2000.0
    assert q_sina2.outer_inner_delta_5m is None

    # Tick 4 (120s later) corrupt zero-price quote -> must NOT produce -100% crash SELL!
    q_zero = RealtimeQuote(
        code="510300",
        name="300ETF",
        exchange="SH",
        index_group="HS300",
        price=0.0,
        amount=1_525_000_000.0,
        volume=381_000_000.0,
        outer_vol=None,
        inner_vol=None,
        quote_source="sina",
    )
    det.process_quotes([q_zero], {}, "sina", now=t0 + timedelta(seconds=120))
    assert q_zero.signal_direction != "SELL"
