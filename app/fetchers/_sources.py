from __future__ import annotations

import time
from typing import Any, NamedTuple, TypedDict

EM_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
EM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
    "Connection": "close",
}

TENCENT_FQKLINE_URL = "https://ifzq.gtimg.cn/appstock/app/fqkline/get"
TENCENT_MKLINE_URL = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
TENCENT_MINUTE_URL = "https://ifzq.gtimg.cn/appstock/app/minute/query"
TENCENT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://gu.qq.com/",
}

# 东财 push2his 共享熔断冷却，避免 klines 与 history 各自重复等待超时
EM_COOLDOWN_SEC: float = 180.0
_em_kline_cooldown_until: float = 0.0


def is_eastmoney_kline_available(now_ts: float | None = None) -> bool:
    return (time.time() if now_ts is None else now_ts) >= _em_kline_cooldown_until


def trip_eastmoney_kline_cooldown(duration_sec: float = EM_COOLDOWN_SEC) -> None:
    global _em_kline_cooldown_until
    _em_kline_cooldown_until = time.time() + duration_sec


def reset_eastmoney_kline_cooldown() -> None:
    global _em_kline_cooldown_until
    _em_kline_cooldown_until = 0.0


class MinuteBarRow(NamedTuple):
    """兼容 SQLite executemany 与位置解包的 1 分钟分时条记录"""

    code: str
    trade_date: str
    hhmm: str
    open: float
    close: float
    high: float
    low: float
    volume: float
    amount: float


class KlineBar(TypedDict, total=False):
    time: str
    open: float
    close: float
    high: float
    low: float
    volume_lots: float
    amount_wan: float
    amount_yi: float
    pct_chg: float
    net_flow_yi: float | None
    ma5: float | None
    ma10: float | None
    ma20: float | None
    ma60: float | None


class DailyKlineRow(TypedDict):
    trade_date: str
    open: float
    close: float
    high: float
    low: float
    volume: float
    amount: float
    turnover_yi: float
    pct_chg: float


def format_tencent_time(raw: str) -> str:
    s = str(raw).strip()
    if len(s) == 12 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}"
    return s[:16]


def calc_pct_chg(close_p: float, open_p: float, prev_close: float | None) -> float:
    base = prev_close if (prev_close is not None and prev_close > 0) else open_p
    if base > 0:
        return round((close_p - base) / base * 100.0, 2)
    return 0.0


def parse_tencent_prec(stock_data: dict[str, Any]) -> float | None:
    raw = stock_data.get("prec")
    if raw is None:
        return None
    try:
        val = float(raw)
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def parse_tencent_kline_rows(rows: list[Any], prec: float | None = None) -> list[KlineBar]:
    """解析腾讯 fqkline / mkline 行：[time, open, close, high, low, volume_lots, ...]"""
    bars: list[KlineBar] = []
    prev_close = prec if (prec is not None and prec > 0) else None
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        try:
            open_p = float(row[1])
            close_p = float(row[2])
            high_p = float(row[3])
            low_p = float(row[4])
            vol_lots = float(row[5])
        except (TypeError, ValueError):
            continue
        typical_price = (high_p + low_p + close_p) / 3.0
        amt_yuan = vol_lots * 100.0 * typical_price
        bars.append(
            {
                "time": format_tencent_time(str(row[0])),
                "open": open_p,
                "close": close_p,
                "high": high_p,
                "low": low_p,
                "volume_lots": vol_lots,
                "amount_wan": round(amt_yuan / 10000.0, 1),
                "amount_yi": round(amt_yuan / 1e8, 2),
                "pct_chg": calc_pct_chg(close_p, open_p, prev_close),
                "net_flow_yi": None,
            }
        )
        prev_close = close_p
    return bars
