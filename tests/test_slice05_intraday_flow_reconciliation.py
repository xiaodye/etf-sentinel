from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.calendar_cn import SH_TZ
from app.db import Database
from app.engine.detector import AnomalyDetector
from app.engine.reports import (
    build_close_report_card,
    build_preopen_share_report_card,
    build_shares_history_payload,
)
from app.models import AlertRecord, RealtimeQuote, WatchlistItem
from app.notifier.feishu import FeishuNotifier
from app.scheduler import SentinelService


def _q(
    code: str,
    group: str,
    price: float,
    amount: float,
    *,
    outer_vol: float | None = 50000.0,
    inner_vol: float | None = 50000.0,
    iopv_prem: float = 0.0,
    premium_source: str = "iopv",
    bid5: float = 1000.0,
    ask5: float = 1000.0,
    bench_pct: float = 0.0,
    pct_chg: float = 0.0,
    quote_source: str = "tencent",
) -> RealtimeQuote:
    iopv = round(price / (1.0 + iopv_prem / 100.0), 4) if premium_source == "iopv" else None
    return RealtimeQuote(
        code=code,
        name=f"ETF{code}",
        exchange="SH" if code.startswith("5") else "SZ",
        index_group=group,
        role="leader",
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


def test_intraday_net_flow_minute_accumulation_weighting_and_sina_partial(tmp_path: Path) -> None:
    """Verify minute-by-minute OFI * amount * prem_weight accumulation, SUPPORT_ABSORB weighting, and Sina partial marking (T09)."""
    db = Database(tmp_path / "flow_est.db")
    # Seed 3 days baseline of 10M/min for 510300 so SUPPORT_ABSORB gate can fire on minute 2
    bars = [
        ("510300", d, mm, 4.0, 4.0, 4.0, 4.0, 2_500_000.0, 10_000_000.0)
        for d in ("2026-12-22", "2026-12-23", "2026-12-24")
        for mm in ("10:00", "10:01", "10:02", "10:03", "10:04")
    ]
    db.upsert_minute_bars(bars)
    # 预置当日 09:30–10:00 完整覆盖的 0 净流起点，使 10:01–10:02 正常累加时 est_flow_partial 保持 False，仅在 10:03 新浪冷备缺失内外盘时翻 True
    db.upsert_intraday_flow_estimates(
        [
            {
                "trade_date": "2026-12-25",
                "code": "510300",
                "est_intraday_net_flow_yi": 0.0,
                "valid_minutes": 31,
                "total_minutes": 31,
                "partial": False,
                "first_hhmm": "09:30",
            }
        ]
    )
    det = AnomalyDetector(db)

    # Minute 1 (10:01): start at 10:00:10, accumulate 1.0亿 with OFI=+0.60 and same-sign IOPV +0.10% -> prem_weight=1.0 -> +0.60亿
    t_m1_start = datetime(2026, 12, 25, 10, 0, 10, tzinfo=SH_TZ)
    t_m1_end = datetime(2026, 12, 25, 10, 0, 50, tzinfo=SH_TZ)
    det.process_quotes(
        [_q("510300", "HS300", 4.000, 100_000_000.0, outer_vol=50000, inner_vol=50000, iopv_prem=0.0)],
        {"HS300": {"price": 4000.0, "pct_chg": 0.0}},
        "tencent",
        now=t_m1_start,
    )
    q_m1 = _q("510300", "HS300", 4.010, 200_000_000.0, outer_vol=90000, inner_vol=60000, iopv_prem=0.10)
    # bar_amount = 1.0亿; delta_outer = 40000, delta_inner = 10000 -> ofi = 30000/50000 = +0.60; prem=+0.10 >= 0.05 -> weight=1.0 -> +0.60亿
    det.process_quotes([q_m1], {"HS300": {"price": 4000.0, "pct_chg": 0.0}}, "tencent", now=t_m1_end)
    assert q_m1.est_intraday_net_flow_yi == pytest.approx(0.60, abs=0.02)
    assert det.est_flow_partial is False

    # Minute 2 (10:02): SUPPORT_ABSORB (index down -0.35%, price flat, IOPV +0.06%, bid5 wall, heavy inner selling ofi=-0.50, amount=1.0亿)
    # Reverse divergence WITH SUPPORT_ABSORB -> counted in BUY direction with weight 0.4 => +1.0 * 0.50 * 0.4 = +0.20亿 -> cum +0.80亿
    t_m2_end = datetime(2026, 12, 25, 10, 1, 50, tzinfo=SH_TZ)
    q_m2 = _q(
        "510300",
        "HS300",
        4.009,
        300_000_000.0,
        outer_vol=100000,
        inner_vol=90000,  # delta_outer=10000, delta_inner=30000 -> ofi = -0.50
        iopv_prem=0.06,
        bid5=5600.0,
        ask5=2000.0,
        bench_pct=-0.35,
        pct_chg=-0.02,
    )
    det.process_quotes([q_m2], {"HS300": {"price": 3986.0, "pct_chg": -0.35}}, "tencent", now=t_m2_end)
    assert q_m2.action_pattern == "SUPPORT_ABSORB"
    assert q_m2.est_intraday_net_flow_yi == pytest.approx(0.80, abs=0.03)

    # Minute 3 (10:03): Sina fallback (outer_vol=None, inner_vol=None) -> contributes 0.0 and flags est_flow_partial=True (T09)
    t_m3_end = datetime(2026, 12, 25, 10, 2, 50, tzinfo=SH_TZ)
    q_m3 = _q(
        "510300",
        "HS300",
        4.005,
        350_000_000.0,
        outer_vol=None,
        inner_vol=None,
        premium_source="index_proxy",
        quote_source="sina",
    )
    det.process_quotes([q_m3], {"HS300": {"price": 3986.0, "pct_chg": -0.35}}, "sina", now=t_m3_end)
    assert q_m3.est_intraday_net_flow_yi == pytest.approx(0.80, abs=0.03)
    assert det.est_flow_partial is True

    # Persist to SQLite and verify daily_intraday_flow_estimates table
    saved = det.persist_intraday_flow_estimates("2026-12-25")
    assert saved == 1
    rows = db.get_intraday_flow_estimates_by_date("2026-12-25")
    assert len(rows) == 1
    assert rows[0]["est_intraday_net_flow_yi"] == pytest.approx(0.80, abs=0.03)
    assert rows[0]["partial"] is True


def test_t12_reconciliation_api_and_close_preopen_cards_v2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T12: Day T intraday est +38.5亿 vs Day T+1 official +46.2亿 -> diff +7.7亿, direction_match=True in /api/shares/history and 08:45 card."""
    db = Database(tmp_path / "t12.db")
    db.set_config(
        "watchlist",
        [
            {"code": "510300", "name": "沪深300ETF华泰柏瑞", "exchange": "SH", "index_group": "HS300", "role": "leader", "enabled": True, "weight": 1.5}
        ],
    )
    db.set_config(
        "feishu",
        {
            "app_id": "cli_a",
            "app_secret": "sec_a",
            "receive_id": "ou_a",
            "receive_id_type": "open_id",
            "web_base_url": "http://100.100.1.88:8765",
        },
    )
    # Day T intraday estimate = +38.5亿
    db.upsert_intraday_flow_estimates(
        [
            {
                "trade_date": "2026-12-25",
                "code": "510300",
                "est_intraday_net_flow_yi": 38.5,
                "valid_minutes": 240,
                "total_minutes": 240,
                "partial": False,
            }
        ]
    )
    # Day T official shares: +112682.93万份 * 4.10 / 10000 = +46.20亿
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
                "total_shares_wan": 5_112_682.93,
                "share_change_wan": 0.0,
                "close_price": 4.10,
                "pct_chg": 2.5,
                "turnover_yi": 120.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
        ]
    )

    wl = [WatchlistItem(**w) for w in db.get_watchlist()]
    payload = build_shares_history_payload(db, wl, {}, days=10)
    day_25 = next(d for d in payload["daily"] if d["trade_date"] == "2026-12-25")
    assert day_25["total_net_flow_yi"] == pytest.approx(46.2, abs=0.05)
    assert day_25["intraday_est_flow_yi"] == pytest.approx(38.5, abs=0.01)
    assert day_25["flow_est_diff_yi"] == pytest.approx(7.7, abs=0.05)
    assert day_25["flow_direction_match"] is True

    # Day without estimate (2026-12-24) gracefully has None
    day_24 = next(d for d in payload["daily"] if d["trade_date"] == "2026-12-24")
    assert day_24["intraday_est_flow_yi"] is None
    assert day_24["flow_est_diff_yi"] is None
    assert day_24["flow_direction_match"] is None

    # 08:45 preopen Card 2.0 renders reconciliation block with +38.5, +46.2, +7.7 and 方向一致
    preopen_card, td = build_preopen_share_report_card(db, target_date="2026-12-25")
    assert td == "2026-12-25"
    preopen_str = json.dumps(preopen_card, ensure_ascii=False)
    assert "盘中估算 vs 官方实锤" in preopen_str
    assert "+38.50" in preopen_str
    assert "+46.20" in preopen_str
    assert "+7.70" in preopen_str
    assert "方向一致" in preopen_str

    # 08:45 card on a date without intraday estimate omits reconciliation block gracefully
    preopen_no_est, _ = build_preopen_share_report_card(db, target_date="2026-12-24")
    assert "盘中估算 vs 官方实锤" not in json.dumps(preopen_no_est, ensure_ascii=False)

    # 15:10 close report Card 2.0 includes estimated intraday net flow KPI & table column
    q_close = RealtimeQuote(
        code="510300",
        name="沪深300ETF华泰柏瑞",
        exchange="SH",
        index_group="HS300",
        price=4.10,
        pct_chg=2.5,
        amount=12_000_000_000.0,
        iopv=4.09,
        iopv_premium_pct=0.244,
        premium_source="iopv",
        est_intraday_net_flow_yi=38.5,
    )
    close_card = build_close_report_card(
        db, [q_close], {"HS300": {"price": 4050.0, "pct_chg": 2.0}}, trade_date="2026-12-25"
    )
    close_str = json.dumps(close_card, ensure_ascii=False)
    assert "估算净流" in close_str
    assert "+38.50" in close_str

    # Track 1 intraday alert card also displays 盘中估算净流（估）
    t1_alert = AlertRecord(
        ts="2026-12-25 14:20:00",
        trade_date="2026-12-25",
        level="STRONG",
        direction="BUY",
        category="SINGLE",
        index_group="HS300",
        codes=["510300"],
        title="🏦 【国家队强指纹·扫货急拉】沪深300ETF(510300)",
        summary="置信度 85/100",
        metrics={
            "signal_track": "volume",
            "code": "510300",
            "name": "沪深300ETF华泰柏瑞",
            "price": 4.10,
            "pre_close": 4.00,
            "pct_chg": 2.5,
            "rel_premium_pct": 0.24,
            "premium_source": "iopv",
            "delta_prem_60s": 0.16,
            "vol_ratio_5m": 6.0,
            "ofi_60s": 0.55,
            "confidence_score": 85,
            "action_pattern": "SWEEP_BUY",
            "est_intraday_net_flow_yi": 18.4,
            "evidence": ["5m量比 6.0x", "真IOPV溢价 +0.24%", "60s OFI +0.55"],
        },
    )
    t1_card_str = json.dumps(FeishuNotifier.build_alert_card(t1_alert), ensure_ascii=False)
    assert "估算净流" in t1_card_str
    assert "+18.40" in t1_card_str

    # /api/live exposes total_est_intraday_net_flow_yi, est_flow_partial, group & quote est_intraday_net_flow_yi
    svc = SentinelService(db)
    svc.detector.latest_quotes = [q_close]
    svc.detector.latest_source = "tencent"
    monkeypatch.setattr(main_module, "db", db)
    monkeypatch.setattr(main_module, "service", svc)
    client = TestClient(main_module.app)

    live = client.get("/api/live").json()
    assert live["total_est_intraday_net_flow_yi"] == pytest.approx(38.5)
    assert live["est_flow_partial"] is False
    assert live["groups"][0]["est_intraday_net_flow_yi"] == pytest.approx(38.5)
    assert live["quotes"][0]["est_intraday_net_flow_yi"] == pytest.approx(38.5)


def test_prem_weight_branches_and_reconciliation_flat_band() -> None:
    """Cover CAP_PRESSURE (0.4), flat-zone (0.5), ordinary reverse divergence (0.2), and ±5亿 flat direction match."""
    from app.engine.scoring import compute_flow_reconciliation, compute_minute_est_net_flow_yi

    # 1.0亿, ofi = +0.50 (outer 75, inner 25):
    # Flat premium (|prem| < 0.05%) -> weight 0.5 -> +0.25亿
    assert compute_minute_est_net_flow_yi(1e8, 75, 25, 0.02, None) == pytest.approx(0.25)
    # Ordinary reverse divergence (ofi +0.50, prem -0.10%, no CAP_PRESSURE) -> weight 0.2 -> +0.10亿
    assert compute_minute_est_net_flow_yi(1e8, 75, 25, -0.10, None) == pytest.approx(0.10)
    # CAP_PRESSURE with positive OFI (+0.50) -> sell direction (-0.50) * weight 0.4 -> -0.20亿
    assert compute_minute_est_net_flow_yi(1e8, 75, 25, -0.06, "CAP_PRESSURE") == pytest.approx(-0.20)

    # Reconciliation: both within ±5亿 flat band counts as direction match even if opposite tiny signs
    diff_flat, match_flat = compute_flow_reconciliation(-1.5, 2.0)
    assert diff_flat == pytest.approx(3.5)
    assert match_flat is True
    # Opposite signs outside ±5亿 band -> direction mismatch
    diff_mis, match_mis = compute_flow_reconciliation(-12.0, 15.0)
    assert diff_mis == pytest.approx(27.0)
    assert match_mis is False
