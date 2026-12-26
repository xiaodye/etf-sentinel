from __future__ import annotations

import json

import httpx
import pytest

import app.fetchers.klines as klines_mod
from app.fetchers._sources import reset_eastmoney_cooldown
from app.fetchers.klines import fetch_single_kline_series
from app.models import WatchlistItem

ETF_300 = WatchlistItem(
    code="510300",
    name="沪深300ETF华泰柏瑞",
    exchange="SH",
    index_group="HS300",
    enabled=True,
    weight=1.5,
)


@pytest.fixture(autouse=True)
def _clear_kline_cache() -> None:
    klines_mod._KLINE_CACHE.clear()
    reset_eastmoney_cooldown()


@pytest.mark.asyncio
async def test_daily_kline_uses_tencent_primary_and_patches_2dec_qfqday_with_qt_3dec() -> None:
    em_called = False
    tx_payload = {
        "code": 0,
        "msg": "",
        "data": {
            "sh510300": {
                "qfqday": [
                    ["2026-12-08", "4.060", "4.088", "4.100", "4.045", "8590663.000"],
                    ["2026-12-09", "4.071", "4.069", "4.080", "4.056", "5166145.000"],
                    ["2026-12-10", "4.076", "4.093", "4.135", "4.069", "8300363.000"],
                    # Live intraday qfqday row rounded to 2 decimals by Tencent
                    ["2026-12-11", "4.06", "4.07", "4.08", "4.03", "10973909"],
                ],
                "qt": {
                    "sh510300": [
                        "1",
                        "沪深300ETF华泰柏瑞",
                        "510300",
                        "4.067",  # [3] exact 3-decimal close
                        "4.093",  # [4] pre_close
                        "4.060",  # [5] exact 3-decimal open
                        "10973909",
                        "6155971",
                        "4817938",
                        *["0"] * 21,
                        "20261211161456",  # [30] timestamp matching 2026-12-11
                        "-0.026",
                        "-0.64",  # [32] pct_chg
                        "4.075",  # [33] exact 3-decimal high
                        "4.025",  # [34] exact 3-decimal low
                        "4.067/10973909/4444856259",  # [35] exact yuan turnover
                        "10973909",
                        "444486",
                    ]
                },
            }
        },
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal em_called
        if "eastmoney" in request.url.host:
            em_called = True
            return httpx.Response(503)
        if "gtimg" in request.url.host:
            param = request.url.params.get("param", "")
            assert len(param.split(",")) == 6, f"fqkline param must have 6 comma segments: {param}"
            return httpx.Response(200, content=json.dumps(tx_payload).encode("utf-8"))
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        bars = await fetch_single_kline_series(
            client,
            ETF_300,
            period="1d",
            limit=60,
            share_flow_map={"2026-12-11": 18.5},
        )

    assert em_called is False, "Tencent is primary for K-lines; Eastmoney should not be hit first"
    assert len(bars) == 4
    last = bars[-1]
    assert last["time"] == "2026-12-11"
    assert last["open"] == 4.060
    assert last["close"] == 4.067
    assert last["high"] == 4.075
    assert last["low"] == 4.025
    assert last["pct_chg"] == -0.64
    assert last["amount_yi"] == 44.45
    assert last["net_flow_yi"] == 18.5


@pytest.mark.asyncio
async def test_minute_kline_falls_back_to_tencent_mkline() -> None:
    tx_payload = {
        "code": 0,
        "msg": "",
        "data": {
            "sh510300": {
                "m5": [
                    ["202612101440", "4.090", "4.095", "4.098", "4.088", "100000", {}, "1.5"],
                    ["202612101445", "4.095", "4.105", "4.108", "4.094", "200000", {}, "3.0"],
                ]
            }
        },
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        if "eastmoney" in request.url.host:
            return httpx.Response(503, text="upstream down")
        if "gtimg" in request.url.host:
            return httpx.Response(200, content=json.dumps(tx_payload).encode("utf-8"))
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        bars = await fetch_single_kline_series(client, ETF_300, period="5m", limit=60)

    assert len(bars) == 2
    assert bars[0]["time"] == "2026-12-10 14:40"
    assert bars[1]["time"] == "2026-12-10 14:45"
    assert bars[1]["close"] == 4.105
    assert bars[1]["pct_chg"] == pytest.approx(0.24, abs=0.02)


@pytest.mark.asyncio
async def test_history_minute_and_daily_fall_back_to_tencent() -> None:
    from app.fetchers.history import fetch_5day_minute_bars, fetch_daily_klines

    tx_min = {
        "data": {
            "sh510300": {
                "data": {
                    "date": "20261210",
                    "data": [
                        "0930 4.076 1000 407600.0",
                        "0931 4.080 2500 1019600.0",
                        "1505 4.093 3000 1224250.0",
                    ],
                }
            }
        }
    }
    tx_day = {
        "data": {
            "sh000300": {
                "day": [
                    ["2026-12-09", "3980.0", "3995.0", "4000.0", "3970.0", "100000"],
                    ["2026-12-10", "4000.0", "4016.95", "4020.0", "3990.0", "120000"],
                ]
            }
        }
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        if "eastmoney" in request.url.host:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        if "minute/query" in str(request.url):
            return httpx.Response(200, content=json.dumps(tx_min).encode("utf-8"))
        if "fqkline/get" in str(request.url):
            param = request.url.params.get("param", "")
            # Simulate real Tencent fqkline API rejecting 5-segment param without trailing comma
            if len(param.split(",")) < 6:
                return httpx.Response(
                    200,
                    content=json.dumps(
                        {"code": 1, "msg": "bad params", "data": {"sh000300": {"version": "16"}}}
                    ).encode("utf-8"),
                )
            return httpx.Response(200, content=json.dumps(tx_day).encode("utf-8"))
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        min_rows = await fetch_5day_minute_bars(client, ETF_300)
        day_rows = await fetch_daily_klines(client, "1.000300", limit=10)

    # 1505 filtered out, delta computed for 09:31
    assert len(min_rows) == 2
    assert min_rows[0][1] == "2026-12-10"
    assert min_rows[0][2] == "09:30"
    assert min_rows[1][2] == "09:31"
    assert min_rows[1][7] == pytest.approx(1500 * 100.0)
    assert min_rows[1][8] == pytest.approx(612000.0)

    assert len(day_rows) == 2
    assert day_rows[1]["trade_date"] == "2026-12-10"
    assert day_rows[1]["close"] == 4016.95
    assert day_rows[1]["pct_chg"] == pytest.approx(0.55, abs=0.02)


@pytest.mark.asyncio
async def test_service_and_api_share_injected_mock_transport_end_to_end(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SentinelService 与 FastAPI 端点共用注入的 MockTransport，无需打桩内部采集函数"""
    from fastapi.testclient import TestClient

    import app.main as main_module
    from app.db import Database
    from app.scheduler import SentinelService

    seen_hosts: set[str] = set()
    tx_day = {
        "code": 0,
        "data": {
            "sh510300": {
                "qfqday": [["2026-12-10", "4.060", "4.120", "4.140", "4.055", "2000000"]],
                "day": [["2026-12-10", "4.060", "4.120", "4.140", "4.055", "2000000"]],
            },
            "sh000300": {
                "day": [["2026-12-10", "4000.0", "4016.95", "4020.0", "3990.0", "120000"]]
            },
        },
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.add(request.url.host)
        if "fqkline/get" in str(request.url):
            param = request.url.params.get("param", "")
            if len(param.split(",")) < 6:
                return httpx.Response(200, content=b'{"code":1,"msg":"bad params","data":{}}')
            return httpx.Response(200, content=json.dumps(tx_day).encode("utf-8"))
        if "sse.com.cn" in request.url.host:
            return httpx.Response(
                200,
                content=json.dumps(
                    {
                        "result": [
                            {
                                "STAT_DATE": "2026-12-10",
                                "SEC_CODE": "510300",
                                "TOT_VOL": "5934648.77",
                            }
                        ]
                    }
                ).encode("utf-8"),
            )
        return httpx.Response(404)

    test_db = Database(tmp_path / "seam.db")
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
    svc = SentinelService(test_db, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "service", svc)

    client = TestClient(main_module.app)
    sync_resp = client.post("/api/shares/sync?backfill_days=0")
    assert sync_resp.status_code == 200
    assert sync_resp.json()["sse_date"] == "2026-12-10"

    saved_rows = test_db.get_shares_for_date("2026-12-10")
    assert len(saved_rows) == 1
    assert saved_rows[0]["close_price"] == 4.12

    kline_resp = client.get("/api/klines/510300?period=1d&limit=60")
    assert kline_resp.status_code == 200
    assert len(kline_resp.json()["bars"]) == 1
    assert "web.ifzq.gtimg.cn" in seen_hosts
    assert "query.sse.com.cn" in seen_hosts


@pytest.mark.asyncio
async def test_multi_period_klines_fall_back_from_tencent_to_sina_including_1w() -> None:
    sina_scales_seen: list[str] = []
    sina_payload = [
        {
            "day": "2026-12-04",
            "open": "4.145",
            "high": "4.195",
            "low": "4.069",
            "close": "4.080",
            "volume": "1049846500",
        },
        {
            "day": "2026-12-11",
            "open": "4.063",
            "high": "4.135",
            "low": "4.025",
            "close": "4.067",
            "volume": "560000000",
        },
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        if "gtimg" in request.url.host:
            return httpx.Response(502, text="tencent down")
        if "sina.cn" in request.url.host:
            sina_scales_seen.append(request.url.params.get("scale", ""))
            return httpx.Response(200, content=json.dumps(sina_payload).encode("utf-8"))
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        bars_5m = await fetch_single_kline_series(client, ETF_300, period="5m", limit=60)
        bars_1w = await fetch_single_kline_series(client, ETF_300, period="1w", limit=60)

    assert sina_scales_seen == ["5", "1200"]
    assert len(bars_5m) == 2
    assert len(bars_1w) == 2
    assert bars_1w[-1]["close"] == 4.067


@pytest.mark.asyncio
async def test_eastmoney_circuit_breaker_shared_across_realtime_and_history_plus_feishu_shared_client(
    tmp_path,
) -> None:
    from app.db import Database
    from app.fetchers.history import fetch_5day_minute_bars, fetch_daily_klines
    from app.fetchers.realtime import fetch_realtime_quotes
    from app.scheduler import SentinelService

    em_hits = 0
    feishu_hits = 0
    tx_min = {"data": {"sh510300": {"data": {"date": "20261210", "data": ["0930 4.08 1000 408000.0"]}}}}

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal em_hits, feishu_hits
        if "eastmoney" in request.url.host:
            em_hits += 1
            raise httpx.ConnectError("eastmoney unreachable")
        if "qt.gtimg.cn" in request.url.host:
            line = 'v_sh510300="1~沪深300ETF~510300~4.080~4.050~4.060~10000~6000~4000~4.080~100~0~0~0~0~0~0~0~0~4.081~100~0~0~0~0~0~0~0~0~~20261210143000~0.030~0.74~4.090~4.050~4.080/10000/4080000~10000~408";'
            return httpx.Response(200, content=line.encode("gbk"))
        if "minute/query" in str(request.url):
            return httpx.Response(200, content=json.dumps(tx_min).encode("utf-8"))
        if "fqkline/get" in str(request.url):
            return httpx.Response(502, text="tx daily down to test em skip")
        if "open.feishu.cn" in request.url.host:
            feishu_hits += 1
            if request.url.path.endswith("/tenant_access_token/internal"):
                return httpx.Response(200, json={"code": 0, "tenant_access_token": "tok", "expire": 7200})
            return httpx.Response(200, json={"code": 0, "data": {"message_id": "m1"}})
        return httpx.Response(404)

    db = Database(tmp_path / "shared_breaker.db")
    db.set_config(
        "feishu",
        {"app_id": "cli_x", "app_secret": "sec_x", "receive_id": "ou_x", "receive_id_type": "open_id"},
    )
    svc = SentinelService(db, transport=httpx.MockTransport(handler))
    shared_client = svc.get_http_client()

    # 2 consecutive realtime failures trip the unified 30m Eastmoney circuit breaker
    await fetch_realtime_quotes([ETF_300], client=shared_client)
    await fetch_realtime_quotes([ETF_300], client=shared_client)
    assert em_hits == 2

    # Subsequent history minute & daily calls must skip Eastmoney completely (zero extra em_hits)
    min_rows = await fetch_5day_minute_bars(shared_client, ETF_300)
    day_rows = await fetch_daily_klines(shared_client, "1.510300", limit=5)
    assert len(min_rows) == 1
    assert day_rows == []
    assert em_hits == 2

    # FeishuNotifier reuses svc.get_http_client() without closing it
    ok, err = await svc.notifier.send_test_card()
    assert ok is True and err == ""
    assert feishu_hits == 2
    assert shared_client.is_closed is False
    await svc.stop()


@pytest.mark.asyncio
async def test_daily_klines_fall_back_to_sina_when_tencent_501() -> None:
    from app.fetchers.history import fetch_daily_klines

    sina_payload = [
        {
            "day": "2026-12-21",
            "open": "6.300",
            "high": "6.420",
            "low": "6.280",
            "close": "6.400",
            "volume": "500000000",
        },
        {
            "day": "2026-12-22",
            "open": "6.400",
            "high": "6.500",
            "low": "6.350",
            "close": "6.464",
            "volume": "480000000",
        },
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        if "gtimg.cn" in request.url.host:
            return httpx.Response(501, text="Not Implemented")
        if "sina.cn" in request.url.host:
            return httpx.Response(200, content=json.dumps(sina_payload).encode("utf-8"))
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        rows = await fetch_daily_klines(client, "1.510500", limit=20)

    assert len(rows) == 2
    assert rows[0]["trade_date"] == "2026-12-21"
    assert rows[0]["close"] == 6.4
    assert rows[1]["trade_date"] == "2026-12-22"
    assert rows[1]["close"] == 6.464
    assert rows[1]["pct_chg"] == pytest.approx(1.0)
