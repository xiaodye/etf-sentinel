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
