from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.db import Database
from app.models import RealtimeQuote
from app.notifier.feishu import FeishuNotifier
from app.scheduler import SentinelService


@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, SentinelService]:
    test_db = Database(tmp_path / "contracts.db")
    test_service = SentinelService(test_db)

    # Seed realistic quotes, minute bars, shares, benchmarks, and alerts
    test_service.detector.latest_quotes = [
        RealtimeQuote(
            code="510300",
            name="沪深300ETF华泰柏瑞",
            exchange="SH",
            index_group="HS300",
            price=4.100,
            pre_close=4.050,
            pct_chg=1.23,
            amount=3_400_000_000.0,
            benchmark_pct=0.90,
            rel_premium_pct=0.33,
            signal_level="STRONG",
            signal_direction="BUY",
        )
    ]
    test_service.detector.latest_benchmarks = {
        "HS300": {"code": "000300", "name": "沪深300", "price": 4016.95, "pct_chg": 0.90}
    }
    test_service.detector.latest_source = "tencent"
    test_service.detector.last_poll_at = "2026-12-10 14:35:00"

    test_db.upsert_minute_bars(
        [
            ("510300", "2026-12-09", "09:30", 4.05, 4.05, 4.05, 4.05, 1000000.0, 4_050_000.0),
            ("510300", "2026-12-10", "09:30", 4.08, 4.10, 4.10, 4.08, 3000000.0, 12_300_000.0),
        ]
    )
    test_db.upsert_daily_benchmarks(
        [
            {
                "trade_date": "2026-12-09",
                "code": "000300",
                "name": "沪深300",
                "close_price": 3980.0,
                "pct_chg": 0.2,
                "turnover_yi": 2000.0,
            },
            {
                "trade_date": "2026-12-10",
                "code": "000300",
                "name": "沪深300",
                "close_price": 4016.95,
                "pct_chg": 0.9,
                "turnover_yi": 2400.0,
            },
        ]
    )
    test_db.upsert_daily_shares(
        [
            {
                "trade_date": "2026-12-09",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5600000.0,
                "share_change_wan": 0.0,
                "close_price": 4.05,
                "pct_chg": 0.2,
                "turnover_yi": 25.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-10",
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5700000.0,
                "share_change_wan": 0.0,
                "close_price": 4.10,
                "pct_chg": 1.23,
                "turnover_yi": 34.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
        ]
    )
    test_db.insert_alert(
        {
            "ts": "2026-12-10 14:32:00",
            "trade_date": "2026-12-10",
            "level": "STRONG",
            "direction": "BUY",
            "category": "GROUP_RESONANCE",
            "index_group": "HS300",
            "codes": ["510300"],
            "title": "沪深300组强共振",
            "summary": "放量护盘",
            # Simulate legacy persisted alert containing old flow_delta_5m_wan key
            "metrics": {"flow_delta_5m_wan": 4500.0},
            "pushed": True,
            "push_error": "",
        }
    )

    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "service", test_service)

    return TestClient(main_module.app), test_service


def test_live_intraday_shares_and_alerts_contracts(
    api_client: tuple[TestClient, SentinelService],
) -> None:
    client, _ = api_client

    live = client.get("/api/live").json()
    assert live["source"] == "tencent"
    assert len(live["quotes"]) == 1
    assert "main_net_inflow" not in live["quotes"][0]
    assert "main_flow_status" not in live["quotes"][0]
    assert live["groups"][0]["group"] == "HS300"
    assert live["groups"][0]["active_strong"] == 1
    assert live["groups"][0]["direction_bias"] == "BUY"
    assert live["groups"][0]["avg_rel_premium_pct"] == 0.33
    assert "total_main_yi" not in live["groups"][0]
    assert "main_flow_status" not in live["groups"][0]

    intraday = client.get("/api/intraday-batch").json()
    assert "510300" in intraday["items"]
    assert intraday["items"]["510300"]["bars"][0]["hhmm"] == "09:30"

    single_intraday = client.get("/api/intraday/510300").json()
    assert single_intraday["code"] == "510300"

    bad_kline = client.get("/api/klines-batch?period=99m")
    assert bad_kline.status_code == 400

    shares = client.get("/api/shares/history?days=10").json()
    assert shares["latest_date"] == "2026-12-10"
    assert shares["daily"][-1]["total_net_flow_yi"] == 41.0
    assert shares["daily"][-1]["hs300_close"] == 4016.95

    alerts = client.get("/api/alerts?level=STRONG").json()["alerts"]
    assert len(alerts) == 1
    assert alerts[0]["official_day_flow_yi"] == 41.0


def test_config_thresholds_watchlist_feishu_and_mute_contracts(
    api_client: tuple[TestClient, SentinelService],
) -> None:
    client, svc = api_client

    # Simulate legacy persisted thresholds containing deprecated big_flow_5m_wan -> ignored cleanly
    svc.db.set_config("thresholds", {"warn_vol_ratio_5m": 3.2, "big_flow_5m_wan": 3000.0})
    legacy_th = client.get("/api/config").json()["thresholds"]
    assert legacy_th["warn_vol_ratio_5m"] == 3.2
    assert "big_flow_5m_wan" not in legacy_th

    # Thresholds hot update
    res = client.put("/api/config/thresholds", json={"warn_vol_ratio_5m": 3.6})
    assert res.status_code == 200
    assert client.get("/api/config").json()["thresholds"]["warn_vol_ratio_5m"] == 3.6
    assert "big_flow_5m_wan" not in client.get("/api/config").json()["thresholds"]

    # Watchlist empty rejected (400), non-empty persisted
    empty_res = client.put("/api/config/watchlist", json=[])
    assert empty_res.status_code == 400
    ok_wl = client.put(
        "/api/config/watchlist",
        json=[
            {
                "code": "510300",
                "name": "沪深300ETF",
                "exchange": "SH",
                "index_group": "HS300",
                "enabled": True,
                "weight": 1.5,
            }
        ],
    )
    assert ok_wl.status_code == 200
    assert ok_wl.json()["count"] == 1

    # Feishu save + secret masking + empty secret retention
    f1 = client.put(
        "/api/config/feishu",
        json={
            "app_id": "cli_demo123",
            "app_secret": "sec_12345678abcd",
            "receive_id": "ou_user1",
            "receive_id_type": "open_id",
        },
    )
    assert f1.status_code == 200
    assert f1.json()["configured"] is True

    cfg = client.get("/api/config").json()["feishu"]
    assert cfg["has_secret"] is True
    assert cfg["app_secret_masked"] == "sec_****abcd"

    # Update app_id with empty secret -> retains original secret
    f2 = client.put(
        "/api/config/feishu",
        json={
            "app_id": "cli_demo456",
            "app_secret": None,
            "receive_id": "ou_user2",
            "receive_id_type": "union_id",
        },
    )
    assert f2.status_code == 200
    assert f2.json()["configured"] is True
    cfg2 = client.get("/api/config").json()["feishu"]
    assert cfg2["app_id"] == "cli_demo456"
    assert cfg2["app_secret_masked"] == "sec_****abcd"

    # Mute toggle on/off
    m_on = client.post("/api/mute", json={"minutes": 30}).json()
    assert m_on["muted"] is True
    m_off = client.post("/api/mute", json={"minutes": 0}).json()
    assert m_off["muted"] is False


@pytest.mark.asyncio
async def test_feishu_notifier_mock_transport_token_and_card_receipt(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "feishu.db")
    db.set_config(
        "feishu",
        {
            "app_id": "cli_mock",
            "app_secret": "sec_mock_secret",
            "receive_id": "ou_mock_target",
            "receive_id_type": "open_id",
        },
    )

    seen_requests: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request.url.path)
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(
                200,
                content=json.dumps(
                    {"code": 0, "msg": "ok", "tenant_access_token": "t-mock-token", "expire": 7200}
                ).encode("utf-8"),
            )
        if request.url.path.endswith("/im/v1/messages"):
            assert request.headers.get("authorization") == "Bearer t-mock-token"
            body = json.loads(request.content.decode("utf-8"))
            assert body["receive_id"] == "ou_mock_target"
            assert body["msg_type"] == "interactive"
            return httpx.Response(
                200,
                content=json.dumps({"code": 0, "msg": "success", "data": {"message_id": "om_123"}}).encode("utf-8"),
            )
        return httpx.Response(404)

    notifier = FeishuNotifier(db, transport=httpx.MockTransport(handler))
    ok, err = await notifier.send_test_card()
    assert ok is True
    assert err == ""
    assert any(p.endswith("/tenant_access_token/internal") for p in seen_requests)
    assert any(p.endswith("/im/v1/messages") for p in seen_requests)
