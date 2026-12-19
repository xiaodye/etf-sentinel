from __future__ import annotations

from datetime import datetime
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import openpyxl
import pytest

from app.calendar_cn import SH_TZ
from app.db import Database
import app.main as main_module
from app.scheduler import SentinelService


def _build_szse_xlsx_bytes(rows: list[tuple[str, str, str]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["证券代码", "证券简称", "拟合指数", "当前规模(份)", "基金管理人"])
    for code, name, raw_shares in rows:
        ws.append([code, name, "000300", raw_shares, "基金公司"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_share_sync_heals_historical_zero_close_prices_and_sets_first_day_null(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    test_db = Database(tmp_path / "heal.db")
    test_db.set_config(
        "watchlist",
        [
            {
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "enabled": True,
                "weight": 1.5,
            }
        ],
    )
    # Seed historical rows from ~15 trading days ago with close_price=0 (simulating past broken sync)
    test_db.upsert_daily_shares(
        [
            {
                "trade_date": "2026-11-20",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5500000.0,
                "share_change_wan": 0.0,
                "close_price": 0.0,
                "pct_chg": 0.0,
                "turnover_yi": 0.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-11-23",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5600000.0,
                "share_change_wan": 0.0,
                "close_price": 0.0,
                "pct_chg": 0.0,
                "turnover_yi": 0.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
        ]
    )

    requested_limits: list[int] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        if "fqkline/get" in str(request.url):
            param = request.url.params.get("param", "")
            segs = param.split(",")
            assert len(segs) == 6, f"Expected 6-segment fqkline param, got {param}"
            requested_limits.append(int(segs[4]))
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "sh510300": {
                            "day": [
                                ["2026-11-20", "4.000", "4.020", "4.030", "3.990", "5000000"],
                                ["2026-11-23", "4.020", "4.050", "4.060", "4.010", "6000000"],
                                ["2026-12-10", "4.080", "4.100", "4.120", "4.070", "8000000"],
                            ]
                        }
                    },
                },
            )
        if "sse.com.cn" in request.url.host:
            return httpx.Response(
                200,
                json={
                    "result": [
                        {"STAT_DATE": "2026-12-10", "SEC_CODE": "510300", "TOT_VOL": "5900000.00"}
                    ]
                },
            )
        return httpx.Response(404)

    svc = SentinelService(test_db, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "service", svc)
    client = TestClient(main_module.app)

    # Even with backfill_days=0, sync must detect 2026-11-20 close_price=0, expand kline limit, and heal!
    res = client.post("/api/shares/sync?backfill_days=0")
    assert res.status_code == 200
    assert max(requested_limits) >= 15
    assert res.json()["prices_healed"] == 2

    row_first = test_db.get_shares_for_date("2026-11-20")[0]
    assert row_first["close_price"] == 4.02
    assert row_first["share_change_wan"] is None
    assert row_first["est_net_flow_yi"] is None
    assert row_first["delta_status"] == "first"

    row_second = test_db.get_shares_for_date("2026-11-23")[0]
    assert row_second["close_price"] == 4.05
    # 2026-11-20 (Fri) -> 2026-11-23 (Mon) are contiguous trading days: +100000 * 4.05 / 10000 = +40.50 yi
    assert row_second["share_change_wan"] == 100000.0
    assert row_second["est_net_flow_yi"] == 40.5
    assert row_second["delta_status"] == "ok"

    # 2026-11-23 -> 2026-12-10 skipped intermediate days -> cross-day gap!
    row_gap = test_db.get_shares_for_date("2026-12-10")[0]
    assert row_gap["share_change_wan"] is None
    assert row_gap["est_net_flow_yi"] is None
    assert row_gap["delta_status"] == "gap"


def test_szse_invalid_weekend_subname_is_dropped_and_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    test_db = Database(tmp_path / "szse_guard.db")
    test_db.set_config(
        "watchlist",
        [
            {
                "code": "159919",
                "name": "沪深300ETF嘉实",
                "exchange": "SZ",
                "index_group": "HS300",
                "enabled": True,
                "weight": 1.3,
            }
        ],
    )
    xlsx_bytes = _build_szse_xlsx_bytes([("159919", "沪深300ETF嘉实", "21,314,916,700")])

    async def handler(request: httpx.Request) -> httpx.Response:
        if "fqkline/get" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "sz159919": {
                            "day": [["2026-12-11", "4.250", "4.244", "4.260", "4.220", "1689331"]]
                        }
                    },
                },
            )
        if "www.szse.cn" in request.url.host and "SHOWTYPE=JSON" in str(request.url):
            # 2026-12-12 is Saturday (non-trading day)
            return httpx.Response(200, json=[{"metadata": {"subname": "2026-12-12"}}])
        if "www.szse.cn" in request.url.host and "SHOWTYPE=xlsx" in str(request.url):
            return httpx.Response(200, content=xlsx_bytes)
        return httpx.Response(404)

    svc = SentinelService(test_db, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "service", svc)
    client = TestClient(main_module.app)

    res = client.post("/api/shares/sync?backfill_days=0")
    assert res.status_code == 200
    body = res.json()
    assert body["szse_date"] == ""
    assert body["szse_raw_date"] == "2026-12-12"
    assert body["szse_dropped_reason"] == "non_trading_day"
    assert test_db.get_shares_for_date("2026-12-12") == []

    # Intraday sync (10:30 before 15:00 close) must also reject today's unclosed trading day!
    from app.fetchers.shares import validate_szse_stat_date

    ok_intraday, reason_intraday = validate_szse_stat_date(
        "2026-12-11", now_dt=datetime(2026, 12, 11, 10, 30, 0, tzinfo=SH_TZ)
    )
    assert ok_intraday is False
    assert reason_intraday.startswith("after_latest_closed_trading_day:")

    ok_postclose, _ = validate_szse_stat_date(
        "2026-12-11", now_dt=datetime(2026, 12, 11, 15, 5, 0, tzinfo=SH_TZ)
    )
    assert ok_postclose is True


def test_cross_day_gap_cumulative_bridge_and_preopen_sse_date_anchor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    test_db = Database(tmp_path / "anchor.db")
    test_db.set_config(
        "watchlist",
        [
            {
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "enabled": True,
                "weight": 1.5,
            },
            {
                "code": "159919",
                "name": "沪深300ETF嘉实",
                "exchange": "SZ",
                "index_group": "HS300",
                "enabled": True,
                "weight": 1.3,
            },
        ],
    )
    test_db.set_config(
        "feishu",
        {"app_id": "cli_a", "app_secret": "sec_a", "receive_id": "ou_a", "receive_id_type": "open_id"},
    )

    # SH has 12-08, 12-09, 12-10 contiguous:
    # 12-09: +50,000 * 4.08 / 10000 = +20.40 yi
    # 12-10: +50,000 * 4.10 / 10000 = +20.50 yi
    # SZ has 12-08 and 12-10 (missed 12-09 -> gap on 12-10: +100,000 * 4.25 / 10000 = +42.50 yi bridged in cumulative,
    # NOT in 12-10 single-day bar), plus SZ already published 12-11 ahead of SH!
    test_db.upsert_daily_shares(
        [
            {
                "trade_date": "2026-12-08",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5900000.0,
                "share_change_wan": 0.0,
                "close_price": 4.06,
                "pct_chg": 0.1,
                "turnover_yi": 30.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-09",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5950000.0,
                "share_change_wan": 0.0,
                "close_price": 4.08,
                "pct_chg": 0.5,
                "turnover_yi": 35.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-10",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 6000000.0,
                "share_change_wan": 0.0,
                "close_price": 4.10,
                "pct_chg": 0.5,
                "turnover_yi": 40.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-08",
                "code": "159919",
                "name": "沪深300ETF嘉实",
                "exchange": "SZ",
                "index_group": "HS300",
                "total_shares_wan": 2000000.0,
                "share_change_wan": 0.0,
                "close_price": 4.20,
                "pct_chg": 0.1,
                "turnover_yi": 10.0,
                "est_net_flow_yi": 0.0,
                "source": "szse_official",
            },
            {
                "trade_date": "2026-12-10",
                "code": "159919",
                "name": "沪深300ETF嘉实",
                "exchange": "SZ",
                "index_group": "HS300",
                "total_shares_wan": 2100000.0,
                "share_change_wan": 0.0,
                "close_price": 4.25,
                "pct_chg": 0.4,
                "turnover_yi": 12.0,
                "est_net_flow_yi": 0.0,
                "source": "szse_official",
            },
            {
                "trade_date": "2026-12-11",
                "code": "159919",
                "name": "沪深300ETF嘉实",
                "exchange": "SZ",
                "index_group": "HS300",
                "total_shares_wan": 2100000.0,
                "share_change_wan": 0.0,
                "close_price": 4.24,
                "pct_chg": -0.2,
                "turnover_yi": 11.0,
                "est_net_flow_yi": 0.0,
                "source": "szse_official",
            },
        ]
    )

    test_db.insert_alert(
        {
            "ts": "2026-12-08 10:00:00",
            "trade_date": "2026-12-08",
            "level": "STRONG",
            "direction": "BUY",
            "category": "SINGLE",
            "index_group": "HS300",
            "codes": ["510300"],
            "title": "首日告警",
            "summary": "s",
            "metrics": {},
        }
    )
    test_db.insert_alert(
        {
            "ts": "2026-12-10 10:00:00",
            "trade_date": "2026-12-10",
            "level": "STRONG",
            "direction": "BUY",
            "category": "SINGLE",
            "index_group": "HS300",
            "codes": ["510300"],
            "title": "缺口日告警",
            "summary": "s",
            "metrics": {},
        }
    )

    from app.engine.reports import build_preopen_share_report_card

    # Preopen report must anchor on SSE latest date (2026-12-10), NOT SZSE's 2026-12-11!
    card, report_date = build_preopen_share_report_card(test_db)
    assert report_date == "2026-12-10"
    card_text = json.dumps(card, ensure_ascii=False)
    assert "+20.50 亿元" in card_text
    assert "温和净申购" in card_text
    assert "跨日缺口" in card_text

    # Also test when SZSE lags behind SSE (e.g. SH has 12-09 where SZ has no row):
    card_lag, lag_date = build_preopen_share_report_card(test_db, target_date="2026-12-09")
    assert lag_date == "2026-12-09"
    lag_text = json.dumps(card_lag, ensure_ascii=False)
    assert "+20.40 亿元" in lag_text
    assert "深市未更新/缺失" in lag_text

    async def handler(request: httpx.Request) -> httpx.Response:
        if "fqkline/get" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "sz159919": {
                            "qfqday": [
                                ["2026-12-08", "4.19", "4.20", "4.21", "4.18", "100000"],
                                ["2026-12-10", "4.22", "4.25", "4.26", "4.21", "120000"],
                            ]
                        }
                    },
                },
            )
        return httpx.Response(404)

    svc = SentinelService(test_db, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "service", svc)
    client = TestClient(main_module.app)

    hist = client.get("/api/shares/history?days=10").json()
    # Latest date anchored on SSE's 2026-12-10 rather than SZSE-only 2026-12-11
    assert hist["latest_date"] == "2026-12-10"
    by_day = {d["trade_date"]: d for d in hist["daily"]}
    # 12-08 is first day for all ETFs -> single-day total_net_flow_yi is None, not 0.0!
    assert by_day["2026-12-08"]["total_net_flow_yi"] is None
    assert by_day["2026-12-09"]["total_net_flow_yi"] == 20.4
    # 12-10 single-day bar only counts 510300 (+20.5), NOT 159919's 2-day gap (+42.5)
    assert by_day["2026-12-10"]["total_net_flow_yi"] == 20.5
    # 12-10 cumulative bridges 159919's share delta (+42.5) + 510300 (+20.4 + +20.5) = +83.4
    assert by_day["2026-12-10"]["cumulative_flow_yi"] == 83.4

    # Kline 1d net_flow_yi must stay None for first/gap dates instead of 0.0
    kl = client.get("/api/klines/159919?period=1d&limit=60").json()["bars"]
    assert kl[0]["net_flow_yi"] is None
    assert kl[1]["net_flow_yi"] is None

    # Rolling window (days=2 -> 12-10 and 12-11): day-0 (12-10) already has ok flow (+20.5) which must be counted!
    rolling = client.get("/api/shares/history?days=2").json()
    rolling_by_day = {d["trade_date"]: d for d in rolling["daily"]}
    assert rolling_by_day["2026-12-10"]["cumulative_flow_yi"] == 20.5

    # Alerts official_day_flow_yi: None on 12-08 (all first/null), 20.5 with partial=True on 12-10
    alerts = {a["trade_date"]: a for a in client.get("/api/alerts").json()["alerts"]}
    assert alerts["2026-12-08"]["official_day_flow_yi"] is None
    assert alerts["2026-12-10"]["official_day_flow_yi"] == 20.5
    assert alerts["2026-12-10"]["official_day_flow_partial"] is True


def test_cumulative_flow_bridges_across_intermediate_unpriced_row(tmp_path: Path) -> None:
    from app.engine.reports import build_shares_history_payload
    from app.models import WatchlistItem

    test_db = Database(tmp_path / "unpriced_bridge.db")
    wl = [
        WatchlistItem(
            code="510300",
            name="沪深300ETF华泰柏瑞",
            exchange="SH",
            index_group="HS300",
            enabled=True,
        )
    ]
    # 12-08: 1,000,000 wan @ 4.00 (first)
    # 12-09: 1,050,000 wan @ 0.00 (no_price -> +50,000 wan unpriced)
    # 12-10: 1,100,000 wan @ 4.00 (ok single-day +20.0 yi, cumulative must bridge full +100,000 * 4.00 = +40.0 yi!)
    test_db.upsert_daily_shares(
        [
            {
                "trade_date": "2026-12-08",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 1000000.0,
                "share_change_wan": None,
                "close_price": 4.0,
                "pct_chg": 0.0,
                "turnover_yi": 10.0,
                "est_net_flow_yi": None,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-09",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 1050000.0,
                "share_change_wan": None,
                "close_price": 0.0,
                "pct_chg": 0.0,
                "turnover_yi": 0.0,
                "est_net_flow_yi": None,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-10",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 1100000.0,
                "share_change_wan": None,
                "close_price": 4.0,
                "pct_chg": 0.0,
                "turnover_yi": 10.0,
                "est_net_flow_yi": None,
                "source": "sse_official",
            },
        ]
    )
    payload = build_shares_history_payload(test_db, wl, {}, days=10)
    by_day = {d["trade_date"]: d for d in payload["daily"]}
    assert by_day["2026-12-09"]["total_net_flow_yi"] is None
    assert by_day["2026-12-10"]["total_net_flow_yi"] == 20.0
    assert by_day["2026-12-10"]["cumulative_flow_yi"] == 40.0
