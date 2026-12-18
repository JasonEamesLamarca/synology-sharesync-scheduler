from datetime import datetime

from sss.config import Window
from sss.schedule import in_windows

# 2026-12-14 is a Monday.
def at(day_offset, hh, mm=0):
    return datetime(2026, 12, 14 + day_offset, hh, mm)

MON, TUE, THU, FRI, SAT, SUN = 0, 1, 3, 4, 5, 6


def test_inside_simple():
    w = [Window(days=["mon"], start="08:00", end="18:00")]
    assert in_windows(w, at(MON, 12)) is True
    assert in_windows(w, at(MON, 8)) is True
    assert in_windows(w, at(MON, 18)) is False
    assert in_windows(w, at(MON, 7, 59)) is False
    assert in_windows(w, at(TUE, 12)) is False


def test_cross_midnight():
    w = [Window(days=["fri"], start="22:00", end="06:00")]
    assert in_windows(w, at(FRI, 23)) is True
    assert in_windows(w, at(SAT, 5, 59)) is True
    assert in_windows(w, at(SAT, 6)) is False
    assert in_windows(w, at(FRI, 21, 59)) is False
    assert in_windows(w, at(THU, 23)) is False
    assert in_windows(w, at(FRI, 3)) is False  # Thursday-night part is not selected


def test_sunday_to_monday_wrap():
    w = [Window(days=["sun"], start="22:00", end="02:00")]
    assert in_windows(w, datetime(2026, 12, 21, 1, 0)) is True  # Monday 01:00
    assert in_windows(w, at(SUN, 23)) is True


def test_empty_windows():
    assert in_windows([], at(MON, 12)) is False


def test_any_window_matches():
    w = [Window(days=["mon"], start="08:00", end="09:00"),
         Window(days=["mon"], start="17:00", end="18:00")]
    assert in_windows(w, at(MON, 17, 30)) is True
    assert in_windows(w, at(MON, 12)) is False


def test_end_2400_covers_last_minute_of_day():
    w = [Window(days=["sat", "sun"], start="00:00", end="24:00")]
    assert in_windows(w, at(SAT, 23, 59))
    assert in_windows(w, at(SUN, 0, 0)) and in_windows(w, at(SUN, 23, 59))
    assert not in_windows(w, at(FRI, 23, 59))
    assert not in_windows(w, at(SUN + 1, 0, 0))   # next Monday 00:00


def test_evening_to_2400():
    w = [Window(days=["fri"], start="22:00", end="24:00")]
    assert in_windows(w, at(FRI, 23, 59)) and not in_windows(w, at(FRI, 21, 59))
    assert not in_windows(w, at(SAT, 0, 0))
