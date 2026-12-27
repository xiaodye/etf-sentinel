from __future__ import annotations

import logging
import statistics
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, NamedTuple

from app.calendar_cn import (
    classify_intraday_minute_slot,
    expected_trading_minutes_by,
    is_continuous_trading_clock,
    minute_endpoint_for_baseline,
    now_cn,
    recent_trading_minute_labels,
    requires_positive_turnover,
)
from app.config import INDEX_FUTURES_MAP, LARGE_CAP_GROUPS
from app.db import Database
from app.engine.scoring import (
    action_pattern_label,
    attribution_label,
    classify_microstructure,
    compute_minute_est_net_flow_yi,
    compute_resonance_confidence,
    pick_dominant_pattern,
    score_national_team_signal,
)
from app.models import (
    ActionPattern,
    AlertRecord,
    FuturesCausality,
    FuturesQuote,
    RadarAttribution,
    RealtimeQuote,
)

logger = logging.getLogger(__name__)


@dataclass
class FuturesTickSample:
    ts: datetime
    price: float
    basis_pct: float


@dataclass
class TickSample:
    ts: datetime
    hhmm: str
    quote_source: str
    price: float
    amount: float               # 当日累计成交额（元）
    volume: float               # 当日累计成交量（股）
    outer_vol: float | None
    inner_vol: float | None
    effective_premium_pct: float = 0.0
    premium_source: str = "index_proxy"


@dataclass
class WindowDelta:
    amount_yuan: float = 0.0
    price_pct: float = 0.0
    outer_inner_lots: float | None = None
    ofi: float | None = None
    delta_prem: float | None = None
    elapsed_sec: float = 0.0


@dataclass
class MinuteBaseline:
    median_amounts: dict[str, float]
    days_count: int


@dataclass
class MinuteBarAccumulator:
    hhmm: str
    open: float
    high: float
    low: float
    close: float
    start_amount: float
    start_volume: float
    last_amount: float
    last_volume: float
    start_outer: float | None = None
    start_inner: float | None = None
    last_outer: float | None = None
    last_inner: float | None = None
    last_prem: float = 0.0
    last_pattern: ActionPattern | None = None
    had_missing_oi: bool = False
    flow_closed: bool = False
    flushed: bool = False
    flushed_amount: float = 0.0

    @property
    def bar_amount(self) -> float:
        return max(0.0, self.last_amount - self.start_amount)

    @property
    def bar_volume(self) -> float:
        return max(0.0, self.last_volume - self.start_volume)

    @property
    def bar_outer(self) -> float:
        if self.had_missing_oi or self.start_outer is None or self.last_outer is None:
            return 0.0
        return max(0.0, self.last_outer - self.start_outer)

    @property
    def bar_inner(self) -> float:
        if self.had_missing_oi or self.start_inner is None or self.last_inner is None:
            return 0.0
        return max(0.0, self.last_inner - self.start_inner)

    def estimate_flow_yi(self) -> float:
        if self.had_missing_oi:
            return 0.0
        return compute_minute_est_net_flow_yi(
            self.bar_amount,
            self.bar_outer,
            self.bar_inner,
            self.last_prem,
            self.last_pattern,
        )

    @property
    def is_active_minute(self) -> bool:
        return self.hhmm != "13:00"

    @property
    def has_oi_volume(self) -> bool:
        return self.is_active_minute and (self.bar_outer + self.bar_inner) > 0

    def has_unflushed_data(self) -> bool:
        return (not self.flushed) or self.last_amount > self.flushed_amount


class IntradayFlowSnapshot(NamedTuple):
    est_flow_yi: float
    valid_minutes: int
    total_minutes: int
    partial: bool
    first_hhmm: str


class MinuteBarUpdate(NamedTuple):
    is_tail_flush: bool
    is_close_tail: bool
    bar_closed: bool


def _is_directional(direction: str) -> bool:
    return direction in ("BUY", "SELL")


@dataclass
class IntradayFlowTracker:
    closed_flow_yi: float = 0.0
    valid_minutes: int = 0
    total_minutes: int = 0
    partial: bool = False
    first_hhmm: str = ""

    def note_first_hhmm(self, hhmm: str) -> None:
        if hhmm and not self.first_hhmm:
            self.first_hhmm = hhmm

    def effective_first_hhmm(self, acc: MinuteBarAccumulator | None) -> str:
        return self.first_hhmm or (acc.hhmm if acc is not None else "")

    def record_bar(self, acc: MinuteBarAccumulator) -> bool:
        if acc.flow_closed:
            return False
        self.note_first_hhmm(acc.hhmm)
        if acc.is_active_minute:
            self.total_minutes += 1
        if acc.had_missing_oi:
            self.partial = True
        else:
            bar_flow = acc.estimate_flow_yi()
            self.closed_flow_yi = round(self.closed_flow_yi + bar_flow, 4)
            if acc.has_oi_volume:
                self.valid_minutes += 1
        acc.flow_closed = True
        return True

    def has_coverage_gap(
        self, acc: MinuteBarAccumulator | None, expected_minutes: int | None
    ) -> bool:
        first = self.effective_first_hhmm(acc)
        if first and first != "09:30":
            return True
        if expected_minutes is not None and expected_minutes > 0:
            live_extra = (
                1
                if (acc is not None and not acc.flow_closed and acc.is_active_minute)
                else 0
            )
            covered = self.total_minutes + live_extra
            if (expected_minutes - covered) >= 5:
                return True
        return False

    def snapshot(
        self,
        acc: MinuteBarAccumulator | None,
        *,
        expected_minutes: int | None = None,
        include_live: bool = True,
    ) -> IntradayFlowSnapshot:
        first = self.effective_first_hhmm(acc)
        partial = self.partial or self.has_coverage_gap(acc, expected_minutes)
        if not include_live:
            return IntradayFlowSnapshot(
                est_flow_yi=round(self.closed_flow_yi, 2),
                valid_minutes=self.valid_minutes,
                total_minutes=self.total_minutes,
                partial=partial,
                first_hhmm=first,
            )
        live_flow = (
            0.0
            if (acc is None or acc.flow_closed or acc.had_missing_oi)
            else acc.estimate_flow_yi()
        )
        valid_mins = self.valid_minutes
        total_mins = self.total_minutes
        if acc is not None and not acc.flow_closed:
            if acc.is_active_minute:
                total_mins += 1
            if acc.had_missing_oi:
                partial = True
            elif acc.has_oi_volume:
                valid_mins += 1
        return IntradayFlowSnapshot(
            est_flow_yi=round(self.closed_flow_yi + live_flow, 2),
            valid_minutes=valid_mins,
            total_minutes=total_mins,
            partial=partial,
            first_hhmm=first,
        )


@dataclass
class ActiveTrigger:
    ts: datetime
    code: str
    name: str
    index_group: str
    direction: str              # BUY / SELL / NEUTRAL
    pct_30s: float
    pct_60s: float
    vol_ratio_30s: float
    vol_ratio_1m: float
    vol_ratio_5m: float
    amount_30s_wan: float
    amount_1m_wan: float
    amount_5m_wan: float
    rel_premium_pct: float
    pct_chg: float
    role: str = "leader"
    delta_prem_60s: float = 0.0
    ofi_60s: float | None = None
    action_pattern: ActionPattern | None = None
    confidence_score: int = 0
    est_intraday_net_flow_yi: float = 0.0
    evidence: list[str] | None = None

    @property
    def peak_vol_ratio(self) -> float:
        return max(self.vol_ratio_5m, self.vol_ratio_1m, self.vol_ratio_30s)

    def to_metric_item(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "index_group": self.index_group,
            "role": self.role,
            "pct_30s": self.pct_30s,
            "pct_60s": self.pct_60s,
            "pct_chg": self.pct_chg,
            "vol_ratio": self.peak_vol_ratio,
            "vol_ratio_30s": self.vol_ratio_30s,
            "vol_ratio_1m": self.vol_ratio_1m,
            "vol_ratio_5m": self.vol_ratio_5m,
            "amount_30s_wan": self.amount_30s_wan,
            "amount_1m_wan": self.amount_1m_wan,
            "amount_5m_wan": self.amount_5m_wan,
            "rel_premium_pct": self.rel_premium_pct,
            "delta_prem_60s": self.delta_prem_60s,
            "ofi_60s": self.ofi_60s,
            "action_pattern": self.action_pattern,
            "confidence_score": self.confidence_score,
            "est_intraday_net_flow_yi": self.est_intraday_net_flow_yi,
        }


@dataclass
class FastSignalMatch:
    level: Literal["WARN", "STRONG"]
    direction: Literal["BUY", "SELL"]
    trigger_window: Literal["30s", "60s"]
    trigger_pct: float
    threshold_pct: float
    slope_ratio: float
    short_vol_ratio: float
    no_baseline: bool
    reason: str


@dataclass
class VolumeSignalMatch:
    level: Literal["WARN", "STRONG"]
    direction: Literal["BUY", "SELL", "NEUTRAL"]
    action_pattern: ActionPattern
    confidence_score: int
    evidence: list[str]
    pct_5m: float


class AnomalyDetector:
    """
    国家队宽基 ETF 盘中双轨异动与多标的共振检测引擎：
    - 轨道 A（极速急拉/急跌）：30s 极速窗 + 60s 确认窗，按大盘/高弹性分层斜率阈值 + 轻量化量比/低保底成交额
    - 轨道 B（放量与共振）：1m/5m 历史同时段基线放量 + 相对指数溢价 + 内外盘与五档盘口共振
    - 短窗优先多空分类，方向隔离冷却支持 V 型反转即时穿透，开盘前 3m/5m 独立降敏
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self._current_date: str = ""
        # code -> deque[TickSample] (保留近 15 分钟快照，3s 轮询约 300 条)
        self._ticks: dict[str, deque[TickSample]] = {}
        # symbol -> deque[FuturesTickSample] (四大股指期货短窗采样)
        self._futures_ticks: dict[str, deque[FuturesTickSample]] = {}
        # group -> deque[(ts, price)] (基准指数 5m 涨跌幅追踪，供托底/压盘微结构判定)
        self._bench_ticks: dict[str, deque[tuple[datetime, float]]] = {}
        # code -> MinuteBaseline (历史同时段均值 + 可用基线天数)
        self._baselines: dict[str, MinuteBaseline] = {}
        # code -> 当日盘中分钟累加器
        self._minute_acc: dict[str, MinuteBarAccumulator] = {}
        # code -> 当日盘中实时净流估算追踪器
        self._flow_trackers: dict[str, IntradayFlowTracker] = {}
        # 近期放量触发池（用于 180s 放量共振窗口聚合）
        self._recent_triggers: dict[str, ActiveTrigger] = {}
        # 近期极速触发池（用于 60s 极速共振窗口聚合）
        self._recent_fast_triggers: dict[str, ActiveTrigger] = {}
        # 冷却时间戳 key -> datetime（均按 BUY/SELL 方向隔离）
        self._cooldowns: dict[str, datetime] = {}
        # 最新状态缓存（供 Web 看板秒查）
        self.latest_quotes: list[RealtimeQuote] = []
        self.latest_benchmarks: dict[str, dict[str, Any]] = {}
        self.latest_futures: dict[str, FuturesQuote] = {}
        self.latest_group_causality: dict[str, FuturesCausality] = {}
        self.latest_group_metrics: dict[str, dict[str, Any]] = {}
        self.latest_source: str = ""
        self.last_poll_at: str = ""
        self._last_eval_now: datetime | None = None
        self.consecutive_errors: int = 0
        self.health_alert_sent: bool = False

    @property
    def is_sina_fallback(self) -> bool:
        return any(q.quote_source == "sina" for q in self.latest_quotes) or (
            self.latest_source.startswith("sina")
        )

    def _expected_flow_minutes(self, now: datetime | None = None) -> int | None:
        ref = now or self._last_eval_now
        if ref is None:
            return None
        return expected_trading_minutes_by(ref)

    @property
    def est_flow_partial(self) -> bool:
        expected_mins = self._expected_flow_minutes()
        codes = set(self._flow_trackers.keys()) | set(self._minute_acc.keys())
        for code in codes:
            tracker = self._flow_trackers.get(code) or IntradayFlowTracker()
            acc = self._minute_acc.get(code)
            if tracker.snapshot(acc, expected_minutes=expected_mins).partial:
                return True
        return False

    def _reset_if_new_day(self, trade_date: str) -> None:
        if trade_date != self._current_date:
            self._current_date = trade_date
            self._ticks.clear()
            self._futures_ticks.clear()
            self._bench_ticks.clear()
            self._baselines.clear()
            self._minute_acc.clear()
            self._flow_trackers.clear()
            self._recent_triggers.clear()
            self._recent_fast_triggers.clear()
            self._cooldowns.clear()
            self.latest_futures.clear()
            self.latest_group_causality.clear()
            self.latest_group_metrics.clear()
            # 同交易日进程重启时，从 SQLite 自动回载重启前已封口落库的当日估流
            for row in self.db.get_intraday_flow_estimates_by_date(trade_date):
                code = str(row["code"])
                self._flow_trackers[code] = IntradayFlowTracker(
                    closed_flow_yi=float(row.get("est_intraday_net_flow_yi") or 0.0),
                    valid_minutes=int(row.get("valid_minutes") or 0),
                    total_minutes=int(row.get("total_minutes") or 0),
                    partial=bool(row.get("partial")),
                    first_hhmm=str(row.get("first_hhmm") or ""),
                )

    def _get_baseline_info(
        self, code: str, trade_date: str, lookback_days: int
    ) -> MinuteBaseline:
        cached = self._baselines.get(code)
        if cached is None:
            bmap, days_count = self.db.get_minute_baseline_with_days(
                code, exclude_date=trade_date, lookback_days=lookback_days
            )
            cached = MinuteBaseline(median_amounts=bmap, days_count=days_count)
            self._baselines[code] = cached
        return cached

    def invalidate_baselines(self, *, clear_minute_acc: bool = False) -> None:
        self._baselines.clear()
        if clear_minute_acc:
            self._minute_acc.clear()

    def is_muted(self, now: datetime | None = None) -> bool:
        now = now or now_cn()
        mute = self.db.get_config("mute_state", {})
        until_str = mute.get("muted_until")
        if not until_str:
            return False
        try:
            until = datetime.fromisoformat(until_str)
            if until.tzinfo is None and now.tzinfo is not None:
                until = until.replace(tzinfo=now.tzinfo)
            return now < until
        except ValueError:
            return False

    def _flush_minute_acc(
        self, code: str, trade_date: str, acc: MinuteBarAccumulator, *, mark_flushed_even_if_zero: bool = False
    ) -> None:
        bar_amt = acc.bar_amount
        if bar_amt > 0:
            self.db.upsert_minute_bars(
                [
                    (
                        code,
                        trade_date,
                        acc.hhmm,
                        acc.open,
                        acc.close,
                        acc.high,
                        acc.low,
                        acc.bar_volume,
                        bar_amt,
                    )
                ]
            )
            acc.flushed = True
            acc.flushed_amount = acc.last_amount
        elif mark_flushed_even_if_zero:
            acc.flushed = True
            acc.flushed_amount = acc.last_amount

    def _finalize_bar_flow(self, code: str, acc: MinuteBarAccumulator) -> bool:
        return self._flow_trackers.setdefault(code, IntradayFlowTracker()).record_bar(acc)

    def _current_est_flow_yi(self, code: str) -> float:
        tracker = self._flow_trackers.get(code) or IntradayFlowTracker()
        return tracker.snapshot(
            self._minute_acc.get(code), expected_minutes=self._expected_flow_minutes()
        ).est_flow_yi

    def persist_intraday_flow_estimates(
        self,
        trade_date: str | None = None,
        *,
        now: datetime | None = None,
        include_live: bool = True,
    ) -> int:
        """将当日各标的盘中估算净流持久化至 daily_intraday_flow_estimates"""
        td = trade_date or self._current_date
        if not td:
            return 0
        codes = sorted(set(self._flow_trackers.keys()) | set(self._minute_acc.keys()))
        if not codes:
            return 0
        expected_mins = self._expected_flow_minutes(now)
        rows: list[dict[str, Any]] = []
        for code in codes:
            tracker = self._flow_trackers.get(code) or IntradayFlowTracker()
            snap = tracker.snapshot(
                self._minute_acc.get(code),
                expected_minutes=expected_mins,
                include_live=include_live,
            )
            rows.append(
                {
                    "trade_date": td,
                    "code": code,
                    "est_intraday_net_flow_yi": snap.est_flow_yi,
                    "valid_minutes": snap.valid_minutes,
                    "total_minutes": snap.total_minutes,
                    "partial": snap.partial,
                    "first_hhmm": snap.first_hhmm,
                }
            )
        return self.db.upsert_intraday_flow_estimates(rows)

    @staticmethod
    def _has_valid_oi(q: RealtimeQuote, slot_hhmm: str | None) -> bool:
        """判断内外盘数据是否有效：缺失为 False；连续竞价（非 09:30 集合竞价）出现有成交额却累计内外盘全 0 也视作缺失"""
        if q.outer_vol is None or q.inner_vol is None:
            return False
        if (
            slot_hhmm != "09:30"
            and q.amount > 0
            and q.outer_vol == 0.0
            and q.inner_vol == 0.0
        ):
            return False
        return True

    def _open_minute_acc(
        self,
        q: RealtimeQuote,
        slot_hhmm: str,
        start_amount: float,
        start_volume: float,
        start_outer: float | None = None,
        start_inner: float | None = None,
    ) -> MinuteBarAccumulator:
        has_oi = self._has_valid_oi(q, slot_hhmm)
        tracker = self._flow_trackers.setdefault(q.code, IntradayFlowTracker())
        tracker.note_first_hhmm(slot_hhmm)
        if not has_oi:
            tracker.partial = True
        eff_outer = q.outer_vol if has_oi else None
        eff_inner = q.inner_vol if has_oi else None
        acc = MinuteBarAccumulator(
            hhmm=slot_hhmm,
            open=q.price,
            high=q.price,
            low=q.price,
            close=q.price,
            start_amount=start_amount,
            start_volume=start_volume,
            last_amount=q.amount,
            last_volume=q.volume,
            start_outer=(
                0.0
                if (has_oi and slot_hhmm == "09:30" and start_outer is None)
                else (start_outer if (has_oi and start_outer is not None) else eff_outer)
            ),
            start_inner=(
                0.0
                if (has_oi and slot_hhmm == "09:30" and start_inner is None)
                else (start_inner if (has_oi and start_inner is not None) else eff_inner)
            ),
            last_outer=eff_outer,
            last_inner=eff_inner,
            last_prem=q.effective_premium_pct,
            last_pattern=q.action_pattern,
            had_missing_oi=(not has_oi),
            flow_closed=False,
            flushed=False,
            flushed_amount=start_amount,
        )
        self._minute_acc[q.code] = acc
        return acc

    def _update_minute_bar(
        self, q: RealtimeQuote, trade_date: str, now: datetime
    ) -> MinuteBarUpdate:
        """按与腾讯一致的「分钟终点」口径实时聚合 1 分钟 K 线，并在 11:30/15:00 收尾轮询立即封口落库"""
        slot_hhmm, is_tail_flush = classify_intraday_minute_slot(now)
        if slot_hhmm is None:
            return MinuteBarUpdate(False, False, False)

        has_oi = self._has_valid_oi(q, slot_hhmm)
        bar_closed = False
        acc = self._minute_acc.get(q.code)
        if acc is None:
            start_amt = 0.0 if slot_hhmm == "09:30" else q.amount
            start_vol = 0.0 if slot_hhmm == "09:30" else q.volume
            acc = self._open_minute_acc(q, slot_hhmm, start_amt, start_vol)
        elif acc.hhmm != slot_hhmm:
            bar_closed = self._finalize_bar_flow(q.code, acc)
            if acc.has_unflushed_data():
                self._flush_minute_acc(q.code, trade_date, acc)
            acc = self._open_minute_acc(
                q,
                slot_hhmm,
                acc.last_amount,
                acc.last_volume,
                start_outer=acc.last_outer if (has_oi and not acc.had_missing_oi) else None,
                start_inner=acc.last_inner if (has_oi and not acc.had_missing_oi) else None,
            )
        else:
            acc.high = max(acc.high, q.price)
            acc.low = min(acc.low, q.price) if acc.low > 0 else q.price
            acc.close = q.price
            acc.last_amount = q.amount
            acc.last_volume = q.volume
            acc.last_prem = q.effective_premium_pct
            if not has_oi:
                acc.had_missing_oi = True
                self._flow_trackers.setdefault(q.code, IntradayFlowTracker()).partial = True
            else:
                if acc.start_outer is None:
                    acc.start_outer = q.outer_vol
                if acc.start_inner is None:
                    acc.start_inner = q.inner_vol
                acc.last_outer = q.outer_vol
                acc.last_inner = q.inner_vol

        if is_tail_flush:
            if acc.has_unflushed_data():
                self._flush_minute_acc(q.code, trade_date, acc, mark_flushed_even_if_zero=True)
            return MinuteBarUpdate(
                is_tail_flush=True,
                is_close_tail=(slot_hhmm == "15:00"),
                bar_closed=bar_closed,
            )
        return MinuteBarUpdate(False, False, bar_closed)

    def get_live_minute_bar(self, code: str, trade_date: str) -> dict[str, Any] | None:
        """返回当日尚未封口落库的当前分钟实时累加棒（已封口或跨日返回 None，不覆盖官方回填数据）"""
        if trade_date != self._current_date:
            return None
        acc = self._minute_acc.get(code)
        if acc is None or acc.flushed or acc.close <= 0:
            return None
        return {
            "hhmm": acc.hhmm,
            "close_price": acc.close,
            "volume": acc.bar_volume,
            "amount": acc.bar_amount,
        }

    def _window_delta(
        self, samples: deque[TickSample], now: datetime, seconds: int
    ) -> WindowDelta:
        """在同一主行情源（quote_source）的连续有效区间内计算滚动窗口增量"""
        if len(samples) < 2:
            return WindowDelta()
        latest = samples[-1]
        same_src: list[TickSample] = []
        for s in reversed(samples):
            if s.quote_source != latest.quote_source:
                break
            same_src.append(s)
        if len(same_src) < 2:
            return WindowDelta()
        same_src.reverse()

        cutoff = now - timedelta(seconds=seconds)
        ref = same_src[0]
        for s in same_src:
            if s.ts >= cutoff:
                ref = s
                break
        elapsed = (latest.ts - ref.ts).total_seconds()
        if elapsed < 5:
            return WindowDelta(elapsed_sec=elapsed)
        amt_delta = max(0.0, latest.amount - ref.amount)
        pct_delta = (
            ((latest.price - ref.price) / ref.price * 100.0)
            if (ref.price > 0 and latest.price > 0)
            else 0.0
        )
        oi_delta: float | None = None
        ofi_val: float | None = None
        if (
            latest.outer_vol is not None
            and ref.outer_vol is not None
            and latest.inner_vol is not None
            and ref.inner_vol is not None
        ):
            delta_outer = max(0.0, latest.outer_vol - ref.outer_vol)
            delta_inner = max(0.0, latest.inner_vol - ref.inner_vol)
            oi_delta = delta_outer - delta_inner
            total_oi = delta_outer + delta_inner
            if total_oi > 0:
                ofi_val = round(oi_delta / total_oi, 3)

        delta_prem: float | None = None
        if elapsed >= 20 and latest.premium_source == ref.premium_source:
            delta_prem = round(latest.effective_premium_pct - ref.effective_premium_pct, 3)

        return WindowDelta(
            amount_yuan=amt_delta,
            price_pct=pct_delta,
            outer_inner_lots=oi_delta,
            ofi=ofi_val,
            delta_prem=delta_prem,
            elapsed_sec=elapsed,
        )

    def _build_chart_points(
        self,
        code: str,
        trade_date: str,
        now: datetime,
        latest_price: float,
        dq: deque[TickSample],
    ) -> list[dict[str, Any]]:
        """
        打包近 20–30 分钟分时走势点列（融合 DB 分钟线 + 最近 3 分钟高频 3 秒级采样抽稀），
        总点数控制在 <= 45 个，时间严格递增，无零价或空值脏点。
        """
        hf_cutoff = now - timedelta(seconds=180)
        latest_src = dq[-1].quote_source if dq else ""
        recent_ticks: list[TickSample] = []
        for s in reversed(dq):
            if s.ts < hf_cutoff:
                break
            if latest_src and s.quote_source != latest_src:
                break
            if s.price > 0:
                recent_ticks.append(s)
        recent_ticks.reverse()

        kept_ticks: list[TickSample] = []
        if recent_ticks:
            if len(recent_ticks) <= 15:
                kept_ticks = list(recent_ticks)
            else:
                min_idx = min(range(len(recent_ticks)), key=lambda i: recent_ticks[i].price)
                max_idx = max(range(len(recent_ticks)), key=lambda i: recent_ticks[i].price)
                must_keep = {0, len(recent_ticks) - 1, min_idx, max_idx}
                last_kept_ts: datetime | None = None
                for idx, tick in enumerate(recent_ticks):
                    if idx in must_keep or last_kept_ts is None or (tick.ts - last_kept_ts).total_seconds() >= 15:
                        kept_ticks.append(tick)
                        last_kept_ts = tick.ts

        hf_start_hhmm = kept_ticks[0].ts.strftime("%H:%M") if kept_ticks else now.strftime("%H:%M")

        raw_bars = self.db.get_intraday_bars(code, trade_date)
        hist_bars = [
            b
            for b in raw_bars
            if float(b.get("close_price") or 0.0) > 0 and str(b.get("hhmm") or "") < hf_start_hhmm
        ][-30:]

        max_total = 45
        max_hist = max(0, max_total - max(1, len(kept_ticks)))
        if len(hist_bars) > max_hist and max_hist > 0:
            if max_hist == 1:
                hist_bars = [hist_bars[-1]]
            else:
                step = (len(hist_bars) - 1) / (max_hist - 1)
                indices = sorted({round(i * step) for i in range(max_hist)})
                hist_bars = [hist_bars[i] for i in indices]

        points_by_time: dict[str, float] = {}
        for b in hist_bars:
            points_by_time[str(b["hhmm"])] = round(float(b["close_price"]), 4)
        for tick in kept_ticks:
            points_by_time[tick.ts.strftime("%H:%M:%S")] = round(float(tick.price), 4)
        if not kept_ticks and latest_price > 0:
            points_by_time[now.strftime("%H:%M:%S")] = round(float(latest_price), 4)

        return [{"time": t, "price": points_by_time[t]} for t in sorted(points_by_time.keys())]

    @staticmethod
    def _estimate_baseline_window(
        baseline_map: dict[str, float], now: datetime, minutes: int
    ) -> float:
        """按「分钟终点」口径向前回溯近 N 个有效交易分钟，汇总历史同时段中位数成交额（元）"""
        if not baseline_map or minutes <= 0:
            return 0.0
        labels = recent_trading_minute_labels(now, minutes)
        if not labels:
            return 0.0
        non_zero_vals = [v for v in baseline_map.values() if v > 0]
        fallback_val = (
            float(statistics.median(non_zero_vals))
            if non_zero_vals
            else float(statistics.median(baseline_map.values()))
        )
        total = sum(baseline_map.get(hhmm, fallback_val) for hhmm in labels)
        if len(labels) < minutes:
            total = total * (minutes / len(labels))
        return total

    @staticmethod
    def _evaluate_fast_signal(
        q: RealtimeQuote,
        *,
        eff_base_30s: float,
        eff_base_1m: float,
        thresholds: dict[str, Any],
        fast_guard_mult: float,
    ) -> FastSignalMatch | None:
        """评估轨道 A：极速急拉/急跌快信号"""
        is_large = q.index_group in LARGE_CAP_GROUPS
        th_30s = (
            float(thresholds.get("fast_pct_30s_large", 0.30))
            if is_large
            else float(thresholds.get("fast_pct_30s_high_beta", 0.50))
        ) * fast_guard_mult
        th_60s = (
            float(thresholds.get("fast_pct_60s_large", 0.45))
            if is_large
            else float(thresholds.get("fast_pct_60s_high_beta", 0.75))
        ) * fast_guard_mult

        r30 = abs(q.pct_30s) / th_30s if th_30s > 0 else 0.0
        r60 = abs(q.pct_60s) / th_60s if th_60s > 0 else 0.0
        if r30 >= 1.0:
            trigger_window: Literal["30s", "60s"] = "30s"
            trigger_pct = q.pct_30s
            threshold_pct = th_30s
            same_sign_60s = (q.pct_30s > 0 and q.pct_60s > 0) or (q.pct_30s < 0 and q.pct_60s < 0)
            slope_ratio = max(r30, r60) if same_sign_60s else r30
        elif r60 >= 1.0:
            trigger_window = "60s"
            trigger_pct = q.pct_60s
            threshold_pct = th_60s
            slope_ratio = r60
        else:
            return None

        fast_vol_ratio = float(thresholds.get("fast_vol_ratio", 2.0))
        fast_min_30s = float(thresholds.get("fast_min_amount_30s_wan", 300.0))
        fast_min_1m = float(thresholds.get("fast_min_amount_1m_wan", 500.0))
        # 流动性自适应成交保底：防止高流动性主龙头因固定 300 万噪点误触极速雷达；
        # 12s–19s 期间 eff_base_1m 尚未就绪（为 0），此时只采信 30s 自适应门槛避免绕过
        adaptive_floor_30s = max(fast_min_30s, (eff_base_30s / 10000.0) * 0.8)
        adaptive_floor_1m = max(fast_min_1m, (eff_base_1m / 10000.0) * 0.8)
        has_floor_30s = q.amount_30s_wan >= adaptive_floor_30s
        has_floor_1m = (eff_base_1m > 0 or eff_base_30s <= 0) and (
            q.amount_1m_wan >= adaptive_floor_1m
        )
        if not (has_floor_30s or has_floor_1m):
            return None

        short_vol_ratio = max(q.vol_ratio_30s, q.vol_ratio_1m)
        has_short_baseline = (eff_base_30s > 5000.0) or (eff_base_1m > 10000.0)
        no_baseline = False
        if has_short_baseline:
            if short_vol_ratio < fast_vol_ratio:
                return None
        else:
            if slope_ratio < 1.5:
                return None
            no_baseline = True

        direction: Literal["BUY", "SELL"] = "BUY" if trigger_pct > 0 else "SELL"
        is_strong = slope_ratio >= 1.8 and (
            (not no_baseline and short_vol_ratio >= fast_vol_ratio * 1.5)
            or (no_baseline and slope_ratio >= 2.2)
        )
        level: Literal["WARN", "STRONG"] = "STRONG" if is_strong else "WARN"
        action_cn = "直线急拉" if direction == "BUY" else "垂直急跌"
        win_cn = "30秒" if trigger_window == "30s" else "60秒"
        amt_ref = q.amount_30s_wan if trigger_window == "30s" else q.amount_1m_wan
        if no_baseline:
            reason = f"{win_cn}{action_cn} {trigger_pct:+.2f}%（无历史基线保底触发，成交 {amt_ref:.0f} 万）"
        else:
            reason = f"{win_cn}{action_cn} {trigger_pct:+.2f}%（短时量比 {short_vol_ratio:.2f}x，成交 {amt_ref:.0f} 万）"

        return FastSignalMatch(
            level=level,
            direction=direction,
            trigger_window=trigger_window,
            trigger_pct=round(trigger_pct, 3),
            threshold_pct=round(threshold_pct, 3),
            slope_ratio=round(slope_ratio, 2),
            short_vol_ratio=round(short_vol_ratio, 2),
            no_baseline=no_baseline,
            reason=reason,
        )

    @staticmethod
    def _make_trigger(
        q: RealtimeQuote,
        now: datetime,
        direction: str,
        *,
        action_pattern: ActionPattern | None = None,
        confidence_score: int = 0,
        evidence: list[str] | None = None,
    ) -> ActiveTrigger:
        return ActiveTrigger(
            ts=now,
            code=q.code,
            name=q.name,
            index_group=q.index_group,
            role=q.role,
            direction=direction,
            pct_30s=q.pct_30s,
            pct_60s=q.pct_60s,
            vol_ratio_30s=q.vol_ratio_30s,
            vol_ratio_1m=q.vol_ratio_1m,
            vol_ratio_5m=q.vol_ratio_5m,
            amount_30s_wan=q.amount_30s_wan,
            amount_1m_wan=q.amount_1m_wan,
            amount_5m_wan=q.amount_5m_wan,
            rel_premium_pct=q.effective_premium_pct,
            delta_prem_60s=q.delta_prem_60s,
            ofi_60s=q.ofi_60s,
            pct_chg=q.pct_chg,
            action_pattern=action_pattern,
            confidence_score=confidence_score,
            est_intraday_net_flow_yi=q.est_intraday_net_flow_yi,
            evidence=list(evidence) if evidence else None,
        )

    def _can_fire(self, key: str, cooldown_min: float, now: datetime) -> bool:
        last = self._cooldowns.get(key)
        if last is None:
            return True
        return (now - last).total_seconds() >= cooldown_min * 60.0

    def _mark_fired(self, key: str, now: datetime) -> None:
        self._cooldowns[key] = now

    def _mark_track_single_cooldown(
        self,
        track_prefix: Literal["RADAR:SINGLE", "NT:SINGLE"],
        code: str,
        direction: str,
        now: datetime,
        *,
        include_strong: bool,
    ) -> None:
        """双轨冷却严格隔离：每条轨道只写入自身命名空间冷却键，绝不锁死另一轨道"""
        self._mark_fired(f"{track_prefix}:{code}:{direction}:WARN", now)
        if include_strong:
            self._mark_fired(f"{track_prefix}:{code}:{direction}:STRONG", now)

    def _can_fire_single(
        self,
        track_prefix: Literal["RADAR:SINGLE", "NT:SINGLE"],
        code: str,
        direction: str,
        level: Literal["WARN", "STRONG"],
        cooldown_min: float,
        strong_cd: float,
        now: datetime,
    ) -> bool:
        if not self._can_fire(f"{track_prefix}:{code}:{direction}:{level}", cooldown_min, now):
            return False
        if level == "WARN" and not self._can_fire(
            f"{track_prefix}:{code}:{direction}:STRONG", strong_cd, now
        ):
            return False
        return True

    def _resolve_radar_attribution(
        self,
        codes: list[str],
        groups: list[str],
        direction: str,
        now: datetime,
        quote_map: dict[str, RealtimeQuote],
    ) -> RadarAttribution:
        """轨道 2 极速行情雷达自动归因：国家队ETF主导 / 期指宏观主导 / 情绪消息脉冲"""
        code_set = set(codes)
        group_set = set(groups)
        dir_sign = 1 if direction == "BUY" else (-1 if direction == "SELL" else 0)

        # 1) 近 60s 内同向存在轨道 1 国家队指纹信号
        for trig in self._recent_triggers.values():
            if trig.direction != direction:
                continue
            if (now - trig.ts).total_seconds() > 60:
                continue
            if trig.code in code_set or trig.index_group in group_set:
                return "NATIONAL_TEAM_LED"

        # 2) 真 IOPV 同向显著跃迁 (>= 0.12%) 且期现因果为 ETF_LED
        if dir_sign != 0:
            for c in code_set:
                q = quote_map.get(c)
                if q is None:
                    continue
                if (
                    q.premium_source == "iopv"
                    and (q.delta_prem_60s * dir_sign) >= 0.12
                    and self.latest_group_causality.get(q.index_group) == "ETF_LED"
                ):
                    return "NATIONAL_TEAM_LED"

        # 3) 涉及分组期指处于 FUTURES_LED
        if any(self.latest_group_causality.get(g) == "FUTURES_LED" for g in group_set):
            return "FUTURES_LED"

        return "SENTIMENT_PULSE"

    def _build_futures_ref(self, groups: list[str]) -> dict[str, Any] | None:
        """提取涉及分组对应的主力股指期货 60s 表现与基差变化参考（优先选择期指主导或现货主导驱动组）"""
        priority_order = {"FUTURES_LED": 0, "ETF_LED": 1, "SYNC": 2, "UNAVAILABLE": 3}
        ranked = sorted(
            groups,
            key=lambda g: (
                priority_order.get(self.latest_group_causality.get(g, "UNAVAILABLE"), 3),
                0 if g == "HS300" else 1,
                g,
            ),
        )
        for g in ranked:
            cfg = INDEX_FUTURES_MAP.get(g)
            if not cfg:
                continue
            fq = self.latest_futures.get(cfg["symbol"])
            if fq is not None and fq.price > 0:
                return {
                    "symbol": fq.symbol,
                    "name": fq.name,
                    "index_group": g,
                    "pct_30s": fq.pct_30s,
                    "pct_60s": fq.pct_60s,
                    "basis_pct": fq.basis_pct,
                    "delta_basis_60s": fq.delta_basis_60s,
                }
        return None

    def _build_radar_context(
        self,
        codes: list[str],
        groups: list[str],
        direction: str,
        now: datetime,
        quote_map: dict[str, RealtimeQuote],
    ) -> tuple[str, dict[str, Any]]:
        """统一构建轨道 2 雷达归因标签、期现因果状态与对应期指参考"""
        attr = self._resolve_radar_attribution(codes, groups, direction, now, quote_map)
        attr_cn = attribution_label(attr)
        fut_ref = self._build_futures_ref(groups)
        causal_group = (fut_ref or {}).get("index_group") or (groups[0] if groups else "")
        causality = self.latest_group_causality.get(str(causal_group), "UNAVAILABLE")
        extra: dict[str, Any] = {
            "attribution": attr,
            "futures_causality": causality,
        }
        if fut_ref is not None:
            extra["futures_ref"] = fut_ref
        return attr_cn, extra

    def _try_emit_resonance(
        self,
        *,
        cd_key: str,
        extra_cd_keys: list[str] | None,
        track_single_prefix: Literal["RADAR:SINGLE", "NT:SINGLE"],
        strong_cd: float,
        now: datetime,
        trade_date: str,
        direction: str,
        category: Literal["FAST_RESONANCE", "GROUP_RESONANCE", "CROSS_RESONANCE"],
        index_group: str,
        signal_track: Literal["fast", "volume"],
        trigs: list[ActiveTrigger],
        title: str,
        summary_builder: Any,
        groups: list[str] | None,
        resonance_covered: set[tuple[str, str]],
        extra_metrics: dict[str, Any] | None = None,
    ) -> AlertRecord | None:
        if not self._can_fire(cd_key, strong_cd, now):
            return None
        self._mark_fired(cd_key, now)
        for k in extra_cd_keys or []:
            self._mark_fired(k, now)
        for t in trigs:
            resonance_covered.add((t.code, direction))
            self._mark_track_single_cooldown(
                track_single_prefix, t.code, direction, now, include_strong=True
            )
            # 刷新共振成员的实时盘中估算净流，避免 180s 聚合窗早期触发样本滞后
            live_flow = self._current_est_flow_yi(t.code)
            if live_flow != 0.0 or t.code in self._flow_trackers or t.code in self._minute_acc:
                t.est_intraday_net_flow_yi = live_flow
        metrics = self._build_resonance_metrics(trigs, signal_track=signal_track, groups=groups)
        if extra_metrics:
            metrics.update(extra_metrics)
        return AlertRecord(
            ts=now.strftime("%Y-%m-%d %H:%M:%S"),
            trade_date=trade_date,
            level="STRONG",
            direction=direction,  # type: ignore[arg-type]
            category=category,
            index_group=index_group,
            codes=[t.code for t in trigs],
            title=title,
            summary=summary_builder(metrics),
            metrics=metrics,
        )

    def _build_single_metrics(
        self,
        q: RealtimeQuote,
        *,
        trade_date: str,
        now: datetime,
        pct_5m: float,
        signal_track: Literal["fast", "volume"],
        trigger_reason: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        dq = self._ticks.get(q.code, deque())
        metrics: dict[str, Any] = {
            "signal_track": signal_track,
            "code": q.code,
            "name": q.name,
            "price": q.price,
            "pre_close": q.pre_close,
            "pct_chg": q.pct_chg,
            "pct_30s": q.pct_30s,
            "pct_60s": q.pct_60s,
            "pct_5m": round(pct_5m, 3),
            "rel_premium_pct": q.effective_premium_pct,
            "iopv": q.iopv,
            "iopv_premium_pct": q.iopv_premium_pct,
            "premium_source": q.premium_source,
            "delta_prem_60s": q.delta_prem_60s,
            "ofi_60s": q.ofi_60s,
            "ofi_300s": q.ofi_300s,
            "role": q.role,
            "action_pattern": q.action_pattern,
            "confidence_score": q.confidence_score,
            "est_intraday_net_flow_yi": q.est_intraday_net_flow_yi,
            "futures_causality": self.latest_group_causality.get(q.index_group, "UNAVAILABLE"),
            "vol_ratio_30s": q.vol_ratio_30s,
            "vol_ratio_1m": q.vol_ratio_1m,
            "vol_ratio_5m": q.vol_ratio_5m,
            "amount_30s_wan": q.amount_30s_wan,
            "amount_1m_wan": q.amount_1m_wan,
            "amount_5m_wan": q.amount_5m_wan,
            "total_amount_yi": round(q.amount / 1e8, 2),
            "bid5_amount_wan": q.bid5_amount_wan,
            "ask5_amount_wan": q.ask5_amount_wan,
            "trigger_time": now.strftime("%H:%M:%S"),
            "trigger_reason": trigger_reason,
            "chart_points": self._build_chart_points(q.code, trade_date, now, q.price, dq),
        }
        if extra:
            metrics.update(extra)
        return metrics

    @staticmethod
    def _build_resonance_metrics(
        trigs: list[ActiveTrigger],
        *,
        signal_track: Literal["fast", "volume"],
        groups: list[str] | None = None,
    ) -> dict[str, Any]:
        count = len(trigs)
        avg_pct_30s = round(sum(t.pct_30s for t in trigs) / count, 3) if count else 0.0
        avg_pct_60s = round(sum(t.pct_60s for t in trigs) / count, 3) if count else 0.0
        total_1m_yi = round(sum(t.amount_1m_wan for t in trigs) / 10000.0, 2)
        total_5m_yi = round(sum(t.amount_5m_wan for t in trigs) / 10000.0, 2)
        total_est_flow_yi = round(sum(t.est_intraday_net_flow_yi for t in trigs), 2)
        payload: dict[str, Any] = {
            "signal_track": signal_track,
            "count": count,
            "avg_pct_30s": avg_pct_30s,
            "avg_pct_60s": avg_pct_60s,
            "total_1m_yi": total_1m_yi,
            "total_5m_yi": total_5m_yi,
            "est_intraday_net_flow_yi": total_est_flow_yi,
            "items": [t.to_metric_item() for t in trigs],
        }
        if groups is not None:
            payload["groups"] = groups
        return payload

    @staticmethod
    def _compute_group_share_metrics(
        group_share_acc: dict[str, dict[str, Any]],
    ) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for grp, acc in group_share_acc.items():
            if acc["has_leader"] and acc["has_secondary"] and acc["base_all"] > 0:
                base_share = round(acc["base_sec"] / acc["base_all"], 4)
                cur_share = (
                    round(acc["cur_sec"] / acc["cur_all"], 4)
                    if acc["cur_all"] > 0
                    else None
                )
                surge = (
                    round(cur_share / max(base_share, 0.05), 2)
                    if cur_share is not None
                    else None
                )
                result[grp] = {
                    "base_secondary_share": base_share,
                    "cur_secondary_share": cur_share,
                    "secondary_share_surge": surge,
                }
            else:
                result[grp] = {
                    "base_secondary_share": None,
                    "cur_secondary_share": None,
                    "secondary_share_surge": None,
                }
        return result

    @staticmethod
    def _futures_window_ref(
        samples: deque[FuturesTickSample], now: datetime, seconds: int
    ) -> tuple[FuturesTickSample | None, float]:
        if len(samples) < 2:
            return None, 0.0
        cutoff = now - timedelta(seconds=seconds)
        ref = next((s for s in samples if s.ts >= cutoff), samples[0])
        elapsed = (samples[-1].ts - ref.ts).total_seconds()
        return ref, elapsed

    def _update_futures_windows(
        self,
        futures: dict[str, FuturesQuote] | None,
        now: datetime,
        *,
        record_ticks: bool = True,
    ) -> tuple[dict[str, FuturesQuote], dict[str, float]]:
        """维护四大股指期货连续有效短窗采样，计算 pct_30s / pct_60s / delta_basis_60s"""
        if not futures:
            self._futures_ticks.clear()
            return {}, {}

        updated: dict[str, FuturesQuote] = {}
        elapsed_60s_map: dict[str, float] = {}
        active_symbols = set(futures.keys())
        for stale_sym in list(self._futures_ticks.keys()):
            if stale_sym not in active_symbols:
                self._futures_ticks.pop(stale_sym, None)

        for sym, fq in futures.items():
            if fq.price <= 0:
                continue
            if not record_ticks:
                fq.pct_30s = 0.0
                fq.pct_60s = 0.0
                fq.delta_basis_60s = 0.0
                elapsed_60s_map[sym] = 0.0
                updated[sym] = fq
                continue
            samples = self._futures_ticks.setdefault(sym, deque(maxlen=300))
            samples.append(FuturesTickSample(ts=now, price=fq.price, basis_pct=fq.basis_pct))

            ref_30, elapsed_30 = self._futures_window_ref(samples, now, 30)
            if ref_30 is not None and elapsed_30 >= 12 and ref_30.price > 0:
                fq.pct_30s = round((fq.price - ref_30.price) / ref_30.price * 100.0, 3)
            else:
                fq.pct_30s = 0.0

            ref_60, elapsed_60 = self._futures_window_ref(samples, now, 60)
            elapsed_60s_map[sym] = elapsed_60
            if ref_60 is not None and elapsed_60 >= 20 and ref_60.price > 0:
                fq.pct_60s = round((fq.price - ref_60.price) / ref_60.price * 100.0, 3)
                fq.delta_basis_60s = round(fq.basis_pct - ref_60.basis_pct, 3)
            else:
                fq.pct_60s = 0.0
                fq.delta_basis_60s = 0.0

            updated[sym] = fq

        return updated, elapsed_60s_map

    @staticmethod
    def _evaluate_group_causality(
        quotes: list[RealtimeQuote],
        futures: dict[str, FuturesQuote],
        elapsed_60s_map: dict[str, float],
    ) -> dict[str, FuturesCausality]:
        """按指数分组评估期现因果状态：ETF_LED / FUTURES_LED / SYNC / UNAVAILABLE"""
        quotes_by_group: dict[str, list[RealtimeQuote]] = {}
        for q in quotes:
            quotes_by_group.setdefault(q.index_group, []).append(q)

        result: dict[str, FuturesCausality] = {}
        for grp, grp_quotes in quotes_by_group.items():
            f_cfg = INDEX_FUTURES_MAP.get(grp)
            if not f_cfg:
                result[grp] = "UNAVAILABLE"
                continue
            sym = f_cfg["symbol"]
            fq = futures.get(sym)
            elapsed = elapsed_60s_map.get(sym, 0.0)
            if fq is None or elapsed < 20.0:
                result[grp] = "UNAVAILABLE"
                continue

            valid_quotes = [q for q in grp_quotes if q.price > 0 and q.amount > 0]
            iopv_quotes = [q for q in valid_quotes if q.premium_source == "iopv"]

            # 1) FUTURES_LED：期指 30s/60s 率先剧烈异动且基差同向扩张，ETF 真 IOPV 无明显主动偏离
            fut_shock_30s = abs(fq.pct_30s) >= 0.25
            fut_shock_60s = abs(fq.pct_60s) >= 0.35
            if fut_shock_30s or fut_shock_60s:
                fut_move = fq.pct_30s if fut_shock_30s else fq.pct_60s
                fut_dir = 1 if fut_move > 0 else -1
                basis_expand = (fq.delta_basis_60s * fut_dir) >= 0.10
                max_abs_delta_prem = max(
                    (abs(q.delta_prem_60s) for q in iopv_quotes), default=0.0
                )
                if basis_expand and max_abs_delta_prem < 0.05:
                    result[grp] = "FUTURES_LED"
                    continue

            # 2) ETF_LED：ETF 放量且真 IOPV 发生同向显著跃迁，期货未出现同向抢跑或 ETF 涨跌幅领先期货
            etf_led = False
            for q in iopv_quotes:
                if max(q.vol_ratio_1m, q.vol_ratio_5m) < 3.0:
                    continue
                if abs(q.delta_prem_60s) < 0.08:
                    continue
                etf_dir = 1 if q.delta_prem_60s > 0 else -1
                if q.signal_direction == "BUY" and etf_dir < 0:
                    continue
                if q.signal_direction == "SELL" and etf_dir > 0:
                    continue
                no_fut_frontrun = (fq.delta_basis_60s * etf_dir) < 0.12
                etf_leads_price = (q.pct_60s * etf_dir) > (fq.pct_60s * etf_dir)
                if no_fut_frontrun or etf_leads_price:
                    etf_led = True
                    break

            result[grp] = "ETF_LED" if etf_led else "SYNC"

        return result

    def _update_benchmark_5m_pct(
        self,
        benchmarks: dict[str, dict[str, Any]],
        now: datetime,
        *,
        record_ticks: bool = True,
    ) -> dict[str, float]:
        """追踪基准指数 5 分钟涨跌幅，用于放量托底/放量压盘微结构判定"""
        if not record_ticks:
            return {}
        out: dict[str, float] = {}
        cutoff = now - timedelta(seconds=300)
        for grp, b in benchmarks.items():
            price = float(b.get("price") or 0.0)
            if price <= 0:
                continue
            dq = self._bench_ticks.setdefault(grp, deque(maxlen=300))
            dq.append((now, price))
            if len(dq) >= 2:
                ref_ts, ref_p = next((item for item in dq if item[0] >= cutoff), dq[0])
                if (now - ref_ts).total_seconds() >= 45 and ref_p > 0:
                    out[grp] = round((price - ref_p) / ref_p * 100.0, 3)
        return out

    def _build_nt_resonance_meta(
        self,
        trigs: list[ActiveTrigger],
        direction: str,
        *,
        grp: str | None,
        is_cross: bool,
    ) -> tuple[int, ActionPattern, str, list[str]]:
        has_sec = any(t.role == "secondary" for t in trigs)
        res_score = compute_resonance_confidence(
            [t.confidence_score for t in trigs],
            has_secondary=has_sec,
            is_cross_group=is_cross,
        )
        dom_pattern: ActionPattern = pick_dominant_pattern([t.action_pattern for t in trigs]) or (
            "SWEEP_BUY"
            if direction == "BUY"
            else ("DUMP_SELL" if direction == "SELL" else "DIVERGENCE")
        )
        pat_cn = action_pattern_label(dom_pattern)
        sec_list = [t.code for t in trigs if t.role == "secondary"]
        ev_pool: list[str] = []
        if is_cross:
            groups = sorted({t.index_group for t in trigs})
            ev_pool.append(f"跨 {', '.join(groups)} 共 {len(trigs)} 只核心宽基同步{pat_cn}")
            if sec_list:
                ev_pool.append(f"含汇金次龙头 {'、'.join(sec_list[:4])} 同步参与")
        else:
            gm = self.latest_group_metrics.get(grp or "") or {}
            if sec_list:
                surge = gm.get("secondary_share_surge")
                surge_note = f"（次龙头占比 {surge:.1f}x）" if surge and surge >= 1.3 else ""
                ev_pool.append(
                    f"{grp} 组 {len(trigs)} 只同步放量，含汇金次龙头 {'、'.join(sec_list[:3])}{surge_note}"
                )
            else:
                ev_pool.append(f"{grp} 组 {len(trigs)} 只核心宽基同步放量")

        for t in sorted(trigs, key=lambda x: x.confidence_score, reverse=True):
            for line in t.evidence or []:
                if line not in ev_pool and len(ev_pool) < 6:
                    ev_pool.append(line)
        return res_score, dom_pattern, pat_cn, ev_pool[:6]

    def process_quotes(
        self,
        quotes: list[RealtimeQuote],
        benchmarks: dict[str, dict[str, Any]],
        source: str,
        now: datetime | None = None,
        record_minute_bars: bool = True,
        evaluate_alerts: bool = True,
        futures: dict[str, FuturesQuote] | None = None,
    ) -> list[AlertRecord]:
        """
        输入一轮实时快照，并行计算极速急拉/急跌快信号与国家队放量共振信号，返回本轮新产生的告警列表。
        """
        now = now or now_cn()
        trade_date = now.strftime("%Y-%m-%d")
        hhmm = minute_endpoint_for_baseline(now)
        self._reset_if_new_day(trade_date)
        self._last_eval_now = now

        in_continuous_clock = is_continuous_trading_clock(now)
        updated_futures, fut_elapsed_map = self._update_futures_windows(
            futures, now, record_ticks=in_continuous_clock
        )
        self.latest_futures = updated_futures
        bench_pct_5m_map = self._update_benchmark_5m_pct(
            benchmarks, now, record_ticks=in_continuous_clock
        )

        thresholds = self.db.get_thresholds()
        lookback_days = int(thresholds.get("baseline_days", 15))

        # 轨道 1：开盘前 N 分钟降敏系数（默认 5 分钟）
        open_guard_min = int(thresholds.get("open_guard_minutes", 5))
        open_dt = now.replace(hour=9, minute=30, second=0, microsecond=0)
        elapsed_from_open = (now - open_dt).total_seconds()
        in_open_guard = 0 <= elapsed_from_open < open_guard_min * 60
        guard_mult = float(thresholds.get("open_guard_multiplier", 1.8)) if in_open_guard else 1.0

        # 轨道 2：开盘前 3 分钟快信号降敏系数
        fast_open_guard_min = int(thresholds.get("fast_open_guard_minutes", 3))
        in_fast_open_guard = 0 <= elapsed_from_open < fast_open_guard_min * 60
        fast_guard_mult = (
            float(thresholds.get("fast_open_guard_multiplier", 1.6)) if in_fast_open_guard else 1.0
        )

        warn_r5 = float(thresholds.get("warn_vol_ratio_5m", 3.0)) * guard_mult
        warn_r1 = float(thresholds.get("warn_vol_ratio_1m", 4.5)) * guard_mult
        leader_min_5m = float(thresholds.get("min_amount_5m_wan", 5000.0))
        leader_strong_5m = float(thresholds.get("strong_amount_5m_wan", 15000.0))
        leader_min_1m = float(thresholds.get("min_amount_1m_wan", 2500.0))
        sec_min_5m = float(thresholds.get("secondary_min_amount_5m_wan", 1500.0))
        sec_strong_5m = float(thresholds.get("secondary_strong_amount_5m_wan", 4500.0))
        sec_min_1m = float(thresholds.get("secondary_min_amount_1m_wan", 600.0))
        nt_warn_score = int(thresholds.get("nt_warn_score", 55))
        nt_strong_score = int(thresholds.get("nt_strong_score", 78))
        warn_cd = float(thresholds.get("warn_cooldown_min", 10))
        strong_cd = float(thresholds.get("strong_cooldown_min", 5))
        fast_cd = float(thresholds.get("fast_cooldown_min", 4))
        res_window = int(thresholds.get("resonance_window_sec", 180))
        fast_res_window = int(thresholds.get("fast_resonance_window_sec", 60))
        same_grp_cnt = int(thresholds.get("same_group_resonance_count", 2))
        cross_grp_cnt = int(thresholds.get("cross_group_resonance_count", 3))

        # 清理过期的近期触发记录
        self._recent_triggers = {
            c: t
            for c, t in self._recent_triggers.items()
            if (now - t.ts).total_seconds() <= res_window
        }
        self._recent_fast_triggers = {
            c: t
            for c, t in self._recent_fast_triggers.items()
            if (now - t.ts).total_seconds() <= fast_res_window
        }

        new_alerts: list[AlertRecord] = []
        fast_single_candidates: dict[str, tuple[RealtimeQuote, FastSignalMatch, float]] = {}
        vol_single_candidates: dict[str, tuple[RealtimeQuote, VolumeSignalMatch]] = {}
        group_share_acc: dict[str, dict[str, Any]] = {}
        group_polled_counts: dict[str, int] = {}
        for q_item in quotes:
            group_polled_counts[q_item.index_group] = (
                group_polled_counts.get(q_item.index_group, 0) + 1
            )
        # 过轨道 1 放量闸门的候选标的：(quote, direction, action_pattern, pct_5m, gate_5m, strong_5m)
        gated_candidates: list[
            tuple[RealtimeQuote, Literal["BUY", "SELL", "NEUTRAL"], ActionPattern, float, float, float]
        ] = []

        should_persist_close_flow = False
        should_persist_closed_bars = False
        require_amt_for_bar = requires_positive_turnover(now)
        for q in quotes:
            has_valid_quote = q.price > 0 and q.amount > 0
            # 09:35 前允许冷门标的在 price > 0 但 amount == 0 时也记录分钟起点（如 09:30），避免误标全池 est_flow_partial
            can_track_minute_bar = q.price > 0 and (q.amount > 0 or not require_amt_for_bar)
            bar_update = MinuteBarUpdate(False, False, False)
            if record_minute_bars and can_track_minute_bar:
                bar_update = self._update_minute_bar(q, trade_date, now)
                if bar_update.bar_closed:
                    should_persist_closed_bars = True
                if bar_update.is_close_tail:
                    should_persist_close_flow = True

            dq = self._ticks.setdefault(q.code, deque(maxlen=300))
            if has_valid_quote and in_continuous_clock:
                valid_tick_oi = self._has_valid_oi(q, hhmm)
                dq.append(
                    TickSample(
                        ts=now,
                        hhmm=hhmm,
                        quote_source=q.quote_source,
                        price=q.price,
                        amount=q.amount,
                        volume=q.volume,
                        outer_vol=q.outer_vol if valid_tick_oi else None,
                        inner_vol=q.inner_vol if valid_tick_oi else None,
                        effective_premium_pct=q.effective_premium_pct,
                        premium_source=q.premium_source,
                    )
                )
                d30s = self._window_delta(dq, now, 30)
                d1m = self._window_delta(dq, now, 60)
                d5m = self._window_delta(dq, now, 300)
            else:
                d30s = WindowDelta()
                d1m = WindowDelta()
                d5m = WindowDelta()

            baseline = self._get_baseline_info(q.code, trade_date, lookback_days)
            q.baseline_days_count = baseline.days_count
            base_1m = self._estimate_baseline_window(baseline.median_amounts, now, 1)
            base_5m = self._estimate_baseline_window(baseline.median_amounts, now, 5)

            # 按实际经过秒数线性折算基线避免冷启动失真（30s 最小有效跨度 12s，1m 最小 20s，5m 最小 45s）
            eff_base_30s = (
                base_1m * min(1.0, d30s.elapsed_sec / 60.0) if d30s.elapsed_sec >= 12 else 0.0
            )
            eff_base_1m = (
                base_1m * min(1.0, d1m.elapsed_sec / 60.0) if d1m.elapsed_sec >= 20 else 0.0
            )
            eff_base_5m = (
                base_5m * min(1.0, d5m.elapsed_sec / 300.0) if d5m.elapsed_sec >= 45 else 0.0
            )

            q.pct_30s = round(d30s.price_pct, 3) if d30s.elapsed_sec >= 12 else 0.0
            q.pct_60s = round(d1m.price_pct, 3) if d1m.elapsed_sec >= 20 else 0.0
            q.delta_prem_60s = (
                round(d1m.delta_prem, 3)
                if (d1m.elapsed_sec >= 20 and d1m.delta_prem is not None)
                else 0.0
            )
            q.ofi_60s = d1m.ofi if (d1m.elapsed_sec >= 20 and d1m.ofi is not None) else None
            q.ofi_300s = d5m.ofi if (d5m.elapsed_sec >= 45 and d5m.ofi is not None) else None
            q.amount_30s_wan = (
                round(d30s.amount_yuan / 10000.0, 1) if d30s.elapsed_sec >= 12 else 0.0
            )
            q.vol_ratio_30s = (
                round(d30s.amount_yuan / eff_base_30s, 2) if eff_base_30s > 5000.0 else 0.0
            )
            q.amount_1m_wan = round(d1m.amount_yuan / 10000.0, 1)
            q.amount_5m_wan = round(d5m.amount_yuan / 10000.0, 1)
            q.vol_ratio_1m = round(d1m.amount_yuan / eff_base_1m, 2) if eff_base_1m > 10000 else 0.0
            q.vol_ratio_5m = round(d5m.amount_yuan / eff_base_5m, 2) if eff_base_5m > 10000 else 0.0
            q.outer_inner_delta_5m = (
                round(d5m.outer_inner_lots, 0) if d5m.outer_inner_lots is not None else None
            )
            q.action_pattern = None
            q.confidence_score = 0

            # 统计多标的指数分组内主龙头/次龙头的常态 5m 基线与当前 5m 成交额占比（仅计入有效行情标的）
            if has_valid_quote:
                g_acc = group_share_acc.setdefault(
                    q.index_group,
                    {
                        "has_leader": False,
                        "has_secondary": False,
                        "base_all": 0.0,
                        "base_sec": 0.0,
                        "cur_all": 0.0,
                        "cur_sec": 0.0,
                    },
                )
                base_ref = eff_base_5m if eff_base_5m > 0 else base_5m
                g_acc["base_all"] += base_ref
                g_acc["cur_all"] += d5m.amount_yuan
                if q.role == "secondary":
                    g_acc["has_secondary"] = True
                    g_acc["base_sec"] += base_ref
                    g_acc["cur_sec"] += d5m.amount_yuan
                else:
                    g_acc["has_leader"] = True

            # 轨道 1 放量准入闸门（按主龙头/次龙头区分成交额门槛）
            is_secondary = q.role == "secondary"
            gate_amt_5m = sec_min_5m if is_secondary else leader_min_5m
            strong_amt_5m = sec_strong_5m if is_secondary else leader_strong_5m
            gate_amt_1m = sec_min_1m if is_secondary else leader_min_1m
            passed_gate = has_valid_quote and (
                (q.vol_ratio_5m >= warn_r5 and q.amount_5m_wan >= gate_amt_5m)
                or (q.vol_ratio_1m >= warn_r1 and q.amount_1m_wan >= gate_amt_1m)
            )

            pct_5m = d5m.price_pct
            if has_valid_quote:
                direction, action_pattern = classify_microstructure(
                    q,
                    passed_gate=passed_gate,
                    pct_5m=pct_5m,
                    bench_pct_5m=bench_pct_5m_map.get(q.index_group, 0.0),
                    thresholds=thresholds,
                )
            else:
                direction, action_pattern = "NEUTRAL", "DIVERGENCE"
            q.signal_direction = direction
            if passed_gate:
                q.action_pattern = action_pattern

            # 用最新分类的行为形态和真 IOPV 折溢价回写当前分钟棒，更新盘中实时估算净流（亿元）
            # 在 11:30 午盘收尾与 15:00 收盘收尾均即时封口并增量落库，防止午休重启丢失 11:30 分钟棒
            acc_cur = self._minute_acc.get(q.code)
            if acc_cur is not None:
                acc_cur.last_prem = q.effective_premium_pct
                acc_cur.last_pattern = q.action_pattern
                if bar_update.is_tail_flush and self._finalize_bar_flow(q.code, acc_cur):
                    should_persist_closed_bars = True
            q.est_intraday_net_flow_yi = self._current_est_flow_yi(q.code)

            if not evaluate_alerts or not has_valid_quote:
                q.signal_level = "NORMAL"
                continue

            # -------- 轨道 2：极速急拉/急跌快信号判定 --------
            fast_match = self._evaluate_fast_signal(
                q,
                eff_base_30s=eff_base_30s,
                eff_base_1m=eff_base_1m,
                thresholds=thresholds,
                fast_guard_mult=fast_guard_mult,
            )
            if fast_match is not None:
                # 极速急拉/急跌直接锁定与该笔短窗价格变化一致的方向
                q.signal_direction = fast_match.direction
                self._recent_fast_triggers[q.code] = self._make_trigger(
                    q, now, fast_match.direction
                )
                fast_single_candidates[q.code] = (q, fast_match, pct_5m)

            if passed_gate:
                gated_candidates.append(
                    (q, direction, action_pattern, pct_5m, gate_amt_5m, strong_amt_5m)
                )

            q.signal_level = (
                fast_match.level if fast_match is not None else "NORMAL"
            )

        # 在轨道 1 置信度评分与告警发射前先计算组内次龙头份额与期现因果状态
        self.latest_group_causality = self._evaluate_group_causality(
            quotes, updated_futures, fut_elapsed_map
        )
        self.latest_group_metrics = self._compute_group_share_metrics(group_share_acc)

        # -------- 轨道 1 第二阶段：五维国家队置信度评分（全组过闸门标的联动可见） --------
        if evaluate_alerts and gated_candidates:
            # 统计 180s 内同指数同向已过闸门/已触发标的（仅 BUY/SELL，排除 NEUTRAL 巨量分歧）
            group_dir_peers: dict[tuple[str, str], dict[str, str]] = {}
            for trig in self._recent_triggers.values():
                if not _is_directional(trig.direction):
                    continue
                group_dir_peers.setdefault((trig.index_group, trig.direction), {})[
                    trig.code
                ] = trig.role
            for q, direction, _, _, _, _ in gated_candidates:
                if not _is_directional(direction):
                    continue
                group_dir_peers.setdefault((q.index_group, direction), {})[
                    q.code
                ] = q.role

            for q, direction, action_pattern, pct_5m, gate_amt_5m, strong_amt_5m in gated_candidates:
                is_directional = _is_directional(direction)
                peers = (
                    group_dir_peers.get((q.index_group, direction), {})
                    if is_directional
                    else {}
                )
                sec_codes = [c for c, r in peers.items() if r == "secondary"]
                gm = self.latest_group_metrics.get(q.index_group) or {}
                causality = self.latest_group_causality.get(q.index_group, "UNAVAILABLE")
                score_res = score_national_team_signal(
                    q,
                    direction=direction,
                    action_pattern=action_pattern,
                    gate_amt_5m_wan=gate_amt_5m,
                    strong_amt_5m_wan=strong_amt_5m,
                    group_etf_count=group_polled_counts.get(q.index_group, 1),
                    same_group_peer_count=len(peers),
                    same_group_has_secondary=bool(sec_codes),
                    secondary_peer_codes=sec_codes,
                    secondary_share_surge=gm.get("secondary_share_surge"),
                    causality=causality,
                )
                q.confidence_score = score_res.score
                q.action_pattern = score_res.action_pattern

                if score_res.score >= nt_warn_score:
                    vol_level: Literal["WARN", "STRONG"] = (
                        "STRONG"
                        if (is_directional and score_res.score >= nt_strong_score)
                        else "WARN"
                    )
                    if is_directional:
                        self._recent_triggers[q.code] = self._make_trigger(
                            q,
                            now,
                            direction,
                            action_pattern=score_res.action_pattern,
                            confidence_score=score_res.score,
                            evidence=score_res.evidence,
                        )
                    vol_single_candidates[q.code] = (
                        q,
                        VolumeSignalMatch(
                            level=vol_level,
                            direction=direction,
                            action_pattern=score_res.action_pattern,
                            confidence_score=score_res.score,
                            evidence=score_res.evidence,
                            pct_5m=pct_5m,
                        ),
                    )
                    if vol_level == "STRONG" or q.signal_level == "NORMAL":
                        q.signal_level = vol_level
                    if q.code not in fast_single_candidates:
                        q.signal_direction = direction

        quote_map = {q.code: q for q in quotes}
        radar_resonance_covered: set[tuple[str, str]] = set()
        nt_resonance_covered: set[tuple[str, str]] = set()

        # -------- 轨道 2：极速行情雷达共振聚合（独立 RADAR: 冷却空间 + 自动归因） --------
        if evaluate_alerts and self._recent_fast_triggers:
            fast_cross_covered: set[tuple[str, str]] = set()
            fast_by_dir: dict[str, list[ActiveTrigger]] = {}
            for trig in self._recent_fast_triggers.values():
                fast_by_dir.setdefault(trig.direction, []).append(trig)

            # 2a) 跨指数极速共振（>= 3 只且跨 >= 2 组）
            for direction, trigs in fast_by_dir.items():
                groups = sorted({t.index_group for t in trigs})
                if len(trigs) >= cross_grp_cnt and len(groups) >= 2:
                    dir_cn = "同步极速急拉" if direction == "BUY" else "同步极速跳水"
                    attr_cn, extra_m = self._build_radar_context(
                        [t.code for t in trigs], groups, direction, now, quote_map
                    )
                    al = self._try_emit_resonance(
                        cd_key=f"RADAR:CROSS:{direction}",
                        extra_cd_keys=[f"RADAR:GROUP:{g}:{direction}" for g in groups],
                        track_single_prefix="RADAR:SINGLE",
                        strong_cd=strong_cd,
                        now=now,
                        trade_date=trade_date,
                        direction=direction,
                        category="FAST_RESONANCE",
                        index_group="ALL",
                        signal_track="fast",
                        trigs=trigs,
                        title=f"⚡ 【极速行情雷达·全池】{len(trigs)}只宽基{dir_cn}（{attr_cn}）",
                        summary_builder=lambda m, g=groups, n=len(trigs), d=dir_cn, a=attr_cn: (
                            f"归因：{a} · 覆盖 {', '.join(g)} 共 {n} 只宽基{d}，"
                            f"平均 30s 涨跌 {m['avg_pct_30s']:+.2f}%，"
                            f"1分钟合计成交 {m['total_1m_yi']:.2f} 亿元。"
                        ),
                        groups=groups,
                        resonance_covered=radar_resonance_covered,
                        extra_metrics=extra_m,
                    )
                    if al is not None:
                        new_alerts.append(al)
                        for t in trigs:
                            fast_cross_covered.add((t.code, direction))

            # 2b) 同指数极速共振（>= 2 只同组同向，未被全池极速共振覆盖的标的）
            fast_by_group_dir: dict[tuple[str, str], list[ActiveTrigger]] = {}
            for trig in self._recent_fast_triggers.values():
                if (trig.code, trig.direction) in fast_cross_covered:
                    continue
                fast_by_group_dir.setdefault((trig.index_group, trig.direction), []).append(trig)

            for (grp, direction), trigs in fast_by_group_dir.items():
                if len(trigs) >= same_grp_cnt:
                    dir_cn = "同步极速急拉" if direction == "BUY" else "同步极速跳水"
                    attr_cn, extra_m = self._build_radar_context(
                        [t.code for t in trigs], [grp], direction, now, quote_map
                    )
                    names_str = " / ".join(f"{t.name}({t.pct_30s:+.2f}%)" for t in trigs)
                    al = self._try_emit_resonance(
                        cd_key=f"RADAR:GROUP:{grp}:{direction}",
                        extra_cd_keys=None,
                        track_single_prefix="RADAR:SINGLE",
                        strong_cd=strong_cd,
                        now=now,
                        trade_date=trade_date,
                        direction=direction,
                        category="FAST_RESONANCE",
                        index_group=grp,
                        signal_track="fast",
                        trigs=trigs,
                        title=f"⚡ 【极速行情雷达·{grp}】{len(trigs)}只{dir_cn}（{attr_cn}）",
                        summary_builder=lambda m, g=grp, n=len(trigs), d=dir_cn, a=attr_cn, ns=names_str: (
                            f"归因：{a} · 60秒内 {g} 组 {n} 只宽基{d}，"
                            f"平均 30s 涨跌 {m['avg_pct_30s']:+.2f}%：{ns}"
                        ),
                        groups=None,
                        resonance_covered=radar_resonance_covered,
                        extra_metrics=extra_m,
                    )
                    if al is not None:
                        new_alerts.append(al)

        # -------- 轨道 1：国家队指纹强共振（独立 NT: 冷却空间，180s 聚合窗，仅 BUY/SELL 且需达到强信号门槛） --------
        if evaluate_alerts and self._recent_triggers:
            by_group_dir: dict[tuple[str, str], list[ActiveTrigger]] = {}
            for trig in self._recent_triggers.values():
                if not _is_directional(trig.direction):
                    continue
                by_group_dir.setdefault((trig.index_group, trig.direction), []).append(trig)

            for (grp, direction), trigs in by_group_dir.items():
                if len(trigs) >= same_grp_cnt:
                    res_score, dom_pattern, pat_cn, ev_pool = self._build_nt_resonance_meta(
                        trigs, direction, grp=grp, is_cross=False
                    )
                    if res_score < nt_strong_score:
                        continue
                    gm = self.latest_group_metrics.get(grp) or {}
                    causality = self.latest_group_causality.get(grp, "UNAVAILABLE")
                    names_str = " / ".join(
                        f"{t.name}({t.peak_vol_ratio}x·{t.confidence_score}分)" for t in trigs
                    )
                    al = self._try_emit_resonance(
                        cd_key=f"NT:GROUP:{grp}:{direction}",
                        extra_cd_keys=None,
                        track_single_prefix="NT:SINGLE",
                        strong_cd=strong_cd,
                        now=now,
                        trade_date=trade_date,
                        direction=direction,
                        category="GROUP_RESONANCE",
                        index_group=grp,
                        signal_track="volume",
                        trigs=trigs,
                        title=f"🏦 【国家队指纹·同指数强共振】{grp} {len(trigs)}只同步{pat_cn}",
                        summary_builder=lambda m, g=grp, n=len(trigs), p=pat_cn, s=res_score, ns=names_str: (
                            f"置信度 {s}/100 · 3分钟内 {g} 组 {n} 只核心 ETF 同步{p}，"
                            f"5分钟合计成交 {m['total_5m_yi']} 亿元：{ns}"
                        ),
                        groups=None,
                        resonance_covered=nt_resonance_covered,
                        extra_metrics={
                            "confidence_score": res_score,
                            "action_pattern": dom_pattern,
                            "evidence": ev_pool,
                            "futures_causality": causality,
                            "secondary_share_surge": gm.get("secondary_share_surge"),
                        },
                    )
                    if al is not None:
                        new_alerts.append(al)

            by_dir: dict[str, list[ActiveTrigger]] = {}
            for trig in self._recent_triggers.values():
                if not _is_directional(trig.direction):
                    continue
                by_dir.setdefault(trig.direction, []).append(trig)
            for direction, trigs in by_dir.items():
                groups = sorted({t.index_group for t in trigs})
                if len(trigs) >= cross_grp_cnt and len(groups) >= 2:
                    res_score, dom_pattern, pat_cn, ev_pool = self._build_nt_resonance_meta(
                        trigs, direction, grp=None, is_cross=True
                    )
                    if res_score < nt_strong_score:
                        continue
                    al = self._try_emit_resonance(
                        cd_key=f"NT:CROSS:{direction}",
                        extra_cd_keys=None,
                        track_single_prefix="NT:SINGLE",
                        strong_cd=strong_cd,
                        now=now,
                        trade_date=trade_date,
                        direction=direction,
                        category="CROSS_RESONANCE",
                        index_group="ALL",
                        signal_track="volume",
                        trigs=trigs,
                        title=f"🏦 【国家队指纹·全池跨宽基强共振】{len(trigs)}只同步{pat_cn}",
                        summary_builder=lambda m, g=groups, n=len(trigs), p=pat_cn, s=res_score: (
                            f"置信度 {s}/100 · 覆盖 {', '.join(g)} 共 {n} 只宽基同步{p}，"
                            f"5分钟合计成交 {m['total_5m_yi']} 亿元。"
                        ),
                        groups=groups,
                        resonance_covered=nt_resonance_covered,
                        extra_metrics={
                            "confidence_score": res_score,
                            "action_pattern": dom_pattern,
                            "evidence": ev_pool,
                        },
                    )
                    if al is not None:
                        new_alerts.append(al)

        # -------- 单只信号独立发射：两轨完全解耦，互不拦截冷却 --------
        for q, match, pct_5m in fast_single_candidates.values():
            if (q.code, match.direction) in radar_resonance_covered:
                continue
            cd_time = strong_cd if match.level == "STRONG" else fast_cd
            if not self._can_fire_single(
                "RADAR:SINGLE", q.code, match.direction, match.level, cd_time, strong_cd, now
            ):
                continue
            self._mark_track_single_cooldown(
                "RADAR:SINGLE",
                q.code,
                match.direction,
                now,
                include_strong=(match.level == "STRONG"),
            )

            attr_cn, radar_ctx = self._build_radar_context(
                [q.code], [q.index_group], match.direction, now, quote_map
            )
            action_cn = "极速急拉" if match.direction == "BUY" else "极速跳水"
            win_cn = "30秒" if match.trigger_window == "30s" else "60秒"
            tag = f"{win_cn}{action_cn}"
            extra_fast: dict[str, Any] = {
                "trigger_window": match.trigger_window,
                "trigger_pct": match.trigger_pct,
                "threshold_pct": match.threshold_pct,
                "slope_ratio": match.slope_ratio,
                "short_vol_ratio": match.short_vol_ratio,
                "no_baseline": match.no_baseline,
                **radar_ctx,
            }
            new_alerts.append(
                AlertRecord(
                    ts=now.strftime("%Y-%m-%d %H:%M:%S"),
                    trade_date=trade_date,
                    level=match.level,
                    direction=match.direction,
                    category="FAST_SINGLE",
                    index_group=q.index_group,
                    codes=[q.code],
                    title=f"⚡ 【极速行情雷达】{q.name}({q.code}) · {tag}",
                    summary=(
                        f"归因：{attr_cn} · {match.reason}；现价 {q.price:.3f}（当日 {q.pct_chg:+.2f}%，"
                        f"{'真IOPV折溢价' if q.premium_source == 'iopv' else '代理溢价'} "
                        f"{q.effective_premium_pct:+.2f}%）。"
                    ),
                    metrics=self._build_single_metrics(
                        q,
                        trade_date=trade_date,
                        now=now,
                        pct_5m=pct_5m,
                        signal_track="fast",
                        trigger_reason=match.reason,
                        extra=extra_fast,
                    ),
                )
            )

        for q, vol_match in vol_single_candidates.values():
            if (q.code, vol_match.direction) in nt_resonance_covered:
                continue
            cd_time = strong_cd if vol_match.level == "STRONG" else warn_cd
            if not self._can_fire_single(
                "NT:SINGLE",
                q.code,
                vol_match.direction,
                vol_match.level,
                cd_time,
                strong_cd,
                now,
            ):
                continue
            self._mark_track_single_cooldown(
                "NT:SINGLE",
                q.code,
                vol_match.direction,
                now,
                include_strong=(vol_match.level == "STRONG"),
            )

            pat_cn = action_pattern_label(vol_match.action_pattern)
            tag = "国家队强指纹" if vol_match.level == "STRONG" else "国家队线索"
            prem_label = "真IOPV折溢价" if q.premium_source == "iopv" else "代理溢价"
            reason = (
                f"置信度 {vol_match.confidence_score}/100 · {pat_cn}；"
                f"5m量比 {q.vol_ratio_5m}x（1m {q.vol_ratio_1m}x），"
                f"{prem_label} {q.effective_premium_pct:+.2f}%"
            )
            gm = self.latest_group_metrics.get(q.index_group) or {}
            new_alerts.append(
                AlertRecord(
                    ts=now.strftime("%Y-%m-%d %H:%M:%S"),
                    trade_date=trade_date,
                    level=vol_match.level,
                    direction=vol_match.direction,
                    category="SINGLE",
                    index_group=q.index_group,
                    codes=[q.code],
                    title=f"🏦 【{tag}·{pat_cn}】{q.name}({q.code})",
                    summary=(
                        f"置信度 {vol_match.confidence_score}/100（{pat_cn}），"
                        f"5m成交 {q.amount_5m_wan:.0f} 万（量比 {q.vol_ratio_5m}x，"
                        f"1m量比 {q.vol_ratio_1m}x），现价 {q.price:.3f}（{q.pct_chg:+.2f}%，"
                        f"{prem_label} {q.effective_premium_pct:+.2f}%）。"
                    ),
                    metrics=self._build_single_metrics(
                        q,
                        trade_date=trade_date,
                        now=now,
                        pct_5m=vol_match.pct_5m,
                        signal_track="volume",
                        trigger_reason=reason,
                        extra={
                            "action_pattern": vol_match.action_pattern,
                            "confidence_score": vol_match.confidence_score,
                            "evidence": vol_match.evidence,
                            "secondary_share_surge": gm.get("secondary_share_surge"),
                        },
                    ),
                )
            )

        if should_persist_close_flow:
            self.persist_intraday_flow_estimates(trade_date, now=now, include_live=True)
        elif should_persist_closed_bars:
            self.persist_intraday_flow_estimates(trade_date, now=now, include_live=False)

        self.latest_quotes = quotes
        self.latest_benchmarks = benchmarks
        self.latest_source = source
        self.last_poll_at = now.strftime("%Y-%m-%d %H:%M:%S")
        return new_alerts
