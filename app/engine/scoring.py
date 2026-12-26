from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

from app.config import INDEX_FUTURES_MAP
from app.models import ActionPattern, FuturesCausality, RadarAttribution, RealtimeQuote

ACTION_PATTERN_LABELS: dict[ActionPattern, str] = {
    "SWEEP_BUY": "扫货急拉",
    "SUPPORT_ABSORB": "放量托底",
    "DUMP_SELL": "派发急跌",
    "CAP_PRESSURE": "放量压盘",
    "DIVERGENCE": "巨量分歧",
}

ATTRIBUTION_LABELS: dict[RadarAttribution, str] = {
    "NATIONAL_TEAM_LED": "国家队ETF主导",
    "FUTURES_LED": "期指/宏观主导",
    "SENTIMENT_PULSE": "情绪/消息脉冲",
}

ATTRIBUTION_TAG_LABELS: dict[RadarAttribution, str] = {
    "NATIONAL_TEAM_LED": "国家队ETF主导",
    "FUTURES_LED": "期指主导",
    "SENTIMENT_PULSE": "情绪脉冲",
}


def action_pattern_label(pattern: str | None) -> str:
    if not pattern:
        return "放量异动"
    return ACTION_PATTERN_LABELS.get(pattern, "放量异动")  # type: ignore[arg-type]


def attribution_label(attr: str | None) -> str:
    if not attr:
        return "情绪/消息脉冲"
    return ATTRIBUTION_LABELS.get(attr, "情绪/消息脉冲")  # type: ignore[arg-type]


def attribution_tag_label(attr: str | None) -> str:
    if not attr:
        return "情绪脉冲"
    return ATTRIBUTION_TAG_LABELS.get(attr, "情绪脉冲")  # type: ignore[arg-type]


@dataclass
class Track1ScoreResult:
    score: int
    direction: Literal["BUY", "SELL", "NEUTRAL"]
    action_pattern: ActionPattern
    evidence: list[str] = field(default_factory=list)
    breakdown: dict[str, float] = field(default_factory=dict)


def classify_microstructure(
    q: RealtimeQuote,
    *,
    passed_gate: bool,
    pct_5m: float,
    bench_pct_5m: float,
    thresholds: dict[str, Any],
) -> tuple[Literal["BUY", "SELL", "NEUTRAL"], ActionPattern]:
    """
    五类微结构行为形态判定矩阵：
    1. 优先识别滞动微结构（放量托底 SUPPORT_ABSORB / 放量压盘 CAP_PRESSURE）
    2. 未命中时执行短窗优先（30s -> 60s -> 5m）+ 真IOPV折溢价 + 短窗归一化 OFI + 五档失衡四因子投票
    """
    eff_prem = q.effective_premium_pct
    delta_prem = q.delta_prem_60s
    eff_ofi = q.ofi_60s if q.ofi_60s is not None else q.ofi_300s
    rel_vs_bench = q.pct_chg - q.benchmark_pct

    if passed_gate:
        # 1) 放量托底（SUPPORT_ABSORB）：大盘承压 + 价格滞跌 + IOPV 抗跌 + 买盘承接墙/抛压企稳
        bench_weak = (bench_pct_5m <= -0.10) or (q.benchmark_pct < 0)
        price_resists = (abs(q.pct_60s) <= 0.12 and pct_5m > -0.15) or (rel_vs_bench >= 0.15)
        iopv_holds = (eff_prem >= 0.02) or (delta_prem >= 0.05)
        bid_wall = (
            q.bid5_amount_wan >= 2000.0
            and q.ask5_amount_wan > 0
            and (q.bid5_amount_wan / q.ask5_amount_wan) >= 1.8
        )
        absorb_sell_pressure = (
            eff_ofi is not None and eff_ofi <= -0.15 and q.pct_60s >= -0.08
        )
        if bench_weak and price_resists and iopv_holds and (bid_wall or absorb_sell_pressure):
            return "BUY", "SUPPORT_ABSORB"

        # 2) 放量压盘（CAP_PRESSURE）：大盘走强 + 价格滞涨 + IOPV 走弱 + 卖盘压制墙/买盘受阻
        bench_strong = (bench_pct_5m >= 0.10) or (q.benchmark_pct > 0)
        price_capped = (abs(q.pct_60s) <= 0.12 and pct_5m < 0.15) or (rel_vs_bench <= -0.15)
        iopv_weakens = (eff_prem <= -0.02) or (delta_prem <= -0.05)
        ask_wall = (
            q.ask5_amount_wan >= 2000.0
            and q.bid5_amount_wan > 0
            and (q.ask5_amount_wan / q.bid5_amount_wan) >= 1.8
        )
        absorb_buy_pressure = (
            eff_ofi is not None and eff_ofi >= 0.15 and q.pct_60s <= 0.08
        )
        if bench_strong and price_capped and iopv_weakens and (ask_wall or absorb_buy_pressure):
            return "SELL", "CAP_PRESSURE"

    # 3) 短窗优先四因子方向投票（移除写死 ±5000 手阈值，改用归一化 OFI）
    score = 0.0
    prem_th = float(thresholds.get("premium_threshold_pct", 0.18))

    # 因子 A：短窗优先价格动量（30s -> 60s -> 5m）
    if abs(q.pct_30s) >= 0.12:
        if q.pct_30s >= 0.25:
            score += 2.0
        elif q.pct_30s <= -0.25:
            score -= 2.0
        elif q.pct_30s > 0:
            score += 1.2
        else:
            score -= 1.2
    elif abs(q.pct_60s) >= 0.15:
        if q.pct_60s >= 0.30:
            score += 1.8
        elif q.pct_60s <= -0.30:
            score -= 1.8
        elif q.pct_60s > 0:
            score += 1.0
        else:
            score -= 1.0
    else:
        if pct_5m >= 0.20:
            score += 1.5
        elif pct_5m <= -0.20:
            score -= 1.5
        elif pct_5m >= 0.08:
            score += 0.6
        elif pct_5m <= -0.08:
            score -= 0.6

    # 因子 B：真 IOPV 折溢价及 60s 跃迁
    if eff_prem >= prem_th:
        score += 1.5
    elif eff_prem <= -prem_th:
        score -= 1.5
    elif delta_prem >= 0.10:
        score += 1.0
    elif delta_prem <= -0.10:
        score -= 1.0

    # 因子 C：短窗归一化主动订单流净占比（OFI ∈ [-1, +1]，缺失自动弃权）
    if eff_ofi is not None:
        if eff_ofi >= 0.45:
            score += 1.5
        elif eff_ofi >= 0.25:
            score += 1.0
        elif eff_ofi <= -0.45:
            score -= 1.5
        elif eff_ofi <= -0.25:
            score -= 1.0

    # 因子 D：五档委买/委卖挂单失衡
    if q.bid5_amount_wan > 0 and q.ask5_amount_wan > 0:
        ratio = q.bid5_amount_wan / q.ask5_amount_wan
        if ratio >= 2.2 and q.bid5_amount_wan >= 2000:
            score += 0.8
        elif ratio <= 0.45 and q.ask5_amount_wan >= 2000:
            score -= 0.8

    if score >= 1.2:
        return "BUY", "SWEEP_BUY"
    if score <= -1.2:
        return "SELL", "DUMP_SELL"
    return "NEUTRAL", "DIVERGENCE"


def score_national_team_signal(
    q: RealtimeQuote,
    *,
    direction: Literal["BUY", "SELL", "NEUTRAL"],
    action_pattern: ActionPattern,
    gate_amt_5m_wan: float,
    strong_amt_5m_wan: float,
    group_etf_count: int,
    same_group_peer_count: int,
    same_group_has_secondary: bool,
    secondary_peer_codes: list[str],
    secondary_share_surge: float | None,
    causality: FuturesCausality,
) -> Track1ScoreResult:
    """
    轨道 1 五维 0–100 国家队置信度评分引擎：
    ① 放量强度与规模 (25)
    ② 真 IOPV 折溢价冲击 (25; index_proxy 折半封顶 12)
    ③ 汇金次龙头指纹与同组共振 (25; 单标的组 15)
    ④ 期现因果校验 (15; FUTURES_LED 归一化后额外 -15 惩罚; UNAVAILABLE 自动弃权)
    ⑤ 短窗归一化 OFI (10; 缺失自动弃权)
    """
    earned = 0.0
    avail_max = 0.0
    penalty = 0.0
    evidence: list[str] = []
    breakdown: dict[str, float] = {}
    dir_sign = 1 if direction == "BUY" else (-1 if direction == "SELL" else 0)

    # ① 放量强度与规模（必填，满分 25）
    peak_vr = max(q.vol_ratio_5m, q.vol_ratio_1m / 1.5)
    if peak_vr >= 8.0:
        dim1 = 20.0
    elif peak_vr >= 5.0:
        dim1 = 16.0
    elif peak_vr >= 3.0:
        dim1 = 10.0
    else:
        dim1 = 0.0
    if q.amount_5m_wan >= strong_amt_5m_wan:
        dim1 += 5.0
    elif q.amount_5m_wan >= gate_amt_5m_wan * 2.0:
        dim1 += 2.0
    dim1 = min(25.0, dim1)
    earned += dim1
    avail_max += 25.0
    breakdown["volume"] = round(dim1, 1)

    if q.vol_ratio_5m >= 3.0:
        evidence.append(
            f"5m中位数量比 {q.vol_ratio_5m:.1f}x（成交 {q.amount_5m_wan / 10000.0:.2f} 亿）"
        )
    else:
        evidence.append(
            f"1m中位数量比 {q.vol_ratio_1m:.1f}x（成交 {q.amount_1m_wan:.0f} 万）"
        )

    # ② 真 IOPV 折溢价冲击（真 IOPV 满分 25，index_proxy 折半封顶 12）
    eff_prem = q.effective_premium_pct
    delta_prem = q.delta_prem_60s
    if action_pattern == "SUPPORT_ABSORB" and (eff_prem >= 0.02 or delta_prem >= 0.05):
        raw_dim2 = 15.0
    elif action_pattern == "CAP_PRESSURE" and (eff_prem <= -0.02 or delta_prem <= -0.05):
        raw_dim2 = 15.0
    else:
        signed_prem = eff_prem * dir_sign if dir_sign != 0 else abs(eff_prem) * 0.5
        signed_delta = delta_prem * dir_sign if dir_sign != 0 else abs(delta_prem) * 0.5
        abs_pts = 12.0 if signed_prem >= 0.22 else (6.0 if signed_prem >= 0.10 else 0.0)
        delta_pts = 13.0 if signed_delta >= 0.18 else (7.0 if signed_delta >= 0.08 else 0.0)
        raw_dim2 = min(25.0, abs_pts + delta_pts)

    if q.premium_source == "iopv":
        dim2_max = 25.0
        dim2 = raw_dim2
        evidence.append(
            f"真IOPV折溢价 {eff_prem:+.2f}%（60s跃迁 {delta_prem:+.2f}%）"
        )
    else:
        dim2_max = 12.0
        dim2 = min(12.0, round(raw_dim2 * (12.0 / 25.0), 2))
        evidence.append(
            f"代理溢价口径 {eff_prem:+.2f}%（60s变化 {delta_prem:+.2f}%，权重折半）"
        )
    earned += dim2
    avail_max += dim2_max
    breakdown["iopv_premium"] = round(dim2, 1)

    # ③ 汇金次龙头指纹与同组共振（多标的组满分 25，单标的战略宽基组满分 15）
    if group_etf_count <= 1:
        dim3_max = 15.0
        dim3 = 0.0
        if q.role == "secondary":
            dim3 += 10.0
            if peak_vr >= 5.0:
                dim3 += 5.0
            evidence.append(f"汇金重仓战略宽基 {q.code} 独立爆量")
        dim3 = min(15.0, dim3)
    else:
        dim3_max = 25.0
        dim3 = 0.0
        if q.role == "secondary":
            dim3 += 10.0
        if same_group_peer_count >= 2 and same_group_has_secondary:
            dim3 += 10.0
        if secondary_share_surge is not None and secondary_share_surge >= 2.2:
            dim3 = 25.0
        elif secondary_share_surge is not None and secondary_share_surge >= 1.6:
            dim3 = min(25.0, dim3 + 5.0)
        dim3 = min(25.0, dim3)

        if same_group_peer_count >= 2 and same_group_has_secondary:
            peers_str = "、".join(secondary_peer_codes[:3]) or q.code
            surge_str = (
                f"（次龙头占比 {secondary_share_surge:.1f}x）"
                if secondary_share_surge is not None and secondary_share_surge >= 1.3
                else ""
            )
            evidence.append(f"含汇金次龙头 {peers_str} 同组同步放量{surge_str}")
        elif q.role == "secondary":
            evidence.append(f"汇金次龙头 {q.code} 主动放量触发")
        elif secondary_share_surge is not None and secondary_share_surge >= 1.6:
            evidence.append(f"组内汇金次龙头成交占比飙升至 {secondary_share_surge:.1f}x")
        else:
            evidence.append("主龙头单独放量（同组次龙头暂未同步）")

    earned += dim3
    avail_max += dim3_max
    breakdown["secondary_fingerprint"] = round(dim3, 1)

    # ④ 期现因果校验（满分 15；UNAVAILABLE 自动弃权；FUTURES_LED 归一化后额外 -15）
    fut_sym = (INDEX_FUTURES_MAP.get(q.index_group) or {}).get("symbol", "")
    if causality != "UNAVAILABLE":
        avail_max += 15.0
        if causality == "ETF_LED":
            dim4 = 15.0
            evidence.append(f"现货ETF领先 {fut_sym} 期指主导异动")
        elif causality == "SYNC":
            dim4 = 8.0
            evidence.append(f"与 {fut_sym} 期指同步联动")
        else:  # FUTURES_LED
            dim4 = 0.0
            penalty -= 15.0
            evidence.append(f"{fut_sym} 期指率先异动且IOPV无主动偏离（惩罚 -15 分）")
        earned += dim4
        breakdown["futures_causality"] = round(dim4, 1)

    # ⑤ 短窗归一化主动订单流 OFI（满分 10；缺失自动弃权）
    eff_ofi = q.ofi_60s if q.ofi_60s is not None else q.ofi_300s
    ofi_win = "60s" if q.ofi_60s is not None else "5m"
    if eff_ofi is not None:
        avail_max += 10.0
        if action_pattern == "SUPPORT_ABSORB":
            dim5 = 10.0 if eff_ofi >= 0.42 else 7.0
            evidence.append(
                f"放量托底承接有效（{ofi_win} OFI {eff_ofi:+.2f}，买五档 {q.bid5_amount_wan:.0f}万）"
            )
        elif action_pattern == "CAP_PRESSURE":
            dim5 = 10.0 if eff_ofi <= -0.42 else 7.0
            evidence.append(
                f"高位放量压盘有效（{ofi_win} OFI {eff_ofi:+.2f}，卖五档 {q.ask5_amount_wan:.0f}万）"
            )
        else:
            signed_ofi = eff_ofi * dir_sign if dir_sign != 0 else 0.0
            dim5 = 10.0 if signed_ofi >= 0.42 else (5.0 if signed_ofi >= 0.22 else 0.0)
            if abs(eff_ofi) >= 0.15:
                side_cn = "主动买盘" if eff_ofi > 0 else "主动卖盘"
                evidence.append(f"{ofi_win}{side_cn}净占比 OFI {eff_ofi:+.2f}")
        earned += dim5
        breakdown["ofi"] = round(dim5, 1)

    if len(evidence) < 3:
        evidence.append(
            f"微结构定性：{action_pattern_label(action_pattern)}"
            f"（买五档 {q.bid5_amount_wan:.0f}万 / 卖五档 {q.ask5_amount_wan:.0f}万）"
        )

    normalized = (earned / avail_max * 100.0) if avail_max > 0 else 0.0
    final_score = max(0, min(100, round(normalized + penalty)))
    return Track1ScoreResult(
        score=final_score,
        direction=direction,
        action_pattern=action_pattern,
        evidence=evidence[:6],
        breakdown=breakdown,
    )


def compute_resonance_confidence(
    scores: list[int],
    *,
    has_secondary: bool,
    is_cross_group: bool,
) -> int:
    if not scores:
        return 0
    top_score = max(scores)
    mean_score = sum(scores) / len(scores)
    bonus = (10 if has_secondary else 0) + (12 if is_cross_group else 0)
    return max(0, min(100, round(top_score * 0.6 + mean_score * 0.4 + bonus)))


def pick_dominant_pattern(patterns: list[ActionPattern | None]) -> ActionPattern | None:
    valid = [p for p in patterns if p is not None]
    if not valid:
        return None
    # 优先呈现具象微结构行为（非 DIVERGENCE）
    non_div = [p for p in valid if p != "DIVERGENCE"]
    pool = non_div or valid
    return Counter(pool).most_common(1)[0][0]


def compute_minute_est_net_flow_yi(
    bar_amount_yuan: float,
    bar_outer: float,
    bar_inner: float,
    effective_premium_pct: float,
    action_pattern: ActionPattern | None = None,
) -> float:
    """
    分钟级盘中资金净流估算（亿元）：
    bar_est_net_flow_yi = (bar_amount_yuan / 1e8) * signed_effective_ofi * prem_weight
    - 同向显著折溢价（|prem| >= 0.05%）：prem_weight = 1.0
    - 平价常规换手区间（|prem| < 0.05%）：prem_weight = 0.5
    - 反向背离且命中明确托底（SUPPORT_ABSORB）/ 压盘（CAP_PRESSURE）：按承接/压盘方向以 0.4 权重计入
    - 普通反向背离：衰减为 0.2
    """
    if bar_amount_yuan <= 0:
        return 0.0
    total_oi = bar_outer + bar_inner
    if total_oi <= 0:
        return 0.0
    ofi_1m = (bar_outer - bar_inner) / total_oi
    bar_amt_yi = bar_amount_yuan / 1e8

    if action_pattern == "SUPPORT_ABSORB" and ofi_1m <= 0:
        signed_ofi = abs(ofi_1m)
        prem_weight = 0.4
    elif action_pattern == "CAP_PRESSURE" and ofi_1m >= 0:
        signed_ofi = -abs(ofi_1m)
        prem_weight = 0.4
    elif abs(effective_premium_pct) < 0.05:
        signed_ofi = ofi_1m
        prem_weight = 0.5
    elif (ofi_1m * effective_premium_pct) > 0:
        signed_ofi = ofi_1m
        prem_weight = 1.0
    else:
        signed_ofi = ofi_1m
        prem_weight = 0.2

    return round(bar_amt_yi * signed_ofi * prem_weight, 4)


def compute_flow_reconciliation(
    intraday_est_yi: float | None,
    official_yi: float | None,
) -> tuple[float | None, bool | None]:
    """
    对照盘中估算净流与交易所官方实锤净申赎：
    - diff_yi = official_yi - intraday_est_yi
    - 同为正、同为负或均在 ±5 亿平稳区间内记为方向吻合（True）
    """
    if intraday_est_yi is None or official_yi is None:
        return None, None
    diff_yi = round(official_yi - intraday_est_yi, 2)
    direction_match = (
        (intraday_est_yi > 0 and official_yi > 0)
        or (intraday_est_yi < 0 and official_yi < 0)
        or (abs(intraday_est_yi) <= 5.0 and abs(official_yi) <= 5.0)
    )
    return diff_yi, direction_match
