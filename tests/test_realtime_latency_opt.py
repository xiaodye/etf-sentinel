from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.calendar_cn import SH_TZ
from app.config import settings
from app.db import Database
from app.models import AlertRecord, FuturesQuote, RealtimeQuote, WatchlistItem
from app.scheduler import SentinelService


def _make_quote(
    code: str = "510300",
    price: float = 4.01,
    volume: float = 10_000_000.0,
    amount: float = 40_100_000.0,
) -> RealtimeQuote:
    return RealtimeQuote(
        code=code,
        name="沪深300ETF华泰柏瑞",
        exchange="SH",
        index_group="HS300",
        role="leader",
        price=price,
        pre_close=4.0,
        open_price=4.0,
        high=price,
        low=4.0,
        pct_chg=round((price - 4.0) / 4.0 * 100.0, 2),
        volume=volume,
        amount=amount,
        outer_vol=50_000.0,
        inner_vol=40_000.0,
        bid5_amount_wan=500.0,
        ask5_amount_wan=480.0,
        iopv=4.005,
        iopv_premium_pct=0.125,
        vwap=4.004,
        premium_source="iopv",
        quote_source="tencent",
        source="tencent",
        timestamp="2026-12-25 10:00:00",
    )


def _seed_single_watchlist(db: Database) -> None:
    db.set_config(
        "watchlist",
        [
            {
                "code": "510300",
                "name": "沪深300ETF华泰柏瑞",
                "exchange": "SH",
                "index_group": "HS300",
                "role": "leader",
                "enabled": True,
                "weight": 1.5,
            }
        ],
    )
    bars = [
        ("510300", d, "10:00", 4.0, 4.0, 4.0, 4.0, 1_000_000, 4_000_000.0)
        for d in ("2026-12-22", "2026-12-23", "2026-12-24")
    ]
    db.upsert_minute_bars(bars)


@pytest.mark.asyncio
async def test_etf_and_futures_fetch_concurrently_and_apply_spot_basis(tmp_path: Path) -> None:
    """ETF 主行情与股指期货并发拉取，且使用同轮新鲜基准价计算基差。"""
    db = Database(tmp_path / "concurrent.db")
    _seed_single_watchlist(db)

    class SlowQuoteProvider:
        async def fetch_quotes(
            self, watchlist: list[WatchlistItem], *, client=None, transport=None
        ):
            await asyncio.sleep(0.12)
            return (
                [_make_quote()],
                {"HS300": {"code": "000300", "name": "沪深300", "price": 4000.0, "pct_chg": 0.25}},
                "tencent",
            )

    class SlowFuturesProvider:
        async def fetch_futures(
            self, benchmarks: dict[str, dict[str, Any]], *, client=None, transport=None
        ):
            await asyncio.sleep(0.12)
            return {
                "IF0": FuturesQuote(
                    symbol="IF0",
                    index_group="HS300",
                    name="沪深300期指",
                    price=4020.0,
                    pre_settle=4000.0,
                    pct_chg=0.50,
                    basis_pct=0.0,
                    volume=12000.0,
                    open_interest=80000.0,
                    timestamp="2026-12-25 10:00:00",
                )
            }

    svc = SentinelService(
        db,
        quote_provider=SlowQuoteProvider(),
        futures_provider=SlowFuturesProvider(),
    )

    t_start = time.perf_counter()
    await svc.refresh_snapshot_now(
        evaluate_alerts=False,
        now=datetime(2026, 12, 25, 10, 0, 0, tzinfo=SH_TZ),
    )
    elapsed = time.perf_counter() - t_start

    # 并发执行应明显小于串行 0.24s
    assert elapsed < 0.20, f"Expected concurrent fetch (<0.20s), got {elapsed:.3f}s"
    assert "IF0" in svc.detector.latest_futures
    # (4020 - 4000) / 4000 * 100 = 0.5%
    assert svc.detector.latest_futures["IF0"].basis_pct == pytest.approx(0.5, abs=1e-3)
    assert svc._futures_unavailable is False
    await svc.stop()


@pytest.mark.asyncio
async def test_hung_futures_is_bounded_by_post_quote_wait_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """新浪期货卡顿时不拖垮 ETF 主行情轮询，超时后隔离降级并取消挂起任务。"""
    db = Database(tmp_path / "futures_budget.db")
    _seed_single_watchlist(db)
    cancelled = False

    class FastQuoteProvider:
        async def fetch_quotes(
            self, watchlist: list[WatchlistItem], *, client=None, transport=None
        ):
            await asyncio.sleep(0.02)
            return (
                [_make_quote()],
                {"HS300": {"code": "000300", "name": "沪深300", "price": 4000.0, "pct_chg": 0.25}},
                "tencent",
            )

    class HungFuturesProvider:
        async def fetch_futures(
            self, benchmarks: dict[str, dict[str, Any]], *, client=None, transport=None
        ):
            nonlocal cancelled
            try:
                await asyncio.sleep(2.0)
                return {}
            except asyncio.CancelledError:
                cancelled = True
                raise

    svc = SentinelService(
        db,
        quote_provider=FastQuoteProvider(),
        futures_provider=HungFuturesProvider(),
    )
    monkeypatch.setattr(svc, "_futures_post_quote_wait_sec", 0.12)

    t_start = time.perf_counter()
    await svc.refresh_snapshot_now(
        evaluate_alerts=True,
        now=datetime(2026, 12, 25, 10, 0, 0, tzinfo=SH_TZ),
    )
    elapsed = time.perf_counter() - t_start

    assert elapsed < 0.35, f"Hung futures blocked ETF refresh for {elapsed:.3f}s"
    assert cancelled is True
    assert len(svc.detector.latest_quotes) == 1
    assert svc.detector.latest_futures == {}
    assert svc._futures_unavailable is True
    assert svc.detector.consecutive_errors == 0
    await svc.stop()


@pytest.mark.asyncio
async def test_same_frame_deduplication_skips_identical_tick_but_runs_on_change_or_new_minute(
    tmp_path: Path,
) -> None:
    """同分钟内完全相同的行情帧去重跳过检测与 SSE 广播；行情变化或跨分钟时正常处理。"""
    db = Database(tmp_path / "dedup.db")
    _seed_single_watchlist(db)

    current_quote = [_make_quote(price=4.01, volume=10_000_000.0, amount=40_100_000.0)]

    class DynamicQuoteProvider:
        async def fetch_quotes(
            self, watchlist: list[WatchlistItem], *, client=None, transport=None
        ):
            return (
                [q.model_copy() for q in current_quote],
                {"HS300": {"code": "000300", "name": "沪深300", "price": 4000.0, "pct_chg": 0.25}},
                "tencent",
            )

    class EmptyFuturesProvider:
        async def fetch_futures(
            self, benchmarks: dict[str, dict[str, Any]], *, client=None, transport=None
        ):
            return {}

    svc = SentinelService(
        db,
        quote_provider=DynamicQuoteProvider(),
        futures_provider=EmptyFuturesProvider(),
    )

    process_calls = 0
    orig_process = svc.detector.process_quotes

    def counting_process(*args, **kwargs):
        nonlocal process_calls
        process_calls += 1
        return orig_process(*args, **kwargs)

    svc.detector.process_quotes = counting_process  # type: ignore[method-assign]

    t_slot0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=SH_TZ)  # endpoint 10:00
    t_slot1_a = datetime(2026, 12, 25, 10, 0, 2, tzinfo=SH_TZ)  # endpoint 10:01
    t_slot1_b = datetime(2026, 12, 25, 10, 0, 4, tzinfo=SH_TZ)  # endpoint 10:01
    t_slot1_c = datetime(2026, 12, 25, 10, 0, 6, tzinfo=SH_TZ)  # endpoint 10:01
    async with svc.broadcaster.subscribe() as sub_q:
        # 0. 手动刷新（evaluate_alerts=False）不应污染告警轮询去重态
        await svc.refresh_snapshot_now(evaluate_alerts=False, now=t_slot0)
        assert process_calls == 1
        assert sub_q.qsize() == 1

        # 1. 紧接着 10:00:00 正式轮询（evaluate_alerts=True）：即便同帧也必须执行告警判定
        await svc.poll_once(now=t_slot0)
        assert process_calls == 2
        assert sub_q.qsize() == 2

        # 2. 10:00:02 跨过 10:00 -> 10:01 分钟终点槽位：不能去重，确保 10:00 分钟线封口
        await svc.poll_once(now=t_slot1_a)
        assert process_calls == 3
        assert sub_q.qsize() == 3

        # 3. 10:00:04 处于同一分钟槽位（10:01）且行情完全相同：去重跳过检测与重复 SSE 广播
        await svc.poll_once(now=t_slot1_b)
        assert process_calls == 3
        assert sub_q.qsize() == 3

        # 4. 10:00:06 同一分钟槽位内价格/成交量变化：立刻处理并广播
        current_quote[0] = _make_quote(price=4.02, volume=10_500_000.0, amount=42_200_000.0)
        await svc.poll_once(now=t_slot1_c)
        assert process_calls == 4
        assert sub_q.qsize() == 4

    await svc.stop()


@pytest.mark.asyncio
async def test_alerts_broadcast_to_sse_before_feishu_and_push_concurrently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """盘中告警先立即落库并推 SSE 看板，再并发推送飞书并回写 pushed 状态。"""
    db = Database(tmp_path / "async_push.db")
    _seed_single_watchlist(db)
    svc = SentinelService(db)

    sse_seen_before_push: list[bool] = []
    monkeypatch.setattr(svc.notifier, "is_configured", lambda: True)

    alerts = [
        AlertRecord(
            ts="2026-12-25 10:20:00",
            trade_date="2026-12-25",
            level="STRONG",
            direction="BUY",
            category="GROUP_RESONANCE",
            index_group="HS300",
            codes=["510300", "510310"],
            title="🏦 国家队共振扫货",
            summary="测试并发推送 1",
        ),
        AlertRecord(
            ts="2026-12-25 10:20:00",
            trade_date="2026-12-25",
            level="STRONG",
            direction="BUY",
            category="FAST_RESONANCE",
            index_group="SSE50",
            codes=["510050", "510100"],
            title="⚡ 极速行情雷达共振",
            summary="测试并发推送 2",
        ),
    ]

    async def fake_refresh(evaluate_alerts: bool = False, now: datetime | None = None):
        svc.detector.latest_quotes = [_make_quote()]
        svc.detector.latest_source = "tencent"
        return alerts

    monkeypatch.setattr(svc, "refresh_snapshot_now", fake_refresh)

    async with svc.broadcaster.subscribe() as sub_q:
        async def slow_send_alert(alert: AlertRecord) -> tuple[bool, str]:
            # 进入飞书 HTTP 请求时，SSE 队列应已收到全部 2 条告警帧
            sse_seen_before_push.append(sub_q.qsize() >= 2)
            await asyncio.sleep(0.12)
            return True, ""

        monkeypatch.setattr(svc.notifier, "send_alert", slow_send_alert)

        t_start = time.perf_counter()
        await svc.poll_once(now=datetime(2026, 12, 25, 10, 20, 0, tzinfo=SH_TZ))
        poll_elapsed = time.perf_counter() - t_start
        assert poll_elapsed < 0.08, f"poll_once should not await Feishu pushes, got {poll_elapsed:.3f}s"
        await svc.drain_pending_pushes()
        elapsed = time.perf_counter() - t_start

        emitted_events: list[str] = []
        while not sub_q.empty():
            ev_name, _payload = sub_q.get_nowait()
            emitted_events.append(ev_name)

    # 2 条飞书推送并发执行，应明显小于串行 0.24s
    assert elapsed < 0.20, f"Expected concurrent Feishu pushes (<0.20s), got {elapsed:.3f}s"
    assert sse_seen_before_push == [True, True]
    assert emitted_events == ["alert", "alert", "alert_updated", "alert_updated"]

    persisted = db.get_alerts(trade_date="2026-12-25")
    assert len(persisted) == 2
    assert all(row["pushed"] is True for row in persisted)
    assert all(row["push_error"] == "" for row in persisted)

    await svc.stop()


def test_poll_interval_default_and_sub_3s_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """默认轮询间隔降为 2.0 秒，且支持下探至 1.0 秒（低于 1.0 秒自动钳位到 1.0 秒）。"""
    assert settings.poll_interval_seconds == 2.0
    assert SentinelService._effective_poll_interval_seconds() == 2.0

    monkeypatch.setattr(settings, "poll_interval_seconds", 1.5)
    assert SentinelService._effective_poll_interval_seconds() == 1.5

    monkeypatch.setattr(settings, "poll_interval_seconds", 0.2)
    assert SentinelService._effective_poll_interval_seconds() == 1.0
