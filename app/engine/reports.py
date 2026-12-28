from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.calendar_cn import (
    ACTIVE_TRADING_MINUTE_LABELS,
    is_trading_day,
    latest_completed_trading_day,
    now_cn,
    previous_trading_day,
)
from app.db import Database
from app.engine.scoring import compute_flow_reconciliation
from app.models import DailyShareRecord, RealtimeQuote, WatchlistItem, estimate_net_flow_yi
from app.notifier.cards import (
    ASHARE_GREEN,
    ASHARE_GREY,
    ASHARE_RED,
    build_card_v2,
    build_dashboard_url,
    collapsible_panel_element,
    color_md,
    kpi_column_set,
    short_etf_label,
    signed_pct_md,
    signed_value_md,
    table_card_element,
    vchart_bar_card_element,
)


def format_szse_dropped_detail(last_share_sync: dict[str, Any] | None) -> str:
    """格式化深交所快照日期校验丢弃原因（结合机器码与原始日期字符串）"""
    if not last_share_sync:
        return ""
    reason = str(last_share_sync.get("szse_dropped_reason") or "").strip()
    if not reason:
        return ""
    raw_date = str(last_share_sync.get("szse_raw_date") or "").strip()
    if reason.startswith("after_latest_closed_trading_day:"):
        max_valid = reason.split(":", 1)[1].strip()
        head = f"未收盘或超前日期 {raw_date}" if raw_date else "未收盘或超前日期"
        if max_valid:
            return f"{head}，最近已收盘日 {max_valid}"
        return head
    reason_labels = {
        "non_trading_day": "非交易日",
        "future_or_unclosed_date": "未收盘或未来日期",
        "invalid_date_format": "日期格式异常",
        "invalid_calendar_date": "非法日历日期",
    }
    label = reason_labels.get(reason, reason)
    if raw_date and raw_date not in label:
        return f"{label} {raw_date}"
    return label


def is_expected_preclose_szse_rollover(
    last_share_sync: dict[str, Any] | None,
    szse_latest: str | None,
    now: datetime | None = None,
) -> bool:
    """
    判断深交所快照拦截是否属于交易日盘前/盘中正常提前翻日：
    深交所接口会在开盘前将 metadata.subname 翻为当日交易日（T 日），
    此时当日尚未收盘清算。若本地深市官方份额已同步至最近已收盘日（max_valid），
    且被拦截的原始日期恰好是紧接 max_valid 之后的当日交易日，则视为预期防护跳过，
    不应触发看板或盘前报告的异常告警。
    """
    if not last_share_sync or not szse_latest:
        return False
    reason = str(last_share_sync.get("szse_dropped_reason") or "").strip()
    if not reason.startswith("after_latest_closed_trading_day:"):
        return False
    max_valid = reason.split(":", 1)[1].strip()
    raw_date = str(last_share_sync.get("szse_raw_date") or "").strip()
    if not max_valid or not raw_date:
        return False
    try:
        parsed_raw = date.fromisoformat(raw_date)
    except ValueError:
        return False
    ref_now = now or now_cn()
    today_str = ref_now.date().strftime("%Y-%m-%d")
    return (
        raw_date == today_str
        and is_trading_day(parsed_raw)
        and previous_trading_day(parsed_raw) == max_valid
        and szse_latest >= max_valid
    )


def _is_intraday_est_row_partial(row: dict[str, Any]) -> bool:
    """结合落库标记与全天 241 分钟覆盖度判定盘中估流是否存在缺口（防止盘中崩溃未跑收盘任务时漏报缺口）"""
    if bool(row.get("partial")):
        return True
    first_hhmm = str(row.get("first_hhmm") or "")
    if first_hhmm and first_hhmm != "09:30":
        return True
    total_minutes = int(row.get("total_minutes") or 0)
    if (len(ACTIVE_TRADING_MINUTE_LABELS) - total_minutes) >= 5:
        return True
    return False


def _summarize_intraday_est_rows(
    rows: list[dict[str, Any]],
    enabled_codes: set[str],
    official_yi: float | None,
) -> tuple[float | None, float | None, bool | None, bool]:
    filtered = [r for r in rows if not enabled_codes or r["code"] in enabled_codes]
    if not filtered:
        return None, None, None, False
    est_sum = round(
        sum(float(r.get("est_intraday_net_flow_yi") or 0.0) for r in filtered), 2
    )
    partial = any(_is_intraday_est_row_partial(r) for r in filtered)
    diff_yi, dir_match = compute_flow_reconciliation(est_sum, official_yi)
    return est_sum, diff_yi, dir_match, partial


def build_close_report_card(
    db: Database,
    quotes: list[RealtimeQuote],
    benchmarks: dict[str, dict[str, Any]],
    trade_date: str | None = None,
    degraded_items: list[dict[str, Any]] | None = None,
    est_flow_partial: bool = False,
) -> dict[str, Any]:
    """15:10 收盘量价异动快报（Card JSON 2.0：KPI + 估算净流 + VChart 柱图 + 原生对齐表格 + 折叠回放/健康附注）"""
    trade_date = trade_date or latest_completed_trading_day()
    resolved_url = db.get_feishu_config().get("web_base_url", "")
    alerts = db.get_alerts(limit=50, trade_date=trade_date)
    strong_cnt = sum(1 for a in alerts if a["level"] == "STRONG")
    warn_cnt = sum(1 for a in alerts if a["level"] == "WARN")

    total_turnover_yi = round(sum(q.amount for q in quotes) / 1e8, 2)
    total_est_flow_yi = round(sum(float(q.est_intraday_net_flow_yi or 0.0) for q in quotes), 2)

    hs300 = benchmarks.get("HS300", {})
    sse = benchmarks.get("SSE", {})
    sse_pct = float(sse.get("pct_chg") or 0.0)
    hs300_pct = float(hs300.get("pct_chg") or 0.0)
    idx_kpi_md = f"{signed_pct_md(sse_pct)} / {signed_pct_md(hs300_pct)}"

    est_flow_kpi_md = signed_value_md(total_est_flow_yi, " 亿")
    if est_flow_partial:
        est_flow_kpi_md += " <font color='grey'>(缺口)</font>"

    kpis = [
        ("上证 / 沪深300", idx_kpi_md),
        ("全池合计成交", f"**{total_turnover_yi:.2f} 亿元**"),
        ("全池估算净流(估)", est_flow_kpi_md),
        ("盘中异动(强/单)", f"**{strong_cnt} / {warn_cnt}**"),
    ]
    elements: list[dict[str, Any]] = [kpi_column_set(kpis)]

    # 按成交额降序排列核心宽基
    sorted_q = sorted(quotes, key=lambda x: x.amount, reverse=True)
    if sorted_q:
        bar_rows = [
            {
                "etf": short_etf_label(q.name, q.code),
                "pct": round(float(q.pct_chg), 2),
                "dir": "涨" if q.pct_chg > 0 else ("跌" if q.pct_chg < 0 else "平"),
            }
            for q in sorted_q[:12]
        ]
        chart_el = vchart_bar_card_element(
            "核心宽基全天涨跌幅对比 (%)",
            bar_rows,
            x_field="etf",
            y_field="pct",
            series_field="dir",
            color_domain=["涨", "跌", "平"],
            color_range=[ASHARE_RED, ASHARE_GREEN, ASHARE_GREY],
        )
        if chart_el is not None:
            elements.append(chart_el)

        table_cols = [
            {"name": "etf", "display_name": "标的", "data_type": "text", "width": "auto"},
            {"name": "pct", "display_name": "涨跌幅", "data_type": "lark_md", "width": "auto"},
            {"name": "turnover", "display_name": "成交额(亿)", "data_type": "text", "width": "auto"},
            {"name": "prem", "display_name": "IOPV折溢价", "data_type": "lark_md", "width": "auto"},
            {"name": "est_flow", "display_name": "估算净流(估)", "data_type": "lark_md", "width": "auto"},
        ]
        table_rows = []
        for q in sorted_q:
            table_rows.append(
                {
                    "etf": f"{q.name} ({q.code})",
                    "pct": signed_pct_md(q.pct_chg, bold=False),
                    "turnover": f"{q.amount / 1e8:.2f}",
                    "prem": signed_pct_md(q.effective_premium_pct, bold=False),
                    "est_flow": signed_value_md(
                        float(q.est_intraday_net_flow_yi or 0.0), "亿", bold=False
                    ),
                }
            )
        elements.append(table_card_element(table_cols, table_rows, page_size=min(10, max(5, len(table_rows)))))

    # 默认收起：今日盘中异动回放（最近 8 条）
    if alerts:
        al_lines = [f"- `{a['ts'][11:16]}` [{a['level']}] {a['title']}" for a in alerts[:8]]
        replay_md = "\n".join(al_lines)
        replay_title = f"今日盘中异动回放（最近 {min(8, len(alerts))} / 共 {len(alerts)} 条）"
    else:
        replay_md = "全天未触发显著放量/共振异常，盘面相对平稳。"
        replay_title = "今日盘中异动回放（0 条）"
    elements.append(
        collapsible_panel_element(
            replay_title,
            [{"tag": "markdown", "content": replay_md}],
            expanded=False,
        )
    )

    # 非空时展示默认收起的系统健康附注
    if degraded_items:
        deg_lines = [f"- ⚠️ **{item['label']}**：{item['detail']}" for item in degraded_items]
        elements.append(
            collapsible_panel_element(
                f"系统健康附注（{len(degraded_items)} 项非致命降级状态）",
                [{"tag": "markdown", "content": "\n".join(deg_lines)}],
                expanded=False,
            )
        )

    subtitle = (
        f"交易日 {trade_date} · 上证 {float(sse.get('price') or 0.0):.2f} · "
        f"沪深300 {float(hs300.get('price') or 0.0):.2f}"
    )
    tags = [
        ("收盘快报", "blue"),
        (f"强信号 {strong_cnt}", "red" if strong_cnt > 0 else "neutral"),
    ]
    return build_card_v2(
        title=f"📊 15:10 收盘量价快报（{trade_date}）",
        subtitle=subtitle,
        template="blue",
        tags=tags,
        elements=elements,
        button_label="打开实时看盘看板",
        button_url=build_dashboard_url(resolved_url, "/"),
        footer="ETF Sentinel · 估算净流为盘中主动流+IOPV修正估算口径，交易所官方份额将在次日 08:45 实锤确认",
    )


def build_preopen_share_report_card(
    db: Database,
    target_date: str | None = None,
    last_share_sync: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, Any], str]:
    """08:45 盘前交易所官方份额实锤报告（Card JSON 2.0：沪市锚定、异常隔离、红绿净申赎柱图与对齐表格）"""
    ref_now = now or now_cn()
    trade_date = target_date or db.get_anchor_share_date() or latest_completed_trading_day(ref_now)
    resolved_url = db.get_feishu_config().get("web_base_url", "")
    enabled_wl = [w for w in db.get_watchlist() if w.get("enabled", True)]
    enabled_codes = {w["code"] for w in enabled_wl}
    raw_rows = db.get_shares_for_date(trade_date)
    rows = [r for r in raw_rows if r["code"] in enabled_codes] if enabled_codes else raw_rows
    alerts = db.get_alerts(limit=50, trade_date=trade_date)
    present_codes = {r["code"] for r in rows}
    missing_items = [w for w in enabled_wl if w["code"] not in present_codes]

    ok_rows = [r for r in rows if r.get("est_net_flow_yi") is not None]
    non_ok_rows = [r for r in rows if r.get("est_net_flow_yi") is None]

    total_net_yi = round(sum(float(r["est_net_flow_yi"]) for r in ok_rows), 2)
    total_turnover_yi = round(sum(float(r.get("turnover_yi") or 0.0) for r in rows), 2)

    by_group: dict[str, float] = {}
    for r in ok_rows:
        grp = r["index_group"]
        by_group[grp] = round(by_group.get(grp, 0.0) + float(r["est_net_flow_yi"]), 2)

    if not ok_rows:
        verdict_short = "待补齐核算"
        verdict_md = f"**{color_md('待补齐核算', 'grey')}**"
        template = "indigo"
    elif total_net_yi >= 30:
        verdict_short = "显著净申购"
        verdict_md = f"**{color_md('显著净申购', 'red')}**"
        template = "red"
    elif total_net_yi <= -30:
        verdict_short = "显著净赎回"
        verdict_md = f"**{color_md('显著净赎回', 'green')}**"
        template = "green"
    elif total_net_yi > 5:
        verdict_short = "温和净申购"
        verdict_md = f"**{color_md('温和净申购', 'red')}**"
        template = "indigo"
    elif total_net_yi < -5:
        verdict_short = "温和净赎回"
        verdict_md = f"**{color_md('温和净赎回', 'green')}**"
        template = "turquoise"
    else:
        verdict_short = "份额整体平稳"
        verdict_md = f"**{color_md('份额整体平稳', 'grey')}**"
        template = "indigo"

    net_kpi_md = signed_value_md(total_net_yi, " 亿元") if ok_rows else f"**{color_md('暂无有效差值', 'grey')}**"
    total_pool_cnt = len(enabled_wl) or len(rows)
    kpis = [
        ("定性结论", verdict_md),
        ("核心池有效净申赎", net_kpi_md),
        ("已披露总成交", f"**{total_turnover_yi:.2f} 亿元**"),
        ("有效核算覆盖", f"**{len(ok_rows)} / {total_pool_cnt} 只**"),
    ]
    elements: list[dict[str, Any]] = [kpi_column_set(kpis)]

    # 覆盖提示与深市快照日期校验防护说明
    notice_lines: list[str] = []
    if missing_items or non_ok_rows:
        notice_lines.append(
            f"⚠️ 覆盖提示：有效核算 **{len(ok_rows)}** 只 ｜ "
            f"未更新/缺口/首日 **{len(missing_items) + len(non_ok_rows)}** 只（未计入合计）"
        )
    szse_latest = db.get_latest_share_date("SZ")
    szse_dropped = (
        ""
        if is_expected_preclose_szse_rollover(last_share_sync, szse_latest, now=ref_now)
        else format_szse_dropped_detail(last_share_sync)
    )
    if szse_dropped:
        notice_lines.append(
            f"⚠️ 深市快照防护：本次深交所数据因日期校验未通过已丢弃（{szse_dropped}）"
        )
    if notice_lines:
        elements.append({"tag": "markdown", "content": "\n".join(notice_lines)})

    # 昨日盘中估算净流 vs 交易所官方实锤偏差对照（无估算历史日优雅省略）
    intraday_est_yi, diff_yi, dir_match, est_partial = _summarize_intraday_est_rows(
        db.get_intraday_flow_estimates_by_date(trade_date),
        enabled_codes,
        total_net_yi if ok_rows else None,
    )
    if intraday_est_yi is not None and ok_rows:
        match_text = (
            color_md("**方向一致**", "red" if total_net_yi >= 0 else "green")
            if dir_match
            else color_md("**方向偏离**", "orange")
        )
        partial_note = "（盘中估流存在缺口）" if est_partial else ""
        reconcile_md = (
            f"**📐 昨日盘中估算 vs 官方实锤对照**{partial_note}\n"
            f"盘中估算（估）：{signed_value_md(intraday_est_yi, ' 亿元')} ｜ "
            f"官方实锤：{signed_value_md(total_net_yi, ' 亿元')} ｜ "
            f"差值（官方-估算）：{signed_value_md(float(diff_yi or 0.0), ' 亿元')} ｜ "
            f"{match_text}"
        )
        elements.append({"tag": "markdown", "content": reconcile_md})

    # 原生 VChart 红绿净申赎柱状图（仅存在有效单日净申赎时渲染）
    if ok_rows:
        if len(by_group) >= 2:
            bar_rows = [
                {
                    "label": grp,
                    "net_yi": val,
                    "dir": "净申购" if val >= 0 else "净赎回",
                }
                for grp, val in sorted(by_group.items(), key=lambda kv: abs(kv[1]), reverse=True)
            ]
            bar_title = "分指数官方净申赎金额 (亿元)"
        else:
            bar_rows = [
                {
                    "label": short_etf_label(str(r["name"]), str(r["code"])),
                    "net_yi": round(float(r["est_net_flow_yi"]), 2),
                    "dir": "净申购" if float(r["est_net_flow_yi"]) >= 0 else "净赎回",
                }
                for r in sorted(ok_rows, key=lambda x: abs(float(x["est_net_flow_yi"])), reverse=True)[:12]
            ]
            bar_title = "核心宽基官方净申赎金额 (亿元)"

        chart_el = vchart_bar_card_element(
            bar_title,
            bar_rows,
            x_field="label",
            y_field="net_yi",
            series_field="dir",
            color_domain=["净申购", "净赎回"],
            color_range=[ASHARE_RED, ASHARE_GREEN],
        )
        if chart_el is not None:
            elements.append(chart_el)

    # 原生对齐表格：有效核算 + 异常隔离（跨日缺口 / 首日基准 / 待补收盘价 / 深市未更新）
    table_cols = [
        {"name": "etf", "display_name": "标的", "data_type": "text", "width": "auto"},
        {"name": "net_flow", "display_name": "估算净申赎", "data_type": "lark_md", "width": "auto"},
        {"name": "share_delta", "display_name": "份额变动", "data_type": "text", "width": "auto"},
        {"name": "total_shares", "display_name": "总份额(亿份)", "data_type": "text", "width": "auto"},
        {"name": "status", "display_name": "状态说明", "data_type": "text", "width": "auto"},
    ]
    table_rows: list[dict[str, str]] = []
    for r in sorted(ok_rows, key=lambda x: abs(float(x["est_net_flow_yi"])), reverse=True):
        delta_wan = float(r.get("share_change_wan") or 0.0)
        net_yi = float(r["est_net_flow_yi"])
        table_rows.append(
            {
                "etf": f"{r['name']} ({r['code']})",
                "net_flow": signed_value_md(net_yi, "亿", bold=False),
                "share_delta": f"{delta_wan:+.0f}万份",
                "total_shares": f"{float(r['total_shares_wan']) / 10000:.2f}",
                "status": "正常核算",
            }
        )

    status_labels = {
        "gap": "跨日缺口（未计入合计）",
        "first": "首日基准（无前日对比）",
        "no_price": "待补收盘价（未计入合计）",
    }
    for r in non_ok_rows:
        st_label = status_labels.get(str(r.get("delta_status")), "未计入合计")
        table_rows.append(
            {
                "etf": f"{r['name']} ({r['code']})",
                "net_flow": color_md("--", "grey"),
                "share_delta": "--",
                "total_shares": f"{float(r['total_shares_wan']) / 10000:.2f}",
                "status": st_label,
            }
        )

    sz_latest = db.get_latest_share_date("SZ")
    for w in missing_items:
        st_label = (
            f"深市未更新/缺失（最新 {sz_latest or '暂无'}）"
            if w.get("exchange") == "SZ"
            else "当日未披露/缺失"
        )
        table_rows.append(
            {
                "etf": f"{w['name']} ({w['code']})",
                "net_flow": color_md("--", "grey"),
                "share_delta": "--",
                "total_shares": "--",
                "status": st_label,
            }
        )

    if table_rows:
        elements.append(
            table_card_element(table_cols, table_rows, page_size=min(10, max(5, len(table_rows))))
        )

    # 默认收起：前日盘中强信号交叉印证
    strong_alerts = [a for a in alerts if a["level"] == "STRONG"]
    if strong_alerts:
        corr_lines = [f"- `{a['ts'][11:16]}` {a['title']}" for a in strong_alerts[:5]]
        elements.append(
            collapsible_panel_element(
                f"与 {trade_date} 盘中强信号交叉印证（共 {len(strong_alerts)} 条）",
                [{"tag": "markdown", "content": "\n".join(corr_lines)}],
                expanded=False,
            )
        )

    card = build_card_v2(
        title=f"🏦 08:45 盘前官方份额实锤（{trade_date}）",
        subtitle=f"核对交易日 {trade_date} · 统计时间 {now_cn().strftime('%m-%d %H:%M')}",
        template=template,
        tags=[(verdict_short, template), (f"有效 {len(ok_rows)} 只", "neutral")],
        elements=elements,
        button_label="打开官方份额复盘页",
        button_url=build_dashboard_url(resolved_url, "/shares"),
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
    intraday_est_by_date = db.get_intraday_flow_estimates_history(days=days + 10)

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

        est_sum, diff_yi, dir_match, _ = _summarize_intraday_est_rows(
            intraday_est_by_date.get(k) or [],
            enabled_codes,
            d_item["total_net_flow_yi"],
        )
        d_item["intraday_est_flow_yi"] = est_sum
        d_item["flow_est_diff_yi"] = diff_yi
        d_item["flow_direction_match"] = dir_match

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
