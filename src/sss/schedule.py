"""Weekly time windows.

A window's `days` name the day the window *starts*. A window whose end is
earlier than its start runs past midnight into the next day. End is exclusive;
an end of 24:00 means up to and including 23:59.
"""
from __future__ import annotations

from datetime import datetime
from typing import List

from .config import DAYS, Window, parse_time


def _in_window(w: Window, now: datetime) -> bool:
    start = parse_time(w.start, "start")
    end = parse_time(w.end, "end", allow_2400=True)
    minute = now.hour * 60 + now.minute
    today = DAYS[now.weekday()]
    yesterday = DAYS[(now.weekday() - 1) % 7]
    if start < end:
        return today in w.days and start <= minute < end
    # Crosses midnight: evening part belongs to today, morning part to yesterday.
    return (today in w.days and minute >= start) or (yesterday in w.days and minute < end)


def in_windows(windows: List[Window], now: datetime) -> bool:
    return any(_in_window(w, now) for w in windows)
