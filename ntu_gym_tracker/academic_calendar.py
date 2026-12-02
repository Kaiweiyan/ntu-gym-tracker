"""Manually-maintained academic calendar: which days are in a semester.

Occupancy behaves very differently in term time and during the summer /
winter breaks (gym averages ~45 in summer vs ~65 in semester), so forecast
baselines compare a day only with days of the same term. The venues stay
open either way, so this isn't part of the closure calendar (`closures.py`).

`data/academic_calendar.csv`: `date, end_date, kind, note`, one row per
range (inclusive). Only `kind = semester` exists so far: from 上課開始 to the
end of the final exam week, taken from the registrar's official calendar
(https://www.aca.ntu.edu.tw/w/aca/calendar). Any day outside every semester
range is a break.
"""

from __future__ import annotations

import csv
from datetime import date

from .config import ACADEMIC_CALENDAR_PATH

# mtime-keyed cache, so per-day lookups in a loop don't re-read the file.
_cache: tuple[float, list[tuple[date, date]]] | None = None


def semesters() -> list[tuple[date, date]]:
    """(start, end) of every semester range, inclusive."""
    global _cache
    if not ACADEMIC_CALENDAR_PATH.exists():
        return []
    mtime = ACADEMIC_CALENDAR_PATH.stat().st_mtime
    if _cache and _cache[0] == mtime:
        return _cache[1]
    ranges = []
    with ACADEMIC_CALENDAR_PATH.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("kind", "").strip() != "semester":
                continue
            start = date.fromisoformat(row["date"])
            end = date.fromisoformat(row["end_date"]) if row.get("end_date") else start
            ranges.append((start, end))
    _cache = (mtime, ranges)
    return ranges


def term_of(d: date) -> str:
    """"semester" if `d` falls in a semester range, else "break"."""
    return "semester" if any(s <= d <= e for s, e in semesters()) else "break"
