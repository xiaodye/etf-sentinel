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
    """判断当前是否处于 A 股连续竞价/集合竞价盯盘窗口（09:25~11:31, 12:59~15:02）"""
    if dt is None:
        dt = now_cn()
    if not is_trading_day(dt.date()):
        return False
    t = dt.time()
    morning = time(9, 25) <= t <= time(11, 31)
    afternoon = time(12, 59) <= t <= time(15, 2)
    return morning or afternoon


def is_continuous_trading(dt: datetime | None = None) -> bool:
    """严格连续竞价时段：09:30~11:30, 13:00~15:00"""
    if dt is None:
        dt = now_cn()
    if not is_trading_day(dt.date()):
        return False
    t = dt.time()
    return (time(9, 30) <= t <= time(11, 30)) or (time(13, 0) <= t <= time(15, 0))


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
