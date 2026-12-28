from __future__ import annotations

import json
from datetime import datetime

import httpx
import pytest

from app.calendar_cn import SH_TZ
from app.db import Database
from app.engine.reports import build_close_report_card, build_preopen_share_report_card
from app.scheduler import SentinelService


def _tx_quote_body(codes_prices: list[tuple[str, str, float]], ts: str = "20261225100000") -> bytes:
    lines = []
    for mc, code, price in codes_prices:
        lines.append(
            f'v_{mc}="1~ETF{code}~{code}~{price:.3f}~4.000~4.000~10000~5000~5000'
            f'~{price:.3f}~100~0~0~0~0~0~0~0~0~{price + 0.001:.3f}~100~0~0~0~0~0~0~0~0'
            f'~~{ts}~0.000~0.00~{price:.3f}~{price:.3f}~{price:.3f}/10000/4000000~10000~400";'
        )
    return "\n".join(lines).encode("gbk")


def _sina_futures_body() -> bytes:
    def row(sym: str, name: str, price: float, pre: float) -> str:
        f = ["0"] * 50
        f[0] = f"{pre:.3f}"
        f[1] = f"{price:.3f}"
        f[2] = f"{pre:.3f}"
        f[3] = f"{price:.3f}"
        f[4] = "10000"
        f[6] = "50000"
        f[13] = f"{pre:.3f}"
        f[49] = name
        return f'var hq_str_nf_{sym}="{",".join(f)}";'

    return "\n".join(
        [
            row("IF0", "沪深300指数期货连续", 4000.0, 4000.0),
            row("IH0", "上证50指数期货连续", 2700.0, 2700.0),
            row("IC0", "中证500指数期货连续", 6200.0, 6200.0),
            row("IM0", "中证1000指数期货连续", 5800.0, 5800.0),
        ]
    ).encode("gbk")


def _seed_3d_baselines(db: Database, codes: list[str]) -> None:
    bars = []
    for d in ("2026-12-22", "2026-12-23", "2026-12-24"):
        for code in codes:
            bars.append((code, d, "10:00", 4.0, 4.0, 4.0, 4.0, 1_000_000, 4_000_000.0))
    db.upsert_minute_bars(bars)


@pytest.mark.asyncio
async def test_healthy_tencent_poll_has_empty_degraded_items_and_zero_eastmoney_calls(
    tmp_path,
) -> None:
    """Seam 1: Healthy Tencent polling makes 0 Eastmoney/Sina-ETF calls, emits [] degraded_items, and omits close report health footnote."""
    seen_etf_hosts: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert "eastmoney" not in request.url.host
        if "qt.gtimg.cn" in request.url.host:
            seen_etf_hosts.append(request.url.host)
            return httpx.Response(200, content=_tx_quote_body([("sh510300", "510300", 4.0)]))
        if "sinajs.cn" in request.url.host and "nf_IF0" in str(request.url):
            return httpx.Response(200, content=_sina_futures_body())
        seen_etf_hosts.append(request.url.host)
        return httpx.Response(404)

    db = Database(tmp_path / "healthy.db")
    db.set_config(
        "watchlist",
        [{"code": "510300", "name": "300ETF", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5}],
    )
    _seed_3d_baselines(db, ["510300"])
    svc = SentinelService(db, transport=httpx.MockTransport(handler))

    await svc.poll_once(now=datetime(2026, 12, 25, 10, 0, 0, tzinfo=SH_TZ))

    assert seen_etf_hosts == ["qt.gtimg.cn"]
    degraded = svc.build_degraded_items(now=datetime(2026, 12, 25, 10, 0, 0, tzinfo=SH_TZ))
    assert degraded == []

    close_card_clean = json.dumps(
        build_close_report_card(db, svc.detector.latest_quotes, {}, trade_date="2026-12-25", degraded_items=degraded),
        ensure_ascii=False,
    )
    assert "系统健康附注" not in close_card_clean
    assert "主力流" not in close_card_clean
    await svc.stop()


@pytest.mark.asyncio
async def test_quote_degraded_5m_pushes_once_per_day_excludes_lunch_and_recovers(tmp_path) -> None:
    """Seam 1+2: Primary quote fallback/missing >= 5 trading mins pushes 1 HEALTH alert (excluding lunch), no repeat, plus 1 recovery alert."""
    tx_ok = [False]
    feishu_messages: list[dict] = []

    sina_body = (
        'var hq_str_sh510300="沪深300ETF,4.000,4.000,4.010,4.020,3.990,4.009,4.010,1000000,4005000,'
        '100,4.009,0,0,0,0,0,0,0,0,100,4.010,0,0,0,0,0,0,0,0,2026-12-25,10:00:00,00";'
    ).encode("gbk")

    async def handler(request: httpx.Request) -> httpx.Response:
        assert "eastmoney" not in request.url.host
        if "qt.gtimg.cn" in request.url.host:
            if not tx_ok[0]:
                return httpx.Response(502)
            return httpx.Response(200, content=_tx_quote_body([("sh510300", "510300", 4.01)]))
        if "sinajs.cn" in request.url.host:
            if "nf_IF0" in str(request.url):
                return httpx.Response(200, content=_sina_futures_body())
            return httpx.Response(200, content=sina_body)
        if "open.feishu.cn" in request.url.host:
            if request.url.path.endswith("/tenant_access_token/internal"):
                return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200})
            feishu_messages.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"code": 0, "data": {"message_id": f"m{len(feishu_messages)}"}})
        return httpx.Response(404)

    db = Database(tmp_path / "quote_deg.db")
    db.set_config(
        "watchlist",
        [{"code": "510300", "name": "300ETF", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5}],
    )
    db.set_config(
        "feishu",
        {"app_id": "cli_a", "app_secret": "sec_a", "receive_id": "ou_a", "receive_id_type": "open_id"},
    )
    _seed_3d_baselines(db, ["510300"])
    svc = SentinelService(db, transport=httpx.MockTransport(handler))

    sse_events: list[tuple[str, dict]] = []
    async with svc.broadcaster.subscribe() as sub_q:
        # 11:27:00 Tencent fails -> Sina fallback begins
        await svc.poll_once(now=datetime(2026, 12, 25, 11, 27, 0, tzinfo=SH_TZ))
        # 13:01:00 -> only 4 trading minutes (3m morning + 1m afternoon, lunch excluded!) -> NO alert yet
        await svc.poll_once(now=datetime(2026, 12, 25, 13, 1, 0, tzinfo=SH_TZ))
        assert len(feishu_messages) == 0
        assert db.get_alerts(level="HEALTH") == []

        # 13:02:00 -> reaches exactly 5 trading minutes -> 1 HEALTH alert + 1 Feishu push
        await svc.poll_once(now=datetime(2026, 12, 25, 13, 2, 0, tzinfo=SH_TZ))
        await svc.drain_pending_pushes()
        assert len(feishu_messages) == 1
        alerts = db.get_alerts(level="HEALTH")
        assert len(alerts) == 1
        assert alerts[0]["category"] == "SYSTEM"
        assert alerts[0]["pushed"] is True
        assert alerts[0]["metrics"].get("degraded_code") == "quote_degraded"

        # 13:05:00 still degraded -> NO duplicate alert today
        await svc.poll_once(now=datetime(2026, 12, 25, 13, 5, 0, tzinfo=SH_TZ))
        await svc.drain_pending_pushes()
        assert len(feishu_messages) == 1

        # 13:06:00 Tencent recovers -> 1 recovery HEALTH alert + 1 Feishu push
        tx_ok[0] = True
        await svc.poll_once(now=datetime(2026, 12, 25, 13, 6, 0, tzinfo=SH_TZ))
        await svc.drain_pending_pushes()
        assert len(feishu_messages) == 2
        alerts_after = db.get_alerts(level="HEALTH")
        assert len(alerts_after) == 2
        assert "恢复" in alerts_after[0]["title"]

        # 13:07:00 still healthy -> NO extra recovery alert
        await svc.poll_once(now=datetime(2026, 12, 25, 13, 7, 0, tzinfo=SH_TZ))
        assert len(feishu_messages) == 2

        while not sub_q.empty():
            sse_events.append(sub_q.get_nowait())

    alert_sse = [payload for evt, payload in sse_events if evt == "alert"]
    assert len(alert_sse) == 2
    await svc.stop()


@pytest.mark.asyncio
async def test_baseline_insufficient_waits_for_backfill_respects_mute_and_recovers(tmp_path) -> None:
    """Seam 2: baseline_insufficient skips while backfill_status=='running', respects mute, pushes once/day when unmuted, and notifies on recovery."""
    feishu_messages: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert "eastmoney" not in request.url.host
        if "qt.gtimg.cn" in request.url.host:
            return httpx.Response(200, content=_tx_quote_body([("sh510300", "510300", 4.0)]))
        if "open.feishu.cn" in request.url.host:
            if request.url.path.endswith("/tenant_access_token/internal"):
                return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200})
            feishu_messages.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"code": 0, "data": {"message_id": f"m{len(feishu_messages)}"}})
        return httpx.Response(404)

    db = Database(tmp_path / "base_health.db")
    db.set_config(
        "watchlist",
        [{"code": "510300", "name": "300ETF", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5}],
    )
    db.set_config(
        "feishu",
        {"app_id": "cli_a", "app_secret": "sec_a", "receive_id": "ou_a", "receive_id_type": "open_id"},
    )
    svc = SentinelService(db, transport=httpx.MockTransport(handler))

    # 1) Cold-start guard: backfill_status == "running" -> must NOT alert yet
    svc.backfill_status = "running"
    await svc.poll_once(now=datetime(2026, 12, 25, 9, 30, 0, tzinfo=SH_TZ))
    assert db.get_alerts(level="HEALTH") == []
    assert len(feishu_messages) == 0

    # 2) Backfill fails while muted -> persists HEALTH alert with push_error='muted' and 0 Feishu HTTP calls
    db.set_config("mute_state", {"muted_until": datetime(2026, 12, 25, 11, 0, 0, tzinfo=SH_TZ).isoformat()})
    svc.backfill_status = "error: timeout"
    await svc.poll_once(now=datetime(2026, 12, 25, 9, 31, 0, tzinfo=SH_TZ))
    day1_alerts = db.get_alerts(trade_date="2026-12-25", level="HEALTH")
    assert len(day1_alerts) == 1
    assert day1_alerts[0]["pushed"] is False
    assert day1_alerts[0]["push_error"] == "muted"
    assert day1_alerts[0]["metrics"].get("degraded_code") == "baseline_insufficient"
    assert len(feishu_messages) == 0

    # 3) Next trading day (2026-12-28) unmuted, still <3 days -> pushes 1 Feishu alert, no duplicate on next poll
    svc.backfill_status = "done"
    await svc.poll_once(now=datetime(2026, 12, 28, 9, 35, 0, tzinfo=SH_TZ))
    await svc.poll_once(now=datetime(2026, 12, 28, 9, 36, 0, tzinfo=SH_TZ))
    await svc.drain_pending_pushes()
    assert len(feishu_messages) == 1

    # 4) Populate 3+ historical days -> recovery HEALTH alert + Feishu push
    _seed_3d_baselines(db, ["510300"])
    svc.detector.invalidate_baselines()
    await svc.poll_once(now=datetime(2026, 12, 28, 9, 37, 0, tzinfo=SH_TZ))
    await svc.drain_pending_pushes()
    assert len(feishu_messages) == 2
    day2_alerts = db.get_alerts(trade_date="2026-12-28", level="HEALTH")
    assert len(day2_alerts) == 2
    assert "恢复" in day2_alerts[0]["title"]
    await svc.stop()


@pytest.mark.asyncio
async def test_degraded_items_lifecycle_and_preopen_report_szse_dropped_footnote(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seam 1: All 3 core degraded_items appear in /api/live, /api/health, SSE snapshot, clear when resolved; 08:45 card surfaces szse_dropped_reason."""
    from fastapi.testclient import TestClient

    import app.main as main_module

    feishu_hits = 0
    mode = {"tx_ok": False, "tx_complete": False}

    sina_body = (
        'var hq_str_sh510300="沪深300ETF,4.000,4.000,4.010,4.020,3.990,4.009,4.010,1000000,4005000,'
        '100,4.009,0,0,0,0,0,0,0,0,100,4.010,0,0,0,0,0,0,0,0,2026-12-25,10:00:00,00";\n'
        'var hq_str_sh000300="沪深300,4000,4000,4010,4020,3990,0,0,1000,4000000,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,2026-12-25,10:00:00,00";'
    ).encode("gbk")

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal feishu_hits
        assert "eastmoney" not in request.url.host
        if "qt.gtimg.cn" in request.url.host:
            if not mode["tx_ok"]:
                return httpx.Response(502)
            rows = [("sh510300", "510300", 4.01)]
            if mode["tx_complete"]:
                rows.append(("sz159919", "159919", 4.10))
            return httpx.Response(200, content=_tx_quote_body(rows))
        if "sinajs.cn" in request.url.host:
            if "nf_IF0" in str(request.url):
                return httpx.Response(200, content=_sina_futures_body())
            return httpx.Response(200, content=sina_body)
        if "open.feishu.cn" in request.url.host:
            feishu_hits += 1
            return httpx.Response(200, json={"code": 0, "data": {}})
        return httpx.Response(404)

    test_db = Database(tmp_path / "degraded_items.db")
    test_db.set_config(
        "watchlist",
        [
            {"code": "510300", "name": "300ETF华泰", "exchange": "SH", "index_group": "HS300", "enabled": True, "weight": 1.5},
            {"code": "159919", "name": "300ETF嘉实", "exchange": "SZ", "index_group": "HS300", "enabled": True, "weight": 1.0},
        ],
    )
    test_db.set_config(
        "feishu",
        {"app_id": "cli_a", "app_secret": "sec_a", "receive_id": "ou_a", "receive_id_type": "open_id"},
    )
    test_db.upsert_daily_shares(
        [
            {
                "trade_date": "2026-12-24",
                "code": "510300",
                "name": "300ETF华泰",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5000000.0,
                "share_change_wan": 0.0,
                "close_price": 0.0,
                "pct_chg": 0.0,
                "turnover_yi": 0.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-23",
                "code": "159919",
                "name": "300ETF嘉实",
                "exchange": "SZ",
                "index_group": "HS300",
                "total_shares_wan": 2000000.0,
                "share_change_wan": 0.0,
                "close_price": 4.1,
                "pct_chg": 0.1,
                "turnover_yi": 10.0,
                "est_net_flow_yi": 0.0,
                "source": "szse_official",
            },
        ]
    )

    fixed_now = datetime(2026, 12, 25, 10, 5, 0, tzinfo=SH_TZ)
    monkeypatch.setattr("app.scheduler.now_cn", lambda: fixed_now)
    monkeypatch.setattr("app.main.now_cn", lambda: fixed_now)

    svc = SentinelService(test_db, transport=httpx.MockTransport(handler))
    svc.backfill_status = "running"
    svc.last_share_sync = {
        "szse_dropped_reason": "non_trading_day",
        "szse_raw_date": "2026-12-26",
    }
    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "service", svc)

    async with svc.broadcaster.subscribe() as sub_q:
        await svc.poll_once(now=fixed_now)
        sse_evt, sse_payload = sub_q.get_nowait()

    assert sse_evt == "snapshot"
    sse_codes = {item["code"] for item in sse_payload["degraded_items"]}
    assert sse_codes == {
        "baseline_insufficient",
        "quote_degraded",
        "shares_attention",
    }
    assert feishu_hits == 0

    client = TestClient(main_module.app)
    live_items = {i["code"]: i for i in client.get("/api/live").json()["degraded_items"]}
    health_items = {i["code"]: i for i in client.get("/api/health").json()["degraded_items"]}
    assert set(live_items.keys()) == sse_codes
    assert set(health_items.keys()) == sse_codes
    assert "159919" in live_items["quote_degraded"]["detail"]
    assert "新浪" in live_items["quote_degraded"]["detail"]
    assert "非交易日 2026-12-26" in live_items["shares_attention"]["detail"]

    # 08:45 pre-open report card surfaces formatted szse_dropped_reason + szse_raw_date
    preopen_card, _ = build_preopen_share_report_card(test_db, last_share_sync=svc.last_share_sync)
    assert "非交易日 2026-12-26" in json.dumps(preopen_card, ensure_ascii=False)

    # Resolve all 3 conditions
    _seed_3d_baselines(test_db, ["510300", "159919"])
    svc.detector.invalidate_baselines()
    test_db.upsert_daily_shares(
        [
            {
                "trade_date": "2026-12-24",
                "code": "510300",
                "name": "300ETF华泰",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5000000.0,
                "share_change_wan": 0.0,
                "close_price": 4.01,
                "pct_chg": 0.2,
                "turnover_yi": 50.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-24",
                "code": "159919",
                "name": "300ETF嘉实",
                "exchange": "SZ",
                "index_group": "HS300",
                "total_shares_wan": 2050000.0,
                "share_change_wan": 0.0,
                "close_price": 4.12,
                "pct_chg": 0.2,
                "turnover_yi": 12.0,
                "est_net_flow_yi": 0.0,
                "source": "szse_official",
            },
        ]
    )
    svc.last_share_sync = {"sse_date": "2026-12-24", "szse_date": "2026-12-24"}
    mode["tx_ok"] = True
    mode["tx_complete"] = True
    await svc.poll_once(now=datetime(2026, 12, 25, 10, 6, 0, tzinfo=SH_TZ))

    assert client.get("/api/live").json()["degraded_items"] == []
    assert client.get("/api/health").json()["degraded_items"] == []
    assert feishu_hits == 0
    await svc.stop()


def test_szse_preclose_rollover_suppressed_when_synced_and_formatted_in_chinese(
    tmp_path: Path,
) -> None:
    """Expected pre-close SZSE rollover on trading day T should not raise shares_attention when SZ is already synced to T-1; lagging or bogus future dates must still alert in Chinese."""
    from app.engine.reports import format_szse_dropped_detail

    assert (
        format_szse_dropped_detail(
            {
                "szse_dropped_reason": "after_latest_closed_trading_day:2026-12-25",
                "szse_raw_date": "2026-12-28",
            }
        )
        == "未收盘或超前日期 2026-12-28，最近已收盘日 2026-12-25"
    )
    assert (
        format_szse_dropped_detail(
            {
                "szse_dropped_reason": "invalid_calendar_date",
                "szse_raw_date": "2026-02-30",
            }
        )
        == "非法日历日期 2026-02-30"
    )

    test_db = Database(tmp_path / "szse_rollover.db")
    test_db.set_config(
        "watchlist",
        [
            {
                "code": "510300",
                "name": "300ETF华泰",
                "exchange": "SH",
                "index_group": "HS300",
                "enabled": True,
                "weight": 1.5,
            },
            {
                "code": "159919",
                "name": "300ETF嘉实",
                "exchange": "SZ",
                "index_group": "HS300",
                "enabled": True,
                "weight": 1.3,
            },
        ],
    )
    _seed_3d_baselines(test_db, ["510300", "159919"])
    test_db.upsert_daily_shares(
        [
            {
                "trade_date": "2026-12-24",
                "code": "510300",
                "name": "300ETF华泰",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5000000.0,
                "share_change_wan": 0.0,
                "close_price": 4.00,
                "pct_chg": 0.0,
                "turnover_yi": 50.0,
                "est_net_flow_yi": 0.0,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-25",
                "code": "510300",
                "name": "300ETF华泰",
                "exchange": "SH",
                "index_group": "HS300",
                "total_shares_wan": 5010000.0,
                "share_change_wan": 10000.0,
                "close_price": 4.02,
                "pct_chg": 0.5,
                "turnover_yi": 52.0,
                "est_net_flow_yi": 4.02,
                "source": "sse_official",
            },
            {
                "trade_date": "2026-12-24",
                "code": "159919",
                "name": "300ETF嘉实",
                "exchange": "SZ",
                "index_group": "HS300",
                "total_shares_wan": 2000000.0,
                "share_change_wan": 0.0,
                "close_price": 4.10,
                "pct_chg": 0.0,
                "turnover_yi": 10.0,
                "est_net_flow_yi": 0.0,
                "source": "szse_official",
            },
        ]
    )

    svc = SentinelService(test_db)
    svc.backfill_status = "done"
    rollover_sync = {
        "sse_date": "2026-12-25",
        "szse_date": "",
        "szse_raw_date": "2026-12-28",
        "szse_dropped_reason": "after_latest_closed_trading_day:2026-12-25",
    }
    svc.last_share_sync = rollover_sync
    mon_preopen = datetime(2026, 12, 28, 8, 45, 0, tzinfo=SH_TZ)
    mon_intraday = datetime(2026, 12, 28, 14, 15, 0, tzinfo=SH_TZ)
    mon_postclose = datetime(2026, 12, 28, 15, 10, 0, tzinfo=SH_TZ)

    # Case 1: SZ is lagging (only 2026-12-24 in DB < 2026-12-25) -> MUST alert in Chinese
    lag_items = {i["code"]: i for i in svc.build_degraded_items(now=mon_intraday)}
    assert "shares_attention" in lag_items
    assert "未收盘或超前日期 2026-12-28，最近已收盘日 2026-12-25" in lag_items["shares_attention"]["detail"]
    assert "after_latest_closed_trading_day" not in lag_items["shares_attention"]["detail"]

    lag_card, _ = build_preopen_share_report_card(
        test_db, last_share_sync=rollover_sync, now=mon_preopen
    )
    lag_card_text = json.dumps(lag_card, ensure_ascii=False)
    assert "未收盘或超前日期 2026-12-28，最近已收盘日 2026-12-25" in lag_card_text
    assert "after_latest_closed_trading_day" not in lag_card_text

    # Case 2: SZ is synced through 2026-12-25 -> expected T-day pre-close rollover is suppressed all day
    test_db.upsert_daily_shares(
        [
            {
                "trade_date": "2026-12-25",
                "code": "159919",
                "name": "300ETF嘉实",
                "exchange": "SZ",
                "index_group": "HS300",
                "total_shares_wan": 2005000.0,
                "share_change_wan": 5000.0,
                "close_price": 4.12,
                "pct_chg": 0.4,
                "turnover_yi": 11.0,
                "est_net_flow_yi": 2.06,
                "source": "szse_official",
            }
        ]
    )
    for ts in (mon_preopen, mon_intraday, mon_postclose):
        items = {i["code"]: i for i in svc.build_degraded_items(now=ts)}
        assert "shares_attention" not in items

    ok_card, _ = build_preopen_share_report_card(
        test_db, last_share_sync=rollover_sync, now=mon_preopen
    )
    assert "深市快照防护" not in json.dumps(ok_card, ensure_ascii=False)

    # Case 3: Bogus future date (2026-12-29 on 2026-12-28) -> MUST still alert even if 2026-12-25 is synced
    svc.last_share_sync = {
        "sse_date": "2026-12-25",
        "szse_date": "",
        "szse_raw_date": "2026-12-29",
        "szse_dropped_reason": "after_latest_closed_trading_day:2026-12-25",
    }
    future_items = {i["code"]: i for i in svc.build_degraded_items(now=mon_intraday)}
    assert "shares_attention" in future_items
    assert (
        "未收盘或超前日期 2026-12-29，最近已收盘日 2026-12-25"
        in future_items["shares_attention"]["detail"]
    )
