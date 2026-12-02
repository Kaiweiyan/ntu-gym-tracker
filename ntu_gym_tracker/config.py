"""Static configuration for the scraper."""

from __future__ import annotations

from pathlib import Path

# Source page. Occupancy numbers are server-rendered directly in this HTML,
# so a plain GET (no JS engine) is enough.
SOURCE_URL = "https://rent.pe.ntu.edu.tw/"

# Identifiable, polite User-Agent. Frequency is kept low (see scheduler).
USER_AGENT = "ntu-gym-tracker/0.1 (personal project; contact: kaiweimail02@gmail.com)"

REQUEST_TIMEOUT_SECONDS = 15.0

# Retry transient fetch failures (timeout, connection error, 5xx) within the
# same cycle before giving up. Backoff is exponential: base * 2**attempt.
FETCH_RETRIES = 3
FETCH_RETRY_BACKOFF_SECONDS = 1.0

# Map the page's raw venue names to stable slugs used as `venue_id`.
# Unknown names fall back to a slugified version of the name.
VENUE_ID_BY_NAME: dict[str, str] = {
    "健身中心": "gym",
    "室內游泳池": "pool",
}

# optimal_count / max_capacity are fixed per venue (confirmed unchanging across
# all scrapes so far — see docs/spec.md M0), so they live here instead of being
# scraped and stored on every row. Keyed by venue_id.
VENUE_CAPACITY: dict[str, dict[str, int]] = {
    "gym": {"optimal_count": 80, "max_capacity": 161},
    "pool": {"optimal_count": 50, "max_capacity": 130},
}

# Fixed y-axis ceiling for each venue's forecast/profile charts, so toggling
# today/tomorrow or the day range never rescales the axis. Defaults to the
# venue's max_capacity; override where real traffic never gets near capacity
# (pool peaks ~80 of 130) so its curve isn't squashed into the bottom half.
# The frontend still stretches past this if a day ever exceeds it.
CHART_Y_MAX: dict[str, int] = {
    "pool": 80,
}

# --- Forecast ---
# Baseline strategy for get_forecast()'s predicted curve. One of the keys in
# `forecast_model._STRATEGIES` (compare them with `uv run backtest`):
#   "last_week"                  — the same slot 7 days earlier.
#   "same_weekday_mean"          — mean per 10-min slot across all past days
#                                  sharing the target day's weekday.
#   "recent_mean"                — mean per slot across the last
#                                  FORECAST_RECENT_DAYS days, any weekday.
#   "same_term_weekday_median"   — median per slot across the last
#                                  FORECAST_TERM_WEEKS weeks' same weekday,
#                                  same term (semester / break).
#   "same_term_weekday_weighted" — same weekday and term, weighted by
#                                  FORECAST_WEEK_DECAY ** weeks_ago.
# To add a strategy: write `(hist, target_date) -> dict[str, float]` in
# forecast_model.py (hist holds only days before target_date; never call
# now()), register it in `_STRATEGIES`, and point this at its key.
# Default: B3 "same_term_weekday_weighted" — lowest backtest MAE at both venues
# (docs/spec.md §7.1), and the baseline any new model has to beat.
FORECAST_METHOD = "same_term_weekday_weighted"
FORECAST_RECENT_DAYS = 30  # window used by the "recent_mean" strategy
FORECAST_TERM_WEEKS = 6  # window used by "same_term_weekday_median"
FORECAST_WEEK_DECAY = 0.7  # per-week weight decay for "same_term_weekday_weighted"

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Occupancy is long-format (one row per venue).
CSV_PATH = _DATA_DIR / "occupancy.csv"

# Manually-maintained calendar of whole-day closures (holidays, typhoon days,
# maintenance, ...) — see closures.py. Hand-edit directly: `date, end_date,
# reason`, one row per closure range (`end_date` blank means a single day).
CLOSURES_PATH = _DATA_DIR / "closures.csv"

# Semester date ranges (see academic_calendar.py), so forecast baselines can
# compare a day only with days of the same term.
ACADEMIC_CALENDAR_PATH = _DATA_DIR / "academic_calendar.csv"
