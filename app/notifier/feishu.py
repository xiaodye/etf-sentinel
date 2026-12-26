from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

import httpx

from app.db import Database
from app.fetchers._sources import managed_http_client
from app.models import AlertRecord

logger = logging.getLogger(__name__)

FEISHU_TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
FEISHU_MSG_URL = "https://open.feishu.cn/open-apis/im/v1/messages"


class FeishuNotifier:
    """
    飞书自建应用单聊推送器：
    - 使用 App ID + App Secret 自动获取并缓存 tenant_access_token（过期前 5 分钟自动刷新）
    - 通过 im/v1/messages?receive_id_type=open_id 直发彩色交互卡片（无需建群）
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

    def is_configured(self) -> bool:
        cfg = self.db.get_feishu_config()
        return bool(cfg["app_id"] and cfg["app_secret"] and cfg["receive_id"])

    async def _get_token(self, client: httpx.AsyncClient, app_id: str, app_secret: str) -> str:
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
    def build_alert_card(alert: AlertRecord) -> dict[str, Any]:
        # A 股颜色习惯：红=护盘买盘，绿=派发卖盘，橙=普通单只提示/分歧
        if alert.level == "HEALTH":
            template = "orange"
            badge = "⚠️ 系统健康"
        elif alert.level == "STRONG":
            if alert.direction == "BUY":
                template = "red"
                badge = "🔴 强信号·护盘扫货"
            elif alert.direction == "SELL":
                template = "green"
                badge = "🟢 强信号·派发降温"
            else:
                template = "orange"
                badge = "🟠 强信号·巨量分歧"
        else:
            template = "orange" if alert.direction != "SELL" else "turquoise"
            badge = (
                "📈 单只异动·偏买"
                if alert.direction == "BUY"
                else ("📉 单只异动·偏卖" if alert.direction == "SELL" else "⚡ 单只放量异动")
            )

        elements: list[dict[str, Any]] = [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": f"**{badge}**  |  `{alert.ts}`\n{alert.summary}",
                },
            }
        ]

        metrics = alert.metrics or {}
        if alert.category in ("GROUP_RESONANCE", "CROSS_RESONANCE", "FAST_RESONANCE") and metrics.get("items"):
            lines = ["**共振明细：**"]
            for it in metrics["items"]:
                lines.append(
                    f"- **{it['name']}**(`{it['code']}`)：量比 **{it['vol_ratio']}x** ｜ "
                    f"5m成交 **{it['amount_5m_wan']:.0f}万** ｜ 涨跌 **{it['pct_chg']:+.2f}%** ｜ "
                    f"相对指数 **{it['rel_premium_pct']:+.2f}%**"
                )
            elements.append({"tag": "hr"})
            elements.append({"tag": "div", "text": {"tag": "lark_md", "content": "\n".join(lines)}})
        elif alert.category in ("SINGLE", "FAST_SINGLE") and metrics:
            raw_flow_5m = metrics.get("flow_delta_5m_wan")
            flow_5m_md = f"{float(raw_flow_5m):+.0f}万" if raw_flow_5m is not None else "不可用"
            fields = [
                ("最新价 / 涨跌", f"{metrics.get('price', 0):.3f} ({metrics.get('pct_chg', 0):+.2f}%)"),
                ("相对基准溢价", f"{metrics.get('rel_premium_pct', 0):+.2f}%"),
                ("5分钟成交 / 量比", f"{metrics.get('amount_5m_wan', 0):.0f}万 / **{metrics.get('vol_ratio_5m', 0)}x**"),
                ("5分钟主力净流", flow_5m_md),
                ("当日累计成交", f"{metrics.get('total_amount_yi', 0):.2f} 亿"),
                ("五档托单/压单", f"买{metrics.get('bid5_amount_wan', 0):.0f}万 / 卖{metrics.get('ask5_amount_wan', 0):.0f}万"),
            ]
            elements.append({"tag": "hr"})
            elements.append(
                {
                    "tag": "div",
                    "fields": [
                        {
                            "is_short": True,
                            "text": {"tag": "lark_md", "content": f"**{k}**\n{v}"},
                        }
                        for k, v in fields
                    ],
                }
            )

        elements.append(
            {
                "tag": "note",
                "elements": [
                    {
                        "tag": "plain_text",
                        "content": "ETF Sentinel · 盘中信号仅供参考，次日 08:45 将以交易所官方份额实锤确认",
                    }
                ],
            }
        )

        return {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": alert.title},
                "template": template,
            },
            "elements": elements,
        }

    @staticmethod
    def build_summary_card(
        title: str,
        template: str,
        headline_md: str,
        sections: list[str],
        footer: str,
    ) -> dict[str, Any]:
        elements: list[dict[str, Any]] = [
            {"tag": "div", "text": {"tag": "lark_md", "content": headline_md}}
        ]
        for sec in sections:
            if not sec.strip():
                continue
            elements.append({"tag": "hr"})
            elements.append({"tag": "div", "text": {"tag": "lark_md", "content": sec}})
        elements.append(
            {"tag": "note", "elements": [{"tag": "plain_text", "content": footer}]}
        )
        return {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": template,
            },
            "elements": elements,
        }

    async def send_alert(self, alert: AlertRecord) -> tuple[bool, str]:
        card = self.build_alert_card(alert)
        return await self.send_card(card)

    async def send_test_card(self) -> tuple[bool, str]:
        card = self.build_summary_card(
            title="✅ ETF Sentinel 飞书单聊推送测试成功",
            template="blue",
            headline_md="恭喜！你的 **国家队宽基 ETF 监控系统** 已成功连通飞书自建应用单聊通道。",
            sections=[
                "**推送节奏说明：**\n"
                "- **盘中实时**：双向监控护盘扫货（红卡）与派发降温（绿卡），同指数多只共振直发强告警\n"
                "- **15:10 收盘快报**：全天宽基量能对比、主力资金流与盘中异动回放\n"
                "- **08:45 盘前实锤**：沪深交易所官方份额增减与真实净申赎金额确认"
            ],
            footer="ETF Sentinel · Mac Mini Docker",
        )
        return await self.send_card(card)
