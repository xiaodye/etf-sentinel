from __future__ import annotations

from typing import Any

from app.calendar_cn import latest_completed_trading_day, now_cn
from app.db import Database
from app.models import RealtimeQuote
from app.notifier.feishu import FeishuNotifier


def build_close_report_card(
    db: Database,
    quotes: list[RealtimeQuote],
    benchmarks: dict[str, dict[str, Any]],
    trade_date: str | None = None,
) -> dict[str, Any]:
    """15:10 收盘量价异动快报"""
    trade_date = trade_date or latest_completed_trading_day()
    alerts = db.get_alerts(limit=50, trade_date=trade_date)
    strong_cnt = sum(1 for a in alerts if a["level"] == "STRONG")
    warn_cnt = sum(1 for a in alerts if a["level"] == "WARN")

    total_turnover_yi = round(sum(q.amount for q in quotes) / 1e8, 2)
    total_main_yi = round(sum(q.main_net_inflow for q in quotes) / 1e8, 2)

    hs300 = benchmarks.get("HS300", {})
    sse = benchmarks.get("SSE", {})
    idx_line = (
        f"上证指数 **{sse.get('price', 0):.2f}** ({sse.get('pct_chg', 0):+.2f}%) ｜ "
        f"沪深300 **{hs300.get('price', 0):.2f}** ({hs300.get('pct_chg', 0):+.2f}%)"
    )

    headline = (
        f"📅 交易日：`{trade_date}`\n"
        f"{idx_line}\n"
        f"核心池合计成交 **{total_turnover_yi:.2f} 亿元** ｜ 估算主力净流 **{total_main_yi:+.2f} 亿元**\n"
        f"盘中告警：强共振/强信号 **{strong_cnt}** 次 ｜ 单只异动 **{warn_cnt}** 次"
    )

    # 按成交额降序展示核心宽基
    sorted_q = sorted(quotes, key=lambda x: x.amount, reverse=True)
    lines = ["**核心宽基全天量价一览（按成交额排序）：**"]
    for q in sorted_q:
        amt_yi = q.amount / 1e8
        main_yi = q.main_net_inflow / 1e8
        emoji = "🔴" if q.pct_chg > 0 else ("🟢" if q.pct_chg < 0 else "⚪")
        lines.append(
            f"{emoji} **{q.name}**(`{q.code}`)：{q.pct_chg:+.2f}% ｜ "
            f"成交 **{amt_yi:.2f}亿** ｜ 主力 **{main_yi:+.2f}亿** ｜ 溢价 {q.rel_premium_pct:+.2f}%"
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
) -> tuple[dict[str, Any], str]:
    """08:45 盘前交易所官方份额实锤报告（沪市锚定报告日，深市未更新或跨日缺口显式隔离标注）"""
    trade_date = target_date or db.get_anchor_share_date() or latest_completed_trading_day()
    rows = db.get_shares_for_date(trade_date)
    alerts = db.get_alerts(limit=50, trade_date=trade_date)
    enabled_wl = [w for w in db.get_watchlist() if w.get("enabled", True)]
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
