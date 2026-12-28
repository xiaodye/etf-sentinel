from __future__ import annotations

import asyncio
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
    classify_intraday_minute_slot,
    is_continuous_trading,
    is_trading_day,
    is_trading_time,
    market_status_label,
    now_cn,
    requires_positive_turnover,
    trading_elapsed_seconds,
)
from app.config import BENCHMARK_INDICES, settings
from app.db import Database
from app.engine.detector import AnomalyDetector
from app.engine.scoring import pick_dominant_pattern
from app.engine.reports import (
    build_close_report_card,
    build_preopen_share_report_card,
    format_szse_dropped_detail,
    is_expected_preclose_szse_rollover,
)
from app.fetchers.futures import SinaFuturesProvider, apply_futures_basis
from app.fetchers.history import backfill_minute_baselines, sync_benchmark_klines
from app.fetchers.providers import FreeQuoteProvider, FuturesProvider, QuoteProvider
from app.fetchers.realtime import is_valid_quote_snapshot
from app.fetchers.shares import sync_official_shares
from app.models import AlertRecord, DegradedItem, FuturesQuote, WatchlistItem
from app.notifier.feishu import FeishuNotifier
from app.sse import SSEBroadcaster

logger = logging.getLogger(__name__)

QUOTE_DEGRADED_ALERT_SEC: float = 300.0  # 主行情持续退化满 5 分钟触发核心失明 HEALTH 告警
MIN_POLL_INTERVAL_SEC: float = 1.0  # 轮询间隔下限（配合同帧去重避免高频空转）
FUTURES_POST_QUOTE_WAIT_SEC: float = 0.5  # 主行情返回后等待并发期货的宽限上限
SAME_FRAME_DEDUP_MAX_AGE_SEC: float = 6.0  # 同分钟内相同行情帧去重时间窗
FEISHU_PUSH_MAX_CONCURRENCY: int = 4  # 后台飞书推送并发上限
FEISHU_STOP_DRAIN_TIMEOUT_SEC: float = 5.0  # 服务停止时等待在途飞书推送的宽限上限


@dataclass
class CoreHealthMonitor:
    """
    交易时段核心健康状态追踪器：
    - 仅对核心监控失明故障推送盘中 HEALTH 告警（每类每交易日最多 1 次 + 恢复通知）：
      1) quote_degraded：主行情降级新浪或缺失启用标的，交易时段连续满 5 分钟
      2) baseline_insufficient：启动回填非 running 后仍有启用标的基线 < 3 日
    """

    tracking_date: str = ""
    quote_degraded_since: datetime | None = None
    quote_alert_date: str = ""
    quote_recovery_pending: bool = False
    baseline_alert_date: str = ""
    baseline_recovery_pending: bool = False

    def _reset_if_new_day(self, trade_date: str) -> None:
        if trade_date != self.tracking_date:
            self.tracking_date = trade_date
            self.quote_degraded_since = None
            self.quote_recovery_pending = False
            self.baseline_recovery_pending = False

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

    def sync_clocks(self, now: datetime, *, quote_is_degraded: bool) -> None:
        self._reset_if_new_day(now.strftime("%Y-%m-%d"))
        if not is_trading_time(now):
            return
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
        quote_provider: QuoteProvider | None = None,
        futures_provider: FuturesProvider | None = None,
    ) -> None:
        self.db = db
        self._transport = transport
        self.quote_provider: QuoteProvider = quote_provider or FreeQuoteProvider()
        self.futures_provider: FuturesProvider = futures_provider or SinaFuturesProvider()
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
        self._futures_unavailable: bool = False
        self._futures_post_quote_wait_sec: float = FUTURES_POST_QUOTE_WAIT_SEC
        self._last_frame_fingerprint: tuple[Any, ...] | None = None
        self._last_frame_slot: tuple[str, str | None] | None = None
        self._last_frame_at: datetime | None = None
        self._health_monitor = CoreHealthMonitor()
        self._push_tasks: set[asyncio.Task[Any]] = set()
        self._push_semaphore = asyncio.Semaphore(FEISHU_PUSH_MAX_CONCURRENCY)

    def _quote_degraded_status(
        self, enabled_codes: list[str], now: datetime | None = None
    ) -> tuple[bool, list[str]]:
        if not self.detector.latest_quotes:
            return False, []
        is_sina = self.detector.is_sina_fallback
        require_amount = requires_positive_turnover(now or now_cn())
        valid_codes = {
            q.code
            for q in self.detector.latest_quotes
            if is_valid_quote_snapshot(
                q.price, q.amount, require_amount=require_amount
            )
        }
        missing_codes = [c for c in enabled_codes if c not in valid_codes]
        return is_sina, missing_codes

    def _collect_degraded_items(self, now: datetime | None = None) -> list[DegradedItem]:
        """汇总全部非致命降级状态模型供内部告警判定与 API/SSE 序列化"""
        now = now or now_cn()
        today_str = now.strftime("%Y-%m-%d")
        items: list[DegradedItem] = []

        enabled_wl = [w for w in self.get_watchlist_models() if w.enabled]
        enabled_codes = [w.code for w in enabled_wl]

        # 1. baseline_insufficient: 启用标的中有分时基线交易日数 < 3 天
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

        # 3. quote_degraded: 主行情降级新浪，或本轮有效返回标的数量少于启用池
        is_sina, missing_codes = self._quote_degraded_status(enabled_codes, now=now)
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
        has_sh = any(w.exchange == "SH" for w in enabled_wl)
        has_sz = any(w.exchange == "SZ" for w in enabled_wl)
        sse_latest = self.db.get_latest_share_date("SH") if (has_sh and has_sz) else None
        szse_latest = self.db.get_latest_share_date("SZ") if has_sz else None
        szse_dropped = (
            ""
            if is_expected_preclose_szse_rollover(self.last_share_sync, szse_latest, now=now)
            else format_szse_dropped_detail(self.last_share_sync)
        )
        if szse_dropped:
            has_hard_share_issue = True
            share_reasons.append(f"最近一次深交所快照因日期校验未通过已丢弃（{szse_dropped}）")
        if has_sh and has_sz:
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

        # 5. futures_unavailable: 股指期货辅助接口暂不可用（info 级别，绝不推失明健康告警）
        if self.detector.latest_quotes and self._futures_unavailable:
            items.append(
                DegradedItem(
                    code="futures_unavailable",
                    severity="info",
                    label="期指辅助暂不可用",
                    detail="新浪股指期货（IF0/IH0/IC0/IM0）实时辅助接口暂不可用，期现因果因子已自动弃权，不影响 ETF 主行情轮询。",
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
        group_meta: dict[str, dict[str, Any]] = {}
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
                    "est_intraday_net_flow_yi": 0.0,
                    "avg_rel_premium_pct": 0.0,
                    "avg_iopv_premium_pct": 0.0,
                    "avg_iopv_premium_source": "index_proxy",
                    "base_secondary_share": None,
                    "secondary_share_surge": None,
                    "futures_causality": "UNAVAILABLE",
                    "dominant_pattern": None,
                    "direction_bias": "NEUTRAL",
                },
            )
            meta = group_meta.setdefault(
                g,
                {
                    "prem_sum": 0.0,
                    "eff_prem_sum": 0.0,
                    "valid_prem_count": 0,
                    "iopv_count": 0,
                    "patterns": [],
                    "strong_buy": 0,
                    "strong_sell": 0,
                    "warn_buy": 0,
                    "warn_sell": 0,
                },
            )
            if q.get("action_pattern"):
                meta["patterns"].append(q["action_pattern"])
            entry["etf_count"] += 1
            entry["total_amount_yi"] = round(entry["total_amount_yi"] + q["amount"] / 1e8, 2)
            entry["est_intraday_net_flow_yi"] = round(
                entry["est_intraday_net_flow_yi"] + float(q.get("est_intraday_net_flow_yi") or 0.0),
                2,
            )
            if float(q.get("price") or 0.0) > 0.0:
                meta["prem_sum"] += float(q.get("rel_premium_pct") or 0.0)
                meta["eff_prem_sum"] += float(
                    q.get("effective_premium_pct")
                    if q.get("effective_premium_pct") is not None
                    else (q.get("rel_premium_pct") or 0.0)
                )
                meta["valid_prem_count"] += 1
                if q.get("premium_source") == "iopv":
                    meta["iopv_count"] += 1
            sig_lvl = q.get("signal_level")
            sig_dir = q.get("signal_direction")
            if sig_lvl == "STRONG":
                entry["active_strong"] += 1
                if sig_dir == "BUY":
                    meta["strong_buy"] += 1
                elif sig_dir == "SELL":
                    meta["strong_sell"] += 1
            elif sig_lvl == "WARN":
                entry["active_warn"] += 1
                if sig_dir == "BUY":
                    meta["warn_buy"] += 1
                elif sig_dir == "SELL":
                    meta["warn_sell"] += 1

        for g, entry in groups.items():
            meta = group_meta[g]
            valid_cnt = meta["valid_prem_count"]
            entry["avg_rel_premium_pct"] = (
                round(meta["prem_sum"] / valid_cnt, 2) if valid_cnt > 0 else 0.0
            )
            entry["avg_iopv_premium_pct"] = (
                round(meta["eff_prem_sum"] / valid_cnt, 2) if valid_cnt > 0 else 0.0
            )
            entry["avg_iopv_premium_source"] = (
                "iopv" if meta["iopv_count"] > 0 else "index_proxy"
            )
            gm = self.detector.latest_group_metrics.get(g) or {}
            entry["base_secondary_share"] = gm.get("base_secondary_share")
            entry["secondary_share_surge"] = gm.get("secondary_share_surge")
            entry["futures_causality"] = self.detector.latest_group_causality.get(
                g, "UNAVAILABLE"
            )
            entry["dominant_pattern"] = pick_dominant_pattern(meta["patterns"])
            strong_net = meta["strong_buy"] - meta["strong_sell"]
            warn_net = meta["warn_buy"] - meta["warn_sell"]
            if strong_net > 0:
                entry["direction_bias"] = "BUY"
            elif strong_net < 0:
                entry["direction_bias"] = "SELL"
            elif warn_net > 0:
                entry["direction_bias"] = "BUY"
            elif warn_net < 0:
                entry["direction_bias"] = "SELL"
            else:
                entry["direction_bias"] = "NEUTRAL"

        total_est_flow_yi = round(
            sum(float(q.get("est_intraday_net_flow_yi") or 0.0) for q in quotes), 2
        )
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
            "futures": {
                sym: fq.model_dump() for sym, fq in self.detector.latest_futures.items()
            },
            "total_est_intraday_net_flow_yi": total_est_flow_yi,
            "est_flow_partial": self.detector.est_flow_partial,
            "groups": list(groups.values()),
            "quotes": quotes,
        }

    def get_watchlist_models(self) -> list[WatchlistItem]:
        return [WatchlistItem(**w) for w in self.db.get_watchlist()]

    @staticmethod
    def _effective_poll_interval_seconds() -> float:
        return max(MIN_POLL_INTERVAL_SEC, float(settings.poll_interval_seconds))

    async def start(self) -> None:
        poll_sec = self._effective_poll_interval_seconds()
        # 1. 盘中轮询任务（每 N 秒，配合同帧去重降低采样相位差）
        self.scheduler.add_job(
            self.poll_once,
            IntervalTrigger(seconds=poll_sec),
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
        logger.info("APScheduler started (poll=%ss).", poll_sec)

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

    async def drain_pending_pushes(self, timeout: float | None = None) -> None:
        """等待在途异步飞书推送任务完成（用于服务优雅停机与确定性测试断言）"""
        pending = list(self._push_tasks)
        if not pending:
            return
        if timeout is None:
            await asyncio.gather(*pending, return_exceptions=True)
            return
        _done, not_done = await asyncio.wait(pending, timeout=timeout)
        for task in not_done:
            task.cancel()
        if not_done:
            await asyncio.gather(*not_done, return_exceptions=True)

    async def stop(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        await self.drain_pending_pushes(timeout=FEISHU_STOP_DRAIN_TIMEOUT_SEC)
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

    def _schedule_alert_push(self, record: AlertRecord) -> asyncio.Task[None]:
        """在受并发限制的后台任务中异步发送飞书告警并回写状态，不阻塞行情轮询主循环"""

        async def _run_push() -> None:
            async with self._push_semaphore:
                await self._push_alert_and_update(record)

        task: asyncio.Task[None] = asyncio.create_task(_run_push())
        self._push_tasks.add(task)
        task.add_done_callback(self._push_tasks.discard)
        return task

    def _dispatch_health_alert(self, record: AlertRecord, muted: bool) -> None:
        should_push = False
        if muted:
            record.pushed = False
            record.push_error = "muted"
        elif self.notifier.is_configured():
            record.pushed = False
            record.push_error = ""
            should_push = True
        else:
            record.pushed = False
            record.push_error = "unconfigured"
        self._persist_and_broadcast_alert(record)
        if should_push:
            self._schedule_alert_push(record)

    def _is_quote_degraded_now(
        self, enabled_codes: list[str], now: datetime | None = None
    ) -> bool:
        is_sina, missing_codes = self._quote_degraded_status(enabled_codes, now=now)
        return is_sina or bool(missing_codes)

    @staticmethod
    def _build_frame_fingerprint(
        source: str,
        quotes: list[Any],
        benchmarks: dict[str, dict[str, Any]],
        futures: dict[str, FuturesQuote],
    ) -> tuple[Any, ...]:
        q_sig = tuple(
            sorted(
                (
                    q.code,
                    q.price,
                    q.volume,
                    q.amount,
                    q.outer_vol,
                    q.inner_vol,
                    q.iopv,
                    q.bid5_amount_wan,
                    q.ask5_amount_wan,
                )
                for q in quotes
            )
        )
        b_sig = tuple((k, (v or {}).get("price")) for k, v in sorted(benchmarks.items()))
        f_sig = tuple((k, v.price, v.volume) for k, v in sorted(futures.items()))
        return (source, q_sig, b_sig, f_sig)

    @staticmethod
    def _frame_slot_key(now: datetime) -> tuple[str, str | None]:
        minute_hhmm, _is_tail = classify_intraday_minute_slot(now)
        return (now.strftime("%Y-%m-%d"), minute_hhmm)

    def _is_duplicate_frame(
        self,
        fingerprint: tuple[Any, ...],
        *,
        now: datetime,
        evaluate_alerts: bool,
    ) -> bool:
        if not evaluate_alerts:
            return False
        if self._last_frame_fingerprint is None or self._last_frame_at is None:
            return False
        if fingerprint != self._last_frame_fingerprint:
            return False
        if self._frame_slot_key(now) != self._last_frame_slot:
            return False
        elapsed = (now - self._last_frame_at).total_seconds()
        return 0.0 <= elapsed < SAME_FRAME_DEDUP_MAX_AGE_SEC

    async def refresh_snapshot_now(
        self, evaluate_alerts: bool = False, now: datetime | None = None
    ) -> list[AlertRecord]:
        now = now or now_cn()
        wl = self.get_watchlist_models()
        client = self.get_http_client()

        # ETF 主行情与股指期货并发拉取，消除期货串行网络耗时与慢响应拖累
        quote_task = asyncio.create_task(
            self.quote_provider.fetch_quotes(wl, client=client)
        )
        futures_task = asyncio.create_task(
            self.futures_provider.fetch_futures({}, client=client)
        )

        try:
            quotes, benchmarks, source = await quote_task
        except BaseException:
            if not futures_task.done():
                futures_task.cancel()
            await asyncio.gather(futures_task, return_exceptions=True)
            raise

        futures: dict[str, FuturesQuote] = {}
        try:
            futures = await asyncio.wait_for(
                futures_task, timeout=self._futures_post_quote_wait_sec
            )
            if not futures:
                logger.warning("Index futures fetch returned empty payload (isolated)")
                self._futures_unavailable = True
            else:
                apply_futures_basis(futures, benchmarks)
                self._futures_unavailable = False
        except asyncio.TimeoutError:
            futures_task.cancel()
            await asyncio.gather(futures_task, return_exceptions=True)
            logger.warning(
                "Index futures fetch exceeded post-quote wait %.2fs (isolated)",
                self._futures_post_quote_wait_sec,
            )
            self._futures_unavailable = True
            futures = {}
        except Exception as e:
            logger.warning("Index futures fetch failed (isolated): %s", e)
            self._futures_unavailable = True
            futures = {}

        enabled_codes = [w.code for w in wl if w.enabled]
        fingerprint = self._build_frame_fingerprint(source, quotes, benchmarks, futures)
        if self._is_duplicate_frame(fingerprint, now=now, evaluate_alerts=evaluate_alerts):
            self._health_monitor.sync_clocks(
                now,
                quote_is_degraded=self._is_quote_degraded_now(enabled_codes, now=now),
            )
            return []

        if evaluate_alerts:
            self._last_frame_fingerprint = fingerprint
            self._last_frame_slot = self._frame_slot_key(now)
            self._last_frame_at = now

        alerts = self.detector.process_quotes(
            quotes,
            benchmarks,
            source,
            now=now,
            record_minute_bars=is_trading_time(now),
            evaluate_alerts=evaluate_alerts,
            futures=futures,
        )
        self._health_monitor.sync_clocks(
            now,
            quote_is_degraded=self._is_quote_degraded_now(enabled_codes, now=now),
        )
        self.broadcaster.publish("snapshot", self.build_live_snapshot(now=now))
        return alerts

    def _persist_and_broadcast_alert(self, record: AlertRecord) -> None:
        alert_id = self.db.insert_alert(record.model_dump())
        record.id = alert_id
        self.broadcaster.publish("alert", record.model_dump())

    async def _push_alert_and_update(self, record: AlertRecord) -> None:
        try:
            ok, err = await self.notifier.send_alert(record)
        except Exception as e:
            logger.warning("Feishu alert push raised exception: %s", e)
            ok, err = False, str(e)
        record.pushed = ok
        record.push_error = err
        if record.id is not None:
            self.db.update_alert_push_status(record.id, ok, err)
            self.broadcaster.publish(
                "alert_updated",
                {"id": record.id, "pushed": ok, "push_error": err},
            )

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

            # 数据源恢复通知（全源断连及恢复属于最高级失明守护，刻意穿透静音，但仍校验飞书配置）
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
                self._dispatch_health_alert(rec, muted=False)

            self.detector.consecutive_errors = 0

            # 检查核心监控失明告警（主行情退化满 5m / 基线不足 3 日）与恢复通知；份额异常不独立弹窗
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
                self._dispatch_health_alert(h_rec, muted)

            # 处理新产生的盘中异动告警（4 路独立高信噪比推送开关路由）：
            # 先全量落库并立即通过 SSE 推送至看板，再通过后台异步任务派发飞书并回写状态，绝不阻塞下一轮轮询
            thresholds = self.db.get_thresholds()
            to_push: list[AlertRecord] = []
            notifier_ready = self.notifier.is_configured()
            for al in alerts:
                if al.category == "FAST_RESONANCE":
                    should_push = bool(thresholds.get("enable_radar_resonance_push", True))
                elif al.category == "FAST_SINGLE":
                    should_push = bool(thresholds.get("enable_radar_single_push", False))
                else:
                    should_push = (
                        (al.level == "STRONG" and bool(thresholds.get("enable_nt_strong_push", True)))
                        or (al.level == "WARN" and bool(thresholds.get("enable_nt_warn_push", False)))
                    )
                if muted:
                    al.pushed = False
                    al.push_error = "muted"
                elif should_push and notifier_ready:
                    al.pushed = False
                    al.push_error = ""
                    to_push.append(al)
                else:
                    al.pushed = False
                    al.push_error = "push_disabled_or_unconfigured"
                self._persist_and_broadcast_alert(al)

            for al in to_push:
                self._schedule_alert_push(al)
        except Exception as e:
            self.detector.consecutive_errors += 1
            logger.error("Poll error (#%d): %s", self.detector.consecutive_errors, e)
            # 连续失败超过约 2 分钟触发最高级失明健康告警（刻意穿透静音）
            threshold_errs = max(10, int(120 / self._effective_poll_interval_seconds()))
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
                    summary=f"腾讯/新浪行情已连续失败 {self.detector.consecutive_errors} 次（最近错误：{e}），系统将持续自动重试。",
                )
                self._dispatch_health_alert(hl, muted=False)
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
        # 在清理当日盘中累加器前先持久化盘中估算净流，供次日 08:45 实锤对照
        est_flow_partial = self.detector.est_flow_partial
        self.detector.persist_intraday_flow_estimates(now.strftime("%Y-%m-%d"), now=now)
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
            est_flow_partial=est_flow_partial,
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
            self.db, last_share_sync=sync_res, now=now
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
