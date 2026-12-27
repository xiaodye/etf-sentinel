from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

try:
    import chinese_calendar
except Exception:
    chinese_calendar = None

SH_TZ = ZoneInfo("Asia/Shanghai")


def now_cn() -> datetime:
    return datetime.now(SH_TZ)


def is_trading_day(d: date | None = None) -> bool:
    """判断是否为 A 股交易日（排除周末与中国法定节假日；补班周末 A 股同样休市）"""
    if d is None:
        d = now_cn().date()
    if d.weekday() >= 5:
        return False
    if chinese_calendar is not None:
        try:
            # chinese_calendar.is_holiday 覆盖法定假日；注意补班日 weekday>=5 已被上面排除
            if chinese_calendar.is_holiday(d):
                return False
        except NotImplementedError:
            # 超出库内置年份时降级为工作日判断
            pass
    return True


def is_trading_time(dt: datetime | None = None) -> bool:
    """判断当前是否处于 A 股连续竞价/集合竞价盯盘窗口（09:25~11:31:59, 12:59~15:02）"""
    if dt is None:
        dt = now_cn()
    if not is_trading_day(dt.date()):
        return False
    t = dt.time()
    morning = time(9, 25) <= t <= time(11, 31, 59)
    afternoon = time(12, 59) <= t <= time(15, 2)
    return morning or afternoon


def is_continuous_trading_clock(dt: datetime) -> bool:
    """按日内时刻判断连续竞价窗口（09:30~11:30, 13:00~15:00），用于过滤盘前/午休/尾盘静态帧"""
    t = dt.time()
    return (time(9, 30) <= t <= time(11, 30)) or (time(13, 0) <= t <= time(15, 0))


def requires_positive_turnover(dt: datetime) -> bool:
    """09:35:00 至收盘收尾（15:02:00）期间要求有效行情同时具备 amount > 0，避开早盘集合竞价冷门标的零成交"""
    t = dt.time()
    return time(9, 35) <= t <= time(15, 2)


def is_continuous_trading(dt: datetime | None = None) -> bool:
    """严格连续竞价时段：09:30~11:30, 13:00~15:00"""
    if dt is None:
        dt = now_cn()
    if not is_trading_day(dt.date()):
        return False
    return is_continuous_trading_clock(dt)


def market_status_label(dt: datetime | None = None) -> str:
    if dt is None:
        dt = now_cn()
    if not is_trading_day(dt.date()):
        return "休市（非交易日）"
    t = dt.time()
    if t < time(9, 15):
        return "盘前等待"
    if time(9, 15) <= t < time(9, 30):
        return "早盘集合竞价"
    if time(9, 30) <= t <= time(11, 30):
        return "上午交易中"
    if time(11, 30) < t < time(13, 0):
        return "午间休市"
    if time(13, 0) <= t <= time(15, 0):
        return "下午交易中"
    return "已收盘"


def recent_trading_days(n: int = 30, end_date: date | None = None, include_end: bool = True) -> list[str]:
    """返回最近 n 个交易日列表（升序 YYYY-MM-DD）"""
    cur = end_date or now_cn().date()
    if not include_end:
        cur -= timedelta(days=1)
    days: list[str] = []
    guard = 0
    while len(days) < n and guard < n * 3 + 30:
        if is_trading_day(cur):
            days.append(cur.strftime("%Y-%m-%d"))
        cur -= timedelta(days=1)
        guard += 1
    days.reverse()
    return days


def previous_trading_day(d: date | None = None) -> str:
    cur = (d or now_cn().date()) - timedelta(days=1)
    for _ in range(30):
        if is_trading_day(cur):
            return cur.strftime("%Y-%m-%d")
        cur -= timedelta(days=1)
    return cur.strftime("%Y-%m-%d")


def latest_completed_trading_day(dt: datetime | None = None) -> str:
    """获取最近一个已开盘或已收盘的交易日（供分时图默认交易日定位）"""
    dt = dt or now_cn()
    if is_trading_day(dt.date()) and dt.time() >= time(9, 30):
        return dt.date().strftime("%Y-%m-%d")
    return previous_trading_day(dt.date())


def latest_closed_trading_day(dt: datetime | None = None) -> str:
    """获取最近一个严格已收盘（>= 15:00）的交易日（供盘后官方份额统计日期准入校验）"""
    dt = dt or now_cn()
    if is_trading_day(dt.date()) and dt.time() >= time(15, 0):
        return dt.date().strftime("%Y-%m-%d")
    return previous_trading_day(dt.date())


def _build_active_trading_minute_labels() -> tuple[str, ...]:
    labels: list[str] = ["09:30"]
    for offset in range(1, 121):
        hh = 9 + (30 + offset) // 60
        mm = (30 + offset) % 60
        labels.append(f"{hh:02d}:{mm:02d}")
    for offset in range(1, 121):
        hh = 13 + offset // 60
        mm = offset % 60
        labels.append(f"{hh:02d}:{mm:02d}")
    return tuple(labels)


ACTIVE_TRADING_MINUTE_LABELS: tuple[str, ...] = _build_active_trading_minute_labels()
_ACTIVE_MINUTE_INDEX: dict[str, int] = {
    label: idx for idx, label in enumerate(ACTIVE_TRADING_MINUTE_LABELS)
}


def _ceil_minute_hhmm(dt: datetime) -> str:
    if dt.second > 0 or dt.microsecond > 0:
        ceiled = dt.replace(second=0, microsecond=0) + timedelta(minutes=1)
        return ceiled.strftime("%H:%M")
    return dt.strftime("%H:%M")


def classify_intraday_minute_slot(dt: datetime) -> tuple[str | None, bool]:
    """
    将盘中采样时刻映射为与腾讯分时一致的「分钟终点」标签，并返回是否处于收尾立即封口窗口。
    - 09:25:00~09:30:00 -> ("09:30", False)（早盘集合竞价）
    - 09:30:01~11:30:00 -> ("09:31".."11:30", False)
    - 11:30:01~11:31:59 -> ("11:30", True)（午盘收尾立即封口落库）
    - 12:59:00~13:00:00 -> ("13:00", False)
    - 13:00:01~15:00:00 -> ("13:01".."15:00", False)
    - 15:00:01~15:02:00 -> ("15:00", True)（收盘集合竞价结算后立即封口落库）
    """
    t = dt.time()
    if time(9, 25) <= t <= time(9, 30):
        return ("09:30", False)
    if time(9, 30) < t <= time(11, 30):
        return (_ceil_minute_hhmm(dt), False)
    if time(11, 30) < t <= time(11, 31, 59):
        return ("11:30", True)
    if time(12, 59) <= t <= time(13, 0):
        return ("13:00", False)
    if time(13, 0) < t <= time(15, 0):
        return (_ceil_minute_hhmm(dt), False)
    if time(15, 0) < t <= time(15, 2):
        return ("15:00", True)
    return (None, False)


def minute_endpoint_for_baseline(dt: datetime) -> str:
    """将任意时刻映射为用于基线回溯的有效活跃交易分钟终点标签（09:30..11:30, 13:01..15:00）"""
    t = dt.time()
    if t <= time(9, 30):
        return "09:30"
    if t <= time(11, 30):
        return _ceil_minute_hhmm(dt)
    if t <= time(13, 0):
        return "11:30"
    if t <= time(15, 0):
        return _ceil_minute_hhmm(dt)
    return "15:00"


def recent_trading_minute_labels(dt: datetime, minutes: int) -> list[str]:
    """从 dt 所属当前分钟终点标签出发，向前回溯最多 minutes 个有效交易分钟标签（跳过午休）"""
    if minutes <= 0:
        return []
    endpoint = minute_endpoint_for_baseline(dt)
    end_idx = _ACTIVE_MINUTE_INDEX.get(endpoint, len(ACTIVE_TRADING_MINUTE_LABELS) - 1)
    start_idx = max(0, end_idx - minutes + 1)
    return list(ACTIVE_TRADING_MINUTE_LABELS[start_idx : end_idx + 1])


def expected_trading_minutes_by(dt: datetime) -> int:
    """计算截至 dt 所在活跃交易分钟终点标签应累计覆盖的有效交易分钟数（1..241）"""
    endpoint = minute_endpoint_for_baseline(dt)
    end_idx = _ACTIVE_MINUTE_INDEX.get(endpoint, len(ACTIVE_TRADING_MINUTE_LABELS) - 1)
    return end_idx + 1


def trading_elapsed_seconds(start: datetime, end: datetime) -> float:
    """计算同一交易日内 [start, end] 落在交易时段（09:25–11:30、13:00–15:00）内的有效秒数"""
    if end <= start or start.date() != end.date():
        return 0.0
    sessions = (
        (
            start.replace(hour=9, minute=25, second=0, microsecond=0),
            start.replace(hour=11, minute=30, second=0, microsecond=0),
        ),
        (
            start.replace(hour=13, minute=0, second=0, microsecond=0),
            start.replace(hour=15, minute=0, second=0, microsecond=0),
        ),
    )
    elapsed = 0.0
    for s_start, s_end in sessions:
        ov_start = max(start, s_start)
        ov_end = min(end, s_end)
        if ov_end > ov_start:
            elapsed += (ov_end - ov_start).total_seconds()
    return elapsed
