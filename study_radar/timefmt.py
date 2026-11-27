"""Time helpers. Everything is shown in the computer's local time zone."""

from __future__ import annotations

from datetime import datetime, timedelta

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def local(ts: int) -> datetime:
    return datetime.fromtimestamp(ts).astimezone()


def fmt_dt(ts: int | None, with_weekday: bool = True) -> str:
    if ts is None:
        return "没有日期"
    d = local(ts)
    wd = f"{WEEKDAYS[d.weekday()]} " if with_weekday else ""
    return f"{wd}{d.month}月{d.day}日 {d:%H:%M}"


def fmt_left(ts: int | None, now: int) -> str:
    if ts is None:
        return "待确认"
    diff = ts - now
    if diff < 0:
        past = -diff
        if past < 3600:
            return f"已过 {past // 60} 分钟"
        if past < 86400:
            return f"已过 {past // 3600} 小时"
        return f"已过 {past // 86400} 天"
    if diff < 3600:
        return f"还剩 {max(diff // 60, 1)} 分钟"
    if diff < 86400 * 2:
        return f"还剩 {diff // 3600} 小时"
    return f"还剩 {diff // 86400} 天"


def week_bounds(now: int) -> tuple[int, int]:
    """Monday 00:00 to next Monday 00:00 (local time) of the week containing `now`."""
    d = local(now)
    start = (d - timedelta(days=d.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=7)
    return int(start.timestamp()), int(end.timestamp())


def urgency(ts: int | None, now: int) -> str:
    if ts is None:
        return "undated"
    diff = ts - now
    if diff < 0:
        return "overdue"
    if diff <= 86400 * 2:
        return "critical"
    if diff <= 86400 * 7:
        return "soon"
    if diff <= 86400 * 21:
        return "upcoming"
    return "later"
