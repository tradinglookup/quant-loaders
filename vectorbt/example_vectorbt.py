"""Runnable VectorBT mask example using TradingLookup open datasets.

Run against live endpoints:
    python3 packages/quant-loaders/vectorbt/example_vectorbt.py

Run offline against a local build:
    python3 packages/quant-loaders/vectorbt/example_vectorbt.py --dist site/dist
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tradinglookup_masks import (
    apply_tradinglookup_filters,
    load_exchange_holidays,
    load_macro_release_times,
    load_prop_costs,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="VectorBT TradingLookup blackout & holiday mask demo")
    parser.add_argument("--dist", type=Path, default=None, help="Optional local site/dist path for offline runs")
    args = parser.parse_args()

    if args.dist:
        macro_src = args.dist / "data/live/fomc-blackouts.csv"
        if not macro_src.exists():
            macro_src = args.dist / "data/live/next-macro-events.csv"
        cal_src = args.dist / "data/market-calendar.json"
        prop_src = args.dist / "data/live/prop-costs.csv"
        if not prop_src.exists():
            prop_src = args.dist / "data/live/prop-costs-full.csv"
    else:
        macro_src = None
        cal_src = None
        prop_src = None

    releases = load_macro_release_times(macro_src) if macro_src else load_macro_release_times()
    holidays = load_exchange_holidays("nyse", cal_src) if cal_src else load_exchange_holidays("nyse")
    costs = load_prop_costs(prop_src, account_size_usd=50000) if prop_src else load_prop_costs(account_size_usd=50000)

    anchor = releases[0]
    bars = [
        anchor - timedelta(minutes=15),
        anchor - timedelta(minutes=2),
        anchor,
        anchor + timedelta(minutes=3),
        anchor + timedelta(minutes=20),
        datetime(2026, 12, 25, 14, 30, tzinfo=timezone.utc),  # NYSE Christmas closure
    ]
    raw_entries = [True] * len(bars)
    filtered = apply_tradinglookup_filters(
        bars,
        raw_entries,
        release_times=releases,
        holiday_dates=holidays,
        pre_minutes=5,
        post_minutes=5,
    )

    print(f"Loaded {len(releases)} macro releases, {len(holidays)} NYSE holidays, {len(costs)} $50K prop plans")
    for ts, ok in zip(bars, filtered):
        print(f"  {ts.isoformat()} -> entry_allowed={ok}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
