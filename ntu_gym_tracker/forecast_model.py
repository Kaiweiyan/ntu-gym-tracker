"""Occupancy forecast: baseline strategies today, a learned model later.

Takes a plain DataFrame prepared by `data_access` (already filtered to one
venue, "ok" readings only) — this module owns no CSV/loading logic of its
own, so it stays testable and swappable independent of the data layer.
`forecast()` is the entry point `data_access.get_forecast()` delegates to;
`baseline()` is what both `forecast()` and `backtest.py` call, so the web
page and the backtest run exactly the same code; `slot_agg()` is also reused
by `data_access.get_profile()`'s (non-forecast) average-day chart.

Adding a strategy: write a `(hist, target_date) -> {slot: value}` function
and register it in `_STRATEGIES` — `forecast()` itself doesn't need to
change. `hist` holds only days *before* `target_date`, and a strategy must
never look at the clock (`now()`): every "last N days/weeks" window counts
back from `target_date`. That's what makes a backtest honest.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from .academic_calendar import term_of
from .config import (
    FORECAST_METHOD,
    FORECAST_RECENT_DAYS,
    FORECAST_TERM_WEEKS,
    FORECAST_WEEK_DECAY,
)
from .hours import SLOT_MINUTES, now_taipei, open_close


def empty_forecast() -> dict:
    return {"slots": [], "actual": [], "forecast": [], "now_slot": None}


def forecast(df: pd.DataFrame, day: str = "today") -> dict:
    """Baseline occupancy forecast for `day` ('today' | 'tomorrow'), 10-min slots.

    `df` is one venue's "ok" readings. Baseline = `config.FORECAST_METHOD`
    strategy (see `_STRATEGIES`), fed only the days before the target day —
    today's readings so far go into the `actual` line, never into the
    baseline. The forecast line covers the *whole* day (open→close),
    including the already-elapsed part, so the dashed baseline sits next to
    the solid `actual` line wherever both exist — that overlap is what lets
    a user judge how accurate the forecast has been today, not just what it
    predicts ahead. `actual` holds real readings up to now (short gaps from a
    missed scrape are interpolated, see `_fill_short_gaps`); for tomorrow
    it's empty.
    """
    if df.empty:
        return empty_forecast()

    now = now_taipei()
    target_date = now.date() if day == "today" else now.date() + timedelta(days=1)
    slots = _day_slots(*open_close(target_date.weekday()))

    dates = df["local"].dt.date
    base = baseline(df.loc[dates < target_date], target_date)
    now_slot = f"{now.hour:02d}:{now.minute // SLOT_MINUTES * SLOT_MINUTES:02d}"
    actual_by_slot = slot_agg(df.loc[dates == target_date]) if day == "today" else {}

    actual: list[float | None] = []
    fc: list[float | None] = []
    for s in slots:
        a = actual_by_slot.get(s)
        past_or_now = day == "today" and s <= now_slot
        actual.append(a if (past_or_now and a is not None) else None)
        fc.append(base.get(s))

    return {
        "slots": slots,
        "actual": _round_ints(_fill_short_gaps(actual)),
        "forecast": _round_ints(fc),
        "now_slot": now_slot if day == "today" else None,
    }


def baseline(hist: pd.DataFrame, target_date: date, method: str = FORECAST_METHOD) -> dict[str, float]:
    """{slot: predicted count} for `target_date` from the `method` strategy.

    `hist` must hold only readings from before `target_date`.
    """
    try:
        strategy = _STRATEGIES[method]
    except KeyError:
        raise ValueError(
            f"forecast method {method!r} is not a known strategy; "
            f"expected one of {list(_STRATEGIES)}"
        ) from None
    if hist.empty:
        return {}
    return strategy(hist, target_date)


def slot_agg(df: pd.DataFrame, how: str = "mean") -> dict[str, float]:
    """current_count per 10-min time-of-day slot ("HH:MM"), aggregated across
    the given rows with `how` ("mean" or "median").

    Shared by the baselines below and `data_access.get_profile()`'s
    (non-forecast) average-day chart — both are "bucket by time-of-day, then
    aggregate across days" over a different slice of rows.
    """
    if df.empty:
        return {}
    g = df.groupby(_slot_labels(df))["current_count"].agg(how)
    return {s: round(float(c), 1) for s, c in g.items()}


def _slot_labels(df: pd.DataFrame) -> pd.Series:
    return df["local"].dt.floor(f"{SLOT_MINUTES}min").dt.strftime("%H:%M")


def _day_slots(open_t, close_t) -> list[str]:
    """10-min slot labels 'HH:MM' from open to close inclusive."""
    start = open_t.hour * 60 + open_t.minute
    end = close_t.hour * 60 + close_t.minute
    return [f"{m // 60:02d}:{m % 60:02d}" for m in range(start, end + 1, SLOT_MINUTES)]


# --- strategies: (hist, target_date) -> {slot: value} --------------------------


def _baseline_last_week(hist: pd.DataFrame, target_date: date) -> dict[str, float]:
    """B0: the same slot exactly 7 days earlier."""
    return slot_agg(hist.loc[hist["local"].dt.date == target_date - timedelta(days=7)])


def _baseline_same_weekday_mean(hist: pd.DataFrame, target_date: date) -> dict[str, float]:
    """B1: mean per slot over all past days sharing `target_date`'s weekday."""
    return slot_agg(hist.loc[hist["weekday"] == target_date.weekday()])


def _baseline_recent_mean(hist: pd.DataFrame, target_date: date) -> dict[str, float]:
    """Mean per slot over the `FORECAST_RECENT_DAYS` days before `target_date`, any weekday."""
    since = target_date - timedelta(days=FORECAST_RECENT_DAYS)
    return slot_agg(hist.loc[hist["local"].dt.date >= since])


def _same_term_weekday(hist: pd.DataFrame, target_date: date) -> pd.DataFrame:
    """Past rows on `target_date`'s weekday, in the same term (semester/break)."""
    rows = hist.loc[hist["weekday"] == target_date.weekday()]
    if rows.empty:
        return rows
    dates = rows["local"].dt.date
    term = term_of(target_date)
    same_term = dates.map({d: term_of(d) == term for d in dates.unique()})
    return rows.loc[same_term.astype(bool)]


def _baseline_same_term_weekday_median(hist: pd.DataFrame, target_date: date) -> dict[str, float]:
    """B2: median per slot over the last `FORECAST_TERM_WEEKS` weeks' same weekday, same term."""
    rows = _same_term_weekday(hist, target_date)
    since = target_date - timedelta(weeks=FORECAST_TERM_WEEKS)
    return slot_agg(rows.loc[rows["local"].dt.date >= since], how="median")


def _baseline_same_term_weekday_weighted(hist: pd.DataFrame, target_date: date) -> dict[str, float]:
    """B3: same weekday and term, weighted mean with weight DECAY ** weeks_ago."""
    rows = _same_term_weekday(hist, target_date)
    if rows.empty:
        return {}
    weeks_ago = rows["local"].dt.date.map(lambda d: (target_date - d).days // 7)
    w = FORECAST_WEEK_DECAY ** weeks_ago.astype(float)
    tmp = pd.DataFrame({"slot": _slot_labels(rows), "wc": w * rows["current_count"], "w": w})
    g = tmp.groupby("slot")[["wc", "w"]].sum()
    return {s: round(float(r.wc / r.w), 1) for s, r in g.iterrows()}


# Registry of forecast baseline strategies, selected by config.FORECAST_METHOD.
_STRATEGIES = {
    "last_week": _baseline_last_week,
    "same_weekday_mean": _baseline_same_weekday_mean,
    "recent_mean": _baseline_recent_mean,
    "same_term_weekday_median": _baseline_same_term_weekday_median,
    "same_term_weekday_weighted": _baseline_same_term_weekday_weighted,
}


# A single missed scrape (fetch/parse failure) leaves an isolated None in
# `actual`; bridge runs up to this many consecutive slots by interpolating
# between the real readings on either side. Longer runs are a real outage
# (site down, closed venue, ...) and are left as None rather than papered
# over.
MAX_INTERP_GAP_SLOTS = 2


def _fill_short_gaps(values: list[float | None]) -> list[float | None]:
    """Linearly interpolate short runs of None that have real neighbors on both
    sides. Leading/trailing None (no data yet, or future slots) is untouched
    since there's no neighbor on one side to interpolate from.
    """
    filled = list(values)
    i, n = 0, len(filled)
    while i < n:
        if filled[i] is not None:
            i += 1
            continue
        j = i
        while j < n and filled[j] is None:
            j += 1
        gap_len = j - i
        if i > 0 and j < n and gap_len <= MAX_INTERP_GAP_SLOTS:
            left, right = filled[i - 1], filled[j]
            assert left is not None and right is not None
            for k in range(gap_len):
                filled[i + k] = round(left + (right - left) * (k + 1) / (gap_len + 1), 1)
        i = j
    return filled


def _round_ints(values: list[float | None]) -> list[int | None]:
    """Round a list of people-counts to whole numbers for display."""
    return [round(v) if v is not None else None for v in values]
