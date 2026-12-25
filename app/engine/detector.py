from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.calendar_cn import (
    classify_intraday_minute_slot,
    minute_endpoint_for_baseline,
    now_cn,
    recent_trading_minute_labels,
)
from app.db import Database
from app.models import AlertRecord, RealtimeQuote

logger = logging.getLogger(__name__)


@dataclass
class TickSample:
    ts: datetime
    hhmm: str
    quote_source: str
    price: float
    amount: float               # 当日累计成交额（元）
    volume: float               # 当日累计成交量（股）
    main_inflow: float | None   # 东财实时原始主力净流入（元，缺失时为 None，绝不写入过期缓存值）
    outer_vol: float | None
    inner_vol: float | None


@dataclass
class WindowDelta:
    amount_yuan: float = 0.0
    price_pct: float = 0.0
    main_inflow_yuan: float | None = None
    outer_inner_lots: float | None = None
    elapsed_sec: float = 0.0


@dataclass
class CachedMainFlow:
    main_net_inflow: float
    super_large_inflow: float | None
    large_inflow: float | None
    main_ratio_pct: float | None
    updated_at: str


@dataclass
class ActiveTrigger:
    ts: datetime
    code: str
    name: str
    index_group: str
    direction: str              # BUY / SELL / NEUTRAL
    vol_ratio_5m: float
    amount_5m_wan: float
    rel_premium_pct: float
    pct_chg: float
    flow_delta_5m_wan: float | None


class AnomalyDetector:
    """
    国家队宽基 ETF 盘中异动与多标的共振检测引擎：
    - 维护当日分钟成交额滚动窗口 + 历史 10 日同时段基线缓存
    - 双向识别：护盘扫货（BUY） vs 派发降温（SELL）
    - 分级触发：单只异动提示（WARN） vs 同指数/跨指数多只共振强信号（STRONG）
    - 内置开盘前 5 分钟降敏、分级冷却期与全局静音控制
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self._current_date: str = ""
        # code -> deque[TickSample] (保留近 10 分钟快照)
        self._ticks: dict[str, deque[TickSample]] = {}
        # code -> {hhmm: avg_amount_yuan}
        self._baselines: dict[str, dict[str, float]] = {}
        # code -> available historical baseline trading days count
        self._baseline_days: dict[str, int] = {}
        # code -> {"hhmm": str, "open": ..., "high": ..., "low": ..., "close": ..., "start_amount": ..., "start_volume": ...}
        self._minute_acc: dict[str, dict[str, Any]] = {}
        # 近期触发池（用于共振窗口聚合）
        self._recent_triggers: dict[str, ActiveTrigger] = {}
        # 冷却时间戳 key -> datetime
        self._cooldowns: dict[str, datetime] = {}
        # 当日最后一次有效东财主力流缓存（跨日清空，供熔断期看板展示并标记 stale）
        self._last_valid_main_flow: dict[str, CachedMainFlow] = {}
        # 最新状态缓存（供 Web 看板秒查）
        self.latest_quotes: list[RealtimeQuote] = []
        self.latest_benchmarks: dict[str, dict[str, Any]] = {}
        self.latest_source: str = ""
        self.last_poll_at: str = ""
        self.consecutive_errors: int = 0
        self.health_alert_sent: bool = False

    def _reset_if_new_day(self, trade_date: str) -> None:
        if trade_date != self._current_date:
            self._current_date = trade_date
            self._ticks.clear()
            self._baselines.clear()
            self._baseline_days.clear()
            self._minute_acc.clear()
            self._recent_triggers.clear()
            self._cooldowns.clear()
            self._last_valid_main_flow.clear()

    def _get_baseline_info(
        self, code: str, trade_date: str, lookback_days: int
    ) -> tuple[dict[str, float], int]:
        if code not in self._baselines:
            bmap, days_count = self.db.get_minute_baseline_with_days(
                code, exclude_date=trade_date, lookback_days=lookback_days
            )
            self._baselines[code] = bmap
            self._baseline_days[code] = days_count
        return self._baselines[code], self._baseline_days.get(code, 0)

    def _get_baseline_map(self, code: str, trade_date: str, lookback_days: int) -> dict[str, float]:
        bmap, _ = self._get_baseline_info(code, trade_date, lookback_days)
        return bmap

    def invalidate_baselines(self) -> None:
        self._baselines.clear()
        self._baseline_days.clear()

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

    def _flush_minute_acc(self, code: str, trade_date: str, acc: dict[str, Any]) -> None:
        bar_amt = max(0.0, float(acc["last_amount"]) - float(acc["start_amount"]))
        bar_vol = max(0.0, float(acc["last_volume"]) - float(acc["start_volume"]))
        if bar_amt > 0:
            self.db.upsert_minute_bars(
                [
                    (
                        code,
                        trade_date,
                        acc["hhmm"],
                        acc["open"],
                        acc["close"],
                        acc["high"],
                        acc["low"],
                        bar_vol,
                        bar_amt,
                    )
                ]
            )
            acc["flushed"] = True
            acc["flushed_amount"] = float(acc["last_amount"])

    def _update_minute_bar(self, q: RealtimeQuote, trade_date: str, now: datetime) -> None:
        """按与腾讯一致的「分钟终点」口径实时聚合 1 分钟 K 线，并在 11:30/15:00 收尾轮询立即封口落库"""
        slot_hhmm, is_tail_flush = classify_intraday_minute_slot(now)
        if slot_hhmm is None:
            return

        acc = self._minute_acc.get(q.code)
        if acc is None:
            # 早盘 09:30 集合竞价累计成交额从 0 起算，避免丢弃开盘竞价首棒
            start_amt = 0.0 if slot_hhmm == "09:30" else q.amount
            start_vol = 0.0 if slot_hhmm == "09:30" else q.volume
            self._minute_acc[q.code] = {
                "hhmm": slot_hhmm,
                "open": q.price,
                "high": q.price,
                "low": q.price,
                "close": q.price,
                "start_amount": start_amt,
                "start_volume": start_vol,
                "last_amount": q.amount,
                "last_volume": q.volume,
                "flushed": False,
                "flushed_amount": start_amt,
            }
            if is_tail_flush:
                self._flush_minute_acc(q.code, trade_date, self._minute_acc[q.code])
            return

        if acc["hhmm"] != slot_hhmm:
            if not acc.get("flushed") or float(acc["last_amount"]) > float(acc.get("flushed_amount", -1.0)):
                self._flush_minute_acc(q.code, trade_date, acc)
            new_acc = {
                "hhmm": slot_hhmm,
                "open": q.price,
                "high": q.price,
                "low": q.price,
                "close": q.price,
                "start_amount": acc["last_amount"],
                "start_volume": acc["last_volume"],
                "last_amount": q.amount,
                "last_volume": q.volume,
                "flushed": False,
                "flushed_amount": acc["last_amount"],
            }
            self._minute_acc[q.code] = new_acc
            if is_tail_flush:
                self._flush_minute_acc(q.code, trade_date, new_acc)
        else:
            acc["high"] = max(acc["high"], q.price)
            acc["low"] = min(acc["low"], q.price) if acc["low"] > 0 else q.price
            acc["close"] = q.price
            acc["last_amount"] = q.amount
            acc["last_volume"] = q.volume
            if is_tail_flush and (
                not acc.get("flushed")
                or float(acc["last_amount"]) > float(acc.get("flushed_amount", -1.0))
            ):
                self._flush_minute_acc(q.code, trade_date, acc)

    def get_live_minute_bar(self, code: str, trade_date: str) -> dict[str, Any] | None:
        """返回当日尚未封口落库的当前分钟实时累加棒（已封口或跨日返回 None，不覆盖官方回填数据）"""
        if trade_date != self._current_date:
            return None
        acc = self._minute_acc.get(code)
        if not acc or acc.get("flushed") or float(acc.get("close", 0.0)) <= 0:
            return None
        return {
            "hhmm": acc["hhmm"],
            "close_price": float(acc["close"]),
            "volume": max(0.0, float(acc.get("last_volume", 0.0)) - float(acc.get("start_volume", 0.0))),
            "amount": max(0.0, float(acc.get("last_amount", 0.0)) - float(acc.get("start_amount", 0.0))),
        }

    def _window_delta(
        self, samples: deque[TickSample], now: datetime, seconds: int
    ) -> WindowDelta:
        """在同一主行情源（quote_source）的连续有效区间内计算滚动窗口增量"""
        if len(samples) < 2:
            return WindowDelta()
        latest = samples[-1]
        # 仅回溯与最新采样同源的连续后缀，防止腾讯与新浪主备切换时跨源累计成交额相减制造假尖峰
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
        flow_delta: float | None = None
        if latest.main_inflow is not None and ref.main_inflow is not None:
            flow_delta = latest.main_inflow - ref.main_inflow

        oi_delta: float | None = None
        if (
            latest.outer_vol is not None
            and ref.outer_vol is not None
            and latest.inner_vol is not None
            and ref.inner_vol is not None
        ):
            oi_delta = (latest.outer_vol - ref.outer_vol) - (latest.inner_vol - ref.inner_vol)

        return WindowDelta(
            amount_yuan=amt_delta,
            price_pct=pct_delta,
            main_inflow_yuan=flow_delta,
            outer_inner_lots=oi_delta,
            elapsed_sec=elapsed,
        )

    def _sync_main_flow_display(
        self, q: RealtimeQuote, raw_live_main: float | None, now: datetime
    ) -> None:
        """更新当日有效主力流缓存或回填 stale 展示值（仅影响展示，不污染窗口差分）"""
        if raw_live_main is not None:
            upd_time = q.main_flow_updated_at or now.strftime("%H:%M:%S")
            q.main_flow_status = "live"
            q.main_flow_updated_at = upd_time
            self._last_valid_main_flow[q.code] = CachedMainFlow(
                main_net_inflow=raw_live_main,
                super_large_inflow=q.super_large_inflow,
                large_inflow=q.large_inflow,
                main_ratio_pct=q.main_ratio_pct,
                updated_at=upd_time,
            )
            return

        cached = self._last_valid_main_flow.get(q.code)
        if cached is not None:
            q.main_net_inflow = cached.main_net_inflow
            q.super_large_inflow = cached.super_large_inflow
            q.large_inflow = cached.large_inflow
            q.main_ratio_pct = cached.main_ratio_pct
            q.main_flow_status = "stale"
            q.main_flow_updated_at = cached.updated_at
            return

        q.main_net_inflow = None
        q.super_large_inflow = None
        q.large_inflow = None
        q.main_ratio_pct = None
        q.main_flow_status = "unavailable"
        q.main_flow_updated_at = ""

    @staticmethod
    def _estimate_baseline_window(
        baseline_map: dict[str, float], now: datetime, minutes: int
    ) -> float:
        """按「分钟终点」口径向前回溯近 N 个有效交易分钟，汇总历史同时段平均成交额（元）"""
        if not baseline_map or minutes <= 0:
            return 0.0
        labels = recent_trading_minute_labels(now, minutes)
        if not labels:
            return 0.0
        non_zero_vals = [v for v in baseline_map.values() if v > 0]
        fallback_avg = (
            sum(non_zero_vals) / len(non_zero_vals)
            if non_zero_vals
            else sum(baseline_map.values()) / max(1, len(baseline_map))
        )
        total = sum(baseline_map.get(hhmm, fallback_avg) for hhmm in labels)
        if len(labels) < minutes:
            total = total * (minutes / len(labels))
        return total

    @staticmethod
    def _classify_direction(
        price_delta_5m: float,
        rel_premium_pct: float,
        flow_delta_5m_wan: float | None,
        outer_inner_delta: float | None,
        bid5_wan: float,
        ask5_wan: float,
        thresholds: dict[str, Any],
    ) -> str:
        """
        多因子投票判定方向：护盘扫货 (BUY) vs 派发降温 (SELL) vs 巨量分歧 (NEUTRAL)
        缺失因子（None）自动弃权，得分为 0
        """
        score = 0.0
        prem_th = float(thresholds.get("premium_threshold_pct", 0.18))
        flow_th = float(thresholds.get("big_flow_5m_wan", 3000.0))

        # 1. 短时价格动能
        if price_delta_5m >= 0.20:
            score += 1.5
        elif price_delta_5m <= -0.20:
            score -= 1.5
        elif price_delta_5m >= 0.08:
            score += 0.6
        elif price_delta_5m <= -0.08:
            score -= 0.6

        # 2. 相对跟踪指数溢价/折价（大资金扫货最直接的痕迹）
        if rel_premium_pct >= prem_th:
            score += 1.5
        elif rel_premium_pct <= -prem_th:
            score -= 1.5

        # 3. 东财主力资金流短时变化（东财断连/熔断时 flow_delta_5m_wan 为 None -> 弃权）
        if flow_delta_5m_wan is not None:
            if flow_delta_5m_wan >= flow_th * 0.5:
                score += 1.5
            elif flow_delta_5m_wan <= -flow_th * 0.5:
                score -= 1.5

        # 4. 腾讯内外盘主动买卖差（新浪兜底时 outer_inner_delta 为 None -> 弃权）
        if outer_inner_delta is not None:
            if outer_inner_delta > 5000:
                score += 1.0
            elif outer_inner_delta < -5000:
                score -= 1.0

        # 5. 五档委买/委卖挂单失衡（巨额托单/压单）
        if bid5_wan > 0 and ask5_wan > 0:
            ratio = bid5_wan / ask5_wan
            if ratio >= 2.2 and bid5_wan >= 2000:
                score += 0.8
            elif ratio <= 0.45 and ask5_wan >= 2000:
                score -= 0.8

        if score >= 1.2:
            return "BUY"
        if score <= -1.2:
            return "SELL"
        return "NEUTRAL"

    def _can_fire(self, key: str, cooldown_min: float, now: datetime) -> bool:
        last = self._cooldowns.get(key)
        if last is None:
            return True
        return (now - last).total_seconds() >= cooldown_min * 60.0

    def _mark_fired(self, key: str, now: datetime) -> None:
        self._cooldowns[key] = now

    def process_quotes(
        self,
        quotes: list[RealtimeQuote],
        benchmarks: dict[str, dict[str, Any]],
        source: str,
        now: datetime | None = None,
        record_minute_bars: bool = True,
        evaluate_alerts: bool = True,
    ) -> list[AlertRecord]:
        """
        输入一轮实时快照，计算分时量比、大单流向与共振信号，返回本轮新产生的告警列表。
        """
        now = now or now_cn()
        trade_date = now.strftime("%Y-%m-%d")
        hhmm = minute_endpoint_for_baseline(now)
        self._reset_if_new_day(trade_date)

        thresholds = self.db.get_thresholds()
        lookback_days = int(thresholds.get("baseline_days", 10))

        # 开盘前 N 分钟降敏系数
        open_guard_min = int(thresholds.get("open_guard_minutes", 5))
        open_dt = now.replace(hour=9, minute=30, second=0, microsecond=0)
        in_open_guard = 0 <= (now - open_dt).total_seconds() < open_guard_min * 60
        guard_mult = float(thresholds.get("open_guard_multiplier", 1.8)) if in_open_guard else 1.0

        warn_r5 = float(thresholds.get("warn_vol_ratio_5m", 3.0)) * guard_mult
        strong_r5 = float(thresholds.get("strong_vol_ratio_5m", 5.0)) * guard_mult
        warn_r1 = float(thresholds.get("warn_vol_ratio_1m", 4.5)) * guard_mult
        strong_r1 = float(thresholds.get("strong_vol_ratio_1m", 7.5)) * guard_mult
        min_amt_5m = float(thresholds.get("min_amount_5m_wan", 5000.0))
        strong_amt_5m = float(thresholds.get("strong_amount_5m_wan", 15000.0))
        min_amt_1m = float(thresholds.get("min_amount_1m_wan", 2500.0))
        prem_th = float(thresholds.get("premium_threshold_pct", 0.18))
        warn_cd = float(thresholds.get("warn_cooldown_min", 15))
        strong_cd = float(thresholds.get("strong_cooldown_min", 10))
        res_window = int(thresholds.get("resonance_window_sec", 180))
        same_grp_cnt = int(thresholds.get("same_group_resonance_count", 2))
        cross_grp_cnt = int(thresholds.get("cross_group_resonance_count", 3))

        # 清理过期的近期触发记录
        self._recent_triggers = {
            c: t
            for c, t in self._recent_triggers.items()
            if (now - t.ts).total_seconds() <= res_window
        }

        new_alerts: list[AlertRecord] = []
        single_candidates: list[tuple[RealtimeQuote, str, str, float]] = []

        for q in quotes:
            has_valid_quote = q.price > 0 and q.amount > 0
            raw_live_main = q.main_net_inflow if q.main_flow_status != "stale" else None

            if record_minute_bars and has_valid_quote:
                self._update_minute_bar(q, trade_date, now)

            dq = self._ticks.setdefault(q.code, deque(maxlen=300))
            if has_valid_quote:
                dq.append(
                    TickSample(
                        ts=now,
                        hhmm=hhmm,
                        quote_source=q.quote_source,
                        price=q.price,
                        amount=q.amount,
                        volume=q.volume,
                        main_inflow=raw_live_main,
                        outer_vol=q.outer_vol,
                        inner_vol=q.inner_vol,
                    )
                )
                d1m = self._window_delta(dq, now, 60)
                d5m = self._window_delta(dq, now, 300)
            else:
                d1m = WindowDelta()
                d5m = WindowDelta()

            bmap, baseline_days = self._get_baseline_info(q.code, trade_date, lookback_days)
            q.baseline_days_count = baseline_days
            base_1m = self._estimate_baseline_window(bmap, now, 1)
            base_5m = self._estimate_baseline_window(bmap, now, 5)

            # 若窗口采样尚不满 60s/300s，按实际经过时间折算基线避免冷启动失真
            eff_base_1m = base_1m * min(1.0, d1m.elapsed_sec / 60.0) if d1m.elapsed_sec >= 20 else 0.0
            eff_base_5m = base_5m * min(1.0, d5m.elapsed_sec / 300.0) if d5m.elapsed_sec >= 45 else 0.0

            q.amount_1m_wan = round(d1m.amount_yuan / 10000.0, 1)
            q.amount_5m_wan = round(d5m.amount_yuan / 10000.0, 1)
            q.vol_ratio_1m = round(d1m.amount_yuan / eff_base_1m, 2) if eff_base_1m > 10000 else 0.0
            q.vol_ratio_5m = round(d5m.amount_yuan / eff_base_5m, 2) if eff_base_5m > 10000 else 0.0
            q.flow_delta_5m_wan = (
                round(d5m.main_inflow_yuan / 10000.0, 1)
                if d5m.main_inflow_yuan is not None
                else None
            )
            q.outer_inner_delta_5m = (
                round(d5m.outer_inner_lots, 0) if d5m.outer_inner_lots is not None else None
            )

            self._sync_main_flow_display(q, raw_live_main, now)

            pct_5m = d5m.price_pct
            direction = (
                self._classify_direction(
                    price_delta_5m=pct_5m,
                    rel_premium_pct=q.rel_premium_pct,
                    flow_delta_5m_wan=q.flow_delta_5m_wan,
                    outer_inner_delta=d5m.outer_inner_lots,
                    bid5_wan=q.bid5_amount_wan,
                    ask5_wan=q.ask5_amount_wan,
                    thresholds=thresholds,
                )
                if has_valid_quote
                else "NEUTRAL"
            )
            q.signal_direction = direction

            if not evaluate_alerts or not has_valid_quote:
                q.signal_level = "NORMAL"
                continue

            # 判定是否触发单只异动或单只极端爆量
            is_strong_single = (
                (q.vol_ratio_5m >= strong_r5 and q.amount_5m_wan >= strong_amt_5m)
                or (q.vol_ratio_1m >= strong_r1 and q.amount_1m_wan >= min_amt_1m * 2.5)
                or (
                    q.vol_ratio_5m >= warn_r5
                    and q.amount_5m_wan >= strong_amt_5m
                    and abs(q.rel_premium_pct) >= prem_th * 1.5
                )
            )
            is_warn_single = (
                (q.vol_ratio_5m >= warn_r5 and q.amount_5m_wan >= min_amt_5m)
                or (q.vol_ratio_1m >= warn_r1 and q.amount_1m_wan >= min_amt_1m)
            )

            if is_strong_single:
                q.signal_level = "STRONG"
                self._recent_triggers[q.code] = ActiveTrigger(
                    ts=now,
                    code=q.code,
                    name=q.name,
                    index_group=q.index_group,
                    direction=direction,
                    vol_ratio_5m=max(q.vol_ratio_5m, q.vol_ratio_1m),
                    amount_5m_wan=q.amount_5m_wan,
                    rel_premium_pct=q.rel_premium_pct,
                    pct_chg=q.pct_chg,
                    flow_delta_5m_wan=q.flow_delta_5m_wan,
                )
                single_candidates.append((q, "STRONG", direction, pct_5m))
            elif is_warn_single:
                q.signal_level = "WARN"
                self._recent_triggers[q.code] = ActiveTrigger(
                    ts=now,
                    code=q.code,
                    name=q.name,
                    index_group=q.index_group,
                    direction=direction,
                    vol_ratio_5m=max(q.vol_ratio_5m, q.vol_ratio_1m),
                    amount_5m_wan=q.amount_5m_wan,
                    rel_premium_pct=q.rel_premium_pct,
                    pct_chg=q.pct_chg,
                    flow_delta_5m_wan=q.flow_delta_5m_wan,
                )
                single_candidates.append((q, "WARN", direction, pct_5m))
            else:
                q.signal_level = "NORMAL"

        # -------- 优先检测：同指数多只共振（国家队最强指纹） --------
        resonance_codes_covered: set[str] = set()
        if evaluate_alerts and self._recent_triggers:
            # 1) 同组共振（例如 HS300 组 >= 2 只同向）
            by_group_dir: dict[tuple[str, str], list[ActiveTrigger]] = {}
            for trig in self._recent_triggers.values():
                by_group_dir.setdefault((trig.index_group, trig.direction), []).append(trig)

            for (grp, direction), trigs in by_group_dir.items():
                if len(trigs) >= same_grp_cnt:
                    cd_key = f"GROUP_RES:{grp}:{direction}"
                    if self._can_fire(cd_key, strong_cd, now):
                        self._mark_fired(cd_key, now)
                        for t in trigs:
                            resonance_codes_covered.add(t.code)
                            self._mark_fired(f"SINGLE:{t.code}:WARN", now)
                            self._mark_fired(f"SINGLE:{t.code}:STRONG", now)
                        dir_cn = {"BUY": "护盘扫货", "SELL": "派发降温"}.get(direction, "巨量分歧")
                        total_amt_yi = round(sum(t.amount_5m_wan for t in trigs) / 10000.0, 2)
                        codes_list = [t.code for t in trigs]
                        names_str = " / ".join(f"{t.name}({t.vol_ratio_5m}x)" for t in trigs)
                        new_alerts.append(
                            AlertRecord(
                                ts=now.strftime("%Y-%m-%d %H:%M:%S"),
                                trade_date=trade_date,
                                level="STRONG",
                                direction=direction,  # type: ignore[arg-type]
                                category="GROUP_RESONANCE",
                                index_group=grp,
                                codes=codes_list,
                                title=f"【国家队指纹·同指数强共振】{grp} {len(trigs)}只同步{dir_cn}",
                                summary=(
                                    f"3分钟内 {grp} 组 {len(trigs)} 只核心 ETF 同步爆量（{dir_cn}），"
                                    f"5分钟合计成交 {total_amt_yi} 亿元：{names_str}"
                                ),
                                metrics={
                                    "count": len(trigs),
                                    "total_5m_yi": total_amt_yi,
                                    "items": [
                                        {
                                            "code": t.code,
                                            "name": t.name,
                                            "vol_ratio": t.vol_ratio_5m,
                                            "amount_5m_wan": t.amount_5m_wan,
                                            "rel_premium_pct": t.rel_premium_pct,
                                            "pct_chg": t.pct_chg,
                                            "flow_delta_5m_wan": t.flow_delta_5m_wan,
                                        }
                                        for t in trigs
                                    ],
                                },
                            )
                        )

            # 2) 跨指数全池共振（>= 3 只不同/跨指数核心宽基同向爆发）
            by_dir: dict[str, list[ActiveTrigger]] = {}
            for trig in self._recent_triggers.values():
                by_dir.setdefault(trig.direction, []).append(trig)
            for direction, trigs in by_dir.items():
                groups = {t.index_group for t in trigs}
                if len(trigs) >= cross_grp_cnt and len(groups) >= 2:
                    cd_key = f"CROSS_RES:{direction}"
                    if self._can_fire(cd_key, strong_cd, now):
                        self._mark_fired(cd_key, now)
                        for t in trigs:
                            resonance_codes_covered.add(t.code)
                            self._mark_fired(f"SINGLE:{t.code}:WARN", now)
                            self._mark_fired(f"SINGLE:{t.code}:STRONG", now)
                        dir_cn = {"BUY": "全面护盘扫货", "SELL": "全面派发降温"}.get(direction, "全市场放量分歧")
                        total_amt_yi = round(sum(t.amount_5m_wan for t in trigs) / 10000.0, 2)
                        new_alerts.append(
                            AlertRecord(
                                ts=now.strftime("%Y-%m-%d %H:%M:%S"),
                                trade_date=trade_date,
                                level="STRONG",
                                direction=direction,  # type: ignore[arg-type]
                                category="CROSS_RESONANCE",
                                index_group="ALL",
                                codes=[t.code for t in trigs],
                                title=f"【全池跨宽基强共振】{len(trigs)}只宽基同步{dir_cn}",
                                summary=(
                                    f"覆盖 {', '.join(sorted(groups))} 共 {len(trigs)} 只核心宽基同步异动，"
                                    f"5分钟合计成交 {total_amt_yi} 亿元。"
                                ),
                                metrics={
                                    "groups": sorted(groups),
                                    "count": len(trigs),
                                    "total_5m_yi": total_amt_yi,
                                    "items": [
                                        {
                                            "code": t.code,
                                            "name": t.name,
                                            "index_group": t.index_group,
                                            "vol_ratio": t.vol_ratio_5m,
                                            "amount_5m_wan": t.amount_5m_wan,
                                            "rel_premium_pct": t.rel_premium_pct,
                                            "pct_chg": t.pct_chg,
                                        }
                                        for t in trigs
                                    ],
                                },
                            )
                        )

        # -------- 单只异动 / 单只极端爆量 --------
        for q, lvl, direction, pct_5m in single_candidates:
            if q.code in resonance_codes_covered:
                continue
            cd_key = f"SINGLE:{q.code}:{lvl}"
            cd_time = strong_cd if lvl == "STRONG" else warn_cd
            # STRONG 可以突破 WARN 冷却，但同级别遵守各自冷却
            if not self._can_fire(cd_key, cd_time, now):
                continue
            if lvl == "WARN" and not self._can_fire(f"SINGLE:{q.code}:STRONG", strong_cd, now):
                continue
            self._mark_fired(cd_key, now)

            dir_cn = {"BUY": "偏买/护盘", "SELL": "偏卖/派发"}.get(direction, "放量分歧")
            tag = "极端爆量强告警" if lvl == "STRONG" else "单只放量异动"
            flow_5m_text = (
                f"{q.flow_delta_5m_wan:+.0f} 万" if q.flow_delta_5m_wan is not None else "不可用"
            )
            new_alerts.append(
                AlertRecord(
                    ts=now.strftime("%Y-%m-%d %H:%M:%S"),
                    trade_date=trade_date,
                    level=lvl,  # type: ignore[arg-type]
                    direction=direction,  # type: ignore[arg-type]
                    category="SINGLE",
                    index_group=q.index_group,
                    codes=[q.code],
                    title=f"【{tag}】{q.name}({q.code}) {dir_cn}",
                    summary=(
                        f"5分钟成交 {q.amount_5m_wan:.0f} 万（量比 {q.vol_ratio_5m}x，"
                        f"1分钟量比 {q.vol_ratio_1m}x），现价 {q.price:.3f}（{q.pct_chg:+.2f}%，"
                        f"相对指数 {q.rel_premium_pct:+.2f}%），5m主力流向 {flow_5m_text}。"
                    ),
                    metrics={
                        "code": q.code,
                        "name": q.name,
                        "price": q.price,
                        "pct_chg": q.pct_chg,
                        "pct_5m": round(pct_5m, 3),
                        "rel_premium_pct": q.rel_premium_pct,
                        "vol_ratio_1m": q.vol_ratio_1m,
                        "vol_ratio_5m": q.vol_ratio_5m,
                        "amount_1m_wan": q.amount_1m_wan,
                        "amount_5m_wan": q.amount_5m_wan,
                        "total_amount_yi": round(q.amount / 1e8, 2),
                        "flow_delta_5m_wan": q.flow_delta_5m_wan,
                        "bid5_amount_wan": q.bid5_amount_wan,
                        "ask5_amount_wan": q.ask5_amount_wan,
                    },
                )
            )

        self.latest_quotes = quotes
        self.latest_benchmarks = benchmarks
        self.latest_source = source
        self.last_poll_at = now.strftime("%Y-%m-%d %H:%M:%S")
        return new_alerts
