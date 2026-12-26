from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Callable

import httpx

from app.db import Database
from app.engine.scoring import (
    action_pattern_label,
    attribution_label,
    attribution_tag_label,
)
from app.fetchers._sources import managed_http_client
from app.models import AlertRecord
from app.notifier.cards import (
    ASHARE_BLUE,
    ASHARE_GREEN,
    ASHARE_ORANGE,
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
    vchart_line_card_element,
)

logger = logging.getLogger(__name__)

FEISHU_TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
FEISHU_MSG_URL = "https://open.feishu.cn/open-apis/im/v1/messages"


def _direction_style(direction: str) -> tuple[str, str, str]:
    """返回 (card_template, tag_color, vchart_hex_color)"""
    if direction == "BUY":
        return "red", "red", ASHARE_RED
    if direction == "SELL":
        return "green", "green", ASHARE_GREEN
    return "orange", "orange", ASHARE_ORANGE


def _pick_short_pct(
    pct_30s: float, pct_60s: float, direction: str, fallback: float = 0.0
) -> float:
    """按告警方向优先选取同向短窗涨跌幅（避免 60s 触发但 30s 轻微回撤时展示反号读数）"""
    if direction == "BUY":
        if pct_30s > 0:
            return pct_30s
        if pct_60s > 0:
            return pct_60s
    elif direction == "SELL":
        if pct_30s < 0:
            return pct_30s
        if pct_60s < 0:
            return pct_60s
    if abs(pct_30s) > 0:
        return pct_30s
    if abs(pct_60s) > 0:
        return pct_60s
    return fallback


def _build_nt_header_tags(
    tag_color: str,
    action_pattern: Any,
    confidence_score: Any,
) -> tuple[list[tuple[str, str]], str]:
    pat_cn = action_pattern_label(str(action_pattern) if action_pattern else None)
    tags: list[tuple[str, str]] = [("🏦 国家队指纹", tag_color), (pat_cn, tag_color)]
    if confidence_score is not None:
        tags.append((f"置信度 {int(confidence_score)}/100", "blue"))
    return tags, pat_cn


def _build_evidence_element(evidence: list[str]) -> dict[str, Any] | None:
    if not evidence:
        return None
    ev_md = "**🎯 命中证据**\n" + "\n".join(f"- {item}" for item in evidence[:6])
    return {"tag": "markdown", "content": ev_md}


def _build_radar_header_tags(
    tag_color: str,
    attribution: Any,
    *,
    is_resonance: bool,
    is_strong: bool,
) -> list[tuple[str, str]]:
    attr_str = str(attribution) if attribution else "SENTIMENT_PULSE"
    attr_color = (
        "red"
        if attr_str == "NATIONAL_TEAM_LED"
        else ("blue" if attr_str == "FUTURES_LED" else "orange")
    )
    tags: list[tuple[str, str]] = [
        ("⚡ 极速行情雷达", tag_color),
        (attribution_tag_label(attr_str), attr_color),
    ]
    if is_resonance:
        tags.append(("多只共振", tag_color))
    elif is_strong:
        tags.append(("强脉冲", tag_color))
    return tags


def _build_futures_ref_element(futures_ref: Any) -> dict[str, Any] | None:
    if not isinstance(futures_ref, dict) or not futures_ref.get("symbol"):
        return None
    sym = str(futures_ref["symbol"])
    pct_60s = float(futures_ref.get("pct_60s") or 0.0)
    delta_basis = float(futures_ref.get("delta_basis_60s") or 0.0)
    basis_pct = futures_ref.get("basis_pct")
    basis_note = f" ｜ 当前基差 {float(basis_pct):+.2f}%" if basis_pct is not None else ""
    return {
        "tag": "markdown",
        "content": (
            f"**📈 对应期指参考（{sym}）**：60s 涨跌 {signed_pct_md(pct_60s)} ｜ "
            f"60s 基差变化 {signed_pct_md(delta_basis)}{basis_note}"
        ),
    }


def _format_ofi_md(ofi: Any) -> str:
    if ofi is None:
        return color_md("--", "grey")
    val = float(ofi)
    col = "red" if val > 0 else ("green" if val < 0 else "grey")
    return color_md(f"{val:+.2f}", col)


class FeishuNotifier:
    """
    飞书自建应用单聊推送器（Card JSON 2.0）：
    - 使用 App ID + App Secret 自动获取并缓存 tenant_access_token（过期前 5 分钟自动刷新）
    - 通过 im/v1/messages 直发飞书 Card JSON 2.0 交互卡片（原生 VChart + 原生表格 + 分栏 KPI + 折叠面板）
    - 零额外飞书应用权限（复用 im:message:send_as_bot），零后端画图耗时
    """

    def __init__(
        self,
        db: Database,
        transport: httpx.AsyncBaseTransport | None = None,
        client_getter: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self.db = db
        self._transport = transport
        self._client_getter = client_getter
        self._token: str = ""
        self._token_expires_at: float = 0.0
        self._token_app_id: str = ""
        self._token_lock = asyncio.Lock()

    def is_configured(self) -> bool:
        cfg = self.db.get_feishu_config()
        return bool(cfg["app_id"] and cfg["app_secret"] and cfg["receive_id"])

    def get_web_base_url(self) -> str:
        return self.db.get_feishu_config().get("web_base_url", "")

    async def _get_token(self, client: httpx.AsyncClient, app_id: str, app_secret: str) -> str:
        now = time.time()
        if self._token and self._token_app_id == app_id and now < self._token_expires_at - 300:
            return self._token
        async with self._token_lock:
            now = time.time()
            if self._token and self._token_app_id == app_id and now < self._token_expires_at - 300:
                return self._token
            resp = await client.post(
                FEISHU_TOKEN_URL,
                json={"app_id": app_id, "app_secret": app_secret},
                timeout=10.0,
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != 0:
                raise RuntimeError(f"获取 tenant_access_token 失败: {data.get('code')} {data.get('msg')}")
            self._token = data["tenant_access_token"]
            self._token_expires_at = now + int(data.get("expire", 7200))
            self._token_app_id = app_id
            return self._token

    async def send_card(self, card: dict[str, Any]) -> tuple[bool, str]:
        cfg = self.db.get_feishu_config()
        app_id = cfg["app_id"].strip()
        app_secret = cfg["app_secret"].strip()
        receive_id = cfg["receive_id"].strip()
        receive_id_type = (cfg.get("receive_id_type") or "open_id").strip()

        if not app_id or not app_secret or not receive_id:
            return False, "飞书凭证未配置完整（需要 App ID、App Secret 与 Receive Open ID）"

        try:
            shared_client = self._client_getter() if self._client_getter is not None else None
            async with managed_http_client(
                client=shared_client, transport=self._transport
            ) as client:
                token = await self._get_token(client, app_id, app_secret)
                resp = await client.post(
                    FEISHU_MSG_URL,
                    params={"receive_id_type": receive_id_type},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json; charset=utf-8",
                    },
                    json={
                        "receive_id": receive_id,
                        "msg_type": "interactive",
                        "content": json.dumps(card, ensure_ascii=False),
                    },
                    timeout=10.0,
                )
                data = resp.json()
                if resp.status_code != 200 or data.get("code") != 0:
                    err = f"Feishu API error ({resp.status_code}): code={data.get('code')} msg={data.get('msg')}"
                    logger.error(err)
                    return False, err
                return True, ""
        except Exception as e:
            logger.exception("Feishu card send failed")
            return False, str(e)

    @staticmethod
    def _build_health_card(alert: AlertRecord, web_base_url: str) -> dict[str, Any]:
        metrics = alert.metrics or {}
        recovered = bool(metrics.get("recovered")) or ("恢复" in alert.title)
        template = "green" if recovered else "orange"
        tag_label = "已恢复" if recovered else "系统健康"
        tag_color = "green" if recovered else "orange"
        elements: list[dict[str, Any]] = [
            {"tag": "markdown", "content": alert.summary},
        ]
        if metrics.get("degraded_code"):
            details = [f"- 状态项：`{metrics['degraded_code']}`"]
            if metrics.get("down_minutes"):
                details.append(f"- 持续时长：**{metrics['down_minutes']} 分钟**")
            elements.append(
                collapsible_panel_element(
                    "查看健康诊断信息",
                    [{"tag": "markdown", "content": "\n".join(details)}],
                )
            )
        return build_card_v2(
            title=alert.title,
            subtitle=f"系统监控 · {alert.ts}",
            template=template,
            tags=[(tag_label, tag_color)],
            elements=elements,
            footer="ETF Sentinel · 系统健康守护",
        )

    @staticmethod
    def _build_single_alert_card(alert: AlertRecord, web_base_url: str) -> dict[str, Any]:
        metrics = alert.metrics or {}
        template, tag_color, chart_hex = _direction_style(alert.direction)
        is_fast = alert.category == "FAST_SINGLE" or metrics.get("signal_track") == "fast"
        code = str(metrics.get("code") or (alert.codes[0] if alert.codes else ""))
        name = str(metrics.get("name") or code)
        price = float(metrics.get("price") or 0.0)
        pre_close = float(metrics.get("pre_close") or 0.0)
        pct_chg = float(metrics.get("pct_chg") or 0.0)
        pct_30s = float(metrics.get("pct_30s") or 0.0)
        pct_60s = float(metrics.get("pct_60s") or 0.0)
        pct_5m = float(metrics.get("pct_5m") or 0.0)
        rel_prem = float(metrics.get("rel_premium_pct") or 0.0)
        delta_prem_60s = float(metrics.get("delta_prem_60s") or 0.0)
        premium_source = str(metrics.get("premium_source") or "index_proxy")
        ofi_60s = metrics.get("ofi_60s")
        ofi_300s = metrics.get("ofi_300s")
        eff_ofi = ofi_60s if ofi_60s is not None else ofi_300s
        action_pattern = metrics.get("action_pattern")
        confidence_score = metrics.get("confidence_score")
        evidence: list[str] = list(metrics.get("evidence") or [])
        vr_30s = float(metrics.get("vol_ratio_30s") or 0.0)
        vr_1m = float(metrics.get("vol_ratio_1m") or 0.0)
        vr_5m = float(metrics.get("vol_ratio_5m") or 0.0)
        amt_30s = float(metrics.get("amount_30s_wan") or 0.0)
        amt_1m = float(metrics.get("amount_1m_wan") or 0.0)
        amt_5m = float(metrics.get("amount_5m_wan") or 0.0)
        total_yi = float(metrics.get("total_amount_yi") or 0.0)
        bid5 = float(metrics.get("bid5_amount_wan") or 0.0)
        ask5 = float(metrics.get("ask5_amount_wan") or 0.0)

        # 短窗涨跌指标：优先按触发窗（30s/60s），若均无则回落 5m
        trig_win = str(metrics.get("trigger_window") or ("30s" if abs(pct_30s) > 0 else "60s"))
        if trig_win == "30s" and abs(pct_30s) > 0:
            short_label, short_pct = "30秒涨跌", pct_30s
        elif abs(pct_60s) > 0:
            short_label, short_pct = "60秒涨跌", pct_60s
        else:
            short_label, short_pct = "5分钟涨跌", pct_5m

        short_vr = max(vr_30s, vr_1m) if (vr_30s > 0 or vr_1m > 0) else vr_5m
        vr_label = "短时量比" if (vr_30s > 0 or vr_1m > 0) else "5m量比"
        vr_md = f"**{short_vr:.2f}x**" if short_vr > 0 else "**无基线**"

        tags: list[tuple[str, str]] = []
        attribution = metrics.get("attribution")
        futures_ref = metrics.get("futures_ref")
        if is_fast:
            tags = _build_radar_header_tags(
                tag_color,
                attribution,
                is_resonance=False,
                is_strong=(alert.level == "STRONG"),
            )
            attr_cn = attribution_label(str(attribution) if attribution else None)
            kpis = [
                (short_label, signed_pct_md(short_pct)),
                ("当日涨跌", signed_pct_md(pct_chg)),
                (vr_label, vr_md),
                ("雷达归因", f"**{color_md(attr_cn, tag_color)}**"),
            ]
        else:
            tags, _ = _build_nt_header_tags(tag_color, action_pattern, confidence_score)
            prem_label = "真IOPV折溢价" if premium_source == "iopv" else "代理折溢价"
            prem_val_md = signed_pct_md(rel_prem)
            if delta_prem_60s != 0:
                prem_val_md += f" <font color='grey'>({delta_prem_60s:+.2f}%)</font>"
            nt_vr = max(vr_5m, vr_1m) if (vr_5m > 0 or vr_1m > 0) else short_vr
            nt_vr_md = f"**{nt_vr:.2f}x**" if nt_vr > 0 else "**无基线**"
            est_flow = metrics.get("est_intraday_net_flow_yi")
            fourth_kpi = (
                ("盘中估算净流(估)", signed_value_md(float(est_flow), " 亿"))
                if est_flow is not None
                else ("当日涨跌", signed_pct_md(pct_chg))
            )
            kpis = [
                (prem_label, prem_val_md),
                ("中位数量比", nt_vr_md),
                ("主动买卖 OFI", f"**{_format_ofi_md(eff_ofi)}**"),
                fourth_kpi,
            ]

        elements: list[dict[str, Any]] = [kpi_column_set(kpis)]

        if is_fast:
            fut_el = _build_futures_ref_element(futures_ref)
            if fut_el is not None:
                elements.append(fut_el)
        else:
            ev_el = _build_evidence_element(evidence)
            if ev_el is not None:
                elements.append(ev_el)

        chart_el = vchart_line_card_element(
            title=f"{name} 近 30 分钟分时走势（现价 {price:.3f}）",
            points=metrics.get("chart_points") or [],
            color=chart_hex,
            pre_close=pre_close,
        )
        if chart_el is not None:
            elements.append(chart_el)

        reason = str(metrics.get("trigger_reason") or alert.summary)
        detail_lines = [
            f"- **触发说明**：{reason}",
            f"- **短窗成交**：30s **{amt_30s:.0f} 万**（{vr_30s:.2f}x） ｜ 1m **{amt_1m:.0f} 万**（{vr_1m:.2f}x）",
            f"- **5分钟量价**：成交 **{amt_5m:.0f} 万**（量比 **{vr_5m:.2f}x**）",
            f"- **当日与盘口**：累计成交 **{total_yi:.2f} 亿** ｜ 五档委买 **{bid5:.0f} 万** / 委卖 **{ask5:.0f} 万**",
        ]
        elements.append(
            collapsible_panel_element(
                "展开盘口五档与 5 分钟量价明细",
                [{"tag": "markdown", "content": "\n".join(detail_lines)}],
                expanded=False,
            )
        )

        subtitle_parts = [p for p in [code, alert.index_group, alert.ts] if p]
        return build_card_v2(
            title=alert.title,
            subtitle=" · ".join(subtitle_parts),
            template=template,
            tags=tags,
            elements=elements,
            button_label="打开看板看分时/K线大图",
            button_url=build_dashboard_url(web_base_url, "/", {"code": code}) if code else "",
            footer="ETF Sentinel · 盘中信号仅供参考，次日 08:45 将以交易所官方份额实锤确认",
        )

    @staticmethod
    def _build_resonance_alert_card(alert: AlertRecord, web_base_url: str) -> dict[str, Any]:
        metrics = alert.metrics or {}
        template, tag_color, chart_hex = _direction_style(alert.direction)
        is_fast = alert.category == "FAST_RESONANCE" or metrics.get("signal_track") == "fast"
        items: list[dict[str, Any]] = list(metrics.get("items") or [])
        count = int(metrics.get("count") or len(items))
        avg_30s = float(metrics.get("avg_pct_30s") or 0.0)
        avg_60s = float(metrics.get("avg_pct_60s") or 0.0)
        avg_day = (
            round(sum(float(i.get("pct_chg") or 0.0) for i in items) / len(items), 2)
            if items
            else 0.0
        )
        avg_short = _pick_short_pct(avg_30s, avg_60s, alert.direction, fallback=avg_day)

        total_1m_yi = float(metrics.get("total_1m_yi") or 0.0)
        total_5m_yi = float(metrics.get("total_5m_yi") or 0.0)
        amt_label = "1m合计成交" if (is_fast and total_1m_yi > 0) else "5m合计成交"
        amt_val = total_1m_yi if (is_fast and total_1m_yi > 0) else total_5m_yi
        confidence_score = metrics.get("confidence_score")
        action_pattern = metrics.get("action_pattern")
        evidence: list[str] = list(metrics.get("evidence") or [])
        attribution = metrics.get("attribution")
        futures_ref = metrics.get("futures_ref")

        if is_fast:
            attr_cn = attribution_label(str(attribution) if attribution else None)
            tags = _build_radar_header_tags(
                tag_color, attribution, is_resonance=True, is_strong=True
            )
            kpis = [
                ("同步异动", f"**{count} 只**"),
                ("平均短时涨跌", signed_pct_md(avg_short)),
                (amt_label, f"**{amt_val:.2f} 亿**"),
                ("雷达归因", f"**{color_md(attr_cn, tag_color)}**"),
            ]
        else:
            tags, pat_cn = _build_nt_header_tags(tag_color, action_pattern, confidence_score)
            avg_prem = (
                round(sum(float(i.get("rel_premium_pct") or 0.0) for i in items) / len(items), 2)
                if items
                else 0.0
            )
            avg_delta_prem = (
                round(sum(float(i.get("delta_prem_60s") or 0.0) for i in items) / len(items), 2)
                if items
                else 0.0
            )
            prem_kpi_md = signed_pct_md(avg_prem)
            if avg_delta_prem != 0:
                prem_kpi_md += f" <font color='grey'>({avg_delta_prem:+.2f}%)</font>"
            valid_ofis = [float(i["ofi_60s"]) for i in items if i.get("ofi_60s") is not None]
            avg_ofi = round(sum(valid_ofis) / len(valid_ofis), 2) if valid_ofis else None
            max_vr = max(
                (float(i.get("vol_ratio") or i.get("vol_ratio_5m") or 0.0) for i in items),
                default=0.0,
            )
            est_flow_res = metrics.get("est_intraday_net_flow_yi")
            if est_flow_res is not None:
                fourth_res_kpi = (
                    "盘中估算净流(估)",
                    signed_value_md(float(est_flow_res), " 亿"),
                )
            else:
                fourth_res_kpi = (amt_label, f"**{amt_val:.2f} 亿**")
            kpis = [
                ("真IOPV折溢价", prem_kpi_md),
                ("最高中位量比", f"**{max_vr:.2f}x**" if max_vr > 0 else f"**{count} 只**"),
                ("平均主动 OFI", f"**{_format_ofi_md(avg_ofi)}**"),
                fourth_res_kpi,
            ]

        elements: list[dict[str, Any]] = [kpi_column_set(kpis)]

        if is_fast:
            fut_el = _build_futures_ref_element(futures_ref)
            if fut_el is not None:
                elements.append(fut_el)
        else:
            ev_el = _build_evidence_element(evidence)
            if ev_el is not None:
                elements.append(ev_el)

        # 原生 VChart 多标的对比柱状图（极速共振对比短窗涨跌%，放量共振对比量比倍数）
        if items:
            if is_fast:
                bar_rows = [
                    {
                        "etf": short_etf_label(str(it.get("name", "")), str(it.get("code", ""))),
                        "val": round(
                            _pick_short_pct(
                                float(it.get("pct_30s") or 0.0),
                                float(it.get("pct_60s") or 0.0),
                                alert.direction,
                                fallback=float(it.get("pct_chg") or 0.0),
                            ),
                            2,
                        ),
                    }
                    for it in items
                ]
                bar_title = "共振标的短窗涨跌幅对比 (%)"
            else:
                bar_rows = [
                    {
                        "etf": short_etf_label(str(it.get("name", "")), str(it.get("code", ""))),
                        "val": round(float(it.get("vol_ratio") or it.get("vol_ratio_5m") or 0.0), 2),
                    }
                    for it in items
                ]
                bar_title = "共振标的放量倍数对比 (x)"

            chart_el = vchart_bar_card_element(
                bar_title,
                bar_rows,
                x_field="etf",
                y_field="val",
                color=chart_hex,
            )
            if chart_el is not None:
                elements.append(chart_el)

            # 原生对齐表格
            table_cols = [
                {"name": "etf", "display_name": "标的", "data_type": "text", "width": "auto"},
                {"name": "short_pct", "display_name": "短窗涨跌", "data_type": "lark_md", "width": "auto"},
                {"name": "day_pct", "display_name": "当日涨跌", "data_type": "lark_md", "width": "auto"},
                {"name": "vol_ratio", "display_name": "量比", "data_type": "text", "width": "auto"},
                {"name": "amt", "display_name": "短时成交", "data_type": "text", "width": "auto"},
                {"name": "prem", "display_name": "IOPV折溢价", "data_type": "lark_md", "width": "auto"},
            ]
            if not is_fast:
                table_cols.extend(
                    [
                        {"name": "ofi", "display_name": "OFI", "data_type": "lark_md", "width": "auto"},
                        {"name": "score", "display_name": "置信度", "data_type": "text", "width": "auto"},
                        {"name": "pattern", "display_name": "形态", "data_type": "text", "width": "auto"},
                    ]
                )
            table_rows = []
            for it in items:
                p_short = _pick_short_pct(
                    float(it.get("pct_30s") or 0.0),
                    float(it.get("pct_60s") or 0.0),
                    alert.direction,
                    fallback=0.0,
                )
                vr = float(
                    max(
                        float(it.get("vol_ratio_30s") or 0.0),
                        float(it.get("vol_ratio_1m") or 0.0),
                        float(it.get("vol_ratio") or 0.0),
                    )
                )
                amt_w = (
                    float(it.get("amount_1m_wan") or 0.0)
                    if is_fast and float(it.get("amount_1m_wan") or 0.0) > 0
                    else float(it.get("amount_5m_wan") or 0.0)
                )
                row_data: dict[str, Any] = {
                    "etf": f"{it.get('name', '')} ({it.get('code', '')})",
                    "short_pct": signed_pct_md(p_short, bold=False) if p_short != 0 else "--",
                    "day_pct": signed_pct_md(float(it.get("pct_chg") or 0.0), bold=False),
                    "vol_ratio": f"{vr:.2f}x",
                    "amt": f"{amt_w:.0f}万",
                    "prem": signed_pct_md(float(it.get("rel_premium_pct") or 0.0), bold=False),
                }
                if not is_fast:
                    sc = it.get("confidence_score")
                    row_data["ofi"] = _format_ofi_md(it.get("ofi_60s"))
                    row_data["score"] = f"{int(sc)}分" if sc is not None else "--"
                    row_data["pattern"] = action_pattern_label(
                        str(it.get("action_pattern")) if it.get("action_pattern") else None
                    )
                table_rows.append(row_data)
            elements.append(table_card_element(table_cols, table_rows, page_size=max(5, len(table_rows))))

        is_same_group = bool(alert.index_group and alert.index_group != "ALL")
        btn_url = (
            build_dashboard_url(web_base_url, "/", {"group": alert.index_group})
            if is_same_group
            else build_dashboard_url(web_base_url, "/")
        )
        btn_label = (
            f"打开看板查看 {alert.index_group} 分组" if is_same_group else "打开实时看盘看板"
        )
        group_sub = f"{alert.index_group} 组" if is_same_group else "全池跨指数"
        return build_card_v2(
            title=alert.title,
            subtitle=f"{group_sub} · {alert.ts}",
            template=template,
            tags=tags,
            elements=elements,
            button_label=btn_label,
            button_url=btn_url,
            footer="ETF Sentinel · 盘中共振强信号，次日 08:45 将以交易所官方份额实锤确认",
        )

    @staticmethod
    def build_alert_card(alert: AlertRecord, web_base_url: str = "") -> dict[str, Any]:
        if alert.level == "HEALTH":
            return FeishuNotifier._build_health_card(alert, web_base_url)
        if alert.category in ("FAST_RESONANCE", "GROUP_RESONANCE", "CROSS_RESONANCE"):
            return FeishuNotifier._build_resonance_alert_card(alert, web_base_url)
        return FeishuNotifier._build_single_alert_card(alert, web_base_url)

    async def send_alert(self, alert: AlertRecord) -> tuple[bool, str]:
        card = self.build_alert_card(alert, web_base_url=self.get_web_base_url())
        return await self.send_card(card)

    async def send_test_card(self) -> tuple[bool, str]:
        web_base_url = self.get_web_base_url()
        sample_points = [
            {"time": "10:10", "price": 4.000},
            {"time": "10:15", "price": 4.002},
            {"time": "10:20", "price": 4.001},
            {"time": "10:25", "price": 4.004},
            {"time": "10:26:00", "price": 4.005},
            {"time": "10:26:15", "price": 4.014},
            {"time": "10:26:24", "price": 4.022},
        ]
        sample_table = table_card_element(
            columns=[
                {"name": "etf", "display_name": "示例宽基", "data_type": "text", "width": "auto"},
                {"name": "pct_30s", "display_name": "30s涨跌", "data_type": "lark_md", "width": "auto"},
                {"name": "vol_ratio", "display_name": "短时量比", "data_type": "text", "width": "auto"},
            ],
            rows=[
                {"etf": "沪深300ETF (510300)", "pct_30s": signed_pct_md(0.42, bold=False), "vol_ratio": "2.85x"},
                {"etf": "科创50ETF (588000)", "pct_30s": signed_pct_md(-0.58, bold=False), "vol_ratio": "2.40x"},
            ],
            page_size=5,
        )
        elements: list[dict[str, Any]] = [
            kpi_column_set(
                [
                    ("推送协议", f"**{color_md('Card JSON 2.0', 'blue')}**"),
                    ("轮询节奏", "**3 秒实时**"),
                    ("双轨检测", f"**{color_md('极速 + 放量共振', 'red')}**"),
                ]
            ),
            vchart_line_card_element(
                "Card 2.0 原生 VChart 分时急拉渲染示例",
                sample_points,
                color=ASHARE_BLUE,
                pre_close=4.000,
            ),
            sample_table,
            collapsible_panel_element(
                "展开查看推送节奏说明",
                [
                    {
                        "tag": "markdown",
                        "content": (
                            "- **盘中极速快信号**：30s/60s 直线急拉/急跌实时推送，按方向隔离冷却支持 V 型反转即时穿透\n"
                            "- **盘中放量共振**：同指数/跨指数多只同步爆量自动聚合为单张强信号卡\n"
                            "- **15:10 收盘快报**：全池量价柱图、对齐表格与盘中异动回放\n"
                            "- **08:45 盘前实锤**：沪深交易所官方份额净申赎红绿柱图与明细核对"
                        ),
                    }
                ],
                expanded=False,
            ),
        ]
        card = build_card_v2(
            title="✅ ETF Sentinel Card 2.0 推送测试成功",
            subtitle="验证 KPI 分栏 · 原生 VChart · 对齐表格 · 折叠面板",
            template="blue",
            tags=[("Card 2.0", "blue"), ("通道正常", "green")],
            elements=elements,
            button_label="打开 ETF Sentinel 实时看板",
            button_url=build_dashboard_url(web_base_url, "/"),
            footer="ETF Sentinel · Mac Mini Docker",
        )
        return await self.send_card(card)
