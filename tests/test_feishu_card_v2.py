from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.db import Database
from app.models import AlertRecord
from app.notifier.feishu import FeishuNotifier
from app.scheduler import SentinelService


def _capture_feishu_transport(sent_cards: list[dict[str, Any]]) -> httpx.MockTransport:
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(
                200,
                json={"code": 0, "msg": "ok", "tenant_access_token": "tok-v2", "expire": 7200},
            )
        if request.url.path.endswith("/im/v1/messages"):
            body = json.loads(request.content.decode("utf-8"))
            assert body["msg_type"] == "interactive"
            sent_cards.append(json.loads(body["content"]))
            return httpx.Response(
                200,
                json={"code": 0, "msg": "ok", "data": {"message_id": f"om_{len(sent_cards)}"}},
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def _find_elements(card: dict[str, Any], tag: str) -> list[dict[str, Any]]:
    return [el for el in card.get("body", {}).get("elements", []) if el.get("tag") == tag]


def _extract_button_urls(card: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for btn in _find_elements(card, "button"):
        for beh in btn.get("behaviors", []):
            if beh.get("type") == "open_url" and beh.get("default_url"):
                urls.append(beh["default_url"])
    return urls


def test_web_base_url_default_fallback_and_explicit_clear_via_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Legacy DB without web_base_url defaults to Tailscale URL; explicit empty save persists '' and hides buttons."""
    test_db = Database(tmp_path / "web_url.db")
    # Simulate legacy DB feishu config without web_base_url key
    test_db.set_config(
        "feishu",
        {
            "app_id": "cli_legacy",
            "app_secret": "sec_legacy1234",
            "receive_id": "ou_legacy",
            "receive_id_type": "open_id",
        },
    )
    svc = SentinelService(test_db)
    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "service", svc)
    client = TestClient(main_module.app)

    cfg = client.get("/api/config").json()["feishu"]
    assert cfg["web_base_url"] == "http://100.100.1.88:8765"

    # Update with trailing slash -> normalized on card button URLs
    r1 = client.put(
        "/api/config/feishu",
        json={
            "app_id": "cli_legacy",
            "app_secret": None,
            "receive_id": "ou_legacy",
            "receive_id_type": "open_id",
            "web_base_url": "http://100.100.1.88:8765/",
        },
    )
    assert r1.status_code == 200
    assert client.get("/api/config").json()["feishu"]["web_base_url"] == "http://100.100.1.88:8765/"

    # Explicitly clear to "" -> must persist "" and NOT fall back to default
    r2 = client.put(
        "/api/config/feishu",
        json={
            "app_id": "cli_legacy",
            "app_secret": None,
            "receive_id": "ou_legacy",
            "receive_id_type": "open_id",
            "web_base_url": "",
        },
    )
    assert r2.status_code == 200
    assert client.get("/api/config").json()["feishu"]["web_base_url"] == ""
    assert test_db.get_feishu_config()["web_base_url"] == ""


@pytest.mark.asyncio
async def test_intraday_single_fast_and_volume_cards_v2_schema_chart_collapse_and_url(
    tmp_path: Path,
) -> None:
    """FAST_SINGLE and SINGLE cards send valid Card 2.0 with KPIs, VChart line, collapsible panel, and /?code= button."""
    db = Database(tmp_path / "single_v2.db")
    db.set_config(
        "feishu",
        {
            "app_id": "cli_a",
            "app_secret": "sec_a",
            "receive_id": "ou_a",
            "receive_id_type": "open_id",
            "web_base_url": "http://100.100.1.88:8765/",
        },
    )
    sent: list[dict[str, Any]] = []
    notifier = FeishuNotifier(db, transport=_capture_feishu_transport(sent))

    fast_alert = AlertRecord(
        ts="2026-12-25 10:15:24",
        trade_date="2026-12-25",
        level="WARN",
        direction="BUY",
        category="FAST_SINGLE",
        index_group="HS300",
        codes=["510300"],
        title="⚡ 沪深300ETF华泰柏瑞(510300) · 30秒极速急拉",
        summary="30秒直线急拉 +0.42%",
        metrics={
            "signal_track": "fast",
            "code": "510300",
            "name": "沪深300ETF华泰柏瑞",
            "price": 4.020,
            "pre_close": 4.000,
            "pct_chg": 0.50,
            "pct_30s": 0.42,
            "pct_60s": 0.48,
            "rel_premium_pct": 0.22,
            "vol_ratio_30s": 2.8,
            "vol_ratio_1m": 2.5,
            "vol_ratio_5m": 1.9,
            "amount_30s_wan": 520.0,
            "amount_1m_wan": 980.0,
            "amount_5m_wan": 3200.0,
            "total_amount_yi": 18.5,
            "flow_delta_5m_wan": None,
            "bid5_amount_wan": 3100.0,
            "ask5_amount_wan": 900.0,
            "trigger_time": "10:15:24",
            "trigger_reason": "30秒直线急拉 +0.42%（短时量比 2.80x，成交 520 万）",
            "chart_points": [
                {"time": "10:00", "price": 4.001},
                {"time": "10:10", "price": 4.003},
                {"time": "10:15:00", "price": 4.003},
                {"time": "10:15:24", "price": 4.020},
            ],
        },
    )
    ok, err = await notifier.send_alert(fast_alert)
    assert ok is True and err == ""
    assert len(sent) == 1
    card = sent[0]
    assert card["schema"] == "2.0"
    assert card["header"]["template"] == "red"
    assert card["header"]["text_tag_list"]
    assert len(_find_elements(card, "column_set")) >= 1
    charts = _find_elements(card, "chart")
    assert len(charts) == 1
    assert charts[0]["preview"] is True
    assert len(charts[0]["chart_spec"]["data"]["values"]) == 4
    panels = _find_elements(card, "collapsible_panel")
    assert len(panels) == 1
    assert panels[0]["expanded"] is False
    assert "不可用" in json.dumps(panels[0], ensure_ascii=False)
    # No double slash and points to /?code=510300
    assert _extract_button_urls(card) == ["http://100.100.1.88:8765/?code=510300"]

    # Graceful degradation when chart_points is empty -> omits chart node without error
    sparse_alert = fast_alert.model_copy(
        update={
            "direction": "SELL",
            "category": "SINGLE",
            "metrics": {**fast_alert.metrics, "signal_track": "volume", "chart_points": []},
        }
    )
    ok2, err2 = await notifier.send_alert(sparse_alert)
    assert ok2 is True and err2 == ""
    card2 = sent[1]
    assert card2["schema"] == "2.0"
    assert card2["header"]["template"] == "green"
    assert _find_elements(card2, "chart") == []

    # When web_base_url is explicitly cleared to "" -> zero jump buttons
    db.set_config(
        "feishu",
        {
            "app_id": "cli_a",
            "app_secret": "sec_a",
            "receive_id": "ou_a",
            "receive_id_type": "open_id",
            "web_base_url": "",
        },
    )
    ok3, _ = await notifier.send_alert(fast_alert)
    assert ok3 is True
    assert _extract_button_urls(sent[2]) == []


@pytest.mark.asyncio
async def test_intraday_resonance_health_and_test_cards_v2(tmp_path: Path) -> None:
    """Resonance cards render VChart bar + native table + routed URL; HEALTH and test cards render Card 2.0."""
    db = Database(tmp_path / "res_health_test.db")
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
    sent: list[dict[str, Any]] = []
    notifier = FeishuNotifier(db, transport=_capture_feishu_transport(sent))

    group_fast_res = AlertRecord(
        ts="2026-12-25 10:20:00",
        trade_date="2026-12-25",
        level="STRONG",
        direction="BUY",
        category="FAST_RESONANCE",
        index_group="HS300",
        codes=["510300", "510310"],
        title="【极速共振·HS300】2只同步极速急拉",
        summary="60秒内 HS300 组 2 只同步急拉",
        metrics={
            "signal_track": "fast",
            "count": 2,
            "avg_pct_30s": 0.41,
            "avg_pct_60s": 0.52,
            "total_1m_yi": 1.25,
            "total_5m_yi": 3.40,
            "items": [
                {
                    "code": "510300",
                    "name": "沪深300ETF华泰",
                    "index_group": "HS300",
                    "pct_30s": 0.44,
                    "pct_60s": 0.55,
                    "pct_chg": 0.80,
                    "vol_ratio": 3.2,
                    "vol_ratio_30s": 3.2,
                    "vol_ratio_1m": 2.9,
                    "vol_ratio_5m": 2.1,
                    "amount_30s_wan": 600.0,
                    "amount_1m_wan": 7500.0,
                    "amount_5m_wan": 20000.0,
                    "rel_premium_pct": 0.25,
                },
                {
                    "code": "510310",
                    "name": "沪深300ETF易方达",
                    "index_group": "HS300",
                    "pct_30s": 0.38,
                    "pct_60s": 0.49,
                    "pct_chg": 0.72,
                    "vol_ratio": 2.7,
                    "vol_ratio_30s": 2.7,
                    "vol_ratio_1m": 2.4,
                    "vol_ratio_5m": 1.8,
                    "amount_30s_wan": 500.0,
                    "amount_1m_wan": 5000.0,
                    "amount_5m_wan": 14000.0,
                    "rel_premium_pct": 0.20,
                },
            ],
        },
    )
    ok, _ = await notifier.send_alert(group_fast_res)
    assert ok is True
    c_res = sent[0]
    assert c_res["schema"] == "2.0"
    assert c_res["header"]["template"] == "red"
    assert len(_find_elements(c_res, "column_set")) >= 1
    charts = _find_elements(c_res, "chart")
    assert len(charts) == 1
    assert charts[0]["chart_spec"]["type"] == "bar"
    tables = _find_elements(c_res, "table")
    assert len(tables) == 1
    assert len(tables[0]["rows"]) == 2
    assert _extract_button_urls(c_res) == ["http://100.100.1.88:8765/?group=HS300"]

    # Cross-group VOLUME resonance (signal_track="volume") -> vol_ratio bar chart + 5m合计成交 + "/" URL
    cross_vol_res = group_fast_res.model_copy(
        update={
            "category": "CROSS_RESONANCE",
            "index_group": "ALL",
            "direction": "SELL",
            "metrics": {**group_fast_res.metrics, "signal_track": "volume"},
        }
    )
    await notifier.send_alert(cross_vol_res)
    c_vol = sent[1]
    assert c_vol["schema"] == "2.0"
    assert c_vol["header"]["template"] == "green"
    assert "5m合计成交" in json.dumps(c_vol, ensure_ascii=False)
    vol_charts = _find_elements(c_vol, "chart")
    assert len(vol_charts) == 1
    assert "放量倍数" in vol_charts[0]["chart_spec"]["title"]["text"]
    assert vol_charts[0]["chart_spec"]["data"]["values"][0]["val"] == 3.2
    assert _extract_button_urls(c_vol) == ["http://100.100.1.88:8765/"]

    # 60s-triggered BUY fast resonance with tiny -0.05% 30s pullback picks +0.55% 60s instead of negative 30s
    res_60s_pullback = group_fast_res.model_copy(
        update={
            "metrics": {
                **group_fast_res.metrics,
                "avg_pct_30s": -0.05,
                "avg_pct_60s": 0.55,
                "items": [
                    {**group_fast_res.metrics["items"][0], "pct_30s": -0.05, "pct_60s": 0.55},
                    {**group_fast_res.metrics["items"][1], "pct_30s": -0.04, "pct_60s": 0.50},
                ],
            }
        }
    )
    await notifier.send_alert(res_60s_pullback)
    c_pb = sent[2]
    assert _find_elements(c_pb, "chart")[0]["chart_spec"]["data"]["values"][0]["val"] == 0.55
    assert "+0.55%" in json.dumps(_find_elements(c_pb, "column_set")[0], ensure_ascii=False)

    # HEALTH alert card (no jump button, orange template)
    health_alert = AlertRecord(
        ts="2026-12-25 10:30:00",
        trade_date="2026-12-25",
        level="HEALTH",
        direction="NEUTRAL",
        category="SYSTEM",
        title="⚠️ 主行情源持续退化（已满 5 分钟）",
        summary="腾讯主行情暂不可用，已降级新浪",
        metrics={"degraded_code": "quote_degraded", "down_minutes": 5},
    )
    await notifier.send_alert(health_alert)
    c_health = sent[3]
    assert c_health["schema"] == "2.0"
    assert c_health["header"]["template"] == "orange"
    assert _extract_button_urls(c_health) == []


def test_api_feishu_test_endpoint_sends_card_v2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/feishu/test sends a complete Card 2.0 test card (KPI + table + VChart + jump button)."""
    test_db = Database(tmp_path / "api_test_card.db")
    test_db.set_config(
        "feishu",
        {
            "app_id": "cli_api",
            "app_secret": "sec_api_1234",
            "receive_id": "ou_api",
            "receive_id_type": "open_id",
            "web_base_url": "http://100.100.1.88:8765",
        },
    )
    sent: list[dict[str, Any]] = []
    svc = SentinelService(test_db, transport=_capture_feishu_transport(sent))
    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "service", svc)
    client = TestClient(main_module.app)

    res = client.post("/api/feishu/test")
    assert res.status_code == 200
    assert res.json() == {"ok": True, "error": ""}
    assert len(sent) == 1
    c_test = sent[0]
    assert c_test["schema"] == "2.0"
    assert c_test["header"]["template"] == "blue"
    assert len(_find_elements(c_test, "column_set")) >= 1
    assert len(_find_elements(c_test, "table")) == 1
    assert len(_find_elements(c_test, "chart")) == 1
    assert _extract_button_urls(c_test) == ["http://100.100.1.88:8765/"]
