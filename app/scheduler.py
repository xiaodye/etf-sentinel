from __future__ import annotations

import logging
from dataclasses import dataclass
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
    trading_elapsed_seconds,
)
from app.config import BENCHMARK_INDICES, settings
from app.db import Database
from app.engine.detector import AnomalyDetector
from app.engine.reports import (
    build_close_report_card,
    build_preopen_share_report_card,
    format_szse_dropped_detail,
)
from app.fetchers._sources import get_eastmoney_health_state
from app.fetchers.history import backfill_minute_baselines, sync_benchmark_klines
from app.fetchers.realtime import fetch_realtime_quotes
from app.fetchers.shares import sync_official_shares
from app.models import AlertRecord, DegradedItem, WatchlistItem
from app.notifier.feishu import FeishuNotifier
from app.sse import SSEBroadcaster

logger = logging.getLogger(__name__)

QUOTE_DEGRADED_ALERT_SEC: float = 300.0  # 主行情持续退化满 5 分钟触发核心失明 HEALTH 告警


@dataclass
class CoreHealthMonitor:
    """
    交易时段核心健康状态追踪器：
    - 记录东财可选主力流不可用起始时间（仅用于看板/日报展示，不独立推送飞书）
    - 仅对核心监控失明故障推送盘中 HEALTH 告警（每类每交易日最多 1 次 + 恢复通知）：
      1) quote_degraded：主行情降级新浪或缺失启用标的，交易时段连续满 5 分钟
      2) baseline_insufficient：启动回填非 running 后仍有启用标的基线 < 3 日
    """

    tracking_date: str = ""
    em_down_since: datetime | None = None
    quote_degraded_since: datetime | None = None
    quote_alert_date: str = ""
    quote_recovery_pending: bool = False
    baseline_alert_date: str = ""
    baseline_recovery_pending: bool = False

    def _reset_if_new_day(self, trade_date: str) -> None:
        if trade_date != self.tracking_date:
            self.tracking_date = trade_date
            self.em_down_since = None
            self.quote_degraded_since = None
            self.quote_recovery_pending = False
            self.baseline_recovery_pending = False

    def active_em_down_since(self, trade_date: str) -> datetime | None:
        return self.em_down_since if self.tracking_date == trade_date else None

    @staticmethod
    def _build_health_alert(
        now: datetime,
        title: str,
        summary: str,
        metrics: dict[str, Any],
    ) -> AlertRecord:
        return AlertRecord(
            ts=now.strftime("%Y-%m-%d %H:%M:%S"),
            trade_date=now.strftime("%Y-%m-%d"),
            level="HEALTH",
            direction="NEUTRAL",
            category="SYSTEM",
            title=title,
            summary=summary,
            metrics=metrics,
        )

    def sync_clocks(
        self, now: datetime, *, em_is_live: bool, quote_is_degraded: bool
    ) -> None:
        self._reset_if_new_day(now.strftime("%Y-%m-%d"))
        if not is_trading_time(now):
            return
        if em_is_live:
            self.em_down_since = None
        elif self.em_down_since is None:
            self.em_down_since = now

        if not quote_is_degraded:
            self.quote_degraded_since = None
        elif self.quote_degraded_since is None:
            self.quote_degraded_since = now

    def evaluate_alerts(
        self,
        now: datetime,
        *,
        quote_degraded_item: DegradedItem | None,
        baseline_insufficient_item: DegradedItem | None,
        backfill_status: str,
    ) -> list[AlertRecord]:
        trade_date = now.strftime("%Y-%m-%d")
        self._reset_if_new_day(trade_date)
        emitted: list[AlertRecord] = []

        # 1) 主行情降级新浪或缺失启用标的（连续满 5 分钟告警 + 恢复通知）
        if quote_degraded_item is None:
            if self.quote_recovery_pending:
                self.quote_recovery_pending = False
                emitted.append(
                    self._build_health_alert(
                        now,
                        title="✅ 主行情源已恢复正常",
                        summary="腾讯主行情已恢复正常覆盖全部启用监控标的，内外盘与量价指标恢复完整。",
                        metrics={"degraded_code": "quote_degraded", "recovered": True},
                    )
                )
        elif (
            self.quote_degraded_since is not None
            and self.quote_alert_date != trade_date
        ):
            down_sec = trading_elapsed_seconds(self.quote_degraded_since, now)
            if down_sec >= QUOTE_DEGRADED_ALERT_SEC:
                self.quote_alert_date = trade_date
                self.quote_recovery_pending = True
                down_min = int(round(down_sec / 60.0))
                emitted.append(
                    self._build_health_alert(
                        now,
                        title="⚠️ 主行情源持续退化（已满 5 分钟）",
                        summary=f"交易时段持续 {down_min} 分钟：{quote_degraded_item.detail}",
                        metrics={
                            "degraded_code": "quote_degraded",
                            "down_minutes": down_min,
                        },
                    )
                )

        # 2) 分时基线不足 3 日（避开冷启动 backfill_status == "running"）
        if backfill_status != "running":
            if baseline_insufficient_item is None:
                if self.baseline_recovery_pending:
                    self.baseline_recovery_pending = False
                    emitted.append(
                        self._build_health_alert(
                            now,
                            title="✅ 分时基线已恢复正常",
                            summary="全部启用监控标的已具备至少 3 个交易日历史分时基线，量比检测恢复正常。",
                            metrics={"degraded_code": "baseline_insufficient", "recovered": True},
                        )
                    )
            elif self.baseline_alert_date != trade_date:
                self.baseline_alert_date = trade_date
                self.baseline_recovery_pending = True
                emitted.append(
                    self._build_health_alert(
                        now,
                        title="⚠️ 分时基线不足 3 日（5 日回填异常）",
                        summary=(
                            f"{baseline_insufficient_item.detail}。"
                            "基线缺失可能导致盘中量比失效，请检查腾讯 5 日分时接口或手动重启回填。"
                        ),
                        metrics={"degraded_code": "baseline_insufficient"},
                    )
                )

        return emitted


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
        self._health_monitor = CoreHealthMonitor()

    def _quote_degraded_status(self, enabled_codes: list[str]) -> tuple[bool, list[str]]:
        if not self.detector.latest_quotes:
            return False, []
        is_sina = self.detector.is_sina_fallback
        returned_codes = {q.code for q in self.detector.latest_quotes}
        missing_codes = [c for c in enabled_codes if c not in returned_codes]
        return is_sina, missing_codes

    def _collect_degraded_items(self, now: datetime | None = None) -> list[DegradedItem]:
        """汇总全部非致命降级状态模型供内部告警判定与 API/SSE 序列化"""
        now = now or now_cn()
        now_ts = now.timestamp()
        today_str = now.strftime("%Y-%m-%d")
        items: list[DegradedItem] = []

        enabled_wl = [w for w in self.get_watchlist_models() if w.enabled]
        enabled_codes = [w.code for w in enabled_wl]

        # 1. eastmoney_unavailable: 东财主力流熔断冷却或当前不可用
        em_state = get_eastmoney_health_state(now_ts)
        has_quotes = bool(self.detector.latest_quotes)
        em_missing_in_live = has_quotes and not self.detector.is_eastmoney_live
        active_down_since = self._health_monitor.active_em_down_since(today_str)
        if em_state["in_cooldown"] or em_missing_in_live or active_down_since is not None:
            parts: list[str] = []
            if em_state["in_cooldown"]:
                rem_min = max(1, int(round(em_state["cooldown_remaining_sec"] / 60.0)))
                parts.append(f"东财主力流已熔断冷却，剩余约 {rem_min} 分钟后自动探测")
            else:
                parts.append("东财主力流当前不可用，主力因子暂弃权")
            if active_down_since is not None:
                down_min = int(round(trading_elapsed_seconds(active_down_since, now) / 60.0))
                if down_min > 0:
                    parts.append(f"交易时段已连续不可用 {down_min} 分钟")
            parts.append("量价与基准指数仍由腾讯主源正常驱动")
            items.append(
                DegradedItem(
                    code="eastmoney_unavailable",
                    severity="warning",
                    label="主力流熔断中" if em_state["in_cooldown"] else "主力流不可用",
                    detail="；".join(parts),
                )
            )

        # 2. baseline_insufficient: 启用标的中有分时基线交易日数 < 3 天
        if enabled_codes:
            days_map = self.db.get_minute_baseline_days_by_codes(enabled_codes, exclude_date=today_str)
            insufficient = [(c, days_map.get(c, 0)) for c in enabled_codes if days_map.get(c, 0) < 3]
            if insufficient:
                min_days = min(d for _, d in insufficient)
                preview = "、".join(c for c, _ in insufficient[:4]) + (
                    " 等" if len(insufficient) > 4 else ""
                )
                items.append(
                    DegradedItem(
                        code="baseline_insufficient",
                        severity="warning",
                        label=f"基线不足({len(insufficient)}只)",
                        detail=(
                            f"{len(insufficient)}/{len(enabled_codes)} 只启用标的分时基线不足 3 个交易日"
                            f"（最少 {min_days} 日：{preview}），待 5 日分时回填完成"
                        ),
                    )
                )

        # 3. quote_degraded: 主行情降级新浪，或本轮返回标的数量少于启用池
        is_sina, missing_codes = self._quote_degraded_status(enabled_codes)
        if is_sina or missing_codes:
            returned_cnt = len(enabled_codes) - len(missing_codes)
            detail_parts: list[str] = []
            if is_sina:
                detail_parts.append("腾讯主行情暂不可用，已自动降级至新浪行情兜底（内外盘因子暂弃权）")
            if missing_codes:
                missing_str = "、".join(missing_codes[:5]) + (" 等" if len(missing_codes) > 5 else "")
                detail_parts.append(
                    f"本轮返回 {returned_cnt}/{len(enabled_codes)} 只启用标的，缺失：{missing_str}"
                )
            if is_sina and missing_codes:
                q_label = f"新浪兜底·缺{len(missing_codes)}只"
            elif is_sina:
                q_label = "行情降级新浪"
            else:
                q_label = f"行情缺{len(missing_codes)}只"
            items.append(
                DegradedItem(
                    code="quote_degraded",
                    severity="warning",
                    label=q_label,
                    detail="；".join(detail_parts),
                )
            )

        # 4. shares_attention: 仍存在缺收盘价份额记录 / 深市快照日期校验丢弃 / 深市披露滞后于沪市
        share_reasons: list[str] = []
        has_hard_share_issue = False
        missing_price_map = self.db.get_missing_price_share_dates()
        if missing_price_map:
            has_hard_share_issue = True
            earliest_missing = min(missing_price_map.values())
            share_reasons.append(
                f"{len(missing_price_map)} 只标的存在历史份额缺少收盘价（最早 {earliest_missing}），可点击同步份额触发自愈"
            )
        szse_dropped = format_szse_dropped_detail(self.last_share_sync)
        if szse_dropped:
            has_hard_share_issue = True
            share_reasons.append(f"最近一次深交所快照因日期校验未通过已丢弃（{szse_dropped}）")
        has_sh = any(w.exchange == "SH" for w in enabled_wl)
        has_sz = any(w.exchange == "SZ" for w in enabled_wl)
        if has_sh and has_sz:
            sse_latest = self.db.get_latest_share_date("SH")
            szse_latest = self.db.get_latest_share_date("SZ")
            if sse_latest and (szse_latest is None or szse_latest < sse_latest):
                if szse_latest is None:
                    share_reasons.append(f"深交所暂无官方份额记录（上交所已披露至 {sse_latest}）")
                else:
                    share_reasons.append(f"深交所官方份额滞后（深市 {szse_latest} < 沪市 {sse_latest}）")
        if share_reasons:
            if len(share_reasons) > 1:
                s_label = "份额需关注"
            elif missing_price_map:
                s_label = "份额待补价"
            elif szse_dropped:
                s_label = "深市份额异常"
            else:
                s_label = "深市份额滞后"
            items.append(
                DegradedItem(
                    code="shares_attention",
                    severity="warning" if has_hard_share_issue else "info",
                    label=s_label,
                    detail="；".join(share_reasons),
                )
            )

        return items

    def build_degraded_items(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """序列化降级状态列表供 /api/live、SSE 与 /api/health 展示"""
        return [item.model_dump() for item in self._collect_degraded_items(now=now)]

    def build_live_snapshot(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or now_cn()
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
            "now": now.strftime("%Y-%m-%d %H:%M:%S"),
            "market_status": market_status_label(now),
            "source": self.detector.latest_source,
            "last_poll_at": self.detector.last_poll_at,
            "muted": self.detector.is_muted(now),
            "mute_state": self.db.get_config("mute_state", {}),
            "feishu_configured": self.notifier.is_configured(),
            "backfill_status": self.backfill_status,
            "degraded_items": self.build_degraded_items(now=now),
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
            self.publish_live_snapshot()
            logger.info("Startup backfill completed: %s", self.last_share_sync)
        except Exception as e:
            self.backfill_status = f"error: {e}"
            logger.exception("Startup backfill failed")

    def publish_live_snapshot(self, now: datetime | None = None) -> None:
        if self.detector.latest_quotes:
            self.broadcaster.publish("snapshot", self.build_live_snapshot(now=now))

    async def _dispatch_health_alert(self, record: AlertRecord, muted: bool) -> None:
        if muted:
            record.pushed = False
            record.push_error = "muted"
        elif self.notifier.is_configured():
            ok, err = await self.notifier.send_alert(record)
            record.pushed, record.push_error = ok, err
        else:
            record.pushed = False
            record.push_error = "unconfigured"
        self._persist_and_broadcast_alert(record)

    def _is_quote_degraded_now(self, enabled_codes: list[str]) -> bool:
        is_sina, missing_codes = self._quote_degraded_status(enabled_codes)
        return is_sina or bool(missing_codes)

    async def refresh_snapshot_now(
        self, evaluate_alerts: bool = False, now: datetime | None = None
    ) -> list[AlertRecord]:
        now = now or now_cn()
        wl = self.get_watchlist_models()
        quotes, benchmarks, source = await fetch_realtime_quotes(
            wl, client=self.get_http_client(), now_ts=now.timestamp()
        )
        alerts = self.detector.process_quotes(
            quotes,
            benchmarks,
            source,
            now=now,
            record_minute_bars=is_trading_time(now),
            evaluate_alerts=evaluate_alerts,
        )
        enabled_codes = [w.code for w in wl if w.enabled]
        self._health_monitor.sync_clocks(
            now,
            em_is_live=self.detector.is_eastmoney_live,
            quote_is_degraded=self._is_quote_degraded_now(enabled_codes),
        )
        self.broadcaster.publish("snapshot", self.build_live_snapshot(now=now))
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

            # 检查核心监控失明告警（主行情退化满 5m / 基线不足 3 日）与恢复通知；东财与份额不独立弹窗
            muted = self.detector.is_muted(now)
            degraded_by_code = {
                item.code: item for item in self._collect_degraded_items(now=now)
            }
            health_alerts = self._health_monitor.evaluate_alerts(
                now,
                quote_degraded_item=degraded_by_code.get("quote_degraded"),
                baseline_insufficient_item=degraded_by_code.get("baseline_insufficient"),
                backfill_status=self.backfill_status,
            )
            for h_rec in health_alerts:
                await self._dispatch_health_alert(h_rec, muted)

            # 处理新产生的盘中异动告警
            thresholds = self.db.get_thresholds()
            for al in alerts:
                if al.category in ("FAST_SINGLE", "FAST_RESONANCE"):
                    should_push = bool(thresholds.get("enable_fast_push", True))
                else:
                    should_push = (
                        (al.level == "STRONG" and bool(thresholds.get("enable_strong_push", True)))
                        or (al.level == "WARN" and bool(thresholds.get("enable_warn_push", True)))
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
            self.db,
            self.detector.latest_quotes,
            self.detector.latest_benchmarks,
            degraded_items=self.build_degraded_items(now=now),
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
        card, trade_date = build_preopen_share_report_card(
            self.db, last_share_sync=sync_res
        )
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
