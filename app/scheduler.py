from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
import httpx

from app.calendar_cn import (
    SH_TZ,
    is_continuous_trading,
    is_trading_day,
    is_trading_time,
    market_status_label,
    now_cn,
)
from app.config import BENCHMARK_INDICES, settings
from app.db import Database
from app.engine.detector import AnomalyDetector
from app.engine.reports import build_close_report_card, build_preopen_share_report_card
from app.fetchers.history import backfill_minute_baselines, sync_benchmark_klines
from app.fetchers.realtime import fetch_realtime_quotes
from app.fetchers.shares import sync_official_shares
from app.models import AlertRecord, WatchlistItem
from app.notifier.feishu import FeishuNotifier
from app.sse import SSEBroadcaster

logger = logging.getLogger(__name__)


class SentinelService:
    """统一编排后台轮询、盘后/盘前定时任务、健康监控与告警推送"""

    def __init__(
        self,
        db: Database,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.db = db
        self._transport = transport
        self.detector = AnomalyDetector(db)
        self.notifier = FeishuNotifier(
            db, transport=transport, client_getter=self.get_http_client
        )
        self.scheduler = AsyncIOScheduler(timezone=SH_TZ)
        self.broadcaster = SSEBroadcaster()
        self._http_client: httpx.AsyncClient | None = None
        self._poll_running = False
        self.last_share_sync: dict[str, Any] = {}
        self.backfill_status: str = "idle"

    def build_live_snapshot(self) -> dict[str, Any]:
        quotes = [q.model_dump() for q in self.detector.latest_quotes]
        groups: dict[str, dict[str, Any]] = {}
        group_flow_meta: dict[str, dict[str, Any]] = {}
        for q in quotes:
            g = q["index_group"]
            entry = groups.setdefault(
                g,
                {
                    "group": g,
                    "benchmark_name": (BENCHMARK_INDICES.get(g) or {}).get("name", g),
                    "benchmark_pct": q["benchmark_pct"],
                    "etf_count": 0,
                    "active_warn": 0,
                    "active_strong": 0,
                    "total_amount_yi": 0.0,
                    "total_main_yi": 0.0,
                    "main_flow_status": "unavailable",
                    "main_flow_updated_at": "",
                    "direction_bias": "NEUTRAL",
                },
            )
            meta = group_flow_meta.setdefault(
                g, {"live": 0, "stale": 0, "live_times": [], "stale_times": []}
            )
            entry["etf_count"] += 1
            entry["total_amount_yi"] = round(entry["total_amount_yi"] + q["amount"] / 1e8, 2)
            if q["main_net_inflow"] is not None:
                entry["total_main_yi"] = round(
                    float(entry["total_main_yi"] or 0.0) + float(q["main_net_inflow"]) / 1e8, 2
                )
                upd_at = str(q.get("main_flow_updated_at") or "")
                if q.get("main_flow_status") == "stale":
                    meta["stale"] += 1
                    if upd_at:
                        meta["stale_times"].append(upd_at)
                else:
                    meta["live"] += 1
                    if upd_at:
                        meta["live_times"].append(upd_at)
            if q["signal_level"] == "WARN":
                entry["active_warn"] += 1
            elif q["signal_level"] == "STRONG":
                entry["active_strong"] += 1

        for g, entry in groups.items():
            meta = group_flow_meta[g]
            if meta["live"] == 0 and meta["stale"] == 0:
                entry["total_main_yi"] = None
                entry["main_flow_status"] = "unavailable"
                entry["main_flow_updated_at"] = ""
                entry["direction_bias"] = "NEUTRAL"
            else:
                if meta["stale"] > 0:
                    entry["main_flow_status"] = "stale"
                    entry["main_flow_updated_at"] = min(meta["stale_times"]) if meta["stale_times"] else ""
                else:
                    entry["main_flow_status"] = "live"
                    entry["main_flow_updated_at"] = max(meta["live_times"]) if meta["live_times"] else ""
                if entry["total_main_yi"] > 1.0:
                    entry["direction_bias"] = "BUY"
                elif entry["total_main_yi"] < -1.0:
                    entry["direction_bias"] = "SELL"

        return {
            "now": now_cn().strftime("%Y-%m-%d %H:%M:%S"),
            "market_status": market_status_label(),
            "source": self.detector.latest_source,
            "last_poll_at": self.detector.last_poll_at,
            "muted": self.detector.is_muted(),
            "mute_state": self.db.get_config("mute_state", {}),
            "feishu_configured": self.notifier.is_configured(),
            "backfill_status": self.backfill_status,
            "benchmarks": self.detector.latest_benchmarks,
            "groups": list(groups.values()),
            "quotes": quotes,
        }

    def get_watchlist_models(self) -> list[WatchlistItem]:
        return [WatchlistItem(**w) for w in self.db.get_watchlist()]

    async def start(self) -> None:
        # 1. 盘中轮询任务（每 N 秒）
        self.scheduler.add_job(
            self.poll_once,
            IntervalTrigger(seconds=max(3, settings.poll_interval_seconds)),
            id="intraday_poll",
            replace_existing=True,
            max_instances=1,
        )
        # 2. 15:10 收盘量价快报
        self.scheduler.add_job(
            self.job_close_report,
            CronTrigger(day_of_week="mon-fri", hour=15, minute=10, timezone=SH_TZ),
            id="close_report",
            replace_existing=True,
        )
        # 3. 20:30 晚间预同步交易所官方份额（供看板提前查看）
        self.scheduler.add_job(
            self.job_evening_share_sync,
            CronTrigger(day_of_week="mon-fri", hour=20, minute=30, timezone=SH_TZ),
            id="evening_share_sync",
            replace_existing=True,
        )
        # 4. 08:45 次日盘前官方份额最终核对 + 推送实锤卡片
        self.scheduler.add_job(
            self.job_preopen_share_report,
            CronTrigger(day_of_week="mon-fri", hour=8, minute=45, timezone=SH_TZ),
            id="preopen_share_report",
            replace_existing=True,
        )
        self.scheduler.start()
        logger.info("APScheduler started (poll=%ss).", settings.poll_interval_seconds)

        # 启动后异步拉一次当前快照用于看板展示
        try:
            await self.refresh_snapshot_now(evaluate_alerts=False)
        except Exception as e:
            logger.warning("Initial snapshot refresh failed: %s", e)

    def get_http_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            kwargs: dict[str, Any] = {
                "follow_redirects": True,
                "limits": httpx.Limits(max_connections=16, max_keepalive_connections=8),
            }
            if self._transport is not None:
                kwargs["transport"] = self._transport
            self._http_client = httpx.AsyncClient(**kwargs)
        return self._http_client

    async def stop(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        if self._http_client is not None and not self._http_client.is_closed:
            await self._http_client.aclose()
            self._http_client = None

    async def run_startup_backfill(self) -> None:
        """冷启动后台回填：5 日分时基线 + 基准指数日线 + 30 日上交所/深交所官方份额"""
        self.backfill_status = "running"
        try:
            wl = self.get_watchlist_models()
            client = self.get_http_client()
            await backfill_minute_baselines(self.db, wl, client=client)
            await sync_benchmark_klines(self.db, limit=45, client=client)
            # 若尚无历史份额数据则回填 30 个交易日，否则仅增量同步最新
            has_shares = self.db.get_latest_share_date() is not None
            days = 3 if has_shares else 30
            self.last_share_sync = await sync_official_shares(
                self.db, wl, backfill_days=days, client=client
            )
            self.detector.invalidate_baselines()
            self.backfill_status = "done"
            logger.info("Startup backfill completed: %s", self.last_share_sync)
        except Exception as e:
            self.backfill_status = f"error: {e}"
            logger.exception("Startup backfill failed")

    async def refresh_snapshot_now(
        self, evaluate_alerts: bool = False, now: datetime | None = None
    ) -> list[AlertRecord]:
        wl = self.get_watchlist_models()
        quotes, benchmarks, source = await fetch_realtime_quotes(
            wl, client=self.get_http_client()
        )
        now = now or now_cn()
        alerts = self.detector.process_quotes(
            quotes,
            benchmarks,
            source,
            now=now,
            record_minute_bars=is_trading_time(now),
            evaluate_alerts=evaluate_alerts,
        )
        self.broadcaster.publish("snapshot", self.build_live_snapshot())
        return alerts

    def _persist_and_broadcast_alert(self, record: AlertRecord) -> None:
        alert_id = self.db.insert_alert(record.model_dump())
        record.id = alert_id
        self.broadcaster.publish("alert", record.model_dump())

    async def poll_once(self, now: datetime | None = None) -> None:
        now = now or now_cn()
        if not is_trading_time(now):
            return
        if self._poll_running:
            return
        self._poll_running = True
        try:
            in_continuous = is_continuous_trading(now)
            alerts = await self.refresh_snapshot_now(evaluate_alerts=in_continuous, now=now)

            # 数据源恢复通知
            if self.detector.health_alert_sent:
                self.detector.health_alert_sent = False
                rec = AlertRecord(
                    ts=now.strftime("%Y-%m-%d %H:%M:%S"),
                    trade_date=now.strftime("%Y-%m-%d"),
                    level="HEALTH",
                    direction="NEUTRAL",
                    category="SYSTEM",
                    title="✅ 行情数据源已恢复正常",
                    summary=f"当前活跃数据源：`{self.detector.latest_source}`，盘中监控已恢复。",
                )
                ok, err = await self.notifier.send_alert(rec)
                rec.pushed, rec.push_error = ok, err
                self._persist_and_broadcast_alert(rec)

            self.detector.consecutive_errors = 0

            # 处理新产生的盘中异动告警
            thresholds = self.db.get_thresholds()
            muted = self.detector.is_muted(now)
            for al in alerts:
                should_push = (
                    (al.level == "STRONG" and thresholds.get("enable_strong_push", True))
                    or (al.level == "WARN" and thresholds.get("enable_warn_push", True))
                )
                if muted:
                    al.pushed = False
                    al.push_error = "muted"
                elif should_push and self.notifier.is_configured():
                    ok, err = await self.notifier.send_alert(al)
                    al.pushed = ok
                    al.push_error = err
                else:
                    al.pushed = False
                    al.push_error = "push_disabled_or_unconfigured"
                self._persist_and_broadcast_alert(al)
        except Exception as e:
            self.detector.consecutive_errors += 1
            logger.error("Poll error (#%d): %s", self.detector.consecutive_errors, e)
            # 连续失败超过约 2 分钟（20 次 * 6s）触发健康告警
            threshold_errs = max(10, int(120 / max(3, settings.poll_interval_seconds)))
            if (
                self.detector.consecutive_errors >= threshold_errs
                and not self.detector.health_alert_sent
            ):
                self.detector.health_alert_sent = True
                hl = AlertRecord(
                    ts=now.strftime("%Y-%m-%d %H:%M:%S"),
                    trade_date=now.strftime("%Y-%m-%d"),
                    level="HEALTH",
                    direction="NEUTRAL",
                    category="SYSTEM",
                    title="⚠️ 免费行情数据源连续拉取异常",
                    summary=f"东财/腾讯/新浪行情已连续失败 {self.detector.consecutive_errors} 次（最近错误：{e}），系统将持续自动重试。",
                )
                if self.notifier.is_configured():
                    ok, err = await self.notifier.send_alert(hl)
                    hl.pushed, hl.push_error = ok, err
                self._persist_and_broadcast_alert(hl)
        finally:
            self._poll_running = False

    async def job_close_report(self, force: bool = False) -> dict[str, Any]:
        now = now_cn()
        if not force and not is_trading_day(now.date()):
            return {"skipped": "non_trading_day"}
        thresholds = self.db.get_thresholds()
        if not force and not thresholds.get("enable_close_report", True):
            return {"skipped": "disabled"}

        wl = self.get_watchlist_models()
        await self.refresh_snapshot_now(evaluate_alerts=False)
        # 顺手补齐当日完整 1 分钟线和基准日线，并刷新检测器基线缓存与清理盘中自录残留累加器
        try:
            client = self.get_http_client()
            await backfill_minute_baselines(self.db, wl, client=client)
            self.detector.invalidate_baselines(clear_minute_acc=True)
            await sync_benchmark_klines(self.db, limit=15, client=client)
        except Exception as e:
            logger.warning("Close minute/benchmark sync error: %s", e)

        card = build_close_report_card(
            self.db, self.detector.latest_quotes, self.detector.latest_benchmarks
        )
        ok, err = await self.notifier.send_card(card)
        return {"pushed": ok, "error": err}

    async def job_evening_share_sync(self) -> dict[str, Any]:
        if not is_trading_day(now_cn().date()):
            return {"skipped": "non_trading_day"}
        wl = self.get_watchlist_models()
        client = self.get_http_client()
        await sync_benchmark_klines(self.db, limit=15, client=client)
        res = await sync_official_shares(self.db, wl, backfill_days=2, client=client)
        self.last_share_sync = res
        return res

    async def job_preopen_share_report(self, force: bool = False) -> dict[str, Any]:
        now = now_cn()
        if not force and not is_trading_day(now.date()):
            return {"skipped": "non_trading_day"}
        thresholds = self.db.get_thresholds()
        if not force and not thresholds.get("enable_preopen_share_report", True):
            return {"skipped": "disabled"}

        wl = self.get_watchlist_models()
        client = self.get_http_client()
        await sync_benchmark_klines(self.db, limit=15, client=client)
        sync_res = await sync_official_shares(self.db, wl, backfill_days=3, client=client)
        self.last_share_sync = sync_res
        card, trade_date = build_preopen_share_report_card(self.db)
        ok, err = await self.notifier.send_card(card)
        return {"trade_date": trade_date, "sync": sync_res, "pushed": ok, "error": err}

    def set_mute(self, minutes: int | None) -> dict[str, Any]:
        if not minutes or minutes <= 0:
            state = {"muted_until": None}
        else:
            until = now_cn() + timedelta(minutes=minutes)
            state = {"muted_until": until.isoformat()}
        self.db.set_config("mute_state", state)
        self.broadcaster.publish("snapshot", self.build_live_snapshot())
        return state
