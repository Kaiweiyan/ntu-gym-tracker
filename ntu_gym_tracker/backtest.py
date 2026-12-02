"""Backtest the day-ahead forecast strategies — the fixed ruler new models are
measured against (docs/spec.md §7.1).

    uv run backtest                                   # both venues, every strategy
    uv run backtest --venue gym --start 2026-10-05
    uv run backtest --strategies last_week,same_term_weekday_median --weekly

Walk-forward: for each test day D, every strategy predicts D's 10-min slots
from the "ok" readings *before* D only, through `forecast_model.baseline()` —
the same call the web page makes. Test days are semester days (see
`academic_calendar.py`) that have "ok" readings. A slot is scored only where
every compared strategy has a prediction, so a strategy can't win by
abstaining when history is thin; each strategy's coverage is listed too.
Read-only: nothing is written.
"""

from __future__ import annotations

import argparse
from datetime import date

import pandas as pd

from ntu_gym_tracker import data_access, forecast_model
from ntu_gym_tracker.academic_calendar import term_of
from ntu_gym_tracker.config import VENUE_ID_BY_NAME

PEAK_QUANTILE = 0.75  # "peak" slots: actual count in the venue's top 25%


def run(df: pd.DataFrame, strategies: list[str], start: date | None, end: date | None) -> pd.DataFrame:
    """One row per (test day, slot): the actual count and each strategy's prediction."""
    dates = df["local"].dt.date
    rows = []
    for d in sorted(dates.unique()):
        if term_of(d) != "semester" or (start and d < start) or (end and d > end):
            continue
        hist = df.loc[dates < d]
        actual = forecast_model.slot_agg(df.loc[dates == d])
        preds = {s: forecast_model.baseline(hist, d, s) for s in strategies}
        for slot, a in actual.items():
            rows.append({"date": d, "slot": slot, "actual": a, **{s: preds[s].get(slot) for s in strategies}})
    return pd.DataFrame(rows)


def summarize(rows: pd.DataFrame, strategies: list[str]) -> pd.DataFrame:
    """MAE, peak MAE, bias, coverage per strategy, over the commonly-covered slots."""
    common = rows.dropna(subset=strategies)
    peak = common["actual"] >= common["actual"].quantile(PEAK_QUANTILE)
    out = []
    for s in strategies:
        err = common[s] - common["actual"]
        out.append({
            "strategy": s,
            "MAE": err.abs().mean(),
            "peak_MAE": err.loc[peak].abs().mean(),
            "bias": err.mean(),
            "coverage": rows[s].notna().mean(),
        })
    return pd.DataFrame(out).set_index("strategy")


def weekly(rows: pd.DataFrame, strategies: list[str]) -> pd.DataFrame:
    """MAE per week (Monday start) per strategy, over the commonly-covered slots."""
    common = rows.dropna(subset=strategies).copy()
    week = pd.to_datetime(common["date"]).dt.to_period("W-SUN").dt.start_time.dt.date
    errs = common[strategies].sub(common["actual"], axis=0).abs()
    return errs.groupby(week).mean()


def main() -> None:
    venues = sorted(VENUE_ID_BY_NAME.values())
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--venue", choices=venues, help="one venue (default: all)")
    parser.add_argument("--start", type=date.fromisoformat, help="first test day, YYYY-MM-DD")
    parser.add_argument("--end", type=date.fromisoformat, help="last test day, YYYY-MM-DD")
    parser.add_argument("--strategies", help="comma-separated (default: every strategy in forecast_model)")
    parser.add_argument("--weekly", action="store_true", help="also print MAE per week")
    args = parser.parse_args()

    strategies = args.strategies.split(",") if args.strategies else list(forecast_model._STRATEGIES)
    unknown = [s for s in strategies if s not in forecast_model._STRATEGIES]
    if unknown:
        parser.error(f"unknown strategies {unknown}; expected some of {list(forecast_model._STRATEGIES)}")

    readings = data_access._readings()
    pd.set_option("display.width", 200)
    for venue in [args.venue] if args.venue else venues:
        df = readings.loc[readings["venue_id"] == venue] if not readings.empty else readings
        rows = run(df, strategies, args.start, args.end) if not df.empty else pd.DataFrame()
        print(f"\n=== {venue}")
        if rows.empty:
            print("no semester test days with data")
            continue
        n_common = len(rows.dropna(subset=strategies))
        print(f"test days {rows['date'].min()} .. {rows['date'].max()} ({rows['date'].nunique()} days), "
              f"{n_common} of {len(rows)} slots scored (every strategy has a prediction)")
        if n_common == 0:
            continue
        table = summarize(rows, strategies).sort_values("MAE")
        table["coverage"] = (table["coverage"] * 100).round().astype(int).astype(str) + "%"
        print(table.round(1).to_string())
        if args.weekly:
            print("\nMAE per week:")
            print(weekly(rows, strategies).round(1).to_string())


if __name__ == "__main__":
    main()
