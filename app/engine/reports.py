from __future__ import annotations

from typing import Any

from app.calendar_cn import latest_completed_trading_day, now_cn
from app.db import Database
from app.models import DailyShareRecord, RealtimeQuote, WatchlistItem, estimate_net_flow_yi
from app.notifier.feishu import FeishuNotifier


def format_szse_dropped_detail(last_share_sync: dict[str, Any] | None) -> str:
    """格式化深交所快照日期校验丢弃原因（结合机器码与原始日期字符串）"""
    if not last_share_sync:
        return ""
    reason = str(last_share_sync.get("szse_dropped_reason") or "").strip()
    if not reason:
        return ""
    reason_labels = {
        "non_trading_day": "非交易日",
        "future_or_unclosed_date": "未收盘或未来日期",
        "invalid_date_format": "日期格式异常",
    }
    label = reason_labels.get(reason, reason)
    raw_date = str(last_share_sync.get("szse_raw_date") or "").strip()
    if raw_date and raw_date not in label:
        return f"{label} {raw_date}"
    return label


def build_close_report_card(
    db: Database,
    quotes: list[RealtimeQuote],
    benchmarks: dict[str, dict[str, Any]],
    trade_date: str | None = None,
    degraded_items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """15:10 收盘量价异动快报"""
    trade_date = trade_date or latest_completed_trading_day()
    alerts = db.get_alerts(limit=50, trade_date=trade_date)
    strong_cnt = sum(1 for a in alerts if a["level"] == "STRONG")
    warn_cnt = sum(1 for a in alerts if a["level"] == "WARN")

    total_turnover_yi = round(sum(q.amount for q in quotes) / 1e8, 2)
    known_main_quotes = [q for q in quotes if q.main_net_inflow is not None]
    stale_main_quotes = [q for q in known_main_quotes if q.main_flow_status == "stale"]
    if not known_main_quotes:
        main_summary_md = "估算主力净流 **不可用（东财未连通）**"
    else:
        total_main_yi = round(
            sum(float(q.main_net_inflow) for q in known_main_quotes if q.main_net_inflow is not None) / 1e8,
            2,
        )
        if stale_main_quotes:
            stale_times = [q.main_flow_updated_at for q in stale_main_quotes if q.main_flow_updated_at]
            cutoff = min(stale_times) if stale_times else "--"
            main_summary_md = f"估算主力净流 **{total_main_yi:+.2f} 亿元**（已过期，截至 `{cutoff[:5]}`）"
        else:
            main_summary_md = f"估算主力净流 **{total_main_yi:+.2f} 亿元**"

    hs300 = benchmarks.get("HS300", {})
    sse = benchmarks.get("SSE", {})
    idx_line = (
        f"上证指数 **{sse.get('price', 0):.2f}** ({sse.get('pct_chg', 0):+.2f}%) ｜ "
        f"沪深300 **{hs300.get('price', 0):.2f}** ({hs300.get('pct_chg', 0):+.2f}%)"
    )

    headline = (
        f"📅 交易日：`{trade_date}`\n"
        f"{idx_line}\n"
        f"核心池合计成交 **{total_turnover_yi:.2f} 亿元** ｜ {main_summary_md}\n"
        f"盘中告警：强共振/强信号 **{strong_cnt}** 次 ｜ 单只异动 **{warn_cnt}** 次"
    )

    # 按成交额降序展示核心宽基
    sorted_q = sorted(quotes, key=lambda x: x.amount, reverse=True)
    lines = ["**核心宽基全天量价一览（按成交额排序）：**"]
    for q in sorted_q:
        amt_yi = q.amount / 1e8
        if q.main_net_inflow is None:
            main_item_md = "主力 **不可用**"
        elif q.main_flow_status == "stale":
            main_item_md = f"主力 **{q.main_net_inflow / 1e8:+.2f}亿**(已过期)"
        else:
            main_item_md = f"主力 **{q.main_net_inflow / 1e8:+.2f}亿**"
        emoji = "🔴" if q.pct_chg > 0 else ("🟢" if q.pct_chg < 0 else "⚪")
        lines.append(
            f"{emoji} **{q.name}**(`{q.code}`)：{q.pct_chg:+.2f}% ｜ "
            f"成交 **{amt_yi:.2f}亿** ｜ {main_item_md} ｜ 溢价 {q.rel_premium_pct:+.2f}%"
        )

    sections = ["\n".join(lines)]

    if alerts:
        al_lines = ["**今日盘中异动回放（最近 8 条）：**"]
        for a in alerts[:8]:
            t_str = a["ts"][11:16]
            al_lines.append(f"- `{t_str}` [{a['level']}] {a['title']}")
        sections.append("\n".join(al_lines))
    else:
        sections.append("**今日盘中异动回放：** 全天未触发显著放量/共振异常，盘面相对平稳。")

    if degraded_items:
        deg_lines = ["**系统健康附注（当前非致命降级状态）：**"]
        for item in degraded_items:
            deg_lines.append(f"- ⚠️ **{item['label']}**：{item['detail']}")
        sections.append("\n".join(deg_lines))

    return FeishuNotifier.build_summary_card(
        title=f"📊 15:10 收盘量价快报（{trade_date}）",
        template="blue",
        headline_md=headline,
        sections=sections,
        footer="ETF Sentinel · 交易所官方份额将在次日 08:45 盘前实锤卡片中核对确认",
    )


def build_preopen_share_report_card(
    db: Database,
    target_date: str | None = None,
    last_share_sync: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    """08:45 盘前交易所官方份额实锤报告（沪市锚定报告日，深市未更新或跨日缺口显式隔离标注）"""
    trade_date = target_date or db.get_anchor_share_date() or latest_completed_trading_day()
    enabled_wl = [w for w in db.get_watchlist() if w.get("enabled", True)]
    enabled_codes = {w["code"] for w in enabled_wl}
    raw_rows = db.get_shares_for_date(trade_date)
    rows = (
        [r for r in raw_rows if r["code"] in enabled_codes]
        if enabled_codes
        else raw_rows
    )
    alerts = db.get_alerts(limit=50, trade_date=trade_date)
    present_codes = {r["code"] for r in rows}
    missing_items = [w for w in enabled_wl if w["code"] not in present_codes]

    ok_rows = [r for r in rows if r.get("est_net_flow_yi") is not None]
    non_ok_rows = [r for r in rows if r.get("est_net_flow_yi") is None]

    total_net_yi = round(sum(float(r["est_net_flow_yi"]) for r in ok_rows), 2)
    total_turnover_yi = round(sum(float(r.get("turnover_yi") or 0.0) for r in rows), 2)

    # 分组汇总（仅计入有效连续核算的标的）
    by_group: dict[str, float] = {}
    for r in ok_rows:
        grp = r["index_group"]
        by_group[grp] = round(by_group.get(grp, 0.0) + float(r["est_net_flow_yi"]), 2)

    if not ok_rows:
        verdict = "⏳ **有效单日净申赎待补齐前值或收盘价，暂不做多空定性**"
        template = "indigo"
    elif total_net_yi >= 30:
        verdict = "🔴 **显著净申购（疑似国家队/大资金护盘吸筹）**"
        template = "red"
    elif total_net_yi <= -30:
        verdict = "🟢 **显著净赎回（疑似大资金高位派发/降温）**"
        template = "green"
    elif total_net_yi > 5:
        verdict = "📈 **温和净申购**"
        template = "indigo"
    elif total_net_yi < -5:
        verdict = "📉 **温和净赎回**"
        template = "turquoise"
    else:
        verdict = "⚖️ **份额整体平稳，无明显大额申赎**"
        template = "indigo"

    group_str = " ｜ ".join(f"{k}: **{v:+.1f}亿**" for k, v in sorted(by_group.items()))
    net_summary_str = f"**{total_net_yi:+.2f} 亿元**" if ok_rows else "**暂无有效单日差值**"
    coverage_note = ""
    if missing_items or non_ok_rows:
        coverage_note = (
            f"\n⚠️ 覆盖提示：有效核算 **{len(ok_rows)}** 只"
            f" ｜ 未更新/缺口/首日 **{len(missing_items) + len(non_ok_rows)}** 只（未计入合计）"
        )
    szse_dropped = format_szse_dropped_detail(last_share_sync)
    if szse_dropped:
        coverage_note += f"\n⚠️ 深市快照防护：本次深交所数据因日期校验未通过已丢弃（{szse_dropped}）"

    headline = (
        f"📅 核对交易日：`{trade_date}`（统计时间 `{now_cn().strftime('%m-%d %H:%M')}`）\n"
        f"定性结论：{verdict}\n"
        f"核心池合计估算净申赎：{net_summary_str}（当日已披露总成交 {total_turnover_yi:.2f} 亿元）\n"
        f"分指数流向：{group_str or '暂无有效数据'}"
        f"{coverage_note}"
    )

    detail_lines = ["**各宽基官方份额变动明细（沪深交易所披露）：**"]
    for r in sorted(ok_rows, key=lambda x: abs(float(x["est_net_flow_yi"])), reverse=True):
        delta_wan = float(r.get("share_change_wan") or 0.0)
        net_yi = float(r["est_net_flow_yi"])
        mark = "🔴" if net_yi > 1 else ("🟢" if net_yi < -1 else "⚪")
        detail_lines.append(
            f"{mark} **{r['name']}**(`{r['code']}`)：净流 **{net_yi:+.2f}亿** "
            f"（份额 {delta_wan:+.0f}万份，总份额 {float(r['total_shares_wan'])/10000:.2f}亿份）"
        )

    status_labels = {
        "gap": "跨日缺口（中间漏同步，未计入单日合计）",
        "first": "首日基准（无前一日份额对比）",
        "no_price": "待补收盘价（未计入合计）",
    }
    for r in non_ok_rows:
        st_label = status_labels.get(str(r.get("delta_status")), "未计入合计")
        detail_lines.append(
            f"⚪ **{r['name']}**(`{r['code']}`)：**{st_label}** "
            f"（总份额 {float(r['total_shares_wan'])/10000:.2f}亿份）"
        )

    sz_latest = db.get_latest_share_date("SZ")
    for w in missing_items:
        if w.get("exchange") == "SZ":
            detail_lines.append(
                f"⚪ **{w['name']}**(`{w['code']}`)：**深市未更新/缺失**"
                f"（最新披露至 `{sz_latest or '暂无'}`，未计入合计）"
            )
        else:
            detail_lines.append(
                f"⚪ **{w['name']}**(`{w['code']}`)：**当日未披露/缺失**（未计入合计）"
            )

    sections = ["\n".join(detail_lines)]

    strong_alerts = [a for a in alerts if a["level"] == "STRONG"]
    if strong_alerts:
        corr = [f"**与 {trade_date} 盘中强信号交叉印证（共 {len(strong_alerts)} 条）：**"]
        for a in strong_alerts[:5]:
            corr.append(f"- `{a['ts'][11:16]}` {a['title']}")
        sections.append("\n".join(corr))

    card = FeishuNotifier.build_summary_card(
        title=f"🏦 08:45 盘前官方份额实锤（{trade_date}）",
        template=template,
        headline_md=headline,
        sections=sections,
        footer="数据来源：上交所 / 深交所官方 ETF 规模披露 × 收盘价估算（单位：亿元）",
    )
    return card, trade_date


def build_shares_history_payload(
    db: Database,
    watchlist: list[WatchlistItem],
    last_sync: dict[str, Any],
    days: int = 35,
) -> dict[str, Any]:
    """构建官方份额复盘页按日聚合、跨日/缺价桥接累计曲线与沪市锚定最新披露明细"""
    enabled_wl = [w for w in watchlist if w.enabled]
    enabled_codes = {w.code for w in enabled_wl}
    raw_rows = db.get_daily_shares_history(days=days)
    records = [
        DailyShareRecord(**r)
        for r in raw_rows
        if not enabled_codes or r["code"] in enabled_codes
    ]

    anchor_date = db.get_anchor_share_date()
    sse_latest_date = db.get_latest_share_date("SH")
    szse_latest_date = db.get_latest_share_date("SZ")
    hs300 = db.get_benchmark_history("000300", days=days + 10)
    hs300_map = {b["trade_date"]: b for b in hs300}

    by_date: dict[str, dict[str, Any]] = {}
    day_cum_delta: dict[str, float] = {}
    last_accounted_shares: dict[str, float] = {}
    has_unaccounted_gap: dict[str, bool] = {}

    for rec in records:
        d = rec.trade_date
        code = rec.code
        item = by_date.setdefault(
            d,
            {
                "trade_date": d,
                "total_net_flow_yi": 0.0,
                "total_turnover_yi": 0.0,
                "valid_count": 0,
                "gap_count": 0,
                "groups": {},
                "hs300_close": (hs300_map.get(d) or {}).get("close_price"),
                "hs300_pct": (hs300_map.get(d) or {}).get("pct_chg"),
            },
        )
        item["total_turnover_yi"] = round(item["total_turnover_yi"] + rec.turnover_yi, 2)
        cur_shares = rec.total_shares_wan
        close_p = rec.close_price

        if rec.est_net_flow_yi is not None:
            net = rec.est_net_flow_yi
            grp = rec.index_group
            item["total_net_flow_yi"] = round(item["total_net_flow_yi"] + net, 2)
            item["valid_count"] += 1
            item["groups"][grp] = round(item["groups"].get(grp, 0.0) + net, 2)

            if has_unaccounted_gap.get(code) and code in last_accounted_shares and cur_shares > 0:
                bridged = estimate_net_flow_yi(cur_shares - last_accounted_shares[code], close_p)
                if bridged is not None:
                    day_cum_delta[d] = round(day_cum_delta.get(d, 0.0) + bridged, 2)
            else:
                day_cum_delta[d] = round(day_cum_delta.get(d, 0.0) + net, 2)

            if cur_shares > 0:
                last_accounted_shares[code] = cur_shares
            has_unaccounted_gap[code] = False
        else:
            if rec.delta_status == "gap":
                item["gap_count"] += 1
            if code in last_accounted_shares and cur_shares > 0 and close_p > 0:
                bridged = estimate_net_flow_yi(cur_shares - last_accounted_shares[code], close_p)
                if bridged is not None:
                    day_cum_delta[d] = round(day_cum_delta.get(d, 0.0) + bridged, 2)
                    last_accounted_shares[code] = cur_shares
                    has_unaccounted_gap[code] = False
            elif code not in last_accounted_shares and cur_shares > 0:
                last_accounted_shares[code] = cur_shares
                has_unaccounted_gap[code] = False
            elif cur_shares > 0:
                # 出现缺价（close_price <= 0），保留上一次已核算份额起点待后续有效收盘价桥接
                has_unaccounted_gap[code] = True

    daily: list[dict[str, Any]] = []
    cum = 0.0
    for k in sorted(by_date.keys()):
        d_item = by_date[k]
        if d_item["valid_count"] == 0:
            d_item["total_net_flow_yi"] = None
        cum = round(cum + day_cum_delta.get(k, 0.0), 2)
        d_item["cumulative_flow_yi"] = cum
        daily.append(d_item)

    if anchor_date and anchor_date in by_date:
        latest_date: str | None = anchor_date
    else:
        latest_date = daily[-1]["trade_date"] if daily else None

    latest_rows = (
        [rec.model_dump() for rec in records if rec.trade_date == latest_date]
        if latest_date
        else []
    )
    present_latest = {r["code"] for r in latest_rows}
    missing_latest_items = (
        [
            {
                "code": w.code,
                "name": w.name,
                "exchange": w.exchange,
                "index_group": w.index_group,
            }
            for w in enabled_wl
            if w.code not in present_latest
        ]
        if latest_date
        else []
    )

    return {
        "latest_date": latest_date,
        "sse_latest_date": sse_latest_date,
        "szse_latest_date": szse_latest_date,
        "daily": daily,
        "latest_breakdown": latest_rows,
        "missing_latest_items": missing_latest_items,
        "last_sync": last_sync,
    }


def attach_official_day_flows_to_alerts(
    db: Database,
    alerts: list[dict[str, Any]],
    watchlist: list[WatchlistItem],
) -> list[dict[str, Any]]:
    enabled_codes = {w.code for w in watchlist if w.enabled}
    share_cache: dict[str, dict[str, Any]] = {}
    for a in alerts:
        td = a["trade_date"]
        if td not in share_cache:
            s_rows = [
                r
                for r in db.get_shares_for_date(td)
                if not enabled_codes or r["code"] in enabled_codes
            ]
            ok_rows = [r for r in s_rows if r.get("est_net_flow_yi") is not None]
            if not ok_rows:
                share_cache[td] = {"flow": None, "partial": False}
            else:
                day_sum = round(sum(float(r["est_net_flow_yi"]) for r in ok_rows), 2)
                ok_codes = {r["code"] for r in ok_rows}
                share_cache[td] = {
                    "flow": day_sum,
                    "partial": bool(enabled_codes - ok_codes),
                }
        a["official_day_flow_yi"] = share_cache[td]["flow"]
        a["official_day_flow_partial"] = share_cache[td]["partial"]
    return alerts
