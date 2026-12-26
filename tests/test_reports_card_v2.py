from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.db import Database
from app.engine.reports import build_close_report_card, build_preopen_share_report_card
from app.models import RealtimeQuote
from app.scheduler import SentinelService


def _find_elements(card: dict[str, Any], tag: str) -> list[dict[str, Any]]:
    return [el for el in card.get("body", {}).get("elements", []) if el.get("tag") == tag]


def _extract_button_urls(card: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for btn in _find_elements(card, "button"):
        for beh in btn.get("behaviors", []):
            if beh.get("type") == "open_url" and beh.get("default_url"):
                urls.append(beh["default_url"])
    return urls


def test_close_report_card_v2_kpis_chart_table_panels_and_empty_degradation(tmp_path: Path) -> None:
    """15:10 close report emits Card 2.0 with KPIs, VChart bar, aligned table, collapsed replay/health panels, and / button."""
    db = Database(tmp_path / "close_v2.db")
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
    db.insert_alert(
        {
            "ts": "2026-12-25 10:15:24",
            "trade_date": "2026-12-25",
            "level": "STRONG",
            "direction": "BUY",
            "category": "FAST_RESONANCE",
            "index_group": "HS300",
            "codes": ["510300", "510310"],
            "title": "【极速共振·HS300】2只同步极速急拉",
            "summary": "急拉",
            "metrics": {},
        }
    )

    quotes = [
        RealtimeQuote(
            code="510300",
            name="沪深300ETF华泰柏瑞",
            exchange="SH",
            index_group="HS300",
            price=4.120,
            pct_chg=1.25,
            amount=6_500_000_000.0,
            rel_premium_pct=0.18,
        ),
        RealtimeQuote(
            code="588000",
            name="科创50ETF华夏",
            exchange="SH",
            index_group="STAR50",
            price=1.050,
            pct_chg=-0.65,
            amount=3_200_000_000.0,
            rel_premium_pct=-0.12,
        ),
    ]
    benchmarks = {
        "SSE": {"price": 3420.5, "pct_chg": 0.45},
        "HS300": {"price": 4020.0, "pct_chg": 1.07},
    }
    degraded = [{"code": "quote_degraded", "label": "行情降级新浪", "detail": "腾讯主行情暂不可用"}]

    card = build_close_report_card(
        db, quotes, benchmarks, trade_date="2026-12-25", degraded_items=degraded
    )
    assert card["schema"] == "2.0"
    assert card["header"]["template"] == "blue"
    col_sets = _find_elements(card, "column_set")
    assert len(col_sets) >= 1
    assert len(col_sets[0]["columns"]) == 4

    charts = _find_elements(card, "chart")
    assert len(charts) == 1
    assert charts[0]["preview"] is True
    assert charts[0]["chart_spec"]["type"] == "bar"
    assert len(charts[0]["chart_spec"]["data"]["values"]) == 2

    tables = _find_elements(card, "table")
    assert len(tables) == 1
    assert len(tables[0]["columns"]) == 5
    assert [c["name"] for c in tables[0]["columns"]] == ["etf", "pct", "turnover", "prem", "est_flow"]
    assert len(tables[0]["rows"]) == 2

    card_text = json.dumps(card, ensure_ascii=False)
    for forbidden in ("主力净流", "东财", "已过期"):
        assert forbidden not in card_text

    panels = _find_elements(card, "collapsible_panel")
    assert len(panels) == 2
    assert all(p["expanded"] is False for p in panels)
    panels_text = json.dumps(panels, ensure_ascii=False)
    assert "今日盘中异动回放" in panels_text
    assert "系统健康附注" in panels_text

    assert _extract_button_urls(card) == ["http://100.100.1.88:8765/"]

    # Empty quotes + cleared web_base_url -> omits chart, table, health panel, and button gracefully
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
    empty_card = build_close_report_card(db, [], {}, trade_date="2026-12-25", degraded_items=[])
    assert empty_card["schema"] == "2.0"
    assert _find_elements(empty_card, "chart") == []
    assert _extract_button_urls(empty_card) == []
    assert "系统健康附注" not in json.dumps(empty_card, ensure_ascii=False)


def test_preopen_share_report_card_v2_chart_table_isolation_and_shares_url(tmp_path: Path) -> None:
    """08:45 preopen report emits Card 2.0 with red/green VChart bar, aligned table with status isolation, collapsed strong alerts, and /shares button."""
    db = Database(tmp_path / "preopen_v2.db")
    db.set_config(
        "watchlist",
        [
            {"code": "510300", "name": "沪深300ETF华泰", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5},
            {"code": "588000", "name": "科创50ETF华夏", "exchange": "SH", "index_group": "STAR50", "enabled": True, "weight": 1.1},
            {"code": "159919", "name": "沪深300ETF嘉实", "exchange": "SZ", "index_group": "HS300", "enabled": True, "weight": 1.3},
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
    # 510300: contiguous (+40.0 yi); 588000: contiguous (-10.0 yi); 159919: missing on 12-25 (SZ lag)
    db.upsert_daily_shares(
        [
            {"trade_date": "2026-12-24", "code": "510300", "name": "沪深300ETF华泰", "exchange": "SH", "index_group": "HS300", "total_shares_wan": 5000000.0, "share_change_wan": 0.0, "close_price": 4.0, "pct_chg": 0.0, "turnover_yi": 50.0, "est_net_flow_yi": 0.0, "source": "sse_official"},
            {"trade_date": "2026-12-25", "code": "510300", "name": "沪深300ETF华泰", "exchange": "SH", "index_group": "HS300", "total_shares_wan": 5100000.0, "share_change_wan": 0.0, "close_price": 4.0, "pct_chg": 0.5, "turnover_yi": 60.0, "est_net_flow_yi": 0.0, "source": "sse_official"},
            {"trade_date": "2026-12-24", "code": "588000", "name": "科创50ETF华夏", "exchange": "SH", "index_group": "STAR50", "total_shares_wan": 2000000.0, "share_change_wan": 0.0, "close_price": 1.0, "pct_chg": 0.0, "turnover_yi": 20.0, "est_net_flow_yi": 0.0, "source": "sse_official"},
            {"trade_date": "2026-12-25", "code": "588000", "name": "科创50ETF华夏", "exchange": "SH", "index_group": "STAR50", "total_shares_wan": 1900000.0, "share_change_wan": 0.0, "close_price": 1.0, "pct_chg": -0.5, "turnover_yi": 18.0, "est_net_flow_yi": 0.0, "source": "sse_official"},
            {"trade_date": "2026-12-24", "code": "159919", "name": "沪深300ETF嘉实", "exchange": "SZ", "index_group": "HS300", "total_shares_wan": 2000000.0, "share_change_wan": 0.0, "close_price": 4.1, "pct_chg": 0.0, "turnover_yi": 15.0, "est_net_flow_yi": 0.0, "source": "szse_official"},
        ]
    )
    db.insert_alert(
        {
            "ts": "2026-12-25 14:20:00",
            "trade_date": "2026-12-25",
            "level": "STRONG",
            "direction": "BUY",
            "category": "GROUP_RESONANCE",
            "index_group": "HS300",
            "codes": ["510300"],
            "title": "沪深300强共振护盘",
            "summary": "护盘",
            "metrics": {},
        }
    )

    card, td = build_preopen_share_report_card(
        db,
        last_share_sync={"szse_dropped_reason": "non_trading_day", "szse_raw_date": "2026-12-26"},
    )
    assert td == "2026-12-25"
    assert card["schema"] == "2.0"
    assert card["header"]["template"] == "red"  # +40 - 10 = +30.0 yi -> 显著净申购 -> red
    assert len(_find_elements(card, "column_set")) >= 1

    charts = _find_elements(card, "chart")
    assert len(charts) == 1
    assert charts[0]["preview"] is True
    assert charts[0]["chart_spec"]["type"] == "bar"
    assert len(charts[0]["chart_spec"]["data"]["values"]) == 2

    tables = _find_elements(card, "table")
    assert len(tables) == 1
    assert len(tables[0]["rows"]) == 3
    table_text = json.dumps(tables[0], ensure_ascii=False)
    assert "深市未更新/缺失" in table_text

    panels = _find_elements(card, "collapsible_panel")
    assert len(panels) == 1
    assert panels[0]["expanded"] is False
    assert "交叉印证" in json.dumps(panels[0], ensure_ascii=False)

    assert "非交易日 2026-12-26" in json.dumps(card, ensure_ascii=False)
    assert _extract_button_urls(card) == ["http://100.100.1.88:8765/shares"]

    # When no valid single-day delta exists (first day only) -> omits chart cleanly
    first_card, _ = build_preopen_share_report_card(db, target_date="2026-12-24")
    assert first_card["schema"] == "2.0"
    assert _find_elements(first_card, "chart") == []
    assert "首日基准" in json.dumps(first_card, ensure_ascii=False)

    # When web_base_url is explicitly cleared -> omits /shares button on preopen card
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
    no_btn_card, _ = build_preopen_share_report_card(db)
    assert _extract_button_urls(no_btn_card) == []

    # When >10 rows exist (e.g., 12 ETFs), table.page_size must clamp to Feishu Card 2.0 max (10)
    many_quotes = [
        RealtimeQuote(
            code=f"5103{i:02d}",
            name=f"宽基ETF{i}",
            exchange="SH",
            index_group="HS300",
            price=4.0,
            pct_chg=0.2 * (i - 5),
            amount=(20 - i) * 100_000_000.0,
        )
        for i in range(12)
    ]
    many_card = build_close_report_card(db, many_quotes, {}, trade_date="2026-12-25")
    many_tables = _find_elements(many_card, "table")
    assert len(many_tables) == 1
    assert 1 <= many_tables[0]["page_size"] <= 10
    assert len(many_tables[0]["rows"]) == 12


def test_rest_report_endpoints_push_card_v2_over_mock_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/reports/close and /api/reports/preopen deliver valid Card 2.0 JSON to Feishu im/v1/messages."""
    sent_cards: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200})
        if request.url.path.endswith("/im/v1/messages"):
            body = json.loads(request.content.decode("utf-8"))
            sent_cards.append(json.loads(body["content"]))
            return httpx.Response(200, json={"code": 0, "data": {"message_id": f"m{len(sent_cards)}"}})
        if "qt.gtimg.cn" in request.url.host:
            txt = 'v_sh510300="1~沪深300ETF~510300~4.100~4.000~4.000~10000~5000~5000~4.100~100~0~0~0~0~0~0~0~0~4.101~100~0~0~0~0~0~0~0~0~~20261225150000~0.100~2.50~4.120~3.990~4.100/10000/410000000~10000~41000";'
            return httpx.Response(200, content=txt.encode("gbk"))
        assert "eastmoney" not in request.url.host
        if "sse.com.cn" in request.url.host:
            return httpx.Response(200, json={"result": []})
        return httpx.Response(200, json={"code": 0, "data": {}})

    db = Database(tmp_path / "rest_reports.db")
    db.set_config(
        "watchlist",
        [{"code": "510300", "name": "沪深300ETF华泰", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5}],
    )
    db.set_config(
        "feishu",
        {
            "app_id": "cli_r",
            "app_secret": "sec_r",
            "receive_id": "ou_r",
            "receive_id_type": "open_id",
            "web_base_url": "http://100.100.1.88:8765",
        },
    )
    db.upsert_daily_shares(
        [
            {"trade_date": "2026-12-24", "code": "510300", "name": "沪深300ETF华泰", "exchange": "SH", "index_group": "HS300", "total_shares_wan": 5000000.0, "share_change_wan": 0.0, "close_price": 4.0, "pct_chg": 0.0, "turnover_yi": 40.0, "est_net_flow_yi": 0.0, "source": "sse_official"},
            {"trade_date": "2026-12-25", "code": "510300", "name": "沪深300ETF华泰", "exchange": "SH", "index_group": "HS300", "total_shares_wan": 5050000.0, "share_change_wan": 0.0, "close_price": 4.1, "pct_chg": 2.5, "turnover_yi": 50.0, "est_net_flow_yi": 0.0, "source": "sse_official"},
        ]
    )

    svc = SentinelService(db, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(main_module, "db", db)
    monkeypatch.setattr(main_module, "service", svc)
    client = TestClient(main_module.app)

    r_close = client.post("/api/reports/close")
    assert r_close.status_code == 200
    assert r_close.json()["pushed"] is True

    r_preopen = client.post("/api/reports/preopen")
    assert r_preopen.status_code == 200
    assert r_preopen.json()["pushed"] is True

    assert len(sent_cards) == 2
    close_sent, preopen_sent = sent_cards
    assert close_sent["schema"] == "2.0"
    assert len(_find_elements(close_sent, "column_set")) >= 1
    assert len(_find_elements(close_sent, "chart")) == 1
    assert len(_find_elements(close_sent, "table")) == 1
    assert 1 <= _find_elements(close_sent, "table")[0]["page_size"] <= 10
    assert _extract_button_urls(close_sent) == ["http://100.100.1.88:8765/"]

    assert preopen_sent["schema"] == "2.0"
    assert len(_find_elements(preopen_sent, "column_set")) >= 1
    assert len(_find_elements(preopen_sent, "chart")) == 1
    assert len(_find_elements(preopen_sent, "table")) == 1
    assert 1 <= _find_elements(preopen_sent, "table")[0]["page_size"] <= 10
    assert _extract_button_urls(preopen_sent) == ["http://100.100.1.88:8765/shares"]
